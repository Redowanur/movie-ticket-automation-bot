"""Tiny SQLite store: dedupe events and remember active seat holds."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.config import Config


class State:
    def __init__(self, path: Path):
        self.path = path
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    movie_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    ref TEXT NOT NULL DEFAULT '',
                    first_seen TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (movie_id, event_type, ref)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS holds (
                    show_id TEXT PRIMARY KEY,
                    ticket_id TEXT NOT NULL,
                    seat_ids TEXT NOT NULL,
                    seat_labels TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

    def mark_event(self, movie_id: str, event_type: str, ref: str = "") -> bool:
        """Return True only the first time this event is seen."""
        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT OR IGNORE INTO events (movie_id, event_type, ref)
                   VALUES (?, ?, ?)""",
                (movie_id, event_type, ref),
            )
            return cursor.rowcount == 1

    def has_event(self, movie_id: str, event_type: str, ref: str = "") -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """SELECT 1 FROM events WHERE movie_id=? AND event_type=? AND ref=?""",
                (movie_id, event_type, ref),
            ).fetchone()
        return row is not None

    def save_hold(
        self,
        show_id: str,
        ticket_id: str,
        seat_ids: list[str],
        seat_labels: list[str],
        expires_at: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO holds
                   (show_id, ticket_id, seat_ids, seat_labels, expires_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(show_id) DO UPDATE SET
                     ticket_id=excluded.ticket_id,
                     seat_ids=excluded.seat_ids,
                     seat_labels=excluded.seat_labels,
                     expires_at=excluded.expires_at,
                     updated_at=CURRENT_TIMESTAMP""",
                (
                    show_id,
                    ticket_id,
                    json.dumps(seat_ids),
                    json.dumps(seat_labels),
                    expires_at,
                ),
            )

    def holds(self) -> list[dict[str, object]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM holds").fetchall()
        return [
            {
                "show_id": row[0],
                "ticket_id": row[1],
                "seat_ids": json.loads(row[2]),
                "seat_labels": json.loads(row[3]),
                "expires_at": row[4],
            }
            for row in rows
        ]

    def delete_hold(self, show_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM holds WHERE show_id=?", (show_id,))


def from_config(config: Config) -> State:
    return State(config.db_path)
