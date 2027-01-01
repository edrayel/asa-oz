"""Smoke tests for the admin surface.

These cover the failure modes that no other check in this project catches. There
is no test suite and no lint config, so the admin templates and the sidebar are
otherwise verified only by eye. Two classes of bug are guarded here:

  * Jinja silently discards a ``{% block %}`` that no ancestor defines, and
    silently ignores an ``{% extends %}`` naming a template that does not exist.
    The admin shell refactor rewrote 25 templates onto a new parent chain, so a
    mismatch would remove a sidebar or a page heading without any error.
  * ``url_for`` and the sidebar's endpoint tables reference Flask endpoint
    names as strings, which are only checked when that branch is rendered.

Run with:

    .venv/bin/python -m unittest discover -s tests -v

Environment is configured before ``app`` is imported, because db.init_db() runs
as a side effect of that import and would otherwise touch the real database.
"""

import os
import re
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

_TMP = tempfile.mkdtemp(prefix="asaoz-smoke-")
os.environ["SECRET_KEY"] = "smoke-test-key-not-a-real-secret"
os.environ["ADMIN_PASSWORD"] = "smoke_test_password"
os.environ["DATABASE"] = os.path.join(_TMP, "smoke.sqlite3")
os.environ["UPLOAD_DIR"] = os.path.join(_TMP, "uploads")
os.environ["APP_URL"] = "http://localhost:5000"
os.environ["APP_ENV"] = "test"

# The suite must never send mail. These are read from the ambient shell
# environment, and without this the "email configured" path is live.
for _key in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "ADMIN_EMAIL", "FROM_EMAIL",
             "GOOGLE_DRIVE_CREDENTIALS", "GOOGLE_PHOTOS_CREDENTIALS"):
    os.environ.pop(_key, None)

import app as application  # noqa: E402  (import must follow the env setup)
import db as database  # noqa: E402

from jinja2 import nodes  # noqa: E402

flask_app = application.app
TEMPLATE_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates")

# Endpoints reachable with no parameters, i.e. everything the sidebar links to.
NAV_ENDPOINTS = [
    "admin_dashboard", "admin_blog", "admin_pages", "admin_dynamic_pages",
    "admin_navigation", "admin_brand", "admin_files", "admin_drive",
    "admin_photos", "admin_products", "admin_orders", "admin_feedback",
    "admin_waitlist", "admin_journey", "admin_bookings", "admin_contacts",
    "admin_emails", "admin_import", "admin_settings", "admin_password",
    "admin_users",
]

# Public legal and editorial pages. These render from CMS defaults rather than
# hardcoded templates, so a bad default is invisible until the page is requested.
PUBLIC_ENDPOINTS = ["index", "about", "collective", "experiences", "discover", "essentials", "faq", "terms", "privacy", "policies", "contact"]

URL_FOR_RE = re.compile(r"url_for\(\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]")

# The complete block vocabulary of the admin shell (admin/base.html plus the
# blocks admin/app.html adds for its children). A template may override any of
# these; anything else is a typo or a leftover from before the refactor.
APP_BLOCKS = {
    "title", "styles", "head", "body",
    "page_title", "page_actions", "content",
}


def admin_templates():
    """Every template under templates/admin, as template names."""
    base = os.path.join(TEMPLATE_ROOT, "admin")
    out = []
    for dirpath, _dirs, files in os.walk(base):
        for name in files:
            if name.endswith(".html"):
                full = os.path.join(dirpath, name)
                out.append(os.path.relpath(full, TEMPLATE_ROOT).replace(os.sep, "/"))
    return sorted(out)


def csrf_token(client, path):
    html = client.get(path).get_data(as_text=True)
    marker = 'name="_csrf" value="'
    assert marker in html, "no CSRF token on %s" % path
    return html.split(marker, 1)[1].split('"', 1)[0]


def sign_in(client, username="admin"):
    """Sign a real account into the test client.

    The session carries the user id and the account's auth_version, so the
    admin guard re-validates it against the database exactly as it does in
    production.
    """
    user = database.get_user_by_username(username)
    assert user is not None, "the seeded superadmin is missing from the test database"
    with client.session_transaction() as sess:
        sess["user_id"] = user["id"]
        sess["auth_version"] = user["auth_version"]
        sess["admin"] = user["username"]
    return user


class AdminPagesRender(unittest.TestCase):
    """Every sidebar page renders for a logged-in admin."""

    def setUp(self):
        flask_app.config["TESTING"] = True
        self.client = flask_app.test_client()
        sign_in(self.client)

    def test_every_nav_page_returns_200(self):
        for endpoint in NAV_ENDPOINTS:
            with self.subTest(endpoint=endpoint):
                rule = next(
                    r for r in flask_app.url_map.iter_rules()
                    if r.endpoint == endpoint and "GET" in r.methods
                )
                response = self.client.get(rule.rule)
                self.assertEqual(
                    response.status_code, 200,
                    "%s (%s) returned %s" % (endpoint, rule.rule, response.status_code),
                )

    def test_admin_redirects_when_logged_out(self):
        client = flask_app.test_client()
        for endpoint in NAV_ENDPOINTS:
            with self.subTest(endpoint=endpoint):
                rule = next(
                    r for r in flask_app.url_map.iter_rules()
                    if r.endpoint == endpoint and "GET" in r.methods
                )
                response = client.get(rule.rule)
                self.assertEqual(
                    response.status_code, 302,
                    "%s is reachable without auth" % endpoint,
                )


