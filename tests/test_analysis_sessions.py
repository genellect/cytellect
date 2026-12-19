"""Analysis sessions, parallel slots and the claim order (#317 A1, requirements SP-01..SP-07)."""

import json
import os
import subprocess
import sys
import textwrap
import time

import psutil
import pytest
from cytellect_api.db import jobs, run_step, uid, workspace_analysis_runs, workspaces
from cytellect_worker import supervision
from cytellect_worker.main import process_one
from cytellect_worker.supervision import AnalysisSession
from test_api_worker import HEADERS, authenticated
from test_region_api import make_field


def manual_run(client, wid, field_ids, request_id="session-run"):
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS,
                      json={"version": 0, "spec": {"channel_assignment_version": 0, "target": "cell"}}).status_code == 200
    created = client.post(f"/v1/workspaces/{wid}/runs", headers=HEADERS, json={
        "request_id": request_id, "spec_version": 1, "target": "cell", "field_ids": field_ids})
    assert created.status_code == 202, created.text
    return created.json()["id"]


def drain(store, settings, session, capacity=1, limit=50):
    for _ in range(limit):
        if not process_one(store, settings, session, capacity):
            return
    raise AssertionError("jobs did not drain")


def test_one_session_runs_successive_jobs_with_the_same_results_as_one_shot_children(tmp_path):
    client, app, settings = authenticated(tmp_path / "session")
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "session"}).json()["id"]
    ids = [make_field(client, wid, labels=False).json()["id"] for _ in range(3)]
    run_id = manual_run(client, wid, ids)
    store = app.state.store
    session = AnalysisSession()
    pids = set()
    try:
        for _ in range(10):
            worked = process_one(store, settings, session, 1)
            if session.process is not None:
                pids.add(session.process.pid)
            if not worked:
                break
        run = client.get(f"/v1/workspaces/{wid}/runs/{run_id}").json()
        assert run["state"] == "succeeded", run
        assert len(pids) == 1 and session.process is not None and session.process.poll() is None
        assert session.jobs == 3
    finally:
        assert session.stop()
    # The same run with a new child per job gives the same measurements and masks.
    other, other_app, other_settings = authenticated(tmp_path / "one-shot")
    other_wid = other.post("/v1/workspaces", headers=HEADERS, json={"title": "session"}).json()["id"]
    other_ids = [make_field(other, other_wid, labels=False).json()["id"] for _ in range(3)]
    other_run = manual_run(other, other_wid, other_ids)
    drain(other_app.state.store, other_settings, None)
    expected = other.get(f"/v1/workspaces/{other_wid}/runs/{other_run}").json()
    assert expected["state"] == "succeeded"

    def comparable(api, steps, fields):
        values = []
        for step, field in zip(steps, fields, strict=True):
            result = api.get(f"/v1/revisions/{step['revision_id']}/region-result", params={"field_id": field}).json()
            table = result["report"]["field_tables"][field]
            values.append((table["rows"], result["masks"]["regions"]))
        return values

    assert comparable(client, run["steps"], ids) == comparable(other, expected["steps"], other_ids)


def test_a_failed_job_ends_the_session_and_the_next_job_starts_a_new_one(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "failure"}).json()["id"]
    store = app.state.store
    with store.transaction() as conn:
        conn.execute(jobs.insert().values(id=uid(), workspace_id=wid, revision_id=uid(), kind="unknown-kind",
                                          state="queued", payload={}, created=time.time(), attempts=0))
    session = AnalysisSession()
    try:
        assert process_one(store, settings, session, 1)
        failed = store.rows(jobs, workspace_id=wid)[0]
        assert failed["state"] == "failed" and failed["error"] == "job_kind_not_allowlisted"
        assert session.process is None
        fid = make_field(client, wid, labels=False).json()["id"]
        manual_run(client, wid, [fid])
        drain(store, settings, session)
        assert session.process is not None and session.process.poll() is None
    finally:
        session.stop()


