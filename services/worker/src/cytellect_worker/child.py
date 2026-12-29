"""Internal entry point; never accepts user-submitted code or shell commands."""

import os
import queue
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psutil
from cytellect_api.capacity import ended_by_full_disk
from cytellect_api.config import Settings
from cytellect_api.db import Store, jobs, workspaces
from cytellect_api.storage import read_json, write_json

from .errors import ERROR_CODES, SAFE_ERRORS, storage_code
from .main import run_analysis, run_export, run_statistics, run_table_statistics
from .supervision import SIGN, terminate_tree


def error_code(error: Exception) -> str:
    """What is saved of the error that ended a job. The text of a fault of the storage is the storage's own."""
    if (code := storage_code(error)) is not None:
        return code
    return str(error) if str(error) in ERROR_CODES | SAFE_ERRORS else "analysis_failed"


def lease_is_live(store, job, parent, parent_started):
    """Any inability to establish the lease/owner state fails closed."""
    try:
        current = store.one(jobs, id=job["id"])
        workspace = store.one(workspaces, id=job["workspace_id"])
        return bool(
            parent.is_running() and parent.create_time() == parent_started
            and current and current["state"] == "running"
            and current["lease"] == job["lease"] and current["lease_until"] > time.time()
            and store.workspace_is_live(workspace)
        )
    except Exception:
        # Never let an unhandled DB/psutil error silently kill just this thread.
        return False


def _settings(data):
    data["settings"]["data_dir"] = Path(data["settings"]["data_dir"])
    return Settings(**data["settings"])


@contextmanager
def _answers_in(answers):
    """For one job: where the answers of the GPU server are kept, or read instead of asking it (cellpose_engine.ANSWERS)."""
    if answers is None:
        yield
        return
    from cytellect_analysis.cellpose_engine import ANSWERS, ANSWERS_MODE, INTERRUPTED
    chosen = {ANSWERS: answers["folder"], ANSWERS_MODE: answers["mode"], "CYTELLECT_CELLPOSE_REMOTE_URL": answers["url"]}
    before = {name: os.environ.get(name) for name in chosen}
    os.environ.update(chosen)
    try:
        yield
    finally:
        for name, value in before.items():
            os.environ.pop(name) if value is None else os.environ.update({name: value})
    if (Path(answers["folder"]) / INTERRUPTED).exists():
        raise ValueError("worker_interrupted")


def _run_job(store, settings, job, descriptor, bundle=None, answers=None):
    """One job's handler and its status file; unknown exception text is never persisted. With a `bundle` the job reads that alone."""
    output = descriptor.parent / "output"
    try:
        from cytellect_analysis.steps import signs_go_to
        if bundle is not None:
            from .cloud.bundle_store import BundleStore
            store = BundleStore(settings, bundle)
            with signs_go_to(descriptor.parent / SIGN):
                store.files.fetch_all()
        from .figure_render import run_figure_render, run_publication_package
        handlers = {
            "figure-render": lambda: run_figure_render(store, job, output),
            "publication-package": lambda: run_publication_package(store, job, output),
            "analysis": lambda: run_analysis(store, settings, job, output),
            "statistics": lambda: run_statistics(store, job, output),
            "export": lambda: run_export(store, job, output),
            "table-statistics": lambda: run_table_statistics(store, job, output),
        }
        if job["kind"] not in handlers:
            raise ValueError("job_kind_not_allowlisted")
        from cytellect_analysis.temporary_storage import scratch_ownership_scope
        with scratch_ownership_scope(store.files.work("runs")), signs_go_to(descriptor.parent / SIGN), _answers_in(answers):
            handlers[job["kind"]]()
        if bundle is not None and store.missing:  # Also what an image was only left out for.
            raise ValueError("bundle_incomplete")
        write_json(descriptor.parent / "status.json", {"error": None})
    except Exception as exc:
        write_json(descriptor.parent / "status.json",
                   {"error": "disk_full" if ended_by_full_disk(store, exc) else error_code(exc)})


