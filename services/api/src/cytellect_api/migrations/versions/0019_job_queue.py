"""What the Web service's queue knows of a job, the ledger of what its containers cost, and the switches that stop a part of it."""

from alembic import op
from sqlalchemy import JSON, Column, Float, Integer, String

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

JOBS = {"lab_id": String, "pool": String, "stage": String, "images": Integer, "run_created": Float, "run_field": Integer,
        "run_step": Integer, "dispatches": Integer, "handed": Float, "started": Float, "call_id": String, "version": String,
        "waiting": String}


def upgrade():
    for name, kind in JOBS.items():
        op.add_column("jobs", Column(name, kind, nullable=True))
    op.create_table(
        "usage_ledger",
        Column("id", String, primary_key=True),
        Column("month", String, nullable=False),
        Column("lab_id", String),
        Column("workspace_id", String),
        Column("job_id", String),
        Column("pool", String, nullable=False),
        Column("state", String, nullable=False),
        Column("seconds", Float),
        Column("reserved_usd", Float),
        Column("usd", Float),
        Column("created", Float, nullable=False),
        Column("settled", Float),
    )
    op.create_index("ix_usage_ledger_month", "usage_ledger", ["month"])
    op.create_table(
        "service_flags",
        Column("key", String, primary_key=True),
        Column("value", JSON, nullable=False),
        Column("reason", String),
        Column("updated", Float, nullable=False),
        Column("updated_by", String),
    )


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported")
