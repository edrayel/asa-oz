# API + MCP for complete site management

## Goal

Give an AI agent full control of the Asa-OZ™ site through a documented JSON API (`/api/v1`) and a stdio MCP server that wraps it. Scope = the entire admin surface (content, users, orders, media, settings, restore). Public/member self-service flows (cart, signup, blog submit) are out of scope.

## Decisions (confirmed)

- Auth: single global env key `ASAOZ_API_KEY` (fail-closed: unset => API disabled, 503). The key acts as superadmin.
- Delivery: Flask REST blueprint (`api.py`) + Python stdio MCP server (`mcp/asaoz_mcp/`) wrapping the REST endpoints.
- Coverage: every admin capability including restore/import, deletes, password set; all mutations audited.
- No token table, no per-agent identity, no scoped tokens, no CORS, no rate limiting.

## Maintainability additions (a) fully + (b) partially

(a) Developer/agent-facing:
- `openapi.py` — OpenAPI 3.1 spec generated from `api_catalog.py`, served at `/api/v1/openapi.json` and `/api/v1/openapi.yaml`.
- Request IDs: middleware assigns `X-Request-Id`, echoes in response, includes in audit rows and structured logs.
- Structured logging: JSON log lines with request_id, method, path, status, duration, actor.
- Idempotency keys: `Idempotency-Key` header on POST/PATCH/DELETE; 24h cache; replay returns cached response.
- Backward-compat policy: `/api/v1` stable; additive only; breaking changes need `/api/v2`; deprecation via `Sunset` header + `deprecated` list in meta; 90-day window.

(b) Operational:
- Content versioning: `page_section_versions` and `blog_post_versions` tables; save creates version row; `GET .../versions` and `POST .../revert/<version>` endpoints.
- Dry-run: `?dry_run=1` on `POST /import` validates without applying.
- Deferred: scheduled/automated tasks (out of scope; use external scheduler).

## Auth and security

- Header `Authorization: Bearer <ASAOZ_API_KEY>`. Compare with `hmac.compare_digest`.
- Unset key => every endpoint returns 503 `{"error":"API disabled"}`.
- Bad/missing => 401 `{"error":"unauthorized"}`.
- Never log the key or Authorization header.
- No CSRF, no cookies for API.
- Audit: every mutating request writes `db.log_action(None, "api", f"api.{verb}.{resource}", target, detail)`.
- Errors: `{"error": "...", "fields": {...}}` with 400/401/403/404/409/422/503.
- Pagination: `?limit` (default 50, max 200) and `?offset`. Filters mirror admin UI.
- Payload keys match HTML form field names.

## Implementation approach

Core infrastructure first, then endpoints resource-by-resource, then services extraction, then MCP server, then tests.

Key files:
- `api_catalog.py` — operation catalog (single source of truth)
- `openapi.py` — spec generator
- `api.py` — blueprint with auth + all endpoints
- `services.py` — shared write logic
- `versioning.py` — content versioning
- `mcp/asaoz_mcp/server.py` — MCP server
- `tests/test_api.py`, `tests/test_api_parity.py`
