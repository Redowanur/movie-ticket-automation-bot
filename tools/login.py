"""One-time helper: sign in manually, save the session for the bot.

Usage:
    python3 tools/login.py [profile_dir] [session_file]

A real browser window opens. Complete the Cloudflare check and sign in with
your Star Cineplex email/password. The script waits until the site issues a
session, then exports its cookies. No password is stored by the bot.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from playwright.async_api import async_playwright


async def main() -> None:
    profile = Path(sys.argv[1] if len(sys.argv) > 1 else ".browser-profile")
    output = Path(sys.argv[2] if len(sys.argv) > 2 else ".session.json")
    profile.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            headless=False,
            args=["--no-first-run", "--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto("https://starcineplex.com/login?returnTo=%2F", wait_until="domcontentloaded")
        print("Sign in in the browser window. Waiting up to 5 minutes...", flush=True)

        token = ""
        for _ in range(150):
            try:
                token = await page.evaluate(
                    """async () => {
                        const r = await fetch('/api/auth/token', {credentials:'include'});
                        if (!r.ok) return '';
                        const j = await r.json();
                        return j.accessToken || '';
                    }"""
                )
            except Exception:
                token = ""
            if token:
                break
            await asyncio.sleep(2)

        if not token:
            raise SystemExit("No session detected. Try again.")

        cookies = [
            {"name": c["name"], "value": c["value"]}
            for c in await context.cookies()
            if "starcineplex.com" in c["domain"]
        ]
        output.write_text(json.dumps({"cookies": cookies}, indent=2))
        print(f"Saved {len(cookies)} cookies to {output}", flush=True)
        await context.close()


if __name__ == "__main__":
    asyncio.run(main())
