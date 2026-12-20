"""Parity test: every admin capability must have a corresponding API operation.

The route table is read from app.py and mapped onto the API catalog, so a new
admin route without an API operation fails the build instead of being claimed
in a comment.
"""

import os
import re
import unittest

import api_catalog

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")

# UI-only pages that have no API equivalent: the dashboard, the HTML forms, and
# the admin's own password page (the API authenticates with a key, not a session).
EXCLUDED = {
    ("GET", ""),
    ("GET", "/blog/new"),
    ("GET", "/dynamic-pages/new"),
    ("GET", "/import"),
    ("GET", "/password"),
    ("GET", "/photos"),
    ("POST", "/password"),
}


def _routes():
    lines = open(APP).read().splitlines()
    out = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("@app.route("):
            j = i
            blob = lines[j]
            while ")" not in blob.split("(", 1)[1] and j + 1 < len(lines) and j - i < 6:
                j += 1
                blob += " " + lines[j].strip()
            m = re.search(r'@app\.route\(\s*["\']([^"\']+)["\']\s*(?:,\s*methods\s*=\s*\[([^\]]*)\])?', blob)
            k = j + 1
            admin = False
            while k < len(lines) and k < j + 8:
                t = lines[k].strip()
                if t.startswith("@admin_required"):
                    admin = True
                if t.startswith("def "):
                    break
                k += 1
            if admin and m:
                methods = re.findall(r'["\']([A-Z]+)["\']', m.group(2) or "") or ["GET"]
                out.append((m.group(1), methods))
            i = j + 1
        else:
            i += 1
    return out


def _norm(path):
    path = re.sub(r"<[^>:]+:([^>]+)>", r"{\1}", path)
    path = re.sub(r"<([^>]+)>", r"{\1}", path)
    return path.replace("/admin", "", 1)


def _canon(path):
    return re.sub(r"\{[^}]+\}", "{}", path)


def _to_api(path, method):
    p = _norm(path)
    if method == "GET":
        if p.startswith("/export/") and p.endswith(".csv"):
            return ("GET", "/export/{resource}.csv")
        return ("GET", p)
    if p.endswith("/new"):
        return ("POST", p[:-4])
    if p.endswith("/delete"):
        return ("DELETE", p[:-7])
    if p.endswith("/status") or p.endswith("/role"):
        # status/role are carried in the body of the resource PATCH
        if p.startswith(("/bookings/", "/orders/", "/testimonials/")):
            return ("PATCH", p.rsplit("/", 1)[0])
        return ("PATCH", p)
    if p.endswith("/save"):
        return ("PATCH", p[:-5])
    if p.endswith("/upload"):
        return ("POST", "/files")
    if re.search(r"\{[^}]+\}$", p):
        return ("PATCH", p)
    if p in ("/brand", "/settings"):
        return ("PATCH", p)
    return ("POST", p)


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

    def test_every_admin_capability_has_an_api_operation(self):
        catalog = {(op["method"].upper(), _canon(op["path"]))
                   for op in api_catalog.OPERATIONS}
        missing = []
        for path, methods in _routes():
            for method in methods:
                if (method, _norm(path)) in EXCLUDED:
                    continue
                api = _to_api(path, method)
                if (api[0], _canon(api[1])) not in catalog:
                    missing.append((method, _norm(path), api))
        self.assertEqual(missing, [],
                         "admin capabilities with no API operation: %s" % missing)

    def test_meta_endpoint_returns_catalog(self):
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
