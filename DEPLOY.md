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
`agent`); locally they are exported from your shell. Neither file is
committed.

`ADMIN_PASSWORD` matters more than it looks. `init_db()` seeds the admin row
from it on first boot and raises `RuntimeError` if it is missing while the
admins table is empty. On a database that has already been seeded the app boots
without it, which hides the problem until the day something resets the
database: the deploy then crash-loops and the site goes down. Keep it set.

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

Local development: the credentials are never committed. They live as one
file per value under `~/.config/opencode/keys/` (mode `600`), and
`~/.bashrc` / `~/.profile` export them:

```sh
export SMTP_HOST="smtppro.zoho.eu"
export SMTP_PORT="587"
export SMTP_USERNAME="$(cat ~/.config/opencode/keys/zoho_asa-oz_smtp_user 2>/dev/null)"
export SMTP_PASSWORD="$(cat ~/.config/opencode/keys/zoho_asa-oz_smtp_password 2>/dev/null)"
export FROM_EMAIL="$SMTP_USERNAME"
export ADMIN_EMAIL="$SMTP_USERNAME"
```

Rotating the password is a one-file change. In production the same six vars
live in `/var/www/asa-oz/app/.env`; editing that file changes nothing
until the container is recreated (`docker compose up -d --force-recreate`).
The database is not affected by a restart.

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
  in production or every form POST waits on SMTP.

### 2.2 Google Drive and Google Photos (admin media library)

Both integrations act as the Google account that granted consent, each from a
refresh token. Drive can browse, import and link; Photos can only import.

| Var | Purpose |
|---|---|
| `GOOGLE_DRIVE_CREDENTIALS` | An authorized-user token (a path or the raw JSON) written by `authorize_google.py`. A service-account key also works here. Scope: `drive.readonly`. |
| `GOOGLE_DRIVE_FOLDER_ID` | Drive folder to browse by default. Optional; defaults to My Drive. |
| `GOOGLE_PHOTOS_CREDENTIALS` | An authorized-user token for the Photos Picker. Scope: `photospicker.mediaitems.readonly`. |

#### One-time authorisation

The credential stored in the Cloud project is a **Web OAuth client**. It is not
enough on its own: it identifies the application, but carries no user consent
and no refresh token. Pointing `GOOGLE_DRIVE_CREDENTIALS` straight at
`client_secret_*.json` fails with an error saying exactly that.

One consent run mints the refresh token both integrations use:

```bash
.venv/bin/python authorize_google.py                 # Drive + Photos scopes
.venv/bin/python authorize_google.py --scopes drive  # Drive only
```

The script listens on an already-registered redirect
(`http://localhost:5000/auth/callback`), prints the consent URL, and writes the
token to `~/.config/opencode/keys/asa-oz_google_oauth_token.json` (mode `600`,
outside the repo). It uses PKCE, never prints a secret, and explains the usual
Google error codes (`invalid_scope`, `redirect_uri_mismatch`, `access_denied`)
rather than failing silently. Pass `--no-browser` to print the URL instead of
opening one. Rotating is a one-file change; re-run the script with `--out`.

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
(**Publish app**) so tokens stop expiring. Publishing is the real fix; both
`drive.readonly` and `photospicker.mediaitems.readonly` are sensitive scopes, so
Google may require verification before it applies to accounts other than test
users. For a single-owner admin tool, staying in Testing with the owner listed
under **Test users** is the lowest-friction option.

#### Google Drive

Browse a folder in `/admin/drive`, then **import** a file (bytes are copied into
`UPLOAD_DIR`, `source='drive-import'`, served by the normal `/media/<path>`
route) or **link** it (`source='drive'`, streamed live through
`/media/drive/<id>/<name>` from a stable file id). Google-native files (Docs,
Sheets, Slides) have no raw bytes and are hidden. Drive is read-only
throughout.

If the browser cannot list anything, check the account that consented can
actually see the folder: consent grants access to *that account's* Drive, so a
folder shared with a different Google account is invisible.

#### Google Photos

