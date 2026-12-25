"""What later steps ask of a finished analysis, so that a write transaction opens no result file (outcomes.py)."""

from alembic import op
from sqlalchemy import JSON, Column

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("revisions", Column("outcome", JSON, nullable=True))


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported")
