"""How long one run of a job of the Web service may take, where that depends on what it has to do."""

from alembic import op
from sqlalchemy import Column, Integer

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("jobs", Column("run_seconds", Integer, nullable=True))


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported")
