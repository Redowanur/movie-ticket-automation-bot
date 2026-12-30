"""Open /checkout with the seats the bot just locked, as light as possible.

Usage:
    python3 tools/open_checkout.py [profile_dir] [--payload '<json from Telegram>']

The seat-hold alert on Telegram ends with a one-line JSON payload; paste it here
(or put it in .checkout.json). Requires a signed-in browser profile created with
tools/login.py. Payment/OTP is completed by you in the browser.

To keep the checkout fast when the site is under load, images, fonts, media and
analytics/trackers are blocked on starcineplex.com. Payment gateway hosts are
never touched, so the bKash/SSLCommerz QR code still renders.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import Route, async_playwright

SITE_SUFFIXES = ("starcineplex.com", "kichole.com")
PAYMENT_HOSTS = ("sslcommerz", "bkash", "nagad", "rocket", "shurjopay")
HEAVY_TYPES = {"image", "font", "media"}
TRACKERS = (
    "google-analytics.com", "googletagmanager.com", "doubleclick.net", "facebook.net",
    "facebook.com/tr", "connect.facebook", "hotjar.com", "clarity.ms", "sentry.io",
    "segment.com", "mixpanel.com", "tiktok.com", "snapchat.com", "linkedin.com/px",
)


async def _route(route: Route) -> None:
    request = route.request
    host = urlparse(request.url).hostname or ""
    if any(name in host for name in PAYMENT_HOSTS):
        await route.continue_()
    elif any(t in request.url for t in TRACKERS):
        await route.abort()
    elif request.resource_type in HEAVY_TYPES and host.endswith(SITE_SUFFIXES):
        await route.abort()
    else:
        await route.continue_()


def _load_payload(raw: str | None) -> dict:
    if raw:
        return json.loads(raw)
    return json.loads(Path(".checkout.json").read_text())


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", nargs="?", default=".browser-profile")
    parser.add_argument("--payload", help="JSON from the Telegram seat-hold message")
    args = parser.parse_args()
    payload = _load_payload(args.payload)
    profile = Path(args.profile)
    profile.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            headless=False,
            args=["--no-first-run", "--disable-blink-features=AutomationControlled"],
        )
        await context.route("**/*", _route)
        await context.add_init_script(
            "window.sessionStorage.setItem('tenant-direct-checkout', "
            + json.dumps(json.dumps(payload))
            + ");"
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto("https://starcineplex.com/checkout?lang=en", wait_until="domcontentloaded")
        print("Checkout open. Complete the payment in the browser. Press Ctrl+C to close.", flush=True)
        try:
            while True:
                await asyncio.sleep(3600)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            await context.close()


if __name__ == "__main__":
    asyncio.run(main())
