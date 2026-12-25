"""Which object of the Web service holds each file that a row is about, and which container made a result."""

from alembic import op
from sqlalchemy import JSON, Column, inspect

revision = "0018"
down_revision = "0016"  # 0017 is that of the imports (0017_imports), which this one follows once both are in one version.
branch_labels = None
depends_on = None

# `replaced_fields` has the columns of `fields`, and `imports` the files that were chosen: both come with 0017.
COLUMNS = {"fields": ("storage",), "replaced_fields": ("storage",), "imports": ("storage",), "numerical_tables": ("storage",),
           "job_attempts": ("outputs", "worker")}


def upgrade():
    there = inspect(op.get_bind())
    for table, names in COLUMNS.items():
        for name in names if there.has_table(table) else ():
            op.add_column(table, Column(name, JSON, nullable=True))


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported")
