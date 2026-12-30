# HANDOFF

Snapshot as of 2026-11-26 (updated after the PUID/PGID fix). Nothing in this repo is committed yet (git has no commits; everything is untracked).

## Goal

Get a ticket for **Avengers: Doomsday** (Star Cineplex, release 2026-12-18; the last two days before release are when shows appear) despite release-day crowds. The bot:

1. Watches Star Cineplex's API 24/7 and sends Telegram message **#1 (mandatory)** when tickets are available.
2. Auto-selects the best centre seats and **holds** them via the ticketing API, then sends message **#2 (best effort)**.
3. The human only does the final payment (SSLCommerz / bKash QR).

Run on a server with `docker compose up -d`. Manage the target (which movie, date, seats, branch order) from a single-admin Next.js UI.

## Completed work

- **Bot bug fixes**: lock was not retried after a failure; no fallback seats on conflict; could grab a second hold; rows sorted lexicographically (`AA` < `B`); aisle-straddling seat pairs allowed; plain-text Telegram messages were HTML-escaped; hold extender could miss expiry (46 s remaining vs 90 s interval) and treated transient errors as "hold lost" (could trigger a second hold); `iso` expiry without `Z` was never extended; one Telegram message per new show (42 at once) hit rate limits; availability throttle (5 s) slower than the poll (2 s).
- **Quiet messaging**: only message #1 and #2 by default (`VERBOSE_NOTIFY=false`); `Notifier.info()` is muted unless `force=True`; session-expired and lost-hold alerts are always sent. Message #1 is sent as a background task with 12 attempts so it never delays the lock. Notifier has its own HTTP client.
- **Resilient lock** (`api.lock_seats`): short timeout, retries on timeout/429/5xx with the *same* `ticketId`, fails fast on other 4xx, 401/403 -> `PermissionError`.
- **Session pre-warming** (`AuthSession.keep_warm`): refreshes Bearer token every 30 s, persists re-issued `Set-Cookie`, reloads a replaced `.session.json` without restart, alerts "expired"/"restored".
- **Docker**: `Dockerfile`, `docker-compose.yml` (services `bot` and `web`), `.dockerignore`, `requirements.txt` (runtime only), `requirements-tools.txt` (playwright). `./state` bind mount holds `bot.db`, `.session.json`, `target.json`, `status.json`.
- **Checkout helper** (`tools/open_checkout.py`): `--payload` from the Telegram message; blocks images/fonts/media/trackers on starcineplex.com, never touches payment-gateway hosts (QR must render).
- **Management UI** (`web/`, Next.js 15): single admin from `.env`, on-sale / coming-soon lists with search, select a show (date, seat count, auto-lock, branch priority), Pause/Resume/Reset, live status panel.
- **Runtime control channel**: `app/control.py`. UI writes `state/target.json`; bot reloads by mtime and mutates the shared mutable `CONFIG`; bot writes `state/status.json` each poll.
- **Production `.env`**: all settings explicit (Telegram values preserved, admin password and session secret generated, mode 600). `.env.example` mirrors it with placeholders.
- Docs: `README.md`, `CLAUDE.md` (kept in sync with the architecture).

## Current state

