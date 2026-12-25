"""Planes that a run no longer needs. Each of them can be as large as the image, or larger, and nobody sees them."""
from __future__ import annotations

import shutil
from contextlib import suppress
from pathlib import Path

from cytellect_api.db import attempts, jobs, revisions
from sqlalchemy import select

PLANES = (".npy", ".tif")


def drop_planes(folder: Path) -> None:
    """Remove the planes that a detector worked on. What it says about the outlines stays, and so do the labels that a model
    itself gave."""
    for path in folder.rglob("*"):
        if path.suffix in PLANES and not path.name.startswith("cellpose-") and path.is_file():
            with suppress(OSError):  # Windows keeps a file that is still open
                path.unlink()


def forget_run(attempt: Path) -> None:
    """Of a run that ended without a result only the small records stay."""
    for path in (attempt / "output").rglob("*"):
        if path.suffix in PLANES and path.is_file():
            with suppress(OSError):
                path.unlink()
    shutil.rmtree(attempt / "scratch", ignore_errors=True)  # last: by this folder an unfinished run is found


def forget_stopped_runs(store) -> None:
    """The same for the analyses that ended together with their worker, as when the computer was switched off."""
    left = {path.parent.name for path in store.safe_path("runs").glob("*/scratch")}
    if not left:
        return
    with store.read() as conn:
        now = store.now(conn)
        ended = conn.execute(select(attempts.c.id).join(jobs, jobs.c.id == attempts.c.job_id).where(
            attempts.c.id.in_(left), jobs.c.kind == "analysis",
            (jobs.c.lease != attempts.c.id) | (jobs.c.lease_until <= now))).scalars().all()
        outputs = {store.relative_path(store.safe_path("runs", name, "output")): store.safe_path("runs", name) for name in ended}
        saved = {value for table in (jobs, revisions) for value in conn.execute(
            select(table.c.result_dir).where(table.c.result_dir.in_(outputs))).scalars()}
    for output, attempt in outputs.items():
        if output in saved:
            shutil.rmtree(attempt / "scratch", ignore_errors=True)
        else:
            forget_run(attempt)
