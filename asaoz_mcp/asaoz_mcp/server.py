"""Asa-OZ™ MCP server.

Wraps the /api/v1 REST API and exposes a filesystem confined to the AsaOZ
workspace. Reads ASAOZ_BASE_URL and ASAOZ_API_KEY from env.

Filesystem tools resolve every path inside ASAOZ_FS_ROOT (default
/workspace in the container, the repo root locally). Path traversal and
symlinks that escape the root are rejected, and the container's rootfs is
read-only, so a compromised server cannot write outside the workspace.
"""

import datetime
import json
import os
import shutil
import sqlite3
import sys
import tarfile

import httpx
from mcp.server.fastmcp import FastMCP

BASE_URL = os.environ.get("ASAOZ_BASE_URL", "https://asa-oz.com").rstrip("/")
API_KEY = os.environ.get("ASAOZ_API_KEY", "").strip()

if not API_KEY:
    print("ASAOZ_API_KEY is required", file=sys.stderr)
    sys.exit(1)

_DEFAULT_ROOT = "/workspace" if os.path.isdir("/workspace") else os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FS_ROOT = os.path.realpath(os.environ.get("ASAOZ_FS_ROOT") or _DEFAULT_ROOT)
BACKUP_DIR = os.path.join(FS_ROOT, "data", "backups")

# FastMCP's constructor defaults override its env settings, so read the
# deployment knobs explicitly.
mcp = FastMCP(
    "asaoz",
    host=os.environ.get("FASTMCP_HOST", "127.0.0.1"),
    port=int(os.environ.get("FASTMCP_PORT", "8000")),
    streamable_http_path=os.environ.get("FASTMCP_STREAMABLE_HTTP_PATH", "/mcp"),
)

GUIDELINES = """Asa-OZ management protocol for agents.

1. READ BEFORE WRITE. Use get_page/get_settings/list_* to read the current
   value before changing it.
2. BACK UP BEFORE DANGEROUS WORK. Call asaoz_backup() (database) or
   fs_delete/fs_write with backup=True (files) before any destructive change.
3. ASK FOR CONSENT. For deletes, restores, imports, overwrites and bulk
   status changes: explain what will change, the risk, and the backup path,
   then wait for the user's explicit consent.
4. CONFIRM. Only after consent, retry the operation with confirm=True.
5. NEVER leave test copy on the live site. If you patch a value to test it,
   restore the original value in the same turn.
6. PREFER REVERSIBLE CHANGES. Page edits are versioned; use the version
   history to revert.
"""


def _err(exc):
    return json.dumps({"error": str(exc)}, indent=2)


def _safe_path(path):
    """Resolve a workspace-relative path, rejecting escapes."""
    if not path or not str(path).strip():
        raise ValueError("path is required")
    raw = str(path)
    if os.path.isabs(raw):
        candidate = os.path.realpath(raw)
    else:
        candidate = os.path.realpath(os.path.join(FS_ROOT, raw))
    if candidate != FS_ROOT and not candidate.startswith(FS_ROOT + os.sep):
        raise ValueError("path escapes the AsaOZ workspace: %s" % path)
    return candidate


def _rel(target):
    return os.path.relpath(target, FS_ROOT)


def _consent(operation, target, reason):
    return {
        "consent_required": True,
        "operation": operation,
        "target": _rel(target),
        "risk": "high",
        "reason": reason,
        "instructions": ("Back up first (asaoz_backup or backup=True), explain "
                         "the risk to the user, get explicit consent, then "
                         "retry with confirm=True."),
    }


def _backup_path(target):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = os.path.basename(target.rstrip(os.sep)) or "item"
    dest = os.path.join(BACKUP_DIR, "gemini-%s-%s" % (name, ts))
    if os.path.isdir(target):
        dest += ".tar.gz"
        with tarfile.open(dest, "w:gz") as tar:
            tar.add(target, arcname=name)
    else:
        shutil.copy2(target, dest)
    return _rel(dest)


def _request(method, path, params=None, body=None, confirm=False):
    url = f"{BASE_URL}/api/v1{path}"
    headers = {"Authorization": f"Bearer {API_KEY}"}
    if confirm:
        headers["X-Confirm"] = "true"
    with httpx.Client(timeout=60.0) as client:
        resp = client.request(method, url, params=params, json=body, headers=headers)
    try:
        data = resp.json()
    except Exception:
        data = resp.text
    return {"status": resp.status_code, "data": data}


# ---------- API ----------

@mcp.tool()
def asaoz_meta() -> str:
    """Fetch the API operation catalog."""
    return json.dumps(_request("GET", "/meta"), indent=2)


@mcp.tool()
def asaoz_guidelines() -> str:
    """The consent and backup protocol for dangerous operations."""
    return GUIDELINES


_DESTRUCTIVE_METHODS = {"DELETE"}
_DESTRUCTIVE_PARTS = ("/import", "/revert", "/drive/purge")


def _is_destructive(method, path):
    return method.upper() in _DESTRUCTIVE_METHODS or any(p in path for p in _DESTRUCTIVE_PARTS)


