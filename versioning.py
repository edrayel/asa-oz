"""Content versioning for CMS page sections and blog posts.

Every save creates a version row so an agent (or admin) can revert.
"""

import json

import db


def _ensure_tables():
    conn = db.get_conn()
    conn.execute("""CREATE TABLE IF NOT EXISTS page_section_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        page TEXT NOT NULL,
        section TEXT NOT NULL,
        content TEXT NOT NULL DEFAULT '',
        actor TEXT NOT NULL DEFAULT '',
        request_id TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS blog_post_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        post_id INTEGER NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL DEFAULT '',
        actor TEXT NOT NULL DEFAULT '',
        request_id TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )""")
    conn.commit()
    conn.close()


_ensure_tables()


def snapshot_page_section(page, section, content, actor="api", request_id=""):
    # Store the same JSON text db.save_page_section writes, so the version row
    # is comparable and SQLite never receives a dict/list (which raises
    # InterfaceError and turns the API call into a 500).
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False, sort_keys=True)
    conn = db.get_conn()
    # only snapshot if content changed from last version
    last = conn.execute(
        "SELECT content FROM page_section_versions WHERE page=? AND section=? ORDER BY id DESC LIMIT 1",
        (page, section),
    ).fetchone()
    if last and last["content"] == content:
        conn.close()
        return None
    cur = conn.execute(
        "INSERT INTO page_section_versions (page, section, content, actor, request_id) VALUES (?,?,?,?,?)",
        (page, section, content, actor, request_id),
    )
    conn.commit()
    vid = cur.lastrowid
    conn.close()
    return vid


def list_page_versions(page, section):
    conn = db.get_conn()
    rows = conn.execute(
        "SELECT id, content, actor, request_id, created_at FROM page_section_versions "
        "WHERE page=? AND section=? ORDER BY id DESC", (page, section),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def revert_page_section(page, section, version_id):
    conn = db.get_conn()
    row = conn.execute(
        "SELECT content FROM page_section_versions WHERE id=? AND page=? AND section=?",
        (version_id, page, section),
    ).fetchone()
    if not row:
        conn.close()
        return None
    content = row["content"]
    conn.close()
    # The version row holds JSON text; parse it before saving so the CMS does
    # not end up with a doubly-encoded string.
    try:
        parsed = json.loads(content)
    except (TypeError, ValueError):
        parsed = content
    db.save_page_section(page, section, parsed)
    return content


def snapshot_blog_post(post_id, title, body, actor="api", request_id=""):
    conn = db.get_conn()
    last = conn.execute(
        "SELECT title, body FROM blog_post_versions WHERE post_id=? ORDER BY id DESC LIMIT 1",
        (post_id,),
    ).fetchone()
    if last and last["title"] == (title or "") and last["body"] == (body or ""):
        conn.close()
        return None
    cur = conn.execute(
        "INSERT INTO blog_post_versions (post_id, title, body, actor, request_id) VALUES (?,?,?,?,?)",
        (post_id, title or "", body or "", actor, request_id),
    )
    conn.commit()
    vid = cur.lastrowid
    conn.close()
    return vid


def list_blog_versions(post_id):
    conn = db.get_conn()
    rows = conn.execute(
        "SELECT id, title, body, actor, request_id, created_at FROM blog_post_versions "
        "WHERE post_id=? ORDER BY id DESC", (post_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def revert_blog_post(post_id, version_id):
    conn = db.get_conn()
    row = conn.execute(
        "SELECT title, body FROM blog_post_versions WHERE id=? AND post_id=?",
        (version_id, post_id),
    ).fetchone()
    if not row:
        conn.close()
        return None
    title, body = row["title"], row["body"]
    conn.close()
    post = db.get_blog_post(post_id=post_id)
    if post:
        post["title"] = title
        post["body"] = body
        db.save_blog_post(post, publish=False)
    return {"title": title, "body": body}
