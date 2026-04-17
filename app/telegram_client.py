from __future__ import annotations

import asyncio
from typing import Iterable

import requests
from requests import RequestException


TELEGRAM_LIMIT = 4096


def split_message(text: str, chunk_size: int = 3800) -> Iterable[str]:
    lines = text.splitlines() or [text]
    current: list[str] = []
    current_len = 0

    for line in lines:
        candidate_len = current_len + len(line) + 1
        if candidate_len <= chunk_size:
            current.append(line)
            current_len = candidate_len
            continue

        if current:
            yield "\n".join(current)

        if len(line) <= chunk_size:
            current = [line]
            current_len = len(line)
        else:
            for start in range(0, len(line), chunk_size):
                yield line[start : start + chunk_size]
            current = []
            current_len = 0

    if current:
        yield "\n".join(current)


class TelegramClient:
    def __init__(self, token: str, chat_id: str, dry_run: bool = False) -> None:
        self.token = token
        self.chat_id = chat_id
        self.dry_run = dry_run
        self.api_url = f"https://api.telegram.org/bot{token}/sendMessage"

    def _post_chunk(self, text: str) -> None:
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }

        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                response = requests.post(self.api_url, json=payload, timeout=20)
                response.raise_for_status()
                body = response.json()
                if not body.get("ok", False):
                    description = body.get("description", "unknown Telegram error")
                    raise RuntimeError(f"Telegram API error: {description}")
                return
            except (RequestException, RuntimeError) as exc:
                last_error = exc
                if attempt < 3:
                    continue

        if last_error is not None:
            raise last_error

    async def send(self, text: str) -> None:
        if self.dry_run:
            print("[DRY-RUN][Telegram]\n" + text + "\n")
            return

        for chunk in split_message(text):
            await asyncio.to_thread(self._post_chunk, chunk)
