"""How the Store uses PostgreSQL. db.py imports this module only where the settings hold the address of a database."""

import contextlib
import json
from collections.abc import Iterator
from contextvars import ContextVar
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import OperationalError, TimeoutError

from ..db import CommitUnanswered
from ..storage import clean

# Every writer of the service takes the one lock 'CYT1', as SQLite's writers take the file's. It ends with the transaction, so
# a pooler that lends a connection for one transaction can stand in between. The limits keep one writer from holding the
# others up. Sent as one text: one round trip.
BEGIN_WRITE = ("SET LOCAL lock_timeout = '10s'; SET LOCAL statement_timeout = '30s'; "
               "SET LOCAL idle_in_transaction_session_timeout = '30s'; SELECT pg_advisory_xact_lock(1129927729)")
BEGIN_READ = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
NOW = "SELECT extract(epoch from clock_timestamp())::float8"
# Whether a write would be taken, asked without one: not by a database that is set to read only, as a provider does when its disk is
# nearly full, not by a replica, and not from a role that may only read.
WRITABLE = ("SELECT current_setting('default_transaction_read_only') = 'off' AND NOT pg_is_in_recovery() "
            "AND has_table_privilege('workspaces', 'INSERT')")
# Of the tables with these names, how many rights this role lacks to read and change them.
RIGHTS_MISSING = ("SELECT count(*) FROM unnest(%s::text[]) AS a(name), unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE']) AS b(kind) "
                  "WHERE NOT has_table_privilege(name, kind)")
# Whether the process with this number holds a writer's lock in the database that is asked.
HOLDS_THE_LOCK = ("SELECT EXISTS (SELECT FROM pg_locks WHERE locktype = 'advisory' AND granted AND pid = %s AND database = "
                  "(SELECT oid FROM pg_database WHERE datname = current_database()))")
# The lock was not free in time, too many connections, and a database that is stopping or starting.
BUSY = frozenset({"55P03", "53300", "57P01", "57P02", "57P03"})
_PATIENCE: ContextVar[float | None] = ContextVar("cytellect_database_patience", default=None)


@contextlib.contextmanager
def patience(seconds: float) -> Iterator[None]:
    """Within it, nobody waits longer than this for a new connection or for the answer to a statement. Elsewhere connect() limits the
    first, and nothing the second: the limits above are the server's own, and end nothing where it is silent."""
    token = _PATIENCE.set(seconds)
    try:
        yield
    finally:
        _PATIENCE.reset(token)


def connect(url: str) -> Engine:
    """The pool of connections; the first is opened when it is needed. A pooler does not know the statements that another
    connection prepared (prepare_threshold). An error leaves out the values of its statement (hide_parameters); what the server
    itself says of it can still hold a row, so the text of an error is logged nowhere."""
    import psycopg

    class Connection(psycopg.Connection):
        def wait(self, gen: Any, *arguments: Any, **options: Any) -> Any:
            seconds = _PATIENCE.get()
            if seconds is None:
                return super().wait(gen, *arguments, **options)
            try:
                return super().wait(gen, timeout=seconds)
            except psycopg.OperationalError as error:
                # A late answer would be taken for that of the next statement. The pool replaces a connection that is closed.
                if error.sqlstate is None:
                    self.pgconn.finish()
                raise

    def opened(_dialect: Any, _record: Any, arguments: list[Any], options: dict[str, Any]) -> Connection:
        seconds = _PATIENCE.get()
        return Connection.connect(*arguments, **options if seconds is None else {**options, "connect_timeout": seconds})

    engine = create_engine(
        url, pool_size=5, max_overflow=5, pool_timeout=10, pool_pre_ping=True, pool_recycle=300, hide_parameters=True,
        connect_args={"prepare_threshold": None, "connect_timeout": 10},
        json_serializer=lambda value: json.dumps(clean(value), allow_nan=False),
    )
    event.listen(engine, "do_connect", opened)
    return engine


def _unavailable(error: OperationalError) -> bool:
    """Without a state, no server answered. Class 08: the connection broke."""
    state = getattr(error.orig, "sqlstate", None)
    return state is None or state in BUSY or state.startswith("08")


@contextlib.contextmanager
def commit() -> Iterator[None]:
    """Around COMMIT: where the connection ends before its answer, the rows may be saved."""
    try:
        yield
    except OperationalError as error:
        if not _unavailable(error):
            raise
        raise CommitUnanswered from None


@contextlib.contextmanager
def busy() -> Iterator[None]:
    """Around the wait for a connection and for the lock: where it ends without them, the answer to the request is 503."""
    try:
        yield
        return
    except TimeoutError:
        pass
    except OperationalError as error:
        if not _unavailable(error):
            raise
    from fastapi import HTTPException

    raise HTTPException(503, "busy_try_again")


def other_policy() -> Exception:
    """Of a write to a database that says otherwise than this process how long workspaces stay: that of another environment."""
    from fastapi import HTTPException

    return HTTPException(503, "service_read_only")
