from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from .models import MonitorTarget, ParsedOffer, Snapshot


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _offer_to_dict(offer: ParsedOffer) -> dict[str, str | int | None]:
    return {
        "area": offer.area,
        "price": offer.price,
        "quantity": offer.quantity,
        "raw_text": offer.raw_text,
        "key": offer.key,
    }


class SqliteStore:
    def __init__(self, db_path: str) -> None:
        path = Path(db_path).expanduser()
        if not path.is_absolute():
            path = (Path.cwd() / path).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = str(path)

        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS watches (
                  id TEXT PRIMARY KEY,
                  name TEXT NOT NULL,
                  url TEXT NOT NULL,
                  enabled INTEGER NOT NULL DEFAULT 1,
                  tags_json TEXT NOT NULL DEFAULT '[]',
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS worker_runs (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  mode TEXT NOT NULL,
                  status TEXT NOT NULL,
                  error TEXT,
                  started_at TEXT NOT NULL,
                  finished_at TEXT,
                  target_count INTEGER NOT NULL DEFAULT 0,
                  check_count INTEGER NOT NULL DEFAULT 0,
                  blocked_count INTEGER NOT NULL DEFAULT 0,
                  release_count INTEGER NOT NULL DEFAULT 0,
                  notification_success_count INTEGER NOT NULL DEFAULT 0,
                  notification_failed_count INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_worker_runs_started_at
                  ON worker_runs (started_at DESC);

                CREATE TABLE IF NOT EXISTS check_logs (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  run_id INTEGER,
                  watch_id TEXT NOT NULL,
                  checked_at TEXT NOT NULL,
                  status TEXT NOT NULL,
                  blocked_reason TEXT,
                  error TEXT,
                  http_status INTEGER,
                  offer_count INTEGER NOT NULL DEFAULT 0,
                  filtered_offer_count INTEGER NOT NULL DEFAULT 0,
                  available_offer_count INTEGER NOT NULL DEFAULT 0,
                  release_count INTEGER NOT NULL DEFAULT 0,
                  final_url TEXT,
                  snapshot_json TEXT,
                  FOREIGN KEY (watch_id) REFERENCES watches(id) ON DELETE CASCADE,
                  FOREIGN KEY (run_id) REFERENCES worker_runs(id) ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS idx_check_logs_watch_checked
                  ON check_logs (watch_id, checked_at DESC);

                CREATE TABLE IF NOT EXISTS notifications (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  run_id INTEGER,
                  watch_id TEXT NOT NULL,
                  channel TEXT NOT NULL,
                  message_type TEXT NOT NULL,
                  sent_at TEXT NOT NULL,
                  success INTEGER NOT NULL,
                  error TEXT,
                  payload TEXT NOT NULL,
                  FOREIGN KEY (watch_id) REFERENCES watches(id) ON DELETE CASCADE,
                  FOREIGN KEY (run_id) REFERENCES worker_runs(id) ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS idx_notifications_watch_sent
                  ON notifications (watch_id, sent_at DESC);
                """
            )
            self._conn.commit()

    def upsert_targets(self, targets: list[MonitorTarget]) -> None:
        now = _now_iso()
        rows = [
            (
                item.id,
                item.name,
                item.url,
                1 if item.enabled else 0,
                json.dumps(item.tags, ensure_ascii=False),
                now,
                now,
            )
            for item in targets
        ]
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO watches (
                  id, name, url, enabled, tags_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  name=excluded.name,
                  url=excluded.url,
                  enabled=excluded.enabled,
                  tags_json=excluded.tags_json,
                  updated_at=excluded.updated_at
                """,
                rows,
            )
            self._conn.commit()

    def start_worker_run(self, mode: str, target_count: int) -> int:
        now = _now_iso()
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO worker_runs (
                  mode, status, error, started_at, finished_at, target_count
                )
                VALUES (?, 'running', NULL, ?, NULL, ?)
                """,
                (mode, now, int(target_count)),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    def finish_worker_run(self, run_id: int, status: str, error: str | None = None) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE worker_runs
                SET status = ?, error = ?, finished_at = ?
                WHERE id = ?
                """,
                (status, error, _now_iso(), int(run_id)),
            )
            self._conn.commit()

    def increment_worker_counters(
        self,
        run_id: int,
        check_count: int = 0,
        blocked_count: int = 0,
        release_count: int = 0,
        notification_success_count: int = 0,
        notification_failed_count: int = 0,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE worker_runs
                SET check_count = check_count + ?,
                    blocked_count = blocked_count + ?,
                    release_count = release_count + ?,
                    notification_success_count = notification_success_count + ?,
                    notification_failed_count = notification_failed_count + ?
                WHERE id = ?
                """,
                (
                    int(check_count),
                    int(blocked_count),
                    int(release_count),
                    int(notification_success_count),
                    int(notification_failed_count),
                    int(run_id),
                ),
            )
            self._conn.commit()

    def log_check(
        self,
        run_id: int | None,
        target: MonitorTarget,
        snapshot: Snapshot,
        filtered_offers: list[ParsedOffer],
        releases: list[ParsedOffer],
        status: str,
        error: str | None = None,
    ) -> None:
        available_count = 0
        for offer in filtered_offers:
            if offer.quantity is None or offer.quantity > 0:
                available_count += 1

        payload = {
            "target": {"id": target.id, "name": target.name, "url": target.url},
            "snapshot": {
                "session_datetime": snapshot.session_datetime,
                "session_name": snapshot.session_name,
                "fetched_at": snapshot.fetched_at,
                "status_code": snapshot.status_code,
                "final_url": snapshot.final_url,
                "blocked": snapshot.blocked,
                "blocked_reason": snapshot.blocked_reason,
            },
            "offers": [_offer_to_dict(item) for item in snapshot.offers],
            "filtered_offers": [_offer_to_dict(item) for item in filtered_offers],
            "releases": [_offer_to_dict(item) for item in releases],
        }

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO check_logs (
                  run_id, watch_id, checked_at, status, blocked_reason, error,
                  http_status, offer_count, filtered_offer_count,
                  available_offer_count, release_count, final_url, snapshot_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(run_id) if run_id is not None else None,
                    target.id,
                    snapshot.fetched_at,
                    status,
                    snapshot.blocked_reason,
                    error,
                    snapshot.status_code,
                    len(snapshot.offers),
                    len(filtered_offers),
                    available_count,
                    len(releases),
                    snapshot.final_url,
                    json.dumps(payload, ensure_ascii=False),
                ),
            )
            self._conn.commit()

    def log_check_error(
        self,
        run_id: int | None,
        target: MonitorTarget,
        error: str,
    ) -> None:
        payload = {
            "target": {"id": target.id, "name": target.name, "url": target.url},
            "error": error,
        }
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO check_logs (
                  run_id, watch_id, checked_at, status, blocked_reason, error,
                  http_status, offer_count, filtered_offer_count,
                  available_offer_count, release_count, final_url, snapshot_json
                )
                VALUES (?, ?, ?, 'error', NULL, ?, NULL, 0, 0, 0, 0, NULL, ?)
                """,
                (
                    int(run_id) if run_id is not None else None,
                    target.id,
                    _now_iso(),
                    error,
                    json.dumps(payload, ensure_ascii=False),
                ),
            )
            self._conn.commit()

    def log_notification(
        self,
        run_id: int | None,
        target_id: str,
        channel: str,
        message_type: str,
        success: bool,
        error: str | None,
        payload: str,
    ) -> None:
        # Avoid storing very large text body in SQLite.
        limited_payload = payload[:5000]
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO notifications (
                  run_id, watch_id, channel, message_type, sent_at, success, error, payload
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(run_id) if run_id is not None else None,
                    target_id,
                    channel,
                    message_type,
                    _now_iso(),
                    1 if success else 0,
                    error,
                    limited_payload,
                ),
            )
            self._conn.commit()