**The Library API can no longer read an existing library.** On 31 March 2025
Google removed the `photoslibrary.readonly`, `photoslibrary.sharing` and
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
| `DATABASE` | `instance/asaoz.sqlite3` | SQLite file path. |
| `UPLOAD_DIR` | `instance/uploads/` | File-upload directory. |
| `MAX_UPLOAD_MB` | `20` | Max upload size in MB. Enforced at the Werkzeug level (413 on oversize). |
| `PYTHON_VERSION` | `3.12` | Pins the interpreter; the image is already `python:3.12-slim`. |
| `FLASK_ENV` | `production` | Set in the production `.env`. |

### 2.4 Management API and MCP

| Var | Purpose |
|---|---|
| `ASAOZ_API_KEY` | Bearer token for `/api/v1`. If unset, the API is disabled (503). Generate with `openssl rand -hex 32`. Store in `.env` (mode 600). |

The MCP server (`asaoz_mcp/asaoz_mcp/server.py`) also needs `ASAOZ_BASE_URL` (default `https://asa-oz.com`) and `ASAOZ_API_KEY`. Configure it in `.mcp.json` (disabled by default). Secrets are referenced via the user-level Kilo config pointing at a `600`-mode key file; never commit the key.

### 2.5 Google AdSense (only after AdSense approval)

| Var | Purpose |
|---|---|
| `ADSENSE_PUBLISHER_ID` | Your AdSense `ca-pub-XXXXXXXXXXXXXXXX` ID. If unset, the AdSense script does not load. |

## 3. The admin / CMS

- Login at `/admin` with `username=admin` and the value of `ADMIN_PASSWORD`.
- **Change the password** at `/admin/password` on the first login.
- Products, files, feedback, waitlist, bookings, contacts, journey
  subscribers, orders, and dynamic pages all live under `/admin/*`.
- CMS-managed pages: home, about, faq, terms, privacy, contact, sitewide
  (footer copy), store, booking (modal labels).
- Drag-to-reorder sections per page; toggle each section's `active` flag
  to hide/show it.
- The **Brand** admin only manages `logo`, `logo_alt`, and `favicon`.
  Brand colours were removed because they didn't actually wire through to
  the CSS.
- All admin POSTs require a valid CSRF token (auto-injected by the
  `{{ csrf_input() }}` helper).
- Rich-text fields are sanitized server-side with `nh3` (tight allow-list
  of tags, `http(s)/mailto/tel` URL schemes only).

## 4. SEO and social

- `robots.txt` is served at the root, references `/sitemap.xml`.
- `sitemap.xml` is generated by Flask (static routes + every active
  dynamic page).
- `ads.txt` is served at the root with the IAB-required placement.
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
database and (if configured) Google Drive. Returns HTTP 200 with
`{"db": true, "status": "ok"}` when both subsystems respond, or HTTP 503
with `{"db": false, ...}` / `{"drive": false, ...}` if anything is
degraded. Use this URL as the container healthcheck (see `Dockerfile`).

`GET /ping` is a cheap no-op alias — used by the keep-alive cron.

## 7. MCP servers (Kilo)

Kilo is the agent runtime for this repo; OpenCode is retired. The project
config is `kilo.json` at the repo root, and the MCP servers themselves are
defined in the user-level `~/.config/kilo/kilo.jsonc` so they are shared
across projects.

Credentials never live in the repo. Two conventions are used:

- **Repo-side placeholders.** `kilo.json` and `.kilo/mcp.example.json` show
  the shape of a server definition with `<placeholder>` values only.
- **Real values live outside git.** One file per credential under
  `~/.config/opencode/keys/` (mode `600`); a config references one with
  `"{file:~/.config/opencode/keys/<name>"}"`.

The repo's `.mcp.json` is **gitignored** and holds the local, real
credentials for the servers that are only needed while working on this
project (`github-edrayel`, `playwright`, `chrome-devtools`). Copy
`.mcp.json.example` to `.mcp.json` and fill in the placeholders to recreate
it. After editing it, restart the agent or run `/mcp` inside an active
session to pick up the change.

## 8. First-time local setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

export SECRET_KEY=$(.venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(48))')
export ADMIN_PASSWORD=$(.venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(16))')

# Optional: Google Drive / Photos (see § 2.3). Run once, approve in the browser.
.venv/bin/python authorize_google.py
export GOOGLE_DRIVE_CREDENTIALS="$HOME/.config/opencode/keys/asa-oz_google_oauth_token.json"
export GOOGLE_PHOTOS_CREDENTIALS="$GOOGLE_DRIVE_CREDENTIALS"

