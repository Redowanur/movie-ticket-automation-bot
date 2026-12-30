# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A single-process asyncio bot that watches Star Cineplex (backend gateway `https://api.kichole.com`) for a specific movie release (default: Avengers: Doomsday, 2026-12-18), picks the best centre seats, optionally *holds* them via the ticketing API, and alerts the owner on Telegram. The human does the final payment step (SSLCommerz / bKash QR). The bot never bypasses Cloudflare Turnstile or payment; login is done once in a real browser (`tools/login.py`).

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # playwright is in requirements-tools.txt, not requirements.txt
cp .env.example .env                                                  # needs TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID (Config.validate exits otherwise)

.venv/bin/python main.py                                              # run the bot
DRY_RUN=true AUTO_LOCK=false .venv/bin/python main.py                 # detection only; Telegram sends are logged, not sent
.venv/bin/python tools/test_telegram.py                               # verify Telegram credentials
.venv/bin/python tools/login.py                                       # interactive browser login -> .session.json + .browser-profile/
```

There is no test suite, linter, or build step. Deployment: `docker compose up -d --build` (bind-mounts `./state` for `bot.db` and `.session.json`; runs as `PUID:PGID` from `.env`) or `deploy/kichole-bot.service` (systemd, paths hard-coded to this checkout).

## Architecture

`main.py` wires everything and runs four concurrent tasks (plus `AuthSession.keep_warm`, which refreshes the Bearer token every 30 s, re-persists re-issued cookies, reloads a replaced `.session.json`, and alerts on expiry) sharing one `KicholeAPI` (single HTTP/2 `httpx.AsyncClient`): the `Monitor` loop, an API keepalive task, and a hold-extender loop that calls `Sniper.extend_holds()` every `LOCK_EXTEND_INTERVAL`.

Data flow, one `Monitor._tick()` (every `POLL_INTERVAL`):
1. `api.movies("on-sale")` + `api.target_shows()` fetched concurrently → new-show detection, deduped through `State.mark_event` (the "on sale"/"shows published" alerts are verbose-only).
2. Shows filtered by `TARGET_DATE` and `Show.is_sellable` (the movie already has cancelled historical shows, so movie presence alone is not a signal), ranked by `_show_sort_key` (branch/time preferences), top 3 get `availability` fetched in parallel (throttled by `AVAILABILITY_INTERVAL`).
3. A show counts only if `online_sales_open and sales_window_open`; `seats.choose_seats` scores sliding windows of `TICKET_COUNT` adjacent available seats per row (row fit around `SEAT_ROW_TARGET`, column fit around `SEAT_COLUMN_TARGET`, category order, aisle-gap penalty).
4. `_maybe_pick_seats` returns early while `Sniper.has_active_hold()` (never grabs a second set), fires the one-time "tickets available" message as a background task, and retries locking every tick (top 3 blocks, falling back on conflict) if `AUTO_LOCK` and a session cookie exist: `_try_lock` → `Sniper.lock` (`AuthSession` exchanges the site session cookie for a Bearer token via `starcineplex.com/api/auth/token`, cached 45 s) → hold persisted in SQLite → optional `handoff_to_checkout` (Playwright, `AUTO_OPEN_CHECKOUT`) → "seats held" message (includes a JSON payload for `tools/open_checkout.py --payload`).

Management UI: `web/` is a separate Next.js 15 app (single admin from `ADMIN_USERNAME`/`ADMIN_PASSWORD`/`SESSION_SECRET`, HMAC cookie checked in `middleware.ts`, Web-Crypto only so it runs on Edge). It talks to the bot only through files in the shared state dir: it writes `target.json`, `app/control.py::Control` reloads it by mtime each poll and mutates the shared `CONFIG` (so `Config` is a **mutable** dataclass; never copy it), and the bot writes `status.json` every poll for the dashboard. Deleting `target.json` reverts to `.env` values. Web commands: `cd web && npm install && npx tsc --noEmit` (no test suite); `STATE_DIR` selects the state dir.

Modules: `app/config.py` (mutable `Config` dataclass read from env/.env; module-level `CONFIG` singleton, all URLs built here; `app/control.py` applies runtime overrides), `app/models.py` (typed views over gateway JSON; `Seat.available` excludes `onlineLocked`), `app/state.py` (SQLite `events` dedupe table + `holds` table, WAL), `app/notifier.py` (Telegram with retry/429 handling; `DRY_RUN` short-circuits).

## Gotchas

- Telegram is deliberately quiet: only (1) "tickets available" (mandatory, 12 attempts, background task so it never delays the lock) and (2) "seats held" are sent unless `VERBOSE_NOTIFY=true`. `Notifier.info()` is muted by default (`force=True` to bypass, used for session/lost-hold problems). Notifier has its own HTTP client, separate from the gateway pool.
- `api.lock_seats` retries transient failures with the same `ticketId`; keep it idempotent.

- Telegram messages use HTML parse mode: escape every dynamic value with `html.escape` (existing alerts do this).
- Prices from the API are in minor units (`price / 100` for ৳).
- Dedupe state lives in `bot.db`; to re-trigger alerts while testing, delete the relevant rows or the db file.
- `.env`, `.session.json`, `.checkout.json`, `.browser-profile/`, `bot.db` are git-ignored secrets/state.
- Show times appear only within a ~2-day visibility horizon, so show-level detection is expected around 16 Dec even if the catalog flips earlier.
