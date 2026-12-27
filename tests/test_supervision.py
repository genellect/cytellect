"""Failure injection at process/DB boundaries; no scientific data or engine mocks."""
import subprocess
import sys
import time
from dataclasses import replace
from types import SimpleNamespace

import psutil
import pytest
from cytellect_api.cloud.outputs import KINDS
from cytellect_api.config import Settings
from cytellect_api.db import Store, attempts, jobs, revisions, uid, workspaces
from cytellect_worker.child import lease_is_live
from cytellect_worker.leftovers import END_NOT_SAVED, drop_planes, forget_stopped_runs
from cytellect_worker.main import cleanup
from cytellect_worker.supervision import SIGN, execute
from sqlalchemy import update


def ended(pid):
    """Whether a process no longer runs. It may disappear between two questions about it, so this is only one."""
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


def queued(tmp_path):
    settings = Settings(tmp_path)
    store = Store(tmp_path)
    wid, rid, jid = uid(), uid(), uid()
    with store.transaction() as conn:
        conn.execute(workspaces.insert().values(id=wid, owner=uid(), title="unit-test", created=time.time(), expires=time.time()+86400, deleted=False, bytes=0))
        conn.execute(revisions.insert().values(id=rid, workspace_id=wid, config={}, state="queued", created=time.time()))
        conn.execute(jobs.insert().values(id=jid, workspace_id=wid, revision_id=rid, kind="analysis", state="queued", payload={}, created=time.time(), attempts=0))
    return store, settings, store.claim()


def test_launch_failure_is_sanitized_and_request_removed(tmp_path, monkeypatch):
    store, settings, job = queued(tmp_path)

    def broken_launch(*args, **kwargs):
        raise OSError("private-path-and-experiment-must-never-be-recorded")

    monkeypatch.setattr(subprocess, "Popen", broken_launch)
    assert execute(store, settings, job)
    saved = store.one(jobs, id=job["id"])
    assert saved["state"] == "failed"
    assert saved["error"] == "worker_process_start_failed"
    assert saved["lease_until"] == 0 and saved["result_dir"] is None
    assert not store.safe_path("runs", job["lease"], "request.json").exists()


@pytest.mark.parametrize(("isolated", "flag"), [(False, "-E"), (True, "-I")])
def test_analysis_child_keeps_the_workers_python_isolation(tmp_path, monkeypatch, isolated, flag):
    """The Store package's Python is not a virtual environment: without -I the child reads user packages."""
    store, settings, job = queued(tmp_path)
    launched = []

    def launch(args, **kwargs):
        launched.append(args[:4])
        raise OSError("not started")

    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.setattr(sys, "flags", SimpleNamespace(isolated=isolated, ignore_environment=True))
    assert execute(store, settings, job)
    assert launched == [[sys.executable, "-B", flag, "-m"]]


