from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
import os
from datetime import datetime
import random
import re
import time

from playwright.async_api import BrowserContext, async_playwright

from app.config import AppConfig, load_config
from app.discord_client import DiscordWebhookClient
from app.line_client import LinePushClient
from app.models import MonitorTarget, ParsedOffer, Snapshot
from app.sqlite_store import SqliteStore
from app.state_store import StateStore
from app.telegram_client import TelegramClient
from app.tixcraft_monitor import fetch_snapshot


def quantity_is_available(quantity: int | None) -> bool:
    return quantity is None or quantity > 0


def merge_quantity(existing: int | None, incoming: int | None) -> int | None:
    if existing is None and incoming is None:
        return None
    if existing is None and isinstance(incoming, int):
        return incoming
    if incoming is None:
        return existing
    if existing is None:
        return incoming
    return max(existing, incoming)


def choose_better_offer(current: ParsedOffer | None, incoming: ParsedOffer) -> ParsedOffer:
    if current is None:
        return incoming

    if current.quantity is None and isinstance(incoming.quantity, int):
        return incoming
    if isinstance(current.quantity, int) and isinstance(incoming.quantity, int):
        if incoming.quantity > current.quantity:
            return incoming

    if not current.price and incoming.price:
        return incoming

    return current


def parse_price_value(price_text: str | None) -> int | None:
    if not price_text:
        return None
    matched = re.search(r"([0-9][0-9,]*)", price_text)
    if not matched:
        return None
    try:
        return int(matched.group(1).replace(",", ""))
    except ValueError:
        return None


def offer_matches_filters(target: MonitorTarget, offer: ParsedOffer) -> bool:
    price_value = parse_price_value(offer.price)

    if target.include_prices:
        if price_value is None or price_value not in target.include_prices:
            return False

    if target.exclude_prices and price_value is not None and price_value in target.exclude_prices:
        return False

    area_lower = offer.area.lower()

    if target.include_area_keywords:
        if not any(keyword.lower() in area_lower for keyword in target.include_area_keywords):
            return False

    if target.exclude_area_keywords:
        if any(keyword.lower() in area_lower for keyword in target.exclude_area_keywords):
            return False

    return True


def filter_offers_for_target(target: MonitorTarget, offers: list[ParsedOffer]) -> list[ParsedOffer]:
    return [offer for offer in offers if offer_matches_filters(target, offer)]


def build_offer_map(offers: list[ParsedOffer]) -> tuple[dict[str, int | None], dict[str, ParsedOffer]]:
    quantity_map: dict[str, int | None] = {}
    offer_index: dict[str, ParsedOffer] = {}

    for offer in offers:
        key = offer.key
        quantity_map[key] = merge_quantity(quantity_map.get(key), offer.quantity)
        offer_index[key] = choose_better_offer(offer_index.get(key), offer)

    return quantity_map, offer_index


def detect_releases(
    previous_map: dict[str, int | None],
    current_map: dict[str, int | None],
    offer_index: dict[str, ParsedOffer],
) -> list[ParsedOffer]:
    released: list[ParsedOffer] = []

    for key, current_qty in current_map.items():
        # 只在「目前仍可購」時判斷是否要通知。
        if not quantity_is_available(current_qty):
            continue

        previous_exists = key in previous_map
        previous_qty = previous_map.get(key)

        should_notify = False
        if not previous_exists:
            # 新出現可購項目
            should_notify = True
        elif not quantity_is_available(previous_qty):
            # 從不可購 -> 可購
            should_notify = True
        elif isinstance(previous_qty, int) and isinstance(current_qty, int):
            # 可購持續中，只要張數增減就通知
            should_notify = current_qty != previous_qty
        elif (previous_qty is None and isinstance(current_qty, int)) or (
            isinstance(previous_qty, int) and current_qty is None
        ):
            # 「可購但未提供張數」與「可購且有張數」互轉視為變動
            should_notify = True

        if should_notify and key in offer_index:
            released.append(offer_index[key])

    released.sort(
        key=lambda item: (
            item.quantity is None,
            -(item.quantity if isinstance(item.quantity, int) else -1),
            item.area,
        )
    )
    return released


