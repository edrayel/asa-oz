# Deploying Asa-OZ™

Flask + SQLite + HTMX. Production runs on the VPS (Docker Compose behind
Traefik — see § 11). Render was retired on 20 October 2026 and the Render
service was deleted. This document covers the full setup: env vars, secrets,
the admin, the CMS, the SMTP provider (Zoho Mail), Google Drive as an admin
media library, and Google AdSense.

## 1. Required environment variables

The app refuses to start without these two. They are not defaulted to
placeholder strings — fail-fast is intentional so a misconfigured deploy is
loud, not silent.

| Var | Purpose | How to set |
|---|---|---|
| `SECRET_KEY` | Flask session signing key (≥ 48 random bytes) | `python -c 'import secrets; print(secrets.token_urlsafe(48))'` |
| `ADMIN_PASSWORD` | Initial admin password (≥ 12 chars). Used only on first boot to seed the admin row, then change it at `/admin/password`. | A long random string or a passphrase. |

On the VPS both live in `/var/www/asa-oz/app/.env` (mode `600`, owned by
`asaoz:asaoz`; `agent` is not in the `asaoz` group). Locally they live in the
repo-root `.env` (gitignored, mode `600`), which `run.py` loads in `dev` with
`override=False` — variables already exported in the shell win over the file.
Neither file is committed.

`ADMIN_PASSWORD` matters more than it looks. On first boot `init_db()` seeds
the legacy `admins` row from it (minimum 12 characters) and raises
`RuntimeError` if it is missing while that table is empty; the row is then
migrated into the `users` table as the first `superadmin` account. On a
database that has already been seeded the app boots without it, which hides the
problem until the day something resets the database: the deploy then
crash-loops and the site goes down. Keep it set. After first boot, manage
accounts and roles under `/admin/users`; changing the env var does not update
an existing account.

## 1.1 Persistence

The container filesystem is **ephemeral**: `docker compose build` replaces the
image and a recreated container starts with an empty `/app`. Everything the
app writes therefore has to live in the bind-mounted volume:

```
DATABASE=/data/asaoz.sqlite3
UPLOAD_DIR=/data/uploads
```

`docker-compose.yml` maps the host's `/var/www/asa-oz/data` to `/data`
inside the container, so those two paths are the same files seen from both
sides. The host directory survives rebuilds, container recreation and
reboots.

Two things can still lose the data: the host disk being replaced, and
deleting `/var/www/asa-oz/data` by hand. Take a backup before any risky
operation; see § 11.4.

## 2. Optional environment variables

All other vars are optional. If a var is missing, the corresponding
feature degrades gracefully (no email sent, no payment, no Drive, no ads).

### 2.1 Email (Zoho Mail)

If any of these are unset, every notification (booking / contact / feedback
/ waitlist / order) is silently skipped — the form still saves to the DB.

Asa-OZ™ uses **Zoho Mail** for transactional email. The mailbox lives on
Zoho's **EU** data centre — `asa-oz.com` is verified there
(`zoho-verification=…zmverify.zoho.eu`), so the SMTP host is `smtppro.zoho.eu`.
Use `smtp.zoho.eu` for a plain personal account, or swap the `eu` for `com` /
`in` if the account is ever moved to another data centre.

| Var | Value | Purpose |
|---|---|---|
| `SMTP_HOST` | `smtppro.zoho.eu` | Zoho EU outgoing server (custom-domain accounts). |
| `SMTP_PORT` | `587` | STARTTLS. Port `465` switches to implicit TLS automatically (or set `SMTP_USE_SSL=1`). |
| `SMTP_USERNAME` | `info@asa-oz.com` | The full mailbox address. |
| `SMTP_PASSWORD` | The mailbox password, or an app password if 2FA is enabled on the Zoho account. | Generate an app password at <https://accounts.zoho.eu> → Security → App Passwords. |
| `ADMIN_EMAIL` | `info@asa-oz.com` | Recipient for admin notifications. |
| `FROM_EMAIL` | Defaults to `SMTP_USERNAME`. | Override only if you want a different Reply-To or display name (set the display name in the Zoho account, not here). |

Notes specific to Zoho:
- If you enable 2FA on the Zoho account, **app passwords are required**.
  A regular login password will be rejected.
- The `From` address in outgoing mail must match the SMTP account (or one
  of its aliases) or Zoho will return `Relaying disallowed`.
- The VPS has no SMTP egress restriction, so all three ports work normally.
  If a send fails with `TimeoutError`, check the host's outbound firewall
  before suspecting the credentials.
- Add SPF / DKIM / DMARC records on `asa-oz.com` once you have a
  stable sending domain to improve deliverability. Note also that
  `asa-oz.com` currently has no MX record, so `info@asa-oz.com` cannot receive
  replies and `Reply-To` on outgoing mail is a dead end until one exists.

Local development: the credentials are never committed. Put the vars in the
repo-root `.env` (gitignored, mode `600`); `run.py` loads it in `dev`, and
variables already exported in the shell win over the file:

```dotenv
SMTP_HOST=smtppro.zoho.eu
SMTP_PORT=587
SMTP_USERNAME=info@asa-oz.com
SMTP_PASSWORD=<mailbox or app password>
FROM_EMAIL=info@asa-oz.com
ADMIN_EMAIL=info@asa-oz.com
```

The separate global key-file convention (`~/.config/opencode/keys/`, mode
`600`, referenced by agent configs) is not what the web app reads; the app
reads the environment/`.env` only.

In production the same vars live in `/var/www/asa-oz/app/.env`; editing that
file changes nothing until the container is recreated
(`docker compose up -d --force-recreate`). The database is not affected by a
restart.

Optional helpers (not set in production today):

| Var | Purpose |
|---|---|
| `SMTP_USE_SSL` | `1` forces implicit TLS. Without it, implicit TLS is used automatically on port 465, STARTTLS on other ports when offered. |
| `ZOHO_ACCESS_TOKEN` | Enables an alternative Zoho/ZeptoMail REST path in `mailer.py` instead of SMTP. |
| `ZOHO_API_URL` | Overrides that path's endpoint (default `https://api.zeptomail.com/v1.1/email`). The token is sent as `Authorization: Zoho-enczapkey <token>`. |
| `MAIL_SYNC` | `1` delivers inline (tests); leave unset in production so forms don't wait on mail. |

#### Automatic emails

Every message is sent through `mailer.py`, which renders a branded HTML and
plain-text pair and hands delivery to a background thread, so a slow SMTP
handshake never delays a form submission.

| Flow | Trigger | Goes to |
|---|---|---|
| Newsletter: confirm your email | `/journey` signup | the person signing up |
| Newsletter: welcome | the confirm link is opened | the confirmed subscriber |
| Contact acknowledgement | `/contact-msg` | the person who wrote in |
| Discovery call confirmation | `/booking` | the person booking |
| Order confirmation | `/checkout` | the buyer |
| Story acknowledgement | `/blog/submit` | the person submitting |
| Member email confirmation | `/account/signup` (also account resend and admin "verify") | the member |
| Staff invitation | `/admin/users` create or re-invite | the invited user |
| Admin alerts | all of the above, plus feedback and orders | `ADMIN_EMAIL` |

