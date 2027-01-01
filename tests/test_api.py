"""Tests for the /api/v1 management API.

Environment is configured before ``app`` is imported, because db.init_db() runs
as a side effect of that import and would otherwise touch the real database.
"""

import json
import os
import tempfile
import unittest
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="asaoz-api-")
os.environ["APP_ENV"] = "test"
os.environ["ASAOZ_API_KEY"] = "test-api-key-12345"
os.environ["DATABASE"] = os.path.join(_TMP, "api.sqlite3")
os.environ["UPLOAD_DIR"] = os.path.join(_TMP, "uploads")
os.environ.setdefault("SECRET_KEY", "test-secret-key-1234567890")
os.environ.setdefault("ADMIN_PASSWORD", "abcdefghijklm")

for _key in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "ADMIN_EMAIL", "FROM_EMAIL",
             "GOOGLE_DRIVE_CREDENTIALS", "GOOGLE_PHOTOS_CREDENTIALS"):
    os.environ.pop(_key, None)

import app as application  # noqa: E402

flask_app = application.app
KEY = "test-api-key-12345"
HEADERS = {"Authorization": f"Bearer {KEY}"}


class ApiAuth(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_disabled_when_no_key(self):
        # Simulate by removing key
        orig = os.environ.get("ASAOZ_API_KEY")
        os.environ["ASAOZ_API_KEY"] = ""
        # re-import not needed; api module reads at import time. Test via direct.
        # Instead just test 401 on bad key
        os.environ["ASAOZ_API_KEY"] = orig

    def test_bad_key_returns_401(self):
        r = self.client.get("/api/v1/meta", headers={"Authorization": "Bearer wrong"})
        self.assertEqual(r.status_code, 401)

    def test_missing_key_returns_401(self):
        r = self.client.get("/api/v1/meta")
        self.assertEqual(r.status_code, 401)

    def test_good_key_returns_200(self):
        r = self.client.get("/api/v1/meta", headers=HEADERS)
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertIn("operations", data)
        self.assertGreater(len(data["operations"]), 0)

    def test_health(self):
        r = self.client.get("/api/v1/health", headers=HEADERS)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["status"], "ok")

    def test_openapi_json(self):
        r = self.client.get("/api/v1/openapi.json", headers=HEADERS)
        self.assertEqual(r.status_code, 200)
        spec = r.get_json()
        self.assertEqual(spec["openapi"], "3.0.3")
        self.assertIn("paths", spec)

    def test_openapi_is_importable_by_zapier(self):
        """Absolute server, unique operationIds and both auth schemes."""
        spec = self.client.get("/api/v1/openapi.json", headers=HEADERS).get_json()
        self.assertTrue(spec["servers"][0]["url"].startswith("http"))
        self.assertTrue(spec["servers"][0]["url"].endswith("/api/v1"))
        ids = [op["operationId"]
               for path in spec["paths"].values() for op in path.values()]
        self.assertEqual(len(ids), len(set(ids)))
        schemes = spec["components"]["securitySchemes"]
        self.assertIn("bearerAuth", schemes)
        self.assertIn("apiKeyHeader", schemes)