def format_offer_line(offer: ParsedOffer) -> str:
    price_text = offer.price or "價格未提供"
    if offer.quantity is None:
        quantity_text = "可購票（張數未提供）"
    elif offer.quantity == 0:
        quantity_text = "選購一空"
    else:
        quantity_text = f"剩餘 {offer.quantity} 張"
    return f"- {offer.area} | {price_text} | {quantity_text}"


def format_release_message(target: MonitorTarget, snapshot: Snapshot, releases: list[ParsedOffer]) -> str:
    lines: list[str] = []
    lines.append(f"[{target.name}] 偵測到票況變動")
    if snapshot.session_name:
        lines.append(f"場次名稱: {snapshot.session_name}")
    if snapshot.session_datetime:
        lines.append(f"日期時間: {snapshot.session_datetime}")
    lines.append(f"監控網址: {target.url}")

    if target.tags:
        lines.append(f"標籤: {', '.join(target.tags)}")

    if target.include_prices:
        lines.append(f"價位白名單: {', '.join(str(price) for price in target.include_prices)}")
    if target.include_area_keywords:
        lines.append(f"區域關鍵字白名單: {', '.join(target.include_area_keywords)}")

    lines.append("")

    max_lines = 20
    for offer in releases[:max_lines]:
        lines.append(format_offer_line(offer))

    if len(releases) > max_lines:
        lines.append(f"... 其餘 {len(releases) - max_lines} 筆略過")

    lines.append("")
    lines.append(f"抓取時間: {snapshot.fetched_at}")

    return "\n".join(lines)


def format_softlock_message(target: MonitorTarget, snapshot: Snapshot) -> str:
    reason = snapshot.blocked_reason or "可能觸發站方保護機制"
    lines = [
        f"[{target.name}] 監控暫停",
        f"原因: {reason}",
        f"網址: {target.url}",
        f"冷卻秒數: {target.cooldown_sec}",
        f"偵測時間: {snapshot.fetched_at}",
    ]
    return "\n".join(lines)


def compute_next_delay(target: MonitorTarget) -> float:
    jitter = random.uniform(0.0, max(target.jitter_sec, 0.0))
    return max(1.0, target.interval_sec + jitter)


def blocked_backoff_seconds(target: MonitorTarget, streak: int) -> float:
    # Exponential cooldown to reduce repeated hits when anti-bot is active.
    factor = min(16, 2 ** max(0, streak - 1))
    return min(1800.0, max(5.0, target.cooldown_sec * factor))


def print_status(message: str) -> None:
    timestamp = datetime.now().isoformat(timespec="seconds")
    if message.startswith("["):
        print(f"{message} | at={timestamp}", flush=True)
    else:
        print(f"[INFO] {message} | at={timestamp}", flush=True)


@dataclass(slots=True)
class SendAttempt:
    channel: str
    success: bool
    error: str | None = None


async def safe_send(
    telegram: TelegramClient,
    discord: DiscordWebhookClient | None,
    line: LinePushClient | None,
    text: str,
    label: str,
) -> tuple[bool, list[SendAttempt]]:
    sent_any = False
    attempts: list[SendAttempt] = []

    try:
        await telegram.send(text)
        sent_any = True
        attempts.append(SendAttempt(channel="telegram", success=True))
    except Exception as exc:  # pragma: no cover - network runtime path
        print_status(f"[WARN] Telegram send failed ({label}): {exc}")
        attempts.append(SendAttempt(channel="telegram", success=False, error=str(exc)))

    if discord is not None:
        try:
            await discord.send(text)
            sent_any = True
            attempts.append(SendAttempt(channel="discord", success=True))
        except Exception as exc:  # pragma: no cover - network runtime path
            print_status(f"[WARN] Discord send failed ({label}): {exc}")
            attempts.append(SendAttempt(channel="discord", success=False, error=str(exc)))

    if line is not None:
        try:
            await line.send(text)
            sent_any = True
            attempts.append(SendAttempt(channel="line", success=True))
        except Exception as exc:  # pragma: no cover - network runtime path
            print_status(f"[WARN] LINE send failed ({label}): {exc}")
            attempts.append(SendAttempt(channel="line", success=False, error=str(exc)))

    return sent_any, attempts


