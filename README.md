# Doomsday ticket bot

24/7 monitor + seat sniper for the 18 December 2026 Star Cineplex release of
**Avengers: Doomsday**. It detects the movie going on sale, finds the first
shows, picks the best available seats, holds them on your account, and alerts
you on Telegram. Star Cineplex's gateway is SSLCommerz; its Bangla QR can be
paid by scanning with bKash and confirming the amount with your PIN. The bot
cannot tap "confirm" on your phone, so **you** complete that final step.

## What the APIs actually look like (verified live)

| Endpoint | Auth | Used for |
|---|---|---|
| `GET /catalog/api/movies?listing=on-sale` | public | "movie is on sale" trigger |
| `GET /catalog/api/movies?listing=coming-soon` | public | initial state |
| `GET /catalog/api/venues` | public | branch names |
| `GET /inventory/api/shows?movieId=<id>` | public | show creation, dates, times, prices (~3 KB) |
| `GET /inventory/api/shows/{showId}/availability` | public | full seat map + statuses |
| `GET /api/auth/token` on `starcineplex.com` | session cookie | Bearer token |
| `POST /ticketing/api/shows/{showId}/lock-seats` | Bearer | hold seats |
| `POST /ticketing/api/shows/{showId}/extend-lock` | Bearer | extend hold |

Base URL: `https://api.kichole.com`. The frontend uses gateway prefixes
(`/catalog`, `/inventory`, `/ticketing`, `/tenancy`).

The target movie already has 3 **cancelled** historical shows, so the bot
filters by `movieId` **and** `date`, not just by movie presence.

## Install

```bash
cd /home/redowan/Projects/movie-ticket-automation-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
# edit .env with your Telegram token/chat id and preferences
```

Test the public detection without a session or Telegram messages:

```bash
DRY_RUN=true AUTO_LOCK=false .venv/bin/python main.py
```

## Authenticated holding (recommended)

Login uses Cloudflare Turnstile, so the bot does not bypass it. Sign in once in
a real browser and export the session:

```bash
.venv/bin/pip install -r requirements-tools.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python tools/login.py
```

This writes `.session.json` and a reusable `.browser-profile`. The bot reads
the cookie, calls `/api/auth/token`, refreshes the token every 45 s, and locks
seats with `AUTO_LOCK=true` (default). Holds are extended automatically.

On a headless server run the helpers under a virtual display:
`xvfb-run -a .venv/bin/python tools/login.py`.

When seats are held, the bot sends a **Telegram alert** (default: 1
message; raise `LOUD_ALERT_REPEATS` for a burst, with a tap-to-mention) containing the seats, hold expiry
and checkout link. Tune it with `LOUD_ALERT_REPEATS` / `LOUD_ALERT_INTERVAL`, or
override the mention text with `TELEGRAM_MENTION`. With
`AUTO_OPEN_CHECKOUT=true` it also launches a signed-in browser at `/checkout`
with the site's own `tenant-direct-checkout` sessionStorage payload pre-filled,
so the seats are already in the cart. **You** scan the Bangla QR in bKash, enter
the amount and confirm with your PIN.

## Run 24/7 on a server (Docker)

The bot sends **two** Telegram messages by default: (1) *tickets available*
(mandatory, retried up to 12 times and sent in the background so it never delays
the lock) and (2) *seats held* (best effort). Set `VERBOSE_NOTIFY=true` for
start/stop, heartbeat and progress messages. A "session expired" alert is always
sent, because without a session the bot cannot lock seats.

```bash
git clone <repo> && cd movie-ticket-automation-bot
cp .env.example .env        # set TELEGRAM_*, PUID/PGID (`id -u`, `id -g`), preferences
mkdir -p state              # as your own user, not root
# copy the session you created on your own computer (see below)
scp .session.json server:~/movie-ticket-automation-bot/state/.session.json
docker compose up -d --build
docker compose logs -f
```

**Session (the pre-warm you can do).** Cloudflare Turnstile blocks logging in
from a server, so sign in once on your own computer:
`pip install -r requirements-tools.txt && python -m playwright install chromium && python tools/login.py`,
then copy `.session.json` to `state/` on the server. The bot then:

- refreshes the Bearer token every `TOKEN_REFRESH_INTERVAL` (30 s), so a lock never
  waits for a token, and saves any cookie the site re-issues;
- picks up a **replaced** `state/.session.json` within ~30 s, no restart;
- sends "Session expired" / "Session restored" messages.

Re-run `tools/login.py` the day before release and a few hours before the sale,
and copy the file again. How long the site's session lasts is not documented, so
verify rather than assume.

