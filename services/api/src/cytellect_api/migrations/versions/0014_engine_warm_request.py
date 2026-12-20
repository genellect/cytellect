"""When the screen last asked to start a workspace's analysis engine ahead of a run (#317, requirement SP-10)."""

from alembic import op
from sqlalchemy import Column, Float

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("workspaces", Column("engine_warm_requested", Float, nullable=True))


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported")
