"""Analysis sessions, parallel slots and the claim order (#317 A1, requirements SP-01..SP-07)."""

import json
import os
import subprocess
import sys
import textwrap
import time
from types import SimpleNamespace

import psutil
import pytest
from cytellect_api.db import jobs, run_step, uid, workspace_analysis_runs, workspaces
from cytellect_worker import supervision
from cytellect_worker.main import process_one
from cytellect_worker.supervision import AnalysisSession
from test_api_worker import HEADERS, authenticated
from test_region_api import make_field
from test_supervision import ended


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
        assert ended(pids[0])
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
    while not ended(grandchild):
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
    """A slot's session as `warm_ahead` sees it: warm for one workspace or none; `prepare` answers as told and may
    run `during(workspace_id)` while it warms."""

    def __init__(self, slots=None, warm=None, answer=True, during=None, age=0.0):
        self.slots, self.warm, self.answer, self.during, self.age = slots, warm, answer, during, age
        self.prepared, self.seen, self.stops, self.timeouts = [], [], 0, []
        self.process = self.workspace = self._analysed = None  # as `fake_execute` sets them for a job

    def warm_for(self):
        return self.warm

    def warm_age(self):
        return None if self.warm is None else self.age

    def serves(self, workspace_id):
        return True

    def has_engine(self):
        return self.warm is not None

    def prepare(self, workspace_id, settings, store, timeout, stopped=None):
        self.prepared.append(workspace_id)
        self.timeouts.append(timeout)
        if self.slots is not None:
            self.seen.append({"warming": self.slots.warming.locked(), "ahead": self.slots.ahead.locked(),
                              "being_warmed": self.slots.being_warmed()})
        if self.during is not None:
            self.during(workspace_id)
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer

    def warmed(self):
        self.warm, self.age = (self.prepared[-1] if self.prepared else self.workspace), 0.0

    def stop(self):
        self.stops += 1
        self.warm = None
        return True


def test_an_idle_slot_warms_one_workspace_ahead_without_the_engine_lock(tmp_path):
    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    first, second = two_workspaces(client)
    slots = Slots(2)
    session = Warmable(slots)
    slots.sessions.extend([session, Warmable(warm=first)])
    store.request_engine_warm(second)
    assert warm_ahead(store, warm_settings(settings), session, slots)
    # While it warms, the slot holds neither the short decision lock nor the lock for cold engine starts on run steps.
    assert session.seen == [{"warming": False, "ahead": False, "being_warmed": {second}}]
    assert session.prepared == [second] and session.warm_for() == second and session.stops == 0
    assert not slots.ahead.locked() and slots.being_warmed() == set() and slots.reserve()
    slots.release()
    # Taken once: the next idle poll does nothing.
    assert not warm_ahead(store, warm_settings(settings), session, slots)
    assert session.prepared == [second]


def test_no_warm_ahead_with_one_slot_without_fiji_or_when_already_warm(tmp_path):
    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "warm"}).json()["id"]
    store.request_engine_warm(wid)
    # One slot (the hosted default) and an installation without Fiji leave the request untouched and start nothing.
    single = Slots(1)
    session = Warmable(single)
    single.sessions.append(session)
    assert not warm_ahead(store, warm_settings(settings, concurrency=1), session, single)
    slots = Slots(2)
    session = Warmable(slots)
    slots.sessions.append(session)
    assert not warm_ahead(store, warm_settings(settings, fiji=""), session, slots)
    assert not warm_ahead(store, warm_settings(settings), None, slots)
    assert store.one(workspaces, id=wid)["engine_warm_requested"] is not None
    # With two slots one may warm ahead (the other stays idle); a session already warm for the workspace is enough:
    # the request is used up, nothing starts.
    slots.sessions.append(Warmable(warm=wid))
    assert not warm_ahead(store, warm_settings(settings), session, slots)
    assert session.prepared == [] and store.one(workspaces, id=wid)["engine_warm_requested"] is None


def test_a_warm_request_waits_while_the_guard_is_busy_or_no_other_slot_is_idle(tmp_path):
    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "busy"}).json()["id"]
    store.request_engine_warm(wid)
    configured = warm_settings(settings)
    slots = Slots(2)
    session = Warmable(slots)
    slots.sessions.extend([session, Warmable()])
    # Another slot is deciding whether to warm ahead (it holds the short decision lock): the request stays.
    assert slots.ahead.acquire(blocking=False)
    assert not warm_ahead(store, configured, session, slots)
    slots.ahead.release()
    assert store.one(workspaces, id=wid)["engine_warm_requested"] is not None
    # The other slot runs a job: no slot would be free for an interactive job, so the request stays.
    with slots.busy():
        assert not warm_ahead(store, configured, session, slots)
    assert store.one(workspaces, id=wid)["engine_warm_requested"] is not None and session.prepared == []
    # With three slots, one busy, another is still idle.
    three = Slots(3)
    with three.busy():
        assert three.reserve()
        three.release()
        with three.busy():
            assert not three.reserve()
    # A later poll, with the other slot idle, takes it.
    assert warm_ahead(store, configured, session, slots)
    assert session.prepared == [wid] and store.one(workspaces, id=wid)["engine_warm_requested"] is None


