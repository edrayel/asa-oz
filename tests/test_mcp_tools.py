"""MCP tool tests: every tool, the consent gates and the filesystem.

The API layer is covered by tests/test_api.py; these tests exercise the MCP
wrappers themselves (argument handling, consent prompts, response shapes)
without touching the live site.
"""

import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("ASAOZ_API_KEY", "test-key")
os.environ.setdefault("SECRET_KEY", "test-secret-key-1234567890")
os.environ.setdefault("ADMIN_PASSWORD", "abcdefghijklm")
os.environ["APP_ENV"] = "test"

import asaoz_mcp.asaoz_mcp.server as server  # noqa: E402


class McpApiTools(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def fake(method, path, params=None, body=None, confirm=False):
            self.calls.append((method, path, params, body, confirm))
            return {"status": 200, "data": {"ok": True}}

        self.patcher = mock.patch.object(server, "_request", fake)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()

    def test_meta(self):
        out = json.loads(server.asaoz_meta())
        self.assertEqual(out["status"], 200)
        self.assertEqual(self.calls[-1][:2], ("GET", "/meta"))

    def test_guidelines(self):
        text = server.asaoz_guidelines()
        self.assertIn("BACK UP BEFORE DANGEROUS WORK", text)
        self.assertIn("ASK FOR CONSENT", text)

    def test_read_tools(self):
        cases = [
            (lambda: server.list_orders("paid"), ("GET", "/orders")),
            (lambda: server.list_users("member", "active", "x"), ("GET", "/users")),
            (lambda: server.get_settings(), ("GET", "/settings")),
            (lambda: server.get_page("privacy"), ("GET", "/pages/privacy")),
            (lambda: server.list_products(), ("GET", "/products")),
            (lambda: server.list_feedback("open"), ("GET", "/feedback")),
            (lambda: server.list_bookings("open"), ("GET", "/bookings")),
            (lambda: server.list_testimonials("open"), ("GET", "/testimonials")),
            (lambda: server.export_data(), ("GET", "/export")),
            (lambda: server.list_files(), ("GET", "/files")),
        ]
        for fn, expected in cases:
            fn()
            self.assertEqual(self.calls[-1][:2], expected)

    def test_write_tools(self):
        cases = [
            (lambda: server.set_order_status(7, "confirmed"), ("PATCH", "/orders/7")),
            (lambda: server.set_booking_status(8, "confirmed"), ("PATCH", "/bookings/8")),
            (lambda: server.set_testimonial_status(9, "approved"), ("PATCH", "/testimonials/9")),
            (lambda: server.patch_settings({"x": "y"}), ("PATCH", "/settings")),
            (lambda: server.patch_page("privacy", {"body": {"intro": "x"}}), ("PATCH", "/pages/privacy")),
        ]
        for fn, expected in cases:
            fn()
            self.assertEqual(self.calls[-1][:2], expected)

    def test_purge_media(self):
        out = json.loads(server.purge_media("abc123", confirm=True))
        self.assertEqual(out["status"], 200)
        self.assertEqual(self.calls[-1][:2], ("POST", "/drive/purge"))
        self.assertEqual(self.calls[-1][3], {"file_id": "abc123"})
        self.assertTrue(self.calls[-1][4])

    def test_purge_media_file_requires_consent(self):
        out = json.loads(server.purge_media("abc123"))
        self.assertTrue(out["consent_required"])
        self.assertEqual(self.calls, [])

    def test_purge_media_all_requires_consent(self):
        out = json.loads(server.purge_media())
        self.assertTrue(out["consent_required"])
        self.assertEqual(self.calls, [])

    def test_request_get(self):
        out = json.loads(server.asaoz_request("GET", "/orders"))
        self.assertEqual(out["status"], 200)
        self.assertEqual(self.calls[-1][:2], ("GET", "/orders"))

    def test_request_destructive_gate(self):
        out = json.loads(server.asaoz_request("DELETE", "/products/1"))
        self.assertTrue(out["consent_required"])
        self.assertEqual(out["risk"], "high")
        self.assertEqual(self.calls, [])
        server.asaoz_request("DELETE", "/products/1", confirm=True)
        self.assertEqual(self.calls[-1][:2], ("DELETE", "/products/1"))
        self.assertTrue(self.calls[-1][4])

    def test_request_import_and_revert_gates(self):
        for method, path in (("POST", "/import"), ("POST", "/pages/privacy/revert/1"),
                             ("POST", "/drive/purge")):
            out = json.loads(server.asaoz_request(method, path))
            self.assertTrue(out["consent_required"], path)


class McpFileSystem(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original_root = server.FS_ROOT
        self.original_backup = server.BACKUP_DIR
        server.FS_ROOT = self.tmp.name
        server.BACKUP_DIR = os.path.join(self.tmp.name, "data", "backups")

    def tearDown(self):
        server.FS_ROOT = self.original_root
        server.BACKUP_DIR = self.original_backup
        self.tmp.cleanup()

    def test_write_read_list_delete(self):
        self.assertTrue(json.loads(server.fs_write("a.txt", "hello"))["ok"])
        self.assertEqual(json.loads(server.fs_read("a.txt"))["content"], "hello")
        names = [e["name"] for e in json.loads(server.fs_list())["entries"]]
        self.assertIn("a.txt", names)
        self.assertEqual(json.loads(server.fs_stat("a.txt"))["type"], "file")
        self.assertTrue(json.loads(server.fs_delete("a.txt", confirm=True))["ok"])
        self.assertIn("error", json.loads(server.fs_read("a.txt")))

    def test_overwrite_gate(self):
        server.fs_write("a.txt", "one")
        out = json.loads(server.fs_write("a.txt", "two"))
        self.assertTrue(out["consent_required"])
        out = json.loads(server.fs_write("a.txt", "two", confirm=True))
        self.assertTrue(out["ok"])
        self.assertIsNotNone(out["backup"])
        self.assertTrue(os.path.exists(os.path.join(server.FS_ROOT, out["backup"])))

    def test_delete_gate(self):
        server.fs_write("b.txt", "x")
        out = json.loads(server.fs_delete("b.txt"))
        self.assertTrue(out["consent_required"])
        self.assertTrue(os.path.exists(os.path.join(server.FS_ROOT, "b.txt")))

    def test_traversal_rejected(self):
        for bad in ("../../etc/passwd", "/etc/passwd", ".."):
            out = json.loads(server.fs_read(bad))
            self.assertIn("error", out, bad)

    def test_backup_database(self):
        os.makedirs(os.path.join(server.FS_ROOT, "data"), exist_ok=True)
        conn = sqlite3.connect(os.path.join(server.FS_ROOT, "data", "asaoz.sqlite3"))
        conn.execute("CREATE TABLE t (x)")
        conn.commit()
        conn.close()
        out = json.loads(server.asaoz_backup())
        self.assertTrue(out["ok"])
        self.assertTrue(os.path.exists(os.path.join(server.FS_ROOT, out["backup"])))

    def test_backup_file(self):
        server.fs_write("c.txt", "data")
        out = json.loads(server.asaoz_backup("c.txt"))
        self.assertTrue(out["ok"])
        self.assertTrue(os.path.exists(os.path.join(server.FS_ROOT, out["backup"])))


if __name__ == "__main__":
    unittest.main()