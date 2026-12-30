"""JSON REST API for site management (/api/v1).

Auth: Bearer token from ASAOZ_API_KEY env var (single global key, superadmin).
No session, no CSRF. Every mutating request is audited via db.log_action.

Request IDs, idempotency keys, and structured logging are handled here.
"""

import hashlib
import hmac
import json
import logging
import os
import time
import uuid

from flask import Blueprint, g, jsonify, request

import db
import webhooks

def _api_key():
    return os.environ.get("ASAOZ_API_KEY", "").strip()
API_PREFIX = "/api/v1"

api = Blueprint("api", __name__, url_prefix=API_PREFIX)

_log = logging.getLogger("asa-oz.api")

# ---------- Idempotency cache (in-memory, 24h TTL) ----------
_IDEMPOTENCY_CACHE = {}  # key -> (timestamp, status_code, body)
_IDEMPOTENCY_TTL = 24 * 3600


def _prune_idempotency():
    now = time.time()
    expired = [k for k, (ts, _, _) in _IDEMPOTENCY_CACHE.items() if now - ts > _IDEMPOTENCY_TTL]
    for k in expired:
        del _IDEMPOTENCY_CACHE[k]


# ---------- Auth ----------
def require_api_key(f):
    from functools import wraps

    @wraps(f)
    def wrapper(*args, **kwargs):
        key = _api_key()
        if not key:
            return jsonify({"error": "API disabled"}), 503
        auth = request.headers.get("Authorization", "")
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not token:
            token = (request.headers.get("X-API-Key") or "").strip()
        if not token or not hmac.compare_digest(token, key):
            return jsonify({"error": "unauthorized"}), 401
        replay = _idempotency_check()
        if replay is not None:
            return replay
        return f(*args, **kwargs)

    return wrapper


# ---------- Confirmation gate for destructive operations ----------
def _needs_confirmation():
    if request.method == "DELETE":
        return True
    path = request.path
    return (path.endswith("/import") or path.endswith("/drive/purge")
            or "/revert/" in path)


@api.before_request
def _require_confirmation():
    """Destructive calls must opt in with ``X-Confirm: true``.

    The API key already grants full access, so this is not an authorisation
    boundary; it stops an automation from deleting or restoring by accident.
    """
    if not _needs_confirmation():
        return None
    if (request.headers.get("X-Confirm") or "").strip().lower() != "true":
        return jsonify({"error": "confirmation required: send X-Confirm: true"}), 428
    return None


# ---------- Request ID middleware ----------
@api.before_request
def _assign_request_id():
    rid = request.headers.get("X-Request-Id") or str(uuid.uuid4())
    g.request_id = rid
    g.request_start = time.time()


@api.after_request
def _store_idempotent_response(response):
    if getattr(g, "_idempotency_cache_key", None):
        if response.is_json and 200 <= response.status_code < 300:
            body = response.get_json(silent=True)
            if body is not None:
                _idempotency_store(response.status_code, body)
    return response


@api.after_request
def _add_request_id(response):
    rid = getattr(g, "request_id", None)
    if rid:
        response.headers["X-Request-Id"] = rid
    # structured log
    duration_ms = int((time.time() - getattr(g, "request_start", time.time())) * 1000)
    _log.info(json.dumps({
        "request_id": rid,
        "method": request.method,
        "path": request.path,
        "status": response.status_code,
        "duration_ms": duration_ms,
        "actor": "api",
    }))
    return response


# ---------- Helpers ----------
def _json_body():
    if request.is_json:
        return request.get_json(silent=True) or {}
    # fall back to form data
    return request.form.to_dict() if request.form else {}


def _paginate(query_fn, *args, **kwargs):
    """Wrap a list-returning db function with limit/offset pagination.

    Supports Zapier-friendly polling params:
      - since_id / after_id: only rows with id greater than value
      - sort: asc or desc by id when rows have an id (no sort unless requested)
    """
    limit = min(int(request.args.get("limit", 50)), 200)
    offset = max(int(request.args.get("offset", 0)), 0)
    items = list(query_fn(*args, **kwargs))

    # since_id / after_id filter (polling)
    since_raw = request.args.get("since_id")
    if since_raw is None:
        since_raw = request.args.get("after_id")
    if since_raw is not None and str(since_raw).strip() != "":
        try:
            since_id = int(since_raw)
            filtered = []
            for r in items:
                rid = r.get("id") if isinstance(r, dict) else r["id"]
                try:
                    rid = int(rid)
                except Exception:
                    continue
                if rid > since_id:
                    filtered.append(r)
            items = filtered
        except (TypeError, ValueError):
            pass

    # sort (for id-bearing rows) only when explicitly requested.
    sort = (request.args.get("sort") or "").lower()
    if items and sort in ("asc", "desc"):
        first = items[0]
        has_id = (isinstance(first, dict) and "id" in first) or (not isinstance(first, dict) and "id" in first.keys())
        if has_id:
            def _id_val(row):
                v = (row.get("id") if isinstance(row, dict) else row["id"])
                try:
                    return (0, int(v))
                except (TypeError, ValueError):
                    return (1, str(v or ""))
            items.sort(key=_id_val, reverse=(sort == "desc"))

    total = len(items)
    page = items[offset:offset + limit]
    return jsonify({"items": page, "total": total, "limit": limit, "offset": offset})


def _err(msg, code=400, fields=None):
    body = {"error": msg}
    if fields:
        body["fields"] = fields
    return jsonify(body), code


def _audit(action, target="", detail=None):
    try:
        db.log_action(None, "api", action, target or "", json.dumps(detail or {}))
    except Exception:
        pass


def _idempotency_check():
    """Returns (cached_response_tuple or None). Handles replay."""
    key = request.headers.get("Idempotency-Key")
    if not key or request.method == "GET":
        return None
    _prune_idempotency()
    raw = "|".join((key, request.method, request.full_path))
    cache_key = hashlib.sha256(raw.encode()).hexdigest()
    if cache_key in _IDEMPOTENCY_CACHE:
        ts, status, body = _IDEMPOTENCY_CACHE[cache_key]
        resp = jsonify(body)
        resp.status_code = status
        resp.headers["X-Idempotent-Replay"] = "true"
        return resp
    g._idempotency_cache_key = cache_key
    return None


def _idempotency_store(status, body):
    cache_key = getattr(g, "_idempotency_cache_key", None)
    if cache_key:
        _prune_idempotency()
        _IDEMPOTENCY_CACHE[cache_key] = (time.time(), status, body)


# ---------- Error handlers ----------
@api.errorhandler(404)
def _404(e):
    return _err("not found", 404)


@api.errorhandler(405)
def _405(e):
    return _err("method not allowed", 405)


@api.errorhandler(500)
def _500(e):
    _log.exception("api error")
    return _err("internal error", 500)