.venv/bin/python run.py    # dev server, http://127.0.0.1:5000
```

Log in at `/admin` with the value of `ADMIN_PASSWORD`.

### 8.1 The three environments

`APP_ENV` picks the environment. It defaults to `dev`.

| `APP_ENV` | What it does | Entry point |
|---|---|---|
| `dev` | Loads `.env` (real environment variables win), debug on, reloader on | `python run.py` |
| `test` | Loads `.env`, no debug | `python run.py`, the test suite, the audit harness |
| `prod` | **Refuses to start** and prints the gunicorn command | `gunicorn` (the Docker image) |

`FLASK_ENV` is not used: Flask removed it in 3.0, and `APP_ENV` says what it
means in every environment.

**The trap this avoids.** Flask's `app.run()` calls
`flask.cli.load_dotenv()`, which reads the `.env` next to the app and hands a
dev server the production SMTP and Google credentials — a local server can
send real mail. So:

- in `dev` the file is loaded by `run.py` itself, with `override=False`, so a
  value already in the environment wins;
- everywhere else `run.py` sets `FLASK_SKIP_DOTENV=1`, which stops Flask
  from touching the file at all;
- production never runs `app.run()`: the image's entrypoint is gunicorn, and
  the environment comes from the host's `.env` (see § 11.1).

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

- **CSRF** on every POST endpoint (public forms, cart, admin). The
  `{{ csrf_input() }}` helper injects the token; `hmac.compare_digest`
  validates it.
- **Session cookies** are `Secure`, `HttpOnly`, `SameSite=Lax`.
- **Rich-text content** is sanitized server-side with `nh3` before
  being stored.
- **Navigation URLs** must be `/` or `http(s)/mailto` — anything else
  is rejected at save time.
- **Admin password** is hashed with `werkzeug.security` (pbkdf2:sha256).
- **`MAX_CONTENT_LENGTH`** rejects oversize uploads at the Werkzeug
  level (HTTP 413) before they reach the view code.
- **Google credentials** (Drive and Photos) never touch the database and are
  never logged. Both integrations are read-only: `drive.readonly` and
  `photopicker.mediaitems.readonly`. The refresh token lives outside the repo
  under `~/.config/opencode/keys/` and is loaded via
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
| `/var/www/asa-oz/app/.env` | Production secrets — lives on the VPS only, never in git |
| `/var/www/asa-oz/data` | Persistent volume: `asaoz.sqlite3`, `uploads/`, `backups/` |
| `/var/www/asa-oz/data/backups` | Timestamped database snapshots (§ 11.4) |

`docker-compose.yml` mounts `../data:/data`, and the production `.env` points
`DATABASE=/data/asaoz.sqlite3` and `UPLOAD_DIR=/data/uploads` at that mount.
Nothing the app writes may land outside it — the container filesystem is
ephemeral.

The tree is owned by the dedicated `asaoz` user (uid 995, gid 985) with group
`agent`, so the containers (running as `asaoz`) and the operator (`agent`, a
member of the `asaoz` group) can write, while other users cannot. The old
`/home/agent/asa-oz` path is a symlink to `/var/www/asa-oz` for compatibility
with existing scripts and SSH paths.

### 11.2 Deploying a change

```bash
# 1. push the change
git push origin master

# 2. pull it on the VPS, rebuild and recreate the container
ssh root@<vps> 'su - agent -c "cd /var/www/asa-oz/app && git pull --ff-only && docker compose build && docker compose up -d"'

