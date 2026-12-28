"""Files that a run no longer needs. They can be as large as the images, or larger, and nobody sees them."""
from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from cytellect_api.db import attempts, jobs, revisions
from cytellect_api.files import delete_folder
from sqlalchemy import delete, select

RECORD_BYTES = 1024 * 1024  # what a detector says about itself is smaller; planes, tables and archives are larger
# In the folder of a run: how it was started, and the planes that only it needs. A run removes them at its end, so by them one is
# found that ended together with its worker, as when the computer was switched off. The third is an empty file, for a run whose end
# could not be saved: how it was started is removed all the same, because it can hold a token.
END_NOT_SAVED = "end-not-saved"
MARKS = ("scratch", "request.json", END_NOT_SAVED)
# The correction of an outline has its job only when it is saved (cytellect_api/region_corrections.py). One that has none after so many
# seconds ended together with the API.
CORRECTION_SECONDS = 3600


def _remove(folder: Path, unneeded: Callable[[Path], bool]) -> None:
    for parent, _, names in os.walk(folder):  # a folder that is not there, or cannot be read, holds none
        for name in names:
            with suppress(OSError):  # Windows keeps a file that is still open
                if unneeded(file := Path(parent, name)):
                    file.unlink()


def _is_plane(file: Path) -> bool:
    return file.suffix in (".npy", ".tif")


def drop_planes(folder: Path) -> None:
    """Remove the planes that a detector worked on. What it says about the outlines stays, and so do the labels that a model
    itself gave."""
    _remove(folder, lambda file: _is_plane(file) and not file.name.startswith("cellpose-"))


def forget_run(attempt: Path, kind: str) -> None:
    """Of an analysis that ended without a result the small records of its detectors stay, and of any other job nothing: an export
    holds copies of the images, the outlines and the tables, and its ZIP all of them again."""
    if kind == "analysis":
        _remove(attempt / "output", lambda file: _is_plane(file) or file.stat().st_size > RECORD_BYTES)
    else:
        shutil.rmtree(attempt / "output", ignore_errors=True)
    _remove_marks(attempt)


def _remove_marks(attempt: Path) -> None:
    shutil.rmtree(attempt / "scratch", ignore_errors=True)
    for name in ("request.json", END_NOT_SAVED):
        with suppress(OSError):
            (attempt / name).unlink(missing_ok=True)


def forget_stopped_runs(store) -> None:
    """The same for the jobs that ended together with their worker, or whose end could not be saved. An import does it by itself
    (imports.py). Of a correction that stopped before it was saved nothing stays."""
    left = {path.parent.name for mark in MARKS for path in store.files.work("runs").glob(f"*/{mark}")}
    if not left:
        return
    with store.read() as conn:
        now = store.now(conn)
        stopped = conn.execute(select(attempts.c.id).outerjoin(jobs, jobs.c.id == attempts.c.job_id).where(
            attempts.c.id.in_(left), jobs.c.id.is_(None), attempts.c.created < now - CORRECTION_SECONDS).order_by(attempts.c.id)).scalars().all()
        ended = {f"runs/{name}/output": (store.files.work("runs", name), kind)  # the place that a result is recorded with
                 for name, kind in conn.execute(select(attempts.c.id, jobs.c.kind).join(jobs, jobs.c.id == attempts.c.job_id).where(
                     attempts.c.id.in_(left), jobs.c.kind != "import",
                     (jobs.c.lease != attempts.c.id) | (jobs.c.lease_until <= now))).all()}
        saved = {value for table in (jobs, revisions) for value in conn.execute(
            select(table.c.result_dir).where(table.c.result_dir.in_(ended))).scalars()}
    for name in stopped:
        delete_folder(store.files.work("runs", name))
        with store.transaction() as conn:
            conn.execute(delete(attempts).where(attempts.c.id == name))
    for output, (attempt, kind) in ended.items():
        if output in saved:
            _remove_marks(attempt)
        else:
            forget_run(attempt, kind)