# ---------- Meta / health / openapi ----------
@api.route("/meta", methods=["GET"])
@require_api_key
def meta():
    from api_catalog import OPERATIONS, EXCLUDED_ADMIN_ROUTES, TAGS
    return jsonify({"operations": OPERATIONS, "excluded": list(EXCLUDED_ADMIN_ROUTES),
                    "tags": TAGS, "version": "1"})


@api.route("/health", methods=["GET"])
@require_api_key
def health():
    try:
        conn = db.get_conn()
        conn.execute("SELECT 1")
        conn.close()
        return jsonify({"status": "ok", "db": "ok"})
    except Exception as e:
        return jsonify({"status": "error", "error": str(e)}), 500


@api.route("/openapi.json", methods=["GET"])
@require_api_key
def openapi_json():
    from openapi import generate_spec
    return jsonify(generate_spec())


@api.route("/openapi.yaml", methods=["GET"])
@require_api_key
def openapi_yaml():
    from openapi import generate_spec_yaml
    from flask import Response
    return Response(generate_spec_yaml(), mimetype="text/yaml")
# ---------- Settings / brand ----------
@api.route("/settings", methods=["GET"])
@require_api_key
def _public_settings():
    """Settings for API responses: the webhook signing key is write-only."""
    settings = db.get_settings()
    secret = settings.pop("webhook_secret", "")
    settings["webhook_secret_set"] = bool(secret)
    return settings


@api.route("/settings", methods=["PATCH"])
@require_api_key
def patch_settings():
    data = _json_body()
    if not isinstance(data, dict):
        return _err("body must be an object", 400)
    # Merge-only: update provided keys, never delete unrelated settings.
    # (Pruning on partial PATCH would wipe the site configuration.)
    # Unknown keys are rejected rather than stored: the admin settings page
    # prunes anything outside DEFAULT_SETTINGS, so a typo would otherwise
    # create a setting that silently vanishes on the next admin save.
    valid = set(db.DEFAULT_SETTINGS)
    unknown = sorted(k for k in data if k not in valid)
    if unknown:
        return _err("unknown setting keys: %s" % ", ".join(unknown), 400,
                    fields={"unknown_keys": unknown})
    db.set_settings(data)
    _audit("api.patch.settings", "settings", data)
    return jsonify({"ok": True, "settings": _public_settings()})


@api.route("/brand", methods=["GET"])
@require_api_key
def get_brand():
    return jsonify(db.get_settings().get("brand", {}))


@api.route("/brand", methods=["PATCH"])
@require_api_key
def patch_brand():
    data = _json_body()
    settings = db.get_settings()
    brand = settings.get("brand", {})
    if isinstance(brand, str):
        try:
            brand = json.loads(brand)
        except Exception:
            brand = {}
    brand.update(data if isinstance(data, dict) else {})
    db.set_setting("brand", json.dumps(brand))
    _audit("api.patch.brand", "brand", data)
    return jsonify({"ok": True, "brand": brand})


# ---------- Navigation ----------
@api.route("/navigation", methods=["GET"])
@require_api_key
def list_navigation():
    return _paginate(lambda: db.list_navigation(active_only=False))


@api.route("/navigation", methods=["POST"])
@require_api_key
def create_navigation():
    data = _json_body()
    item_id = db.save_navigation_item(
        data.get("id"), data.get("label", ""), data.get("url", ""),
        data.get("position", 0), data.get("active", True))
    _audit("api.post.navigation", str(item_id), data)
    return jsonify({"ok": True, "id": item_id}), 201


@api.route("/navigation/<int:item_id>", methods=["PATCH"])
@require_api_key
def update_navigation(item_id):
    data = _json_body()
    db.save_navigation_item(
        item_id, data.get("label", ""), data.get("url", ""),
        data.get("position", 0), data.get("active", True))
    _audit("api.patch.navigation", str(item_id), data)
    return jsonify({"ok": True})


@api.route("/navigation/<int:item_id>", methods=["DELETE"])
@require_api_key
def delete_navigation(item_id):
    db.delete_navigation_item(item_id)
    _audit("api.delete.navigation", str(item_id))
    return jsonify({"ok": True})


@api.route("/navigation/reorder", methods=["POST"])
@require_api_key
def reorder_navigation():
    data = _json_body()
    db.reorder_navigation(data.get("ids", []))
    _audit("api.post.navigation.reorder", "navigation", data)
    return jsonify({"ok": True})


# ---------- Pages (CMS) ----------
@api.route("/pages", methods=["GET"])
@require_api_key
def list_pages():
    from cms import PAGES
    return jsonify({"items": list(PAGES.keys())})


@api.route("/pages/<page>", methods=["GET"])
@require_api_key
def get_page(page):
    sections = db.get_page_sections(page)
    return jsonify({"page": page, "sections": sections})


@api.route("/pages/<page>", methods=["PATCH"])
@require_api_key
def patch_page(page):
    data = _json_body()
    # data: {section_key: content, ...}. Accept both the bare content and the
    # full section object {"active": bool, "content": {...}} that GET /pages
    # returns, so a client can round-trip a section without nesting it.
    existing = db.get_page_sections(page)
    for key, val in data.items():
        active = True
        if isinstance(val, dict) and "content" in val and "active" in val:
            active = bool(val.get("active", True))
            val = val["content"]
        # A client may send the serialized object as a string. Parse it, and
        # reject anything that is not an object so one bad section cannot
        # break every page (cms.resolve assumes a dict).
        if isinstance(val, str):
            stripped = val.strip()
            if stripped.startswith("{"):
                try:
                    val = json.loads(stripped)
                except (TypeError, ValueError):
                    pass
        if not isinstance(val, dict):
            return _err("section %s content must be a JSON object" % key, 400)
        # Merge into the stored section so a partial payload (a single field)
        # does not drop the other fields. A client that wants to clear a field
        # sends an explicit empty value.
        stored = (existing.get(key) or {}).get("content") or {}
        if isinstance(val, dict) and isinstance(stored, dict):
            val = {**stored, **val}
        db.save_page_section(page, key, val, active=active)
        import versioning
        versioning.snapshot_page_section(page, key, val, actor="api",
                                        request_id=getattr(g, "request_id", ""))
    _audit("api.patch.pages", page, data)
    return jsonify({"ok": True})


@api.route("/pages/<page>/reorder", methods=["POST"])
@require_api_key
def reorder_page(page):
    data = _json_body()
    order = data.get("order", [])
    if isinstance(order, list):
        order = ",".join(str(x) for x in order)
    db.set_setting("section_order_%s" % page, order)
    _audit("api.post.pages.reorder", page, data)
    return jsonify({"ok": True})


@api.route("/pages/<page>/versions", methods=["GET"])
@require_api_key
def page_versions(page):
    section = request.args.get("section", "")
    import versioning
    if section:
        return jsonify({"items": versioning.list_page_versions(page, section)})
    # list all sections' versions
    conn = db.get_conn()
    rows = conn.execute(
        "SELECT DISTINCT section FROM page_section_versions WHERE page=?", (page,)
    ).fetchall()
    conn.close()
    result = {}
    for r in rows:
        result[r["section"]] = versioning.list_page_versions(page, r["section"])
    return jsonify({"versions": result})