@pytest.mark.parametrize("answer", [False, RuntimeError("child failed"), OSError("pipe closed")])
def test_a_failed_warm_up_is_not_counted_warm_and_is_not_retried(tmp_path, answer):
    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "failed"}).json()["id"]
    slots = Slots(2)
    session = Warmable(slots, answer=answer)
    slots.sessions.append(session)
    store.request_engine_warm(wid)
    assert not warm_ahead(store, warm_settings(settings), session, slots)
    # `prepare` stops a child that timed out or ended itself; an exception is stopped here.
    assert session.stops == (0 if answer is False else 1) and session.warm_for() is None
    assert not slots.ahead.locked() and slots.being_warmed() == set()
    assert not warm_ahead(store, warm_settings(settings), session, slots)
    assert session.prepared == [wid]


def test_a_failing_request_store_does_not_stop_the_slot(tmp_path, monkeypatch):
    from cytellect_worker.main import Slots, warm_ahead

    _, app, settings = authenticated(tmp_path)
    store = app.state.store

    def broken(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(store, "take_engine_warm_request", broken)
    slots = Slots(2)
    assert not warm_ahead(store, warm_settings(settings), Warmable(slots), slots)
    assert not slots.ahead.locked() and slots.reserve() and slots.reserve() is False


class Prepared(AnalysisSession):
    """An analysis session without a child whose `prepare` runs `during` and then answers as told."""

    def __init__(self, answer=True, during=None):
        super().__init__()
        self.answer, self.during = answer, during

    def prepare(self, workspace_id, settings, store, timeout, stopped=None):
        self.process, self.workspace = object(), workspace_id
        if self.during is not None:
            self.during(workspace_id)
        if not self.answer:
            self.process = None  # a stopped session
        return self.answer


def test_while_a_slot_warms_ahead_a_cold_slot_leaves_that_workspace_run_steps_only(tmp_path, monkeypatch):
    """Slot 1 warms W ahead. Slot 2, cold, takes W's other job and X's run step (starting X's engine under the
    `warming` lock) but leaves W's run step; after the warm-up slot 1 takes it without the lock."""
    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    target, other = two_workspaces(client)
    target_step = add_job(store, target, 10, step(0, 0))
    other_step = add_job(store, other, 20, step(0, 0, created=2.0))
    interactive = add_job(store, target, 30)
    with store.transaction() as conn:  # statistics, say: it does not warm the slot's engine
        conn.execute(jobs.update().where(jobs.c.id == interactive).values(kind="statistics"))
    locked = {}
    executed = fake_execute(monkeypatch, store, lambda job: locked.update({job["id"]: slots.warming.locked()}))
    configured = warm_settings(settings)
    slots = Slots(2)
    cold = Slot().session
    polls = []

    def during(workspace_id):
        for _ in range(3):
            polls.append(process_one(store, configured, cold, 2, slots.warming, slots.enough_warm,
                                     slots.being_warmed))

    warming = Prepared(during=during)
    slots.sessions.extend([warming, cold])
    store.request_engine_warm(target)
    assert warm_ahead(store, configured, warming, slots)
    assert polls == [True, True, False] and executed == [interactive, other_step]
    assert locked == {interactive: False, other_step: True}
    assert store.one(jobs, id=target_step)["state"] == "queued"
    assert warming.warm_for() == target and slots.being_warmed() == set()
    assert process_one(store, configured, warming, 2, slots.warming, slots.enough_warm, slots.being_warmed)
    assert executed[-1] == target_step and locked[target_step] is False


@pytest.mark.parametrize("body,timeout,stop", [
    ('import sys\nsys.stdin.readline()\nprint("read", flush=True)\nprint("cold", flush=True)\nsys.stdin.readline()\n',
     30, False),  # the engine could not start
    ("import sys, time\nsys.stdin.readline()\ntime.sleep(30)\n", 1.5, False),  # never answers: the timeout
    ("import sys\nsys.stdin.readline()\nsys.exit(3)\n", 30, False),  # ends without an answer
    ("import sys, time\nsys.stdin.readline()\ntime.sleep(30)\n", 30, True),  # the worker stops
])
def test_after_a_failed_warm_up_a_cold_slot_starts_the_workspace(tmp_path, monkeypatch, body, timeout, stop):
    import threading

    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "cold"}).json()["id"]
    run = add_job(store, wid, 10, step(0, 0))
    fake_child(tmp_path, monkeypatch, body)
    executed = fake_execute(monkeypatch, store)
    configured = warm_settings(settings)
    slots = Slots(2)
    session, cold = AnalysisSession(), Slot().session
    slots.sessions.extend([session, cold])
    stopped = threading.Event()
    if stop:
        threading.Timer(0.5, stopped.set).start()
    store.request_engine_warm(wid)
    try:
        started = time.monotonic()
        assert not warm_ahead(store, configured, session, slots, stopped, timeout=timeout)
        assert time.monotonic() - started < 10
        assert session.warm_for() is None and slots.being_warmed() == set() and not slots.ahead.locked()
        # A healthy child whose engine could not start stays; every other failure stopped it.
        assert (session.process is not None) == ("cold" in body)
        assert not list(store.safe_path("runs").glob(".warm-*"))
        assert store.one(workspaces, id=wid)["engine_warm_requested"] is None  # not retried
        assert process_one(store, configured, cold, 2, slots.warming, slots.enough_warm, slots.being_warmed)
        assert executed == [run]
    finally:
        session.stop()


