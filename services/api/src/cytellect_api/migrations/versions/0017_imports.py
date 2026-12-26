"""Imports: the files a researcher chose together, the fields read from them, and fields that a later reading replaced."""

from alembic import op
from sqlalchemy import JSON, Boolean, Column, Float, Integer, String

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "imports",
        Column("id", String, primary_key=True),
        Column("workspace_id", String, nullable=False),
        Column("client_import_id", String, nullable=False),
        Column("fingerprint", String, nullable=False),
        Column("created", Float, nullable=False),
        Column("files", JSON, nullable=False),
        Column("plan", JSON),
        Column("choices", JSON, nullable=False),
        Column("receiving", Boolean, nullable=False),
        Column("revised", Integer, nullable=False),
        Column("listed", Integer, nullable=False),
        Column("version", Integer, nullable=False),
        Column("progress", JSON, nullable=False),
        Column("found", JSON, nullable=False),
        Column("seen", JSON, nullable=False),
        Column("storage", JSON),
    )
    op.create_index("ix_imports_workspace_id", "imports", ["workspace_id"])
    op.create_index("uq_imports_client_id", "imports", ["workspace_id", "client_import_id"], unique=True)
    op.add_column("workspaces", Column("readings", JSON, nullable=True))
    for name in ("import_id", "import_key", "import_form", "import_path"):
        op.add_column("fields", Column(name, String, nullable=True))
    op.add_column("fields", Column("made_of", JSON, nullable=True))
    op.create_index("ix_fields_import_id", "fields", ["import_id"])
    op.create_table(
        "replaced_fields",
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
        Column("replaced_by", String),
        Column("replaced_at", Float),
        Column("said", JSON),
        Column("storage", JSON),
    )
    op.create_index("ix_replaced_fields_workspace_id", "replaced_fields", ["workspace_id"])


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported")
