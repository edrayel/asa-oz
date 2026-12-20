"""OpenAPI 3.0.3 spec generator.

Derives the spec from api_catalog.OPERATIONS so the catalog stays the single
source of truth. Endpoint metadata (params, body, responses) is enriched here.

The spec is generated for API clients that import it directly (Zapier, the
MCP wrapper), so it carries an absolute server URL, a stable ``operationId``
per operation, named schemas and both supported auth schemes.
"""

import json
import os

import api_catalog

_TITLE = "Asa-OZ™ Management API"
_VERSION = "1.0.0"
_DESCRIPTION = (
    "JSON REST API for managing the Asa-OZ™ site. All endpoints require a "
    "Bearer token (or the X-API-Key header) from ASAOZ_API_KEY. Mutations are "
    "audited."
)

_DEFAULT_BASE = "https://asa-oz.com"


def _server_url():
    """Absolute server URL (Zapier requires one; a relative URL is unusable)."""
    base = (os.environ.get("APP_URL") or _DEFAULT_BASE).rstrip("/")
    return base + "/api/v1"


def _schema_for_type(t):
    mapping = {"string": {"type": "string"}, "integer": {"type": "integer"},
               "boolean": {"type": "boolean"}, "object": {"type": "object"},
               "array": {"type": "array"}}
    return mapping.get(t, {"type": "string"})


def _operation_id(method, path):
    """Deterministic, unique operationId from method + path.

    e.g. ``PATCH /settings`` -> ``patch_settings``,
    ``POST /pages/{page}/revert/{version}`` -> ``post_pages_page_revert_version``.
    """
    parts = [method.lower()]
    for segment in path.strip("/").split("/"):
        if segment.startswith("{") and segment.endswith("}"):
            parts.append(segment[1:-1])
        else:
            parts.append(segment.replace("-", "_"))
    return "_".join(p for p in parts if p)


def _body_schema(body):
    """Named schema for a request body; generic objects get a shared $ref."""
    if body == {"type": "object"}:
        return {"$ref": "#/components/schemas/JsonObject"}
    return body


def generate_spec():
    paths = {}
    for op in api_catalog.OPERATIONS:
        path = op["path"]
        method = op["method"].lower()
        entry = {
            "summary": op.get("summary", ""),
            "operationId": _operation_id(op["method"], path),
            "tags": [op.get("tag", "default")],
            "responses": {
                "200": {"description": "Success",
                        "content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/JsonObject"}}}},
                "400": {"description": "Bad request",
                        "content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/Error"}}}},
                "401": {"description": "Unauthorized",
                        "content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/Error"}}}},
                "404": {"description": "Not found",
                        "content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/Error"}}}},
                "429": {"description": "Rate limited",
                        "content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/Error"}}}},
                "503": {"description": "API disabled",
                        "content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/Error"}}}},
            },
        }
        if op.get("destructive"):
            entry["x-destructive"] = True
        # parameters
        params = []
        # path params
        for segment in path.split("/"):
            if segment.startswith("{") and segment.endswith("}"):
                name = segment[1:-1]
                params.append({"name": name, "in": "path", "required": True,
                               "schema": {"type": "string"}})
        # query params (standard pagination + polling)
        if method == "get" and "{" not in path:
            params.extend([
                {"name": "limit", "in": "query", "required": False,
                 "schema": {"type": "integer", "default": 50, "maximum": 200}},
                {"name": "offset", "in": "query", "required": False,
                 "schema": {"type": "integer", "default": 0}},
                {"name": "since_id", "in": "query", "required": False,
                 "description": "Only rows with id greater than this (polling).",
                 "schema": {"type": "integer"}},
                {"name": "sort", "in": "query", "required": False,
                 "description": "Sort by id; omit for the endpoint's default order.",
                 "schema": {"type": "string", "enum": ["asc", "desc"]}},
            ])
        # destructive operations require an explicit confirmation header
        if (op.get("destructive") or method == "delete"
                or path.endswith("/import") or "/revert/" in path):
            params.append({
                "name": "X-Confirm", "in": "header", "required": True,
                "description": "Must be 'true' for destructive operations.",
                "schema": {"type": "string", "enum": ["true"]},
            })
        # explicit params declared in the catalog
        for p in op.get("params", []):
            params.append({
                "name": p["name"],
                "in": p.get("in", "query"),
                "required": bool(p.get("required", False)),
                "description": p.get("description", ""),
                "schema": _schema_for_type(p.get("type", "string")),
            })
        if params:
            entry["parameters"] = params
        # body
        if op.get("body"):
            entry["requestBody"] = {
                "required": True,
                "content": {"application/json": {"schema": _body_schema(op["body"])}},
            }
        if path not in paths:
            paths[path] = {}
        paths[path][method] = entry

    spec = {
        "openapi": "3.0.3",
        "info": {"title": _TITLE, "version": _VERSION, "description": _DESCRIPTION},
        "servers": [{"url": _server_url()}],
        "components": {
            "securitySchemes": {
                "bearerAuth": {"type": "http", "scheme": "bearer"},
                "apiKeyHeader": {"type": "apiKey", "in": "header", "name": "X-API-Key"},
            },
            "schemas": {
                "JsonObject": {
                    "type": "object",
                    "additionalProperties": True,
                    "description": "Arbitrary JSON object; see the endpoint summary.",
                },
                "Error": {
                    "type": "object",
                    "properties": {"error": {"type": "string"}},
                    "required": ["error"],
                },
            },
        },
        "security": [{"bearerAuth": []}, {"apiKeyHeader": []}],
        "paths": paths,
        "tags": api_catalog.TAGS,
    }
    return spec


def generate_spec_yaml():
    try:
        import yaml
        return yaml.dump(generate_spec(), sort_keys=False, allow_unicode=True)
    except ImportError:
        # fallback: simple JSON-as-YAML-ish (not ideal but works)
        return json.dumps(generate_spec(), indent=2, ensure_ascii=False)
