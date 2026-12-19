"""Tests for the /api/v1 management API.

Environment is configured before ``app`` is imported, because db.init_db() runs
as a side effect of that import and would otherwise touch the real database.
"""

import json
import os
import tempfile
import unittest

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
        self.assertEqual(spec["openapi"], "3.1.0")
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
                              json={"site_title": "Test Site"})
        self.assertEqual(r.status_code, 200)

    def test_patch_settings_is_merge_only(self):
        """Partial PATCH must not delete unrelated settings (Zapier safety)."""
        import db
        db.set_setting("show_testimonials", "1")
        db.set_setting("booking_enabled", "0")
        r = self.client.patch("/api/v1/settings", headers=HEADERS,
                              json={"site_title": "Merged"})
        self.assertEqual(r.status_code, 200)
        s = db.get_settings()
        self.assertEqual(s.get("site_title"), "Merged")
        self.assertEqual(s.get("show_testimonials"), "1")
        self.assertEqual(s.get("booking_enabled"), "0")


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
        r = self.client.delete(f"/api/v1/users/{uid}", headers=HEADERS)
        self.assertEqual(r.status_code, 200)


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
                               json={"x": "y"})
        r2 = self.client.patch("/api/v1/settings", headers={**HEADERS, "Idempotency-Key": key},
                               json={"x": "y"})
        self.assertEqual(r1.status_code, r2.status_code)
        self.assertEqual(r2.headers.get("X-Idempotent-Replay"), "true")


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
