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


# Starting the engine ahead of a run (#317, requirement SP-10).

def warm_settings(settings, concurrency=2, fiji="fiji"):
    from dataclasses import replace

    return replace(settings, worker_concurrency=concurrency, fiji_executable=fiji)


def test_a_warm_request_is_taken_once_newest_first_and_stale_ones_are_dropped(tmp_path):
    client, app, _ = authenticated(tmp_path)
    store = app.state.store
    first, second = two_workspaces(client)
    third = client.post("/v1/workspaces", headers=HEADERS, json={"title": "third"}).json()["id"]
    assert store.take_engine_warm_request() is None
    store.request_engine_warm(first, now=1000.0)
    store.request_engine_warm(second, now=1010.0)
    store.request_engine_warm(third, now=1000.0 - store.ENGINE_WARM_REQUEST_SECONDS - 5)
    assert store.take_engine_warm_request(now=1020.0) == second
    # The taken and the stale requests are cleared; the other fresh one waits for the next idle slot.
    assert store.one(workspaces, id=second)["engine_warm_requested"] is None
    assert store.one(workspaces, id=third)["engine_warm_requested"] is None
    assert store.take_engine_warm_request(now=1020.0) == first
    assert store.take_engine_warm_request(now=1020.0) is None
    store.request_engine_warm(first, now=1000.0)
    assert store.take_engine_warm_request(now=1000.0 + store.ENGINE_WARM_REQUEST_SECONDS + 1) is None
    assert store.one(workspaces, id=first)["engine_warm_requested"] is None
    # A deleted workspace's request is dropped.
    store.request_engine_warm(second, now=2000.0)
    assert client.delete(f"/v1/workspaces/{second}", headers=HEADERS).status_code == 200
    assert store.take_engine_warm_request(now=2001.0) is None


def test_the_warm_route_records_a_request_for_the_owner_only(tmp_path):
    from cytellect_api.app import create_app
    from cytellect_api.config import Settings
    from fastapi.testclient import TestClient

    client, app, _ = authenticated(tmp_path / "without-fiji")
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "no fiji"}).json()["id"]
    response = client.post(f"/v1/workspaces/{wid}/engine/warm", headers=HEADERS)
    assert response.status_code == 204 and response.content == b""
    assert app.state.store.one(workspaces, id=wid)["engine_warm_requested"] is None  # no engine to start

    settings = Settings(tmp_path / "with-fiji", app_origin="http://test", secure_cookies=False,
                        fiji_executable="/not/started/fiji")
    app = create_app(settings)
    owner, other = TestClient(app), TestClient(app)
    for value in (owner, other):
        assert value.post("/v1/invitations/redeem", json={"token": app.state.store.invite()},
                          headers=HEADERS).status_code == 200
    wid = owner.post("/v1/workspaces", headers=HEADERS, json={"title": "fiji"}).json()["id"]
    assert owner.post(f"/v1/workspaces/{wid}/engine/warm").status_code == 403  # origin and CSRF header
    assert TestClient(app).post(f"/v1/workspaces/{wid}/engine/warm", headers=HEADERS).status_code == 401
    assert other.post(f"/v1/workspaces/{wid}/engine/warm", headers=HEADERS).status_code == 404
    assert owner.post("/v1/workspaces/missing/engine/warm", headers=HEADERS).status_code == 404
    assert app.state.store.one(workspaces, id=wid)["engine_warm_requested"] is None
    assert owner.post(f"/v1/workspaces/{wid}/engine/warm", headers=HEADERS).status_code == 204
    assert app.state.store.one(workspaces, id=wid)["engine_warm_requested"] is not None
    assert app.state.store.take_engine_warm_request() == wid


class Warmable:
    """A slot's session as `warm_ahead` sees it: warm for one workspace or none; `prepare` answers as told."""

    def __init__(self, lock=None, warm=None, answer=True):
        self.lock, self.warm, self.answer = lock, warm, answer
        self.prepared, self.locked, self.stops = [], [], 0
        self.process = self.workspace = self._analysed = None  # as `fake_execute` sets them for a job

    def warm_for(self):
        return self.warm

    def prepare(self, workspace_id, settings, store, timeout):
        self.prepared.append(workspace_id)
        self.locked.append(self.lock.locked() if self.lock is not None else None)
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer

    def warmed(self):
        self.warm = self.prepared[-1] if self.prepared else self.workspace

    def stop(self):
        self.stops += 1
        self.warm = None
        return True


