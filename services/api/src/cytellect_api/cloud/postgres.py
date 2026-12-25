"""How the Store uses PostgreSQL. db.py imports this module only where the settings hold the address of a database."""

import contextlib
import json
from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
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
# The lock was not free in time, too many connections, and a database that is stopping or starting.
BUSY = frozenset({"55P03", "53300", "57P01", "57P02", "57P03"})


def connect(url: str) -> Engine:
    """The pool of connections; the first is opened when it is needed. A pooler does not know the statements that another
    connection prepared (prepare_threshold). An error leaves out the values of its statement (hide_parameters); what the server
    itself says of it can still hold a row, so the text of an error is logged nowhere."""
    return create_engine(
        url, pool_size=5, max_overflow=5, pool_timeout=10, pool_pre_ping=True, pool_recycle=300, hide_parameters=True,
        connect_args={"prepare_threshold": None, "connect_timeout": 10},
        json_serializer=lambda value: json.dumps(clean(value), allow_nan=False),
    )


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