def test_a_waiting_job_goes_before_a_warm_up(tmp_path, monkeypatch):
    from cytellect_worker.main import Slots, slot_step

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    first, second = two_workspaces(client)
    job = add_job(store, first, 10)
    store.request_engine_warm(second)
    executed = fake_execute(monkeypatch, store)
    slots = Slots(2)
    session = Warmable(slots)
    slots.sessions.extend([session, Warmable()])
    configured = warm_settings(settings)
    assert slot_step(store, configured, session, slots)
    assert executed == [job] and session.prepared == []
    assert store.one(workspaces, id=second)["engine_warm_requested"] is not None
    # The next poll finds no job: the slot warms ahead (the other slot is idle).
    assert slot_step(store, configured, session, slots)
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
        assert session.process is None  # stopped, so no late answer reaches the next job
    finally:
        assert session.stop()


def test_prepare_removes_the_descriptor_once_the_child_has_read_it(tmp_path, monkeypatch):
    """The descriptor holds the settings: it is gone before the warm-up ends, as soon as the child answers "read"."""
    _, app, settings = authenticated(tmp_path)
    store = app.state.store
    seen = tmp_path / "seen.txt"
    fake_child(tmp_path, monkeypatch, f"""
        import pathlib, sys, time
        line = pathlib.Path(sys.stdin.readline().strip())
        print("read", flush=True)
        deadline = time.monotonic() + 10
        while line.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        pathlib.Path({str(seen)!r}).write_text("removed" if not line.exists() else "kept")
        print("done", flush=True)
        sys.stdin.readline()
    """)
    session = AnalysisSession()
    try:
        assert session.prepare("w1", warm_settings(settings), store, 30)
        assert seen.read_text() == "removed"
    finally:
        session.stop()


def test_prepare_returns_promptly_when_the_worker_stops(tmp_path, monkeypatch):
    import threading

    _, app, settings = authenticated(tmp_path)
    store = app.state.store
    fake_child(tmp_path, monkeypatch, "import sys, time\nsys.stdin.readline()\ntime.sleep(60)\n")
    session = AnalysisSession()
    stopped = threading.Event()
    threading.Timer(0.5, stopped.set).start()
    try:
        started = time.monotonic()
        assert not session.prepare("w1", warm_settings(settings), store, 60, stopped)
        assert time.monotonic() - started < 10 and session.process is None
        assert not list(store.safe_path("runs").glob(".warm-*"))
    finally:
        session.stop()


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
    """合成の 12×12 画像: the session child answers a warm descriptor (here Fiji cannot start: "cold", not counted
    warm) and then runs a job of the same workspace in the same process."""
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "warm child"}).json()["id"]
    session = AnalysisSession()
    try:
        assert not session.prepare(wid, warm_settings(settings, fiji=str(tmp_path / "no-fiji")), store, 60)
        child = session.process
        assert child is not None and child.poll() is None and session.warm_for() is None
        assert not list(store.safe_path("runs").glob(".warm-*"))
        run_id = manual_run(client, wid, [make_field(client, wid, labels=False).json()["id"]])
        drain(store, settings, session)
        assert client.get(f"/v1/workspaces/{wid}/runs/{run_id}").json()["state"] == "succeeded"
        assert session.process is child
    finally:
        session.stop()