def test_an_idle_slot_warms_one_workspace_ahead_under_the_lock(tmp_path):
    import threading

    from cytellect_worker.main import warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    first, second = two_workspaces(client)
    lock = threading.Lock()
    session = Warmable(lock)
    store.request_engine_warm(second)
    assert warm_ahead(store, warm_settings(settings), session, lock, [session, Warmable(warm=first)])
    assert session.prepared == [second] and session.locked == [True] and session.warm_for() == second
    assert not lock.locked() and session.stops == 0
    # Taken once: the next idle poll does nothing.
    assert not warm_ahead(store, warm_settings(settings), session, lock, [session])
    assert session.prepared == [second]


def test_no_warm_ahead_with_one_slot_without_fiji_when_warm_or_when_the_lock_is_busy(tmp_path):
    import threading

    from cytellect_worker.main import warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "warm"}).json()["id"]
    lock = threading.Lock()
    session = Warmable(lock)
    store.request_engine_warm(wid)
    # One slot (the hosted default) and an installation without Fiji leave the request untouched and start nothing.
    assert not warm_ahead(store, warm_settings(settings, concurrency=1), session, lock, [session])
    assert not warm_ahead(store, warm_settings(settings, fiji=""), session, lock, [session])
    assert not warm_ahead(store, settings, None, lock, [])
    assert store.one(workspaces, id=wid)["engine_warm_requested"] is not None
    # Another slot holds the lock: nothing is taken or started.
    assert lock.acquire(blocking=False)
    assert not warm_ahead(store, warm_settings(settings), session, lock, [session])
    lock.release()
    assert store.one(workspaces, id=wid)["engine_warm_requested"] is not None
    # A session already warm for the workspace: the request is used up, nothing starts.
    assert not warm_ahead(store, warm_settings(settings), session, lock, [session, Warmable(warm=wid)])
    assert session.prepared == [] and store.one(workspaces, id=wid)["engine_warm_requested"] is None


@pytest.mark.parametrize("answer", [False, RuntimeError("child failed"), OSError("pipe closed")])
def test_a_failed_warm_up_stops_the_session_releases_the_lock_and_is_not_retried(tmp_path, answer):
    import threading

    from cytellect_worker.main import warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "failed"}).json()["id"]
    lock = threading.Lock()
    session = Warmable(lock, answer=answer)
    store.request_engine_warm(wid)
    assert not warm_ahead(store, warm_settings(settings), session, lock, [session])
    assert session.stops == 1 and not lock.locked() and session.warm_for() is None
    assert not warm_ahead(store, warm_settings(settings), session, lock, [session])
    assert session.prepared == [wid]