@api.route("/pages/<page>/revert/<int:version_id>", methods=["POST"])
@require_api_key
def revert_page(page, version_id):
    section = request.args.get("section", "")
    if not section:
        return _err("section query param required", 400)
    import versioning
    content = versioning.revert_page_section(page, section, version_id)
    if content is None:
        return _err("version not found", 404)
    _audit("api.post.pages.revert", page, {"section": section, "version": version_id})
    return jsonify({"ok": True, "content": content})


# ---------- Dynamic pages ----------
@api.route("/dynamic-pages", methods=["GET"])
@require_api_key
def list_dynamic_pages():
    return _paginate(lambda: db.list_dynamic_pages(active_only=False))


@api.route("/dynamic-pages", methods=["POST"])
@require_api_key
def create_dynamic_page():
    data = _json_body()
    db.save_dynamic_page(
        data.get("slug", ""), data.get("title", ""),
        data.get("description", ""), data.get("template", "default"),
        active=data.get("active", True),
    )
    _audit("api.post.dynamic-pages", data.get("slug", ""), data)
    return jsonify({"ok": True}), 201


@api.route("/dynamic-pages/<slug>", methods=["GET"])
@require_api_key
def get_dynamic_page(slug):
    page = db.get_dynamic_page(slug)
    if not page:
        return _err("not found", 404)
    sections = db.get_page_sections(slug)
    return jsonify({"page": dict(page), "sections": sections})


@api.route("/dynamic-pages/<slug>", methods=["PATCH"])
@require_api_key
def update_dynamic_page(slug):
    data = _json_body()
    existing = db.get_dynamic_page(slug)
    if not existing:
        return _err("not found", 404)
    db.save_dynamic_page(
        slug,
        data.get("title", existing["title"]),
        data.get("description", existing["description"]),
        data.get("template", existing["template"]),
        active=data.get("active", bool(existing["active"])),
    )
    if "sections" in data and isinstance(data["sections"], dict):
        for key, val in data["sections"].items():
            db.save_page_section(slug, key, val)
            import versioning
            versioning.snapshot_page_section(slug, key, val, actor="api",
                                            request_id=getattr(g, "request_id", ""))
    _audit("api.patch.dynamic-pages", slug, data)
    return jsonify({"ok": True})


@api.route("/dynamic-pages/<slug>", methods=["DELETE"])
@require_api_key
def delete_dynamic_page(slug):
    db.delete_dynamic_page(slug)
    _audit("api.delete.dynamic-pages", slug)
    return jsonify({"ok": True})


@api.route("/dynamic-pages/<slug>/section", methods=["POST"])
@require_api_key
def save_dynamic_section(slug):
    data = _json_body()
    db.save_page_section(slug, data.get("section", ""), data.get("content", ""))
    import versioning
    versioning.snapshot_page_section(slug, data.get("section", ""), data.get("content", ""),
                                    actor="api", request_id=getattr(g, "request_id", ""))
    _audit("api.post.dynamic-pages.section", slug, data)
    return jsonify({"ok": True})


# ---------- Blog ----------
@api.route("/blog", methods=["GET"])
@require_api_key
def list_blog():
    status = request.args.get("status")
    return _paginate(lambda: db.list_blog_posts(status=status) if status else db.list_blog_posts())


@api.route("/blog", methods=["POST"])
@require_api_key
def create_blog():
    data = _json_body()
    post_id = db.save_blog_post(data, publish=data.get("publish", False))
    import versioning
    versioning.snapshot_blog_post(post_id, data.get("title", ""), data.get("body", ""),
                                 actor="api", request_id=getattr(g, "request_id", ""))
    _audit("api.post.blog", str(post_id), data)
    return jsonify({"ok": True, "id": post_id}), 201


@api.route("/blog/<int:post_id>", methods=["GET"])
@require_api_key
def get_blog(post_id):
    post = db.get_blog_post(post_id=post_id)
    if not post:
        return _err("not found", 404)
    return jsonify(dict(post))


@api.route("/blog/<int:post_id>", methods=["PATCH"])
@require_api_key
def update_blog(post_id):
    data = _json_body()
    existing = db.get_blog_post(post_id=post_id)
    if not existing:
        return _err("not found", 404)
    merged = dict(existing)
    merged.update(data)
    db.save_blog_post(merged, publish=data.get("publish", False))
    import versioning
    versioning.snapshot_blog_post(post_id, merged.get("title", ""), merged.get("body", ""),
                                 actor="api", request_id=getattr(g, "request_id", ""))
    _audit("api.patch.blog", str(post_id), data)
    return jsonify({"ok": True})


@api.route("/blog/<int:post_id>", methods=["DELETE"])
@require_api_key
def delete_blog(post_id):
    db.delete_blog_post(post_id)
    _audit("api.delete.blog", str(post_id))
    return jsonify({"ok": True})


@api.route("/blog/<int:post_id>/versions", methods=["GET"])
@require_api_key
def blog_versions(post_id):
    import versioning
    return jsonify({"items": versioning.list_blog_versions(post_id)})


@api.route("/blog/<int:post_id>/revert/<int:version_id>", methods=["POST"])
@require_api_key
def revert_blog(post_id, version_id):
    import versioning
    result = versioning.revert_blog_post(post_id, version_id)
    if result is None:
        return _err("version not found", 404)
    _audit("api.post.blog.revert", str(post_id), {"version": version_id})
    return jsonify({"ok": True, **result})


# ---------- Testimonials ----------
@api.route("/testimonials", methods=["GET"])
@require_api_key
def list_testimonials():
    status = request.args.get("status")
    user_id = request.args.get("user_id", type=int)
    return _paginate(lambda: db.list_testimonials(status=status, user_id=user_id))


@api.route("/testimonials/<int:tid>", methods=["PATCH"])
@require_api_key
def update_testimonial(tid):
    data = _json_body()
    if "status" in data:
        t = db.get_testimonial(tid)
        if t and data["status"] == "approved":
            # guard: author email must be verified
            if not db.author_email_verified(t.get("user_id")):
                return _err("author email not verified", 409)
        db.set_testimonial_status(tid, data["status"])
    # testimonial content edits are not supported via API; status only
    _audit("api.patch.testimonials", str(tid), data)
    return jsonify({"ok": True})


@api.route("/testimonials/<int:tid>", methods=["DELETE"])
@require_api_key
def delete_testimonial(tid):
    db.delete_testimonial(tid)
    _audit("api.delete.testimonials", str(tid))
    return jsonify({"ok": True})


# ---------- Listening ----------
@api.route("/listening", methods=["GET"])
@require_api_key
def list_listening():
    return _paginate(lambda: db.list_listening_programs(active_only=False))