Wording lives in the admin under **Pages → Emails** (the `emails` CMS page),
so no deploy is needed to change a subject or a paragraph. Each message can be
switched off under **Settings → Email**. Delivery history, including failures
and skips, is listed under **Emails** in the admin (`email_log` table).

The newsletter uses double opt-in: a signup is stored as `pending` and only
becomes `confirmed` when the emailed link is opened. Welcome mail is sent once,
on that first confirmation, and carries `List-Unsubscribe` plus
`List-Unsubscribe-Post` headers for one-click unsubscribe.

Two things to know:

- `MAIL_SYNC=1` makes sends synchronous. It exists for tests; leave it unset
  in production or every form POST waits on SMTP. Note that the optional
  Zoho REST path (`ZOHO_ACCESS_TOKEN`) has not been exercised in production;
  SMTP is the live delivery path.

### 2.2 Google Drive and Google Photos (admin media library)

Both integrations act as the Google account that granted consent, each from a
refresh token. Drive can browse, import and link; Photos can only import.

| Var | Purpose |
|---|---|
| `GOOGLE_DRIVE_CREDENTIALS` | An authorized-user token (a path or the raw JSON) written by `authorize_google.py`. A service-account key also works here. Scopes: `drive.readonly` + `drive.file` (the latter is the narrow app-owned write scope; see below). |
| `GOOGLE_DRIVE_FOLDER_ID` | Drive folder to browse by default. Optional; defaults to My Drive. |
| `GOOGLE_PHOTOS_CREDENTIALS` | An authorized-user token for the Photos Picker. Scope: `photospicker.mediaitems.readonly`. |

#### One-time authorisation

The credential stored in the Cloud project is a **Web OAuth client**. It is not
enough on its own: it identifies the application, but carries no user consent
and no refresh token. Pointing `GOOGLE_DRIVE_CREDENTIALS` straight at
`client_secret_*.json` fails with an error saying exactly that.

One consent run mints the refresh token both integrations use:

```bash
.venv/bin/python authorize_google.py                    # Drive + Photos + Analytics scopes (default "both")
.venv/bin/python authorize_google.py --scopes drive     # Drive only
.venv/bin/python authorize_google.py --scopes photos    # Photos Picker only
.venv/bin/python authorize_google.py --scopes analytics # GA4 Data API only
```

The script listens on an already-registered redirect
(`http://localhost:5000/auth/callback`), prints the consent URL, and writes the
token to `~/.config/opencode/keys/asa-oz_google_oauth_token.json` (mode `600`,
outside the repo). It uses PKCE, never prints a secret, and explains the usual
Google error codes (`invalid_scope`, `redirect_uri_mismatch`, `access_denied`)
rather than failing silently. Pass `--no-browser` to print the URL instead of
opening one. It locates the OAuth web client JSON from
`GOOGLE_OAUTH_CLIENT_SECRETS`, `--client-secrets PATH`, or a single
`client_secret*.json` in the repo root. Rotating is a one-file change; re-run
the script with `--out`.

Then export, following this repo's one-file-per-secret convention:

```sh
export GOOGLE_DRIVE_CREDENTIALS="$HOME/.config/opencode/keys/asa-oz_google_oauth_token.json"
export GOOGLE_PHOTOS_CREDENTIALS="$GOOGLE_DRIVE_CREDENTIALS"
```

In production both live in `/var/www/asa-oz/app/.env`; recreate the
container after changing them.

#### Refresh tokens expire after 7 days in Testing

While the OAuth consent screen's publishing status is **Testing** and the user
type is **External**, Google issues a refresh token that expires in 7 days — a
documented behaviour, not a bug here. The symptom is Drive and Photos suddenly
returning `invalid_grant` and `/health` reporting `drive: false`.

Either re-run `authorize_google.py` weekly, or publish the consent screen
(**Publish app**) so tokens stop expiring. Publishing is the real fix; the
Drive, Photos and Analytics scopes are sensitive, so Google may require
verification before it applies to accounts other than test users. For a
single-owner admin tool, staying in Testing with the owner listed under
**Test users** is the lowest-friction option.

#### Google Drive

Browse a folder in `/admin/drive`, then **import** a file (bytes are copied into
`UPLOAD_DIR`, `source='drive-import'`, served by the normal `/media/<path>`
route) or **link** it (`source='drive'`, streamed live through
`/media/drive/<id>/<name>` from a stable file id, cached on disk and at the
edge — see § 11.12). Google-native files (Docs, Sheets, Slides) have no raw
bytes and are hidden. Browse/import/link are read-only operations, but the
credential also requests `drive.file` and `drive.py` contains an `upload_file()`
helper; no admin route or API operation currently calls it.

If the browser cannot list anything, check the account that consented can
actually see the folder: consent grants access to *that account's* Drive, so a
folder shared with a different Google account is invisible.

#### Google Photos

**The Library API can no longer read an existing library.** After 31 March
2025 Google removed the `photoslibrary.readonly`, `photoslibrary.sharing` and
`photoslibrary` scopes; the Library API now only reads media the app itself
uploaded. Any older integration that browsed a whole library is dead. The
**Picker API** is the only supported replacement, and it is interactive by
design:

1. `/admin/photos` → **Start picking session**
2. open the picker link and select photos inside Google Photos
3. the page polls itself and, once Google reports the selection, lists what was picked
4. **Import** copies the bytes into the media library (`source='photos'`)

Consequences worth knowing before promising the feature to anyone:

- **There is no unattended sync.** A human has to pick, every time. Nothing can
  list your library in the background.
- **Picks are always imported, never linked.** A picked item's `baseUrl` expires
  within minutes, so there is nothing stable to stream from — unlike Drive,
  which links by file id.
- **Service accounts are not supported** by the Photos APIs at all.
- **Phone originals are often HEIC**, which browsers cannot render. Those items
  are skipped and reported rather than imported as broken images.
- A pick's id is stable across sessions, so re-picking the same photo is
  recognised and not imported twice.
- The scope is sensitive: publishing the app publicly triggers Google's
  verification review, and the Photos APIs have their own separate policy
  review on top of OAuth verification.

Health check note: `/health` exercises the database and Drive but deliberately
not Photos. A Picker session is a limited resource per user and creating one as
a probe would burn it; Drive is a cheap read that genuinely proves the
credential works.

