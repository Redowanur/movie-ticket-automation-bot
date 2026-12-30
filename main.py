"""Entry point: 24/7 Doomsday ticket bot."""

from __future__ import annotations

import asyncio
import logging
import signal

from app.api import KicholeAPI
from app.config import CONFIG
from app.monitor import Monitor
from app.notifier import Notifier
from app.sniper import AuthSession, Sniper
from app.state import State

logger = logging.getLogger("doomsday")


async def _keepalive(api: KicholeAPI, stop: asyncio.Event) -> None:
    try:
        await api.keepalive(stop)
    except asyncio.CancelledError:
        pass


async def _hold_extender(monitor: Monitor, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            for message in await monitor.sniper.extend_holds():
                await monitor.notifier.info(message, force=message.startswith(('Lost', 'Could not')))
        except Exception as exc:  # noqa: BLE001
            logger.debug("hold extender: %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), timeout=CONFIG.lock_extend_interval)
        except TimeoutError:
            pass


async def main() -> None:
    CONFIG.validate()
    logging.basicConfig(
        level=getattr(logging, CONFIG.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )
    # httpx logs one line per request; the bot already reports latency.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    state = State(CONFIG.db_path)
    async with KicholeAPI(CONFIG) as api:
        notifier = Notifier(CONFIG)
        auth = AuthSession(api, CONFIG)
        sniper = Sniper(api, CONFIG, auth, state)
        monitor = Monitor(api, notifier, auth, sniper, state, CONFIG)

        await notifier.info(
            f"Doomsday bot started · target {CONFIG.movie_title} "
            f"on {CONFIG.target_date} · poll {CONFIG.poll_interval}s"
        )

        tasks = [
            asyncio.create_task(monitor.run(stop), name="monitor"),
            asyncio.create_task(_keepalive(api, stop), name="keepalive"),
            asyncio.create_task(_hold_extender(monitor, stop), name="holds"),
            asyncio.create_task(
                auth.keep_warm(stop, lambda text: notifier.info(text, force=True)), name="session"
            ),
        ]
        try:
            await stop.wait()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await notifier.close()
            await notifier.info("Doomsday bot stopped.")
            logger.info("Shutdown complete")


if __name__ == "__main__":
    asyncio.run(main())