def record_notification_attempts(
    sqlite_store: SqliteStore,
    run_id: int | None,
    target_id: str,
    message_type: str,
    payload: str,
    attempts: list[SendAttempt],
) -> None:
    success_count = 0
    failed_count = 0

    for item in attempts:
        sqlite_store.log_notification(
            run_id=run_id,
            target_id=target_id,
            channel=item.channel,
            message_type=message_type,
            success=item.success,
            error=item.error,
            payload=payload,
        )
        if item.success:
            success_count += 1
        else:
            failed_count += 1

    if run_id is not None and (success_count > 0 or failed_count > 0):
        sqlite_store.increment_worker_counters(
            run_id=run_id,
            notification_success_count=success_count,
            notification_failed_count=failed_count,
        )


async def process_target(
    config: AppConfig,
    context: BrowserContext,
    target: MonitorTarget,
    state: StateStore,
    sqlite_store: SqliteStore,
    run_id: int | None,
    telegram: TelegramClient,
    discord: DiscordWebhookClient | None,
    line: LinePushClient | None,
    notify_initial: bool,
) -> float:
    print_status(f"[CHECK] {target.id} checking {target.url}")
    snapshot = await fetch_snapshot(
        context=context,
        target=target,
        navigation_timeout_ms=config.browser.navigation_timeout_ms,
        extra_wait_ms=config.browser.extra_wait_ms,
    )

    if snapshot.blocked:
        blocked_streak = state.get_blocked_streak(target.id) + 1
        state.set_blocked_streak(target.id, blocked_streak)
        cooldown = blocked_backoff_seconds(target, blocked_streak)
        print_status(
            f"[WARN] {target.id} blocked, streak={blocked_streak}, cooldown={cooldown:.0f}s"
        )
        if not state.was_blocked_notified(target.id):
            blocked_message = format_softlock_message(target, snapshot)
            sent, attempts = await safe_send(
                telegram,
                discord,
                line,
                blocked_message,
                f"{target.id}-blocked",
            )
            record_notification_attempts(
                sqlite_store=sqlite_store,
                run_id=run_id,
                target_id=target.id,
                message_type="blocked",
                payload=blocked_message,
                attempts=attempts,
            )
            if sent:
                state.set_blocked_notified(target.id, True)
                state.save()
        sqlite_store.log_check(
            run_id=run_id,
            target=target,
            snapshot=snapshot,
            filtered_offers=[],
            releases=[],
            status="blocked",
        )
        if run_id is not None:
            sqlite_store.increment_worker_counters(
                run_id=run_id,
                check_count=1,
                blocked_count=1,
            )
        return cooldown

    state.set_blocked_notified(target.id, False)
    state.set_blocked_streak(target.id, 0)

    filtered_offers = filter_offers_for_target(target, snapshot.offers)
    current_map, offer_index = build_offer_map(filtered_offers)

    if not state.is_initialized(target.id):
        previous_map: dict[str, int | None] = {}
        state.update_snapshot_state(target.id, current_map)
        state.save()

        releases: list[ParsedOffer] = []
        if notify_initial:
            releases = detect_releases(previous_map, current_map, offer_index)
            if releases:
                release_message = format_release_message(target, snapshot, releases)
                sent, attempts = await safe_send(
                    telegram,
                    discord,
                    line,
                    release_message,
                    f"{target.id}-initial",
                )
                record_notification_attempts(
                    sqlite_store=sqlite_store,
                    run_id=run_id,
                    target_id=target.id,
                    message_type="initial",
                    payload=release_message,
                    attempts=attempts,
                )
                if sent:
                    print_status(f"[INFO] {target.id} initial notify -> {len(releases)} items")
        else:
            print_status(
                f"[INFO] {target.id} baseline set with {len(current_map)} entries "
                f"(raw offers: {len(snapshot.offers)})"
            )

        sqlite_store.log_check(
            run_id=run_id,
            target=target,
            snapshot=snapshot,
            filtered_offers=filtered_offers,
            releases=releases,
            status="ok",
        )
        if run_id is not None:
            sqlite_store.increment_worker_counters(
                run_id=run_id,
                check_count=1,
                release_count=len(releases),
            )
        return compute_next_delay(target)

    previous_map = state.get_offer_map(target.id)
    releases = detect_releases(previous_map, current_map, offer_index)

    if releases:
        release_message = format_release_message(target, snapshot, releases)
        sent, attempts = await safe_send(
            telegram,
            discord,
            line,
            release_message,
            f"{target.id}-release",
        )
        record_notification_attempts(
            sqlite_store=sqlite_store,
            run_id=run_id,
            target_id=target.id,
            message_type="release",
            payload=release_message,
            attempts=attempts,
        )
        if sent:
            print_status(f"[ALERT] {target.id} changed items: {len(releases)}")
    else:
        print_status(f"[OK] {target.id} checked, no new release")

    state.update_snapshot_state(target.id, current_map)
    state.save()

    sqlite_store.log_check(
        run_id=run_id,
        target=target,
        snapshot=snapshot,
        filtered_offers=filtered_offers,
        releases=releases,
        status="ok",
    )
    if run_id is not None:
        sqlite_store.increment_worker_counters(
            run_id=run_id,
            check_count=1,
            release_count=len(releases),
        )

    return compute_next_delay(target)


