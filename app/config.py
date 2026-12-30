"""Configuration loaded from environment / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _list(name: str) -> list[str]:
    raw = os.getenv(name, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass
class Config:
    # Public Kichole gateway (no auth needed for catalog + inventory reads).
    api_base: str = field(default_factory=lambda: os.getenv("API_BASE", "https://api.kichole.com"))
    site_base: str = field(default_factory=lambda: os.getenv("SITE_BASE", "https://starcineplex.com"))

    # Target movie.
    movie_id: str = field(
        default_factory=lambda: os.getenv("TARGET_MOVIE_ID", "644a3bb9-0dca-4b45-87b4-f86c90936dc5")
    )
    movie_slug: str = field(default_factory=lambda: os.getenv("TARGET_SLUG", "avengers-doomsday"))
    movie_title: str = field(default_factory=lambda: os.getenv("TARGET_TITLE", "Avengers: Doomsday"))
    target_date: str = field(default_factory=lambda: os.getenv("TARGET_DATE", "2026-12-18"))

    # Show preference. Empty lists mean "no preference".
    branch_ids: list[str] = field(default_factory=lambda: _list("PREFERRED_BRANCH_IDS"))
    branch_slugs: list[str] = field(default_factory=lambda: _list("PREFERRED_BRANCH_SLUGS"))
    show_times: list[str] = field(default_factory=lambda: _list("PREFERRED_TIMES"))
    formats: list[str] = field(default_factory=lambda: _list("PREFERRED_FORMATS") or ["2D"])
    languages: list[str] = field(default_factory=lambda: _list("PREFERRED_LANGUAGES"))

    # Seat preference.
    ticket_count: int = field(default_factory=lambda: _int("TICKET_COUNT", 2))
    category_order: list[str] = field(
        default_factory=lambda: _list("SEAT_CATEGORY_ORDER")
        or ["premium", "semi-recliner", "recliner", "vip", "standard", "regular", "couple", "royal"]
    )
    row_target: float = field(default_factory=lambda: _float("SEAT_ROW_TARGET", 0.62))
    column_target: float = field(default_factory=lambda: _float("SEAT_COLUMN_TARGET", 0.5))

    # Timing. Polling is deliberately aggressive but bounded.
    poll_interval: float = field(default_factory=lambda: _float("POLL_INTERVAL", 2.0))
    error_backoff: float = field(default_factory=lambda: _float("ERROR_BACKOFF", 5.0))
    keepalive_interval: float = field(default_factory=lambda: _float("KEEPALIVE_INTERVAL", 20.0))
    availability_interval: float = field(default_factory=lambda: _float("AVAILABILITY_INTERVAL", 1.0))
    heartbeat_hours: float = field(default_factory=lambda: _float("HEARTBEAT_HOURS", 12.0))

    # Telegram.
    telegram_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    telegram_chat_id: str = field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", ""))
    telegram_mention: str = field(default_factory=lambda: os.getenv("TELEGRAM_MENTION", ""))
    # Only two Telegram messages by default (tickets available, seats locked).
    # VERBOSE_NOTIFY=true re-enables start/stop, heartbeat and progress messages.
    verbose_notify: bool = field(default_factory=lambda: _bool("VERBOSE_NOTIFY", False))
    loud_alert_repeats: int = field(default_factory=lambda: _int("LOUD_ALERT_REPEATS", 1))
    loud_alert_interval: float = field(default_factory=lambda: _float("LOUD_ALERT_INTERVAL", 1.5))

    # Authenticated sniping (optional but recommended on release day).
    session_cookie: str = field(default_factory=lambda: os.getenv("SESSION_COOKIE", ""))
    session_file: Path = field(
        default_factory=lambda: Path(os.getenv("SESSION_FILE", ".session.json"))
    )
    auto_lock: bool = field(default_factory=lambda: _bool("AUTO_LOCK", True))
    hold_minutes: int = field(default_factory=lambda: _int("HOLD_MINUTES", 15))
    token_refresh_interval: float = field(default_factory=lambda: _float("TOKEN_REFRESH_INTERVAL", 30.0))
    lock_retries: int = field(default_factory=lambda: _int("LOCK_RETRIES", 4))
    lock_timeout: float = field(default_factory=lambda: _float("LOCK_TIMEOUT", 4.0))
    lock_extend_interval: float = field(default_factory=lambda: _float("LOCK_EXTEND_INTERVAL", 90.0))
    browser_profile: Path = field(
        default_factory=lambda: Path(os.getenv("BROWSER_PROFILE", ".browser-profile"))
    )
    auto_open_checkout: bool = field(default_factory=lambda: _bool("AUTO_OPEN_CHECKOUT", False))

    # Runtime control by the management UI (see app/control.py).
    enabled: bool = True
    armed_at: str = ""
    target_file: Path = field(
        default_factory=lambda: Path(
            os.getenv("TARGET_FILE", str(Path(os.getenv("DB_PATH", "bot.db")).parent / "target.json"))
        )
    )
    status_file: Path = field(
        default_factory=lambda: Path(
            os.getenv("STATUS_FILE", str(Path(os.getenv("DB_PATH", "bot.db")).parent / "status.json"))
        )
    )

    # Misc.
    db_path: Path = field(default_factory=lambda: Path(os.getenv("DB_PATH", "bot.db")))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").upper())
    dry_run: bool = field(default_factory=lambda: _bool("DRY_RUN", False))

    @property
    def on_sale_url(self) -> str:
        return f"{self.api_base}/catalog/api/movies?listing=on-sale"

    @property
    def coming_soon_url(self) -> str:
        return f"{self.api_base}/catalog/api/movies?listing=coming-soon"

    @property
    def venues_url(self) -> str:
        return f"{self.api_base}/catalog/api/venues"

    @property
    def shows_url(self) -> str:
        return f"{self.api_base}/inventory/api/shows"

    def show_url(self, show_id: str) -> str:
        return f"{self.api_base}/inventory/api/shows/{show_id}"

    def availability_url(self, show_id: str) -> str:
        return f"{self.api_base}/inventory/api/shows/{show_id}/availability"

    def seat_map_url(self, seat_map_id: str) -> str:
        return f"{self.api_base}/inventory/api/seat-maps/{seat_map_id}"

    def lock_url(self, show_id: str, kind: str = "lock") -> str:
        return f"{self.api_base}/ticketing/api/shows/{show_id}/{kind}-seats"

    def extend_url(self, show_id: str, kind: str = "extend") -> str:
        return f"{self.api_base}/ticketing/api/shows/{show_id}/{kind}-lock"

    @property
    def auth_token_url(self) -> str:
        return f"{self.site_base}/api/auth/token"

    def seat_page_url(self, show_id: str) -> str:
        return f"{self.site_base}/shows/{show_id}/seats"

    def checkout_url(self) -> str:
        return f"{self.site_base}/checkout?lang=en"

    def validate(self) -> None:
        missing = []
        if not self.telegram_token:
            missing.append("TELEGRAM_BOT_TOKEN")
        if not self.telegram_chat_id:
            missing.append("TELEGRAM_CHAT_ID")
        if missing:
            raise SystemExit("Missing required env var(s): " + ", ".join(missing))


CONFIG = Config()