class PhotosTemplateContract(unittest.TestCase):
    """The picker states are only reachable with live Google credentials.

    ``/admin/photos`` renders its setup card when the integration is
    unconfigured, so the states that matter -- a live picker link, a populated
    pick list, an API error -- never appear in a plain page request. The real
    route is driven here with only the Google layer replaced, so the template
    stays pinned to the context ``admin_photos`` actually builds.
    """

    SESSION = {"mediaItemsSet": False, "pickerUri": "https://photos.example/p/abc",
               "pollingConfig": {"pollInterval": "4s"}}
    ITEMS = [{"id": "m1", "type": "PHOTO",
              "mediaFile": {"filename": "a.jpg", "mimeType": "image/jpeg",
                            "mediaFileMetadata": {"width": 800, "height": 600}}},
             {"id": "m2", "type": "PHOTO",
              "mediaFile": {"filename": "b.png", "mimeType": "image/png"}}]

    def _stub(self, configured=True, live=None, items=None, error=None):
        """Replace only the Photos network layer and render the real page.

        picker_url and poll_hint are left alone: both are pure functions, so the
        real ones prove the autoclose suffix and the 4s pollingConfig parse.
        """
        photos = application.photos
        originals = {name: getattr(photos, name) for name in
                     ("is_configured", "get_session", "all_media_items")}
        photos.is_configured = lambda: configured

        def fake_get_session(_session_id):
            if error:
                raise photos.PhotosError(error)
            return dict(self.SESSION if live is None else live)

        photos.get_session = fake_get_session
        photos.all_media_items = lambda _sid, **kw: list(self.ITEMS if items is None else items)
        self.addCleanup(lambda: [setattr(photos, n, v) for n, v in originals.items()])

        client = flask_app.test_client()
        sign_in(client)
        with client.session_transaction() as sess:
            sess["photos_picker_session"] = "test-session"
        response = client.get("/admin/photos")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def test_setup_card_when_not_configured(self):
        html = self._stub(configured=False)
        self.assertIn("Set up Google Photos", html)
        self.assertNotIn("Start picking session", html)

    def test_idle_card_offers_a_new_session(self):
        html = self._stub(live={})
        self.assertIn("Start picking session", html)

    def test_live_picker_offers_the_link_and_refreshes(self):
        html = self._stub()
        self.assertIn("Open Google Photos picker", html)
        self.assertIn("/autoclose", html)
        self.assertIn('http-equiv="refresh"', html)
        self.assertIn('content="4"', html)
        self.assertIn("every 4 seconds", html)
        self.assertNotIn("Start picking session", html)

    def test_listed_pick_shows_every_item_and_stops_refreshing(self):
        html = self._stub(live={"mediaItemsSet": True}, items=self.ITEMS)
        self.assertIn("a.jpg", html)
        self.assertIn("b.png", html)
        # The count must match what an import will fetch, not just the first page.
        self.assertIn("Import 2 item(s)", html)
        self.assertNotIn('http-equiv="refresh"', html)

    def test_api_error_is_surfaced(self):
        html = self._stub(error="token refresh failed: invalid_grant")
        self.assertIn("token refresh failed", html)


