"""The imports of the Web service: how long one run of a job may take where that depends on what it has to do, and the images that a
container has read and that wait for the end of the reading."""

from alembic import op
from sqlalchemy import JSON, Boolean, Column, Integer, String

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("jobs", Column("run_seconds", Integer, nullable=True))
    op.create_table(
        "waiting_fields",
        Column("id", String, primary_key=True),
        Column("workspace_id", String, nullable=False),
        Column("metadata", JSON, nullable=False),
        Column("image_info", JSON, nullable=False),
        Column("synthetic", Boolean, nullable=False),
        Column("client_upload_id", String),
        Column("upload_fingerprint", String),
        Column("display_name", String),
        Column("position", Integer),
        Column("import_id", String),
        Column("import_key", String),
        Column("import_form", String),
        Column("import_path", String),
        Column("made_of", JSON),
        Column("storage", JSON),
        Column("request", String, nullable=False),
        Column("picture", String, nullable=False),
        Column("found", JSON, nullable=False),
    )
    op.create_index("ix_waiting_fields_workspace_id", "waiting_fields", ["workspace_id"])
    op.create_index("uq_waiting_fields_picture", "waiting_fields", ["import_id", "picture"], unique=True)


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported")