# 3. verify
ssh root@<vps> 'docker logs asaoz-web --tail 20 && curl -fsS https://asa-oz.com/health'
```

`docker compose build` is required after any change — the image bakes the
code in, so a plain `restart` serves the previous build.

The checkout is a plain clone with no local modifications; if `git pull`
reports a dirty tree, the working copy has been edited on the server and the
edit has to be discarded or moved into a commit before deploying. `.env` is
untracked and is never touched by `git pull`.

### 11.3 The image must not contain secrets

`Dockerfile` does `COPY . .`, so `.dockerignore` is what keeps the production
`.env` out of the image layers. It excludes `.env`, `instance/`, `data/`,
`.git` and the local tool directories. Never remove `.env` from
`.dockerignore`; if a secret is baked into an image, that image must be
deleted (`docker image prune -a` after rebuilding), not just replaced.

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

The Compose file expects the external Docker network `proxy` to exist
(`docker network create proxy` on a fresh host) and the container to publish
port `8000` internally only — Traefik is the only thing that should reach it.

### 11.6 Spam protection: the captcha

The public forms (contact, feedback, story submission, waitlist, newsletter
signup, member sign-up, admin sign-in) are protected by **ALTCHA**, a
proof-of-work captcha that needs **no account and no API key**: the browser
solves a small puzzle, the answer is checked by this server, and the widget
is served from this site — so no visitor data goes to a third party.

- the widget is vendored at `static/js/altcha.min.js` (MIT, see
  `static/js/README.md`) and the server side is `captcha.py`;
- the signing key is `CAPTCHA_HMAC_KEY`; when it is not set, a key is
  derived from `SECRET_KEY`, so there is nothing to configure;
- it is switched on with the `captcha_enabled` setting (Settings → Spam
  protection);
- the `altcha` package is in `requirements.txt`, so the image installs it.

### 11.7 Isolation (OS/sandbox)

`asaoz-web` and `asaoz-mcp` are contained so a compromise cannot reach other
sites or users on the VPS. The pattern mirrors the UNTH Foundation PHP-FPM
sandbox, translated to Docker:

- **Dedicated user**: the host user `asaoz` (uid 995, gid 985, `nologin`)
  owns `/var/www/asa-oz/data`; the containers run as `995:985`, never
  root. `agent` keeps group access (the directory is `asaoz:agent` mode
  `0770`) for backups.
- **Read-only root filesystem**: `read_only: true`; the only writable paths
  are `/data` (the bind mount) and a `tmpfs` at `/tmp`.
- **No capabilities**: `cap_drop: [ALL]`; `CapEff` is `0`.
- **No privilege escalation**: `security_opt: [no-new-privileges:true]`.
- **Resource limits**: `pids_limit` 256 (web) / 128 (MCP), `mem_limit` 512m /
  256m, `cpus` 1.0 / 0.5.
- **Dedicated network**: `asaoz-net` (external) carries only `asaoz-web`,
  `asaoz-mcp` and `traefik-global`. The containers are **not** on the shared
  `proxy` network, so they cannot resolve or reach other sites.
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
`fs_write`, `fs_delete`, `fs_stat`) and `asaoz_backup`, alongside the REST
wrappers. The container mounts the whole AsaOZ space at `/workspace`
(read-write) and sets `ASAOZ_FS_ROOT=/workspace`; the rootfs stays read-only,
the container runs as `asaoz` (995:985), and the tools reject any path that
escapes the workspace — including symlinks, via `realpath`.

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
and one site tree (115 MB).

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
  -H 'Content-Type: application/json' -d '{"file_id":"<id>"}'
```

Omit `file_id` to clear the whole cache. Cloudflare keeps its own edge copy
for up to 24h; purge the URL in the Cloudflare dashboard (or via the API) if
a replaced image must appear immediately.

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
measurement id `G-T0YYX2DWYY`), timezone Ireland, currency EUR. The
measurement id is `GA_MEASUREMENT_ID` in `.env`; `base.html` exposes it as
`window.ASA_GA_ID` and `static/js/site.js` injects `gtag/js` plus
`gtag('config', …)` **only after** the visitor accepts all cookies. Consent
Mode v2 keeps every signal `denied` until then.

**GA4 data for the MCP.** `GET /api/v1/analytics` calls the GA4 Data API
(`analyticsdata.googleapis.com`) with the app’s OAuth credentials
(`analytics.readonly` scope, added to `authorize_google.py`). Query params:
`dimensions`, `metrics`, `start_date`, `end_date` (GA4 forms such as
`7daysAgo`/`today`/`2026-01-01`). The MCP exposes it as `ga4_report`.
Data collection can take up to 48 hours to appear.

**Google AdSense.** The publisher id is `ADSENSE_PUBLISHER_ID` in `.env`
(not set yet — the AdSense account is still at sign-up). `partials/ads.html`
renders an ad unit only when `show_ads` is on and the publisher id is set, and
the AdSense script is injected by `site.js` only after consent. The AdSense
account needs sign-up, site addition and Google’s review before ads serve.
