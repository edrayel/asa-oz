"""Tests for the optional ZeptoMail REST delivery path in mailer.py."""

import os
import unittest
from unittest import mock

import mailer


class MailerRest(unittest.TestCase):
    def _deliver(self, token):
        env = {
            "ZOHO_ACCESS_TOKEN": token,
            "ADMIN_EMAIL": "admin@example.com",
            "FROM_EMAIL": "no-reply@example.com",
        }
        response = mock.Mock()
        response.raise_for_status.return_value = None
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(mailer, "_log"), \
                mock.patch.object(mailer.requests, "post", return_value=response) as post:
            os.environ.pop("ZOHO_API_URL", None)
            ok = mailer._deliver_rest(
                "admin", "to@example.com", "Hi", "text", "<p>html</p>", False)
        return ok, post.call_args

    def test_uses_zeptomail_auth_header_and_endpoint(self):
        ok, call = self._deliver("send-token")
        self.assertTrue(ok)
        args, kwargs = call
        self.assertEqual(args[0], "https://api.zeptomail.com/v1.1/email")
        self.assertEqual(kwargs["headers"]["authorization"], "Zoho-enczapkey send-token")

    def test_does_not_double_prefix(self):
        ok, call = self._deliver("Zoho-enczapkey send-token")
        self.assertTrue(ok)
        self.assertEqual(call.kwargs["headers"]["authorization"],
                         "Zoho-enczapkey send-token")


if __name__ == "__main__":
    unittest.main()
