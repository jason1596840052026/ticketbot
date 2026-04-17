from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MonitorTarget:
    id: str
    name: str
    url: str
    interval_sec: float
    jitter_sec: float
    cooldown_sec: float
    enabled: bool = True
    tags: list[str] = field(default_factory=list)
    include_prices: list[int] = field(default_factory=list)
    exclude_prices: list[int] = field(default_factory=list)
    include_area_keywords: list[str] = field(default_factory=list)
    exclude_area_keywords: list[str] = field(default_factory=list)


@dataclass(slots=True)
class BrowserSettings:
    headless: bool
    user_data_dir: str
    navigation_timeout_ms: int
    extra_wait_ms: int


@dataclass(slots=True)
class RuntimeSettings:
    global_request_gap_sec: float
    state_file: str
    sqlite_file: str
    startup_message: bool = True


@dataclass(slots=True)
class TelegramSettings:
    token: str
    chat_id: str


@dataclass(slots=True)
class ParsedOffer:
    area: str
    price: str | None
    quantity: int | None
    raw_text: str = ""

    @property
    def key(self) -> str:
        return f"{self.area}||{self.price or '-'}"


@dataclass(slots=True)
class Snapshot:
    target_id: str
    target_name: str
    target_url: str
    fetched_at: str
    session_datetime: str | None
    session_name: str | None
    offers: list[ParsedOffer]
    blocked: bool = False
    blocked_reason: str | None = None
    status_code: int | None = None
    final_url: str | None = None