@mcp.tool()
def asaoz_request(method: str, path: str, params: dict = None, body: dict = None,
                  confirm: bool = False) -> str:
    """Generic API caller. method: GET/POST/PATCH/DELETE. path: e.g. /orders.

    Destructive calls (DELETE, /import, /revert) return a consent prompt until
    confirm=True is passed.
    """
    if _is_destructive(method, path) and not confirm:
        return json.dumps({
            "consent_required": True,
            "operation": "%s %s" % (method.upper(), path),
            "risk": "high",
            "reason": "Destructive API operation (delete/restore/import).",
            "instructions": ("Call asaoz_backup(), explain the risk, get explicit "
                             "consent, then retry with confirm=True."),
        }, indent=2)
    return json.dumps(_request(method, path, params=params, body=body, confirm=confirm),
                      indent=2)


# Convenience tools
@mcp.tool()
def list_orders(status: str = "") -> str:
    """List orders, optionally filtered by status."""
    params = {"status": status} if status else None
    return json.dumps(_request("GET", "/orders", params=params), indent=2)


@mcp.tool()
def set_order_status(order_id: int, status: str) -> str:
    """Update an order's status."""
    return json.dumps(_request("PATCH", f"/orders/{order_id}", body={"status": status}), indent=2)


@mcp.tool()
def list_users(role: str = "", status: str = "", q: str = "") -> str:
    """List users with optional filters."""
    params = {}
    if role:
        params["role"] = role
    if status:
        params["status"] = status
    if q:
        params["q"] = q
    return json.dumps(_request("GET", "/users", params=params or None), indent=2)


@mcp.tool()
def get_settings() -> str:
    """Read all site settings."""
    return json.dumps(_request("GET", "/settings"), indent=2)


@mcp.tool()
def patch_settings(settings: dict) -> str:
    """Merge site settings."""
    return json.dumps(_request("PATCH", "/settings", body=settings), indent=2)


@mcp.tool()
def get_page(page: str) -> str:
    """Read a CMS page (sections)."""
    return json.dumps(_request("GET", f"/pages/{page}"), indent=2)


@mcp.tool()
def patch_page(page: str, sections: dict) -> str:
    """Update page sections."""
    return json.dumps(_request("PATCH", f"/pages/{page}", body=sections), indent=2)


@mcp.tool()
def list_products() -> str:
    """List products."""
    return json.dumps(_request("GET", "/products"), indent=2)


@mcp.tool()
def list_feedback(status: str = "") -> str:
    """List feedback, optionally filtered by status."""
    params = {"status": status} if status else None
    return json.dumps(_request("GET", "/feedback", params=params), indent=2)


@mcp.tool()
def list_bookings(status: str = "") -> str:
    """List bookings, optionally filtered by status."""
    params = {"status": status} if status else None
    return json.dumps(_request("GET", "/bookings", params=params), indent=2)


@mcp.tool()
def set_booking_status(booking_id: int, status: str) -> str:
    """Update a booking's status."""
    return json.dumps(_request("PATCH", f"/bookings/{booking_id}", body={"status": status}), indent=2)


@mcp.tool()
def list_testimonials(status: str = "") -> str:
    """List testimonials, optionally filtered by status."""
    params = {"status": status} if status else None
    return json.dumps(_request("GET", "/testimonials", params=params), indent=2)


@mcp.tool()
def set_testimonial_status(testimonial_id: int, status: str) -> str:
    """Update a testimonial's status."""
    return json.dumps(_request("PATCH", f"/testimonials/{testimonial_id}", body={"status": status}), indent=2)


@mcp.tool()
def export_data() -> str:
    """Export all site data as JSON."""
    return json.dumps(_request("GET", "/export"), indent=2)


@mcp.tool()
def list_files() -> str:
    """List media files."""
    return json.dumps(_request("GET", "/files"), indent=2)


# ---------- Backup ----------

@mcp.tool()
def asaoz_backup(target: str = "") -> str:
    """Back up the site database (default) or a file/directory in the workspace."""
    try:
        if not target:
            db_path = os.path.join(FS_ROOT, "data", "asaoz.sqlite3")
            if not os.path.exists(db_path):
                return json.dumps({"error": "database not found at %s" % db_path}, indent=2)
            os.makedirs(BACKUP_DIR, exist_ok=True)
            ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            dest = os.path.join(BACKUP_DIR, "asaoz-%s.sqlite3" % ts)
            src = sqlite3.connect(db_path)
            dst = sqlite3.connect(dest)
            src.backup(dst)
            src.close()
            dst.close()
            return json.dumps({"ok": True, "backup": _rel(dest),
                               "bytes": os.path.getsize(dest)}, indent=2)
        target_path = _safe_path(target)
        return json.dumps({"ok": True, "backup": _backup_path(target_path)}, indent=2)
    except Exception as exc:
        return _err(exc)


