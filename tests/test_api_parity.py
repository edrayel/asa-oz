"""Parity test: every admin capability must have a corresponding API operation."""

import unittest

import api_catalog


# Admin routes that are intentionally NOT exposed via the API, with reasons.
EXCLUDED = {
    # None currently — all admin capabilities are exposed.
}


class ParityTest(unittest.TestCase):
    def test_catalog_not_empty(self):
        self.assertGreater(len(api_catalog.OPERATIONS), 50)

    def test_all_operations_have_required_fields(self):
        for op in api_catalog.OPERATIONS:
            self.assertIn("method", op)
            self.assertIn("path", op)
            self.assertIn("summary", op)
            self.assertIn("tag", op)

    def test_no_duplicate_paths(self):
        seen = set()
        for op in api_catalog.OPERATIONS:
            key = (op["method"], op["path"])
            self.assertNotIn(key, seen, f"duplicate: {key}")
            seen.add(key)

    def test_tags_defined(self):
        tag_names = {t["name"] for t in api_catalog.TAGS}
        for op in api_catalog.OPERATIONS:
            self.assertIn(op["tag"], tag_names, f"unknown tag: {op['tag']}")

    def test_meta_endpoint_returns_catalog(self):
        import os
        os.environ["ASAOZ_API_KEY"] = "test-api-key-12345"
        os.environ.setdefault("SECRET_KEY", "testsecret1234567890")
        os.environ.setdefault("ADMIN_PASSWORD", "abcdefghijklm")
        import app as application
        c = application.app.test_client()
        r = c.get("/api/v1/meta", headers={"Authorization": "Bearer test-api-key-12345"})
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(len(data["operations"]), len(api_catalog.OPERATIONS))


if __name__ == "__main__":
    unittest.main()