def _stop_children():
    for child in psutil.Process().children():
        terminate_tree(child.pid)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--session":
        return session(int(sys.argv[2]))
    descriptor = Path(sys.argv[1])
    data = read_json(descriptor)
    settings = _settings(data)
    store = Store.open(settings)
    from cytellect_analysis.engine import configure_bridge_cache
    configure_bridge_cache(store.files.work("engine-cache"))
    job = data["job"]
    parent = psutil.Process(int(sys.argv[2]))
    parent_started = parent.create_time()
    stopped = threading.Event()

    def watchdog():
        while not stopped.wait(0.5):
            if not lease_is_live(store, job, parent, parent_started):
                try:
                    _stop_children()
                finally:
                    os._exit(2)

    threading.Thread(target=watchdog, daemon=True).start()
    try:
        _run_job(store, settings, job, descriptor, data.get("bundle"), data.get("answers"))
    finally:
        stopped.set()


def session(parent_pid):
    """An analysis session (#317 A1): one process for successive jobs, so imports, the verified Fiji runtime and the
    Fiji JVM are set up once instead of for every job.

    Each stdin line names a job descriptor, as the one-shot child's argument does; the job runs as it would there
    and writes the same status file, then the session answers "done" on its own stdout line. A warm descriptor
    (`{"settings": ..., "warm": true}`, no job) starts the engine ahead of a run: the session answers "read" once it
    has read the descriptor (the supervisor then removes it), then "done" when the engine started or "cold" when it
    could not (`AnalysisSession.prepare`). Library output goes to devnull, so stdout carries only answers. While a job runs, the watchdog applies the one-shot child's rule
    (the job's lease, its workspace and this worker); between jobs it watches the worker alone. Either way a failed
    check stops this process and its children, and the supervisor starts a new session for the next job.
    """
    answers = os.fdopen(os.dup(1), "w", encoding="ascii", buffering=1)
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    os.close(devnull)
    parent = psutil.Process(parent_pid)
    parent_started = parent.create_time()
    current: dict[str, Any] = {"store": None, "job": None}
    # The job is checked and switched under one lock: a job answered "done" is never checked again, so the
    # publication of a finished job cannot read as a lost lease and stop the session during the next job.
    switching = threading.Lock()

    def watchdog():
        while True:
            time.sleep(0.5)
            with switching:
                job, store = current["job"], current["store"]
                try:
                    alive = parent.is_running() and parent.create_time() == parent_started
                except Exception:
                    alive = False
                if not alive or (job is not None and not lease_is_live(store, job, parent, parent_started)):
                    try:
                        _stop_children()
                    finally:
                        os._exit(2)

    threading.Thread(target=watchdog, daemon=True).start()
    lines: queue.Queue = queue.Queue()

    def read():
        for line in sys.stdin:
            lines.put(line.strip())
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    from cytellect_analysis import engine
    settings: Settings | None = None
    store: Store | None = None
    bridge = None
    try:
        while True:
            try:
                line = lines.get(timeout=5)
            except queue.Empty:
                if bridge is not None:
                    bridge.close_if_idle()
                continue
            if line is None:
                return
            if not line:
                continue
            descriptor = Path(line)
            data = read_json(descriptor)
            warm = data.get("warm") is True
            if warm:
                # The descriptor holds the settings: the supervisor removes it as soon as it has been read.
                answers.write("read\n")
                answers.flush()
            if store is None:
                settings = _settings(data)
                store = Store.open(settings)
                engine.configure_bridge_cache(store.files.work("engine-cache"))
                bridge = engine.enable_bridge_session(store.files.work("runs"), short=data.get("short_engine") is True)
                current["store"] = store
            if warm:
                # Start the engine ahead of a run (#317, SP-10): no job, no image of the workspace, nothing saved. A
                # failure is not an error of anyone's job: the session answers "cold", stays for the next job, and
                # that job starts the engine as before. Between jobs the watchdog watches the worker alone.
                assert settings is not None
                started = False
                try:
                    from cytellect_analysis.temporary_storage import scratch_ownership_scope
                    with scratch_ownership_scope(store.files.work("runs")):
                        started = engine.warm_up(settings.fiji_executable, store.files.work("runs")) is True
                except Exception:
                    started = False
                answers.write("done\n" if started else "cold\n")
                answers.flush()
                continue
            job = data["job"]
            with switching:
                current["job"] = job
            try:
                _run_job(store, settings, job, descriptor, data.get("bundle"), data.get("answers"))
            finally:
                with switching:
                    current["job"] = None
            answers.write("done\n")
            answers.flush()
    finally:
        engine.close_bridge_session()


if __name__ == "__main__":
    main()