@api.route("/listening", methods=["POST"])
@require_api_key
def create_listening():
    data = _json_body()
    pid = db.add_listening_program(data.get("title", ""), data.get("description", ""),
                                  data.get("url", ""))
    _audit("api.post.listening", str(pid), data)
    return jsonify({"ok": True, "id": pid}), 201


@api.route("/listening/<int:pid>", methods=["PATCH"])
@require_api_key
def update_listening(pid):
    data = _json_body()
    if "active" in data:
        db.set_listening_program_active(pid, bool(data["active"]))
    _audit("api.patch.listening", str(pid), data)
    return jsonify({"ok": True})


@api.route("/listening/<int:pid>", methods=["DELETE"])
@require_api_key
def delete_listening(pid):
    db.delete_listening_program(pid)
    _audit("api.delete.listening", str(pid))
    return jsonify({"ok": True})


# ---------- Products ----------
@api.route("/products", methods=["GET"])
@require_api_key
def list_products():
    return _paginate(lambda: db.list_products(active_only=False))


@api.route("/products", methods=["POST"])
@require_api_key
def create_product():
    data = _json_body()
    if not isinstance(data, dict):
        return _err("body must be an object", 400)
    if not data.get("id"):
        return _err("id is required", 400)
    try:
        pid = db.save_product(data)
    except ValueError as e:
        return _err(str(e), 400)
    _audit("api.post.products", str(pid), data)
    return jsonify({"ok": True, "id": pid}), 201


@api.route("/products/<string:pid>", methods=["GET"])
@require_api_key
def get_product(pid):
    p = db.get_product(pid)
    if not p:
        return _err("not found", 404)
    return jsonify(dict(p))


@api.route("/products/<string:pid>", methods=["PATCH"])
@require_api_key
def update_product(pid):
    data = _json_body()
    if not isinstance(data, dict):
        return _err("body must be an object", 400)
    existing = db.get_product(pid)
    if not existing:
        return _err("not found", 404)
    merged = dict(existing)
    merged.update(data)
    merged["id"] = pid
    try:
        db.save_product(merged)
    except ValueError as e:
        return _err(str(e), 400)
    _audit("api.patch.products", str(pid), data)
    return jsonify({"ok": True, "product": db.get_product(pid)})


@api.route("/products/<string:pid>", methods=["DELETE"])
@require_api_key
def delete_product(pid):
    db.delete_product(pid)
    _audit("api.delete.products", str(pid))
    return jsonify({"ok": True})


# ---------- Orders ----------
@api.route("/orders", methods=["GET"])
@require_api_key
def list_orders():
    status = request.args.get("status")
    def _q():
        rows = db.list_orders()
        if status:
            rows = [r for r in rows if (r.get("status") if isinstance(r, dict) else r["status"]) == status]
        return rows
    return _paginate(_q)


@api.route("/orders/<int:oid>", methods=["GET"])
@require_api_key
def get_order(oid):
    o = db.get_order(oid)
    if not o:
        return _err("not found", 404)
    return jsonify(dict(o))


@api.route("/orders/<int:oid>", methods=["PATCH"])
@require_api_key
def update_order(oid):
    data = _json_body()
    if "status" in data:
        db.set_order_status(oid, data["status"])
    _audit("api.patch.orders", str(oid), data)
    return jsonify({"ok": True})


@api.route("/orders/<int:oid>", methods=["DELETE"])
@require_api_key
def delete_order(oid):
    conn = db.get_conn()
    conn.execute("DELETE FROM orders WHERE id=?", (oid,))
    conn.commit()
    conn.close()
    _audit("api.delete.orders", str(oid))
    return jsonify({"ok": True})


# ---------- Redemption codes ----------
@api.route("/redemption-codes", methods=["GET"])
@require_api_key
def list_redemption_codes():
    product_id = request.args.get("product_id", type=int)
    def _q():
        rows = db.list_redemption_codes()
        if product_id:
            rows = [r for r in rows if (r.get("product") if isinstance(r, dict) else r["product"]) == product_id]
        return rows
    return _paginate(_q)


@api.route("/redemption-codes", methods=["POST"])
@require_api_key
def generate_redemption_codes():
    data = _json_body()
    codes = db.generate_redemption_codes(
        data.get("product_id"), data.get("count", 1))
    _audit("api.post.redemption-codes", str(data.get("product_id")), data)
    return jsonify({"ok": True, "codes": codes}), 201


@api.route("/redemption-codes/stats", methods=["GET"])
@require_api_key
def redemption_stats():
    return jsonify(db.redemption_code_stats())


# ---------- Feedback ----------
@api.route("/feedback", methods=["GET"])
@require_api_key
def list_feedback():
    status = request.args.get("status")
    def _q():
        rows = db.list_feedback()
        if status:
            rows = [r for r in rows if (r.get("status") if isinstance(r, dict) else r["status"]) == status]
        return rows
    return _paginate(_q)


@api.route("/feedback/<int:fid>", methods=["PATCH"])
@require_api_key
def update_feedback(fid):
    data = _json_body()
    status = data.get("status", None)
    note = data.get("note", None)
    if status is not None:
        db.update_feedback(fid, status, note if note is not None else "")
    _audit("api.patch.feedback", str(fid), data)
    return jsonify({"ok": True})


@api.route("/feedback/<int:fid>", methods=["DELETE"])
@require_api_key
def delete_feedback(fid):
    db.delete_feedback(fid)
    _audit("api.delete.feedback", str(fid))
    return jsonify({"ok": True})


# ---------- Waitlist ----------
@api.route("/waitlist", methods=["GET"])
@require_api_key
def list_waitlist():
    return _paginate(lambda: db.list_waitlist())


@api.route("/waitlist/<int:wid>", methods=["DELETE"])
@require_api_key
def delete_waitlist(wid):
    conn = db.get_conn()
    conn.execute("DELETE FROM waitlist WHERE id=?", (wid,))
    conn.commit()
    conn.close()
    _audit("api.delete.waitlist", str(wid))
    return jsonify({"ok": True})


# ---------- Bookings ----------
@api.route("/bookings", methods=["GET"])
@require_api_key
def list_bookings():
    status = request.args.get("status")
    def _q():
        rows = db.list_bookings()
        if status:
            rows = [r for r in rows if (r.get("status") if isinstance(r, dict) else r["status"]) == status]
        return rows
    return _paginate(_q)


@api.route("/bookings/<int:bid>", methods=["PATCH"])
@require_api_key
def update_booking(bid):
    data = _json_body()
    if "status" in data:
        db.set_booking_status(bid, data["status"])
    _audit("api.patch.bookings", str(bid), data)
    return jsonify({"ok": True})


# ---------- Contacts ----------
@api.route("/contacts", methods=["GET"])
@require_api_key
def list_contacts():
    return _paginate(lambda: db.list_contacts())