def sleeping_process(monkeypatch):
    original = subprocess.Popen
    launched = []

    def launch(*args, **kwargs):
        # Keep the production session, handles and no-output flags. Only the task
        # is a real bounded sleeping process, avoiding incidental analysis speed.
        process = original([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
        launched.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", launch)
    return launched


def test_parent_db_heartbeat_error_stops_real_child_before_releasing_lease(tmp_path, monkeypatch):
    store, settings, job = queued(tmp_path)
    launched = sleeping_process(monkeypatch)

    def unavailable(_):
        raise OSError("private-db-location")

    monkeypatch.setattr(store, "heartbeat", unavailable)
    assert execute(store, settings, job)
    assert len(launched) == 1 and launched[0].poll() is not None
    saved = store.one(jobs, id=job["id"])
    assert saved["error"] == "worker_supervision_failed" and saved["lease_until"] == 0
    assert not store.safe_path("runs", job["lease"], "request.json").exists()


def test_continuing_db_outage_cannot_keep_child_or_descriptor_alive(tmp_path, monkeypatch):
    store, settings, job = queued(tmp_path)
    launched = sleeping_process(monkeypatch)

    def unavailable_transaction():
        raise OSError("private-db-location")

    def unavailable(_):
        monkeypatch.setattr(store, "transaction", unavailable_transaction)
        raise OSError("private-db-location")

    monkeypatch.setattr(store, "heartbeat", unavailable)
    assert not execute(store, settings, job)
    assert launched[0].poll() is not None
    assert not store.safe_path("runs", job["lease"], "request.json").exists()
    assert store.one(jobs, id=job["id"])["result_dir"] is None


def ttl_workspace_is_live(record):
    # Store.workspace_is_live under the default TTL retention.
    return bool(record and not record["deleted"] and record["expires"] > time.time())


@pytest.mark.parametrize("failure", ["db", "parent", "lease", "cancelled", "deleted", "expired", "workspace_expired"])
def test_child_watchdog_fails_closed_on_unverifiable_lease(failure):
    job = {"id": "job", "workspace_id": "workspace", "lease": "lease"}
    current = {"state": "running", "lease": "lease", "lease_until": time.time()+60}
    workspace = {"deleted": False, "expires": time.time()+86400}
    parent = SimpleNamespace(is_running=lambda: True, create_time=lambda: 1)
    if failure == "parent":
        parent.create_time = lambda: 2
    if failure == "lease":
        current["lease"] = "successor"
    if failure == "cancelled":
        current["state"] = "cancelled"
    if failure == "deleted":
        workspace["deleted"] = True
    if failure == "expired":
        current["lease_until"] = 0
    if failure == "workspace_expired":
        workspace["expires"] = 0

    def one(table, **kwargs):
        if failure == "db":
            raise OSError("private-db-location")
        return current if table is jobs else workspace

    assert not lease_is_live(SimpleNamespace(one=one, workspace_is_live=ttl_workspace_is_live), job, parent, 1)


def test_child_watchdog_accepts_only_current_live_owner_and_lease():
    job = {"id": "job", "workspace_id": "workspace", "lease": "lease"}
    current = {"state": "running", "lease": "lease", "lease_until": time.time()+60}
    store = SimpleNamespace(one=lambda table, **kwargs: current if table is jobs else {"deleted": False, "expires": time.time()+86400},
                            workspace_is_live=ttl_workspace_is_live)
    parent = SimpleNamespace(is_running=lambda: True, create_time=lambda: 1)
    assert lease_is_live(store, job, parent, 1)


def test_cancel_stops_observed_descendant_process(tmp_path, monkeypatch):
    store, settings, job = queued(tmp_path)
    original = subprocess.Popen
    marker = tmp_path / "descendant.pid"
    code = "import subprocess,sys,time,pathlib; p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); pathlib.Path(sys.argv[1]).write_text(str(p.pid)); time.sleep(60)"
    launched = []

    def launch(*args, **kwargs):
        process = original([sys.executable, "-c", code, str(marker)], **kwargs)
        launched.append(process)
        return process

    ticks = 0

    def heartbeat(_):
        nonlocal ticks
        ticks += 1
        return ticks == 1

    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr(store, "heartbeat", heartbeat)
    assert execute(store, settings, job)
    assert launched[0].poll() is not None and marker.exists()
    pid = int(marker.read_text())
    assert ended(pid)
    assert store.one(jobs, id=job["id"])["error"] == "job_cancelled_or_lease_lost"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX session/process-group guarantee; Windows uses observed process tree")
def test_posix_reaps_descendant_when_direct_child_exits_first(tmp_path, monkeypatch):
    store, settings, job = queued(tmp_path)
    original = subprocess.Popen
    marker = tmp_path / "orphan.pid"
    code = "import subprocess,sys,pathlib; p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); pathlib.Path(sys.argv[1]).write_text(str(p.pid))"

    def launch(*args, **kwargs):
        return original([sys.executable, "-c", code, str(marker)], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", launch)
    assert execute(store, settings, job)
    pid = int(marker.read_text())
    deadline = time.monotonic() + 3
    while not ended(pid) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert ended(pid)
    assert store.one(jobs, id=job["id"])["error"] == "worker_process_failed"


def test_generic_child_failure_is_reported_as_analysis_failed_not_supervision_failure(tmp_path, monkeypatch):
    store, settings, job = queued(tmp_path)
    original = subprocess.Popen
    code = ("import json,pathlib,sys; d=pathlib.Path(sys.argv[1]);"
            "(d.parent/'status.json').write_text(json.dumps({'error':'analysis_failed'}))")

    def launch(args, **kwargs):
        # The descriptor is the next-to-last argument, after any interpreter flags.
        return original([sys.executable, "-c", code, args[-2]], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", launch)
    assert execute(store, settings, job)
    assert store.one(jobs, id=job["id"])["error"] == "analysis_failed"


@pytest.mark.parametrize("steps,error", [(12, "analysis_failed"), (2, "job_time_limit")])
def test_a_job_may_take_long_and_is_ended_when_no_step_of_it_is_done(tmp_path, monkeypatch, steps, error):
    store, settings, job = queued(tmp_path)
    original = subprocess.Popen
    code = ("import json,pathlib,sys,time; folder=pathlib.Path(sys.argv[1]).parent; steps=int(sys.argv[2])\n"
            f"for _ in range(steps): (folder/'{SIGN}').touch(); time.sleep(0.5)\n"
            "if steps < 10: time.sleep(60)\n"
            "(folder/'status.json').write_text(json.dumps({'error':'analysis_failed'}))")
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kwargs: original([sys.executable, "-c", code, args[-2], str(steps)], **kwargs))
    started = time.monotonic()
    assert execute(store, replace(settings, job_timeout_seconds=4), job)
    assert store.one(jobs, id=job["id"])["error"] == error
    assert (time.monotonic() - started > 6) == (steps == 12) or error == "job_time_limit"


def written(folder, *names):
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"0" * 100)


def results(folder, kind):
    """The files without which a job of this kind has no result (cytellect_api/cloud/outputs.py), as small as they can be."""
    names = {f"output/{name}" for name in KINDS[kind].needed}
    for name in names:
        if name.endswith(".json"):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text("{}")
        else:
            written(folder, name)
    return names


def remaining(folder):
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


RUN = ("output/f1/engine/nuclei-copy.npy", "output/f1/engine/1/nuclear.tif", "output/f1/engine/1/engine-result.json",
       "output/f2/labels.npy", "output/f2/engine/cellpose-raw-labels.npy", "scratch/f1/seen-dna.npy", "scratch/f2.table.json", "request.json")
EXPORT = ("output/analysis.zip", "output/bundle/measurements.json", "output/bundle/raw/f1/ome.tif", "output/bundle/masks/f1/labels.npy", "request.json")
RECORD = {"output/f1/engine/1/engine-result.json"}


def of_kind(store, job, kind):
    with store.transaction() as conn:
        conn.execute(update(jobs).values(kind=kind))
    return {**job, "kind": kind}


@pytest.mark.parametrize("kind,files,left", [("analysis", RUN, RECORD), ("export", EXPORT, set()), ("publication-package", EXPORT, set())])
def test_a_job_that_is_stopped_leaves_no_large_files(tmp_path, monkeypatch, kind, files, left):
    store, settings, job = queued(tmp_path)
    sleeping_process(monkeypatch)
    attempt = store.safe_path("runs", job["lease"])

    def heartbeat(_):
        written(attempt, *files)
        (attempt / "output/measurements.json").write_bytes(b" " * 2 ** 21)
        return False

    monkeypatch.setattr(store, "heartbeat", heartbeat)
    assert execute(store, settings, of_kind(store, job, kind))
    assert store.one(jobs, id=job["id"])["error"] == "job_cancelled_or_lease_lost"
    assert remaining(attempt) == left and not (attempt / "scratch").exists()


def test_the_labels_that_a_model_gave_stay_with_a_result(tmp_path):
    """Of a large field the planes are removed that the detectors worked on, also when it was measured."""
    written(tmp_path, *RUN)
    drop_planes(tmp_path / "output")
    assert remaining(tmp_path / "output") == {"f1/engine/1/engine-result.json", "f2/engine/cellpose-raw-labels.npy"}


@pytest.mark.parametrize("published", [True, False])
def test_a_result_that_came_too_late_is_removed_and_a_published_one_stays(tmp_path, monkeypatch, published):
    """The computer slept, or the workspace was deleted meanwhile: the job was done, and nobody took it."""
    store, settings, job = queued(tmp_path)
    needed = set()
    original, attempt, finish = subprocess.Popen, store.safe_path("runs", job["lease"]), store.finish
    code = "import json,pathlib,sys; (pathlib.Path(sys.argv[1]).parent/'status.json').write_text(json.dumps({'error':None}))"

    def launch(args, **kwargs):
        written(attempt, *EXPORT)
        needed.update(results(attempt, "export"))
        return original([sys.executable, "-c", code, args[-2]], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr(store, "finish", lambda *args: finish(*args) if published else False)
    assert execute(store, settings, of_kind(store, job, "export")) == published
    assert remaining(attempt) - {"status.json"} == (set(EXPORT) - {"request.json"} | needed if published else set())


def test_a_result_that_the_database_refused_as_outdated_is_removed(tmp_path, monkeypatch):
    """The choice of images was changed while the statistics ran: the job is saved as failed, though its process succeeded."""
    store, settings, job = queued(tmp_path)
    needed = set()
    original, attempt, finish = subprocess.Popen, store.safe_path("runs", job["lease"]), store.finish
    code = "import json,pathlib,sys; (pathlib.Path(sys.argv[1]).parent/'status.json').write_text(json.dumps({'error':None}))"

    def launch(args, **kwargs):
        written(attempt, "output/figure.svg")
        needed.update(results(attempt, "statistics"))
        return original([sys.executable, "-c", code, args[-2]], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr(store, "finish", lambda job, *_: finish(job, None, "workspace_selection_changed"))
    assert execute(store, settings, of_kind(store, job, "statistics"))
    assert store.one(jobs, id=job["id"])["error"] == "workspace_selection_changed"
    assert needed and remaining(attempt) == {"status.json"}


@pytest.mark.parametrize("kind,files,left", [("analysis", RUN, RECORD), ("export", EXPORT, set())])
@pytest.mark.parametrize("saved", [False, True])
def test_a_job_whose_end_could_not_be_saved_leaves_a_mark_without_its_settings(tmp_path, monkeypatch, kind, files, left, saved):
    """The job succeeded and the database was away. ``saved``: it had saved the end, and only its answer was lost."""
    store, settings, job = queued(tmp_path)
    job, needed = of_kind(store, job, kind), set()
    original, attempt, finish, transaction = subprocess.Popen, store.safe_path("runs", job["lease"]), store.finish, store.transaction
    code = "import json,pathlib,sys; (pathlib.Path(sys.argv[1]).parent/'status.json').write_text(json.dumps({'error':None}))"

    def launch(args, **kwargs):
        written(attempt, *(name for name in files if name != "request.json"))
        needed.update(results(attempt, kind))
        return original([sys.executable, "-c", code, args[-2]], **kwargs)

    def away(*args):
        raise OSError("private-db-location")

    def lost(*args):
        if saved:
            assert finish(*args)
        monkeypatch.setattr(store, "transaction", away)
        away()

    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr(store, "finish", lost)
    assert not execute(store, settings, job)
    monkeypatch.setattr(store, "transaction", transaction)
    everything = set(files) - {"request.json"} | {"status.json"} | needed
    assert remaining(attempt) == everything | {END_NOT_SAVED} and not (attempt / END_NOT_SAVED).read_bytes()
    if not saved:
        forget_stopped_runs(store)  # the lease has not ended
        assert remaining(attempt) == everything | {END_NOT_SAVED}
    with store.transaction() as conn:
        conn.execute(update(jobs).values(lease_until=time.time() - 1))
    cleanup(store)
    assert remaining(attempt) - {"status.json"} == (
        {name for name in files if name.startswith("output")} | needed if saved else left | (needed if kind == "analysis" else set()))


@pytest.mark.parametrize("kind,files,left", [("analysis", RUN, RECORD), ("export", EXPORT, set())])
@pytest.mark.parametrize("state", ["ended", "running", "saved", "unknown", "import"])
def test_what_a_killed_worker_left_is_removed_when_nothing_needs_it(tmp_path, state, kind, files, left):
    """The computer was switched off in the middle of a job: nobody was there to clean up."""
    store, _, job = queued(tmp_path)
    attempt, output = store.safe_path("runs", job["lease"]), f"runs/{job['lease']}/output"
    written(attempt, *files)
    with store.transaction() as conn:
        if state != "unknown":
            conn.execute(attempts.insert().values(id=job["lease"], workspace_id=job["workspace_id"], job_id=job["id"], created=time.time()))
        conn.execute(update(jobs).values(lease_until=time.time() + (60 if state == "running" else -1),
                                         kind="import" if state == "import" else kind))
        if state == "saved":  # the worker ended right after the job had succeeded
            table = revisions if kind == "analysis" else jobs
            conn.execute(update(table).values(result_dir=output, state="succeeded"))
    (cleanup if state == "ended" else forget_stopped_runs)(store)  # the worker does it every minute
    expected = {"ended": left, "saved": {name for name in files if name.startswith("output")}}.get(state, set(files))
    assert remaining(attempt) == expected
    forget_stopped_runs(store)
    assert remaining(attempt) == expected
