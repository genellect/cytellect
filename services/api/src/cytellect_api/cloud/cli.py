"""The commands of the Web service: `cytellect cloud …`."""

import argparse
import json
import os
import sys
import time

from . import postgres

DIRECT_URL = "CYTELLECT_DATABASE_DIRECT_URL"


def migrate(url: str) -> dict[str, str | None]:
    """Bring the database to this version in one transaction, all of it or nothing, and record that workspaces stay until they
    are deleted. The database's version before and after. A second run that waits for this one finds nothing to do."""
    from alembic import command
    from alembic.runtime.migration import MigrationContext
    from sqlalchemy import select

    from ..db import migrations, retention_policy

    engine = postgres.connect(url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(postgres.BEGIN_WRITE)
            conn.exec_driver_sql("SET LOCAL statement_timeout = '15min'")
            versions = MigrationContext.configure(conn)
            before = versions.get_current_revision()
            migration = migrations()
            migration.attributes["connection"] = conn
            command.upgrade(migration, "head")
            if conn.execute(select(retention_policy.c.id).where(retention_policy.c.id == 1)).first() is None:
                conn.execute(retention_policy.insert().values(id=1, mode="manual", activated=time.time()))
            return {"before": before, "after": versions.get_current_revision()}
    finally:
        engine.dispose()


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="cytellect cloud")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help=f"Prepare the database at {DIRECT_URL} for this version")
    parser.parse_args(arguments)
    url = os.environ.get(DIRECT_URL, "")
    if not url:
        print(f"cloud_setting_missing: {DIRECT_URL}", file=sys.stderr)
        return 1
    try:
        print(json.dumps(migrate(url)))
        return 0
    except Exception as error:
        # The text of the error can hold the address: only its name, and the database's code where it answered.
        state = getattr(getattr(error, "orig", None), "sqlstate", None)
        print(f"cloud_migrate_failed: {type(error).__name__} {state or ''}".rstrip(), file=sys.stderr)
        return 1