# ---------- Journey ----------
@api.route("/journey", methods=["GET"])
@require_api_key
def list_journey():
    return _paginate(lambda: db.list_journey_subscribers())


@api.route("/journey/<int:sid>", methods=["DELETE"])
@require_api_key
def delete_journey(sid):
    db.delete_journey_subscriber(sid)
    _audit("api.delete.journey", str(sid))
    return jsonify({"ok": True})


# ---------- Users ----------
# Credential material that must never leave the API: a third-party client
# (Zapier, an MCP host) would persist it in its own logs and storage.
_SENSITIVE_USER_FIELDS = ("password_hash", "invite_token", "verify_token", "auth_version")


def _public_user(user):
    if not isinstance(user, dict):
        return user
    return {k: v for k, v in user.items() if k not in _SENSITIVE_USER_FIELDS}


@api.route("/users", methods=["GET"])
@require_api_key
def list_users():
    role = request.args.get("role")
    status = request.args.get("status")
    q = request.args.get("q")
    return _paginate(lambda: [_public_user(r) for r in
                              db.list_users(role=role, status=status, search=q)])


@api.route("/users", methods=["POST"])
@require_api_key
def create_user():
    data = _json_body()
    result = db.create_user(
        data.get("username", ""), data.get("email", ""),
        data.get("full_name", ""), data.get("role", "member"),
        password=data.get("password", ""),
    )
    user = result[0] if isinstance(result, (tuple, list)) else result
    uid = user["id"] if isinstance(user, dict) else user
    if data.get("status") and data.get("status") != "active":
        db.set_user_status(uid, data["status"])
    if data.get("send_invite"):
        token = db.create_invite(uid)
        link = f"{_mailer_base_url()}/invite/{token}"
        import mailer
        mailer.send("user_invite", data.get("email", ""), {"invite_url": link})
    _audit("api.post.users", str(uid), {k: v for k, v in data.items() if k != "password"})
    return jsonify({"ok": True, "id": uid}), 201


@api.route("/users/<int:uid>", methods=["GET"])
@require_api_key
def get_user(uid):
    u = db.get_user(uid)
    if not u:
        return _err("not found", 404)
    return jsonify(_public_user(dict(u)))


@api.route("/users/<int:uid>", methods=["PATCH"])
@require_api_key
def update_user(uid):
    data = _json_body()
    if "full_name" in data or "email" in data:
        db.update_user_profile(uid, full_name=data.get("full_name"), email=data.get("email"))
    _audit("api.patch.users", str(uid), {k: v for k, v in data.items() if k != "password"})
    return jsonify({"ok": True})


@api.route("/users/<int:uid>", methods=["DELETE"])
@require_api_key
def delete_user(uid):
    # last superadmin guard
    u = db.get_user(uid)
    if u and u.get("role") == "superadmin":
        if db.count_active_superadmins() <= 1:
            return _err("cannot delete last superadmin", 409)
    db.delete_user(uid)
    _audit("api.delete.users", str(uid))
    return jsonify({"ok": True})


@api.route("/users/<int:uid>/role", methods=["PATCH"])
@require_api_key
def set_user_role(uid):
    data = _json_body()
    new_role = data.get("role")
    target = db.get_user(uid)
    if not target:
        return _err("not found", 404)
    if target.get("role") == "superadmin" and new_role != "superadmin":
        if db.count_active_superadmins() <= 1:
            return _err("cannot demote last superadmin", 409)
    db.set_user_role(uid, new_role)
    _audit("api.patch.users.role", str(uid), {"role": new_role})
    return jsonify({"ok": True})


@api.route("/users/<int:uid>/status", methods=["PATCH"])
@require_api_key
def set_user_status(uid):
    data = _json_body()
    new_status = data.get("status")
    target = db.get_user(uid)
    if target and target.get("role") == "superadmin" and new_status != "active":
        if db.count_active_superadmins() <= 1:
            return _err("cannot suspend last superadmin", 409)
    db.set_user_status(uid, new_status)
    _audit("api.patch.users.status", str(uid), {"status": new_status})
    return jsonify({"ok": True})


@api.route("/users/<int:uid>/invite", methods=["POST"])
@require_api_key
def invite_user(uid):
    u = db.get_user(uid)
    if not u:
        return _err("not found", 404)
    token = db.create_invite(uid)
    link = f"{_mailer_base_url()}/invite/{token}"
    import mailer
    sent = mailer.send("user_invite", u["email"], {"invite_url": link,
                      "member_name": u.get("full_name") or u.get("username")})
    _audit("api.post.users.invite", str(uid), {"sent": bool(sent)})
    return jsonify({"ok": True, "invite_url": link, "sent": bool(sent)})


@api.route("/users/<int:uid>/verify", methods=["POST"])
@require_api_key
def verify_user_email(uid):
    u = db.get_user(uid)
    if not u:
        return _err("not found", 404)
    token = db.create_verify_token(uid)
    link = f"{_mailer_base_url()}/account/verify/{token}"
    import mailer
    sent = mailer.send("member_verify", u["email"], {
        "confirm_url": link, "member_name": u.get("full_name") or u.get("username")})
    _audit("api.post.users.verify", str(uid), {"sent": bool(sent)})
    return jsonify({"ok": True, "verify_url": link, "sent": bool(sent)})


@api.route("/users/<int:uid>/password", methods=["POST"])
@require_api_key
def set_user_password(uid):
    data = _json_body()
    db.set_user_password(uid, data.get("password", ""))
    _audit("api.post.users.password", str(uid))
    return jsonify({"ok": True})


@api.route("/audit", methods=["GET"])
@require_api_key
def get_audit():
    limit = min(int(request.args.get("limit", 50)), 200)
    action = request.args.get("action") or None
    actor = request.args.get("actor") or None
    since_raw = request.args.get("since_id")
    since_id = None
    if since_raw not in (None, ""):
        try:
            since_id = int(since_raw)
        except (TypeError, ValueError):
            return _err("since_id must be an integer", 400)
    rows = db.list_audit(limit=limit, action=action, actor=actor, since_id=since_id)
    return jsonify({"items": rows, "limit": limit, "offset": 0})


@api.route("/emails", methods=["GET"])
@require_api_key
def list_emails():
    """Outbound email log (what the site sent, and whether it was accepted)."""
    limit = min(int(request.args.get("limit", 100)), 500)
    rows = db.list_email_log(limit)
    return jsonify({"items": rows, "total": len(rows), "limit": limit, "offset": 0})


# ---------- Outbound webhooks (Zapier instant triggers) ----------
@api.route("/webhooks", methods=["GET"])
@require_api_key
def get_webhooks():
    s = db.get_settings()
    return jsonify({
        "url": s.get("webhook_url", ""),
        "events": s.get("webhook_events", ""),
        "has_secret": bool(s.get("webhook_secret", "")),
        "subscribed_events": list(webhooks.EVENTS),
    })