def test_a_job_of_another_workspace_starts_a_new_session(tmp_path):
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    session = AnalysisSession()
    pids = []
    try:
        for title in ("first", "second"):
            wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": title}).json()["id"]
            fid = make_field(client, wid, labels=False).json()["id"]
            manual_run(client, wid, [fid], request_id=title)
            drain(store, settings, session)
            pids.append(session.process.pid)
        assert pids[0] != pids[1]
        assert not psutil.pid_exists(pids[0]) or psutil.Process(pids[0]).status() == psutil.STATUS_ZOMBIE
    finally:
        session.stop()


FAKE_SESSION = textwrap.dedent("""
    import pathlib, subprocess, sys, time
    line = sys.stdin.readline()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    pathlib.Path(sys.argv[1]).write_text(str(child.pid))
    time.sleep(60)
""")


def test_a_cancelled_job_stops_the_session_and_its_descendants(tmp_path, monkeypatch):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "cancel"}).json()["id"]
    fid = make_field(client, wid, labels=False).json()["id"]
    manual_run(client, wid, [fid])
    store = app.state.store
    marker = tmp_path / "grandchild.pid"
    script = tmp_path / "fake_session.py"
    script.write_text(FAKE_SESSION)
    original = subprocess.Popen

    def launch(command, **kwargs):
        return original([sys.executable, str(script), str(marker)], **kwargs)

    session = AnalysisSession()
    monkeypatch.setattr(supervision.subprocess, "Popen", launch)
    beats = []

    def heartbeat(job):
        beats.append(job["id"])
        return len(beats) < 3 or not marker.exists()

    monkeypatch.setattr(store, "heartbeat", heartbeat)
    assert process_one(store, settings, session, 1)
    grandchild = int(marker.read_text())
    deadline = time.monotonic() + 10
    while psutil.pid_exists(grandchild) and psutil.Process(grandchild).status() != psutil.STATUS_ZOMBIE:
        assert time.monotonic() < deadline, "the session's descendant survived the cancellation"
        time.sleep(0.1)
    assert session.process is None
    assert store.rows(jobs, workspace_id=wid)[0]["error"] == "job_cancelled_or_lease_lost"


def add_job(store, wid, created, payload=None, state="queued", lease_until=None):
    jid = uid()
    with store.transaction() as conn:
        conn.execute(jobs.insert().values(id=jid, workspace_id=wid, revision_id=uid(), kind="analysis", state=state,
                                          payload=payload or {}, created=created, attempts=0,
                                          lease="lease" if lease_until else None, lease_until=lease_until))
    return jid


def step(field, index, created=1.0):
    return {"run_step": {"run": "run", "created": created, "field": field, "step": index}}


def test_claim_runs_other_jobs_first_then_run_steps_field_by_field(tmp_path):
    client, app, _ = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "order"}).json()["id"]
    # Queued in stage order, as a run queues them: every field's nuclei, then the first field's nucleoli.
    nuclei = [add_job(store, wid, 10 + field, step(field, 0)) for field in range(3)]
    nucleoli = add_job(store, wid, 20, step(0, 1))
    statistics = add_job(store, wid, 30)
    order = []
    for _ in range(5):
        job = store.claim(capacity=5)
        order.append(job["id"])
    assert order == [statistics, nuclei[0], nucleoli, nuclei[1], nuclei[2]]
    assert run_step(store.one(jobs, id=nucleoli)["payload"]) == step(0, 1)["run_step"]


def test_claim_respects_capacity_across_processes_and_keeps_a_slot_for_other_jobs(tmp_path):
    client, app, _ = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "capacity"}).json()["id"]
    for field in range(4):
        add_job(store, wid, 10 + field, step(field, 0))
    assert store.claim(capacity=1) is not None
    assert store.claim(capacity=1) is None
    assert store.claim(capacity=3) is not None
    # Three slots: run steps take two, the third waits for another job.
    assert store.claim(capacity=3) is None
    other = add_job(store, wid, 50)
    assert store.claim(capacity=3)["id"] == other
    # Four slots: a third run step may start, then all four are live.
    assert run_step(store.claim(capacity=4)["payload"])["field"] == 2
    assert store.claim(capacity=4) is None


