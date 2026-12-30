"""Send a one-off Telegram test message using the configured bot token."""

from __future__ import annotations

import asyncio

import httpx

from app.config import CONFIG
from app.notifier import Notifier


async def main() -> None:
    CONFIG.validate()
    async with httpx.AsyncClient(http2=True, timeout=10) as client:
        ok = await Notifier(CONFIG, client).info("Doomsday bot Telegram test ✅")
    print("sent" if ok else "failed")


if __name__ == "__main__":
    asyncio.run(main())