@mcp.tool()
def ga4_report(dimensions: str = "", metrics: str = "sessions,screenPageViews",
               start_date: str = "7daysAgo", end_date: str = "today") -> str:
    """Read a Google Analytics 4 report.

    dimensions: comma-separated (e.g. country,source/medium)
    metrics: comma-separated (default sessions,screenPageViews)
    dates: GA4 forms such as 7daysAgo / today / 2026-01-01
    """
    params = {"metrics": metrics, "start_date": start_date, "end_date": end_date}
    if dimensions:
        params["dimensions"] = dimensions
    return json.dumps(_request("GET", "/analytics", params=params), indent=2)


@mcp.tool()
def purge_media(file_id: str = "", confirm: bool = False) -> str:
    """Purge the Drive media cache (disk + Cloudflare edge).

    Use after replacing an image so the new bytes appear immediately.
    Every purge asks for consent first because it clears cached content;
    without file_id it purges every Drive image.
    """
    if not confirm:
        return json.dumps({
            "consent_required": True,
            "operation": ("purge all Drive media" if not file_id
                          else "purge Drive media %s" % file_id),
            "risk": "low",
            "reason": ("Clears the disk and Cloudflare caches for %s; "
                       "the next page view refetches from Drive." % (
                           "every Drive image" if not file_id else "this Drive image")),
            "instructions": "Explain the risk, get consent, then retry with confirm=True.",
        }, indent=2)
    body = {"file_id": file_id} if file_id else {}
    return json.dumps(_request("POST", "/drive/purge", body=body, confirm=confirm), indent=2)


# ---------- Filesystem ----------

@mcp.tool()
def fs_list(path: str = ".") -> str:
    """List files and directories under the AsaOZ workspace."""
    try:
        target = _safe_path(path)
        if not os.path.isdir(target):
            return json.dumps({"error": "not a directory"}, indent=2)
        entries = []
        for name in sorted(os.listdir(target)):
            p = os.path.join(target, name)
            st = os.stat(p)
            entries.append({"name": name,
                            "type": "dir" if os.path.isdir(p) else "file",
                            "size": st.st_size, "mtime": int(st.st_mtime)})
        return json.dumps({"path": _rel(target), "entries": entries}, indent=2)
    except Exception as exc:
        return _err(exc)


@mcp.tool()
def fs_read(path: str, max_bytes: int = 200000) -> str:
    """Read a text file under the AsaOZ workspace (default max 200 KB)."""
    try:
        target = _safe_path(path)
        if not os.path.isfile(target):
            return json.dumps({"error": "not a file"}, indent=2)
        size = os.path.getsize(target)
        if size > max_bytes:
            return json.dumps({"error": "file is %d bytes; max %d" % (size, max_bytes)}, indent=2)
        with open(target, "r", encoding="utf-8", errors="replace") as fh:
            content = fh.read()
        return json.dumps({"path": _rel(target), "size": size, "content": content}, indent=2)
    except Exception as exc:
        return _err(exc)


@mcp.tool()
def fs_write(path: str, content: str, confirm: bool = False) -> str:
    """Write a text file under the AsaOZ workspace.

    Overwriting an existing file requires confirm=True; a backup is taken
    automatically and returned.
    """
    try:
        target = _safe_path(path)
        exists = os.path.exists(target)
        if exists and not confirm:
            return json.dumps(_consent("overwrite", target,
                                       "This replaces an existing file."), indent=2)
        backup = _backup_path(target) if exists else None
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(content)
        return json.dumps({"ok": True, "path": _rel(target),
                           "bytes": len(content.encode()), "backup": backup}, indent=2)
    except Exception as exc:
        return _err(exc)


@mcp.tool()
def fs_delete(path: str, confirm: bool = False, backup: bool = True) -> str:
    """Delete a file or directory. Requires confirm=True; backs up first."""
    try:
        target = _safe_path(path)
        if target == FS_ROOT:
            return json.dumps({"error": "refusing to delete the workspace root"}, indent=2)
        if not os.path.exists(target):
            return json.dumps({"error": "not found"}, indent=2)
        if not confirm:
            return json.dumps(_consent("delete", target,
                                       "This permanently removes the item."), indent=2)
        backup_path = _backup_path(target) if backup else None
        if os.path.isdir(target):
            shutil.rmtree(target)
        else:
            os.remove(target)
        return json.dumps({"ok": True, "deleted": _rel(target), "backup": backup_path}, indent=2)
    except Exception as exc:
        return _err(exc)


@mcp.tool()
def fs_stat(path: str) -> str:
    """Stat a file or directory in the workspace."""
    try:
        target = _safe_path(path)
        st = os.stat(target)
        return json.dumps({"path": _rel(target), "type": "dir" if os.path.isdir(target) else "file",
                           "size": st.st_size, "mtime": int(st.st_mtime)}, indent=2)
    except Exception as exc:
        return _err(exc)


def main():
    # stdio for a local client (Kilo/Claude Desktop); streamable-http for a
    # remote host (ChatGPT/Gemini). Configure the bind with FASTMCP_HOST and
    # FASTMCP_PORT, and put the remote behind an authenticating proxy.
    transport = (os.environ.get("ASAOZ_MCP_TRANSPORT") or "stdio").strip()
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()