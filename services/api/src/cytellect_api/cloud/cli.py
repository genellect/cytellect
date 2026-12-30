"""The commands of the Web service: `cytellect cloud …`."""

import argparse
import contextlib
import json
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import replace

from fastapi import HTTPException
from sqlalchemy import Connection, select

from ..config import Settings, is_cloud_database, require_settings, runtime_from_env
from ..db import Store, events, meta, migrations, retention_policy, uid
from . import ledger, postgres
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


def check_start(settings: Settings) -> None:
    """All that the API checks when it starts, by the same code."""
    from ..app import create_app

    create_app(settings)


class TakenBack(Exception):
    """Ends the transaction of a row that is not to stay."""


def check_database(settings: Settings) -> None:
    """Whether this version finds the schema and the retention policy that it needs, and may read and change every table."""
    store = Store.open(settings)
    refused, _ = readiness(settings, store)
    if refused:
        raise NotReady(refused)
    with contextlib.suppress(TakenBack), store.transaction() as conn:
        # The policy is written by the migration alone.
        names = [table.name for table in meta.sorted_tables if table is not retention_policy]
        if settings.database_url and conn.exec_driver_sql(postgres.RIGHTS_MISSING, (names,)).scalar_one():
            raise NotReady("database_rights_missing")
        conn.execute(events.insert().values(id=uid(), kind="check", created=store.now(conn), data={}))
        raise TakenBack


def check_direct(settings: Settings) -> None:
    """The same at the address that the jobs use, `migrate` for one, which has to lead to the database of the API."""
    if not settings.database_url:  # SQLite, in the tests.
        return
    direct = replace(settings, database_url=os.environ[DIRECT_URL])
    check_database(direct)
    store, other = Store.open(settings), Store.open(direct)
    with store.transaction() as conn, other.read() as asked:
        process: int = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
        if not asked.exec_driver_sql(postgres.HOLDS_THE_LOCK, (process,)).scalar_one():
            raise NotReady("other_database")


def check_workers(settings: Settings) -> None:
    """Whether the analysis containers are placed, and this environment may ask for them. None is started."""
    from .spawner import spawner_of

    spawner = spawner_of(settings)
    if spawner is None:
        raise NotReady("modal_token_missing")
    spawner.check()  # type: ignore[attr-defined]


# What `check` asks, in this order. `--skip-workers` leaves out the part of that name, where there is one.
CHECKS: tuple[tuple[str, Callable[[Settings], None]], ...] = (
    ("settings", check_start), ("database", check_database), ("direct_database", check_direct), ("workers", check_workers))
# Another writer can hold the lock for longer than the 10 seconds that a try waits. That is no fault of the settings.
BUSY_TRIES = 3


def described(error: Exception) -> str:
    """What may be shown of an error. The text of another one can hold the address or a row: only its name, and the database's
    code where it answered."""
    if isinstance(error, NotReady):
        return str(error)
    if isinstance(error, HTTPException):
        return str(error.detail)
    # The API ends its start with a code of ours, `fast_path_unknown`, and can say after a colon where.
    if isinstance(error, (ValueError, RuntimeError)) and (code := re.match(r"[a-z]+(_[a-z]+)+(?=:|$)", str(error))):
        return code[0]
    state = getattr(getattr(error, "orig", None), "sqlstate", None)
    return f"{type(error).__name__} {state or ''}".rstrip()


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="cytellect cloud")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help=f"Prepare the database at {DIRECT_URL} for this version and {RETENTION_MODE}")
    asked = commands.add_parser("check", help="Whether this version works with the settings of its environment. Nothing stays")
    asked.add_argument("--skip-workers", action="store_true", help="Before the analysis containers of this version are placed")
    bill = commands.add_parser("ledger", help="What the analysis containers of a month have cost, to be compared with the provider's bill")
    bill.add_argument("--month", required=True, type=month, help="Such as 2027-01, in UTC")
    chosen = parser.parse_args(arguments)
    if chosen.command == "ledger":
        return show_ledger(chosen.month)
    return check(skip_workers=chosen.skip_workers) if chosen.command == "check" else run_migrate()


def month(text: str) -> str:
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", text):
        raise argparse.ArgumentTypeError("a month is written as 2027-01")
    return text


def show_ledger(chosen: str) -> int:
    settings = in_service()
    try:
        with Store.open(settings).read() as conn:
            rows = ledger.of_month(conn, chosen)
    except Exception as error:
        print(f"cloud_ledger_failed: {described(error)}", file=sys.stderr)
        return 1
    print(json.dumps({"month": chosen, "prices_checked": ledger.UNIT_PRICES_CHECKED, "rows": rows}))
    return 0


def in_service() -> Settings:
    settings = Settings.from_env()  # Refuses what the service cannot start with.
    if settings.runtime != "cloud":
        raise ValueError("cloud_setting_invalid: CYTELLECT_RUNTIME")
    return settings


def require_direct_url() -> None:
    """The same check as that of the API's address. Outside the Web service this is a developer's own database, or that of the
    tests, whose connection is not encrypted."""
    in_service = runtime_from_env() == "cloud"
    require_settings({DIRECT_URL: is_cloud_database if in_service else lambda *_: True})


def check(*, skip_workers: bool) -> int:
    settings = in_service()
    require_direct_url()
    passed: dict[str, str] = {}
    for name, ask in CHECKS:
        if name == "workers" and skip_workers:
            continue
        for left in reversed(range(BUSY_TRIES)):
            try:
                ask(settings)
                break
            except Exception as error:
                reason = described(error)
                if left and reason == "busy_try_again":
                    continue
                print(f"cloud_check_failed: {name}: {reason}", file=sys.stderr)
                return 1
        passed[name] = "ok"
    print(json.dumps(passed))
    return 0


def run_migrate() -> int:
    require_direct_url()
    require_settings({RETENTION_MODE: lambda value, _: value in ("ttl", "manual")})
    try:
        print(json.dumps(migrate(os.environ[DIRECT_URL], os.environ[RETENTION_MODE])))
        return 0
    except Exception as error:
        print(f"cloud_migrate_failed: {described(error)}", file=sys.stderr)
        return 1