@pytest.mark.parametrize("short", [False, True])
def test_a_child_started_before_its_workspace_is_known_runs_the_first_job(tmp_path, monkeypatch, short):
    """合成の 12×12 画像: a cloud machine starts its engine before it has a job (`prepare` with None). The same child then
    runs the first job, whichever workspace that is of. Only a short engine is mentioned to the child."""
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    told = tmp_path / "told.jsonl"
    fake_child(tmp_path, monkeypatch, f"""
        import json, sys
        from cytellect_analysis import engine
        from cytellect_worker import child
        told = open({str(told)!r}, "a", encoding="utf-8", buffering=1)
        def read(path, original=child.read_json):
            data = original(path)
            told.write(json.dumps({{key: value is True for key, value in data.items()}}) + "\\n")
            return data
        def enable(root, original=engine.enable_bridge_session, **options):
            told.write(json.dumps(options) + "\\n")
            return original(root, **options)
        child.read_json, engine.enable_bridge_session = read, enable
        sys.argv = ["child", *sys.argv[3:]]
        child.main()
    """)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "first job"}).json()["id"]
    session = AnalysisSession(short_engine=True) if short else AnalysisSession()
    try:
        assert not session.prepare(None, warm_settings(settings, fiji=str(tmp_path / "no-fiji")), store, 60)
        child = session.process
        assert child is not None and session.serves(wid) and session.serves("another")
        run_id = manual_run(client, wid, [make_field(client, wid, labels=False).json()["id"]])
        drain(store, settings, session)
        assert client.get(f"/v1/workspaces/{wid}/runs/{run_id}").json()["state"] == "succeeded"
        assert session.process is child and session.serves(wid) and not session.serves("another")
    finally:
        session.stop()
    option = {"short_engine": True} if short else {}
    assert [json.loads(line) for line in told.read_text().splitlines()] == [
        {"settings": False, "warm": True, **option}, {"short": short}, {"settings": False, "job": False, **option}]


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


# Several slots warming one workspace ahead, and a fresh child for an idle slot afterwards (#317, SP-10).

def counted_takes(monkeypatch, store):
    takes = []
    original = store.take_engine_warm_request

    def take(*args, **kwargs):
        taken = original(*args, **kwargs)
        takes.append(taken)
        return taken

    monkeypatch.setattr(store, "take_engine_warm_request", take)
    return takes


def test_with_three_slots_two_warm_the_same_workspace_ahead_and_the_third_stays_idle(tmp_path, monkeypatch):
    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "two"}).json()["id"]
    takes = counted_takes(monkeypatch, store)
    configured = warm_settings(settings, concurrency=3)
    slots = Slots(3)
    first, second, third = Warmable(slots), Warmable(slots), Warmable(slots)
    slots.sessions.extend([first, second, third])
    after_second = []

    def during(workspace_id):
        # The second slot joins the workspace the first one warms, without taking a request.
        assert warm_ahead(store, configured, second, slots)
        after_second.append(slots.being_warmed())
        # The third stays idle for other jobs.
        assert not warm_ahead(store, configured, third, slots)

    first.during = during
    store.request_engine_warm(wid)
    assert warm_ahead(store, configured, first, slots)
    assert first.prepared == second.prepared == [wid] and third.prepared == []
    assert takes == [wid]
    # The second slot ended first: the workspace stays being warmed until the first one ends too.
    assert second.seen[0]["being_warmed"] == {wid} and after_second == [{wid}]
    assert slots.being_warmed() == set() and slots.enough_warm() == {wid}
    assert not slots.ahead.locked() and slots.reserve() and slots.reserve() and not slots.reserve()


def test_a_cold_slot_leaves_the_run_steps_until_the_last_warming_slot_ends(tmp_path, monkeypatch):
    """Slots 1 and 2 warm W ahead; slot 2 ends first and takes W's run step at once, while cold slot 3 leaves it
    until slot 1 has ended too; then enough slots are warm for W and slot 3 still leaves its run steps."""
    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "last"}).json()["id"]
    first_step = add_job(store, wid, 10, step(0, 0))
    second_step = add_job(store, wid, 20, step(1, 0))
    executed = fake_execute(monkeypatch, store)
    configured = warm_settings(settings, concurrency=3)
    slots = Slots(3)
    cold = Slot().session
    polls = []

    def during(workspace_id):
        assert warm_ahead(store, configured, joined, slots)
        assert slots.being_warmed() == {wid}
        polls.append(process_one(store, configured, cold, 3, slots.warming, slots.enough_warm, slots.being_warmed))
        polls.append(process_one(store, configured, joined, 3, slots.warming, slots.enough_warm,
                                 slots.being_warmed))

    warming, joined = Prepared(during=during), Prepared()
    slots.sessions.extend([warming, joined, cold])
    store.request_engine_warm(wid)
    assert warm_ahead(store, configured, warming, slots)
    assert polls == [False, True] and executed == [first_step]
    assert slots.being_warmed() == set() and slots.enough_warm() == {wid}
    assert not process_one(store, configured, cold, 3, slots.warming, slots.enough_warm, slots.being_warmed)
    assert store.one(jobs, id=second_step)["state"] == "queued"