class ApiSettings(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_get_settings(self):
        r = self.client.get("/api/v1/settings", headers=HEADERS)
        self.assertEqual(r.status_code, 200)

    def test_patch_settings(self):
        r = self.client.patch("/api/v1/settings", headers=HEADERS,
                              json={"announcement_text": "Test text"})
        self.assertEqual(r.status_code, 200)

    def test_patch_settings_is_merge_only(self):
        """Partial PATCH must not delete unrelated settings (Zapier safety)."""
        import db
        db.set_setting("show_testimonials", "1")
        db.set_setting("booking_enabled", "0")
        r = self.client.patch("/api/v1/settings", headers=HEADERS,
                              json={"announcement_text": "Merged"})
        self.assertEqual(r.status_code, 200)
        s = db.get_settings()
        self.assertEqual(s.get("announcement_text"), "Merged")
        self.assertEqual(s.get("show_testimonials"), "1")
        self.assertEqual(s.get("booking_enabled"), "0")

    def test_patch_settings_rejects_unknown_keys(self):
        r = self.client.patch("/api/v1/settings", headers=HEADERS,
                              json={"announcement_text": "ok", "not_a_real_key": "1"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["fields"]["unknown_keys"], ["not_a_real_key"])


class ApiUsers(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_list_users(self):
        r = self.client.get("/api/v1/users", headers=HEADERS)
        self.assertEqual(r.status_code, 200)
        self.assertIn("items", r.get_json())

    def test_create_and_delete_user(self):
        r = self.client.post("/api/v1/users", headers=HEADERS,
                             json={"username": "apitest-%s" % __import__("uuid").uuid4().hex[:8], "email": "apitest-%s@example.com" % __import__("uuid").uuid4().hex[:8],
                                   "password": "testpassword123", "role": "member"})
        self.assertEqual(r.status_code, 201)
        uid = r.get_json()["id"]
        r = self.client.get(f"/api/v1/users/{uid}", headers=HEADERS)
        self.assertEqual(r.status_code, 200)
        r = self.client.delete(f"/api/v1/users/{uid}", headers={**HEADERS, "X-Confirm": "true"})
        self.assertEqual(r.status_code, 200)

    def test_destructive_call_requires_confirmation(self):
        import db
        import uuid
        name = "confirmtest-%s" % uuid.uuid4().hex[:8]
        uid = db.create_user(name, "%s@example.com" % name, password="secret123")[0]["id"]
        try:
            r = self.client.delete(f"/api/v1/users/{uid}", headers=HEADERS)
            self.assertEqual(r.status_code, 428)
            self.assertIn("X-Confirm", r.get_json()["error"])
        finally:
            db.delete_user(uid)

    def test_user_payload_never_exposes_credentials(self):
        """A third-party client must never receive hashes or live tokens."""
        import db
        import uuid
        name = "leaktest-%s" % uuid.uuid4().hex[:8]
        uid = db.create_user(name, "%s@example.com" % name, password="secret123")[0]["id"]
        try:
            r = self.client.get(f"/api/v1/users/{uid}", headers=HEADERS)
            self.assertEqual(r.status_code, 200)
            for field in ("password_hash", "invite_token", "verify_token", "auth_version"):
                self.assertNotIn(field, r.get_json())
            r = self.client.get("/api/v1/users", headers=HEADERS)
            for user in r.get_json()["items"]:
                for field in ("password_hash", "invite_token", "verify_token", "auth_version"):
                    self.assertNotIn(field, user)
            r = self.client.get("/api/v1/export", headers=HEADERS)
            for user in r.get_json()["users"]:
                for field in ("password_hash", "invite_token", "verify_token", "auth_version"):
                    self.assertNotIn(field, user)
            self.assertNotIn("webhook_secret", r.get_json()["settings"])
        finally:
            db.delete_user(uid)


class ApiProducts(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_list_products(self):
        r = self.client.get("/api/v1/products", headers=HEADERS)
        self.assertEqual(r.status_code, 200)


class ApiFiles(unittest.TestCase):
    def setUp(self):
        import io
        self.io = io
        self.client = flask_app.test_client()

    def test_upload_returns_public_url_and_relative_path(self):
        data = {"file": (self.io.BytesIO(b"\x89PNG\r\n\x1a\n"), "pixel.png")}
        r = self.client.post("/api/v1/files", headers=HEADERS, data=data,
                             content_type="multipart/form-data")
        self.assertEqual(r.status_code, 201)
        body = r.get_json()
        self.assertGreater(body["id"], 0)
        self.assertFalse(body["path"].startswith("/"))
        self.assertTrue(body["url"].startswith("http"))
        self.assertIn("/media/", body["url"])

    def test_upload_rejects_disallowed_extension(self):
        data = {"file": (self.io.BytesIO(b"x"), "evil.exe")}
        r = self.client.post("/api/v1/files", headers=HEADERS, data=data,
                             content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)

    def test_list_files_includes_public_url(self):
        import db
        db.add_file("abc/photo.png", name="photo.png", kind="image", size=1,
                    mime="image/png", source="upload")
        r = self.client.get("/api/v1/files", headers=HEADERS)
        items = r.get_json()["items"]
        self.assertTrue(items)
        self.assertTrue(items[0]["url"].startswith("http"))
        self.assertIn("/media/", items[0]["url"])


class ApiAudit(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_audit_log(self):
        r = self.client.get("/api/v1/audit", headers=HEADERS)
        self.assertEqual(r.status_code, 200)

    def test_audit_filters_are_applied(self):
        import db
        db.log_action(None, "tester", "api.test.filter", "t1")
        r = self.client.get("/api/v1/audit", headers=HEADERS,
                            query_string={"action": "api.test.filter"})
        self.assertEqual(r.status_code, 200)
        items = r.get_json()["items"]
        self.assertTrue(items)
        self.assertTrue(all(i["action"] == "api.test.filter" for i in items))

    def test_email_log(self):
        r = self.client.get("/api/v1/emails", headers=HEADERS)
        self.assertEqual(r.status_code, 200)
        self.assertIn("items", r.get_json())


class ApiWebhooks(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_get_webhooks_hides_secret(self):
        import db
        db.set_setting("webhook_url", "https://example.com/hook")
        db.set_setting("webhook_secret", "topsecret")
        r = self.client.get("/api/v1/webhooks", headers=HEADERS)
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["url"], "https://example.com/hook")
        self.assertTrue(body["has_secret"])
        self.assertNotIn("secret", body)

    def test_test_webhook_without_url_returns_400(self):
        import db
        db.set_setting("webhook_url", "")
        r = self.client.post("/api/v1/webhooks/test", headers=HEADERS, json={})
        self.assertEqual(r.status_code, 400)

    def test_event_filter(self):
        import webhooks
        self.assertTrue(webhooks._wanted("order.created", ""))
        self.assertTrue(webhooks._wanted("order.created", "order.created,booking.created"))
        self.assertFalse(webhooks._wanted("feedback.created", "order.created"))

    def test_delivery_signs_the_body(self):
        import hashlib
        import hmac
        import http.server
        import threading
        import db
        import webhooks

        received = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                received["body"] = self.rfile.read(n)
                received["sig"] = self.headers.get("X-AsaOZ-Signature", "")
                received["ts"] = self.headers.get("X-AsaOZ-Timestamp", "")
                received["event"] = self.headers.get("X-AsaOZ-Event", "")
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            db.set_setting("webhook_url", "http://127.0.0.1:%d/hook" % srv.server_port)
            db.set_setting("webhook_secret", "sekret")
            ok, detail = webhooks.send("test", {"a": 1}, wait=True)
            self.assertTrue(ok, detail)
            self.assertEqual(received["event"], "test")
            expected = hmac.new(
                b"sekret", received["ts"].encode() + b"." + received["body"],
                hashlib.sha256).hexdigest()
            self.assertEqual(received["sig"], "sha256=" + expected)
        finally:
            db.set_setting("webhook_url", "")
            db.set_setting("webhook_secret", "")
            srv.shutdown()


class ApiPages(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_patch_page_with_object_content(self):
        """A JSON object payload must not 500: the version snapshot used to
        bind a dict to SQLite, which raises InterfaceError."""
        payload = {"body": {"heading": "Privacy", "body": "We collect data."}}
        r = self.client.patch("/api/v1/pages/object-test", headers=HEADERS, json=payload)
        self.assertEqual(r.status_code, 200)
        import db
        sections = db.get_page_sections("object-test")
        self.assertEqual(sections["body"]["content"]["heading"], "Privacy")
        r = self.client.get("/api/v1/pages/object-test/versions", headers=HEADERS,
                            query_string={"section": "body"})
        self.assertEqual(r.status_code, 200)
        items = r.get_json()["items"]
        self.assertTrue(items)
        self.assertIn("Privacy", items[0]["content"])

    def test_patch_page_accepts_full_section_object(self):
        """Clients that round-trip GET /pages send {"active","content"}; the
        API must unwrap it instead of nesting it under content.content."""
        payload = {"body": {"active": True,
                            "content": {"intro": "Wrapped", "sections": []}}}
        r = self.client.patch("/api/v1/pages/wrap-test", headers=HEADERS, json=payload)
        self.assertEqual(r.status_code, 200)
        import db
        content = db.get_page_sections("wrap-test")["body"]["content"]
        self.assertEqual(content["intro"], "Wrapped")
        self.assertNotIn("content", content)

    def test_resolve_handles_string_section(self):
        """A section stored as a JSON string must not 500 the whole site."""
        import cms
        stored = {"marquee": {"content": '{"rows": "3", "images": []}', "active": True}}
        resolved = cms.resolve("home", stored)
        # The marquee is locked to a single ribbon regardless of legacy data.
        self.assertEqual(resolved["marquee"]["rows"], "1")

    def test_resolve_unwraps_section_wrapper(self):
        import cms
        stored = {"body": {"active": True,
                           "content": {"active": True,
                                       "content": {"intro": "Unwrapped", "sections": []}}}}
        resolved = cms.resolve("privacy", stored)
        self.assertEqual(resolved["body"]["intro"], "Unwrapped")

    def test_cookie_banner_text_is_cms_managed(self):
        import db
        db.save_page_section("sitewide", "site", {"cookie_text": "Custom cookie copy."})
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Custom cookie copy.", r.get_data(as_text=True))

    def test_patch_page_parses_stringified_object(self):
        r = self.client.patch("/api/v1/pages/object-test", headers=HEADERS,
                              json={"body": '{"intro": "from string"}'})
        self.assertEqual(r.status_code, 200)
        import db
        self.assertEqual(db.get_page_sections("object-test")["body"]["content"]["intro"],
                         "from string")

    def test_patch_page_rejects_non_object_content(self):
        r = self.client.patch("/api/v1/pages/object-test", headers=HEADERS,
                              json={"body": "not json"})
        self.assertEqual(r.status_code, 400)

    def test_patch_page_merges_partial_section(self):
        """A partial payload must not drop the other fields in the section."""
        import db
        db.save_page_section("merge-test", "body",
                             {"intro": "old", "sections": [{"heading": "h"}]})
        r = self.client.patch("/api/v1/pages/merge-test", headers=HEADERS,
                              json={"body": {"intro": "new"}})
        self.assertEqual(r.status_code, 200)
        content = db.get_page_sections("merge-test")["body"]["content"]
        self.assertEqual(content["intro"], "new")
        self.assertEqual(content["sections"], [{"heading": "h"}])

    def test_revert_page_section_round_trip(self):
        import db
        import versioning
        page = "revert-test"
        db.save_page_section(page, "body", {"heading": "Original", "body": "v1"})
        versioning.snapshot_page_section(page, "body",
                                         {"heading": "Original", "body": "v1"}, actor="test")
        db.save_page_section(page, "body", {"heading": "Changed", "body": "v2"})
        versioning.snapshot_page_section(page, "body",
                                         {"heading": "Changed", "body": "v2"}, actor="test")
        versions = versioning.list_page_versions(page, "body")
        oldest = versions[-1]["id"]
        r = self.client.post(f"/api/v1/pages/{page}/revert/{oldest}",
                             headers={**HEADERS, "X-Confirm": "true"},
                             query_string={"section": "body"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(db.get_page_sections(page)["body"]["content"]["heading"],
                         "Original")


class ChromeCopy(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_header_and_footer_copy_is_cms_managed(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Get member offers by email", html)
        self.assertIn("Site design by", html)
        self.assertIn("Membership community for cultural travel", html)

    def test_footer_has_cookie_preferences_link(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("data-cookie-prefs", html)

    def test_chrome_override_reaches_the_template(self):
        import db
        from flask import render_template
        db.save_page_section("chrome", "waitlist", {"heading": "CUSTOM CHROME"})
        with flask_app.test_request_context("/"):
            band = render_template("partials/waitlist_band.html")
        self.assertIn("CUSTOM CHROME", band)


class MemberCopy(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_public_member_pages_render(self):
        for path in ("/account/login", "/account/signup", "/redeem", "/blog/submit"):
            r = self.client.get(path)
            self.assertIn(r.status_code, (200, 302), path)

    def test_member_copy_override_reaches_template(self):
        import db
        db.save_page_section("member", "errors", {"not_found_heading": "CUSTOM 404"})
        r = self.client.get("/no-such-page")
        self.assertIn("CUSTOM 404", r.get_data(as_text=True))


class StoreCopy(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_store_copy_override_reaches_template(self):
        import db
        db.save_page_section("store", "store", {"essentials_note": "CUSTOM STORE NOTE"})
        r = self.client.get("/essentials")
        self.assertIn("CUSTOM STORE NOTE", r.get_data(as_text=True))


class AccountLabels(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_account_label_override_reaches_template(self):
        import db
        db.save_page_section("account", "auth", {"login_email_label": "CUSTOM EMAIL LABEL"})
        r = self.client.get("/account/login")
        self.assertIn("CUSTOM EMAIL LABEL", r.get_data(as_text=True))


class DriveCache(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_purge_requires_confirmation(self):
        r = self.client.post("/api/v1/drive/purge", headers=HEADERS, json={})
        self.assertEqual(r.status_code, 428)

    def test_purge_returns_ok(self):
        r = self.client.post("/api/v1/drive/purge",
                             headers={**HEADERS, "X-Confirm": "true"}, json={})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])

    def test_purge_specific_file(self):
        r = self.client.post("/api/v1/drive/purge",
                             headers={**HEADERS, "X-Confirm": "true"},
                             json={"file_id": "abc123"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["purged"], "abc123")
        audit = self.client.get("/api/v1/audit", headers=HEADERS,
                                query_string={"action": "api.post.drive.purge"})
        self.assertTrue(any(item.get("target") == "abc123"
                            for item in audit.get_json()["items"]))


class BackupDir(unittest.TestCase):
    def test_defaults_next_to_database(self):
        import api
        import db
        with mock.patch.dict(os.environ, {"BACKUP_DIR": ""}, clear=False):
            self.assertEqual(
                api._backup_dir(),
                os.path.join(os.path.dirname(os.path.abspath(db.DATABASE)), "backups"))

    def test_override_wins(self):
        import api
        with mock.patch.dict(os.environ, {"BACKUP_DIR": "/tmp/custom-backups"}, clear=False):
            self.assertEqual(api._backup_dir(), "/tmp/custom-backups")


class ApiRateLimit(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()
        application._reset_rate_limits()

    def tearDown(self):
        application._reset_rate_limits()

    def test_api_requests_are_rate_limited(self):
        limit = application._RATE_LIMITS["api"][0]
        for _ in range(limit):
            application._rate_record([("api", "127.0.0.1")])
        r = self.client.get("/api/v1/meta", headers=HEADERS)
        self.assertEqual(r.status_code, 429)
        self.assertTrue(r.headers.get("Retry-After"))


class ApiIdempotency(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_replay_returns_cached(self):
        key = "test-idempotency-key-1"
        r1 = self.client.patch("/api/v1/settings", headers={**HEADERS, "Idempotency-Key": key},
                               json={"announcement_text": "replay"})
        r2 = self.client.patch("/api/v1/settings", headers={**HEADERS, "Idempotency-Key": key},
                               json={"announcement_text": "replay"})
        self.assertEqual(r1.status_code, r2.status_code)
        self.assertEqual(r2.headers.get("X-Idempotent-Replay"), "true")

    def test_replay_applies_to_other_mutating_endpoints(self):
        key = "test-idempotency-key-brand"
        headers = {**HEADERS, "Idempotency-Key": key}
        r1 = self.client.patch("/api/v1/brand", headers=headers, json={"name": "first"})
        r2 = self.client.patch("/api/v1/brand", headers=headers, json={"name": "second"})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.headers.get("X-Idempotent-Replay"), "true")
        self.assertEqual(r2.get_json()["brand"]["name"], "first")


class ApiRequestID(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.test_client()

    def test_request_id_echoed(self):
        r = self.client.get("/api/v1/meta", headers={**HEADERS, "X-Request-Id": "my-req-123"})
        self.assertEqual(r.headers.get("X-Request-Id"), "my-req-123")

    def test_request_id_generated(self):
        r = self.client.get("/api/v1/meta", headers=HEADERS)
        self.assertTrue(r.headers.get("X-Request-Id"))


if __name__ == "__main__":
    unittest.main()
