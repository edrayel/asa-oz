"""Asa-OZ™ MCP server (stdio).

Wraps the /api/v1 REST API. Reads ASAOZ_BASE_URL and ASAOZ_API_KEY from env.
"""

import json
import os
import sys

import httpx
from mcp.server.fastmcp import FastMCP

BASE_URL = os.environ.get("ASAOZ_BASE_URL", "https://asa-oz.com").rstrip("/")
API_KEY = os.environ.get("ASAOZ_API_KEY", "").strip()

if not API_KEY:
    print("ASAOZ_API_KEY is required", file=sys.stderr)
    sys.exit(1)

# FastMCP's constructor defaults override its env settings, so read the
# deployment knobs explicitly.
mcp = FastMCP(
    "asaoz",
    host=os.environ.get("FASTMCP_HOST", "127.0.0.1"),
    port=int(os.environ.get("FASTMCP_PORT", "8000")),
    streamable_http_path=os.environ.get("FASTMCP_STREAMABLE_HTTP_PATH", "/mcp"),
)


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


@mcp.tool()
def asaoz_meta() -> str:
    """Fetch the API operation catalog."""
    return json.dumps(_request("GET", "/meta"), indent=2)


@mcp.tool()
def asaoz_request(method: str, path: str, params: dict = None, body: dict = None,
                  confirm: bool = False) -> str:
    """Generic API caller. method: GET/POST/PATCH/DELETE. path: e.g. /orders.

    Pass confirm=True for destructive calls (DELETE, /import, /revert) — the
    API rejects them without the X-Confirm header.
    """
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


def main():
    # stdio for a local client (Kilo/Claude Desktop); streamable-http for a
    # remote host (ChatGPT/Gemini). Configure the bind with FASTMCP_HOST and
    # FASTMCP_PORT, and put the remote behind an authenticating proxy.
    transport = (os.environ.get("ASAOZ_MCP_TRANSPORT") or "stdio").strip()
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
