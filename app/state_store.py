from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


class StateStore:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = {"targets": {}}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            self._data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self._data = {"targets": {}}

    def save(self) -> None:
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)

    def _target(self, target_id: str) -> dict[str, Any]:
        targets = self._data.setdefault("targets", {})
        target = targets.setdefault(target_id, {})
        return target

    def is_initialized(self, target_id: str) -> bool:
        return bool(self._target(target_id).get("initialized", False))

    def get_offer_map(self, target_id: str) -> dict[str, int | None]:
        raw_map = self._target(target_id).get("offers", {})
        normalized: dict[str, int | None] = {}
        for key, value in raw_map.items():
            if value is None:
                normalized[key] = None
            else:
                try:
                    normalized[key] = int(value)
                except (TypeError, ValueError):
                    normalized[key] = None
        return normalized

    def was_blocked_notified(self, target_id: str) -> bool:
        return bool(self._target(target_id).get("blocked_notified", False))

    def set_blocked_notified(self, target_id: str, value: bool) -> None:
        target = self._target(target_id)
        target["blocked_notified"] = bool(value)
        target["updated_at"] = datetime.now().isoformat(timespec="seconds")

    def get_blocked_streak(self, target_id: str) -> int:
        raw = self._target(target_id).get("blocked_streak", 0)
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return 0

    def set_blocked_streak(self, target_id: str, streak: int) -> None:
        target = self._target(target_id)
        target["blocked_streak"] = max(0, int(streak))
        target["updated_at"] = datetime.now().isoformat(timespec="seconds")

    def update_snapshot_state(self, target_id: str, offers: dict[str, int | None]) -> None:
        target = self._target(target_id)
        target["offers"] = offers
        target["initialized"] = True
        target["updated_at"] = datetime.now().isoformat(timespec="seconds")
