"""Live MCP smoke test (Gemini readiness).

Exercises the deployed MCP server over HTTP, the same path Gemini uses:
tool discovery, page read/patch/restore, filesystem tools, backup and the
destructive-consent gate. The privacy page is restored in a finally block.

Usage:
  MCP_TOKEN=<token> python tests/live_mcp_smoke.py
"""

import asyncio
import json
import os
import sys
import time

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

BASE = os.environ.get("ASAOZ_BASE_URL", "https://mcp.asa-oz.com").rstrip("/")
TOKEN = os.environ.get("MCP_TOKEN", "").strip()
URL = "%s/%s/mcp" % (BASE, TOKEN)


async def call(session, name, args=None):
    res = await session.call_tool(name, args or {})
    text = res.content[0].text
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"text": text}


async def main():
    if not TOKEN:
        raise SystemExit("MCP_TOKEN is required")

    async with streamablehttp_client(URL) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = sorted(t.name for t in tools.tools)
            print("tools:", len(names))
            assert len(names) >= 24, names

            # 1. page read
            page = await call(session, "get_page", {"page": "privacy"})
            original = page["data"]["sections"]["body"]["content"]
            print("privacy.body keys:", sorted(original)[:4])

            # 2. patch with a marker, verify, restore
            marker = "__MCP_SMOKE_%d__" % int(time.time() * 1000)
            try:
                out = await call(session, "patch_page",
                                 {"page": "privacy", "sections": {"body": {**original, "intro": marker}}})
                assert out["status"] == 200, out
                again = await call(session, "get_page", {"page": "privacy"})
                assert again["data"]["sections"]["body"]["content"]["intro"] == marker
                print("patch_page round-trip: ok")
            finally:
                restored = await call(session, "patch_page",
                                      {"page": "privacy", "sections": {"body": original}})
                assert restored["status"] == 200, restored
            final = await call(session, "get_page", {"page": "privacy"})
            assert final["data"]["sections"]["body"]["content"]["intro"] == original["intro"]
            assert marker not in json.dumps(final)
            print("restore: ok")

            # 3. filesystem
            listing = await call(session, "fs_list", {"path": "."})
            assert "entries" in listing, listing
            print("fs_list entries:", len(listing["entries"]))
            read = await call(session, "fs_read", {"path": "app/ebooks/02-the-in-between.md"})
            assert read["size"] > 0, read
            print("fs_read bytes:", read["size"])

            # 4. backup
            backup = await call(session, "asaoz_backup", {})
            assert backup["ok"], backup
            print("backup:", backup["backup"])

            # 5. consent gate
            gated = await call(session, "asaoz_request", {"method": "DELETE", "path": "/products/__none__"})
            assert gated["consent_required"], gated
            print("consent gate: ok")

            # 6. guidelines
            guidelines = await call(session, "asaoz_guidelines", {})
            assert "BACK UP BEFORE DANGEROUS WORK" in guidelines.get("text", "")
            print("guidelines: ok")

    print("LIVE MCP SMOKE: PASS")


if __name__ == "__main__":
    asyncio.run(main())