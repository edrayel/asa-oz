"""Single source of truth for the API/MCP operation catalog.

Each entry describes one operation the API exposes. It is consumed by:
  - api.py  (/api/v1/meta and the route registration)
  - openapi.py (OpenAPI 3.0.3 spec generation)
  - mcp/asaoz_mcp/server.py (tool descriptions)

Keep this list in sync with the admin routes in app.py. The parity test
(tests/test_api_parity.py) fails the build if an admin_required route has
no corresponding catalog entry (or is not in the EXCLUDED allow-list).

Fields:
  method      HTTP method
  path       URL path (relative to /api/v1)
  summary    one-line human description
  params     list of {name, in, type, required, description} (query/path/body)
  body       dict describing the JSON body schema (optional)
  destructive bool
  tag        grouping tag
"""

OPERATIONS = [
    # --- Meta / health ---
    {"method": "GET", "path": "/meta", "summary": "Operation catalog (this list).",
     "tag": "meta", "destructive": False},
    {"method": "GET", "path": "/health", "summary": "Database liveness probe.",
     "tag": "meta", "destructive": False},
    {"method": "GET", "path": "/openapi.json", "summary": "OpenAPI 3.0.3 spec (JSON).",
     "tag": "meta", "destructive": False},
    {"method": "GET", "path": "/openapi.yaml", "summary": "OpenAPI 3.0.3 spec (YAML).",
     "tag": "meta", "destructive": False},

    # --- Settings / brand / navigation ---
    {"method": "GET", "path": "/settings", "summary": "Read all site settings.",
     "tag": "settings", "destructive": False},
    {"method": "PATCH", "path": "/settings", "summary": "Merge site settings (unknown keys are rejected).",
     "tag": "settings", "destructive": False, "body": {"type": "object"}},
    {"method": "GET", "path": "/brand", "summary": "Read brand settings.",
     "tag": "settings", "destructive": False},
    {"method": "PATCH", "path": "/brand", "summary": "Update brand settings.",
     "tag": "settings", "destructive": False, "body": {"type": "object"}},
    {"method": "GET", "path": "/navigation", "summary": "List navigation items.",
     "tag": "navigation", "destructive": False},
    {"method": "POST", "path": "/navigation", "summary": "Create a navigation item.",
     "tag": "navigation", "destructive": False, "body": {"type": "object"}},
    {"method": "PATCH", "path": "/navigation/{id}", "summary": "Update a navigation item.",
     "tag": "navigation", "destructive": False, "body": {"type": "object"}},
    {"method": "DELETE", "path": "/navigation/{id}", "summary": "Delete a navigation item.",
     "tag": "navigation", "destructive": True},
    {"method": "POST", "path": "/navigation/reorder", "summary": "Reorder navigation items.",
     "tag": "navigation", "destructive": False, "body": {"type": "object"}},

    # --- CMS pages ---
    {"method": "GET", "path": "/pages", "summary": "List CMS page keys.",
     "tag": "pages", "destructive": False},
    {"method": "GET", "path": "/pages/{page}", "summary": "Read a CMS page (sections).",
     "tag": "pages", "destructive": False},
    {"method": "PATCH", "path": "/pages/{page}", "summary": "Update page sections.",
     "tag": "pages", "destructive": False, "body": {"type": "object"}},
    {"method": "POST", "path": "/pages/{page}/reorder", "summary": "Reorder page sections.",
     "tag": "pages", "destructive": False, "body": {"type": "object"}},
    {"method": "GET", "path": "/pages/{page}/versions", "summary": "List content versions for a page.",
     "tag": "pages", "destructive": False},
    {"method": "POST", "path": "/pages/{page}/revert/{version}", "summary": "Revert a page to a version.",
     "tag": "pages", "destructive": True},
    {"method": "GET", "path": "/dynamic-pages", "summary": "List dynamic pages.",
     "tag": "pages", "destructive": False},
    {"method": "POST", "path": "/dynamic-pages", "summary": "Create a dynamic page.",
     "tag": "pages", "destructive": False, "body": {"type": "object"}},
    {"method": "GET", "path": "/dynamic-pages/{slug}", "summary": "Read a dynamic page.",
     "tag": "pages", "destructive": False},
    {"method": "PATCH", "path": "/dynamic-pages/{slug}", "summary": "Update a dynamic page.",
     "tag": "pages", "destructive": False, "body": {"type": "object"}},
    {"method": "DELETE", "path": "/dynamic-pages/{slug}", "summary": "Delete a dynamic page.",
     "tag": "pages", "destructive": True},
    {"method": "POST", "path": "/dynamic-pages/{slug}/section", "summary": "Add/edit a page section.",
     "tag": "pages", "destructive": False, "body": {"type": "object"}},

    # --- Content (blog, testimonials, listening) ---
    {"method": "GET", "path": "/blog", "summary": "List blog posts (filter by status).",
     "tag": "content", "destructive": False},
    {"method": "POST", "path": "/blog", "summary": "Create a blog post.",
     "tag": "content", "destructive": False, "body": {"type": "object"}},
    {"method": "GET", "path": "/blog/{id}", "summary": "Read a blog post.",
     "tag": "content", "destructive": False},
    {"method": "PATCH", "path": "/blog/{id}", "summary": "Update a blog post.",
     "tag": "content", "destructive": False, "body": {"type": "object"}},
    {"method": "DELETE", "path": "/blog/{id}", "summary": "Delete a blog post.",
     "tag": "content", "destructive": True},
    {"method": "GET", "path": "/blog/{id}/versions", "summary": "List content versions for a blog post.",
     "tag": "content", "destructive": False},
    {"method": "POST", "path": "/blog/{id}/revert/{version}", "summary": "Revert a blog post to a version.",
     "tag": "content", "destructive": True},
    {"method": "GET", "path": "/testimonials", "summary": "List testimonials.",
     "tag": "content", "destructive": False},
    {"method": "PATCH", "path": "/testimonials/{id}", "summary": "Update testimonial status (approval blocked until author email verified).",
     "tag": "content", "destructive": False, "body": {"type": "object"}},
    {"method": "DELETE", "path": "/testimonials/{id}", "summary": "Delete a testimonial.",
     "tag": "content", "destructive": True},
    {"method": "GET", "path": "/listening", "summary": "List listening programs.",
     "tag": "content", "destructive": False},
    {"method": "POST", "path": "/listening", "summary": "Create a listening program.",
     "tag": "content", "destructive": False, "body": {"type": "object"}},
    {"method": "PATCH", "path": "/listening/{id}", "summary": "Update/toggle a listening program.",
     "tag": "content", "destructive": False, "body": {"type": "object"}},
    {"method": "DELETE", "path": "/listening/{id}", "summary": "Delete a listening program.",
     "tag": "content", "destructive": True},

    # --- Commerce ---
    {"method": "GET", "path": "/products", "summary": "List products.",
     "tag": "commerce", "destructive": False},
    {"method": "POST", "path": "/products", "summary": "Create a product.",
     "tag": "commerce", "destructive": False, "body": {"type": "object"}},
    {"method": "GET", "path": "/products/{id}", "summary": "Read a product.",
     "tag": "commerce", "destructive": False},
    {"method": "PATCH", "path": "/products/{id}", "summary": "Update a product.",
     "tag": "commerce", "destructive": False, "body": {"type": "object"}},
    {"method": "DELETE", "path": "/products/{id}", "summary": "Delete a product.",
     "tag": "commerce", "destructive": True},
    {"method": "GET", "path": "/orders", "summary": "List orders (filter by status).",
     "tag": "commerce", "destructive": False},
    {"method": "GET", "path": "/orders/{id}", "summary": "Read an order.",
     "tag": "commerce", "destructive": False},
    {"method": "PATCH", "path": "/orders/{id}", "summary": "Update order status.",
     "tag": "commerce", "destructive": False, "body": {"type": "object"}},
    {"method": "DELETE", "path": "/orders/{id}", "summary": "Delete an order.",
     "tag": "commerce", "destructive": True},
    {"method": "GET", "path": "/redemption-codes", "summary": "List redemption codes (filter by product).",
     "tag": "commerce", "destructive": False},
    {"method": "POST", "path": "/redemption-codes", "summary": "Generate redemption codes for a product.",
     "tag": "commerce", "destructive": False, "body": {"type": "object"}},
    {"method": "GET", "path": "/redemption-codes/stats", "summary": "Redemption code statistics.",
     "tag": "commerce", "destructive": False},

    # --- Audience ---
    {"method": "GET", "path": "/feedback", "summary": "List feedback (filter by status).",
     "tag": "audience", "destructive": False},
    {"method": "PATCH", "path": "/feedback/{id}", "summary": "Update feedback status/note.",
     "tag": "audience", "destructive": False, "body": {"type": "object"}},
    {"method": "DELETE", "path": "/feedback/{id}", "summary": "Delete feedback.",
     "tag": "audience", "destructive": True},
    {"method": "GET", "path": "/waitlist", "summary": "List waitlist entries.",
     "tag": "audience", "destructive": False},
    {"method": "DELETE", "path": "/waitlist/{id}", "summary": "Delete a waitlist entry.",
     "tag": "audience", "destructive": True},
    {"method": "GET", "path": "/bookings", "summary": "List bookings (filter by status).",
     "tag": "audience", "destructive": False},
    {"method": "PATCH", "path": "/bookings/{id}", "summary": "Update booking status.",
     "tag": "audience", "destructive": False, "body": {"type": "object"}},
    {"method": "GET", "path": "/contacts", "summary": "List contact messages.",
     "tag": "audience", "destructive": False},
    {"method": "GET", "path": "/journey", "summary": "List journey subscribers.",
     "tag": "audience", "destructive": False},
    {"method": "DELETE", "path": "/journey/{id}", "summary": "Delete a journey subscriber.",
     "tag": "audience", "destructive": True},

    # --- Users ---
    {"method": "GET", "path": "/users", "summary": "List users (filter by role/status/search).",
     "tag": "users", "destructive": False},
    {"method": "POST", "path": "/users", "summary": "Create a user (with role/status/invite).",
     "tag": "users", "destructive": False, "body": {"type": "object"}},
    {"method": "GET", "path": "/users/{id}", "summary": "Read a user.",
     "tag": "users", "destructive": False},
    {"method": "PATCH", "path": "/users/{id}", "summary": "Update a user.",
     "tag": "users", "destructive": False, "body": {"type": "object"}},
    {"method": "DELETE", "path": "/users/{id}", "summary": "Delete a user.",
     "tag": "users", "destructive": True},
    {"method": "PATCH", "path": "/users/{id}/role", "summary": "Change user role (last-superadmin guard).",
     "tag": "users", "destructive": False, "body": {"type": "object"}},
    {"method": "PATCH", "path": "/users/{id}/status", "summary": "Set user status (last-superadmin guard).",
     "tag": "users", "destructive": False, "body": {"type": "object"}},
    {"method": "POST", "path": "/users/{id}/invite", "summary": "Re-send invitation / password reset link.",
     "tag": "users", "destructive": False},
    {"method": "POST", "path": "/users/{id}/verify", "summary": "Send member email-verification link.",
     "tag": "users", "destructive": False},
    {"method": "POST", "path": "/users/{id}/password", "summary": "Admin sets a user's password.",
     "tag": "users", "destructive": False, "body": {"type": "object"}},
    {"method": "GET", "path": "/audit", "summary": "Read audit log (filterable).",
     "tag": "users", "destructive": False},
    {"method": "GET", "path": "/emails", "summary": "List recent outbound email log entries.",
     "tag": "users", "destructive": False},
    {"method": "GET", "path": "/webhooks", "summary": "Read outbound webhook configuration.",
     "tag": "meta", "destructive": False},
    {"method": "POST", "path": "/webhooks/test", "summary": "Send a test webhook to the configured URL.",
     "tag": "meta", "destructive": False, "body": {"type": "object"}},

    # --- Media ---
    {"method": "GET", "path": "/files", "summary": "List media files.",
     "tag": "media", "destructive": False},
    {"method": "POST", "path": "/files", "summary": "Upload a file (multipart or base64).",
     "tag": "media", "destructive": False, "body": {"type": "object"}},
    {"method": "DELETE", "path": "/files/{id}", "summary": "Delete a media file.",
     "tag": "media", "destructive": True},
    {"method": "GET", "path": "/analytics", "summary": "Google Analytics 4 report (dimensions/metrics over a date range).",
     "tag": "meta", "destructive": False},
    {"method": "GET", "path": "/drive", "summary": "Browse Google Drive folder.",
     "tag": "media", "destructive": False},
    {"method": "POST", "path": "/drive/import", "summary": "Import files from Drive.",
     "tag": "media", "destructive": False, "body": {"type": "object"}},
    {"method": "POST", "path": "/drive/link", "summary": "Link a Drive folder.",
     "tag": "media", "destructive": False, "body": {"type": "object"}},
    {"method": "POST", "path": "/drive/purge", "summary": "Clear the disk cache for a Drive file (or all).",
     "tag": "media", "destructive": True, "body": {"type": "object"}},
    {"method": "POST", "path": "/photos/session", "summary": "Start a Google Photos session.",
     "tag": "media", "destructive": False},
    {"method": "POST", "path": "/photos/cancel", "summary": "Cancel a Google Photos session.",
     "tag": "media", "destructive": False},
    {"method": "POST", "path": "/photos/import", "summary": "Import photos from Google Photos.",
     "tag": "media", "destructive": False, "body": {"type": "object"}},

    # --- Export / import ---
    {"method": "GET", "path": "/export", "summary": "JSON dump of all data.",
     "tag": "backup", "destructive": False},
    {"method": "GET", "path": "/export/{resource}.csv", "summary": "CSV export for a resource.",
     "tag": "backup", "destructive": False},
    {"method": "POST", "path": "/import", "summary": "Restore from an export payload (requires confirm=RESTORE; supports dry_run=1).",
     "tag": "backup", "destructive": True, "body": {"type": "object"}},

    # --- Games ---
    {"method": "GET", "path": "/game-scores", "summary": "List game scores.",
     "tag": "games", "destructive": False},
    {"method": "POST", "path": "/games/sudoku/score", "summary": "Submit a sudoku solution.",
     "tag": "games", "destructive": False, "body": {"type": "object"}},
    {"method": "POST", "path": "/redeem", "summary": "Redeem a redemption code.",
     "tag": "games", "destructive": False, "body": {"type": "object"}},
]

EXCLUDED_ADMIN_ROUTES = {
    # Admin routes that are intentionally NOT exposed via the API:
    # (none currently — all 66 admin capabilities are covered)
}

TAGS = [
    {"name": "meta", "description": "Health and discovery"},
    {"name": "settings", "description": "Site settings and brand"},
    {"name": "navigation", "description": "Navigation menu"},
    {"name": "pages", "description": "CMS pages (static + dynamic)"},
    {"name": "content", "description": "Blog, testimonials, listening"},
    {"name": "commerce", "description": "Products, orders, redemption codes"},
    {"name": "audience", "description": "Feedback, waitlist, bookings, contacts, journey"},
    {"name": "users", "description": "User accounts and audit log"},
    {"name": "media", "description": "Files, Drive, Photos"},
    {"name": "backup", "description": "Export, import, restore"},
    {"name": "games", "description": "Games and redemption"},
]