@api.route("/webhooks/test", methods=["POST"])
@require_api_key
def test_webhook():
    ok, detail = webhooks.send("test", {"message": "Asa-OZ test webhook"}, wait=True)
    if not ok:
        return _err(detail, 400)
    return jsonify({"ok": True, "detail": detail})


# ---------- Files / media ----------
@api.route("/files", methods=["GET"])
@require_api_key
def list_files():
    return _paginate(lambda: [dict(r, url=_media_public_url(r["path"]))
                              for r in db.list_files()])


@api.route("/files", methods=["POST"])
@require_api_key
def upload_file():
    # Reuse the app's storage helpers so an API upload is stored exactly like
    # an admin upload: a relative <uuid8>/<name> path under UPLOAD_DIR, with
    # extension and size validation. The response carries a public URL.
    from app import (_store_upload, _new_rel_path, _save_stream, _ext_of,
                     ALLOWED_EXT, IMAGE_EXT)
    if request.files:
        f = request.files.get("file")
        if not f:
            return _err("no file", 400)
        try:
            rel, kind, size, mime = _store_upload(f)
        except (ValueError, OSError) as e:
            return _err(str(e), 400)
        fid = db.add_file(rel, name=f.filename or rel, kind=kind, size=size,
                          mime=mime, source="upload")
        _audit("api.post.files", str(fid), {"filename": f.filename, "path": rel})
        return jsonify({"ok": True, "id": fid, "path": rel,
                        "url": _media_public_url(rel)}), 201
    data = _json_body()
    if not isinstance(data, dict):
        return _err("body must be an object", 400)
    b64 = data.get("data", "")
    if not b64:
        return _err("no data", 400)
    import base64
    import io
    import mimetypes as _mimetypes
    try:
        raw = base64.b64decode(b64)
    except Exception:
        return _err("invalid base64", 400)
    filename = data.get("filename") or "upload"
    ext = _ext_of(filename)
    if ext not in ALLOWED_EXT:
        return _err("file type .%s is not allowed" % ext, 400)
    rel = _new_rel_path(filename)
    try:
        size = _save_stream(io.BytesIO(raw), rel)
    except (ValueError, OSError) as e:
        return _err(str(e), 400)
    kind = "image" if ext in IMAGE_EXT else "document"
    mime = data.get("content_type") or _mimetypes.guess_type(filename)[0] or "application/octet-stream"
    fid = db.add_file(rel, name=filename, kind=kind, size=size, mime=mime, source="upload")
    _audit("api.post.files", str(fid), {"filename": filename, "path": rel})
    return jsonify({"ok": True, "id": fid, "path": rel,
                    "url": _media_public_url(rel)}), 201


@api.route("/files/<int:fid>", methods=["DELETE"])
@require_api_key
def delete_file(fid):
    row = db.get_file(fid)
    db.delete_file(fid)
    # Local bytes are ours to remove; Drive/Photos-backed rows are streamed and
    # have no file on disk.
    if row and row.get("source") in ("upload", "drive-import", "photos"):
        try:
            from app import _upload_abs
            os.remove(_upload_abs(row["path"]))
        except Exception:
            pass
    _audit("api.delete.files", str(fid))
    return jsonify({"ok": True})


# ---------- Drive / Photos (thin wrappers) ----------
def _ga_token():
    import google_creds
    creds = google_creds.load(
        "GOOGLE_DRIVE_CREDENTIALS",
        ["https://www.googleapis.com/auth/analytics.readonly"])
    return google_creds.access_token(creds)


def _ga4_report(property_id, dimensions, metrics, start_date, end_date, limit=50):
    import requests
    body = {
        "dateRanges": [{"startDate": start_date, "endDate": end_date}],
        "dimensions": [{"name": d} for d in dimensions],
        "metrics": [{"name": m} for m in metrics],
        "limit": limit,
    }
    r = requests.post(
        "https://analyticsdata.googleapis.com/v1beta/properties/%s:runReport" % property_id,
        json=body,
        headers={"Authorization": "Bearer " + _ga_token()},
        timeout=30)
    return r.status_code, r.json()


@api.route("/analytics", methods=["GET"])
@require_api_key
def analytics_report():
    """Google Analytics 4 report (dimensions/metrics over a date range)."""
    prop = os.environ.get("GA_PROPERTY_ID", "").strip()
    if not prop:
        return _err("GA_PROPERTY_ID is not configured", 503)
    dims = [d for d in (request.args.get("dimensions") or "").split(",") if d]
    mets = [m for m in (request.args.get("metrics") or "sessions,screenPageViews").split(",") if m]
    start = request.args.get("start_date") or "7daysAgo"
    end = request.args.get("end_date") or "today"
    try:
        status, data = _ga4_report(prop, dims, mets, start, end)
    except Exception as e:
        return _err(str(e), 502)
    if status != 200:
        return jsonify(data), status
    return jsonify(data)


@api.route("/drive", methods=["GET"])
@require_api_key
def drive_browse():
    folder = request.args.get("folder", "") or None
    try:
        import drive
        files, next_page = drive.list_folder(folder)
        return jsonify({"items": files, "next_page_token": next_page})
    except Exception as e:
        return _err(str(e), 500)