def test_run_steps_are_not_refused_by_the_queue_cap_and_carry_their_position(tmp_path):
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "cap"}).json()["id"]
    for index in range(10):
        add_job(store, wid, index)
    ids = [make_field(client, wid, labels=False).json()["id"] for _ in range(2)]
    run_id = manual_run(client, wid, ids)
    from cytellect_api.workspace_runs import advance_workspace_runs
    assert advance_workspace_runs(store, settings)
    run = store.one(workspace_analysis_runs, id=run_id)
    assert [value["state"] for value in run["steps"]] == ["queued", "queued"]
    positions = [run_step(store.one(jobs, id=value["job_id"])["payload"]) for value in run["steps"]]
    assert [(value["field"], value["step"]) for value in positions] == [(0, 0), (1, 0)]
    assert {value["run"] for value in positions} == {run_id}


def test_parallel_slots_finish_a_run_with_several_sessions(tmp_path):
    import threading

    from cytellect_worker.main import start_slots

    client, app, settings = authenticated(tmp_path)
    settings = type(settings)(**{**settings.__dict__, "worker_concurrency": 2})
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "parallel"}).json()["id"]
    ids = [make_field(client, wid, labels=False).json()["id"] for _ in range(4)]
    run_id = manual_run(client, wid, ids)
    stopped = threading.Event()
    threads, failures = start_slots(app.state.store, settings, stopped, 0.05)
    try:
        deadline = time.monotonic() + 120
        while client.get(f"/v1/workspaces/{wid}/runs/{run_id}").json()["state"] in ("queued", "running"):
            assert time.monotonic() < deadline and not failures
            time.sleep(0.1)
    finally:
        stopped.set()
        for thread in threads:
            thread.join(timeout=30)
    assert not failures
    assert client.get(f"/v1/workspaces/{wid}/runs/{run_id}").json()["state"] == "succeeded"
    assert not any(thread.is_alive() for thread in threads)


@pytest.mark.parametrize("total_gib,limit_gib,cores,expected", [
    (16, None, 4, 3), (8, None, 8, 1), (64, None, 16, 4), (64, 5, 16, 1), (32, None, 2, 1), (4, None, 4, 1),
])
def test_automatic_concurrency_follows_memory_cores_and_container_limit(monkeypatch, total_gib, limit_gib, cores,
                                                                        expected):
    from types import SimpleNamespace

    from cytellect_api import config

    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(total=total_gib * 1024**3))
    monkeypatch.setattr(config, "_cgroup_memory_limit", lambda: None if limit_gib is None else limit_gib * 1024**3)
    monkeypatch.setattr(os, "cpu_count", lambda: cores)
    assert config.worker_concurrency("auto", 4096) == expected
    assert config.worker_concurrency("2", 4096) == 2
    with pytest.raises(ValueError, match="worker_concurrency_invalid"):
        config.worker_concurrency("0", 4096)


def test_settings_reach_the_child_with_the_concurrency(tmp_path):
    from dataclasses import asdict

    from cytellect_api.config import Settings

    settings = Settings(tmp_path, worker_concurrency=3)
    data = asdict(settings) | {"data_dir": str(tmp_path)}
    assert Settings(**json.loads(json.dumps(data, default=list)) | {"data_dir": tmp_path}).worker_concurrency == 3


def test_live_workspace_record_is_unchanged_by_claims(tmp_path):
    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "live"}).json()["id"]
    before = app.state.store.one(workspaces, id=wid)
    add_job(app.state.store, wid, 1)
    assert app.state.store.claim(capacity=2) is not None
    assert app.state.store.one(workspaces, id=wid) == before


def test_a_cold_slot_leaves_run_steps_while_another_warms_up(tmp_path):
    import threading

    client, app, _ = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "warming"}).json()["id"]
    add_job(store, wid, 10, step(0, 0))
    other = add_job(store, wid, 20)
    assert store.claim(capacity=3, run_steps=False)["id"] == other
    assert store.claim(capacity=3, run_steps=False) is None
    assert run_step(store.claim(capacity=3)["payload"]) is not None
    session = AnalysisSession()
    assert session.warm_for() is None
    session.process = object()
    session.workspace = wid
    session.warmed()
    assert session.warm_for() == wid
    lock = threading.Lock()
    assert lock.acquire(blocking=False)
    lock.release()


