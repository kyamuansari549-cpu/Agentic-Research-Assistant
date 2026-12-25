"""Semantic report cache columns (JSON embedding, Python cosine; no pgvector)."""
from alembic import op

revision = "004"
down_revision = "003"


def upgrade():
    for column in ("question_text TEXT", "embedding TEXT", "ttl_class TEXT", "options TEXT"):
        op.execute(f"ALTER TABLE report_cache ADD COLUMN {column}")


def downgrade():
    for column in ("options", "ttl_class", "embedding", "question_text"):
        op.execute(f"ALTER TABLE report_cache DROP COLUMN {column}")