def _purge_cloudflare(urls=None, tags=None):
    """Purge Cloudflare's edge cache by URL or cache tag.

    Uses CLOUDFLARE_API_TOKEN / CLOUDFLARE_ZONE_ID from the app env. Returns
    a short result dict; a missing token is reported, not raised.
    """
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    zone = os.environ.get("CLOUDFLARE_ZONE_ID", "").strip()
    if not token or not zone:
        return {"ok": False, "reason": "cloudflare not configured"}
    body = {}
    if urls:
        body["files"] = urls
    if tags:
        body["tags"] = tags
    if not body:
        return {"ok": False, "reason": "nothing to purge"}
    import urllib.request
    req = urllib.request.Request(
        "https://api.cloudflare.com/client/v4/zones/%s/purge_cache" % zone,
        data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": "Bearer " + token,
                 "Content-Type": "application/json",
                 "User-Agent": "AsaOZ/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            payload = json.loads(r.read().decode() or "{}")
        return {"ok": bool(payload.get("success")), "id": (payload.get("result") or {}).get("id")}
    except Exception as exc:
        return {"ok": False, "reason": str(exc)}


@api.route("/drive/purge", methods=["POST"])
@require_api_key
def drive_purge():
    """Clear the disk cache and the Cloudflare edge cache.

    With ``file_id`` it purges that one file; without it, every Drive image
    (the disk cache plus the ``drive-media`` Cloudflare cache tag).
    """
    from app import DRIVE_CACHE_DIR
    import shutil
    data = _json_body()
    if not isinstance(data, dict):
        data = {}
    fid = (data.get("file_id") or "").strip()
    base = os.environ.get("APP_URL", "https://asa-oz.com").rstrip("/")
    if fid:
        safe = "".join(c for c in fid if c.isalnum() or c in "-_")
        try:
            os.remove(os.path.join(DRIVE_CACHE_DIR, safe))
        except OSError:
            pass
        row = db.get_file_by_drive_id(fid) if hasattr(db, "get_file_by_drive_id") else None
        url = (base + "/media/" + row["path"]) if row else None
        cf = _purge_cloudflare(urls=[url] if url else None)
        _audit("api.post.drive.purge", fid, {"cloudflare": cf})
        return jsonify({"ok": True, "purged": fid, "cloudflare": cf})
    shutil.rmtree(DRIVE_CACHE_DIR, ignore_errors=True)
    cf = _purge_cloudflare(tags=["drive-media"])
    _audit("api.post.drive.purge", "all", {"cloudflare": cf})
    return jsonify({"ok": True, "purged": "all", "cloudflare": cf})


@api.route("/drive/import", methods=["POST"])
@require_api_key
def drive_import():
    """Download Drive files into UPLOAD_DIR and record them (source=drive-import)."""
    from app import (_new_rel_path, _save_stream, _ext_of, _discard_partial,
                     ALLOWED_EXT, IMAGE_EXT)
    data = _json_body()
    if not isinstance(data, dict):
        return _err("body must be an object", 400)
    file_ids = data.get("file_ids") or ([data["file_id"]] if data.get("file_id") else [])
    if not file_ids:
        return _err("file_id or file_ids required", 400)
    try:
        import drive
    except Exception as e:
        return _err(str(e), 500)
    imported, errors = [], []
    for fid in file_ids:
        resp = None
        rel = None
        try:
            meta = drive.get_metadata(fid)
            if meta.get("is_folder") or not meta.get("is_binary"):
                raise drive.DriveError("Google-native or folder items cannot be imported")
            ext = _ext_of(meta.get("name") or "")
            if ext not in ALLOWED_EXT:
                raise drive.DriveError("file type .%s is not allowed" % ext)
            rel = _new_rel_path(meta.get("name") or "file")
            resp = drive.stream_download(fid)
            size = _save_stream(resp.raw, rel)
            kind = "image" if ext in IMAGE_EXT else "document"
            mime = meta.get("mimeType") or resp.headers.get("Content-Type", "")
            row_id = db.add_file(rel, name=meta.get("name") or rel, kind=kind, size=size,
                                 mime=mime, source="drive-import", drive_id=fid)
            imported.append({"id": row_id, "name": meta.get("name"), "path": rel,
                             "url": _media_public_url(rel)})
        except Exception as e:
            errors.append("%s: %s" % (fid, e))
            _discard_partial(rel)
        finally:
            if resp is not None:
                resp.close()
    _audit("api.post.drive.import", "drive", {"imported": len(imported), "errors": len(errors)})
    return jsonify({"ok": not errors, "imported": imported, "errors": errors})


@api.route("/drive/link", methods=["POST"])
@require_api_key
def drive_link():
    """Register Drive files that are streamed live through /media/drive/..."""
    from app import _ext_of
    from werkzeug.utils import secure_filename
    data = _json_body()
    if not isinstance(data, dict):
        return _err("body must be an object", 400)
    file_ids = data.get("file_ids") or ([data["file_id"]] if data.get("file_id") else [])
    if not file_ids:
        return _err("file_id or file_ids required", 400)
    try:
        import drive
    except Exception as e:
        return _err(str(e), 500)
    linked, errors = [], []
    for fid in file_ids:
        try:
            meta = drive.get_metadata(fid)
            if meta.get("is_folder") or not meta.get("is_binary"):
                raise drive.DriveError("Google-native or folder items cannot be linked")
            name = meta.get("name") or "file"
            rel = "drive/%s/%s" % (fid, secure_filename(name) or "file")
            existing = db.get_file_by_path(rel)
            if existing:
                linked.append({"id": existing["id"], "name": name, "path": rel,
                               "url": _media_public_url(rel), "duplicate": True})
                continue
            mime = meta.get("mimeType") or ""
            kind = "image" if mime.startswith("image/") else "document"
            size = int(meta.get("size") or 0)
            row_id = db.add_file(rel, name=name, kind=kind, size=size, mime=mime,
                                 source="drive", drive_id=fid)
            linked.append({"id": row_id, "name": name, "path": rel,
                           "url": _media_public_url(rel)})
        except Exception as e:
            errors.append("%s: %s" % (fid, e))
    _audit("api.post.drive.link", "drive", {"linked": len(linked), "errors": len(errors)})
    return jsonify({"ok": not errors, "linked": linked, "errors": errors})


@api.route("/photos/session", methods=["POST"])
@require_api_key
def photos_session():
    try:
        import photos
        session = photos.create_session()
        _audit("api.post.photos.session", "photos")
        return jsonify({"session_id": session.get("id"), "picker_url": photos.picker_url(session)})
    except Exception as e:
        return _err(str(e), 500)


@api.route("/photos/cancel", methods=["POST"])
@require_api_key
def photos_cancel():
    data = _json_body()
    sid = data.get("session_id", "")
    try:
        import photos
        if sid:
            photos.delete_session(sid)
        _audit("api.post.photos.cancel", "photos")
        return jsonify({"ok": True})
    except Exception as e:
        return _err(str(e), 500)


@api.route("/photos/import", methods=["POST"])
@require_api_key
def photos_import():
    """Import every picked item from a Google Photos session into the library."""
    from app import (_new_rel_path, _save_stream, _discard_partial, IMAGE_EXT,
                     _photos_extension)
    data = _json_body()
    if not isinstance(data, dict):
        return _err("body must be an object", 400)
    sid = (data.get("session_id") or "").strip()
    if not sid:
        return _err("session_id required", 400)
    import photos
    import sqlite3 as _sqlite3
    try:
        live = photos.get_session(sid)
        if not live.get("mediaItemsSet"):
            return _err("nothing picked yet", 409)
        items = photos.all_media_items(sid)
    except Exception as e:
        return _err("Google Photos error: %s" % e, 502)
    added, duplicates, skipped, errors, imported = 0, 0, 0, [], []
    for item in items:
        media = item.get("mediaFile") or {}
        media_id = (item.get("id") or "").strip()
        if media_id and db.get_file_by_photos_id(media_id):
            duplicates += 1
            continue
        ext = _photos_extension(media)
        if not ext or not media.get("baseUrl"):
            skipped += 1
            continue
        name = media.get("filename") or "photo.%s" % ext
        resp = None
        rel = None
        try:
            rel = _new_rel_path(name)
            resp = photos.download(media["baseUrl"])
            size = _save_stream(resp.raw, rel)
            row_id = db.add_file(rel, name=name,
                                 kind="image" if ext in IMAGE_EXT else "document",
                                 size=size, mime=media.get("mimeType") or "",
                                 source="photos", photos_id=media_id)
            imported.append({"id": row_id, "name": name, "path": rel,
                             "url": _media_public_url(rel)})
            added += 1
        except _sqlite3.IntegrityError:
            duplicates += 1
            _discard_partial(rel)
        except Exception as e:
            errors.append("%s: %s" % (name, e))
            _discard_partial(rel)
        finally:
            if resp is not None:
                resp.close()
    if not errors:
        try:
            photos.delete_session(sid)
        except Exception:
            pass
    _audit("api.post.photos.import", "photos",
           {"added": added, "duplicates": duplicates, "errors": len(errors)})
    return jsonify({"ok": not errors, "added": added, "duplicates": duplicates,
                    "skipped": skipped, "errors": errors, "imported": imported})


# ---------- Export / import ----------
@api.route("/export", methods=["GET"])
@require_api_key
def export_all():
    # Reuse the admin export logic by building the payload
    payload = {
        "feedback": [dict(r) for r in db.list_feedback()],
        "waitlist": [dict(r) for r in db.list_waitlist()],
        "bookings": [dict(r) for r in db.list_bookings()],
        "contacts": [dict(r) for r in db.list_contacts()],
        "orders": [dict(r) for r in db.list_orders()],
        "settings": {k: v for k, v in db.get_settings().items() if k != "webhook_secret"},
        "products": [dict(r) for r in db.list_products(active_only=False)],
        "files": [dict(r) for r in db.list_files()],
        "cms": db.export_cms(),
        "journey_subscribers": [dict(r) for r in db.list_journey_subscribers()],
        "users": [_public_user(dict(r)) for r in db.list_users()],
        "blog_posts": [dict(r) for r in db.list_blog_posts(limit=100000)],
        "testimonials": [dict(r) for r in db.list_testimonials()],
        "navigation": [dict(r) for r in db.list_navigation(active_only=False)],
        "dynamic_pages": [dict(r) for r in db.list_dynamic_pages(active_only=False)],
        "listening_programs": [dict(r) for r in db.list_listening_programs(active_only=False)],
        "redemption_codes": [dict(r) for r in db.list_redemption_codes(limit=100000)],
        "game_scores": [dict(r) for r in db.list_game_scores(limit=100000)],
        "email_log": [dict(r) for r in db.list_email_log(limit=100000)],
    }
    return jsonify(payload)


@api.route("/export/<resource>.csv", methods=["GET"])
@require_api_key
def export_csv(resource):
    import io, csv
    from flask import Response
    # map resource to db list function
    mapping = {
        "waitlist": db.list_waitlist,
        "contacts": db.list_contacts,
        "orders": db.list_orders,
        "bookings": db.list_bookings,
        "feedback": db.list_feedback,
    }
    fn = mapping.get(resource)
    if not fn:
        return _err("unknown resource", 404)
    rows = [dict(r) for r in fn()]
    if not rows:
        return Response("", mimetype="text/csv")
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={resource}.csv"})


@api.route("/import", methods=["POST"])
@require_api_key
def import_data():
    data = _json_body()
    if data.get("confirm") != "RESTORE":
        return _err("confirm must be 'RESTORE'", 400)
    payload = data.get("payload")
    if not payload:
        return _err("payload required", 400)
    dry_run = request.args.get("dry_run") == "1"
    if dry_run:
        # validate only
        return jsonify({"ok": True, "dry_run": True, "keys": list(payload.keys())})
    # pre-restore backup
    import os as _os, json as _json, datetime as _dt
    backup_dir = _backup_dir()
    _os.makedirs(backup_dir, exist_ok=True)
    ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = _os.path.join(backup_dir, f"pre_restore_{ts}.json")
    export_payload = {
        "feedback": [dict(r) for r in db.list_feedback()],
        "waitlist": [dict(r) for r in db.list_waitlist()],
        "bookings": [dict(r) for r in db.list_bookings()],
        "contacts": [dict(r) for r in db.list_contacts()],
        "orders": [dict(r) for r in db.list_orders()],
        "journey_subscribers": [dict(r) for r in db.list_journey_subscribers()],
        "settings": db.get_settings(),
        "products": [dict(r) for r in db.list_products(active_only=False)],
        "files": [dict(r) for r in db.list_files()],
        "cms": db.export_cms(),
        "users": [dict(r) for r in db.list_users()],
        "blog_posts": [dict(r) for r in db.list_blog_posts(limit=100000)],
        "testimonials": [dict(r) for r in db.list_testimonials()],
        "navigation": [dict(r) for r in db.list_navigation(active_only=False)],
        "dynamic_pages": [dict(r) for r in db.list_dynamic_pages(active_only=False)],
        "listening_programs": [dict(r) for r in db.list_listening_programs(active_only=False)],
        "redemption_codes": [dict(r) for r in db.list_redemption_codes(limit=100000)],
        "game_scores": [dict(r) for r in db.list_game_scores(limit=100000)],
        "email_log": [dict(r) for r in db.list_email_log(limit=100000)],
    }
    with open(backup_path, "w") as fh:
        _json.dump(export_payload, fh)
    db.import_backup(payload)
    _audit("api.post.import", "import", {"backup": backup_path})
    return jsonify({"ok": True, "backup": backup_path})


# ---------- Games ----------
@api.route("/game-scores", methods=["GET"])
@require_api_key
def list_game_scores():
    return _paginate(lambda: db.list_game_scores())


@api.route("/games/sudoku/score", methods=["POST"])
@require_api_key
def submit_sudoku():
    data = _json_body()
    sid = db.add_game_score("sudoku", data.get("player", ""), data.get("score", 0))
    _audit("api.post.games.sudoku.score", str(sid), data)
    return jsonify({"ok": True, "id": sid}), 201


@api.route("/redeem", methods=["POST"])
@require_api_key
def redeem_code():
    data = _json_body()
    result = db.redeem_code(data.get("code", ""))
    _audit("api.post.redeem", data.get("code", ""))
    return jsonify(result)


def _mailer_base_url():
    try:
        import mailer
        return mailer.base_url().rstrip("/")
    except Exception:
        return os.environ.get("APP_URL", "https://asa-oz.com").rstrip("/")


def _media_public_url(rel):
    """Absolute public URL for a DB-stored relative media path."""
    from flask import url_for
    return _mailer_base_url() + url_for("media", filename=rel)


def _backup_dir():
    """Absolute directory for pre-restore backups (never CWD-relative).

    Defaults next to the database (``<dirname(DATABASE)>/backups``) so the
    production container's read-only app tree does not block a restore.
    """
    override = os.environ.get("BACKUP_DIR")
    if override:
        return os.path.abspath(override)
    db_path = getattr(db, "DATABASE", "")
    if db_path:
        return os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
    try:
        from app import BASE_DIR
        return os.path.join(BASE_DIR, "instance", "backups")
    except Exception:
        return os.path.abspath(os.path.join("instance", "backups"))


def _base_url():
    return os.environ.get("APP_URL", "https://asa-oz.com").rstrip("/")