class PublicPagesRender(unittest.TestCase):
    """Every public page renders for a visitor.

    The legal pages resolve their copy from CMS defaults, so a malformed default
    (a stray placeholder, a broken bullet list) only shows up when the template
    is actually rendered.
    """

    def test_public_pages_return_200(self):
        client = flask_app.test_client()
        for endpoint in PUBLIC_ENDPOINTS:
            with self.subTest(endpoint=endpoint):
                rule = next(
                    r for r in flask_app.url_map.iter_rules()
                    if r.endpoint == endpoint and "GET" in r.methods
                )
                response = client.get(rule.rule)
                self.assertEqual(
                    response.status_code, 200,
                    "%s (%s) returned %s" % (endpoint, rule.rule, response.status_code),
                )

    def test_retired_store_redirects_to_the_essentials_hub(self):
        """With the on-site store off (the default), /store and product URLs
        301 to /essentials, the hub links out to Shopify and share/QR
        controls, and no flat /store link survives in the rendered navigation."""
        client = flask_app.test_client()
        for path in ("/store", "/product/1"):
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 301, "%s -> %s" % (path, response.status_code))
                self.assertTrue(response.location.endswith("/essentials"), response.location)
        hub = client.get("/essentials")
        self.assertEqual(hub.status_code, 200)
        body = hub.get_data(as_text=True)
        self.assertIn(database.DEFAULT_SETTINGS["shopify_url"], body)
        self.assertIn("/go/shopify", body)
        self.assertIn("/qr/shopify.svg", body)
        self.assertIn('href="/essentials"', body)
        self.assertNotIn('href="/store"', body)
        self.assertNotIn("etsy.com", body.lower())
        self.assertNotIn('id="scanModal"', body)
        # The header call button is the plain-English "Talk to us" request form.
        self.assertIn("Talk to us", body)
        self.assertNotIn("Book a discovery call", body)
        # Header progression: Home -> About -> Explore -> Stories -> FAQ -> Contact.
        nav = body[body.index('class="main-nav"'):]
        nav = nav[:nav.index("</nav>")]
        positions = [nav.index('href="%s"' % p) for p in ("/", "/about")]
        explore_pos = nav.index("nav-offerings-trigger")
        later = [nav.index('href="%s"' % p) for p in ("/blog", "/faq", "/contact")]
        self.assertLess(positions[-1], explore_pos)
        self.assertLess(explore_pos, later[0])
        # Hero leads with membership exploration; the Flash Sale banner is off.
        home = client.get("/").get_data(as_text=True)
        self.assertIn("Explore membership", home)
        self.assertNotIn('id="flashBanner"', home)
        sitemap = client.get("/sitemap.xml").get_data(as_text=True)
        for path in ("/collective", "/experiences", "/essentials", "/discover", "/blog"):
            self.assertIn(path, sitemap)

    def test_landing_page_is_compact_and_ordered(self):
        """The landing page leads with a compact hero, then what you get,
        a compact FAQ (three questions) and a closing CTA."""
        body = flask_app.test_client().get("/").get_data(as_text=True)
        # Hero: approved long lede copy and a single-row marquee ribbon.
        self.assertIn("Asa-OZ™ is a members-only community and holistic ecosystem", body)
        self.assertEqual(body.count('class="marquee-row"'), 1)
        marquee_part = body[body.index('class="hero-marquee"'):body.index('class="wall-cta"')]
        self.assertLessEqual(marquee_part.count("<img "), 24)
        self.assertGreaterEqual(marquee_part.count("<img "), 20)
        # Offerings section renders directly after the hero, from resolved CMS.
        self.assertIn('class="offerings-grid-section"', body)
        self.assertIn("What you get", body)
        self.assertEqual(body.count('class="offering-card'), 4)
        offering_part = body[body.index('class="offerings-grid-section"'):
                             body.index('class="stories-band')]
        self.assertEqual(offering_part.count('class="offering-media"'), 4)
        self.assertEqual(offering_part.count('class="offering-body"'), 4)
        self.assertEqual(offering_part.count("<img "), 4)
        self.assertNotIn("offering-arrow", offering_part)
        self.assertNotIn("&#8594;", offering_part)
        for card in offering_part.split('class="offering-card')[1:]:
            self.assertLess(card.index('class="offering-media"'),
                            card.index('class="offering-body"'),
                            "card text must sit below the image")
        # Homepage FAQ is capped at three questions and links to /faq.
        self.assertEqual(body.count('<details class="faq-item">'), 3)
        self.assertIn('class="faq-inner"', body)
        self.assertIn('href="/faq"', body)
        # Closing CTA follows the FAQ.
        self.assertIn('class="closing-cta"', body)
        self.assertIn("Ready to find your people?", body)
        # Page order: hero -> offerings -> stories -> FAQ -> closing CTA -> footer.
        positions = [
            body.index('class="hero"'),
            body.index('class="offerings-grid-section"'),
            body.index('class="stories-band'),
            body.index('class="faq"'),
            body.index('class="closing-cta"'),
            body.index("<footer>"),
        ]
        self.assertEqual(positions, sorted(positions))

    def test_about_moments_marquee_is_one_bounded_row(self):
        """The About photo ribbon is one row with a capped DOM budget, lazy
        images and the same shared marquee markup as the home page."""
        body = flask_app.test_client().get("/about").get_data(as_text=True)
        self.assertEqual(body.count('class="moments-marquee"'), 1)
        self.assertEqual(body.count('class="moments-row"'), 1)
        part = body[body.index('class="moments-marquee"'):body.index('class="moments-footnote')]
        self.assertLessEqual(part.count("<img "), 24)
        self.assertGreaterEqual(part.count("<img "), 10)
        self.assertIn('loading="lazy"', part)
        self.assertIn('decoding="async"', part)
        self.assertNotIn('class="moments-row"', body[body.index('class="moments-footnote'):])

    def test_about_moments_use_the_drive_backed_home_marquee(self):
        """About reads the same Drive-backed home marquee list and caps it at
        12 unique images, even if the CMS list is longer."""
        original = application.db.get_page_sections
        drive_urls = ["/media/drive/photo%d.jpeg" % i for i in range(15)]

        def fake_sections(page):
            sections = original(page)
            if page == "home":
                sections = dict(sections)
                sections["marquee"] = {
                    "content": {
                        "rows": "1", "speed": "1",
                        "images": [{"image": url} for url in drive_urls],
                    },
                    "active": 1,
                }
            return sections

        application.db.get_page_sections = fake_sections
        self.addCleanup(lambda: setattr(application.db, "get_page_sections", original))
        body = flask_app.test_client().get("/about").get_data(as_text=True)
        part = body[body.index('class="moments-marquee"'):body.index('class="moments-footnote')]
        for url in drive_urls[:12]:
            self.assertIn(url, part)
        for url in drive_urls[12:]:
            self.assertNotIn(url, part)

    def test_about_omits_things_to_take_with_you(self):
        """The About page keeps How it works and What to expect, but not the
        Things to take with you store teaser."""
        body = flask_app.test_client().get("/about").get_data(as_text=True)
        self.assertIn('class="how-it-works"', body)
        self.assertIn('class="expect"', body)
        self.assertNotIn('class="tools"', body)
        self.assertNotIn("Things to take with you", body)
        self.assertNotIn('id="toolsGrid"', body)

    def test_public_pages_use_no_em_dashes(self):
        """House style: no em dashes in rendered public copy."""
        client = flask_app.test_client()
        for path in ("/", "/about", "/faq", "/collective", "/experiences",
                     "/discover", "/essentials", "/terms", "/privacy",
                     "/policies", "/contact"):
            body = client.get(path).get_data(as_text=True)
            self.assertNotIn("—", body, path)

    def test_about_aligns_with_home_lede_and_four_divisions(self):
        """About follows the Home lede direction (ecosystem, Home audience
        descriptors, no age gate, no unverified accessibility/buddy claims)
        and renders the four divisions single-sourced from Home offerings."""
        body = flask_app.test_client().get("/about").get_data(as_text=True)
        self.assertIn("holistic ecosystem", body)
        self.assertIn("curious minds, seasoned travellers, solo explorers", body)
        self.assertIn("The four divisions", body)
        self.assertEqual(body.count('class="division-card"'), 4)
        for name in ("Collective", "Experiences", "Essentials", "Discover"):
            self.assertIn(name, body[body.index('aboutDivisionsTitle'):])
        self.assertNotIn("fully accessible", body)
        self.assertNotIn("Buddy system", body)
        self.assertNotIn("pre-trip integration", body)
        self.assertNotIn("aged 45 and over", body)
        self.assertNotIn("adults over 45", body)
        self.assertIn("almost 30 years", body)
        self.assertIn("Become a member", body)
        self.assertIn('href="/account/signup"', body)
        # Bold left editorial hero and centred Why column (no card containers).
        self.assertIn('class="store-hero about-hero"', body)
        self.assertNotIn("about-hero-points", body)
        self.assertIn('class="page-section why-section"', body)
        self.assertIn('class="page-block why-block', body)
        # Founder portrait and the image-led sections.
        self.assertIn('class="founder-photo"', body)
        self.assertIn("10.59.58", body)
        self.assertEqual(body.count('class="not-card'), 4)
        for title in ("Not a tour operator", "Not a booking site",
                      "Not a package holiday", "Not therapy or counselling"):
            self.assertIn(title, body)
        self.assertIn("/images/about-not/not-a-tour-operator", body)
        self.assertIn('class="step how-card', body)
        self.assertIn('class="expect-media"', body)
        self.assertNotIn('class="num"', body)
        # About title weights match the Home hero headline weight (600).
        with open(os.path.join(os.path.dirname(TEMPLATE_ROOT), "static/css/about.css")) as fh:
            css = fh.read()
        self.assertIn(".about-hero h1 {\n      font-weight: 600;", css)
        self.assertIn(".page-section--cont .page-block h2,", css)

    def test_about_film_ships_with_an_audio_track(self):
        """The sound control can only work if the film actually has audio."""
        body = flask_app.test_client().get("/about").get_data(as_text=True)
        self.assertIn('id="aboutFilm"', body)
        self.assertIn('id="filmSound"', body)
        path = os.path.join(os.path.dirname(TEMPLATE_ROOT), "images", "journeys",
                            "about-asa-oz-short.mp4")
        with open(path, "rb") as fh:
            data = fh.read()
        self.assertIn(b"mp4a", data)
        self.assertIn(b"soun", data)

    def test_legal_pages_have_no_editor_directives(self):
        """Source-document instructions must never reach a visitor."""
        for endpoint in ("terms", "privacy", "policies"):
            with self.subTest(endpoint=endpoint):
                rule = next(
                    r for r in flask_app.url_map.iter_rules()
                    if r.endpoint == endpoint and "GET" in r.methods
                )
                body = flask_app.test_client().get(rule.rule).get_data(as_text=True)
                self.assertNotIn("Expand:", body, "%s leaks a source directive" % endpoint)

    def test_legal_pages_group_bullets_into_one_list(self):
        """Three consecutive bullets must render as one list, not three.

        Counting <ul> against <li> cannot catch this: a per-bullet template emits
        exactly as many lists as bullets, so the ratio looks healthy. The only
        reliable signal is a body with a known run of bullets, rendered through the
        real route, so this drives /policies with a synthetic CMS payload.
        """
        payload = {"blocks": {"content": {"sections": [
            {"heading": "Grouping probe", "body": "Intro line\n• one\n• two\n• three\nOutro line"},
        ]}, "active": True}}

        original = application.db.get_page_sections
        application.db.get_page_sections = lambda page: payload if page == "policies" else original(page)
        self.addCleanup(lambda: setattr(application.db, "get_page_sections", original))

        body = flask_app.test_client().get("/policies").get_data(as_text=True)
        lists = len(re.findall(r"<ul>", body))
        bullets = body.count("<li>")
        self.assertEqual(
            bullets, 3, "expected the three probe bullets to render, got %d" % bullets
        )
        self.assertEqual(
            lists, 1,
            "three consecutive bullets produced %d lists, so each bullet opened its own"
            % lists,
        )
        self.assertNotIn("<ul></ul>", body, "an empty list was rendered")


