"""Telegram notifications with retries and a single long-lived HTTP client."""

from __future__ import annotations

import asyncio
import logging

import httpx

from app.config import Config

logger = logging.getLogger(__name__)


class Notifier:
    def __init__(self, config: Config, client: httpx.AsyncClient | None = None):
        self.config = config
        # Dedicated client: Telegram must never queue behind (or be slowed by)
        # a congested gateway connection pool, and shouldn't get its headers.
        self._own_client = client is None
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0))
        self.url = f"https://api.telegram.org/bot{config.telegram_token}/sendMessage"
        self._loud_tasks: set[asyncio.Task] = set()

    async def send(self, text: str, *, parse_mode: str | None = "HTML", attempts: int = 4) -> bool:
        if self.config.dry_run:
            logger.info("DRY_RUN notification: %s", text.replace("\n", " | ")[:300])
            return True
        payload: dict[str, object] = {
            "chat_id": self.config.telegram_chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode

        for attempt in range(attempts):
            try:
                response = await self.client.post(self.url, json=payload)
                if response.status_code == 200:
                    return True
                if response.status_code == 429:
                    retry_after = int(response.json().get("parameters", {}).get("retry_after", 5))
                    await asyncio.sleep(retry_after)
                    continue
                logger.warning("Telegram %s: %s", response.status_code, response.text[:200])
                if 400 <= response.status_code < 500:
                    return False  # bad token / chat id: retrying won't help
            except Exception as exc:  # noqa: BLE001
                logger.warning("Telegram send attempt %d failed: %s", attempt + 1, exc)
            await asyncio.sleep(min(15.0, 1 + attempt * 2))
        return False

    async def alert(self, text: str, *, attempts: int = 4) -> bool:
        """Send pre-formatted HTML (callers escape dynamic values)."""
        ok = await self.send(f"🚨 {text}", attempts=attempts)
        if not ok:
            logger.error("Failed to deliver Telegram alert")
        return ok

    async def info(self, text: str, *, force: bool = False) -> bool:
        """Low-priority plain text; dropped unless VERBOSE_NOTIFY (or force)."""
        if not (force or self.config.verbose_notify):
            logger.info("(muted) %s", text.replace("\n", " | ")[:200])
            return True
        return await self.send(text, parse_mode=None)

    def _mention_prefix(self) -> str:
        mention = self.config.telegram_mention.strip()
        if not mention and self.config.telegram_chat_id.isdigit():
            mention = f'<a href="tg://user?id={self.config.telegram_chat_id}">🔔 PAY NOW</a>'
        return f"{mention}\n\n" if mention else ""

    async def loud_alert(self, text: str) -> None:
        """Fire a burst of high-priority messages without blocking the caller."""
        task = asyncio.create_task(self._loud_alert(text))
        self._loud_tasks.add(task)
        task.add_done_callback(self._loud_tasks.discard)

    async def _loud_alert(self, text: str) -> None:
        repeats = max(1, self.config.loud_alert_repeats)
        interval = max(0.5, self.config.loud_alert_interval)
        prefix = self._mention_prefix()
        for index in range(repeats):
            header = "🔊 <b>PAY NOW</b>" if repeats == 1 else f"🔊 <b>PAY NOW — {index + 1}/{repeats}</b>"
            ok = await self.send(f"{prefix}{header}\n\n{text}")
            if not ok:
                logger.error("Failed to deliver loud alert %d/%d", index + 1, repeats)
            if index < repeats - 1:
                await asyncio.sleep(interval)

    async def close(self) -> None:
        """Cancel any in-flight alert bursts during shutdown."""
        for task in list(self._loud_tasks):
            task.cancel()
        if self._loud_tasks:
            await asyncio.gather(*self._loud_tasks, return_exceptions=True)
        if self._own_client:
            await self.client.aclose()
