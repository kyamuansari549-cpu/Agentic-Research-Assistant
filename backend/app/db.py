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
    import psycopg2.extras
    from sqlalchemy import create_engine

    pool = create_engine(
        settings.database_url, pool_size=settings.db_pool_size, max_overflow=0,
        pool_timeout=10, pool_pre_ping=True, pool_recycle=900,
        connect_args={"connect_timeout": 10},
    )

    @contextmanager
    def get_conn():
        conn = pool.raw_connection()
        raw = conn.driver_connection
        raw.cursor_factory = psycopg2.extras.RealDictCursor
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            raw.cursor_factory = None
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
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    engine = pool if USE_POSTGRES else create_engine("sqlite:///" + _DB_PATH)
    try:
        with engine.begin() as conn:
            if USE_POSTGRES:
                conn.exec_driver_sql("SELECT pg_advisory_xact_lock(460712)")
            else:
                conn.connection.driver_connection.row_factory = sqlite3.Row
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
    finally:
        if not USE_POSTGRES:
            engine.dispose()


if __name__ == "__main__":
    init_db()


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


def list_reports(user_id: str, before="", search="", starred=False) -> list[dict]:
    filters = ["user_id=?"]
    args = [user_id]
    if starred:
        filters.append("starred=1")
    if search:
        filters.append("lower(query || ' ' || title || ' ' || folder || ' ' || tags) LIKE lower(?) ESCAPE '!'")
        args.append("%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%")
    if before:
        timestamp, _, key = before.partition(":")
        filters.append("(created_at < ? OR (created_at = ? AND id < ?))")
        args.extend([float(timestamp), float(timestamp), key])
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(sql("SELECT id, query, created_at, title, folder, tags, starred FROM reports WHERE " + " AND ".join(filters)
                        + " ORDER BY created_at DESC, id DESC LIMIT 50"), args)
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
