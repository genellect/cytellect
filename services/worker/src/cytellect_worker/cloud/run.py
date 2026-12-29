"""Does one job with nothing but its bundle: in a database and a folder of its own, by the code that runs the jobs of a PC."""

import os
import shutil
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil
from cytellect_analysis.temporary_storage import JOURNAL, reap_owned_temporaries, scratch_ownership_scope
from cytellect_api.config import Settings
from cytellect_api.db import Store, jobs, meta, uid, workspaces
from cytellect_api.outcomes import attempt_outcome
from sqlalchemy import insert, update

from ..supervision import execute
from .bundle_store import FOLDER

DAY = 86400.0


@dataclass(frozen=True)
class Ended:
    error: str | None
    output: Path | None  # The folder of the result, which stays until the next job.
    outcome: dict[str, Any] | None  # cytellect_api.outcomes
    peak_rss_mb: int


def _begin(store: Store, work: Mapping[str, Any]) -> dict[str, Any]:
    """The rows of this job, and none of the one before. Its workspace is alive here whatever the service says: that is asked there, with
    each heartbeat."""
    now, known = time.time(), {table.name: table for table in meta.sorted_tables}
    with store.transaction() as conn:
        for table in reversed(meta.sorted_tables):
            if table.name != "retention_policy":
                conn.execute(table.delete())
        for name, rows in work["rows"].items():
            conn.execute(insert(known[name]), [dict(row) for row in rows])
        conn.execute(update(workspaces).values(deleted=False, expires=now + DAY))
        lease = uid()
        conn.execute(update(jobs).where(jobs.c.id == work["job"]).values(state="running", lease=lease, lease_until=now + 60, result_dir=None, error=None))
    job = store.one(jobs, id=work["job"])
    assert job is not None
    return dict(job)


def _keep_only(root: Path, work: Mapping[str, Any]) -> None:
    """Of the files that came before, those that this job needs as well. Nothing of another workspace stays. The engine that a session
    keeps running has its folder among the attempts: that one stays, with the journal that names and locks it (temporary_storage.py)."""
    wanted, folder = {root / FOLDER / file["path"] for file in work["files"]}, root / FOLDER
    shutil.rmtree(folder / "arrays", ignore_errors=True)
    for path in [path for path in folder.rglob("*") if path.is_file() and path not in wanted]:
        path.unlink()
    runs = root / "runs"
    with scratch_ownership_scope(runs):
        reap_owned_temporaries(runs)  # Of engines that have ended.
    journals = {path for path in runs.glob("*") if JOURNAL.fullmatch(path.name)}
    running = tuple(f"-{path.name.removeprefix('.cytellect-scratch-')[:8]}" for path in journals)
    for path in [path for path in runs.glob("*") if path not in journals and not (running and path.name.endswith(running))]:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)


def settings_of(root: Path, seconds: int, memory_mb: int) -> Settings:
    return Settings(root, fiji_executable=os.environ.get("CYTELLECT_FIJI_EXECUTABLE", ""), job_timeout_seconds=seconds, worker_memory_mb=memory_mb)


def run_bundle(root: Path, work: Mapping[str, Any], session: Any = None, cancel: threading.Event | None = None, memory_mb: int = 4096) -> Ended:
    """`work`: the number of the `job`, its `rows`, `files`, `absent_rows` and `absent_files` (cytellect_api.cloud.bundle), each file with the
    `url` where it is and with `codec`, `bytes` and `sha256`, and `run_seconds`. `cancel`: once it is set, the job is stopped."""
    settings = settings_of(root, work["run_seconds"], memory_mb)
    store = Store(root, database_url=settings.database_url)  # None in a container: a file of its own.
    _keep_only(root, work)
    job = _begin(store, work)
    ended, peak = threading.Event(), [0]

    def watch() -> None:
        while not ended.wait(0.25):
            if cancel is not None and cancel.is_set():
                with store.transaction() as conn:  # Its heartbeat finds it so, within a second.
                    conn.execute(update(jobs).where(jobs.c.id == job["id"], jobs.c.state == "running").values(state="cancelled"))
                return
            used = 0
            for process in psutil.Process().children(recursive=True):
                try:
                    used += process.memory_info().rss
                except psutil.Error:
                    pass  # It has just ended.
            peak[0] = max(peak[0], used)

    watching = threading.Thread(target=watch, daemon=True)
    watching.start()
    try:
        execute(store, settings, job, session, extra={"bundle": {name: work[name] for name in ("files", "absent_rows", "absent_files")}})
    finally:
        ended.set()
        watching.join()
    done = store.one(jobs, id=job["id"])
    if done is None or done["state"] != "succeeded":
        cancelled = cancel is not None and cancel.is_set()
        return Ended("job_cancelled_or_lease_lost" if cancelled or done is None else done["error"] or "worker_process_failed", None, None, peak[0] // 1024**2)
    output = store.files.work("runs", job["lease"], "output")
    return Ended(None, output, attempt_outcome(job, output), peak[0] // 1024**2)
