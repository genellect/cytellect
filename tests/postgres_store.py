"""Test helper: the same tests on PostgreSQL, where CYTELLECT_TEST_DATABASE_URL names a database that is for tests alone.

Each data folder gets a schema and a lock of its own, as it has a file of its own with SQLite: the tests that run at the same
time do not wait for each other. `Store(root)` and `Settings(root)` receive the address of the database with that schema, so a
child process that is handed the settings reads it, too. The first `Store` of a folder makes and migrates the schema; it is
dropped when the test that owns the folder has ended.

CYTELLECT_TEST_DATABASE_SCHEMA says how the schema is chosen: `connection` (the default) by a parameter of the connection,
`transaction` by a statement in every transaction, for a pooler that lends a connection for one transaction and passes no
parameters on. With `transaction`, the address does not hold the schema: child processes are not supported.
"""

import contextlib
import functools
import hashlib
import os
from pathlib import Path

import pytest
from alembic import command
from cytellect_api import config, db
from cytellect_api.cloud import postgres
from sqlalchemy import Engine, event
from sqlalchemy.engine import make_url

URL = os.environ.get("CYTELLECT_TEST_DATABASE_URL", "")
SCHEMA = os.environ.get("CYTELLECT_TEST_DATABASE_SCHEMA", "connection")
on_postgres = pytest.mark.skipif(not URL, reason="CYTELLECT_TEST_DATABASE_URL is not set")

PRODUCT_LOCK = "pg_advisory_xact_lock(1129927729)"
assert postgres.BEGIN_WRITE.count(PRODUCT_LOCK) == 1

_issued: set[str] = set()  # The addresses this module gave out.
_engines: dict[Path, list[Engine]] = {}  # By data folder: those of its Stores. The schema of each is ready.
_migrated: list[str] = []  # What the migrations change in an empty schema.


def schema_of(root: Path) -> str:
    return "t" + hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:24]


def address(root: Path) -> str:
    url = make_url(URL)
    if SCHEMA == "connection":
        url = url.update_query_dict({"options": f"-csearch_path={schema_of(root)}"}, append=True)
    text = url.render_as_string(hide_password=False)
    _issued.add(text)
    return text


@functools.cache
def owner() -> Engine:
    """The connection that makes and drops schemas."""
    return postgres.connect(URL)


def make(schema: str) -> None:
    """An empty schema after all migrations. They run once; the next schemas get the statements they sent, as one text."""
    with owner().begin() as conn:
        conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {schema} CASCADE")  # Of a run that was stopped.
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
        conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
        if _migrated:
            conn.exec_driver_sql(";".join(_migrated))
            return
        sent: list[str] = []

        def remember(_conn, _cursor, statement, parameters, *_):
            if not statement.lstrip().upper().startswith("SELECT"):
                assert not parameters
                sent.append(statement)

        event.listen(conn, "before_cursor_execute", remember)
        migration = db.migrations()
        migration.attributes["connection"] = conn
        command.upgrade(migration, "head")
        event.remove(conn, "before_cursor_execute", remember)
    _migrated[:] = sent


def drop(folder: Path | None = None) -> None:
    """Close what the Stores of the data folders in `folder` hold, and drop their schemas; without a folder, all."""
    for root in [root for root in _engines if folder is None or root.is_relative_to(folder)]:
        for engine in _engines.pop(root):
            engine.dispose()
        with owner().begin() as conn:
            conn.exec_driver_sql(f"SET LOCAL lock_timeout = '10s'; DROP SCHEMA {schema_of(root)} CASCADE")


def install() -> None:
    opened, checked = db.Store.__init__, config.Settings.__post_init__

    @functools.wraps(opened)
    def init(self, root, *, database_url="", **arguments):
        if database_url and database_url not in _issued:
            return opened(self, root, database_url=database_url, **arguments)
        root = Path(root).resolve()
        first = root not in _engines
        if first:
            make(schema_of(root))
            _engines[root] = []
        opened(self, root, database_url=address(root), **arguments)
        self._begin_write = self._begin_write.replace(PRODUCT_LOCK, f"pg_advisory_xact_lock({int(schema_of(root)[1:16], 16)})")
        _engines[root].append(self.engine)
        if SCHEMA == "transaction":
            event.listen(self.engine, "begin", lambda conn: conn.exec_driver_sql(
                f"SET LOCAL search_path TO {schema_of(root)}"))
        # What a Store does at its start with SQLite, and `cytellect cloud migrate` in the Web service.
        self._activate_retention_mode()

    @functools.wraps(checked)
    def settled(self):
        checked(self)
        if not self.database_url or self.database_url in _issued:
            object.__setattr__(self, "database_url", address(self.data_dir))

    db.Store.__init__, config.Settings.__post_init__ = init, settled


def remove_all() -> None:
    with contextlib.suppress(Exception):  # The end of the run: what is left is dropped by the next run of the same folder.
        drop()
    owner().dispose()
