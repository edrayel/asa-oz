"""Tests for submission rate limiting (brute-force / spam flood brake).

Covers the per-IP/per-email limiter primitives, the feedback form
refusing submissions once a flood trips the limit, the member-login
lockout being enforced before password verification, and the
last-hop X-Forwarded-For parsing used for limiter keys behind Traefik.
"""

import os
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="asaoz-ratelimit-")
os.environ["SECRET_KEY"] = "ratelimit-test-key-not-a-real-secret"
os.environ["ADMIN_PASSWORD"] = "ratelimit_test_password"
os.environ["DATABASE"] = os.path.join(_TMP, "ratelimit.sqlite3")
os.environ["UPLOAD_DIR"] = os.path.join(_TMP, "uploads")
os.environ["APP_URL"] = "http://localhost:5000"
os.environ["APP_ENV"] = "test"

for _key in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "ADMIN_EMAIL", "FROM_EMAIL",
             "GOOGLE_DRIVE_CREDENTIALS", "GOOGLE_PHOTOS_CREDENTIALS"):
    os.environ.pop(_key, None)

import app as application  # noqa: E402
import captcha  # noqa: E402
import db as database  # noqa: E402

flask_app = application.app
flask_app.config["TESTING"] = True


def csrf_token(client, path):
    html = client.get(path).get_data(as_text=True)
    marker = 'name="_csrf" value="'
    assert marker in html, "no CSRF token on %s" % path
    return html.split(marker, 1)[1].split('"', 1)[0]


class LimiterPrimitives(unittest.TestCase):
    def setUp(self):
        application._reset_rate_limits()

    def tearDown(self):
        application._reset_rate_limits()

    def test_other_ip_is_unaffected(self):
        for _ in range(8):
            application._rate_record([("forms", "203.0.113.1")])
        self.assertGreater(application._rate_wait([("forms", "203.0.113.1")]), 0)
        self.assertEqual(application._rate_wait([("forms", "203.0.113.2")]), 0)

    def test_reset_clears_blocks(self):
        for _ in range(8):
            application._rate_record([("forms", "198.51.100.9")])
        self.assertGreater(application._rate_wait([("forms", "198.51.100.9")]), 0)
        application._reset_rate_limits()
        self.assertEqual(application._rate_wait([("forms", "198.51.100.9")]), 0)


class FormsFlooding(unittest.TestCase):
    def setUp(self):
        application._reset_rate_limits()
        self.client = flask_app.test_client()

    def tearDown(self):
        application._reset_rate_limits()

    def test_feedback_form_blocks_after_the_limit(self):
        token = csrf_token(self.client, "/")
        before = len(database.list_feedback())
        for i in range(8):
            response = self.client.post("/feedback", data={
                "category": "General", "text": "Flood %d" % i, "_csrf": token,
                "altcha": captcha.solve_for_tests(),
            })
            self.assertNotIn("Too many submissions", response.get_data(as_text=True))
        self.assertEqual(len(database.list_feedback()), before + 8)
        response = self.client.post("/feedback", data={
            "category": "General", "text": "One too many", "_csrf": token,
            "altcha": captcha.solve_for_tests(),
        })
        self.assertIn("Too many submissions", response.get_data(as_text=True))
        self.assertEqual(len(database.list_feedback()), before + 8)


class BookingKillSwitch(unittest.TestCase):
    def setUp(self):
        application._reset_rate_limits()
        self.client = flask_app.test_client()

    def tearDown(self):
        database.set_setting("booking_enabled", "1")
        application._reset_rate_limits()

    def test_booking_disabled_setting_refuses_submission(self):
        database.set_setting("booking_enabled", "0")
        before = len([b for b in database.list_bookings()
                      if b["email"] == "killswitch@example.com"])
        token = csrf_token(self.client, "/")
        response = self.client.post("/booking", data={
            "name": "Probe", "email": "killswitch@example.com",
            "topic": "other", "message": "hello", "_csrf": token,
            "altcha": captcha.solve_for_tests(),
        })
        self.assertIn("temporarily unavailable", response.get_data(as_text=True))
        after = len([b for b in database.list_bookings()
                     if b["email"] == "killswitch@example.com"])
        self.assertEqual(before, after)


class MemberLoginLockout(unittest.TestCase):
    def setUp(self):
        application._reset_rate_limits()
        self.client = flask_app.test_client()

    def test_member_login_locks_after_five_failures(self):
        token = csrf_token(self.client, "/account/login")
        for _ in range(5):
            response = self.client.post("/account/login", data={
                "login": "lockout-victim@example.com", "password": "wrong-password",
                "_csrf": token,
            })
            self.assertEqual(response.status_code, 401)
        response = self.client.post("/account/login", data={
            "login": "lockout-victim@example.com", "password": "wrong-password",
            "_csrf": token,
        })
        self.assertEqual(response.status_code, 429)
        self.assertIn("Too many failed attempts", response.get_data(as_text=True))


class ClientIpParsing(unittest.TestCase):
    def test_trusted_proxy_uses_last_forwarded_hop(self):
        old = os.environ.get("TRUST_PROXY")
        os.environ["TRUST_PROXY"] = "1"
        try:
            with flask_app.test_request_context(
                headers={"X-Forwarded-For": "9.9.9.9, 5.5.5.5"},
                environ_base={"REMOTE_ADDR": "10.0.0.1"},
            ):
                self.assertEqual(application._client_ip(), "5.5.5.5")
        finally:
            if old is None:
                os.environ.pop("TRUST_PROXY", None)
            else:
                os.environ["TRUST_PROXY"] = old

    def test_untrusted_proxy_ignores_forwarded_header(self):
        old = os.environ.pop("TRUST_PROXY", None)
        try:
            with flask_app.test_request_context(
                headers={"X-Forwarded-For": "9.9.9.9"},
                environ_base={"REMOTE_ADDR": "10.0.0.1"},
            ):
                self.assertEqual(application._client_ip(), "10.0.0.1")
        finally:
            if old is not None:
                os.environ["TRUST_PROXY"] = old


if __name__ == "__main__":
    unittest.main()
