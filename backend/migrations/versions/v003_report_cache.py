"""Shared public report snapshots and job leases."""
from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS report_cache (
            cache_key TEXT PRIMARY KEY, version TEXT NOT NULL, payload TEXT NOT NULL,
            generated DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION NOT NULL,
            hits INTEGER NOT NULL DEFAULT 0, accessed DOUBLE PRECISION NOT NULL,
            invalidated DOUBLE PRECISION, flags INTEGER NOT NULL DEFAULT 0)""")
    op.execute("CREATE INDEX IF NOT EXISTS cache_expiry ON report_cache (expires)")
    op.execute("""CREATE TABLE IF NOT EXISTS report_cache_locks (
            cache_key TEXT PRIMARY KEY, owner TEXT NOT NULL, deadline DOUBLE PRECISION NOT NULL)""")


def downgrade():
    op.drop_table("report_cache_locks")
    op.drop_table("report_cache")
