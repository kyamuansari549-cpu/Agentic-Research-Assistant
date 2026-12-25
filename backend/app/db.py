"""SQLite for local development and explicit PostgreSQL for deployed instances."""

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from app.config import settings

# ── Driver detection ──────────────────────────────────────────────────────────

USE_POSTGRES = settings.database_url.startswith("postgresql://")
if USE_POSTGRES:
    import psycopg2
    import psycopg2.extras

    @contextmanager
    def get_conn():
        conn = psycopg2.connect(
            settings.database_url,
            cursor_factory=psycopg2.extras.RealDictCursor,
            connect_timeout=10,
        )
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _row(r):
        return dict(r) if r else None

# ── SQLite helpers ────────────────────────────────────────────────────────────

else:
    import os

    if not settings.database_url.startswith("sqlite:///"):
        raise ValueError("Use sqlite:///path or postgresql:// in DATABASE_URL.")
    _DB_PATH = os.path.join(os.path.dirname(__file__), "..", settings.database_url[10:])

    @contextmanager
    def get_conn():
        conn = sqlite3.connect(_DB_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _row(r):
        return dict(r) if r else None


# ── Public API (same interface regardless of backend) ─────────────────────────


def sql(query):
    return query.replace("?", "%s") if USE_POSTGRES else query


_last_ping_ok = 0.0


def ping_db() -> bool:
    """Run a real SELECT 1 so the free Supabase project sees application
    activity and does not auto-pause (the self-ping only touched
    /api/health, which never reached the DB, so login broke while
    health stayed green). A successful ping is throttled to once per
    6 hours; failures retry on every call so recovery shows at once."""
    global _last_ping_ok
    now = time.time()
    if now - _last_ping_ok < 6 * 3600:
        return True
    try:
        with get_conn() as conn:
            cur = conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
    except Exception:
        return False
    _last_ping_ok = now
    return True


def init_db():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""CREATE TABLE IF NOT EXISTS report_cache (
            cache_key TEXT PRIMARY KEY, version TEXT NOT NULL, payload TEXT NOT NULL,
            generated DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION NOT NULL,
            hits INTEGER NOT NULL DEFAULT 0, accessed DOUBLE PRECISION NOT NULL,
            invalidated DOUBLE PRECISION, flags INTEGER NOT NULL DEFAULT 0)""")
        cur.execute("CREATE INDEX IF NOT EXISTS cache_expiry ON report_cache (expires)")
        cur.execute("""CREATE TABLE IF NOT EXISTS report_cache_locks (
            cache_key TEXT PRIMARY KEY, owner TEXT NOT NULL, deadline DOUBLE PRECISION NOT NULL)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS shared_buckets (
            scope_key TEXT PRIMARY KEY, tokens DOUBLE PRECISION NOT NULL,
            updated DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION NOT NULL)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS pdf_sessions (
            sid TEXT PRIMARY KEY, user_id TEXT NOT NULL, filename TEXT NOT NULL,
            content TEXT NOT NULL, created_at DOUBLE PRECISION NOT NULL)""")
        cur.execute("CREATE INDEX IF NOT EXISTS bucket_expiry ON shared_buckets (expires)")
        cur.execute("""CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY, google_sub TEXT UNIQUE NOT NULL, email TEXT NOT NULL,
            name TEXT, picture TEXT, created_at DOUBLE PRECISION NOT NULL)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS reports (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL, query TEXT NOT NULL,
            report_markdown TEXT, chart_path TEXT, metadata TEXT,
            created_at DOUBLE PRECISION NOT NULL)""")
        if USE_POSTGRES:
            cur.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS metadata TEXT")
        elif "metadata" not in [r["name"] for r in cur.execute("PRAGMA table_info(reports)")]:
            cur.execute("ALTER TABLE reports ADD COLUMN metadata TEXT")
        cur.execute("""CREATE TABLE IF NOT EXISTS research_jobs (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL, query TEXT NOT NULL, state TEXT NOT NULL,
            owner TEXT, events TEXT NOT NULL, report_id TEXT,
            updated DOUBLE PRECISION NOT NULL, created DOUBLE PRECISION NOT NULL)""")
        if USE_POSTGRES:
            cur.execute("ALTER TABLE research_jobs ADD COLUMN IF NOT EXISTS options TEXT")
        elif "options" not in [r["name"] for r in cur.execute("PRAGMA table_info(research_jobs)")]:
            cur.execute("ALTER TABLE research_jobs ADD COLUMN options TEXT")
        cur.execute("CREATE INDEX IF NOT EXISTS by_job_state ON research_jobs (state, updated)")
        cur.execute("CREATE INDEX IF NOT EXISTS by_report_user ON reports (user_id, created_at)")


def upsert_user(google_sub: str, email: str, name: str, picture: str) -> dict:
    with get_conn() as conn:
        cur = conn.cursor()

        if USE_POSTGRES:
            cur.execute("SELECT * FROM users WHERE google_sub = %s", (google_sub,))
        else:
            cur.execute("SELECT * FROM users WHERE google_sub = ?", (google_sub,))

        row = cur.fetchone()
        is_new_user = row is None

        if row:
            user_id = row["id"]
            if USE_POSTGRES:
                cur.execute(
                    "UPDATE users SET email = %s, name = %s, picture = %s WHERE id = %s",
                    (email, name, picture, user_id),
                )
            else:
                cur.execute(
                    "UPDATE users SET email = ?, name = ?, picture = ? WHERE id = ?",
                    (email, name, picture, user_id),
                )
        else:
            user_id = uuid.uuid4().hex
            if USE_POSTGRES:
                cur.execute(
                    "INSERT INTO users (id, google_sub, email, name, picture, created_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (user_id, google_sub, email, name, picture, time.time()),
                )
            else:
                cur.execute(
                    "INSERT INTO users (id, google_sub, email, name, picture, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (user_id, google_sub, email, name, picture, time.time()),
                )

        if USE_POSTGRES:
            cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
        else:
            cur.execute("SELECT * FROM users WHERE id = ?", (user_id,))

        user = _row(cur.fetchone())
        user["is_new_user"] = is_new_user
        return user


def get_user_by_id(user_id: str) -> dict | None:
    with get_conn() as conn:
        cur = conn.cursor()
        if USE_POSTGRES:
            cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
        else:
            cur.execute("SELECT * FROM users WHERE id = ?", (user_id,))
        return _row(cur.fetchone())


def insert_report(cur, report_id, user_id, query, report_markdown, chart_path, metadata):
    cur.execute(
        sql("""INSERT INTO reports
        (id, user_id, query, report_markdown, chart_path, metadata, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)"""),
        (report_id, user_id, query, report_markdown, chart_path, json.dumps(metadata), time.time()),
    )


def list_reports(user_id: str) -> list[dict]:
    with get_conn() as conn:
        cur = conn.cursor()
        if USE_POSTGRES:
            cur.execute(
                "SELECT id, query, created_at FROM reports "
                "WHERE user_id = %s ORDER BY created_at DESC LIMIT 50",
                (user_id,),
            )
        else:
            cur.execute(
                "SELECT id, query, created_at FROM reports "
                "WHERE user_id = ? ORDER BY created_at DESC LIMIT 50",
                (user_id,),
            )
        return [_row(r) for r in cur.fetchall()]


def get_report(user_id: str, report_id: str) -> dict | None:
    with get_conn() as conn:
        cur = conn.cursor()
        if USE_POSTGRES:
            cur.execute(
                "SELECT * FROM reports WHERE id = %s AND user_id = %s",
                (report_id, user_id),
            )
        else:
            cur.execute(
                "SELECT * FROM reports WHERE id = ? AND user_id = ?",
                (report_id, user_id),
            )
        report = _row(cur.fetchone())
        if report:
            report["metadata"] = json.loads(report.get("metadata") or "{}")
        return report


def delete_report(user_id: str, report_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.cursor()
        if USE_POSTGRES:
            cur.execute(
                "DELETE FROM reports WHERE id = %s AND user_id = %s",
                (report_id, user_id),
            )
        else:
            cur.execute(
                "DELETE FROM reports WHERE id = ? AND user_id = ?",
                (report_id, user_id),
            )
        return cur.rowcount > 0