async def run_once(
    config: AppConfig,
    context: BrowserContext,
    state: StateStore,
    sqlite_store: SqliteStore,
    run_id: int | None,
    telegram: TelegramClient,
    discord: DiscordWebhookClient | None,
    line: LinePushClient | None,
    notify_initial: bool,
) -> None:
    for target in [item for item in config.targets if item.enabled]:
        try:
            await process_target(
                config=config,
                context=context,
                target=target,
                state=state,
                sqlite_store=sqlite_store,
                run_id=run_id,
                telegram=telegram,
                discord=discord,
                line=line,
                notify_initial=notify_initial,
            )
        except Exception as exc:  # pragma: no cover - runtime safety
            error_text = str(exc).splitlines()[0][:220]
            print_status(f"[ERROR] {target.id} unhandled error in run_once: {error_text}")
            sqlite_store.log_check_error(
                run_id=run_id,
                target=target,
                error=error_text,
            )
            if run_id is not None:
                sqlite_store.increment_worker_counters(run_id=run_id, check_count=1)
        await asyncio.sleep(config.runtime.global_request_gap_sec)


async def run_forever(
    config: AppConfig,
    context: BrowserContext,
    state: StateStore,
    sqlite_store: SqliteStore,
    run_id: int | None,
    telegram: TelegramClient,
    discord: DiscordWebhookClient | None,
    line: LinePushClient | None,
    notify_initial: bool,
) -> None:
    active_targets = [target for target in config.targets if target.enabled]
    if not active_targets:
        raise RuntimeError("No active targets in configuration")

    next_run = {target.id: time.monotonic() for target in active_targets}

    while True:
        target = min(active_targets, key=lambda item: next_run[item.id])
        wait_sec = next_run[target.id] - time.monotonic()
        if wait_sec > 0:
            await asyncio.sleep(min(wait_sec, 0.5))
            continue

        try:
            delay = await process_target(
                config=config,
                context=context,
                target=target,
                state=state,
                sqlite_store=sqlite_store,
                run_id=run_id,
                telegram=telegram,
                discord=discord,
                line=line,
                notify_initial=notify_initial,
            )
        except Exception as exc:  # pragma: no cover - runtime safety
            error_text = str(exc).splitlines()[0][:220]
            print_status(f"[ERROR] {target.id} unhandled error in run_forever: {error_text}")
            sqlite_store.log_check_error(
                run_id=run_id,
                target=target,
                error=error_text,
            )
            if run_id is not None:
                sqlite_store.increment_worker_counters(run_id=run_id, check_count=1)
            delay = max(30.0, target.cooldown_sec)

        next_run[target.id] = time.monotonic() + delay
        await asyncio.sleep(max(0.1, config.runtime.global_request_gap_sec))


