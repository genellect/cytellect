"""The table that a researcher pasted, what its columns were used for, and what a model said about tables of this kind.

The number is the next free one after `main` (0020). Where this series is joined with `main`, `down_revision` becomes 0020.
"""

from alembic import op
from sqlalchemy import JSON, Column, Float, String

revision = "0021"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "table_readings",
        Column("workspace_id", String, primary_key=True),
        Column("owner", String, nullable=False),
        Column("lab_id", String),
        Column("key", String, nullable=False),
        Column("created", Float, nullable=False),
        Column("changed", Float, nullable=False),
        Column("cells", JSON, nullable=False),
        Column("division", JSON, nullable=False),
        Column("by", String, nullable=False),
    )
    op.create_index("ix_table_readings_owner_key", "table_readings", ["owner", "key"])
    op.create_table(
        "table_answers",
        Column("id", String, primary_key=True),
        Column("owner", String, nullable=False),
        Column("lab_id", String),
        Column("key", String, nullable=False),
        Column("state", String, nullable=False),
        Column("request_id", String),
        Column("created", Float, nullable=False),
        Column("lease_until", Float, nullable=False),
        Column("answered", Float),
        Column("answer", JSON),
        Column("model", String),
        Column("prompt_version", String),
        Column("correction", JSON),
        Column("corrected", Float),
    )
    op.create_index("uq_table_answers_owner_key", "table_answers", ["owner", "key"], unique=True)
    op.create_table(
        "table_consents",
        Column("owner", String, primary_key=True),
        Column("lab_id", String),
        Column("scope", String, nullable=False),
        Column("allowed", Float),
        Column("withdrawn", Float),
        Column("problem", JSON),
    )


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported")
