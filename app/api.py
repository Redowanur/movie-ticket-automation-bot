"""Async, HTTP/2, keep-alive client for the public + authenticated APIs."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from http.cookies import SimpleCookie
from typing import Any

import httpx

from app.config import Config
from app.models import Availability, Movie, Show, Venue

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class KicholeAPI:
    """One long-lived client so TCP + TLS + HTTP/2 connections stay warm."""

    def __init__(self, config: Config):
        self.config = config
        self.client = httpx.AsyncClient(
            http2=True,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Origin": config.site_base,
                "Referer": config.site_base + "/",
            },
            limits=httpx.Limits(
                max_connections=16,
                max_keepalive_connections=16,
                keepalive_expiry=120.0,
            ),
            timeout=httpx.Timeout(connect=4.0, read=8.0, write=4.0, pool=4.0),
            follow_redirects=True,
        )
        self.last_latency: dict[str, float] = {}
        self.request_count = 0

    async def __aenter__(self) -> "KicholeAPI":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.client.aclose()

    async def _get(self, url: str, **kwargs: Any) -> Any:
        started = time.perf_counter()
        response = await self.client.get(url, **kwargs)
        response.raise_for_status()
        self.last_latency[url.split("?")[0]] = (time.perf_counter() - started) * 1000
        self.request_count += 1
        return response.json()

    async def warmup(self) -> None:
        """Open and authenticate the HTTP/2 connections before showtime."""
        urls = [
            self.config.on_sale_url,
            self.config.venues_url,
            self.config.shows_url,
            self.config.auth_token_url,
        ]
        results = await asyncio.gather(
            *(self._get(url) for url in urls), return_exceptions=True
        )
        for url, result in zip(urls, results):
            if isinstance(result, Exception):
                # auth/token legitimately 401s without a session.
                logger.debug("warmup %s: %s", url, type(result).__name__)
            else:
                logger.info("warmup %s in %.1f ms", url.split("?")[0], self.last_latency.get(url.split("?")[0], 0))

    async def keepalive(self, stop: asyncio.Event) -> None:
        """Cheap requests that keep TCP/TLS/HTTP2 state hot."""
        while not stop.is_set():
            try:
                await self._get(self.config.on_sale_url)
                await self._get(
                    self.config.shows_url
                    + f"?movieId={self.config.movie_id}&limit=1"
                )
                logger.debug("keepalive done (requests=%d)", self.request_count)
            except Exception as exc:  # noqa: BLE001 - keepalive must never die
                logger.debug("keepalive failed: %s", exc)
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.config.keepalive_interval)
            except TimeoutError:
                pass

    # --------------------------- public reads ---------------------------

    async def movies(self, listing: str = "on-sale") -> list[Movie]:
        url = (
            self.config.on_sale_url
            if listing == "on-sale"
            else self.config.coming_soon_url
        )
        data = await self._get(url)
        return [Movie.from_api(item) for item in data]

    async def venues(self) -> dict[str, Venue]:
        data = await self._get(self.config.venues_url)
        venues = [Venue.from_api(item) for item in data]
        return {venue.id: venue for venue in venues}

    async def target_shows(self) -> list[Show]:
        """Tiny response (~3 KB) filtered server-side by movie id."""
        data = await self._get(
            self.config.shows_url, params={"movieId": self.config.movie_id}
        )
        return [Show.from_api(item) for item in data]

    async def show(self, show_id: str) -> Show:
        return Show.from_api(await self._get(self.config.show_url(show_id)))

    async def availability(self, show_id: str) -> Availability:
        return Availability.from_api(await self._get(self.config.availability_url(show_id)))

    # ------------------------ authenticated writes ----------------------

    async def access_token(self, cookie: str) -> tuple[str, dict[str, str]]:
        """Exchange browser session cookies for a short-lived Bearer token.

        Also returns any cookies the site re-issued (Set-Cookie), so a rolling
        session stays alive instead of silently expiring on the server.
        """
        response = await self.client.get(
            self.config.auth_token_url,
            headers={"Cookie": cookie, "Accept": "application/json"},
        )
        if response.status_code in (401, 403):
            raise PermissionError("session expired - sign in again")
        response.raise_for_status()
        token = response.json().get("accessToken")
        if not token:
            raise RuntimeError("auth/token returned no accessToken")
        renewed: dict[str, str] = {}
        for header in response.headers.get_list("set-cookie"):
            jar: SimpleCookie = SimpleCookie()
            try:
                jar.load(header)
            except Exception:  # noqa: BLE001 - malformed header: ignore
                continue
            renewed.update({name: morsel.value for name, morsel in jar.items() if morsel.value})
        return str(token), renewed

    async def lock_seats(
        self, show_id: str, seat_ids: list[str], token: str, ticket_id: str
    ) -> dict[str, Any]:
        """Lock seats, riding out a congested backend.

        Timeouts, connection errors, 429 and 5xx are retried with a short
        jittered backoff using the *same* ticket id (so a retry cannot create a
        second hold). 401/403 and other 4xx (e.g. seat already taken) fail fast.
        """
        payload = {
            "ticketId": ticket_id,
            "bookingId": ticket_id,
            "seatIds": seat_ids,
            "durationMinutes": self.config.hold_minutes,
        }
        timeout = httpx.Timeout(self.config.lock_timeout, connect=min(3.0, self.config.lock_timeout))
        last: Exception | None = None
        for attempt in range(max(1, self.config.lock_retries)):
            try:
                response = await self.client.post(
                    self.config.lock_url(show_id),
                    headers={"Authorization": f"Bearer {token}"},
                    json=payload,
                    timeout=timeout,
                )
            except httpx.TransportError as exc:  # timeouts, resets, DNS
                last = exc
            else:
                if response.status_code in (401, 403):
                    raise PermissionError("session expired - sign in again")
                if response.status_code == 429 or response.status_code >= 500:
                    last = httpx.HTTPStatusError(
                        f"HTTP {response.status_code}", request=response.request, response=response
                    )
                else:
                    response.raise_for_status()
                    return response.json()
            logger.warning("lock attempt %d failed: %s", attempt + 1, last)
            await asyncio.sleep(random.uniform(0.15, 0.4) * (attempt + 1))
        raise RuntimeError(f"lock failed after retries: {last}")

    async def extend_lock(
        self, show_id: str, seat_ids: list[str], token: str, ticket_id: str
    ) -> dict[str, Any]:
        response = await self.client.post(
            self.config.extend_url(show_id),
            headers={"Authorization": f"Bearer {token}"},
            json={"ticketId": ticket_id, "seatIds": seat_ids},
        )
        if response.status_code in (401, 403):
            raise PermissionError("session expired - sign in again")
        response.raise_for_status()
        return response.json()

    async def release_seats(
        self, show_id: str, seat_ids: list[str], token: str, ticket_id: str
    ) -> None:
        try:
            await self.client.post(
                self.config.lock_url(show_id, "release"),
                headers={"Authorization": f"Bearer {token}"},
                json={"ticketId": ticket_id, "bookingId": ticket_id, "seatIds": seat_ids},
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("release failed: %s", exc)
