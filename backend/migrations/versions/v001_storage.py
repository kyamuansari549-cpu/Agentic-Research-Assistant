"""Initial schema, compatible with pre-migration installations."""

from alembic import op

revision = "001"
down_revision = None


def upgrade():
    bind = op.get_bind()
    USE_POSTGRES = bind.dialect.name == "postgresql"
    cur = bind.connection.driver_connection.cursor()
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
    if USE_POSTGRES:
        cur.execute("ALTER TABLE research_jobs ADD COLUMN IF NOT EXISTS reserved TEXT DEFAULT '0'")
    elif "reserved" not in [r["name"] for r in cur.execute("PRAGMA table_info(research_jobs)")]:
        cur.execute("ALTER TABLE research_jobs ADD COLUMN reserved TEXT DEFAULT '0'")
    cur.execute("CREATE INDEX IF NOT EXISTS by_job_state ON research_jobs (state, updated)")
    cur.execute("CREATE INDEX IF NOT EXISTS by_report_user ON reports (user_id, created_at)")

    cur.execute("CREATE INDEX IF NOT EXISTS report_cursor ON reports(user_id, created_at, id)")
    cur.close()


def downgrade():
    raise RuntimeError("Restore a backup to revert the baseline.")