- Code compiles; the `bot` and `web` images build; web typecheck clean; `docker compose config` valid.
- **Running locally on the dev machine** via `docker compose up -d`: `doomsday-bot` and `doomsday-admin` are both up (bot on the `.env` default target, Avengers: Doomsday 2026-12-18, `AUTO_LOCK=true` but no session so it cannot lock; it would still send Telegram message #1 if shows appear for that date). Not deployed to a server yet. No `state/target.json` exists (reset after testing).
- **No bot session exists**: `.session.json` is absent. `tools/login.py` never completed on this machine (playwright is installed in `.venv`, but no `.browser-profile` was created). So **auto-lock has never been run against the real lock endpoint**.
- The user could not log in to the UI at first; they were told where the credentials are (`ADMIN_USERNAME`/`ADMIN_PASSWORD` in `.env`) with a causes table. They later got **"Internal Server Error" on Start automation**: fixed (see below). Whether their login problem was fully resolved was not explicitly confirmed.
- **`PUID`/`PGID` in `.env` are now 1001/1001** (this dev machine: `id -u` = 1001). The server will have different ids; they must be set there from `id -u` / `id -g` before `docker compose up`.
- Active target defaults come from `.env` (Avengers: Doomsday, 2026-12-18). No `state/target.json` exists.
- Live site check (read-only): the seat map loads and a centre seat (D17) can be selected in the UI; selecting is client-side only, a hold is created only on the site's "Continue".

## Next steps

1. **Get a session**: on the user's own computer run `pip install -r requirements-tools.txt && python -m playwright install chromium && python tools/login.py`, sign in (Cloudflare Turnstile blocks server login), then copy `.session.json` to `state/` on the server. The earlier combined command appeared to fail at the chromium install; ask for its output if it recurs.
2. **Real hold test** (user approved earlier): with a valid session run the bot with `AUTO_LOCK=true` on a show open for online booking (booking closes 60 min before showtime; `onlineSalesOpen` must be true), verify `lock-seats`/`extend-lock` response shapes (`expiresAt` / `extendedUntil` keys are assumed), confirm message #2, then release the hold. Unverified assumptions: lock request body, extend/release endpoints, cookie-based session lifetime, whether `Set-Cookie` re-issue actually extends the session.
3. Deploy to the server (`mkdir -p state`, set `PUID/PGID` from `id -u`/`id -g` **on that server**, scp session, `docker compose up -d --build`), reach the UI through `ssh -L 3000:localhost:3000`.
4. Re-login the day before release and a few hours before the sale.
5. Optional: UI upload of the session file; git commit (nothing is committed yet; `.env`, `state/*`, sessions are git-ignored); a small test suite (none exists).
6. Unverified: whether paying from a phone works with a held seat; `tools/open_checkout.py` sessionStorage hand-off (`tenant-direct-checkout`) is inherited from the original code and untested here.

## Key decisions

- **Bot talks to the API gateway directly** (`api.kichole.com`), never loads the site, so images/fonts/analytics are irrelevant on the server; resource blocking only matters in the browser used for paying.
- **Two-message policy** instead of progress chatter; the always-sent exceptions are session expiry and lost hold.
- **Retry the lock every tick** (not once per seat signature), top 3 seat blocks, never hold twice (`has_active_hold`).
- **UI <-> bot via files** in the shared state dir, no HTTP API between them; `Config` is mutable on purpose.
- **Adjacent seats are a hard requirement**; the API's `column` already encodes aisle gaps, so gaps are detected from column jumps. Falls back to split seats only if no contiguous block exists. Rows are front-to-back alphabetical (A nearest the screen, confirmed in the UI).
- **UI never trusts a client-supplied title**: server looks the movie up in the catalogue. UI binds to `127.0.0.1` by default; cookie is HMAC-signed, bound to the credentials, `SameSite=Strict`, with an `Origin` check on writes and a login rate limit.
- Docker runs as `PUID:PGID` so the user can replace `state/.session.json` without sudo. Python image `python:3.14-slim`; web is `node:22-alpine` standalone.
- Admin password stays in `.env` as the user asked (plaintext, compared in constant time).

## Bug fixed after the first handoff: PUID/PGID mismatch

- **Symptom:** UI returned a bare 500 on "Start automation"; `doomsday-bot` was crash-looping.
- **Cause:** containers run as `PUID:PGID` (was 1000) but `./state` was owned by uid 1001 -> `EACCES` writing `target.json` (web) and `sqlite3.OperationalError: unable to open database file` (bot).
- **Fix:** `.env` set to 1001/1001; `web/app/api/target/route.ts` now wraps PUT/PATCH/DELETE in `guarded()` and returns a readable error for `EACCES/EPERM/EROFS`; README troubleshooting note added.
- **Verified:** after `docker compose up -d --build`, login 200, PUT saved, bot logged `Target (ui): ...`, DELETE reverted to env (no `target.json`).

## Failed approaches / dead ends

- `pkill -f "python -u main.py"` inside a Bash call killed the tool's own shell (the pattern matched its own command line). Don't use `pkill -f` with a pattern that appears in the command.
- `source .env` fails (`TARGET_TITLE=Avengers: Doomsday` has an unquoted space); Docker/compose and python-dotenv parse it fine.
- First guess `PREFERRED_BRANCH_SLUGS=sony-square-mirpur` was wrong; real slug is `sony-square`.
- `status.json` first wrote `date` while the UI expected `targetDate` (caught by the e2e test, fixed).
- Visiting `http://127.0.0.1:3000` in Claude-in-Chrome was blocked by its site-category check; `http://localhost:3000` worked.
- The `login.py` run the user attempted left no session file and no `.browser-profile` (cause unknown).
- Shipping `PUID=1000` as the default in `.env`: wrong on this machine (uid 1001); any host-specific uid will break the bind mount, so always set it from `id -u`/`id -g` per machine.
- Test shows near their start time are `onlineSalesOpen: false`/"Booking closed"; a real hold test must use a show more than 60 minutes out.

## Changed files

New (all untracked): `CLAUDE.md`, `HANDOFF.md`, `README.md` (extended), `.env.example`, `.dockerignore`, `Dockerfile`, `docker-compose.yml`, `requirements.txt`, `requirements-tools.txt`, `state/.gitignore`, `state/.gitkeep`, `app/control.py`, `web/**` (Next.js app: `middleware.ts`, `lib/{auth,state,kichole}.ts`, `app/page.tsx`, `app/login/page.tsx`, `app/layout.tsx`, `app/globals.css`, `app/api/{login,logout,movies,shows,status,target}/route.ts`, `Dockerfile`, `next.config.mjs`, config files).

Modified (originally supplied code): `app/config.py` (mutable dataclass, new settings, control/status paths), `app/monitor.py` (retarget, status publishing, two-message flow, lock fallback), `app/sniper.py` (`AuthSession.keep_warm`, cookie persistence, `has_active_hold`, `parse_expiry`, `checkout_payload`, safer `extend_holds`), `app/api.py` (resilient `lock_seats`, `access_token` returns renewed cookies), `app/seats.py` (strict adjacency, row sort), `app/notifier.py` (own client, `attempts`, muted `info`), `main.py` (wiring, `keep_warm` task), `tools/open_checkout.py` (rewritten), `.env` (production values, `PUID/PGID` now 1001; secret, not in git), `web/app/api/target/route.ts` (error handling), `README.md` (troubleshooting).

Untouched: `app/models.py`, `app/state.py`, `tools/login.py`, `tools/test_telegram.py`, `deploy/kichole-bot.service`.

## Test results

All ad-hoc (scripts lived in the scratchpad; **no test suite exists in the repo**).

- Live site (Chrome): seat map loads; D17 selected, total shown; no network hold from selecting alone.
- Seat picker on live data (Sony Square, 408 seats): picks J16/J17 (centre, ~62% back). Synthetic: contiguous pair beats aisle-straddling pairs; fallback to split pair works; `AA` sorts after `B`.
- Mock-transport tests: 503,503,200 -> succeeds on attempt 3 with one ticket id; 409 fails fast (1 attempt); `Set-Cookie` persisted to the session file; 401 -> `SessionExpired`; `keep_warm` sends "expired" then "restored" after the file is replaced.
- Monitor against live public data with fake lock/auth: exactly **2** messages sent (available + held).
- Control channel: UI target applied, malformed JSON ignored, bad date ignored, ticket count clamped to 10, deleting the file reverts to `.env`.
- Web container: unauth page 307->/login, unauth API 401, login without Origin 403, wrong password 401, correct login 200 + HttpOnly cookie, authed movies (9 on sale / 7 coming soon), invalid/bad-date/fake-movie PUT rejected, PUT saved, bot picked it up (Sony Square first), PATCH pause and DELETE reset honoured, status visible through the UI API. Dashboard and drawer verified visually in Chrome.
- Docker: `bot` and `web` images build; bot container starts/stops cleanly in dry-run; `docker compose config -q` passes.
- After PUID fix: both containers healthy (`Up`), UI login 200, Start automation 200, bot picked up the UI target, reset removed `target.json`; bot log shows normal warmup/bootstrap.
- **Not tested**: real `lock-seats`/`extend-lock`/`release-seats` calls, real Telegram delivery from the final code (earlier test message went out successfully via the original path), login rate-limit lockout, compose `up` of both services together on a server, behaviour at actual release-day load.
