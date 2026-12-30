"""The polling state machine: detect -> choose -> hold -> notify."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import time

from app.api import KicholeAPI
from app.config import Config
from app.control import Control
from app.models import Availability, Movie, Show, Venue
from app.notifier import Notifier
from app.seats import choose_seats, price_of
from app.sniper import AuthSession, SessionExpired, Sniper
from app.state import State

logger = logging.getLogger(__name__)


class Monitor:
    def __init__(
        self,
        api: KicholeAPI,
        notifier: Notifier,
        auth: AuthSession,
        sniper: Sniper,
        state: State,
        config: Config,
    ):
        self.api = api
        self.notifier = notifier
        self.auth = auth
        self.sniper = sniper
        self.state = state
        self.config = config
        self.venues: dict[str, Venue] = {}
        self.movie: Movie | None = None
        self.last_availability: dict[str, float] = {}
        self.last_seat_signature: dict[str, str] = {}
        self._available_task: asyncio.Task | None = None
        self.last_heartbeat = time.monotonic()
        self.session_warning_sent = False
        self.control = Control(config)
        self.stats: dict = {}
        self.last_error = ""

    async def bootstrap(self) -> None:
        self.venues = await self.api.venues()
        for listing in ("on-sale", "coming-soon"):
            for movie in await self.api.movies(listing):
                if movie.id == self.config.movie_id or movie.slug == self.config.movie_slug:
                    self.movie = movie
                    break
            if self.movie:
                break
        await self.api.warmup()
        logger.info(
            "Bootstrapped: %d venues; target movie in %s",
            len(self.venues),
            "catalog" if self.movie else "no listing yet",
        )

    def _venue_name(self, show: Show) -> str:
        venue = self.venues.get(show.venue_id)
        if venue:
            return venue.name
        return show.venue_id[:8]

    def _show_sort_key(self, show: Show) -> tuple[int, int, int, str]:
        branch_rank = len(self.config.branch_ids) + 1
        for idx, branch_id in enumerate(self.config.branch_ids):
            if show.venue_id == branch_id:
                branch_rank = idx
                break
        for idx, slug in enumerate(self.config.branch_slugs):
            venue = self.venues.get(show.venue_id)
            if venue and venue.slug == slug:
                branch_rank = min(branch_rank, idx + len(self.config.branch_ids))
                break
        time_rank = len(self.config.show_times) + 1
        for idx, wanted in enumerate(self.config.show_times):
            if show.time.startswith(wanted):
                time_rank = idx
                break
        format_rank = len(self.config.formats) + 1
        for idx, wanted in enumerate(self.config.formats):
            if show.format.lower() == wanted.lower():
                format_rank = idx
                break
        return (branch_rank, time_rank, format_rank, show.time)

    async def run(self, stop: asyncio.Event) -> None:
        await self.bootstrap()
        next_tick = time.monotonic()
        while not stop.is_set():
            tick_started = time.perf_counter()
            try:
                if self.control.refresh():
                    self._on_retarget()
                if self.config.enabled:
                    await self._tick()
                    self.last_error = ""
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.exception("Poll failed: %s", exc)
                self.last_error = f"{type(exc).__name__}: {exc}"[:200]
                self._publish_status(tick_started)
                await asyncio.sleep(self.config.error_backoff)
                next_tick = time.monotonic()
            else:
                self._publish_status(tick_started)

            now = time.monotonic()
            next_tick += self.config.poll_interval
            if next_tick < now:
                next_tick = now
            try:
                await asyncio.wait_for(stop.wait(), timeout=max(0, next_tick - now))
            except TimeoutError:
                pass

    def _on_retarget(self) -> None:
        """The UI picked a different movie/date: forget per-target caches."""
        self.movie = None
        self.last_availability.clear()
        self.last_seat_signature.clear()
        self.stats = {}

    def _publish_status(self, tick_started: float) -> None:
        self.control.write_status({
            "lastTickMs": round((time.perf_counter() - tick_started) * 1000),
            "stats": self.stats,
            "lastError": self.last_error,
            "session": {"available": self.auth.available, "expired": bool(getattr(self.auth, "expired", False))},
            "holds": self.state.holds(),
            "requests": self.api.request_count,
            "latencyMs": {k.rsplit("/", 1)[-1]: round(v) for k, v in self.api.last_latency.items()},
        })

    async def _heartbeat(self) -> None:
        elapsed = (time.monotonic() - self.last_heartbeat) / 3600
        if elapsed < self.config.heartbeat_hours:
            return
        self.last_heartbeat = time.monotonic()
        latency = ", ".join(f"{k.split('/')[-1]}={v:.0f}ms" for k, v in self.api.last_latency.items())
        await self.notifier.info(
            f"Doomsday bot alive · requests={self.api.request_count} · {latency}"
        )

    async def _tick(self) -> None:
        on_sale, shows = await asyncio.gather(
            self.api.movies("on-sale"),
            self.api.target_shows(),
        )

        # Signal 1: the movie moved to "on-sale".
        for movie in on_sale:
            if movie.id == self.config.movie_id or movie.slug == self.config.movie_slug:
                self.movie = movie
                if self.state.mark_event(movie.id, "on-sale") and self.config.verbose_notify:
                    await self.notifier.alert(
                        f"<b>{html.escape(self.config.movie_title.upper())} IS ON SALE</b>\n"
                        "Detected in <code>listing=on-sale</code>.\n"
                        f'<a href="{self.config.site_base}/showtimes">Open Star Cineplex</a>'
                    )
                break

        # Signal 2: actual shows for the target date.
        dated = [s for s in shows if s.date == self.config.target_date]
        self.stats = {"shows": len(shows), "onDate": len(dated), "sellable": 0, "bestSeat": None}
        if dated and self.state.mark_event(self.config.movie_id, "date-has-shows") and self.config.verbose_notify:
            await self.notifier.alert(
                f"<b>Shows published for {html.escape(self.config.target_date)}</b>\n"
                f"Count: {len(dated)}"
            )

        new_shows = [
            show for show in dated
            if self.state.mark_event(self.config.movie_id, "show-created", show.id)
        ]
        if new_shows:
            # One message, not one per show: 40+ shows can appear at once and
            # Telegram rate-limits bursts.
            lines = [
                f"{self._venue_name(s)} {s.time} {s.format} ({s.available_seats}/{s.total_seats})"
                for s in sorted(new_shows, key=self._show_sort_key)[:15]
            ]
            extra = f"\n…and {len(new_shows) - 15} more" if len(new_shows) > 15 else ""
            await self.notifier.info(f"{len(new_shows)} new show(s):\n" + "\n".join(lines) + extra)

        sellable = [
            s for s in dated
            if s.is_sellable and s.available_seats >= self.config.ticket_count
        ]
        self.stats["sellable"] = len(sellable)
        if not sellable:
            await self._heartbeat()
            return

        # Check the top few candidate shows in parallel over one HTTP/2
        # connection, then pick the best one whose online window is open.
        candidates = sorted(sellable, key=self._show_sort_key)[:4]
        now = time.monotonic()
        if all(
            now - self.last_availability.get(show.id, 0) < self.config.availability_interval
            for show in candidates
        ):
            await self._heartbeat()
            return
        results = await asyncio.gather(
            *(self.api.availability(show.id) for show in candidates),
            return_exceptions=True,
        )
        checked_at = time.monotonic()
        for show in candidates:
            self.last_availability[show.id] = checked_at
        open_shows: list[tuple[Show, Availability]] = []
        for show, result in zip(candidates, results):
            if isinstance(result, Exception):
                logger.debug("availability %s: %s", show.id, result)
                continue
            if result.online_sales_open and result.sales_window_open:
                open_shows.append((show, result))
            elif self.state.mark_event(show.id, "sales-closed"):
                await self.notifier.info(f"Online sales closed for show {show.id[:8]}")

        if not open_shows:
            await self._heartbeat()
            return

        best_show, best_availability = min(open_shows, key=lambda pair: self._show_sort_key(pair[0]))
        await self._maybe_pick_seats(best_show, best_availability)
        await self._heartbeat()

    async def _maybe_pick_seats(self, show: Show, availability: Availability) -> None:
        if self.sniper.has_active_hold():
            return  # already holding seats; never grab a second set
        choices = choose_seats(availability, self.config)
        if not choices:
            return
        best = choices[0]
        self.stats["bestSeat"] = f"{self._venue_name(show)} {show.time} · {best.labels}"

        # Message 1 (mandatory) goes out in the background so it can never delay
        # the lock below; it is retried every tick until Telegram accepts it.
        self._ensure_available_notice(show, best)

        signature = "|".join(best.seat_ids)
        if self.last_seat_signature.get(show.id) != signature:
            self.last_seat_signature[show.id] = signature
            price = price_of(best, show.pricing)
            price_text = f" · ৳{price / 100:.0f}" if price else ""
            await self.notifier.info(
                f"Best seats for {self._venue_name(show)} {show.time}: "
                f"{best.labels}{price_text} (score {best.score:.3f})"
            )

        # Locking is retried on every tick until it succeeds (not once per
        # seat signature), falling back to the next-best blocks on conflict.
        if not self.config.auto_lock:
            return
        if not self.auth.available:
            if not self.session_warning_sent:
                self.session_warning_sent = True
                await self.notifier.info(
                    "AUTO_LOCK is on but no session cookie is configured. "
                    "Run tools/login.py once and copy .session.json to state/.",
                    force=True,
                )
            return
        if self.auth.expired:
            return  # keep_warm already alerted; resumes when a fresh session appears
        await self._try_lock(show, choices)

    def _ensure_available_notice(self, show: Show, best) -> None:
        """Message 1: tickets are available. Sent once, retried until delivered."""
        ref = f"{self.config.target_date}|{self.config.armed_at}"
        if self._available_task and not self._available_task.done():
            return
        if self.state.has_event(self.config.movie_id, "available-notified", ref):
            return
        self._available_task = asyncio.create_task(self._send_available_notice(show, best, ref))

    async def _send_available_notice(self, show: Show, best, ref: str) -> None:
        price = price_of(best, show.pricing)
        price_text = f" · ৳{price / 100:.0f}" if price else ""
        ok = await self.notifier.alert(
            f"<b>TICKETS AVAILABLE — {html.escape(self.config.movie_title.upper())}</b>\n"
            f"{html.escape(self._venue_name(show))} · {html.escape(show.date)} "
            f"{html.escape(show.time)} · {html.escape(show.format)}\n"
            f"Best seat(s): <b>{html.escape(best.labels)}</b>{price_text}\n"
            f'<a href="{self.config.seat_page_url(show.id)}">Select seats now</a>',
            attempts=12,  # mandatory message: keep trying through Telegram hiccups
        )
        if ok:
            self.state.mark_event(self.config.movie_id, "available-notified", ref)

    async def _try_lock(self, show: Show, choices) -> None:
        hold = None
        chosen = None
        for choice in choices[:3]:
            try:
                hold = await self.sniper.lock(show, choice)
                chosen = choice
                break
            except SessionExpired:
                self.auth.expired = True  # keep_warm will alert and watch for a new session
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("Lock %s failed: %s", choice.labels, exc)
        if hold is None or chosen is None:
            return

        self.state.mark_event(show.id, "locked", "|".join(chosen.seat_ids))
        await self.sniper.handoff_to_checkout(hold)
        # Message 2 (best effort): never lets a Telegram failure affect the hold.
        payload = json.dumps(self.sniper.checkout_payload(hold), separators=(",", ":"))
        await self.notifier.loud_alert(
            f"<b>SEATS HELD — {html.escape(self.config.movie_title.upper())}</b>\n"
            f"{html.escape(self._venue_name(show))} · {html.escape(show.date)} "
            f"{html.escape(show.time)} · {html.escape(show.format)}\n"
            f"Seats: <b>{html.escape(', '.join(chosen.seat_labels))}</b>\n"
            f"Hold expires: {html.escape(str(hold['expires_at']))} (auto-extended)\n"
            f'<a href="{self.config.checkout_url()}">Open checkout &amp; pay with bKash QR</a>\n\n'
            f"Checkout payload (for tools/open_checkout.py --payload):\n<code>{html.escape(payload)}</code>"
        )