class LandingPageMigration(unittest.TestCase):
    """Existing databases keep their edited copy but get the landing refresh."""

    def test_legacy_landing_content_is_migrated_once_and_marquee_locked(self):
        import json
        import tempfile
        tmp = tempfile.mkdtemp(prefix="asaoz-lp-mig-")
        path = os.path.join(tmp, "legacy.sqlite3")
        old_db = database.DATABASE
        database.DATABASE = path
        self.addCleanup(setattr, database, "DATABASE", old_db)
        try:
            database.init_db()
            legacy_hero = {
                "title": "Explore. Experience. Connect.",
                "lede": "Asa-OZ™ is a members-only community and holistic ecosystem blending curated products, e-commerce, education, and heritage experiences for curious minds, seasoned travellers, solo explorers, and empty nesters who believe life’s most meaningful moments are still ahead. Built to restore belonging, strengthen cultural identity, and reduce social isolation, it turns connection into lasting wellbeing.",
                "supporting": "More than just a travel brand, we help you uncover extraordinary journeys, access exclusive opportunities, and find everything you need to travel with confidence, comfort, and purpose.",
            }
            database.save_page_section("home", "hero", legacy_hero)
            database.save_page_section("home", "signup", {
                "intro": "Not ready to join yet? Get member stories and offers by email:",
                "note": "No spam. Member Only offers and updates, and you can unsubscribe any time.",
            })
            database.save_page_section("home", "faq", {
                "more": "Have more questions? See all of them on the FAQ page",
                "entries": [],
            })
            database.save_page_section("home", "marquee", {
                "rows": "3", "speed": "1", "images": [],
            })
            database.set_setting("show_supporting", "1")

            database.init_db()

            sections = database.get_page_sections("home")
            self.assertEqual(sections["hero"]["content"]["lede"],
                             application.cms.HOME_HERO_LEDE)
            self.assertEqual(sections["signup"]["content"]["intro"], "")
            self.assertEqual(sections["signup"]["content"]["note"],
                             application.cms.HOME_SIGNUP_NOTE)
            self.assertEqual(sections["faq"]["content"]["more"],
                             application.cms.HOME_FAQ_MORE)
            self.assertEqual(sections["marquee"]["content"]["rows"], "1")
            self.assertEqual(database.get_settings()["show_supporting"], "0")

            # The short temporary hero lede is rolled back to the approved copy.
            sections["hero"]["content"]["lede"] = (
                "A members-only club for adults 45 and over who want to travel, "
                "reconnect with their culture and find their people."
            )
            database.save_page_section("home", "hero", sections["hero"]["content"])
            database.init_db()
            restored = database.get_page_sections("home")["hero"]["content"]["lede"]
            self.assertEqual(restored, application.cms.HOME_HERO_LEDE)

            # The footer tagline refreshes from the previous default to the
            # restored approved wording, while custom copy is left alone.
            old_tagline = (
                "Asa-OZ is a members-only club for adults aged 45 and over who are open "
                "to exploring the world, reconnecting with their culture, and "
                "rediscovering who they are with like-minded people who feel like old "
                "friends."
            )
            database.save_page_section("sitewide", "site", {"tagline": old_tagline})
            database.init_db()
            site = database.get_page_sections("sitewide")["site"]["content"]
            self.assertEqual(site["tagline"], application.cms.SITE_TAGLINE)
            database.save_page_section("sitewide", "site",
                                       {"tagline": "Custom footer wording."})
            database.init_db()
            site = database.get_page_sections("sitewide")["site"]["content"]
            self.assertEqual(site["tagline"], "Custom footer wording.")
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


