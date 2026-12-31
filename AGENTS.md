# Asa-OZ™ — Agent Guide

Flask + SQLite + HTMX site and CMS. Production runs on the VPS (Docker Compose behind Traefik); `DEPLOY.md` is the full production runbook (§ 11 covers the VPS).

## Search Cheaply (read this first — token efficiency)

- Code is NOT in the semantic index (retired 2026-10-18: embedding the corpus cost hours of CPU to save cents of tokens). For code use `Grep`/`Glob`; for structure use `graphify`.
- `app.py` is one large module with no factory. Grep for the route or helper you need — do not read the file whole.
- Deployment, env vars, SMTP, Drive/Photos, AdSense, GA4, webhooks, the REST API and the MCP servers are documented in `DEPLOY.md`. Read the relevant section before touching deploy config. The VPS runs the app as the `asaoz-web` Compose service; `/var/www/asa-oz/app` is a git checkout of `master`, so a deploy is `git pull` + `docker compose build` + `docker compose up -d` (run as root; `asaoz` owns the tree and `agent` is not in that group).

## Quick Start

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

# .env is gitignored: SECRET_KEY fails fast; ADMIN_PASSWORD seeds the first boot
python run.py            # 127.0.0.1:5000; HOST/PORT override; debug + reloader on unless FLASK_DEBUG=0
```

`run.py` calls `load_dotenv(override=False)` only for `APP_ENV=dev`, so `.env` supplies defaults and environment variables already set in the shell win. `APP_ENV=test` and `APP_ENV=prod` do not load `.env` (they set `FLASK_SKIP_DOTENV=1`). `APP_ENV=prod python run.py` refuses to start and prints the gunicorn command.

Production entrypoint (from the `Dockerfile`, which sets `APP_ENV=prod` and `PORT=8000`):

```
gunicorn --bind 0.0.0.0:8000 --workers 1 --threads 4 --timeout 120 app:app
```

## Tech Stack

| Layer | Technology |
|---|---|
| Web | Flask 3.1, HTMX, server-rendered Jinja |
| Data | SQLite (WAL; schema and lightweight migrations in `db.py`) |
| Deploy | VPS (`Dockerfile`, `docker-compose.yml`, Traefik, `asaoz_mcp/docker-compose.traefik.yml`) |
| Mail | Zoho Mail over SMTP (`mailer.py`); optional Zoho/ZeptoMail REST path (`ZOHO_ACCESS_TOKEN`) |
| Media | Local uploads under `UPLOAD_DIR`, Google Drive (browse/link/import + disk cache), Google Photos Picker import |
| Payments | None — checkout records orders as enquiries; the on-site store is off by default (`show_store=0`), `/store` and `/product/<id>` 301 to `/essentials` with Shopify and on-site share/QR links |
| Content | CMS (`cms.py`), stories/blog, dynamic pages, testimonials, listening room, redemption codes, Sudoku |
| Automation | JSON REST API `/api/v1`, OpenAPI 3.0.3, MCP server `asaoz_mcp/`, outbound webhooks (`webhooks.py`) |
| Protection | `nh3` sanitising, ALTCHA proof-of-work captcha, CSRF, five-role permissions, rate limits, content versioning |

## Architecture

- `app.py` — the Flask app (`app = Flask(__name__)`, no factory): public pages, cart helpers (`cart_contents`, `save_cart`, …), account (`/account/*`), admin (`/admin/*`), media (`/media`, `/images`), redeem/lounge/games/listening, SEO routes (`/robots.txt`, `/sitemap.xml`, `/ads.txt`), health (`/health`, `/ping`), `_client_ip()`/rate limits, `_url_for` static versioning, and `_current_cms()`.
- `db.py` — SQLite access plus `init_db()` which creates the schema, applies lightweight column migrations, seeds `DEFAULT_SETTINGS`/listening programs/founder story, creates the first admin and migrates it to a `users` row. Tables cover CMS, media, audience, orders, users/audit, login attempts, versions, game scores and redemption codes.
- `cms.py` — CMS schema and resolution. Editable pages: home, about, faq, terms, privacy, policies, contact, sitewide, store, collective, experiences, discover, booking, blog, emails, chrome, account, member; dynamic pages live in the DB.
- `api.py` — `/api/v1` blueprint (92 operations): Bearer/`X-API-Key` auth via `ASAOZ_API_KEY` (fail-closed 503 if unset), `X-Confirm: true` gate for destructive calls, per-IP API rate limit (300/min), request IDs, audit log, in-memory `Idempotency-Key` cache for authenticated mutating requests. `api_catalog.py` is the operation catalog; `openapi.py` generates the OpenAPI **3.0.3** spec (catalog summaries match); `versioning.py` stores page/blog versions; `webhooks.py` delivers signed outbound events.
- `roles.py` — five ranked roles (`superadmin`, `admin`, `digital marketing manager`, `ecommerce manager`, `member`) and the admin route → permission map. A route not in the map fails closed to superadmin-only. `csrf.py` — session CSRF tokens. `captcha.py` — ALTCHA challenge/verify.
- `drive.py`, `photos.py`, `google_creds.py`, `authorize_google.py` — Google integration. Drive requests `drive.readonly` + `drive.file` (uploads are defined but not currently wired to a UI/API route); Photos uses the Picker API with `photospicker.mediaitems.readonly`; `authorize_google.py` can also mint the `analytics.readonly` token used by GA4 reports.
- `mailer.py`, `notify.py` — branded email copy lives in the `emails` CMS page; delivery runs on a background thread (`MAIL_SYNC=1` inline for tests) and logs to `email_log`. Supports SMTP or optional Zoho/ZeptoMail REST (`ZOHO_ACCESS_TOKEN`/`ZOHO_API_URL`, `Zoho-enczapkey` auth header). Admin alerts go to `ADMIN_EMAIL`.
- `games.py` — Sudoku generator/scoring helpers for `/games/sudoku`.
- `run.py` — dev/test entry point and `APP_ENV` switch. `Dockerfile` / `docker-compose.yml` — production web image and Compose service on `asaoz-net`.
- `asaoz_mcp/` — MCP server package (`asaoz_mcp/asaoz_mcp/server.py`, stdio + streamable-http) wrapping the REST API plus workspace-confined filesystem tools, `asaoz_backup`, `ga4_report`, `purge_media`. Production compose is `asaoz_mcp/docker-compose.traefik.yml` behind `mcp.asa-oz.com/<MCP_PATH_TOKEN>/mcp`.
- `templates/` — Jinja (`base.html` shell; public pages; `account/`; `admin/`; `emails/`; `partials/`; `games/`). `static/` — CSS, JS (including vendored `altcha.min.js`, `htmx.min.js`), images, `ads.txt`.
- `tests/` — unit tests (`test_*.py`: accounts, API, API parity, captcha, mailer, MCP, MCP tools, media, rate limits, smoke, users), end-to-end server/seed/audit/style scripts, `db_sync_copy.py`, and live smoke helpers.

## Critical Rules

- **`SECRET_KEY` is required and deliberately fail-fast** — a misconfigured deploy must be loud, not silent. **`ADMIN_PASSWORD` is required on first boot** (see next bullet). In production they live in `/var/www/asa-oz/app/.env` (mode `600`, owned `asaoz:asaoz`); that file is never committed and never baked into the image. Locally they live in the repo-root `.env` (gitignored, mode `600`) loaded by `run.py` in `dev`.
- **`ADMIN_PASSWORD` only seeds the first boot.** It creates the legacy `admins` row (minimum 12 characters), which is migrated to the first `superadmin` in `users`. Afterwards manage accounts, roles and invites at `/admin/users`, and change your own password at `/admin/password`; editing the env var will not update an existing account.
- **Never inline a secret.** `.env` locally and `/var/www/asa-oz/app/.env` on the VPS; repo-local agent keys live in `.kilo/keys/` (gitignored, mode `600`), global key files in `~/.config/opencode/keys/`; `asaoz_mcp/.env.mcp` on the VPS holds `ASAOZ_API_KEY` + `MCP_PATH_TOKEN` and must stay untracked. `.mcp.json` is gitignored (tracked template `.mcp.json.example`).
- **Build-context rules.** The web `Dockerfile` uses `COPY . .`, so `.dockerignore` is the last line of defence. It excludes `.env`/`.env.*` at any depth, `.kilo`, `.opencode`, `.mcp.json` at any depth, and secret file patterns (`client_secret*.json`, `*cred-info*.txt`, `*credentials*.txt`, `gcloud_*.txt`, `*oauth_token*.json`). Never weaken it. Any image built before these rules (the old `asaoz-web` image contained `asaoz_mcp/.env*`) must be removed after replacing it — see `DEPLOY.md` § 11.3.
- **Style fingerprint.** `tests/e2e_styles.py` records the computed style of
  the shell, the typography and the page furniture on every page, and diffs two
  runs of it. Use it to prove a CSS change moved nothing:
  `.venv/bin/python tests/e2e_styles.py --base http://127.0.0.1:5055 --admin --out before.json`,
  make the change, run it again, then
  `.venv/bin/python tests/e2e_styles.py --diff before.json after.json`.
- **Two local servers, two databases.** `python run.py` (port 5000) runs the real
  development database, `instance/asaoz.sqlite3`; `tests/e2e_server.py` (port 5055)
  runs a throwaway fixture with seeded content. The words on the site live in the
  database, so the local dev copy drifts behind the live one — copy it across with
  `.venv/bin/python tests/db_sync_copy.py --from <live.sqlite3> --to instance/asaoz.sqlite3 --scope copy --apply`
  (the live copy comes from the VPS, see § 11.4). `--scope activity` pulls what
  people wrote or bought across instead: feedback, bookings, contacts, journey
  subscribers, orders, waitlist and the email log (`ACTIVITY_TABLES` in
  `tests/db_sync_copy.py`; testimonials are not included). `--replace` makes
  the local rows match the live ones exactly.
- **Tests and end-to-end audit harness.** Unit tests run with
  `.venv/bin/python -m unittest discover -s tests -v`. `tests/e2e_server.py`
  runs the app against an isolated database (no mail, no Drive),
  `tests/e2e_seed.py` fills it with representative content, and
  `tests/e2e_audit.py` crawls every public and admin page at desktop, tablet and
  mobile, capturing JavaScript errors, failed requests, broken images, horizontal
  overflow and dead links. Run it before a release:
  `.venv/bin/python tests/e2e_server.py --port 5055 --fresh` then
  `.venv/bin/python tests/e2e_audit.py --base http://127.0.0.1:5055`.
- **Three environments, one switch.** `APP_ENV` is `dev` (default), `test` or
  `prod`; `run.py` loads `.env` only in `dev` and never with `override=True`, and
  sets `FLASK_SKIP_DOTENV=1` for `test`/`prod` so Flask cannot pull production
  credentials into a dev server. Production is gunicorn; `APP_ENV=prod python
  run.py` refuses to start and prints the command. `FLASK_DEBUG` defaults to `1`
  in `dev` (debug + reloader); set `FLASK_DEBUG=0` to disable both. `FLASK_ENV`
  is not used (Flask removed it in 3.0; the VPS `.env` still carries it as a
  legacy key).
- **Captcha and rate limits.** Public forms, story submission, member sign-up
  and admin sign-in are protected by ALTCHA, a proof-of-work captcha with no
  account, no API key and no third-party request: the widget is vendored at
  `static/js/altcha.min.js`, the server side is `captcha.py` (key from
  `CAPTCHA_HMAC_KEY`, or derived from `SECRET_KEY`; difficulty via
  `CAPTCHA_MAX_NUMBER`, default 100000), and the `captcha_enabled` setting
  switches it off. Signed-in users (`session["user_id"]`) are exempt.
  Login lockout is in `db.login_lockout`; form/API rate limits are in
  `app.py` (`_RATE_LIMITS`, keyed by `_client_ip()`, which honours the last
  `X-Forwarded-For` hop only when `TRUST_PROXY=1`).
- **Management API and MCP.** The site exposes a JSON REST API at `/api/v1`
  with 92 operations, authenticated by the single env key `ASAOZ_API_KEY`
  (fail-closed: unset means disabled/503) via `Authorization: Bearer` or
  `X-API-Key`. Mutations are audited via `_audit` except `/webhooks/test`;
  destructive calls (`DELETE`, `/import`, `/drive/purge`, `/revert/…`) require
  `X-Confirm: true`; API requests are rate-limited per IP and get an
  `X-Request-Id`. Authenticated mutating calls that send `Idempotency-Key`
  replay the first 2xx JSON response from an in-memory per-process cache.
  A generated OpenAPI **3.0.3** spec is served at
  `/api/v1/openapi.json` and `/api/v1/openapi.yaml` (catalog summaries match).
  Content edits are versioned (`versioning.py`);
  revert via `/api/v1/.../versions` / `/revert/{id}`.
  The MCP server lives at `asaoz_mcp/asaoz_mcp/server.py` (run with
  `.venv/bin/python -m asaoz_mcp.asaoz_mcp.server`) and wraps the API plus
  filesystem tools confined to `ASAOZ_FS_ROOT`, `asaoz_backup`, `ga4_report`
  and `purge_media`. Local `.mcp.json` (gitignored) enables `asaoz` and
  `playwright`; `github-edrayel` and `chrome-devtools` are listed but disabled.
  `.mcp.json.example` is the tracked template for the three non-`asaoz` servers.
  Production runs as `asaoz-mcp` from
  `asaoz_mcp/docker-compose.traefik.yml` at
  `https://mcp.asa-oz.com/<MCP_PATH_TOKEN>/mcp`, with `asaoz_mcp/.env.mcp`.
- **Member accounts and staff roles.** A `member` is a public-site account:
  sign up at `/account/signup` (email confirmation via `/account/verify/<token>`,
  account starts `invited` until confirmed), then sign in, manage profile, see
  their own orders (`/account/orders`), add testimonials and leave feedback.
  Orders are matched by account id, and by email only once the address is
  verified, so nobody can claim another person's order by signing up with their
  address. Staff accounts (the other four roles) are managed at `/admin/users`
  with invitations (`/invite/<token>`), role/status controls and an audit log.
  The member area is in `templates/account/`, the permission matrix in
  `roles.py`, and the data in `db.py`.
- **Newer site surfaces.** `/redeem` (redemption codes) unlocks `/lounge`,
  `/listening` and `/games/sudoku` (the session flag is `asa_redeemed`).
  `/blog/submit` accepts community stories; published stories appear at
  `/blog/<slug>`. Outbound webhooks (`order.created`, `booking.created`,
  `feedback.created`, `contact.created`, `waitlist.created`,
  `journey.subscribed`, `testimonial.created`) are configured in settings.
  GA4 loads only after cookie consent; ads load only with consent + publisher id.
- **Kilo is the agent runtime here; OpenCode is retired.** Project config is `kilo.json` (repo root) and `.kilo/` (with real keys under `.kilo/keys/`, gitignored); project MCP servers defined there are `zapier-asaoz`, `cloudflare-asaoz` and `gcloud-asaoz`. The user-level `~/.config/kilo/kilo.jsonc` holds shared servers. Global key files for agent references live under `~/.config/opencode/keys/` (mode `600`), referenced as `"{file:~/.config/opencode/keys/<name>"}`. Anything committed must carry placeholders only — never real credentials.
- `app.py` is large — grep for the symbol rather than dumping it into context.
