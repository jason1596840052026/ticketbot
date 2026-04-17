from __future__ import annotations

import asyncio
from typing import Iterable

import requests
from requests import RequestException


DISCORD_LIMIT = 2000


def split_message(text: str, chunk_size: int = 1800) -> Iterable[str]:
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


class DiscordWebhookClient:
    def __init__(self, webhook_url: str, dry_run: bool = False) -> None:
        self.webhook_url = webhook_url.strip()
        if not self.webhook_url:
            raise ValueError("Discord webhook URL is required")
        self.dry_run = dry_run

    def _post_chunk(self, text: str) -> None:
        payload = {"content": text}

        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                response = requests.post(self.webhook_url, json=payload, timeout=20)
                if response.status_code >= 400:
                    raise RuntimeError(
                        f"Discord webhook HTTP {response.status_code}: {response.text[:200]}"
                    )
                return
            except (RequestException, RuntimeError) as exc:
                last_error = exc
                if attempt < 3:
                    continue

        if last_error is not None:
            raise last_error

    async def send(self, text: str) -> None:
        if self.dry_run:
            print("[DRY-RUN][Discord]\n" + text + "\n")
            return

        for chunk in split_message(text):
            await asyncio.to_thread(self._post_chunk, chunk)
