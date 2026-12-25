"""The commands of the Web service: `cytellect cloud …`."""

import argparse
import json
import os
import sys
import time

from sqlalchemy import Connection, select

from ..config import is_cloud_database, require_settings, runtime_from_env
from ..db import migrations, retention_policy
from . import postgres

DIRECT_URL = "CYTELLECT_DATABASE_DIRECT_URL"
RETENTION_MODE = "CYTELLECT_WORKSPACE_RETENTION_MODE"


class OtherRetention(RuntimeError):
    """The database says otherwise how long workspaces stay. The text names the two modes, and nothing of the address."""


def prepare_database(conn: Connection, retention_mode: str) -> dict[str, str | None]:
    """In the transaction of `conn`: bring the database to this version, and record how long its workspaces stay, `ttl` or
    `manual`. The database's version before and after. A recorded policy is never changed. Where it is another one, this fails:
    the API of this environment could not write there (Store.transaction)."""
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
    # The same check as that of the API. Outside the Web service this prepares a developer's own database, or that of the tests,
    # whose connection is not encrypted.
    in_service = runtime_from_env() == "cloud"
    require_settings({DIRECT_URL: is_cloud_database if in_service else lambda *_: True,
                      RETENTION_MODE: lambda value, _: value in ("ttl", "manual")})
    try:
        print(json.dumps(migrate(os.environ[DIRECT_URL], os.environ[RETENTION_MODE])))
        return 0
    except OtherRetention as error:
        print(f"cloud_migrate_failed: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        # The text of the error can hold the address: only its name, and the database's code where it answered.
        state = getattr(getattr(error, "orig", None), "sqlstate", None)
        print(f"cloud_migrate_failed: {type(error).__name__} {state or ''}".rstrip(), file=sys.stderr)
        return 1