@pytest.mark.parametrize("count", [4, 5])
def test_one_workspace_is_warmed_ahead_at_a_time_by_at_most_two_slots(tmp_path, monkeypatch, count):
    from cytellect_worker.main import WARM_AHEAD_AT_ONCE, Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    first, second = two_workspaces(client)
    takes = counted_takes(monkeypatch, store)
    configured = warm_settings(settings, concurrency=count)
    slots = Slots(count)
    sessions = [Warmable(slots) for _ in range(count)]
    slots.sessions.extend(sessions)
    assert slots.ahead_limit == WARM_AHEAD_AT_ONCE == 2

    def during(workspace_id):
        store.request_engine_warm(second)
        assert warm_ahead(store, configured, sessions[1], slots)
        # A third slot neither joins (two already warm the workspace) nor takes the other workspace's request.
        for session in sessions[2:-1]:
            assert not warm_ahead(store, configured, session, slots)
        assert store.one(workspaces, id=second)["engine_warm_requested"] is not None

    sessions[0].during = during
    store.request_engine_warm(first)
    assert warm_ahead(store, configured, sessions[0], slots)
    assert [session.prepared for session in sessions] == [[first], [first]] + [[]] * (count - 2)
    assert takes == [first]
    # Once the warm-ahead has ended, the other workspace's request is taken.
    assert warm_ahead(store, configured, sessions[2], slots)
    assert sessions[2].prepared == [second] and takes == [first, second]


def test_a_slot_warm_for_the_workspace_does_not_warm_it_again(tmp_path, monkeypatch):
    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "warm"}).json()["id"]
    takes = counted_takes(monkeypatch, store)
    configured = warm_settings(settings, concurrency=4)
    slots = Slots(4)
    warming, warm, cold = Warmable(slots), Warmable(slots, warm=wid), Warmable(slots)
    slots.sessions.extend([warming, warm, cold, Warmable(slots)])

    def during(workspace_id):
        # The warm slot has nothing to start; one warm and one warming slot reach the limit of two.
        assert not warm_ahead(store, configured, warm, slots)
        assert not warm_ahead(store, configured, cold, slots)

    warming.during = during
    store.request_engine_warm(wid)
    assert warm_ahead(store, configured, warming, slots)
    assert warming.prepared == [wid] and warm.prepared == cold.prepared == []
    # Two sessions are now warm: a new request is used up and starts nothing.
    store.request_engine_warm(wid)
    assert not warm_ahead(store, configured, cold, slots)
    assert cold.prepared == [] and takes == [wid, None]
    assert store.one(workspaces, id=wid)["engine_warm_requested"] is None


def test_a_joining_slot_shares_the_first_slot_deadline(tmp_path, monkeypatch):
    from cytellect_worker import main
    from cytellect_worker.main import Slots, warm_ahead

    passed = [0.0]  # seconds that go by for the worker without a wait here
    monkeypatch.setattr(main, "time", SimpleNamespace(time=time.time, sleep=time.sleep,
                                                      monotonic=lambda: time.monotonic() + passed[0]))
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "deadline"}).json()["id"]
    configured = warm_settings(settings, concurrency=3)
    slots = Slots(3)
    first, second = Warmable(slots), Warmable(slots)
    slots.sessions.extend([first, second, Warmable(slots)])

    def during(workspace_id):
        passed[0] += 5
        assert warm_ahead(store, configured, second, slots)  # its own limit would be WARM_AHEAD_SECONDS

    first.during = during
    store.request_engine_warm(wid)
    assert warm_ahead(store, configured, first, slots, timeout=45)
    assert first.timeouts[0] <= 45 and 0 < second.timeouts[0] <= first.timeouts[0] - 5

    # A slot that would join when no time is left starts nothing, and is idle again.
    late = Warmable(slots)

    def expired(workspace_id):
        passed[0] += 60
        assert not warm_ahead(store, configured, late, slots)
        assert slots.being_warmed() == {wid}

    first.during, first.warm = expired, None
    store.request_engine_warm(wid)
    slots.sessions[:] = [first, late, Warmable(slots)]
    assert warm_ahead(store, configured, first, slots, timeout=45)
    assert late.prepared == [] and slots.reserve() and slots.reserve() and not slots.reserve()


@pytest.mark.parametrize("answer", [False, RuntimeError("child failed")])
def test_a_failed_joining_slot_does_not_uncount_the_other(tmp_path, monkeypatch, answer):
    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "one fails"}).json()["id"]
    run = add_job(store, wid, 10, step(0, 0))
    executed = fake_execute(monkeypatch, store)
    configured = warm_settings(settings, concurrency=3)
    slots = Slots(3)
    cold = Slot().session
    failing = Warmable(slots, answer=answer)
    seen = []

    def during(workspace_id):
        assert not warm_ahead(store, configured, failing, slots)
        seen.append(slots.being_warmed())
        seen.append(process_one(store, configured, cold, 3, slots.warming, slots.enough_warm, slots.being_warmed))

    warming = Prepared(during=during)
    slots.sessions.extend([warming, failing, cold])
    store.request_engine_warm(wid)
    assert warm_ahead(store, configured, warming, slots)
    assert failing.prepared == [wid] and failing.warm_for() is None
    assert seen == [{wid}, False] and executed == []
    assert slots.being_warmed() == set() and warming.warm_for() == wid
    # Not retried: the failed slot's next idle poll starts nothing.
    assert not warm_ahead(store, configured, failing, slots) and failing.prepared == [wid]
    assert process_one(store, configured, warming, 3, slots.warming, slots.enough_warm, slots.being_warmed)
    assert executed == [run]


