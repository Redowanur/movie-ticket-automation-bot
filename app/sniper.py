"""Authenticated seat locking and checkout hand-off.

The bot never stores a password. It reuses a browser session cookie (exported
once after a manual sign-in) and exchanges it for short-lived Bearer tokens via
``GET /api/auth/token`` on starcineplex.com.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.api import KicholeAPI
from app.config import Config
from app.models import Show
from app.seats import SeatChoice
from app.state import State

logger = logging.getLogger(__name__)


class SessionExpired(RuntimeError):
    pass


def parse_expiry(value: str) -> datetime | None:
    """Parse an ISO-8601 timestamp (Z or offset; naive means UTC)."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _parse_cookie_header(value: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in value.split(";"):
        name, sep, val = part.strip().partition("=")
        if sep and name:
            out[name] = val
    return out


def load_cookies(config: Config) -> dict[str, str]:
    if config.session_cookie:
        return _parse_cookie_header(config.session_cookie)
    if not config.session_file.exists():
        return {}
    try:
        data = json.loads(config.session_file.read_text())
    except (OSError, ValueError) as exc:
        logger.warning("Could not read session file: %s", exc)
        return {}
    if isinstance(data, str):
        return _parse_cookie_header(data)
    if isinstance(data, dict):
        if data.get("cookie"):
            return _parse_cookie_header(str(data["cookie"]))
        cookies = data.get("cookies", [])
    else:
        cookies = data
    return {c["name"]: c["value"] for c in cookies if c.get("name")}


class AuthSession:
    """Session cookie -> Bearer token, kept warm in the background.

    ``keep_warm`` refreshes the token every ``TOKEN_REFRESH_INTERVAL`` so the
    lock call never pays a token round-trip, re-persists cookies the site
    re-issues, and picks up a replaced ``.session.json`` without a restart.
    """

    def __init__(self, api: KicholeAPI, config: Config):
        self.api = api
        self.config = config
        self.cookies = load_cookies(config)
        self._file_mtime = self._mtime()
        self._token = ""
        self._token_at = 0.0
        self.expired = False

    def _mtime(self) -> float:
        try:
            return self.config.session_file.stat().st_mtime
        except OSError:
            return 0.0

    @property
    def cookie(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self.cookies.items())

    @property
    def available(self) -> bool:
        return bool(self.cookies)

    def reload_if_changed(self) -> bool:
        """Adopt a newer session file (e.g. re-login copied over by the user)."""
        if self.config.session_cookie:
            return False
        mtime = self._mtime()
        if mtime and mtime != self._file_mtime:
            self._file_mtime = mtime
            fresh = load_cookies(self.config)
            if fresh:
                self.cookies = fresh
                self._token = ""
                logger.info("Session file changed; reloaded %d cookies", len(fresh))
                return True
        return False

    def _persist(self) -> None:
        if self.config.session_cookie:
            return
        try:
            tmp = self.config.session_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"cookies": [{"name": k, "value": v} for k, v in self.cookies.items()]}, indent=2)
            )
            tmp.replace(self.config.session_file)
            self._file_mtime = self._mtime()
        except OSError as exc:
            logger.debug("could not persist session: %s", exc)

    async def token(self, force: bool = False) -> str:
        if not self.available:
            raise SessionExpired("no session cookie configured")
        if self._token and not force and time.monotonic() - self._token_at < 45:
            return self._token
        try:
            token, renewed = await self.api.access_token(self.cookie)
        except PermissionError as exc:
            self._token = ""
            raise SessionExpired(str(exc)) from exc
        self._token, self._token_at = token, time.monotonic()
        if renewed and any(self.cookies.get(k) != v for k, v in renewed.items()):
            self.cookies.update(renewed)
            self._persist()
        return self._token

    async def keep_warm(self, stop: asyncio.Event, notify) -> None:
        """Background loop: stay signed in and flag/clear expiry via ``notify``."""
        while not stop.is_set():
            if self.available or self.reload_if_changed():
                try:
                    await self.token(force=True)
                    if self.expired:
                        self.expired = False
                        await notify("Session restored — seat locking is active again.")
                except SessionExpired:
                    # Maybe the user already dropped in a fresh session file.
                    if self.reload_if_changed():
                        continue
                    if not self.expired:
                        self.expired = True
                        await notify("Session expired — sign in again and replace state/.session.json.")
                except Exception as exc:  # noqa: BLE001 - transient network error
                    logger.debug("token refresh failed: %s", exc)
            else:
                self.reload_if_changed()
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.config.token_refresh_interval)
            except TimeoutError:
                pass


