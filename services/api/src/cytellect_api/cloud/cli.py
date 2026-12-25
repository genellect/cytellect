"""The commands of the Web service: `cytellect cloud …`."""

import argparse
import contextlib
import json
import os
import sys
import time
from collections.abc import Callable

from fastapi import HTTPException
from sqlalchemy import Connection, select

from ..config import Settings, is_cloud_database
from ..db import Store, events, migrations, retention_policy, uid
from . import postgres
from .app import readiness

DIRECT_URL = "CYTELLECT_DATABASE_DIRECT_URL"
RETENTION_MODE = "CYTELLECT_WORKSPACE_RETENTION_MODE"


class NotReady(RuntimeError):
    """The text may be shown: it holds nothing of an address, a key or a row."""


class OtherRetention(NotReady):
    """The database says otherwise how long workspaces stay."""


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


class TakenBack(Exception):
    """Ends the transaction of a row that is not to stay."""


def check_database(settings: Settings) -> None:
    """Whether this version finds the schema and the retention policy that it needs, and may write."""
    store = Store.open(settings)
    refused, _ = readiness(settings, store)
    if refused:
        raise NotReady(refused)
    with contextlib.suppress(TakenBack), store.transaction() as conn:
        conn.execute(events.insert().values(id=uid(), kind="check", created=store.now(conn), data={}))
        raise TakenBack


# What `check` asks, in this order. `--skip-workers` leaves out the part of that name, where there is one.
CHECKS: tuple[tuple[str, Callable[[Settings], None]], ...] = (("database", check_database),)


def described(error: Exception) -> str:
    """What may be shown of an error. The text of another one can hold the address or a row: only its name, and the database's
    code where it answered."""
    if isinstance(error, NotReady):
        return str(error)
    if isinstance(error, HTTPException):
        return str(error.detail)
    state = getattr(getattr(error, "orig", None), "sqlstate", None)
    return f"{type(error).__name__} {state or ''}".rstrip()


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="cytellect cloud")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help=f"Prepare the database at {DIRECT_URL} for this version and {RETENTION_MODE}")
    asked = commands.add_parser("check", help="Whether this version works with the settings of its environment. Nothing stays")
    asked.add_argument("--skip-workers", action="store_true", help="Before the analysis containers of this version are placed")
    chosen = parser.parse_args(arguments)
    return check(skip_workers=chosen.skip_workers) if chosen.command == "check" else run_migrate()


def check(*, skip_workers: bool) -> int:
    settings = Settings.from_env()
    if settings.runtime != "cloud":
        raise ValueError("cloud_setting_invalid: CYTELLECT_RUNTIME")
    passed = {"settings": "ok"}  # start.py has checked them.
    for name, ask in CHECKS:
        if name == "workers" and skip_workers:
            continue
        try:
            ask(settings)
        except Exception as error:
            print(f"cloud_check_failed: {name}: {described(error)}", file=sys.stderr)
            return 1
        passed[name] = "ok"
    print(json.dumps(passed))
    return 0


def run_migrate() -> int:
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
    except Exception as error:
        print(f"cloud_migrate_failed: {described(error)}", file=sys.stderr)
        return 1
