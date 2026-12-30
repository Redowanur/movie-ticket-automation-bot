"""Runtime control channel shared with the management UI.

The UI writes ``target.json`` (which movie to chase, date, seats, branch order,
enable/pause) into the state directory; the bot reloads it whenever its mtime
changes, so retargeting needs no restart. The bot writes ``status.json`` after
every poll so the UI can show what it is doing. Removing ``target.json``
reverts to the values from ``.env``.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Config

logger = logging.getLogger(__name__)

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FIELDS = ("movie_id", "movie_slug", "movie_title", "target_date", "ticket_count",
           "auto_lock", "branch_slugs", "enabled", "armed_at")


def _atomic_write(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str))
    os.replace(tmp, path)


class Control:
    def __init__(self, config: Config):
        self.config = config
        self.defaults = {name: getattr(config, name) for name in _FIELDS}
        self.source = "env"
        self._mtime: float | None = None  # None = never looked
        self._last_status = 0.0

    def _mtime_now(self) -> float:
        try:
            return self.config.target_file.stat().st_mtime
        except OSError:
            return 0.0

    def refresh(self) -> bool:
        """Apply target.json if it changed. Returns True when the target changed."""
        mtime = self._mtime_now()
        if mtime == self._mtime:
            return False
        self._mtime = mtime
        before = (self.config.movie_id, self.config.target_date, self.config.armed_at)
        if not mtime:
            for name, value in self.defaults.items():
                setattr(self.config, name, value)
            self.source = "env"
        else:
            try:
                data = json.loads(self.config.target_file.read_text())
            except (OSError, ValueError) as exc:
                logger.warning("target.json unreadable, keeping current target: %s", exc)
                return False
            self._apply(data)
            self.source = "ui"
        after = (self.config.movie_id, self.config.target_date, self.config.armed_at)
        logger.info("Target (%s): %s on %s, enabled=%s", self.source, self.config.movie_title,
                    self.config.target_date, self.config.enabled)
        return before != after

    def _apply(self, data: dict[str, Any]) -> None:
        c = self.config
        movie_id = str(data.get("movieId") or "").strip()
        if movie_id:
            c.movie_id = movie_id
            c.movie_slug = str(data.get("slug") or "")
            c.movie_title = str(data.get("title") or c.movie_title)
        date = str(data.get("targetDate") or "")
        if _DATE.match(date):
            c.target_date = date
        try:
            c.ticket_count = min(10, max(1, int(data.get("ticketCount", c.ticket_count))))
        except (TypeError, ValueError):
            pass
        if "autoLock" in data:
            c.auto_lock = bool(data["autoLock"])
        if isinstance(data.get("branchSlugs"), list):
            c.branch_slugs = [str(x) for x in data["branchSlugs"] if x]
        c.enabled = bool(data.get("enabled", True))
        c.armed_at = str(data.get("armedAt") or "")

    def write_status(self, status: dict[str, Any], *, min_interval: float = 1.0) -> None:
        import time

        now = time.monotonic()
        if now - self._last_status < min_interval:
            return
        self._last_status = now
        c = self.config
        status = {
            "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "pid": os.getpid(),
            "source": self.source,
            "enabled": c.enabled,
            "dryRun": c.dry_run,
            "target": {
                "movieId": c.movie_id, "title": c.movie_title, "targetDate": c.target_date,
                "ticketCount": c.ticket_count, "autoLock": c.auto_lock,
                "branchSlugs": c.branch_slugs, "armedAt": c.armed_at,
            },
            "pollInterval": c.poll_interval,
            **status,
        }
        try:
            _atomic_write(c.status_file, status)
        except OSError as exc:
            logger.debug("status write failed: %s", exc)