class Child:
    """A child process as `AnalysisSession.serves` sees it: running, or ended with `code`."""

    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


def test_a_session_serves_a_workspace_exactly_when_a_job_of_it_keeps_the_child():
    session = AnalysisSession()
    assert not session.serves("w1")  # no child
    session.process = Child()
    assert session.serves("w1") and session.serves("w2")  # a fresh child serves any workspace
    session.workspace = "w1"
    assert session.serves("w1") and not session.serves("w2")
    session.jobs = AnalysisSession.MAX_JOBS
    assert not session.serves("w1")
    session.jobs, session.process = 0, Child(3)
    assert not session.serves("w1")  # ended
    session.process = None  # stopped: `stop` leaves the workspace set
    assert session.workspace == "w1" and not session.serves("w1")


class Restartable(AnalysisSession):
    """An analysis session whose child is a `Child`, with or without an engine; it records starts and stops and may
    run `during_stop` while its child is stopped."""

    def __init__(self, workspace=None, fails=False, engine=False, during_stop=None):
        super().__init__()
        self.starts, self.stops, self.fails, self.engine, self.during_stop = 0, 0, fails, engine, during_stop
        if workspace is not None:
            self.process, self.workspace = Child(), workspace

    def has_engine(self):
        return self.process is not None and self.engine

    def start(self):
        self.starts += 1
        if self.fails:
            raise OSError("blocked")
        self.process, self.workspace, self.jobs, self._analysed, self.engine = Child(), None, 0, None, False

    def stop(self):
        self.stops += 1
        if self.during_stop is not None:
            self.during_stop()
        self.process = None
        return True


def test_after_a_warm_ahead_an_idle_slot_bound_to_another_workspace_gets_a_fresh_child_once(tmp_path, monkeypatch):
    from cytellect_worker.main import Slots, refresh_idle, slot_step, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    target, other = two_workspaces(client)
    executed = fake_execute(monkeypatch, store)
    configured = warm_settings(settings, concurrency=4)
    slots = Slots(4)
    bound, serving, broken = Restartable(other), Restartable(target), Restartable(other, fails=True)
    engine = Restartable(other, engine=True)
    assert not refresh_idle(bound, slots)  # nothing was warmed ahead

    def during(workspace_id):
        assert not refresh_idle(bound, slots)  # not while a slot warms ahead

    warming = Prepared(during=during)
    slots.sessions.extend([warming, bound, serving, broken])
    store.request_engine_warm(target)
    assert warm_ahead(store, configured, warming, slots)
    assert bound.starts == 0
    # A waiting job goes first, even of another workspace.
    job = add_job(store, other, 10)
    assert slot_step(store, configured, bound, slots)
    assert executed == [job] and bound.starts == 0 and bound.workspace == other
    # The next idle poll replaces the child (it has no engine) with an unbound one, once.
    assert slot_step(store, configured, bound, slots)
    assert bound.stops == bound.starts == 1 and bound.workspace is None and bound.serves(target)
    assert not slot_step(store, configured, bound, slots) and bound.starts == 1
    # A slot that serves the workspace, and one whose child holds an engine (another workspace's warm JVM), are left
    # alone, for good.
    assert not refresh_idle(serving, slots) and serving.starts == serving.stops == 0
    assert not refresh_idle(engine, slots) and not refresh_idle(engine, slots)
    assert engine.starts == engine.stops == 0 and engine.workspace == other
    # A child that cannot start is not a final decision: a later poll tries again, until one starts.
    assert not refresh_idle(broken, slots) and broken.starts == 1 and broken.process is None
    assert not refresh_idle(broken, slots) and broken.starts == 2
    broken.fails = False
    assert refresh_idle(broken, slots) and broken.starts == 3 and broken.workspace is None
    assert not refresh_idle(broken, slots) and broken.starts == 3


def test_no_child_is_replaced_after_a_warm_ahead_in_which_no_engine_answered(tmp_path):
    from cytellect_worker.main import Slots, refresh_idle, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    target, other = two_workspaces(client)
    slots = Slots(3)
    bound = Restartable(other)
    slots.sessions.extend([Prepared(answer=False), bound])
    store.request_engine_warm(target)
    assert not warm_ahead(store, warm_settings(settings, concurrency=3), slots.sessions[0], slots)
    assert not refresh_idle(bound, slots) and bound.starts == bound.stops == 0


def test_a_slot_counts_busy_while_its_child_is_replaced(tmp_path):
    from cytellect_worker.main import Slots, refresh_idle, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    target, other = two_workspaces(client)
    slots = Slots(2)
    seen = []
    bound = Restartable(other, during_stop=lambda: seen.append(slots.reserve()))
    slots.sessions.extend([Prepared(), bound])
    store.request_engine_warm(target)
    assert warm_ahead(store, warm_settings(settings), slots.sessions[0], slots)
    assert refresh_idle(bound, slots)
    # While it stopped its child, the other slot could not reserve itself: this one was not idle.
    assert seen == [False] and slots.reserve()


