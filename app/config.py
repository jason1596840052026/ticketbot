from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from .models import BrowserSettings, MonitorTarget, RuntimeSettings, TelegramSettings


@dataclass(slots=True)
class AppConfig:
    telegram: TelegramSettings
    browser: BrowserSettings
    runtime: RuntimeSettings
    targets: list[MonitorTarget]


def _as_float(value: Any, default: float) -> float:
    if value is None:
        return default
    return float(value)


def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _as_int_list(value: Any) -> list[int]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    result: list[int] = []
    for item in values:
        try:
            parsed = int(str(item).replace(",", "").strip())
        except ValueError:
            continue
        if parsed > 0:
            result.append(parsed)
    return sorted(set(result))


def _as_text_list(value: Any) -> list[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    result: list[str] = []
    for item in values:
        text = str(item).strip()
        if text:
            result.append(text)
    return result


def _resolve_path(path_text: str) -> str:
    path = Path(path_text).expanduser()
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    return str(path)


def _required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value


def _load_env(config_path: str) -> None:
    config_file = Path(config_path).expanduser().resolve()
    candidates = [
        Path.cwd() / ".env",
        config_file.parent / ".env",
        config_file.parent.parent / ".env",
    ]

    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if candidate.exists():
            load_dotenv(dotenv_path=candidate, override=True)


def load_config(config_path: str) -> AppConfig:
    _load_env(config_path)

    raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}

    telegram_raw = raw.get("telegram", {})
    token_env = telegram_raw.get("token_env", "TG_BOT_TOKEN")
    chat_id_env = telegram_raw.get("chat_id_env", "TG_CHAT_ID")
    telegram = TelegramSettings(
        token=_required_env(token_env),
        chat_id=_required_env(chat_id_env),
    )

    browser_raw = raw.get("browser", {})
    browser = BrowserSettings(
        headless=_as_bool(browser_raw.get("headless"), False),
        user_data_dir=_resolve_path(browser_raw.get("user_data_dir", ".browser_profile")),
        navigation_timeout_ms=int(browser_raw.get("navigation_timeout_ms", 25000)),
        extra_wait_ms=int(browser_raw.get("extra_wait_ms", 4500)),
    )

    runtime_raw = raw.get("runtime", {})
    runtime = RuntimeSettings(
        global_request_gap_sec=_as_float(runtime_raw.get("global_request_gap_sec"), 3.0),
        state_file=_resolve_path(runtime_raw.get("state_file", "state/monitor_state.json")),
        sqlite_file=_resolve_path(
            runtime_raw.get("sqlite_file", "state/monitor_records.sqlite3")
        ),
        startup_message=_as_bool(runtime_raw.get("startup_message"), True),
    )

    defaults = raw.get("defaults", {})
    default_interval = _as_float(defaults.get("interval_sec"), 12.0)
    default_jitter = _as_float(defaults.get("jitter_sec"), 2.0)
    default_cooldown = _as_float(defaults.get("cooldown_sec"), 120.0)

    target_list: list[MonitorTarget] = []
    seen_ids: set[str] = set()

    for item in raw.get("targets", []):
        target_id = str(item.get("id", "")).strip()
        if not target_id:
            raise ValueError("Each target needs an id")
        if target_id in seen_ids:
            raise ValueError(f"Duplicate target id: {target_id}")

        target = MonitorTarget(
            id=target_id,
            name=str(item.get("name", target_id)).strip(),
            url=str(item.get("url", "")).strip(),
            interval_sec=_as_float(item.get("interval_sec"), default_interval),
            jitter_sec=_as_float(item.get("jitter_sec"), default_jitter),
            cooldown_sec=_as_float(item.get("cooldown_sec"), default_cooldown),
            enabled=_as_bool(item.get("enabled"), True),
            tags=_as_text_list(item.get("tags")),
            include_prices=_as_int_list(item.get("include_prices")),
            exclude_prices=_as_int_list(item.get("exclude_prices")),
            include_area_keywords=_as_text_list(item.get("include_area_keywords")),
            exclude_area_keywords=_as_text_list(item.get("exclude_area_keywords")),
        )

        if not target.url.startswith("http"):
            raise ValueError(f"Target {target_id} has invalid URL: {target.url}")

        target_list.append(target)
        seen_ids.add(target_id)

    if not target_list:
        raise ValueError("No monitoring targets found in config")

    return AppConfig(
        telegram=telegram,
        browser=browser,
        runtime=runtime,
        targets=target_list,
    )