class SocialLinksSettings(unittest.TestCase):
    """Social icons are CMS controlled.

    A platform with a valid http(s) URL renders a real link. An empty value,
    "#", or any non-http(s) value hides that icon. The JSON-LD sameAs list
    must contain only valid http(s) URLs - never "#", javascript:, or empty
    values.
    """

    KEYS = (
        "social_instagram_url", "social_facebook_url", "social_x_url",
        "social_tiktok_url", "social_youtube_url", "social_linkedin_url",
    )

    def setUp(self):
        flask_app.config["TESTING"] = True
        self.client = flask_app.test_client()
        self.saved = {k: database.get_settings().get(k, "") for k in self.KEYS}

    def tearDown(self):
        for k, v in self.saved.items():
            database.set_setting(k, v)

    def _set(self, **urls):
        for k in self.KEYS:
            database.set_setting(k, urls.get(k, ""))

    def _social_links(self, body):
        """Return [(label, href)] for every social icon anchor."""
        out = []
        for m in re.finditer(r'<a\s+([^>]*)>', body):
            attrs = m.group(1)
            label = re.search(r'aria-label="(Instagram|Facebook|X|TikTok|YouTube|LinkedIn)"', attrs)
            if not label:
                continue
            href = re.search(r'href="([^"]*)"', attrs)
            href = href.group(1) if href else None
            out.append((label.group(1), href))
        return out

    def test_empty_urls_hide_icons(self):
        self._set()
        body = self.client.get("/").get_data(as_text=True)
        self.assertEqual(self._social_links(body), [])
        about = self.client.get("/about").get_data(as_text=True)
        self.assertEqual(self._social_links(about), [])

    def test_hash_and_invalid_urls_hide_icons(self):
        self._set(
            social_instagram_url="#",
            social_facebook_url="javascript:alert(1)",
            social_x_url="",
            social_tiktok_url="ftp://example.com/x",
            social_youtube_url="   ",
            social_linkedin_url="#",
        )
        body = self.client.get("/").get_data(as_text=True)
        self.assertEqual(self._social_links(body), [])

    def test_valid_urls_render_live_icons(self):
        self._set(
            social_instagram_url="https://instagram.com/asa-oz",
            social_facebook_url="https://facebook.com/asa-oz",
            social_x_url="https://x.com/asa-oz",
            social_tiktok_url="https://tiktok.com/@asa-oz",
            social_youtube_url="https://youtube.com/@asa-oz",
            social_linkedin_url="https://linkedin.com/company/asa-oz",
        )
        body = self.client.get("/").get_data(as_text=True)
        links = self._social_links(body)
        # Six platforms x three render slots (topbar, footer, mobile menu).
        self.assertEqual(len(links), 18)
        self.assertEqual(len({label for label, _ in links}), 6)
        for label, href in links:
            self.assertTrue(href.startswith("https://"), (label, href))
        self.assertIn('target="_blank"', body)

    def test_jsonld_sameas_mirrors_valid_urls(self):
        self._set(
            social_instagram_url="https://instagram.com/asa-oz",
            social_facebook_url="#",
            social_x_url="javascript:alert(1)",
            social_tiktok_url="",
            social_youtube_url="https://youtube.com/@asa-oz",
            social_linkedin_url="",
        )
        import json
        body = self.client.get("/").get_data(as_text=True)
        match = re.search(r'<script type="application/ld\+json">\s*(\{.*?\})\s*</script>', body, re.S)
        self.assertIsNotNone(match)
        data = json.loads(match.group(1))
        for url in ("https://instagram.com/asa-oz", "https://youtube.com/@asa-oz"):
            self.assertIn(url, data["sameAs"])
        for bad in ("#", "javascript:alert(1)"):
            self.assertNotIn(bad, data["sameAs"])
        self.assertTrue(all(u.startswith("http") for u in data["sameAs"]))

    def test_admin_settings_persist_and_hide_on_hash_or_empty(self):
        """Saving the settings form stores URLs; empty/# hides the icon."""
        self._set()
        client = flask_app.test_client()
        sign_in(client)
        token = csrf_token(client, "/admin/settings")
        data = {"_csrf": token, "show_signup": "1"}
        for k in self.KEYS:
            data[k] = ""
        data["social_instagram_url"] = "https://instagram.com/asa-oz"
        data["social_facebook_url"] = "#"
        response = client.post("/admin/settings", data=data)
        self.assertEqual(response.status_code, 302)
        saved = database.get_settings()
        self.assertEqual(saved["social_instagram_url"], "https://instagram.com/asa-oz")
        self.assertEqual(saved["social_facebook_url"], "#")
        self.assertEqual(saved["social_x_url"], "")
        body = client.get("/").get_data(as_text=True)
        links = self._social_links(body)
        labels = [label for label, _ in links]
        # Instagram appears in all three slots; Facebook/# and empties do not.
        self.assertEqual(labels.count("Instagram"), 3)
        self.assertNotIn("Facebook", labels)
        self.assertNotIn("X", labels)


