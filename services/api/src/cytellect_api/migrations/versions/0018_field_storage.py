"""Which object of the Web service holds each file that a row is about, and which container made a result."""

from alembic import op
from sqlalchemy import JSON, Column, inspect

revision = "0018"
# The imports have taken 0017 on their own branch. Where they come into `main` first, this is "0017". Where they come later, they
# take a number behind the last one there: what is put before a migration that a PC has already run is never run on that PC.
down_revision = "0016"
branch_labels = None
depends_on = None

# `replaced_fields` has the columns of `fields`, and `imports` the files that were chosen: both tables come with the imports. Where
# these come later, they make them with these columns; where they come first, with them or without them.
COLUMNS = {"fields": ("storage",), "replaced_fields": ("storage",), "imports": ("storage",), "numerical_tables": ("storage",),
           "job_attempts": ("outputs", "worker")}


def upgrade():
    there = inspect(op.get_bind())
    for table, names in COLUMNS.items():
        if there.has_table(table):
            for name in sorted({*names} - {column["name"] for column in there.get_columns(table)}):
                op.add_column(table, Column(name, JSON, nullable=True))


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported")