def test_a_cold_slot_leaves_run_steps_when_enough_slots_are_warm(tmp_path, monkeypatch):
    import threading

    from cytellect_worker import main

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "enough"}).json()["id"]
    add_job(store, wid, 10, step(0, 0))
    claims = []
    monkeypatch.setattr(store, "claim", lambda capacity, run_steps=True: claims.append(run_steps))
    monkeypatch.setattr("cytellect_api.workspace_runs.advance_workspace_runs", lambda *args: False)
    session = AnalysisSession()
    lock = threading.Lock()
    main.process_one(store, settings, session, 3, lock, lambda: {wid})
    main.process_one(store, settings, session, 3, lock, lambda: set())
    assert [accepts(wid) for accepts in claims] == [False, True]
    assert not lock.locked()


class Slot:
    """A slot's session as `process_one` sees it, without a child: warm for the workspace of its last analysis."""

    def __init__(self, workspace=None):
        self.session = AnalysisSession()
        if workspace is not None:
            self.session.process = object()
            self.session.workspace = workspace
            self.session.warmed()


def fake_execute(monkeypatch, store, during=None):
    """Runs a claimed job as a session would: the session's workspace becomes the job's, the job succeeds."""
    from sqlalchemy import update

    executed = []

    def execute(store_, settings, job, session=None):
        executed.append(job["id"])
        if session is not None:
            session.process = session.process or object()
            if session.workspace != job["workspace_id"]:
                session._analysed = None  # a job of another workspace restarts the child
            session.workspace = job["workspace_id"]
        if during is not None:
            during(job)
        with store.transaction() as conn:
            conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(state="succeeded", lease_until=None))

    monkeypatch.setattr(supervision, "execute", execute)
    monkeypatch.setattr("cytellect_api.workspace_runs.advance_workspace_runs", lambda *args: False)
    return executed


def two_workspaces(client):
    return [client.post("/v1/workspaces", headers=HEADERS, json={"title": title}).json()["id"]
            for title in ("first", "second")]


def test_a_slot_warm_for_another_workspace_is_cold_for_this_one(tmp_path, monkeypatch):
    """After a run in workspace A, a slot warm for A does not take B's run step without the warming lock; it still
    takes B's other jobs."""
    import threading

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    first, second = two_workspaces(client)
    run = add_job(store, second, 10, step(0, 0))
    executed = fake_execute(monkeypatch, store)
    slot, lock = Slot(first), threading.Lock()
    assert lock.acquire(blocking=False)  # another slot starts an engine
    assert process_one(store, settings, slot.session, 3, lock, lambda: set()) is False
    assert executed == [] and store.one(jobs, id=run)["state"] == "queued"
    other = add_job(store, second, 20)
    assert process_one(store, settings, slot.session, 3, lock, lambda: set())
    assert executed == [other] and store.one(jobs, id=run)["state"] == "queued"
    lock.release()
    # A cold slot also takes other jobs while it cannot start an engine.
    later = add_job(store, first, 30)
    assert lock.acquire(blocking=False)
    assert process_one(store, settings, Slot().session, 3, lock, lambda: set())
    assert executed == [other, later]
    assert store.one(jobs, id=run)["state"] == "queued"


