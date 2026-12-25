"""Keep user organisation separate from the original question and generated report."""
import sqlalchemy as sa
from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    for key in ("title", "folder", "tags"):
        op.add_column("reports", sa.Column(key, sa.Text(), nullable=False, server_default=""))
    op.add_column("reports", sa.Column("starred", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    for key in ("title", "folder", "tags", "starred"):
        op.drop_column("reports", key)