class ShareAndQr(unittest.TestCase):
    """Shopify and on-site store share/QR behavior.

    QR and share controls are configured from settings and are independent of
    the legacy on-site cart toggle. Destinations are allowlisted; user input
    never supplies a URL.
    """

    KEYS = ("show_store", "share_qr_enabled", "shopify_url")

    def setUp(self):
        flask_app.config["TESTING"] = True
        self.client = flask_app.test_client()
        current = database.get_settings()
        self._all_saved = dict(current)
        self.saved = {k: current.get(k, database.DEFAULT_SETTINGS.get(k, "")) for k in self.KEYS}
        self.addCleanup(self._restore_settings)

    def tearDown(self):
        self._restore_settings()

    def _restore_settings(self):
        if getattr(self, "_restored", False):
            return
        self._restored = True
        database.set_settings(self._all_saved)

    def _set(self, **values):
        merged = {k: values.get(k, self.saved[k]) for k in self.KEYS}
        database.set_settings(merged)

    def test_shopify_redirect_adds_utm_and_is_allowlisted(self):
        self._set(show_store="0", share_qr_enabled="1",
                  shopify_url="https://shop.example/store?ref=home")
        response = self.client.get("/go/shopify")
        self.assertEqual(response.status_code, 302)
        parts = urlsplit(response.location)
        self.assertEqual(parts.scheme, "https")
        self.assertEqual(parts.netloc, "shop.example")
        self.assertEqual(parts.path, "/store")
        query = parse_qs(parts.query)
        self.assertEqual(query.get("ref"), ["home"])
        self.assertEqual(query.get("utm_source"), ["asa-oz.com"])
        self.assertEqual(query.get("utm_medium"), ["link"])
        self.assertEqual(query.get("utm_campaign"), ["shopify"])

        custom = self.client.get("/go/shopify?utm_medium=qr&utm_campaign=poster")
        self.assertEqual(custom.status_code, 302)
        query = parse_qs(urlsplit(custom.location).query)
        self.assertEqual(query.get("utm_medium"), ["qr"])
        self.assertEqual(query.get("utm_campaign"), ["poster"])

        for bad in ("/go/unknown", "/go/https://evil.example", "/go/../admin"):
            with self.subTest(path=bad):
                self.assertEqual(self.client.get(bad).status_code, 404)
        self.assertEqual(self.client.get("/go/shopify?utm_medium=bad%20value").status_code, 400)

    def test_empty_or_invalid_shopify_url_hides_destination(self):
        self._set(show_store="0", share_qr_enabled="1", shopify_url="")
        self.assertEqual(self.client.get("/go/shopify").status_code, 404)
        self.assertEqual(self.client.get("/qr/shopify.svg").status_code, 404)
        body = self.client.get("/essentials").get_data(as_text=True)
        self.assertNotIn("/go/shopify", body)
        self.assertNotIn("/qr/shopify.svg", body)

        self._set(shopify_url="javascript:alert(1)")
        self.assertEqual(self.client.get("/go/shopify").status_code, 404)
        self.assertEqual(self.client.get("/qr/shopify.svg").status_code, 404)

    def test_qr_endpoints_return_cached_accessible_images(self):
        self._set(show_store="0", share_qr_enabled="1",
                  shopify_url="https://asaoz.myshopify.com")
        svg = self.client.get("/qr/shopify.svg")
        self.assertEqual(svg.status_code, 200)
        self.assertEqual(svg.mimetype, "image/svg+xml")
        self.assertIn("immutable", svg.headers.get("Cache-Control", ""))
        text = svg.get_data(as_text=True)
        self.assertIn("<svg", text)
        self.assertIn("viewBox=", text)
        self.assertIn('role="img"', text)
        self.assertIn('aria-label="QR code to shop on Shopify"', text)
        self.assertIn('fill="#fff"', text)

        png = self.client.get("/qr/shopify.png")
        self.assertEqual(png.status_code, 200)
        self.assertEqual(png.mimetype, "image/png")
        self.assertTrue(png.data.startswith(b"\x89PNG\r\n\x1a\n"))

        download = self.client.get("/qr/shopify.svg?download=1")
        self.assertEqual(download.status_code, 200)
        self.assertIn("attachment", download.headers.get("Content-Disposition", ""))
        self.assertIn("asaoz-qr-shopify.svg", download.headers.get("Content-Disposition", ""))

        for bad in ("/qr/shopify.gif", "/qr/nope.svg", "/qr/nope.png"):
            with self.subTest(path=bad):
                self.assertEqual(self.client.get(bad).status_code, 404)

    def test_share_controls_work_without_onsite_store(self):
        self._set(show_store="0", share_qr_enabled="1",
                  shopify_url="https://asaoz.myshopify.com")
        body = self.client.get("/essentials").get_data(as_text=True)
        self.assertIn('id="share"', body)
        self.assertIn("/qr/shopify.svg", body)
        self.assertIn('class="shop-share"', body)
        self.assertIn("data-share-url=", body)
        self.assertNotIn("/qr/store.svg", body)
        self.assertNotIn("Browse the on-site store", body)

        self._set(share_qr_enabled="0")
        body = self.client.get("/essentials").get_data(as_text=True)
        self.assertNotIn('id="share"', body)
        self.assertNotIn("/qr/shopify.svg", body)

    def test_onsite_store_card_and_product_qr_when_enabled(self):
        self._set(show_store="1", share_qr_enabled="1",
                  shopify_url="https://asaoz.myshopify.com")
        product_id = "share-test-product"
        self.addCleanup(database.delete_product, product_id)
        database.save_product({
            "id": product_id,
            "name": "Share Test Product",
            "type": "physical",
            "price": 12,
            "desc": "A physical product used to exercise QR markup.",
            "active": 1,
            "offering": "essentials",
        })

        body = self.client.get("/essentials").get_data(as_text=True)
        self.assertIn("/qr/store.svg", body)
        self.assertIn("/go/store", body)
        self.assertIn("On-site store", body)

        store_redirect = self.client.get("/go/store")
        self.assertEqual(store_redirect.status_code, 302)
        self.assertIn("/store", store_redirect.location)
        self.assertEqual(self.client.get("/qr/store.svg").status_code, 200)
        self.assertEqual(self.client.get("/qr/store.png").status_code, 200)

        # Product QR is no longer limited to digital/virtual product types.
        page = self.client.get("/product/%s" % product_id)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("/qr/product/%s.svg" % product_id, html)
        product_svg = self.client.get("/qr/product/%s.svg" % product_id)
        self.assertEqual(product_svg.status_code, 200)
        self.assertIn("QR code for Share Test Product",
                      product_svg.get_data(as_text=True))
        self.assertEqual(self.client.get("/qr/product/%s.png" % product_id).status_code, 200)

        self._set(show_store="0")
        self.assertEqual(self.client.get("/go/store").status_code, 404)
        self.assertEqual(self.client.get("/qr/store.svg").status_code, 404)
        self.assertEqual(self.client.get("/qr/product/%s.svg" % product_id).status_code, 404)

    def test_admin_settings_expose_share_preview_and_reject_bad_url(self):
        sign_in(self.client)
        page = self.client.get("/admin/settings")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Share &amp; QR codes", html)
        self.assertIn("Shopify QR preview", html)
        self.assertIn("/qr/shopify.svg", html)
        self.assertIn("Download PNG", html)
        self.assertNotIn("etsy", html.lower())

        self._set(show_store="0", share_qr_enabled="1",
                  shopify_url="https://asaoz.myshopify.com")
        token = csrf_token(self.client, "/admin/settings")
        saved = self.client.post("/admin/settings", data={
            "_csrf": token,
            "shopify_url": "https://new-shop.example/",
            "share_qr_enabled": "1",
            "show_store": "0",
        })
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(database.get_settings().get("shopify_url"),
                         "https://new-shop.example/")

        token = csrf_token(self.client, "/admin/settings")
        saved = self.client.post("/admin/settings", data={
            "_csrf": token,
            "shopify_url": "javascript:alert(1)",
            "share_qr_enabled": "1",
            "show_store": "0",
        })
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(database.get_settings().get("shopify_url"),
                         "https://new-shop.example/")

    def test_no_etsy_remains_in_active_site_code_or_templates(self):
        for key in database.DEFAULT_SETTINGS:
            self.assertNotIn("etsy", key.lower())
        for rel in ("templates/essentials.html", "templates/base.html",
                    "templates/partials/footer.html", "templates/admin/settings.html"):
            with open(os.path.join(os.path.dirname(TEMPLATE_ROOT), rel),
                      encoding="utf-8") as fh:
                self.assertNotIn("etsy", fh.read().lower(), rel)