**When the site is slow.** The bot never loads the website: it talks to the API
gateway directly, so images, fonts and analytics are never fetched. Under load it
uses short timeouts, retries the lock on timeouts/5xx/429 with the *same* ticket
id (no double holds), fails fast on "seat taken" and falls back to the next best
seats. Telegram uses its own HTTP client so it never queues behind the gateway.

**Paying fast.** The seat-held message ends with a JSON payload. On your own
computer: `python tools/open_checkout.py --payload '<paste>'` opens checkout in
your logged-in profile with images, fonts and trackers blocked (payment-gateway
hosts are never blocked, so the QR still renders). Opening the plain checkout link
from your phone may also work because the hold is on your account, but that is
untested.

If the UI says it cannot write the state folder, or the bot restarts with `unable to open database file`, `PUID`/`PGID` in `.env` do not match the owner of `./state`: run `id -u` / `id -g`, fix them, then `docker compose up -d --force-recreate`.

Update: `git pull && docker compose up -d --build`. Stop: `docker compose down`.

systemd alternative: `deploy/kichole-bot.service`.

## Management UI (Next.js, single admin)

`docker compose up -d --build` also starts `web` (a Next.js app in `web/`).
Sign in with `ADMIN_USERNAME` / `ADMIN_PASSWORD` from `.env`. It lists the movies
**on sale** and **coming soon**, has search, and lets you pick a show for the bot:
date, number of seats, auto-lock, and branch priority. The bot reloads the choice
within a couple of seconds, no restart. The dashboard also shows live bot status,
session health, best seat right now and any held seats, with Pause / Resume /
Reset-to-default (`.env` target).

It listens on `127.0.0.1:3000` only. From your computer:
`ssh -L 3000:localhost:3000 you@server`, then open http://localhost:3000. To expose
it, put a TLS reverse proxy in front, set `WEB_BIND=0.0.0.0` and `COOKIE_SECURE=true`.
Security: signed HttpOnly SameSite=Strict cookie (12 h), 5 failed logins per 15 min
per client, same-origin check on every write, constant-time credential compare,
read-only container with all capabilities dropped. The UI never accepts a movie
title from the browser; it looks the movie up in the Star Cineplex catalogue.

How it works: the UI writes `state/target.json`, the bot writes `state/status.json`
(both in the shared `./state` volume). Deleting `target.json` reverts to the
`TARGET_*` values in `.env`.

## Latency design

- One `httpx.AsyncClient(http2=True)` for all gateway calls: TLS 1.3 + HTTP/2
  multiplexing over a small keep-alive pool (16 connections, 120 s expiry).
- `warmup()` opens catalog, inventory and auth connections at startup.
- A keepalive task makes cheap requests every 20 s so the socket is never
  cold when a show drops.
- Catalog and show lookups run concurrently with `asyncio.gather`.
- The hot poll uses a 2 s monotonic-clock tick (configurable) and the filtered
  show endpoint returns ~3 KB instead of the full 315 KB schedule.
- `last_latency` is reported in the 12 h Telegram heartbeat.

TCP_NODELAY and QUIC/H3 are not exposed by httpx; the gateway advertises
`alt-svc: h3`, but HTTP/2 over a warm TLS connection is the practical choice.

## Seat algorithm

`app/seats.py` scores every available block of N adjacent seats:

```
0.40 * row fit    (Gaussian-ish around SEAT_ROW_TARGET, default 62% back)
0.42 * column fit (centre of hall)
0.18 * category fit (SEAT_CATEGORY_ORDER)
+ same-section bonus - gap penalty
```

It uses `orientation`, `sectionBands`, `width` and `column` from the public
seat map, avoids aisle gaps between chosen seats, and returns the top 5 blocks.

## Files

- `main.py` — async orchestrator + graceful shutdown
- `app/api.py` — HTTP/2 client, warmup, keepalive, auth and lock calls
- `app/monitor.py` — detection state machine
- `app/seats.py` — optimizer
- `app/sniper.py` — session, lock, extend, checkout hand-off
- `app/state.py` — SQLite event dedupe + active holds
- `tools/login.py`, `tools/open_checkout.py` — browser helpers

## Notes / limits

- Use this for your own personal tickets. Automated bulk buying or resale may
  violate Star Cineplex terms.
- Turnstile, OTP and payment confirmation are intentionally left to the user.
- If a hold expires before you pay, the bot releases/retries on the next poll.
- Showtimes are published in a limited window (`visibilityHorizonDays=2`), so
  expect show-level detection around 16 December, while the catalog on-sale
  flag may flip earlier.