Sources (verified against these, not written from memory):
- [Updates to the Google Photos APIs](https://developers.google.com/photos/support/updates)
- [Google Photos Picker API: get started](https://developers.google.com/photos/picker/guides/get-started-picker)
- [Google Photos APIs: authorization scopes](https://developers.google.com/photos/overview/authorization)
- [Using OAuth 2.0 to Access Google APIs](https://developers.google.com/identity/protocols/oauth2)

### 2.3 App

| Var | Default | Purpose |
|---|---|---|
| `APP_URL` | `https://asa-oz.com` | Canonical public site URL. Drives emailed confirm and unsubscribe links, the email logo, OG tags and the sitemap. Set it in the production `.env`. A local run can set `APP_URL=http://localhost:5000` to get clickable local links. |
| `DATABASE` | `instance/asaoz.sqlite3` | SQLite file path (`/data/asaoz.sqlite3` in production). |
| `UPLOAD_DIR` | `instance/uploads/` | File-upload directory (`/data/uploads` in production). |
| `MAX_UPLOAD_MB` | `20` | Max upload size in MB. Enforced at the Werkzeug level (413 on oversize). |
| `APP_ENV` | `dev` | `dev` / `test` / `prod`; see § 8.1. The `Dockerfile` sets `prod`. |
| `FLASK_DEBUG` | `1` in `dev` | Set to `0` to disable debug + reloader in `dev`. |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | Bind address for `python run.py`. The `Dockerfile` sets `PORT=8000` and gunicorn binds `0.0.0.0`. |
| `TRUST_PROXY` | unset | Set to `1` behind Traefik so `_client_ip()` reads the **last** `X-Forwarded-For` hop. Production sets it. |
| `DRIVE_CACHE_DIR` | `<dirname(UPLOAD_DIR)>/cache/drive` | Disk cache for linked Drive media (see § 11.12). |
| `DRIVE_CACHE_TTL` | `86400` | Seconds a cached Drive file is considered fresh. |
| `CAPTCHA_HMAC_KEY` | derived from `SECRET_KEY` | ALTCHA signing key; see § 11.6. |
| `CAPTCHA_MAX_NUMBER` | `100000` | ALTCHA proof-of-work difficulty ceiling. |
| `BACKUP_DIR` | `<dirname(DATABASE)>/backups` | Pre-restore JSON snapshots written by `POST /api/v1/import`. The default is next to the database, so production writes to `/data/backups` (writable) without extra configuration. The MCP `asaoz_backup` tool writes SQLite snapshots to `<FS_ROOT>/data/backups` (`/data/backups` on the VPS) independently of this var. |
| `GA_MEASUREMENT_ID` | unset | GA4 measurement id (`G-T0YYX2DWYY` in production); exposed to the page and loaded only after consent. |
| `GA_PROPERTY_ID` | unset | GA4 property used by the `analytics` API/MCP report (`571614808` in production). |
| `CLOUDFLARE_API_TOKEN` / `CLOUDFLARE_ZONE_ID` | unset | Optional Cloudflare cache purge credentials; see § 11.12. |
| `PYTHON_VERSION` | `3.12` | Present in the production `.env` as metadata; the image is already `python:3.12-slim`. |
| `FLASK_ENV` | — | **Not used.** Flask 3 removed it. The production `.env` still contains a legacy `FLASK_ENV=production` line; nothing reads it. |

### 2.4 Management API and MCP

| Var | Purpose |
|---|---|
| `ASAOZ_API_KEY` | Bearer token for `/api/v1` (sent as `Authorization: Bearer …` or `X-API-Key`). If unset, the API is disabled (503). Generate with `openssl rand -hex 32`. Store in `.env` (mode 600). |

The REST API has **92 operations** under `/api/v1`; the catalog is
`api_catalog.py`, and a generated **OpenAPI 3.0.3** spec is served at
`/api/v1/openapi.json` and `/api/v1/openapi.yaml` (both require the API key).
Every response carries `X-Request-Id`; mutations are audited via `_audit`
(except `/webhooks/test`); requests are rate-limited per IP
(300/min); destructive calls (`DELETE`, `/import`, `/drive/purge`, `/revert/…`)
require `X-Confirm: true`. Authenticated mutating calls that send
`Idempotency-Key` replay the first 2xx JSON response from an in-memory cache
held per process (not shared across restarts). Content edits are versioned in
`versioning.py`; list/restore versions through the `/versions` and
`/revert/{id}` endpoints.

The MCP server (`asaoz_mcp/asaoz_mcp/server.py`) wraps those operations plus
workspace-confined filesystem tools (`ASAOZ_FS_ROOT`), `asaoz_backup`,
`ga4_report` and `purge_media`. It needs:

| Var | Purpose |
|---|---|
| `ASAOZ_BASE_URL` | API base URL (default `https://asa-oz.com`). |
| `ASAOZ_API_KEY` | Same API key as above. |
| `ASAOZ_FS_ROOT` | Confines filesystem tools; production sets `/workspace`. |
| `ASAOZ_MCP_TRANSPORT` | `stdio` locally (default) or `streamable-http` in production. |
| `FASTMCP_HOST` / `FASTMCP_PORT` | HTTP bind for streamable-http (`0.0.0.0` / `8000`). |
| `FASTMCP_STREAMABLE_HTTP_PATH` | Production `/<MCP_PATH_TOKEN>/mcp`. |

Locally it is configured in the gitignored `.mcp.json` (`asaoz` is enabled and
points at `https://asa-oz.com`; it reads the API key from
`~/.config/opencode/keys/` via a `{file:…}` reference or the local environment).
In production it runs as the `asaoz-mcp` container from
`asaoz_mcp/docker-compose.traefik.yml`, with `asaoz_mcp/.env.mcp` (untracked,
mode `600`) holding `ASAOZ_API_KEY` and `MCP_PATH_TOKEN`; the endpoint is
`https://mcp.asa-oz.com/<MCP_PATH_TOKEN>/mcp`. Note that the path token is the
credential for streamable-http clients (see § 11.9).

### 2.5 Google AdSense (only after AdSense approval)

| Var | Purpose |
|---|---|
| `ADSENSE_PUBLISHER_ID` | Your AdSense `ca-pub-XXXXXXXXXXXXXXXX` ID. If unset, the AdSense script does not load. |

**Current state (December 2026):** `ADSENSE_PUBLISHER_ID` is not set in the
production `.env`, and `static/ads.txt` still contains the
`pub-XXXXXXXXXXXXXXXX` placeholder. The AdSense account is still at sign-up;
see § 5 for the steps once approved.

## 3. The admin / CMS

- Login at `/admin` (`/admin/login`) with the seeded `admin` account and the
  value of `ADMIN_PASSWORD` on first boot.
- **Change the password** at `/admin/password` on the first login.
- **Five roles** (`roles.py`): `superadmin`, `admin`,
  `digital marketing manager`, `ecommerce manager`, `member`. Staff accounts
  are managed under **System → Users** (`/admin/users`) with invitations
  (`/invite/<token>`), role/status controls and an audit log. Roles are ranked:
  nobody can create or promote above their own rank; a route missing from
  `ROUTE_PERMISSIONS` fails closed to superadmin-only.
- **Admin sections** (`templates/admin/_nav.html`, permission-filtered):
  - **Overview** — dashboard
  - **Content** — Stories (blog), Pages, Dynamic Pages, Navigation, Brand,
    Listening Room
  - **Media** — Files, Drive, Photos
  - **Shop** — Products, Redemption Codes, Orders
  - **Audience** — Feedback, Journey, Bookings, Contacts, Testimonials
    (waitlist has its own admin page/CSV export too)
  - **System** — Emails (log), Users, Restore (`/admin/import`), Settings,
    Password
- **CMS-managed pages** (`cms.PAGES`): home, about, faq, terms, privacy,
  policies, contact, sitewide, store, collective, experiences, discover,
  booking, blog, emails, chrome, account, member. Dynamic pages live in the
  database and appear at `/page/<slug>`.
- Drag-to-reorder sections per page; toggle each section's `active` flag
  to hide/show it. Page and blog edits are versioned (`versioning.py`).
- The **Brand** admin only manages `logo`, `logo_alt`, and `favicon`.
  Brand colours were removed because they didn't actually wire through to
  the CSS.
- **Store** is off by default (`show_store=0`): `/store` and `/product/<id>`
  301 to `/essentials`, which links to Shopify and, when enabled, the on-site
  store. Checkout records an order as an enquiry (no payment processor).
  Share/QR controls live on `/essentials` (and admin settings) and point to
  stable allowlisted routes: `/go/shopify` and `/go/store`, with cached
  `/qr/shopify.svg|png` and `/qr/store.svg|png` images (plus per-product
  `/qr/product/<id>.svg|png`). **Booking** is controlled by the
  `booking_enabled` setting.
- Members sign up at `/account/signup`; accounts are created `invited` and
  become active after email confirmation (`/account/verify/<token>`).
- All admin POSTs require a valid CSRF token (auto-injected by the
  `{{ csrf_input() }}` helper).
- Rich-text fields are sanitized server-side with `nh3` (tight allow-list
  of tags, `http(s)/mailto/tel` URL schemes only).

## 4. SEO and social

- `robots.txt` is served at the root, references `/sitemap.xml`.
- `sitemap.xml` is generated by Flask: a fixed list of public routes
  (`/`, `/collective`, `/about`, `/experiences`, `/essentials`, `/discover`,
  `/blog`, `/faq`, `/terms`, `/privacy`, `/policies`, `/contact`), every
  active dynamic page (`/page/<slug>`) and every published story
  (`/blog/<slug>`).
- `ads.txt` is served at the root with the IAB-required placement (currently
  the placeholder line from `static/ads.txt`; see § 2.5).
- Open Graph + Twitter Card meta is rendered on every page from
  per-page CMS content. The default `og:image` is
  `static/images/og-default.svg`.
- JSON-LD `Organization` schema is emitted on every page. To add per-page
  schemas (`FAQPage`, `Product`, etc.), override the `{% block jsonld %}`
  in the child template.

### 4.1 Open Graph image

The default is a 1200×630 branded SVG. If you want a raster:

1. Export the SVG to a 1200×630 PNG.
2. Save as `static/images/og-default.jpg`.
3. Update `_og_image_url` in `app.py` to point at the new path.

Per-page overrides: set the `image` field in any page's `hero` CMS
section.

### 4.2 Image optimization (one-time)

The marquee uses large WhatsApp JPEGs. To reduce payload, convert the
biggest ones to WebP. The marquee seeding code (`app.py:_wall_files`)
already accepts `.webp`, and `app.py` reads by relative path — no other
code change needed.

```python
import glob, os
from PIL import Image
for src in glob.glob("images/wall-of-memories/*") + glob.glob("images/founder/*"):
    if not src.lower().endswith((".jpg", ".jpeg")): continue
    if os.path.getsize(src) <= 200 * 1024: continue
    dst = os.path.splitext(src)[0] + ".webp"
    if os.path.exists(dst): continue
    Image.open(src).save(dst, "WEBP", quality=80, method=6)
```

The marquee is committed to the repo and only seeded on the very first
run; the WebP conversion takes effect on the next fresh-DB deploy, or
after the admin re-uploads the marquee image list via the CMS.

## 5. Google AdSense

The site is AdSense-ready out of the box. Ad slots do not render unless
both `ADSENSE_PUBLISHER_ID` is set **and** the `show_ads` setting is on
(it's on by default, toggle in `/admin/settings`).

1. Replace the `XXXXXXXXXXXXXXXX` placeholder in `static/ads.txt` with
   your real AdSense publisher ID.
2. Set the `ADSENSE_PUBLISHER_ID` env var to the same value.
3. After the first deploy with that env var, the AdSense script loads.
   The auto-ads feature injects units.
4. Replace the placeholder `data-ad-slot` values in
   `templates/partials/ads.html` with your real slot IDs once AdSense
   approves your account. (The placeholders are the ones currently in
   `templates/index.html`, `templates/store.html`, etc.)

The cookie banner fires `gtag('consent', 'update', …)` against Google's
Consent Mode v2 signals. The default signals (before the user clicks
anything) are `denied` for `ad_storage`, `ad_user_data`,
`ad_personalization`, and `analytics_storage`. A user "Accept all"
upgrades all four to `granted`. A user "Reject non-essential" keeps
them all at `denied`.

The privacy policy's CMS section 4a "Advertising (Google AdSense)" is
pre-filled with the AdSense disclosure language. Edit it from
`/admin/pages/privacy` if you need to tweak it.

## 6. Health check

`GET /health` returns a JSON status report. It exercises the SQLite
database and, only if `GOOGLE_DRIVE_CREDENTIALS` is configured, Google Drive.
Returns HTTP 200 with `{"status": "ok", "db": true, "drive": true}` (the
`drive` key is absent when Drive is not configured — that is not an error).
If anything fails it returns HTTP 503 with `"status": "degraded"` and
`db_error` and/or `drive_error`. Use this URL as the container healthcheck
(see `Dockerfile`). The API's `GET /api/v1/health` (API key required) is a
different, simpler check: database only, `{"status": "ok", "db": "ok"}`.

`GET /ping` is a cheap no-op alias returning `{"status": "ok"}` — used by the
keep-alive cron.

## 7. MCP servers (Kilo and OpenCode)

Kilo is the agent runtime for this repo; OpenCode is retired. The project
Kilo config is `kilo.json` at the repo root. It defines three project MCP
servers, all enabled:

- `zapier-asaoz` (remote URL with its token from `.kilo/keys/zapier_asaoz_mcp_token`)
- `cloudflare-asaoz` (via `mcp-remote`, headers from `.kilo/keys/cloudflare_asaoz_headers.txt`)
- `gcloud-asaoz` (local `gcloud-mcp`; see § 11.11)

The user-level `~/.config/kilo/kilo.jsonc` holds the shared servers used
across projects.

Credentials never live in git. Two conventions are in use:

- **Global key files.** One file per credential under
  `~/.config/opencode/keys/` (mode `600`); a config references one with
  `"{file:~/.config/opencode/keys/<name>}"` or a path. Used by `.mcp.json`
  (e.g. `github_edrayel_pat`, the AsaOZ API key) and by `authorize_google.py`.
- **Repo-local Kilo keys.** `.kilo/keys/` (gitignored, mode `600`) holds the
  Kilo MCP tokens referenced by `kilo.json`; `.kilo/mcp.example.json` shows the
  placeholder shape.

The repo's `.mcp.json` is **gitignored** and holds the local, real
configuration for:

- `github-edrayel` — disabled;
- `playwright` — enabled;
- `chrome-devtools` — disabled;
- `asaoz` — enabled; runs `.venv/bin/python -m asaoz_mcp.asaoz_mcp.server`
  with `ASAOZ_BASE_URL=https://asa-oz.com` and the API key in
  `ASAOZ_API_KEY`.

Copy `.mcp.json.example` to `.mcp.json` and fill in the placeholders to
recreate it (the template covers `github-edrayel`, `playwright` and
`chrome-devtools`; add the `asaoz` block manually). After editing it, restart
the agent or run `/mcp` inside an active session to pick up the change.

## 8. First-time local setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

cat > .env <<EOF
SECRET_KEY=$(.venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(48))')
ADMIN_PASSWORD=$(.venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(16))')
EOF
chmod 600 .env

# Optional: Google Drive / Photos (see § 2.2). Run once, approve in the browser.
.venv/bin/python authorize_google.py
# then add to .env:
#   GOOGLE_DRIVE_CREDENTIALS=/home/<you>/.config/opencode/keys/asa-oz_google_oauth_token.json
#   GOOGLE_PHOTOS_CREDENTIALS=<same path>

.venv/bin/python run.py    # dev server, http://127.0.0.1:5000
```

Log in at `/admin` with the value of `ADMIN_PASSWORD`. `.env` is gitignored and
must never be committed; shell exports still override values in it for a
single run.

### 8.1 The three environments

`APP_ENV` picks the environment. It defaults to `dev`.

| `APP_ENV` | What it does | Entry point |
|---|---|---|
| `dev` | Loads `.env` with `override=False` (real environment variables win); debug + reloader on unless `FLASK_DEBUG=0` | `python run.py` |
| `test` | Does **not** load `.env` (`FLASK_SKIP_DOTENV=1`); debug off | `python run.py`, the test suite, the audit harness |
| `prod` | **Refuses to start** and prints the gunicorn command; does not load `.env` (`FLASK_SKIP_DOTENV=1`) | `gunicorn` (the Docker image) |

`FLASK_ENV` is not used: Flask removed it in 3.0, and `APP_ENV` says what it
means in every environment.

**The trap this avoids.** Flask's `app.run()` calls
`flask.cli.load_dotenv()`, which reads the `.env` next to the app and hands a
dev server the production SMTP and Google credentials — a local server can
send real mail. So:

- in `dev` the file is loaded by `run.py` itself, with `override=False`, so a
  value already in the environment wins;
- in `test` and `prod` `run.py` sets `FLASK_SKIP_DOTENV=1` and never calls
  `load_dotenv()`, so the file is not read at all;
- production never runs `app.run()`: the image's entrypoint is gunicorn, and
  the environment comes from the host's `.env` via Compose `env_file` (see
  § 11.1).

If you need one value changed for a single run, export it — the environment
beats the file:

```bash
SECRET_KEY=$(openssl rand -hex 32) .venv/bin/python run.py
```

## 9. Production checklist

- [ ] `SECRET_KEY` set to a random 48+ byte value
- [ ] `ADMIN_PASSWORD` set to a strong (≥ 12 char) initial value, then
      changed at `/admin/password`
- [ ] `APP_URL` is `https://asa-oz.com` so emailed links and OG tags use the
      live domain
- [ ] `SMTP_*` set with Zoho Mail credentials (use an app password if 2FA
      is enabled on the Zoho account)
- [ ] `authorize_google.py` run once, with `GOOGLE_DRIVE_CREDENTIALS` (and
      optionally `GOOGLE_PHOTOS_CREDENTIALS`) pointing at the token file, if you
      want the admin Drive browser and Photos import
- [ ] OAuth consent screen published, or a weekly `authorize_google.py` re-run
      scheduled — Testing-mode refresh tokens expire after 7 days
- [ ] First boot logs `boot: drive configured=True` (or `False` if
      intentionally skipped) and `boot: photos configured=…`
- [ ] First boot logs `boot: email configured=True host=smtppro.zoho.eu`
      (or `False` if mail is intentionally off)
- [ ] `GET /health` returns 200 with all subsystems `true`

## 10. Security model — quick reference

- **CSRF** on browser POST endpoints (public forms, cart, account, admin).
  The `{{ csrf_input() }}` helper injects the token and the server validates
  it with `hmac.compare_digest`. The only token-addressed exception is the
  one-click unsubscribe POST (`/unsubscribe/<token>`). The `/api/v1` REST API
  is not session-based: it authenticates with `ASAOZ_API_KEY` and is not
  subject to CSRF.
- **Session cookies** are `Secure`, `HttpOnly`, `SameSite=Lax`.
- **Passwords** are hashed with `werkzeug.security.generate_password_hash`
  (Werkzeug's current default method — scrypt — with method-prefixed
  verification) and must be at least 12 characters. Login attempts are
  locked out after 5 failures in 15 minutes (`db.login_lockout`).
- **Captcha and rate limits.** Public forms, story submission, member sign-up
  and admin login use the ALTCHA proof-of-work captcha (`captcha.py`, signed
  with `CAPTCHA_HMAC_KEY` or a key derived from `SECRET_KEY`; signed-in users
  are exempt). Per-IP/per-address rate limits live in `app.py` (`_RATE_LIMITS`;
  API 300/min per IP; keyed by `_client_ip()`, which reads the last
  `X-Forwarded-For` hop only when `TRUST_PROXY=1`).
- **Roles and permissions.** Five roles in `roles.py`; admin routes map to
  permissions, and an unmapped admin route is superadmin-only (fail closed).
  The API key is a single full-access key — the API itself is not
  role-scoped.
- **Rich-text content** is sanitized server-side with `nh3` before
  being stored.
- **Navigation URLs** must be `/` or `http(s)/mailto` — anything else
  is rejected at save time.
- **`MAX_CONTENT_LENGTH`** rejects oversize uploads at the Werkzeug
  level (HTTP 413) before they reach the view code. Upload extensions are
  checked against `ALLOWED_EXT` and paths are confined under `UPLOAD_DIR`.
- **Google credentials** (Drive and Photos) never touch the database and are
  never logged. The credential requests `drive.readonly` + `drive.file` for
  Drive (browse/import/link are read-only; the `drive.file` scope and the
  `upload_file()` helper are not wired to a route yet) and
  `photospicker.mediaitems.readonly` for the Photos Picker. The refresh token
  lives outside the repo under `~/.config/opencode/keys/` and is loaded via
  `GOOGLE_DRIVE_CREDENTIALS` / `GOOGLE_PHOTOS_CREDENTIALS`.

## 11. VPS deployment (current production)

Production is served from the VPS. The app runs as the Docker Compose
service `asaoz-web` behind the host's Traefik proxy. The Render service
(`asa-oz-web`) was deleted on 20 October 2026; nothing in the app depends on
it any more.

### 11.1 Layout

| Path | Contents |
|---|---|
| `/var/www/asa-oz/app` | Application code — a **git checkout** of this repo (branch `master`) |
| `/var/www/asa-oz/app/.env` | Production web secrets — mode `600`, owned `asaoz:asaoz`, live on the VPS only, never in git |
| `/var/www/asa-oz/app/asaoz_mcp/.env.mcp` | Production MCP secrets (`ASAOZ_API_KEY`, `MCP_PATH_TOKEN`) — mode `600`, untracked |
| `/var/www/asa-oz/data` | Persistent volume: `asaoz.sqlite3`, `uploads/`, `backups/`, `cache/drive/` |
| `/var/www/asa-oz/data/backups` | Timestamped database snapshots (§ 11.4); the MCP `asaoz_backup` writes here via `/workspace/data/backups` |

`docker-compose.yml` mounts `../data:/data`, and the production `.env` points
`DATABASE=/data/asaoz.sqlite3` and `UPLOAD_DIR=/data/uploads` at that mount.
Nothing the app writes may land outside it — the container filesystem is
ephemeral. The Drive media cache resolves to `/data/cache/drive` because
`DRIVE_CACHE_DIR` defaults to `<dirname(UPLOAD_DIR)>/cache/drive`.

The tree is owned by `asaoz:asaoz` (uid 995, gid 985): `/var/www/asa-oz`,
`app`, `data`, `uploads` and `backups` are mode `750`, files `640`, `.env`
and `.env.mcp` `600`, and `data/cache` / `data/cache/drive` are `755`. The
containers run as `995:985`; neither `agent` nor `edrayel` is in the `asaoz`
group, so deploy/management commands run as root (or via `sudo`). The old
`/home/agent/asa-oz` path is a symlink (root-owned) to `/var/www/asa-oz` for
compatibility with existing scripts and SSH paths.

### 11.2 Deploying a change

```bash
# 1. push the change
git push origin master

# 2. pull it on the VPS as root, restore ownership, rebuild and recreate
ssh root@<vps> 'cd /var/www/asa-oz/app && git pull --ff-only && chown -R asaoz:asaoz /var/www/asa-oz/app && docker compose build && docker compose up -d'

# 3. verify
ssh root@<vps> 'docker logs asaoz-web --tail 20 && curl -fsS https://asa-oz.com/health'
```

The commands must run as **root** (or via `sudo`): `/var/www/asa-oz` is
`750 asaoz:asaoz` and `agent` is not in that group, so `agent` can use Docker
but cannot read the build context. Root's git config has a `safe.directory`
entry for the checkout. Running the pull as root can leave newly written files
root-owned, so the `chown -R asaoz:asaoz` keeps the tree consistent.

`docker compose build` is required after any change — the image bakes the
code in, so a plain `restart` serves the previous build.

The checkout is a plain clone with no tracked modifications; if `git pull`
reports a dirty tree, the working copy has been edited on the server and the
edit has to be discarded or moved into a commit before deploying. `.env` and
`asaoz_mcp/.env.mcp` are untracked and are never touched by `git pull`. As of
30 December 2026 the VPS checkout is at `b48d7e4` (the audit-fix commit), in
sync with origin `master`.

### 11.3 The image must not contain secrets

`Dockerfile` does `COPY . .`, so `.dockerignore` is what keeps production
secrets out of the image layers. The root `.dockerignore` excludes `.env`,
`.env.*`, `.mcp.json` **at any depth** (covering `asaoz_mcp/.env` and
`asaoz_mcp/.env.mcp`), `.git`, `.gitignore`, `instance`, `data`, `.venv`,
`.kilo`, `.opencode`, `.playwright-mcp`, `AGENTS.md`, `DEPLOY.md`, etc., plus
secret file patterns (`client_secret*.json`, `*cred-info*.txt`,
`*credentials*.txt`, `gcloud_*.txt`, `*oauth_token*.json`). Never remove these
from `.dockerignore`.

The old `asaoz-web` image that baked in `/app/asaoz_mcp/.env*` was replaced on
30 December 2026 and every older AsaOZ image was deleted. Verify after any
rebuild:

```bash
docker exec asaoz-web sh -lc 'find /app -maxdepth 5 \( -name ".env*" -o -name "client_secret*" -o -name "*cred-info*" -o -name "*oauth_token*" \) -print'
```

That command must print nothing. If a secret is baked into an image, that
image must be deleted (`docker image prune -a` after rebuilding), not just
replaced.

### 11.4 Backing up the database

The database is a single SQLite file, so a consistent snapshot needs the
SQLite online-backup API — copying the file while the app is writing can
capture a torn file.

```bash
ssh root@<vps> 'python3 - <<PY
import sqlite3
src = sqlite3.connect("/var/www/asa-oz/data/asaoz.sqlite3")
dst = sqlite3.connect("/var/www/asa-oz/data/backups/asaoz-$(date +%Y%m%d-%H%M%S).sqlite3")
src.backup(dst)
print("ok")
PY'
```

Then verify the copy before trusting it:

```bash
python3 -c "import sqlite3;print(sqlite3.connect('<backup>').execute('PRAGMA integrity_check').fetchone()[0])"
```

A second copy outside the app directory is cheap insurance — the whole
`data/` directory is lost if the VPS disk is replaced:

```bash
scp root@<vps>:/var/www/asa-oz/data/backups/asaoz-<stamp>.sqlite3 ./backups/
```

### 11.5 Traefik and TLS

The router is declared by labels on the Compose service, not by an nginx
config file: `Host` rules cover `asa-oz.com`, `www.asa-oz.com`,
`go.asa-oz.com`, `asa-oz.ie`, `www.asa-oz.ie`, `asa-oz.net` and
`www.asa-oz.net`, on the `websecure` entrypoint, with certificates issued by
the `cf` (Cloudflare) resolver. The site is served through Cloudflare's proxy.

The Compose file expects the external Docker network **`asaoz-net`** to exist
(`docker network create asaoz-net` on a fresh host), and `traefik-global` is
attached to it (as well as the shared `proxy` network for the other sites).
Both `asaoz-web` and `asaoz-mcp` publish port `8000` internally only and are
not on `proxy`; Traefik is the only thing that should reach them. The MCP
router is `Host(mcp.asa-oz.com)` on the same `websecure` entrypoint, served at
`/<MCP_PATH_TOKEN>/mcp` (see § 11.9).

### 11.6 Spam protection: the captcha

The public forms (`/contact-msg`, `/feedback`, `/blog/submit`, `/waitlist`,
`/journey`, `/booking`, `/account/signup`) and admin sign-in (`/admin/login`)
are protected by **ALTCHA**, a proof-of-work captcha that needs **no account
and no API key**: the browser solves a small puzzle, the answer is checked by
this server, and the widget is served from this site — so no visitor data goes
to a third party. Signed-in users (`session["user_id"]`) are exempt.

- the widget is vendored at `static/js/altcha.min.js` (MIT, see
  `static/js/README.md`) and the server side is `captcha.py`;
- the signing key is `CAPTCHA_HMAC_KEY`; when it is not set, a key is
  derived from `SECRET_KEY` (not set in production today, so it is derived);
- difficulty is `CAPTCHA_MAX_NUMBER` (default `100000`); challenges expire
  after 10 minutes;
- it is switched on with the `captcha_enabled` setting (Settings → Spam
  protection; default on);
- the `altcha` package is in `requirements.txt`, so the image installs it.

### 11.7 Isolation (OS/sandbox)

`asaoz-web` and `asaoz-mcp` are contained so a compromise cannot reach other
sites or users on the VPS. The pattern mirrors the UNTH Foundation PHP-FPM
sandbox, translated to Docker:

- **Dedicated user**: the host user `asaoz` (uid 995, gid 985, `nologin`)
  owns `/var/www/asa-oz` (directories `750`, files `640`, `.env` and
  `.env.mcp` `600`); the containers run as `995:985`, never root. `agent` is
  **not** in the `asaoz` group and cannot read the tree; operator tasks
  (deploys, backups) run as root / via `sudo`.
- **Read-only root filesystem**: `read_only: true`; the only writable paths
  are `/data` (the bind mount) and a `tmpfs` at `/tmp`.
- **No capabilities**: `cap_drop: [ALL]`; `CapEff` is `0`.
- **No privilege escalation**: `security_opt: [no-new-privileges:true]`.
- **Resource limits**: `pids_limit` 256 (web) / 128 (MCP), `mem_limit` 512m /
  256m, `cpus` 1.0 / 0.5.
- **Dedicated network**: `asaoz-net` (external) carries only `asaoz-web`,
  `asaoz-mcp` and `traefik-global`. `asaoz-web` and `asaoz-mcp` are **not**
  on the shared `proxy` network, so they cannot resolve or reach other
  sites; `traefik-global` itself is on both `asaoz-net` and `proxy`.
- **Docker defaults**: the `docker-default` AppArmor profile and the default
  seccomp profile apply to every container.

Recreate after changing the compose:

```bash
cd /var/www/asa-oz/app && docker compose up -d
cd /var/www/asa-oz/app/asaoz_mcp && docker compose -f docker-compose.traefik.yml up -d
docker network connect asaoz-net traefik-global   # if it is ever missing
```

Verify:

```bash
docker inspect asaoz-web --format 'User={{.Config.User}} RO={{.HostConfig.ReadonlyRootfs}} Caps={{.HostConfig.CapDrop}} Net={{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}'
docker exec asaoz-web id
docker exec asaoz-web grep CapEff /proc/self/status
```

Remaining shared risks: `traefik-global` is shared with other sites. A
dedicated Traefik instance was considered and rejected: it would cost ~78 MiB
and ~0.1% CPU, but it would not remove the shared-proxy risk (a Traefik 0-day
would affect both) and adds a second provider, cert resolver and network to
operate. The shared proxy is kept.

### 11.8 Container egress baseline

`asaoz-egress.service` applies a host-wide egress baseline to `DOCKER-USER`,
which Docker evaluates before its own accept rules, so it covers every
container on every bridge (not just AsaOZ):

- established/related traffic is accepted;
- direct external DNS (udp/tcp 53) is blocked, forcing Docker's embedded
  resolver (`127.0.0.11`) — this stops DNS tunnelling;
- web egress (80/443) and mail submission (587/465) are accepted;
- SMTP relay (25) is logged and dropped, stopping spam abuse;
- high-risk ports (21, 23, 135, 139, 445, 1433, 3306, 3389, 4444, 5555,
  6667, 9050, 9051) are logged and dropped;
- other ports stay open so non-standard APIs keep working.

The script is `/usr/local/sbin/asaoz-egress.sh`; the unit runs it after
`docker.service` at boot. Re-apply with:

```bash
systemctl restart asaoz-egress.service
```

Drops are logged with the prefixes `egress-smtp25` and `egress-highrisk`:

```bash
journalctl -k | grep egress-
```

Verified on 22 December 2026: AsaOZ reaches `https://www.googleapis.com`
(443) and `smtppro.zoho.eu:587`; `8.8.8.8:53` and `smtp.gmail.com:25` are
blocked; all sites that resolve to this VPS still return 200.

Next step (not yet done): a per-site destination allow-list and a DNS
allow-list, which needs each site's outbound dependencies mapped. The
current baseline is deliberately port-based so it does not break APIs.

### 11.9 Gemini filesystem access (MCP)

The AsaOZ MCP server exposes filesystem tools (`fs_list`, `fs_read`,
`fs_write`, `fs_delete`, `fs_stat`), `asaoz_backup`, `ga4_report` and
`purge_media`, alongside the REST wrappers. The container mounts the whole
AsaOZ space at `/workspace` (read-write) and sets `ASAOZ_FS_ROOT=/workspace`;
the rootfs stays read-only, the container runs as `asaoz` (995:985), and the
tools reject any path that escapes the workspace — including symlinks, via
`realpath`.

Production runs from `asaoz_mcp/docker-compose.traefik.yml` as `asaoz-mcp`
behind Traefik at `https://mcp.asa-oz.com/<MCP_PATH_TOKEN>/mcp`; the path
token is the credential for clients that cannot send headers (Gemini
DevMode). Secrets live in the untracked `asaoz_mcp/.env.mcp` (mode `600`)
holding `ASAOZ_API_KEY` and `MCP_PATH_TOKEN`. Streamable HTTP is selected
with `ASAOZ_MCP_TRANSPORT=streamable-http`, bound on `0.0.0.0:8000`. Locally
the same server runs over stdio from `.mcp.json`.

The space is owned by `asaoz:asaoz` (directories `750`, files `640`). `agent`
is **not** in the `asaoz` group and cannot read or write it; deploys run as
root. The old `/home/agent/asa-oz` path is a symlink to `/var/www/asa-oz`.

Dangerous operations (delete, overwrite, restore, import) return a consent
prompt and take a backup first. `asaoz_guidelines()` documents the protocol:
read → back up → explain the risk → get explicit consent → retry with
`confirm=True`. Page edits are versioned, so they can be reverted.

### 11.10 Access model

Three accounts, one site, no duplicate instances:

| Account | Role | Access |
|---|---|---|
| `edrayel` (uid 1000) | Owner, manual work | `sudo`, `docker`, `adm` |
| `agent` (uid 5008) | Automation operator | `docker`, `adm`, `www-data` |
| `asaoz` (uid 995) | The client | owns `/var/www/asa-oz`; `nologin`, no sudo, no docker |

`edrayel` and `agent` are the **operator** accounts: Docker access is
root-equivalent, so they can manage every container, including AsaOZ. That is
the intended management path, not a site-level flaw.

`asaoz` is the **client** account. It owns the site tree, has no shell, no
sudo and no Docker access, and is not in any operator group. It cannot reach
other sites: the containers are on `asaoz-net` only, and the host account has
no access outside `/var/www/asa-oz`.

**Client handover.** If the client asks for server access, grant it on the
existing `asaoz` account — do not create a second site or a second set of
containers. Options, in increasing access:

1. **Read-only**: add the client’s key to a restricted `asaoz` login with
   `ForceCommand internal-sftp` and a chroot to `/var/www/asa-oz`.
2. **Shell**: change `asaoz` from `nologin` to `rbash` with a restricted
   `PATH` and `ChrootDirectory` (or a `scponly` wrapper).
3. **Deploy**: keep deploys on `edrayel`/`agent` (Docker/root) and give the
   client only the read/shell access above.

No extra web, MCP, database or Traefik instance is needed for any of these.
The VPS runs one `asaoz-web`, one `asaoz-mcp`, one shared `traefik-global`,
and one site tree (`/var/www/asa-oz`, 129 MB as of December 2026).

### 11.11 Google Cloud MCP (gcloud-asaoz)

`kilo.json` configures `gcloud-asaoz` with the official
`@google-cloud/gcloud-mcp` (stdio). It runs as the signed-in
`info@asa-oz.com` account on `project-5452422c-ecbe-4bc8-849`
("My First Project", project number 166806799343).

- Installed: `@google-cloud/gcloud-mcp` (npm, global) and the Google Cloud
  CLI 596.0.2 (`~/.local/google-cloud-sdk`).
- Service account: `gcp-asaoz-mcp@project-5452422c-ecbe-4bc8-849.iam.gserviceaccount.com`
  with `roles/viewer` (created).
- Enabled APIs: BigQuery, Datastore, Drive, IAM, Service Usage and others.
  **Compute Engine and Cloud Run are not enabled** on this project.

**Blockers (Google-side)**
- The organization enforces `constraints/iam.disableServiceAccountKeyCreation`,
  so a service-account JSON key cannot be created.
- The account has not enabled 2SV; Google Cloud denies
  `iam.serviceAccounts.getAccessToken`, so impersonation of the viewer SA is
  blocked.
- The free trial ended; the account must be upgraded by 18 January 2027.

**Current auth**: the MCP uses the active `gcloud` account (the project
owner), the only working path until 2SV is enabled.

**Next step**: enable 2SV on `info@asa-oz.com`, then switch the MCP to
impersonate `gcp-asaoz-mcp` (viewer) by adding
`CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT` to the `gcloud-asaoz`
environment. That gives least privilege without a key.

### 11.12 Drive media cache

Drive-backed images (`/media/drive/<file_id>/<name>`) are served through a
three-layer cache, so a page view costs almost no Drive API calls:

1. **Cloudflare edge** — `Cache-Control: public, max-age=86400`; repeat
   requests are `cf-cache-status: HIT` and never reach the origin.
2. **Disk cache** — `/data/cache/drive/<file_id>` (on the VPS, `asaoz:asaoz`).
   The first request per file per `DRIVE_CACHE_TTL` (default 24h) fetches from
   Drive and stores the bytes; later origin requests are served from disk with
   `ETag`, `If-None-Match` (304) and `Range` (206) support.
3. **Google Drive** — only on a disk cache miss, i.e. once per file per TTL.

A stale disk copy is served if Drive is unavailable, so a Drive outage does
not break the page. The Drive file remains the source of truth; the disk copy
is a transient cache, not a second library.

Purge the disk cache with:

```bash
curl -X POST https://asa-oz.com/api/v1/drive/purge \
  -H "Authorization: Bearer $ASAOZ_API_KEY" \
  -H "X-Confirm: true" \
  -H 'Content-Type: application/json' -d '{"file_id":"<id>"}'
```

Omit `file_id` to clear the whole cache. When `CLOUDFLARE_API_TOKEN` and
`CLOUDFLARE_ZONE_ID` are set in `.env` (both are set in production), the same
endpoint also purges Cloudflare's edge copy — by URL for a single file, or by
the `drive-media` cache tag for all Drive images (responses carry
`Cache-Tag: drive-media`). Without those vars the response reports
`{"cloudflare": {"ok": false, "reason": "cloudflare not configured"}}` and the
edge copy lingers for up to 24h; purge it in the Cloudflare dashboard in that
case. The endpoint requires `X-Confirm: true` and is audited
(`api.post.drive.purge`).

### 11.13 Consent, cookies and webhooks

**Cookie consent.** Google Consent Mode v2 defaults every signal to `denied`
with `wait_for_update: 500`. The AdSense script is **not** in the HTML; it is
injected by `static/js/site.js` only after the visitor chooses “Accept all”.
The footer has a **Cookie preferences** link (`data-cookie-prefs`) that reopens
the banner without clearing the stored choice. The choice is stored in
`localStorage` and the first-party `asa-oz-consent` cookie for 180 days.

**Outbound webhooks.** `webhook_url`, `webhook_secret` and `webhook_events`
are settings (the secret is write-only over the API; `GET /settings` returns
`webhook_secret_set`). Payloads are signed with
`X-AsaOZ-Signature: sha256=HMAC(secret, "<timestamp>.<body>")`; verify it in
the Zapier step before acting on a payload. The live secret is in
`.kilo/keys/asaoz_webhook_secret` (gitignored). Subscribed events:
`order.created`, `booking.created`, `feedback.created`, `contact.created`,
`waitlist.created`, `journey.subscribed`, `testimonial.created`.

**Data processing.** Zapier receives the event payloads above; confirm the
Zapier DPA/SCC covers the account and keep the payloads to the minimum the
automation needs.

### 11.14 Analytics and ads

**Google Analytics 4.** Property `AsaOZ Website` (property id `571614808`,
measurement id `G-T0YYX2DWYY`), timezone Ireland, currency EUR. Production
`.env` sets both `GA_MEASUREMENT_ID=G-T0YYX2DWYY` and
`GA_PROPERTY_ID=571614808`; `base.html` exposes the measurement id as
`window.ASA_GA_ID` and `static/js/site.js` injects `gtag/js` plus
`gtag('config', …)` **only after** the visitor accepts all cookies. Consent
Mode v2 keeps every signal `denied` until then.

**GA4 data for the MCP.** `GET /api/v1/analytics` calls the GA4 Data API
(`analyticsdata.googleapis.com`) with the app’s OAuth credentials
(`analytics.readonly` scope; `authorize_google.py` includes it in the default
`both` scope set, which also covers Drive + Photos). The property is selected
by `GA_PROPERTY_ID` (required; production sets `571614808`); query params:
`dimensions`, `metrics`, `start_date`, `end_date` (GA4 forms such as
`7daysAgo`/`today`/`2026-01-01`). The MCP exposes it as `ga4_report`.
Data collection can take up to 48 hours to appear.

**Google AdSense.** The publisher id is `ADSENSE_PUBLISHER_ID` in `.env`
(not set yet — the AdSense account is still at sign-up; `static/ads.txt` also
still has the `pub-XXXXXXXXXXXXXXXX` placeholder, served at `/ads.txt`).
`partials/ads.html` renders an ad unit only when `show_ads` is on and the
publisher id is set, and the AdSense script is injected by `site.js` only
after consent. The AdSense account needs sign-up, site addition and Google’s
review before ads serve.
