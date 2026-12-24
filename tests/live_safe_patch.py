"""Live-safe patch harness.

Every live test reads the original value, applies a unique marker, verifies
the public page, then restores the original in a finally block. The guard
scan fails if any marker is left behind.

Usage:
  python tests/live_safe_patch.py section <page> <url_path> <section> <field> "<value>"
  python tests/live_safe_patch.py setting <key> <url_path> "<value>"
  python tests/live_safe_patch.py guard <url_path> [...]
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cms

BASE = os.environ.get("ASAOZ_BASE_URL", "https://asa-oz.com").rstrip("/")
KEY_FILE = os.path.expanduser("~/.config/opencode/keys/asaoz_api_key")
MARKER_PREFIX = "__KILO_TEST_"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def _key():
    with open(KEY_FILE) as fh:
        return fh.read().strip()


def api(method, path, body=None):
    data = None
    headers = {"Authorization": "Bearer " + _key(), "User-Agent": UA}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        raise SystemExit("API %s %s -> %s %s" % (method, path, exc.code, exc.read().decode()[:300]))


def fetch(path):
    url = BASE + path + ("&" if "?" in path else "?") + "__t=%d" % int(time.time() * 1000)
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        # Error pages (404/500) still carry the body we want to inspect.
        return exc.read().decode("utf-8", "replace")


def marker():
    return "%s%d__" % (MARKER_PREFIX, int(time.time() * 1000))


def get_stored_section(page, section):
    data = api("GET", "/api/v1/pages/%s" % page)
    return (data.get("sections", {}).get(section) or {}).get("content") or {}


def get_resolved_section(page, section):
    stored = api("GET", "/api/v1/pages/%s" % page).get("sections", {})
    resolved = cms.resolve(page, stored).get(section, {})
    return {k: v for k, v in resolved.items() if k != "active"}


def patch_section(page, section, content):
    api("PATCH", "/api/v1/pages/%s" % page, {section: content})


def get_settings():
    return api("GET", "/api/v1/settings")


def patch_settings(values):
    return api("PATCH", "/api/v1/settings", values)


def live_safe_section(page, url_path, section, field, value):
    stored = get_stored_section(page, section)
    resolved = get_resolved_section(page, section)
    if field not in resolved:
        raise SystemExit("field %s.%s.%s not present; refusing to guess" % (page, section, field))
    mark = marker()
    print("original %s.%s.%s = %r" % (page, section, field, str(resolved[field])[:80]))
    try:
        patch_section(page, section, {**resolved, field: mark})
        html = fetch(url_path)
        if mark not in html:
            raise SystemExit("marker not visible on %s" % url_path)
        print("marker visible on %s" % url_path)
    finally:
        patch_section(page, section, stored)
        print("restored original")
    html = fetch(url_path)
    if mark in html:
        raise SystemExit("MARKER STILL PRESENT on %s" % url_path)
    print("verified restored")


def live_safe_setting(key, url_path, value):
    original = get_settings().get(key)
    if original is None:
        raise SystemExit("setting %s not present; refusing to guess" % key)
    mark = marker()
    print("original %s = %r" % (key, str(original)[:80]))
    try:
        patch_settings({key: mark})
        html = fetch(url_path)
        if mark not in html:
            raise SystemExit("marker not visible on %s" % url_path)
        print("marker visible on %s" % url_path)
    finally:
        patch_settings({key: original})
        print("restored original")
    html = fetch(url_path)
    if mark in html:
        raise SystemExit("MARKER STILL PRESENT on %s" % url_path)
    print("verified restored")


def guard(paths):
    bad = []
    for path in paths:
        html = fetch(path)
        if MARKER_PREFIX in html:
            bad.append(path)
    if bad:
        raise SystemExit("markers left on: %s" % ", ".join(bad))
    print("guard clean: %s" % ", ".join(paths))


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    cmd = sys.argv[1]
    if cmd == "section" and len(sys.argv) == 7:
        live_safe_section(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6])
    elif cmd == "setting" and len(sys.argv) == 5:
        live_safe_setting(sys.argv[2], sys.argv[3], sys.argv[4])
    elif cmd == "guard" and len(sys.argv) >= 3:
        guard(sys.argv[2:])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()