def test_a_failing_request_store_does_not_stop_the_slot(tmp_path, monkeypatch):
    import threading

    from cytellect_worker.main import warm_ahead

    _, app, settings = authenticated(tmp_path)
    store = app.state.store

    def broken(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(store, "take_engine_warm_request", broken)
    lock = threading.Lock()
    assert not warm_ahead(store, warm_settings(settings), Warmable(lock), lock, [])
    assert not lock.locked()


def test_a_waiting_job_goes_before_a_warm_up(tmp_path, monkeypatch):
    import threading

    from cytellect_worker.main import slot_step

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    first, second = two_workspaces(client)
    job = add_job(store, first, 10)
    store.request_engine_warm(second)
    executed = fake_execute(monkeypatch, store)
    lock = threading.Lock()
    session = Warmable(lock)
    configured = warm_settings(settings)
    assert slot_step(store, configured, session, 2, lock, lambda: set(), [session])
    assert executed == [job] and session.prepared == []
    assert store.one(workspaces, id=second)["engine_warm_requested"] is not None
    # The next poll finds no job: the slot warms ahead.
    assert slot_step(store, configured, session, 2, lock, lambda: set(), [session])
    assert executed == [job] and session.prepared == [second]


def fake_child(tmp_path, monkeypatch, body):
    """The session's child replaced by a script (the interpreter runs it instead of `-m cytellect_worker.child`)."""
    script = tmp_path / "fake_child.py"
    script.write_text(textwrap.dedent(body))
    monkeypatch.setattr(supervision, "interpreter_flags", lambda: [str(script)])


def test_prepare_sends_a_warm_descriptor_and_removes_it_when_answered(tmp_path, monkeypatch):
    _, app, settings = authenticated(tmp_path)
    store = app.state.store
    copy = tmp_path / "received.json"
    fake_child(tmp_path, monkeypatch, f"""
        import pathlib, shutil, sys
        line = sys.stdin.readline().strip()
        shutil.copyfile(line, {str(copy)!r})
        print("done", flush=True)
        sys.stdin.readline()
    """)
    session = AnalysisSession()
    try:
        assert session.prepare("w1", warm_settings(settings), store, 30)
        received = json.loads(copy.read_text())
        assert received["warm"] is True and "job" not in received
        assert received["settings"]["fiji_executable"] == "fiji"
        assert session.workspace == "w1"
        session.warmed()
        assert session.warm_for() == "w1"
        assert not list(store.safe_path("runs").glob(".warm-*"))
    finally:
        session.stop()


@pytest.mark.parametrize("body", [
    "import sys, time\nsys.stdin.readline()\ntime.sleep(30)\n",  # never answers: the timeout
    "import sys\nsys.stdin.readline()\nsys.exit(3)\n",  # ends without an answer: a failure
])
def test_prepare_removes_the_descriptor_on_a_timeout_or_a_failure(tmp_path, monkeypatch, body):
    _, app, settings = authenticated(tmp_path)
    store = app.state.store
    fake_child(tmp_path, monkeypatch, body)
    session = AnalysisSession()
    try:
        started = time.monotonic()
        assert not session.prepare("w1", warm_settings(settings), store, 1.5)
        assert time.monotonic() - started < 10
        assert not list(store.safe_path("runs").glob(".warm-*"))
    finally:
        assert session.stop()


def test_prepare_replaces_a_child_that_served_another_workspace(tmp_path, monkeypatch):
    _, app, settings = authenticated(tmp_path)
    fake_child(tmp_path, monkeypatch, """
        import sys
        for line in sys.stdin:
            print("done", flush=True)
    """)
    session = AnalysisSession()
    try:
        assert session.prepare("w1", warm_settings(settings), app.state.store, 30)
        first = session.process
        assert session.prepare("w1", warm_settings(settings), app.state.store, 30) and session.process is first
        assert session.prepare("w2", warm_settings(settings), app.state.store, 30)
        assert session.process is not first and first is not None and first.poll() is not None
    finally:
        session.stop()


def test_a_real_child_answers_a_warm_descriptor_and_then_runs_jobs(tmp_path):
    """合成の 12×12 画像: the session child answers a warm descriptor (here Fiji cannot start, which is swallowed) and
    then runs a job of the same workspace in the same process."""
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "warm child"}).json()["id"]
    session = AnalysisSession()
    try:
        assert session.prepare(wid, warm_settings(settings, fiji=str(tmp_path / "no-fiji")), store, 60)
        child = session.process
        assert not list(store.safe_path("runs").glob(".warm-*"))
        run_id = manual_run(client, wid, [make_field(client, wid, labels=False).json()["id"]])
        drain(store, settings, session)
        assert client.get(f"/v1/workspaces/{wid}/runs/{run_id}").json()["state"] == "succeeded"
        assert session.process is child
    finally:
        session.stop()


def test_cleanup_removes_a_warm_descriptor_left_by_a_stopped_worker(tmp_path):
    from cytellect_worker.main import WARM_AHEAD_SECONDS, cleanup

    _, app, _ = authenticated(tmp_path)
    store = app.state.store
    runs = store.safe_path("runs")
    runs.mkdir(parents=True, exist_ok=True)
    old, recent = runs / ".warm-old.json", runs / ".warm-recent.json"
    for path in (old, recent):
        path.write_text("{}")
    stale = time.time() - 6 * WARM_AHEAD_SECONDS
    os.utime(old, (stale, stale))
    cleanup(store)
    assert not old.exists() and recent.exists()
