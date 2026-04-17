from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

from .models import ParsedOffer


SOFTLOCK_SIGNALS = [
    "your browsing activity has been paused",
    "detected unusual behavior",
    '"response":"identify"',
    '"response": "identify"',
    "未經授權",
]

SOLD_OUT_WORDS = ["選購一空", "已售完", "完售", "sold out", "soldout"]
AVAIL_HINT_WORDS = ["剩餘", "僅剩", "可購", "available", "張", "熱賣中", "熱賣", "尚有票"]
NOISE_WORDS = [
    "拓元售票",
    "會員",
    "客服",
    "服務條款",
    "facebook",
    "instagram",
    "youtube",
    "line",
]

PRICE_RE = re.compile(r"(?:NT\$|NTD\$?|\$)\s*([0-9][0-9,]*)", re.IGNORECASE)
PLAIN_NUMBER_RE = re.compile(r"(?<!\d)([1-9][0-9]{2,5})(?!\d)")
DATE_RE = re.compile(r"\d{4}/\d{2}/\d{2}(?:\s*\([^)]+\))?\s*\d{2}:\d{2}")
QTY_PATTERNS = [
    re.compile(r"剩餘\s*([0-9]+)\s*張?"),
    re.compile(r"僅剩\s*([0-9]+)\s*張?"),
    re.compile(r"([0-9]+)\s*張"),
]
CANDIDATE_SELECTORS = [
    "a",
    "li",
    "button",
    "tr",
]


@dataclass(slots=True)
class ParsedPage:
    session_datetime: str | None
    session_name: str | None
    offers: list[ParsedOffer]
    blocked: bool
    blocked_reason: str | None


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _format_price(raw_digits: str) -> str:
    digits = raw_digits.replace(",", "")
    try:
        value = int(digits)
    except ValueError:
        return f"NT${raw_digits}"
    return f"NT${value:,}"


def _is_softlock(html: str, status_code: int | None) -> bool:
    lowered = html.lower()
    if any(signal in lowered for signal in SOFTLOCK_SIGNALS):
        return True

    # Some flows can start with 401 and then auto-resolve to the real page.
    # Only treat HTTP status as blocked when body still looks like a challenge stub.
    if status_code in {401, 403, 429}:
        compact = normalize_text(html)
        if len(compact) < 300:
            return True
        if "let's get your identity verified" in lowered:
            return True

    return False


def _looks_like_offer(text: str) -> bool:
    lowered = text.lower()
    if len(text) < 4 or len(text) > 320:
        return False
    if any(noise in lowered for noise in NOISE_WORDS):
        return False

    has_explicit_price = bool(PRICE_RE.search(text))
    has_plain_price = bool(PLAIN_NUMBER_RE.search(text)) and any(marker in text for marker in ["區", "席", "票"])
    has_sold_out = any(word in lowered for word in SOLD_OUT_WORDS)
    has_avail_hint = any(word in lowered for word in AVAIL_HINT_WORDS)

    return ((has_explicit_price or has_plain_price) and has_avail_hint) or has_sold_out or has_avail_hint


def _has_availability_marker(text: str) -> bool:
    lowered = text.lower()
    return any(word in lowered for word in AVAIL_HINT_WORDS)


def _parse_quantity(text: str) -> int | None:
    lowered = text.lower()

    for pattern in QTY_PATTERNS:
        matched = pattern.search(text)
        if matched:
            return int(matched.group(1))

    # If both "熱賣中/可購" and "已售完" appear in an aggregated node,
    # prefer treating it as available-unknown rather than forcing sold-out.
    if any(word in lowered for word in ["熱賣中", "熱賣", "可購", "available", "尚有票"]):
        return None

    if any(word in lowered for word in SOLD_OUT_WORDS):
        return 0

    if "剩餘" in text or "僅剩" in text:
        return None

    return None