async def async_main(args: argparse.Namespace) -> None:
    config = load_config(args.config)
    state = StateStore(config.runtime.state_file)
    sqlite_store = SqliteStore(config.runtime.sqlite_file)
    sqlite_store.upsert_targets(config.targets)

    telegram = TelegramClient(
        token=config.telegram.token,
        chat_id=config.telegram.chat_id,
        dry_run=args.dry_run,
    )

    discord_webhook_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    discord = (
        DiscordWebhookClient(discord_webhook_url, dry_run=args.dry_run)
        if discord_webhook_url
        else None
    )

    line_channel_access_token = os.getenv("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
    line_user_id = os.getenv("LINE_USER_ID", "").strip()
    line = (
        LinePushClient(line_channel_access_token, line_user_id, dry_run=args.dry_run)
        if line_channel_access_token and line_user_id
        else None
    )

    active_targets = [target for target in config.targets if target.enabled]
    run_id: int | None = None
    run_status = "success"
    run_error: str | None = None

    try:
        run_id = sqlite_store.start_worker_run(
            mode="once" if args.once else "forever",
            target_count=len(active_targets),
        )
        async with async_playwright() as playwright:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=config.browser.user_data_dir,
                headless=config.browser.headless,
                locale="zh-TW",
                args=["--lang=zh-TW", "--disable-blink-features=AutomationControlled"],
            )

            try:
                context.set_default_navigation_timeout(config.browser.navigation_timeout_ms)
                context.set_default_timeout(config.browser.navigation_timeout_ms)

                if config.runtime.startup_message:
                    target_names = ", ".join(target.name for target in active_targets)
                    channels = "Telegram"
                    if discord:
                        channels += " + Discord"
                    if line is not None:
                        channels += " + LINE"
                    startup_text = (
                        "TicketBOT 監控已啟動\n"
                        f"模式: {'單次' if args.once else '持續'}\n"
                        f"目標數: {len(active_targets)}\n"
                        f"目標: {target_names}\n"
                        f"通知通道: {channels}"
                    )
                    await safe_send(telegram, discord, line, startup_text, "startup")

                if args.manual_verify:
                    if not active_targets:
                        raise RuntimeError("No active targets for manual verify")

                    page = await context.new_page()
                    target = active_targets[0]
                    await page.goto(target.url, wait_until="domcontentloaded")
                    print_status(
                        f"[INFO] Manual verify opened: {target.url}\n"
                        "[INFO] 在瀏覽器完成防機器人驗證（不必登入）後，回到這個終端按 Enter 繼續..."
                    )
                    await asyncio.to_thread(input)
                    await page.close()
                    print_status("[INFO] Manual verify done.")

                    if args.verify_only:
                        return

                if args.once:
                    await run_once(
                        config=config,
                        context=context,
                        state=state,
                        sqlite_store=sqlite_store,
                        run_id=run_id,
                        telegram=telegram,
                        discord=discord,
                        line=line,
                        notify_initial=args.notify_initial,
                    )
                else:
                    await run_forever(
                        config=config,
                        context=context,
                        state=state,
                        sqlite_store=sqlite_store,
                        run_id=run_id,
                        telegram=telegram,
                        discord=discord,
                        line=line,
                        notify_initial=args.notify_initial,
                    )
            finally:
                await context.close()
    except asyncio.CancelledError:
        run_status = "partial"
        run_error = "cancelled"
        raise
    except KeyboardInterrupt:
        run_status = "partial"
        run_error = "stopped by user"
        raise
    except Exception as exc:
        run_status = "failed"
        run_error = str(exc).splitlines()[0][:300]
        raise
    finally:
        if run_id is not None:
            sqlite_store.finish_worker_run(run_id=run_id, status=run_status, error=run_error)
        sqlite_store.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Tixcraft -> Telegram/Discord/LINE monitor")
    parser.add_argument(
        "--config",
        default="config/monitors.yaml",
        help="Path to YAML configuration file",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not send Telegram messages, print them instead",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one check cycle and exit",
    )
    parser.add_argument(
        "--notify-initial",
        action="store_true",
        help="Send notifications even when baseline state is not initialized",
    )
    parser.add_argument(
        "--manual-verify",
        action="store_true",
        help="Open one target in browser for manual anti-bot verification",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Use with --manual-verify to exit right after manual verification",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    try:
        asyncio.run(async_main(args))
    except KeyboardInterrupt:
        print_status("[INFO] stopped by user")


if __name__ == "__main__":
    main()