class Sniper:
    def __init__(self, api: KicholeAPI, config: Config, auth: AuthSession, state: State):
        self.api = api
        self.config = config
        self.auth = auth
        self.state = state

    def has_active_hold(self) -> bool:
        """True while we hold seats that have not yet expired."""
        now = datetime.now(timezone.utc)
        for hold in self.state.holds():
            expiry = parse_expiry(str(hold["expires_at"]))
            if expiry and expiry > now:
                return True
        return False

    async def lock(self, show: Show, choice: SeatChoice) -> dict[str, Any]:
        token = await self.auth.token()
        ticket_id = str(uuid.uuid4())
        result = await self.api.lock_seats(show.id, choice.seat_ids, token, ticket_id)
        expires_at = str(result.get("expiresAt") or result.get("ExpiresAt") or "")
        if not expires_at:
            raise RuntimeError("lock response had no expiresAt")
        self.state.save_hold(show.id, ticket_id, choice.seat_ids, choice.seat_labels, expires_at)
        logger.info("Locked %s for show %s until %s", choice.labels, show.id, expires_at)
        return {
            "show_id": show.id,
            "ticket_id": ticket_id,
            "seat_ids": choice.seat_ids,
            "seat_labels": choice.seat_labels,
            "expires_at": expires_at,
        }

    async def extend_holds(self) -> list[str]:
        """Extend every active hold. Returns messages worth reporting."""
        messages: list[str] = []
        for hold in self.state.holds():
            expires_at = str(hold["expires_at"])
            expiry = parse_expiry(expires_at)
            if expiry is None:
                continue
            remaining = (expiry - datetime.now(timezone.utc)).total_seconds()
            # Extend early enough that the next check (one interval away) is still in time.
            if remaining > self.config.lock_extend_interval + 30:
                continue
            show_id = str(hold["show_id"])
            try:
                token = await self.auth.token()
                result = await self.api.extend_lock(
                    show_id,
                    list(hold["seat_ids"]),  # type: ignore[arg-type]
                    token,
                    str(hold["ticket_id"]),
                )
                new_expiry = str(result.get("extendedUntil") or result.get("ExtendedUntil") or "")
                if new_expiry:
                    self.state.save_hold(
                        show_id,
                        str(hold["ticket_id"]),
                        list(hold["seat_ids"]),  # type: ignore[arg-type]
                        list(hold["seat_labels"]),  # type: ignore[arg-type]
                        new_expiry,
                    )
                    messages.append(f"Extended hold for {', '.join(hold['seat_labels'])} until {new_expiry}")
                else:
                    messages.append(f"Could not extend hold for {', '.join(hold['seat_labels'])}")
            except (SessionExpired, PermissionError, httpx.HTTPStatusError) as exc:
                # Definitive failure (auth or the site refused): the hold is gone.
                self.state.delete_hold(show_id)
                messages.append(f"Lost hold on show {show_id}: {exc}")
            except Exception as exc:  # noqa: BLE001 - transient (timeout etc.): retry next cycle
                logger.warning("extend failed, will retry: %s", exc)
        return messages

    @staticmethod
    def checkout_payload(hold: dict[str, Any]) -> dict[str, Any]:
        """The sessionStorage payload the site's checkout page reads."""
        return {
            "showId": hold["show_id"],
            "seatIds": hold["seat_ids"],
            "seatLabels": hold["seat_labels"],
            "lockTicketId": hold["ticket_id"],
            "holdExpiresAt": hold["expires_at"],
        }

    def prepare_checkout_file(self, hold: dict[str, Any]) -> Path:
        path = Path(".checkout.json")
        path.write_text(json.dumps(self.checkout_payload(hold)))
        return path

    async def handoff_to_checkout(self, hold: dict[str, Any]) -> None:
        """Optionally open a signed-in browser at /checkout with seats held."""
        if not self.config.auto_open_checkout:
            return
        self.prepare_checkout_file(hold)
        try:
            proc = await asyncio.create_subprocess_exec(
                "python3",
                "tools/open_checkout.py",
                str(self.config.browser_profile),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            logger.info("Checkout browser launched (pid=%d)", proc.pid)
        except OSError as exc:
            logger.warning("Could not launch checkout browser: %s", exc)