def test_slots_warm_for_another_workspace_start_a_new_workspace_one_at_a_time(tmp_path, monkeypatch):
    """Two run slots both warm for A: B's engine starts on one of them while the other waits, then on the other."""
    import threading

    from cytellect_worker.main import warm_workspaces

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    first, second = two_workspaces(client)
    steps = [add_job(store, second, 10 + field, step(field, 0)) for field in range(3)]
    slots = [Slot(first), Slot(first)]
    lock = threading.Lock()

    def enough():
        return warm_workspaces([value.session for value in slots], 2)

    inside = []

    def during(job):
        if job["id"] == steps[0]:
            # While the first slot starts B's engine, the second slot, warm for A only, does not start another.
            inside.append(process_one(store, settings, slots[1].session, 3, lock, enough))

    executed = fake_execute(monkeypatch, store, during)
    assert process_one(store, settings, slots[0].session, 3, lock, enough)
    assert inside == [False] and executed == [steps[0]] and not lock.locked()
    assert slots[0].session.warm_for() == second
    # After its first step the first slot is warm for B; the second slot may now start its engine.
    assert process_one(store, settings, slots[1].session, 3, lock, enough)
    assert executed == steps[:2] and not lock.locked()


def test_a_slot_warm_for_the_workspace_takes_its_run_steps_without_the_lock(tmp_path, monkeypatch):
    import threading

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    _, second = two_workspaces(client)
    run = add_job(store, second, 10, step(0, 0))
    executed = fake_execute(monkeypatch, store)
    lock = threading.Lock()
    assert lock.acquire(blocking=False)  # held by a slot that starts another engine
    assert process_one(store, settings, Slot(second).session, 3, lock, lambda: {second})
    assert executed == [run]
    lock.release()
    # Free, the lock is not kept for a step of the slot's own workspace.
    again = add_job(store, second, 20, step(1, 0))
    locked = []
    fake_execute(monkeypatch, store, lambda job: locked.append(lock.locked()))
    assert process_one(store, settings, Slot(second).session, 3, lock, lambda: set())
    assert store.one(jobs, id=again)["state"] == "succeeded" and locked == [False]


def test_without_a_session_any_run_step_is_taken_as_before(tmp_path, monkeypatch):
    import threading

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    first, second = two_workspaces(client)
    runs = [add_job(store, first, 10, step(0, 0)), add_job(store, second, 20, step(0, 0, created=2.0))]
    executed = fake_execute(monkeypatch, store)
    lock = threading.Lock()
    assert process_one(store, settings, None, 3, lock, lambda: {first, second})
    assert process_one(store, settings, None, 3)
    assert executed == runs and not lock.locked()


def test_a_session_that_ended_after_the_check_gets_the_job_on_a_fresh_session(tmp_path):
    """合成の 12×12 画像: a session child that exits between the liveness check and the descriptor write does not
    fail the job; the descriptor goes once to a new session."""
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "ended"}).json()["id"]
    run_id = manual_run(client, wid, [make_field(client, wid, labels=False).json()["id"]])
    session = AnalysisSession()
    try:
        session.start()
        dead = session.process
        assert dead is not None
        dead.kill()
        dead.wait(timeout=30)
        dead.poll = lambda: None  # the check saw it alive
        drain(app.state.store, settings, session)
        assert session.process is not dead
        assert client.get(f"/v1/workspaces/{wid}/runs/{run_id}").json()["state"] == "succeeded"
    finally:
        session.stop()


def test_a_slot_whose_warm_up_cannot_start_keeps_the_worker_running(tmp_path, monkeypatch):
    """合成の 12×12 画像: a child that cannot start at warm-up is started again for the first job."""
    import threading

    from cytellect_worker.main import start_slots

    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "warm-up"}).json()["id"]
    run_id = manual_run(client, wid, [make_field(client, wid, labels=False).json()["id"]])
    original, calls = AnalysisSession.start, []

    def start(self):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("blocked")
        original(self)

    monkeypatch.setattr(AnalysisSession, "start", start)
    stopped = threading.Event()
    threads, failures = start_slots(app.state.store, settings, stopped, 0.05)
    try:
        deadline = time.monotonic() + 120
        while client.get(f"/v1/workspaces/{wid}/runs/{run_id}").json()["state"] in ("queued", "running"):
            assert time.monotonic() < deadline and not failures
            time.sleep(0.1)
    finally:
        stopped.set()
        for thread in threads:
            thread.join(timeout=30)
    assert not failures and len(calls) >= 2
    assert client.get(f"/v1/workspaces/{wid}/runs/{run_id}").json()["state"] == "succeeded"
