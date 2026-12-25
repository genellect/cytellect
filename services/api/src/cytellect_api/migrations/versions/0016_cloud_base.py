"""What the Web service's database needs as well: 64-bit sizes, whose a workspace is, the order of its images, indexes."""

from alembic import op
from sqlalchemy import BigInteger, Column, Float, Integer, String

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade():
    sqlite = op.get_bind().dialect.name == "sqlite"
    if not sqlite:  # SQLite's integers have 64 bits already.
        op.alter_column("workspaces", "bytes", type_=BigInteger, existing_type=Integer, existing_nullable=False)
    op.add_column("workspaces", Column("lab_id", String, nullable=True))
    op.add_column("workspaces", Column("created_by", String, nullable=True))
    op.add_column("workspaces", Column("updated", Float, nullable=True))
    op.add_column("fields", Column("position", Integer, nullable=True))
    if sqlite:  # The rowid grows with each registration. No image was registered in another database before this column.
        op.execute("UPDATE fields SET position = (SELECT count(*) FROM fields AS earlier"
                   " WHERE earlier.workspace_id = fields.workspace_id AND earlier.rowid < fields.rowid)")
    op.create_index("ix_jobs_state_created", "jobs", ["state", "created"])
    op.create_index("ix_jobs_revision_id", "jobs", ["revision_id"])
    op.create_index("ix_workspace_analysis_runs_state", "workspace_analysis_runs", ["state"])
    op.create_index("ix_workspaces_deleted_expires", "workspaces", ["deleted", "expires"])
    op.create_index("ix_workspaces_lab_id", "workspaces", ["lab_id"])
    op.create_index("ix_sessions_expires", "sessions", ["expires"])


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported")
