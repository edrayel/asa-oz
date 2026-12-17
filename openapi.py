"""OpenAPI 3.1 spec generator.

Derives the spec from api_catalog.OPERATIONS so the catalog stays the single
source of truth. Endpoint metadata (params, body, responses) is enriched here.
"""

import json

import api_catalog

_TITLE = "Asa-OZ™ Management API"
_VERSION = "1.0.0"
_DESCRIPTION = (
    "JSON REST API for managing the Asa-OZ™ site. All endpoints require a "
    "Bearer token from ASAOZ_API_KEY. Mutations are audited."
)


def _schema_for_type(t):
    mapping = {"string": {"type": "string"}, "integer": {"type": "integer"},
               "boolean": {"type": "boolean"}, "object": {"type": "object"},
               "array": {"type": "array"}}
    return mapping.get(t, {"type": "string"})


def generate_spec():
    paths = {}
    for op in api_catalog.OPERATIONS:
        path = op["path"]
        method = op["method"].lower()
        entry = {
            "summary": op.get("summary", ""),
            "tags": [op.get("tag", "default")],
            "responses": {
                "200": {"description": "Success"},
                "400": {"description": "Bad request"},
                "401": {"description": "Unauthorized"},
                "404": {"description": "Not found"},
                "503": {"description": "API disabled"},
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
        # query params (standard pagination)
        if method == "get" and "{" not in path:
            params.append({"name": "limit", "in": "query", "required": False,
                           "schema": {"type": "integer", "default": 50}})
            params.append({"name": "offset", "in": "query", "required": False,
                           "schema": {"type": "integer", "default": 0}})
        if params:
            entry["parameters"] = params
        # body
        if op.get("body"):
            entry["requestBody"] = {
                "required": True,
                "content": {"application/json": {"schema": op["body"]}},
            }
        if path not in paths:
            paths[path] = {}
        paths[path][method] = entry

    spec = {
        "openapi": "3.1.0",
        "info": {"title": _TITLE, "version": _VERSION, "description": _DESCRIPTION},
        "servers": [{"url": "/api/v1"}],
        "components": {
            "securitySchemes": {
                "bearerAuth": {"type": "http", "scheme": "bearer"},
            },
        },
        "security": [{"bearerAuth": []}],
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