def _extract_price(text: str, quantity: int | None) -> str | None:
    explicit = PRICE_RE.search(text)
    if explicit:
        return _format_price(explicit.group(1))

    # Tixcraft often renders like: "橙207區 4380 已售完" (no NT$ prefix).
    if not any(marker in text for marker in ["區", "席", "票", "輪椅", "身障"]):
        return None

    candidates: list[int] = []
    for matched in PLAIN_NUMBER_RE.finditer(text):
        value = int(matched.group(1))
        if 800 <= value <= 50000:
            candidates.append(value)

    if quantity is not None and quantity < 100:
        candidates = [item for item in candidates if item != quantity]

    if not candidates:
        return None

    return f"NT${candidates[-1]:,}"


def _extract_area(text: str) -> str:
    area = text
    area = DATE_RE.sub(" ", area)
    area = PRICE_RE.sub(" ", area)
    area = re.sub(r"(?<=\s)[1-9][0-9]{2,5}(?=\s|$)", " ", area)
    area = re.sub(r"剩餘\s*[0-9]+\s*張?", " ", area)
    area = re.sub(r"僅剩\s*[0-9]+\s*張?", " ", area)
    area = re.sub(r"[0-9]+\s*張", " ", area)

    for marker in [
        "可購票",
        "可購",
        "available",
        "選購一空",
        "已售完",
        "完售",
        "sold out",
        "soldout",
        "剩餘",
        "僅剩",
        "熱賣中",
        "熱賣",
        "尚有票",
    ]:
        area = area.replace(marker, " ")

    area = normalize_text(area.strip("|/-:;,._ "))
    if not area:
        return "(未命名區域)"
    if len(area) > 80:
        return area[:80].strip()
    return area


def _line_to_offer(text: str) -> ParsedOffer | None:
    quantity = _parse_quantity(text)
    price = _extract_price(text, quantity)

    if quantity is None and price is None and not _has_availability_marker(text):
        return None

    area = _extract_area(text)
    return ParsedOffer(area=area, price=price, quantity=quantity, raw_text=text)


def _extract_session_meta(soup: BeautifulSoup) -> tuple[str | None, str | None]:
    all_text = normalize_text(soup.get_text(" ", strip=True))
    datetime_match = DATE_RE.search(all_text)
    session_datetime = datetime_match.group(0) if datetime_match else None

    session_name: str | None = None
    for selector in ["h1", "h2", ".activity-title", ".event-title", "title"]:
        node = soup.select_one(selector)
        if node:
            candidate = normalize_text(node.get_text(" ", strip=True))
            if candidate:
                session_name = candidate
                break

    return session_datetime, session_name


def parse_tixcraft_page(html: str, status_code: int | None = None) -> ParsedPage:
    blocked = _is_softlock(html, status_code)
    if blocked:
        reason = "偵測到可能的防爬限制（identify/soft lock/HTTP status）"
        return ParsedPage(
            session_datetime=None,
            session_name=None,
            offers=[],
            blocked=True,
            blocked_reason=reason,
        )

    soup = BeautifulSoup(html, "html.parser")
    session_datetime, session_name = _extract_session_meta(soup)

    raw_lines: list[str] = []
    for selector in CANDIDATE_SELECTORS:
        for node in soup.select(selector):
            text = normalize_text(node.get_text(" ", strip=True))
            if not text:
                continue
            if _looks_like_offer(text):
                raw_lines.append(text)

    if not raw_lines:
        for line in soup.get_text("\n").splitlines():
            text = normalize_text(line)
            if text and _looks_like_offer(text):
                raw_lines.append(text)

    offers: list[ParsedOffer] = []
    seen: set[tuple[str, str | None, int | None]] = set()
    for line in raw_lines:
        offer = _line_to_offer(line)
        if not offer:
            continue
        fingerprint = (offer.area, offer.price, offer.quantity)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        offers.append(offer)

    offers.sort(key=lambda item: (item.quantity == 0, item.area, item.price or ""))

    return ParsedPage(
        session_datetime=session_datetime,
        session_name=session_name,
        offers=offers,
        blocked=False,
        blocked_reason=None,
    )

