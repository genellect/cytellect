"""The commands of the Web service: `cytellect cloud …`."""

import argparse
import json
import os
import sys
import time

from sqlalchemy import Connection, select

from ..config import is_cloud_database
from ..db import migrations, retention_policy
from . import postgres

DIRECT_URL = "CYTELLECT_DATABASE_DIRECT_URL"
RETENTION_MODE = "CYTELLECT_WORKSPACE_RETENTION_MODE"


class OtherRetention(RuntimeError):
    """The database says otherwise how long workspaces stay. The text names the two modes, and nothing of the address."""


def prepare_database(conn: Connection, retention_mode: str) -> dict[str, str | None]:
    """In the transaction of `conn`: bring the database to this version, and record how long its workspaces stay, `ttl` or
    `manual`. The database's version before and after. A recorded policy is never changed. Where it is another one, this fails:
    a `ttl` API would be refused at every write of a `manual` database (Store.transaction)."""
    from alembic import command
    from alembic.runtime.migration import MigrationContext

    versions = MigrationContext.configure(conn)
    before = versions.get_current_revision()
    migration = migrations()
    migration.attributes["connection"] = conn
    command.upgrade(migration, "head")
    recorded = conn.execute(select(retention_policy.c.mode).where(retention_policy.c.id == 1)).scalar()
    if recorded is None:
        conn.execute(retention_policy.insert().values(id=1, mode=retention_mode, activated=time.time()))
    elif recorded != retention_mode:
        raise OtherRetention(f"the database records the retention mode {recorded}, {RETENTION_MODE} is {retention_mode}")
    return {"before": before, "after": versions.get_current_revision()}


def migrate(url: str, retention_mode: str) -> dict[str, str | None]:
    """Prepare the database at `url`, all of it or nothing. A second run that waits for this one finds nothing to do."""
    engine = postgres.connect(url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(postgres.BEGIN_WRITE)
            conn.exec_driver_sql("SET LOCAL statement_timeout = '15min'")
            return prepare_database(conn, retention_mode)
    finally:
        engine.dispose()


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="cytellect cloud")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help=f"Prepare the database at {DIRECT_URL} for this version and {RETENTION_MODE}")
    parser.parse_args(arguments)
    url, retention_mode = os.environ.get(DIRECT_URL, ""), os.environ.get(RETENTION_MODE, "")
    # The image of the Web service names the runtime. A developer's own database, and that of the tests, has no encryption.
    in_service = os.environ.get("CYTELLECT_RUNTIME") == "cloud"
    for name, value, fits in (
            (DIRECT_URL, url, not in_service or is_cloud_database(url, os.environ.get("CYTELLECT_ENVIRONMENT", ""))),
            (RETENTION_MODE, retention_mode, retention_mode in ("ttl", "manual"))):
        if not value or not fits:
            print(f"cloud_setting_{'invalid' if value else 'missing'}: {name}", file=sys.stderr)
            return 1
    try:
        print(json.dumps(migrate(url, retention_mode)))
        return 0
    except OtherRetention as error:
        print(f"cloud_migrate_failed: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        # The text of the error can hold the address: only its name, and the database's code where it answered.
        state = getattr(getattr(error, "orig", None), "sqlstate", None)
        print(f"cloud_migrate_failed: {type(error).__name__} {state or ''}".rstrip(), file=sys.stderr)
        return 1