class TemplateIntegrity(unittest.TestCase):
    """Block chains and url_for references resolve."""

    def _parse(self, name):
        with open(os.path.join(TEMPLATE_ROOT, name), encoding="utf-8") as fh:
            return flask_app.jinja_env.parse(fh.read())

    def _blocks(self, name):
        ast = self._parse(name)
        blocks = {b.name for b in ast.find_all(nodes.Block)}
        parent = None
        for node in ast.find_all(nodes.Extends):
            if isinstance(node.template, nodes.Const):
                parent = node.template.value
            break
        return blocks, parent

    def test_extends_targets_exist(self):
        for name in admin_templates():
            _blocks, parent = self._blocks(name)
            if parent and parent != name:
                with self.subTest(template=name):
                    self.assertTrue(
                        os.path.exists(os.path.join(TEMPLATE_ROOT, parent)),
                        "%s extends missing template %s" % (name, parent),
                    )

    def test_overrides_use_a_real_block_name(self):
        """A template may only override block names its shell actually defines.

        Jinja discards a block whose name no ancestor declares, so a typo or a
        stale name from before the shell refactor drops that section without any
        error. Restricting children to the shell's real vocabulary is what makes
        the silent failure impossible; a block a template *introduces* is fine,
        since admin/app.html defines page_title, page_actions and content for
        its own children.
        """
        info = {}
        for name in admin_templates():
            info[name] = self._blocks(name)

        for name, (blocks, parent) in info.items():
            if not blocks or not parent:
                continue
            allowed = self._inherited(info, name)
            with self.subTest(template=name):
                self.assertTrue(
                    blocks <= allowed or blocks & allowed,
                    "%s overrides no known block of %s: %s"
                    % (name, parent, sorted(blocks - allowed)),
                )
                unknown = {b for b in blocks if b not in allowed and b not in APP_BLOCKS}
                self.assertEqual(
                    unknown, set(),
                    "%s uses block names the admin shell never defines: %s"
                    % (name, sorted(unknown)),
                )


    def test_every_defined_block_is_used_by_a_descendant(self):
        """A block nobody renders is dead markup, usually a refactor leftover."""
        info = {}
        for name in admin_templates():
            info[name] = self._blocks(name)

        def extends(name, target, seen=None):
            """True when `name`'s chain reaches `target`."""
            seen = seen or set()
            if name in seen:
                return False
            seen.add(name)
            blocks, parent = info.get(name, (set(), None))
            if parent == target:
                return True
            return extends(parent, target, seen) if parent else False

        for name, (blocks, parent) in info.items():
            introduced = blocks - self._inherited(info, name)
            for block in sorted(introduced):
                consumers = [
                    other for other in info
                    if other != name and block in info[other][0] and extends(other, name)
                ]
                with self.subTest(template=name, block=block):
                    self.assertTrue(
                        consumers,
                        "%s defines block %r that no child renders" % (name, block),
                    )

    @staticmethod
    def _inherited(info, name):
        out = set()
        walk, seen = info.get(name, (set(), None))[1], set()
        while walk and walk not in seen:
            seen.add(walk)
            if walk not in info:
                break
            parent_blocks, walk = info[walk]
            out |= parent_blocks
        return out

    def test_url_for_targets_are_real_endpoints(self):
        endpoints = {r.endpoint for r in flask_app.url_map.iter_rules()}
        for name in admin_templates():
            with open(os.path.join(TEMPLATE_ROOT, name), encoding="utf-8") as fh:
                referenced = set(URL_FOR_RE.findall(fh.read()))
            for target in sorted(referenced):
                with self.subTest(template=name, endpoint=target):
                    self.assertIn(
                        target, endpoints,
                        "%s calls url_for('%s'), which is not a route" % (name, target),
                    )