def test_has_engine_reports_a_running_descendant_of_the_child(tmp_path, monkeypatch):
    fake_child(tmp_path, monkeypatch, """
        import subprocess, sys
        command = sys.stdin.readline().strip()
        if command == "engine":
            subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        print("ready", flush=True)
        sys.stdin.readline()
    """)
    session = AnalysisSession()
    assert not session.has_engine()  # no child
    for command, expected in (("plain", False), ("engine", True)):
        session.start()
        try:
            session.process.stdin.write(command + "\n")
            session.process.stdin.flush()
            deadline = time.monotonic() + 30
            while session.answer() != "ready":
                assert time.monotonic() < deadline
                time.sleep(0.05)
            assert session.has_engine() is expected
        finally:
            session.observed = {child.pid: child for child in
                                psutil.Process(session.process.pid).children(recursive=True)}
            session.stop()
    # When the descendants cannot be read, the session counts as holding an engine.
    session.start()
    try:
        def unreadable(pid):
            raise psutil.AccessDenied(pid)

        monkeypatch.setattr(supervision.psutil, "Process", unreadable)
        assert session.has_engine()
    finally:
        monkeypatch.undo()
        session.stop()


def test_three_slot_threads_warm_one_workspace_ahead_on_two_of_them(tmp_path, monkeypatch):
    """Real slot threads with a fake child that answers a warm descriptor after a moment."""
    import threading

    from cytellect_worker import main

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "threads"}).json()["id"]
    fake_child(tmp_path, monkeypatch, """
        import sys, time
        for line in sys.stdin:
            print("read", flush=True)
            time.sleep(1)
            print("done", flush=True)
    """)
    created = []

    class Recorded(main.Slots):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(self)

    monkeypatch.setattr(main, "Slots", Recorded)
    store.request_engine_warm(wid)
    stopped = threading.Event()
    threads, failures = main.start_slots(store, warm_settings(settings, concurrency=3), stopped, 0.05)
    try:
        deadline = time.monotonic() + 30
        while not (created and sum(session.warm_for() == wid for session in created[0].sessions) == 2
                   and not created[0].being_warmed()):
            assert time.monotonic() < deadline and not failures
            time.sleep(0.05)
        time.sleep(0.5)
        assert sum(session.warm_for() == wid for session in created[0].sessions) == 2 and not failures
        assert len(created[0].sessions) == 3
    finally:
        stopped.set()
        for thread in threads:
            thread.join(timeout=30)
    assert not list(store.safe_path("runs").glob(".warm-*"))


def test_a_warm_request_is_taken_only_by_a_slot_that_acts_on_it(tmp_path, monkeypatch):
    """`wanted` answers True (take), False (leave for another slot) or None (clear: no slot needs to act)."""
    client, app, _ = authenticated(tmp_path)
    store = app.state.store
    first, second = two_workspaces(client)
    third = client.post("/v1/workspaces", headers=HEADERS, json={"title": "third"}).json()["id"]
    fourth = client.post("/v1/workspaces", headers=HEADERS, json={"title": "fourth"}).json()["id"]
    store.request_engine_warm(first, now=1000.0)
    store.request_engine_warm(second, now=1010.0)
    store.request_engine_warm(third, now=1020.0)
    store.request_engine_warm(fourth, now=1000.0 - store.ENGINE_WARM_REQUEST_SECONDS - 5)  # stale
    asked = []
    answers = {third: False, second: None, first: True}

    def wanted(workspace_id):
        asked.append(workspace_id)
        return answers[workspace_id]

    assert store.take_engine_warm_request(now=1030.0, wanted=wanted) == first
    assert asked == [third, second, first]  # newest first; the stale one is not asked
    requested = {wid: store.one(workspaces, id=wid)["engine_warm_requested"] for wid in (first, second, third, fourth)}
    assert requested == {first: None, second: None, third: 1020.0, fourth: None}
    # After a request is taken, the older ones are not asked and stay.
    store.request_engine_warm(first, now=1000.0)
    asked.clear()
    answers.update({third: True})
    assert store.take_engine_warm_request(now=1030.0, wanted=wanted) == third and asked == [third]
    assert store.one(workspaces, id=first)["engine_warm_requested"] == 1000.0
    # Nothing wanted: None, and only the requests answered None are cleared.
    store.request_engine_warm(second, now=1010.0)
    answers.update({first: False, second: None})
    assert store.take_engine_warm_request(now=1030.0, wanted=wanted) is None
    assert store.one(workspaces, id=first)["engine_warm_requested"] == 1000.0
    assert store.one(workspaces, id=second)["engine_warm_requested"] is None
    # Without `wanted`, the newest fresh request is taken, as before.
    assert store.take_engine_warm_request(now=1030.0) == first


