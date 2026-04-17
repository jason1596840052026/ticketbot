from __future__ import annotations

import asyncio
from typing import Iterable

import requests
from requests import RequestException


LINE_TEXT_LIMIT = 5000


def split_message(text: str, chunk_size: int = 4500) -> Iterable[str]:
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


class LinePushClient:
    def __init__(self, channel_access_token: str, user_id: str, dry_run: bool = False) -> None:
        self.channel_access_token = channel_access_token.strip()
        self.user_id = user_id.strip()
        if not self.channel_access_token:
            raise ValueError("LINE channel access token is required")
        if not self.user_id:
            raise ValueError("LINE user id is required")
        self.dry_run = dry_run
        self.api_url = "https://api.line.me/v2/bot/message/push"

    def _post_chunk(self, text: str) -> None:
        payload = {
            "to": self.user_id,
            "messages": [{"type": "text", "text": text}],
        }
        headers = {
            "Authorization": f"Bearer {self.channel_access_token}",
            "Content-Type": "application/json",
        }

        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                response = requests.post(
                    self.api_url,
                    json=payload,
                    headers=headers,
                    timeout=20,
                )
                if response.status_code >= 400:
                    raise RuntimeError(
                        f"LINE push HTTP {response.status_code}: {response.text[:200]}"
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
            print("[DRY-RUN][LINE]\n" + text + "\n")
            return

        for chunk in split_message(text):
            await asyncio.to_thread(self._post_chunk, chunk)
