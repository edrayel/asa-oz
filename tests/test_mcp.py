"""Tests for the AsaOZ MCP server's filesystem confinement."""

import os
import tempfile
import unittest

os.environ.setdefault("ASAOZ_API_KEY", "test-key")
os.environ.setdefault("SECRET_KEY", "test-secret-key-1234567890")
os.environ.setdefault("ADMIN_PASSWORD", "abcdefghijklm")
os.environ["APP_ENV"] = "test"

import asaoz_mcp.asaoz_mcp.server as server  # noqa: E402


class McpPathSafety(unittest.TestCase):
    def test_relative_path_stays_in_root(self):
        p = server._safe_path("data/asaoz.sqlite3")
        self.assertTrue(p.startswith(server.FS_ROOT))

    def test_traversal_rejected(self):
        for bad in ("../../etc/passwd", "/etc/passwd", "..", "../"):
            with self.assertRaises(ValueError):
                server._safe_path(bad)

    def test_symlink_escape_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = server.FS_ROOT
            try:
                server.FS_ROOT = tmp
                os.symlink("/etc", os.path.join(tmp, "escape"))
                with self.assertRaises(ValueError):
                    server._safe_path("escape/passwd")
            finally:
                server.FS_ROOT = original


if __name__ == "__main__":
    unittest.main()