def test_a_fresh_warm_slot_leaves_the_request_for_a_slot_that_can_start_an_engine(tmp_path, monkeypatch):
    from cytellect_worker.main import Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "fresh"}).json()["id"]
    takes = counted_takes(monkeypatch, store)
    slots = Slots(3)
    warm, cold = Warmable(slots, warm=wid), Warmable(slots)
    slots.sessions.extend([warm, cold, Warmable(slots)])
    configured = warm_settings(settings, concurrency=3)
    store.request_engine_warm(wid)
    # The warm slot polls first: it has nothing to do, another slot could start an engine, so the request stays.
    assert not warm_ahead(store, configured, warm, slots)
    assert takes == [None] and store.one(workspaces, id=wid)["engine_warm_requested"] is not None
    assert warm.prepared == []
    # The cold slot takes it and starts.
    assert warm_ahead(store, configured, cold, slots)
    assert cold.prepared == [wid] and takes == [None, wid]
    # Two slots: one warm session is enough and none is stale, so the request is cleared without a start.
    two = Slots(2)
    warm, cold = Warmable(two, warm=wid), Warmable(two)
    two.sessions.extend([warm, cold])
    store.request_engine_warm(wid)
    assert not warm_ahead(store, warm_settings(settings), warm, two)
    assert store.one(workspaces, id=wid)["engine_warm_requested"] is None
    assert warm.prepared == cold.prepared == []


def test_a_stale_warm_session_warms_its_engine_again_without_counting_toward_the_limit(tmp_path):
    from cytellect_worker.main import WARM_KEEP_SECONDS, Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "keep"}).json()["id"]
    configured = warm_settings(settings, concurrency=4)
    slots = Slots(4)
    stale, other_stale, cold = (Warmable(slots, warm=wid, age=WARM_KEEP_SECONDS + 1),
                                Warmable(slots, warm=wid, age=WARM_KEEP_SECONDS + 5), Warmable(slots))
    slots.sessions.extend([stale, other_stale, cold, Warmable(slots)])

    def during(workspace_id):
        assert slots.being_warmed() == {wid}
        # A second stale-warm session joins the same target; two warm sessions reach the limit for a cold one.
        assert warm_ahead(store, configured, other_stale, slots)
        assert not warm_ahead(store, configured, cold, slots)
        assert slots.being_warmed() == {wid}

    stale.during = during
    store.request_engine_warm(wid)
    assert warm_ahead(store, configured, stale, slots)
    assert stale.prepared == other_stale.prepared == [wid] and cold.prepared == []
    assert stale.warm_age() == other_stale.warm_age() == 0.0 and slots.being_warmed() == set()
    # Fresh-warm now: a new request needs no slot and is cleared.
    store.request_engine_warm(wid)
    assert not warm_ahead(store, configured, stale, slots) and stale.prepared == [wid]
    assert store.one(workspaces, id=wid)["engine_warm_requested"] is None

    # A stale-warm session adds no engine: a cold slot still starts one beside it (three slots, limit two).
    three = Slots(3)
    stale, cold = Warmable(three, warm=wid, age=WARM_KEEP_SECONDS + 1), Warmable(three)
    three.sessions.extend([stale, cold, Warmable(three)])
    stale.during = lambda workspace_id: warm_ahead(store, configured, cold, three)
    store.request_engine_warm(wid)
    assert warm_ahead(store, warm_settings(settings, concurrency=3), stale, three)
    assert stale.prepared == cold.prepared == [wid]


def test_a_cold_slot_joins_only_with_enough_time_left_while_a_stale_warm_one_still_acts(tmp_path):
    from cytellect_worker.main import WARM_AHEAD_JOIN_SECONDS, WARM_KEEP_SECONDS, Slots, warm_ahead

    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "late"}).json()["id"]
    configured = warm_settings(settings, concurrency=4)

    def joined(joiner, timeout):
        slots = Slots(4)
        first = Warmable(slots)
        joiner.slots = slots
        slots.sessions.extend([first, joiner, Warmable(slots), Warmable(slots)])
        results = []
        first.during = lambda workspace_id: results.append(warm_ahead(store, configured, joiner, slots))
        store.request_engine_warm(wid)
        # The first slot is not held to the join rule: it starts with its whole (here short) limit.
        assert warm_ahead(store, configured, first, slots, timeout=timeout) and first.prepared == [wid]
        return results[0]

    late = Warmable()
    assert not joined(late, WARM_AHEAD_JOIN_SECONDS - 5)
    assert late.prepared == [] and late.stops == 0  # it keeps its child
    stale = Warmable(warm=wid, age=WARM_KEEP_SECONDS + 1)
    assert joined(stale, WARM_AHEAD_JOIN_SECONDS - 5) and stale.prepared == [wid]
    late = Warmable()
    assert joined(late, WARM_AHEAD_JOIN_SECONDS + 5) and late.prepared == [wid]