class NavIntegrity(unittest.TestCase):
    """The sidebar's string endpoint tables stay in sync with the URL map."""

    def _nav_source(self):
        with open(os.path.join(TEMPLATE_ROOT, "admin/_nav.html"), encoding="utf-8") as fh:
            return fh.read()

    def test_nav_sections_and_children_exist(self):
        source = self._nav_source()
        endpoints = {r.endpoint for r in flask_app.url_map.iter_rules()}
        section_block, parent_block = source.split("nav_parent", 1)
        sections = set(re.findall(r"\('(admin_[A-Za-z0-9_]*)',\s*'", section_block))
        children = set(re.findall(r"'(admin_[A-Za-z0-9_]*)':", parent_block))
        targets = set(re.findall(r":\s*'(admin_[A-Za-z0-9_]*)'", parent_block))
        self.assertTrue(sections, "no nav sections parsed from _nav.html")
        for endpoint in sorted(sections | children):
            with self.subTest(endpoint=endpoint):
                self.assertIn(endpoint, endpoints, "_nav.html names missing route %s" % endpoint)
        for target in sorted(targets):
            with self.subTest(target=target):
                self.assertIn(
                    target, sections,
                    "_nav.html maps a child to %s, which is not a nav section" % target,
                )

    def test_photos_and_drive_children_are_mapped(self):
        """The POST endpoints in the media area must keep the sidebar lit."""
        parent_block = self._nav_source().split("nav_parent", 1)[1]
        for endpoint in ("admin_photos_session", "admin_photos_cancel",
                         "admin_photos_import", "admin_drive_import", "admin_drive_link"):
            with self.subTest(endpoint=endpoint):
                self.assertIn(endpoint, parent_block, "%s has no nav_parent entry" % endpoint)


if __name__ == "__main__":
    unittest.main()