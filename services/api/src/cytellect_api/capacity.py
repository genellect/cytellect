"""What a workspace may still take (requirement I07).

The number of fields has no limit. What ends an addition is the disk the images are kept on and, where an operator sets
one, the size of one workspace (CYTELLECT_MAX_UPLOAD_BYTES).
"""
import errno
import sqlite3

from sqlalchemy.exc import OperationalError

# Images leave this much of the disk free. Half is for two uploads being received (each at most 256 MiB, and once more as
# the arrays read from it), half for the four analyses that run at most at once (each up to 256 MiB for an image of
# 4,096 × 4,096 px: its outlines, and the copies its detector works on).
RESERVE_BYTES = 2 * 1024**3
# An analysis, a figure or an export stops before it takes this: the database has to record what happened.
DATABASE_BYTES = 256 * 1024**2


def disk_is_full(store, reserve: int = RESERVE_BYTES) -> bool:
    """Whether less than `reserve` is left where the Store keeps its files; never for a place without an end of its own."""
    free = store.files.free()
    return free is not None and free < reserve


def ended_by_full_disk(store, error: BaseException) -> bool:
    """Whether a write failed because the disk is full: one of a file, or one of the database in the data folder. NumPy reports
    a short write without the system's number, and SQLite one of its own files as an error of reading or writing (or that it
    cannot be made): then the disk is asked. In the Web service nobody can make room on the disk of a container: there it is a
    failure like any other."""
    if not store.files.on_disk:
        return False
    if isinstance(error, OperationalError):
        code = getattr(error.orig, "sqlite_errorcode", 0) & 0xFF
        return code == sqlite3.SQLITE_FULL or (
            code in (sqlite3.SQLITE_IOERR, sqlite3.SQLITE_CANTOPEN) and disk_is_full(store, DATABASE_BYTES))
    return isinstance(error, OSError) and (
        error.errno in (errno.ENOSPC, errno.EDQUOT) or (error.errno is None and disk_is_full(store, DATABASE_BYTES)))


def _refused(code: str):
    # Imported here, so that the worker, which asks about the disk too, starts without the web code.
    from fastapi import HTTPException

    return HTTPException(413, code)


def require_disk(store) -> None:
    """Asked outside a write transaction: a disk can be slow to answer."""
    if disk_is_full(store):
        raise _refused("disk_full")


def check_room(settings, workspace, added: int) -> None:
    """The size of one workspace, where the operator limits it; asked in the transaction that counts `added` bytes."""
    if settings.max_upload_bytes is not None and workspace["bytes"] + added > settings.max_upload_bytes:
        raise _refused("workspace_limit")
