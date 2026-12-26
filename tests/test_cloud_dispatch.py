"""How the Web service hands its waiting jobs to containers (cloud/dispatch.py), and when: before each answer that says that something
was queued (cloud/app.py). The containers are threads or lists of this process (fake_containers.py), and calculate nothing. What the
queue itself decides has its tests in test_cloud_job_queue.py.

A dispatcher works in two transactions, and asks the provider between them. The tests stop it at each of these places, lose the answer of
the database or of the provider there, and then look whether each job still runs once.
"""

import ast
import asyncio
import base64
import hashlib
import hmac
import itertools
import logging
import threading
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import pytest
from cytellect_api import workspace_runs
from cytellect_api.cloud import app as cloud_app
from cytellect_api.cloud import dispatch as dispatching
from cytellect_api.cloud import job_queue, tickets
from cytellect_api.cloud.dispatch import dispatch
from cytellect_api.db import (
    DIRECT_JOBS_WAITING,
    CommitUnanswered,
    Store,
    attempts,
    jobs,
    revisions,
    workspace_analysis_runs,
    workspaces,
)
from fake_containers import KEY, MANUAL, Containers, analysis, cloud, job, read, step, workspace
from sqlalchemy import update
from test_cloud_app import service, signed_in
from test_cloud_job_queue import CELLS, cancel
from test_concurrent_actions import IMAGES, together, upload

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _again_soon(monkeypatch):
    for module in (dispatching, cloud_app):
        monkeypatch.setattr(module, "AGAIN_SECONDS", 0.01)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path, workspace_retention_mode="manual")


@pytest.fixture
def settings(store):
    return cloud(store.root)


class Provider:
    """Does with each call what the next of `answers` says, and then what the last one says: an error is raised, a function is called with
    the ticket, anything else is the answer. The tickets are kept, and nothing is started."""

    def __init__(self, *answers):
        self.answers, self.calls, self.woken, self.lock = list(answers) or ["a call"], [], [], threading.Lock()

    def _answer(self, value):
        with self.lock:
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer(value) if callable(answer) else answer

    def spawn(self, pool, ticket):
        self.calls.append((pool, ticket))
        return self._answer(ticket)

    def wake(self, pool, count):
        self.woken.append((pool, count))
        self._answer(None)

    def attempts(self):
        """Each ticket once, by the job that it is for."""
        return list(dict.fromkeys((read(ticket)["job"], read(ticket)["attempt"]) for _, ticket in self.calls))


def started(store, ticket, now=None):
    """What the route does for a container (K12-2)."""
    claims = read(ticket)
    with store.transaction() as conn:
        return job_queue.start(conn, claims["job"], claims["attempt"], claims["stage"], "a version", store.now(conn) if now is None else now)


def state(store, jid, *names):
    found = store.one(jobs, id=jid)
    return tuple(found[name] for name in names)


# The ticket

def test_a_ticket_names_one_attempt_and_holds_nothing_else(store, settings):
    wid = workspace(store, "lab")
    here, there = step(store, wid), step(store, wid, 1, config=CELLS)
    provider = Provider()
    assert dispatch(store, settings, provider) == 2
    for pool, ticket in provider.calls:
        version, content, signature = ticket.split(".")
        signed = b"cytellect-ticket.v1." + base64.urlsafe_b64decode(content + "=" * (-len(content) % 4))
        jid, stage = {"cpu": (here, "main"), "gpu": (there, "gpu")}[pool]
        attempt, until = state(store, jid, "lease", "lease_until")
        assert version == "v1" and read(ticket) == {"use": "start", "env": "production", "job": jid, "attempt": attempt, "stage": stage, "exp": int(until)}
        assert signature == base64.urlsafe_b64encode(hmac.new(bytes(32), signed, hashlib.sha256).digest()).rstrip(b"=").decode()
        assert "=" not in ticket
    assert state(store, here, "call_id") == ("a call",)
    assert len(provider.calls) == 2


@pytest.mark.parametrize("key", ["", KEY[:-1], KEY + "A", KEY[:-1] + "+", KEY[:-1] + "/", KEY + "\n", KEY + "==", "é" * 43])
def test_nothing_is_signed_with_another_key(key):
    with pytest.raises(ValueError, match="ticket_key_invalid"):
        tickets.make(key, {})
    assert tickets.key_of(KEY) == tickets.key_of(KEY + "=") == bytes(32)


# Two callers

def test_two_callers_do_every_job_once(store):
    """What the unit has to reach. Three laboratories, both kinds of containers, and dispatchers that also follow each other's jobs."""
    settings = cloud(store.root, cpu_containers=3, gpu_containers=2)
    containers, waiting = Containers(store, settings, seconds=0.02), Counter()
    for lab in ("a", "b", "c"):
        wid = workspace(store, lab)
        waiting.update((step(store, wid, field), "main") for field in range(5))
        for field in range(3):
            cells = step(store, wid, field, 1, config=CELLS)
            waiting.update([(cells, "gpu"), (cells, "main")])
        waiting.update((job(store, wid), "main") for _ in range(2))

    def caller():
        dispatch(store, settings, containers)
        containers.wait()

    together(store, caller, caller)
    assert Counter((jid, stage) for jid, stage, _ in containers.ended) == waiting and all(ended for *_, ended in containers.ended)
    assert containers.refused == [] and len(containers.asked) == sum(waiting.values()) == len(store.rows(attempts))
    assert {(row["state"], row["attempts"], row["lease_until"]) for row in store.rows(jobs)} == {("succeeded", 1, 0)}


# The provider

def test_a_provider_that_fails_once_is_asked_again(store, settings):
    jid = job(store, workspace(store))
    provider = Provider(ConnectionError("a private address"), "the second call")
    assert dispatch(store, settings, provider) == 1
    (_, first), (_, second) = provider.calls
    assert first == second and state(store, jid, "state", "call_id", "attempts", "dispatches") == ("running", "the second call", 1, 1)


def test_a_job_that_the_provider_does_not_take_waits(store, settings, caplog):
    wid = workspace(store)
    lost, kept = job(store, wid, 1.0), job(store, wid, 2.0)

    def answer(ticket):
        if read(ticket)["job"] == lost:
            raise ConnectionError(ticket)
        return "a call"

    provider = Provider(answer)
    with caplog.at_level(logging.DEBUG):
        assert dispatch(store, settings, provider) == 1
    assert Counter(jid for jid, _ in ((read(ticket)["job"], None) for _, ticket in provider.calls)) == {lost: 2, kept: 1}
    assert state(store, lost, "state", "waiting", "attempts", "dispatches", "lease_until") == ("queued", "workers", 0, 0, 0)
    assert state(store, kept, "state", "call_id") == ("running", "a call")
    # The log names what happened, and holds no ticket.
    assert caplog.text.count("spawn_failed ConnectionError") == 2 and "v1." not in caplog.text
    # Only the maintenance tries it again, until a container starts.
    assert dispatch(store, settings, provider) == 0 and len(provider.calls) == 3
    assert started(store, next(ticket for _, ticket in provider.calls if read(ticket)["job"] == kept)) is not None
    assert dispatch(store, settings, Provider()) == 1


def test_a_provider_that_says_nothing_is_given_up(store, settings, monkeypatch):
    """The containers that it started all the same are refused, or keep their job where they came first."""
    monkeypatch.setattr(dispatching, "SPAWN_SECONDS", 1.5)
    wid, silent = workspace(store), threading.Event()
    late, early = job(store, wid, 1.0), job(store, wid, 2.0)

    def answer(ticket):
        if read(ticket)["job"] == early:
            started(store, ticket)
        silent.wait(120)

    provider, began = Provider(answer), time.monotonic()
    try:
        dispatch(store, settings, provider)
        assert time.monotonic() - began < 30
        assert len(provider.calls) == 4  # Each was asked for twice: two containers can come with one ticket.
        assert state(store, late, "state", "waiting") == ("queued", "workers") and state(store, early, "state", "attempts") == ("running", 1)
        tickets_of = {read(ticket)["job"]: ticket for _, ticket in provider.calls}
        assert started(store, tickets_of[late]) is None and started(store, tickets_of[early]) is None
        assert len(store.rows(attempts)) == 1
    finally:
        silent.set()


def test_as_many_containers_are_asked_for_as_may_run(store):
    settings, wid = cloud(store.root, cpu_containers=3, gpu_containers=2), workspace(store)
    for field in range(4):
        step(store, wid, field), step(store, wid, field, config=CELLS)
    provider = Provider()
    assert dispatch(store, settings, provider) == 5 and dispatch(store, settings, provider) == 0
    assert Counter(pool for pool, _ in provider.calls) == {"cpu": 3, "gpu": 2}


def test_eight_containers_are_asked_for_at_the_same_time(store, settings):
    wid = workspace(store)
    for _ in range(9):
        job(store, wid)
    eight, now, most, lock, numbers = threading.Barrier(8, timeout=60), [0], [0], threading.Lock(), itertools.count()

    def answer(_ticket):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
            number = next(numbers)
        if number < 8:
            eight.wait()
            time.sleep(0.3)  # The ninth would come now.
        with lock:
            now[0] -= 1
        return "a call"

    provider = Provider(answer)
    assert dispatch(store, settings, provider) == 9 and (most[0], len(provider.calls)) == (8, 9)


def test_a_container_can_start_before_the_provider_has_answered(store, settings):
    """No transaction is open while the provider is asked: the container needs one of its own."""
    jid = job(store, workspace(store))
    assert dispatch(store, settings, Provider(lambda ticket: started(store, ticket)["id"])) == 1
    assert state(store, jid, "state", "call_id", "dispatches") == ("running", jid, 0)


# A dispatcher that stops, and answers of the database that are lost

def play(store, provider, now, done):
    """Every container that was asked for comes, does its job, and is counted by it."""
    for _, ticket in provider.calls:
        claims = read(ticket)
        if started(store, ticket, now) is not None:
            with store.transaction() as conn:
                assert job_queue.finish(store, conn, claims["job"], claims["attempt"], claims["stage"], result_dir="a result", error=None,
                                        outcome=None, seconds=1.0, now=now)
            done.append(claims["job"])
    provider.calls.clear()


@contextmanager
def losing_the_answer_to_commit(store, turn, saved):
    """The `turn`-th transaction of the block is carried out or not, and nobody hears which."""
    answered, turns = store._commit, itertools.count(1)

    @contextmanager
    def commit():
        lost = next(turns) == turn
        if lost and not saved:
            raise CommitUnanswered
        with answered():
            yield
        if lost:
            raise CommitUnanswered

    store._commit = commit
    try:
        yield
    finally:
        store._commit = answered


@pytest.mark.parametrize("saved", [True, False], ids=["saved", "not-saved"])
@pytest.mark.parametrize("turn", [1, 2], ids=["handed-over", "asked-for"])
def test_a_lost_answer_of_the_database_loses_no_job_and_repeats_none(store, settings, monkeypatch, turn, saved):
    wid, done, begun = workspace(store), [], time.time()
    waiting = [job(store, wid, float(index)) for index in range(12)]
    failing = {waiting[0], waiting[1]}

    def answer(ticket):
        if read(ticket)["job"] in failing:
            raise ConnectionError
        return "a call"

    provider = Provider(answer)
    with losing_the_answer_to_commit(store, turn, saved), pytest.raises(CommitUnanswered):
        dispatch(store, settings, provider)
    asked_for = len(provider.attempts())
    assert asked_for == (0 if turn == 1 else 9)
    monkeypatch.setattr(store, "now", lambda conn: begun)
    dispatch(store, settings, provider)  # As the layer does, a second later.
    play(store, provider, begun, done)
    failing.clear()
    monkeypatch.setattr(store, "now", lambda conn: begun + 600)  # The next maintenance.
    dispatch(store, settings, provider, None, probe=True)
    play(store, provider, begun + 600, done)
    dispatch(store, settings, provider)
    play(store, provider, begun + 600, done)
    assert Counter(done) == Counter(waiting) and {(row["state"], row["attempts"]) for row in store.rows(jobs)} == {("succeeded", 1)}


def test_the_containers_of_a_dispatcher_that_stops_do_their_jobs(store, settings, monkeypatch):
    """Its process ends after it has asked for them. The one that nobody took comes back when its time is over."""
    wid, done, begun = workspace(store), [], time.time()
    lost, kept = job(store, wid, 1.0), job(store, wid, 2.0)

    def answer(ticket):
        if read(ticket)["job"] == lost:
            raise ConnectionError
        return "a call"

    def stopped(*_):
        raise SystemExit

    provider = Provider(answer)
    with monkeypatch.context() as patch, pytest.raises(SystemExit):
        patch.setattr(job_queue, "give_back", stopped)
        dispatch(store, settings, provider)
    play(store, Provider(), begun, done)
    provider.calls = [call for call in provider.calls if read(call[1])["job"] == kept]
    play(store, provider, begun, done)
    assert done == [kept] and state(store, lost, "state", "started") == ("running", None)
    monkeypatch.setattr(store, "now", lambda conn: begun + 300)
    provider = Provider()
    assert dispatch(store, settings, provider) == 1
    play(store, provider, begun + 300, done)
    assert done == [kept, lost] and state(store, lost, "state", "attempts") == ("succeeded", 1)


# The three ways to hand over

def test_the_places_of_a_run_that_is_cancelled_at_once_go_to_the_next_laboratory(store, settings):
    """Its containers are on their way by then. Each of them is refused, and what waits for its place must not wait for the maintenance."""
    here, there = workspace(store, "a"), workspace(store, "b")
    given_up = [step(store, here, field) for field in range(9)]
    provider = Provider()
    assert dispatch(store, settings, provider) == 9
    kept = [step(store, there, field) for field in range(3)]
    for jid in given_up:
        cancel(store, jid)
    assert dispatch(store, settings, provider) == 0  # Until they answer, nobody knows whether they work.
    containers = Containers(store, settings)
    for pool, ticket in provider.calls:
        containers.spawn(pool, ticket)
    containers.wait()
    assert len(containers.refused) == 9 and sorted(containers.ended) == sorted((jid, "main", True) for jid in kept)
    assert {state(store, jid, "state", "lease_until") for jid in given_up} == {("cancelled", 0)}


def test_nothing_changes_while_it_is_off_or_nothing_starts_containers(store, settings, monkeypatch):
    jid, provider = job(store, workspace(store)), Provider()
    before = store.one(jobs, id=jid)
    monkeypatch.setattr(dispatching, "advance_workspace_runs", lambda *_: pytest.fail("a run went on"))
    assert dispatch(store, cloud(store.root, dispatch_mode="off"), provider, None, probe=True) == 0
    assert dispatch(store, settings, None, None, probe=True) == 0
    assert provider.calls == provider.woken == [] and store.one(jobs, id=jid) == before


def test_containers_that_fetch_their_jobs_are_woken(store):
    settings, wid = cloud(store.root, dispatch_mode="pull", cpu_containers=3), workspace(store)
    provider = Provider(ConnectionError(), None)
    assert dispatch(store, settings, provider) == 0 and provider.woken == []
    waiting = [step(store, wid, field) for field in range(5)]
    assert dispatch(store, settings, provider) == 3
    assert provider.woken == [("cpu", 3)] * 2 and provider.calls == []  # The first call failed.
    step(store, wid, config=CELLS)
    provider.woken.clear()
    assert dispatch(store, settings, provider) == 4 and sorted(provider.woken) == [("cpu", 3), ("gpu", 1)]
    assert {state(store, jid, "state") for jid in waiting} == {("queued",)}


def test_a_probe_reaches_the_queue(store, settings):
    jid = job(store, workspace(store))
    assert dispatch(store, settings, Provider(ConnectionError())) == 0 and dispatch(store, settings, Provider()) == 0
    provider = Provider()
    assert dispatch(store, settings, provider, probe=True) == 1 and provider.attempts()[0][0] == jid


# Runs, through the API

@pytest.fixture
def running(tmp_path):
    """The Web service with someone who is signed in, and `begin`: a workspace with images, and a run on them."""
    app = service(tmp_path, ticket_key=KEY, cpu_containers=2, gpu_containers=1)
    client = signed_in(app)

    def begin(images, name="run"):
        wid = client.post("/v1/workspaces", json={"title": name}).json()["id"]
        fields = [upload(client, wid, image).json()["id"] for image in images]
        client.put(f"/v1/workspaces/{wid}/analysis-spec", json={
            "version": 0, "spec": {"channel_assignment_version": 0, "target": "cell"}}).raise_for_status()
        begun = client.post(f"/v1/workspaces/{wid}/runs", json={"request_id": name, "spec_version": 1, "target": "cell", "field_ids": fields})
        assert begun.status_code == 202, begun.text
        return wid, begun.json()["id"]

    return app, client, begin


def test_a_run_goes_on_from_one_job_to_the_next_until_its_end(running):
    """Nobody asks for it again: each job that ends lets the next ones begin. The images are registered public ones."""
    app, client, begin = running
    store = app.state.store
    containers = app.state.spawner = Containers(store, app.state.settings, seconds=0.01)
    wid, run = begin(IMAGES)
    containers.wait()
    seen = client.get(f"/v1/workspaces/{wid}/runs/{run}").json()
    assert (seen["state"], [found["state"] for found in seen["steps"]]) == ("succeeded", ["succeeded"] * 6)
    assert len(containers.asked) == len({claims["job"] for _, claims in containers.asked}) == 6


def test_a_step_is_shown_as_waiting_until_its_container_has_started(running):
    app, client, begin = running
    provider = app.state.spawner = Provider()
    wid, run = begin(IMAGES[:2])

    def steps():
        return [(found["state"], "started" in found) for found in client.get(f"/v1/workspaces/{wid}/runs/{run}").json()["steps"]]

    assert len(provider.calls) == 2 and steps() == [("queued", False)] * 2
    assert started(app.state.store, provider.calls[0][1]) is not None
    assert sorted(steps()) == [("queued", False), ("running", True)]


def test_a_workspace_queues_steps_for_all_containers_however_many_others_wait(running, monkeypatch):
    """Two for the CPU and one for the GPU. On a PC there is a limit for all workspaces together."""
    app, _, begin = running
    store, settings = app.state.store, app.state.settings
    monkeypatch.setattr(workspace_runs, "RUN_STEPS_PER_WORKSPACE", 1)
    monkeypatch.setattr(workspace_runs, "RUN_STEPS_IN_ALL", 1)
    begun = [begin(IMAGES[:5], name)[0] for name in ("first", "second", "third")]
    assert store.rows(jobs) == []  # There is nothing that starts containers yet.

    def queued():
        return [len(store.rows(jobs, workspace_id=wid)) for wid in begun]

    dispatch(store, settings, Provider())
    assert queued() == [0, 0, 0]
    dispatch(store, settings, Provider(), begun[1:2])
    assert queued() == [0, 3, 0]
    assert {row["state"] for row in store.rows(workspace_analysis_runs, workspace_id=begun[0])} == {"queued"}
    dispatch(store, settings, Provider(), None)
    assert queued() == [3, 3, 3]


def test_the_work_of_one_laboratory_refuses_no_request_of_another(running):
    """Both ways to ask for something by itself: an analysis, and everything else (app.py, `queue`)."""
    app, client, _ = running
    store, there = app.state.store, {}
    for lab in ("a", "b"):
        wid = client.post("/v1/workspaces", json={"title": lab}).json()["id"]
        rid = analysis(store, wid, {"field_ids": [upload(client, wid, IMAGES[0]).json()["id"]], **MANUAL}, "succeeded")
        with store.transaction() as conn:  # As W06-1 writes it.
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(lab_id=lab))
            conn.execute(update(revisions).where(revisions.c.id == rid).values(result_dir="a result"))
        there[lab] = wid, rid
    for _ in range(DIRECT_JOBS_WAITING):
        job(store, there["a"][0])

    def ask(lab):
        wid, rid = there[lab]
        request = {"recipe": {"region_set_id": "cell", "label": "Cells", "source": "manual"}, "measurement": {"version": "1.1.0", "mode": "raw_intensity"}}
        return [client.post(f"/v1/workspaces/{wid}/region-analyses", json=request).status_code, client.post(f"/v1/revisions/{rid}/export").status_code]

    assert (ask("a"), ask("b")) == ([429, 429], [202, 202])


# Before the answer

@pytest.fixture
def answering(tmp_path, monkeypatch):
    """The Web service with a route for each answer, and what the dispatcher was called with. It does what `outcomes` says next."""
    app, calls, outcomes = service(tmp_path), [], []

    def called(store, settings, spawner, workspace_ids):
        calls.append(list(workspace_ids))
        assert (store, settings, spawner) == (app.state.store, app.state.settings, app.state.spawner)
        if outcomes and (error := outcomes.pop(0)):
            raise error
        return 1

    for status in (200, 201, 202, 204, 409, 503):
        app.add_api_route(f"/v1/answer/{status}", lambda status=status: cloud_app.JSONResponse({"status": status}, status) if status != 204 else None,
                          methods=["GET"], status_code=status)
    app.add_api_route("/v1/workspaces/{wid}/runs", lambda wid: {}, methods=["PATCH"], status_code=202)
    monkeypatch.setattr(cloud_app, "dispatch", called)
    app.state.spawner = object()
    return app, signed_in(app), calls, outcomes


def test_only_an_answer_that_something_was_queued_hands_over(answering):
    _, client, calls, _ = answering
    for status in (200, 201, 204, 409, 503):
        assert client.get(f"/v1/answer/{status}").status_code == status and calls == []
    assert client.get("/v1/answer/202").status_code == 202 and calls == [[]]
    # A run that has begun has no job yet: its workspace is named.
    assert client.patch("/v1/workspaces/w-1/runs").status_code == 202 and calls == [[], ["w-1"]]


@pytest.mark.parametrize("error", [cloud_app.HTTPException(503, "busy_try_again"), CommitUnanswered(), RuntimeError("a private name")],
                         ids=lambda error: type(error).__name__)
def test_the_answer_stays_202_when_nothing_could_be_handed_over(answering, caplog, error):
    """The job is saved. The next one that ends hands it over, or the maintenance."""
    _, client, calls, outcomes = answering
    outcomes[:] = [error, None]
    assert client.get("/v1/answer/202").status_code == 202 and len(calls) == 2 and "dispatch_failed" not in caplog.text
    outcomes[:] = [error, error]
    assert client.get("/v1/answer/202").json() == {"status": 202} and len(calls) == 4
    assert caplog.text.count(f"dispatch_failed {type(error).__name__}") == 1 and "a private name" not in caplog.text


def test_the_answer_waits_until_the_jobs_are_handed_over(tmp_path, monkeypatch):
    """Cloud Run may take the time of this container away as soon as it has answered."""
    order = []
    monkeypatch.setattr(cloud_app, "dispatch", lambda *_: (time.sleep(0.05), order.append("handed over")))

    async def application(scope, receive, send):
        await send({"type": "http.response.start", "status": 202, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def send(message):
        order.append(message["type"])

    app = service(tmp_path)
    app.state.spawner = object()
    layer = cloud_app.HandsOver(application, app, app.state.settings, app.state.store)
    asyncio.run(layer({"type": "http", "path": "/v1/x"}, None, send))
    assert order == ["handed over", "http.response.start", "http.response.body"]


QUEUEING = {"queue", "enqueue_region", "enqueue_region_job", "child_revision"}


def test_every_route_that_queues_a_job_says_so_with_202():
    """Another answer would leave the job to the maintenance, which comes every ten minutes."""
    queueing, accepted = set(), set()
    for path in sorted((ROOT / "services/api/src/cytellect_api").glob("*.py")):
        for route in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for made in route.decorator_list if isinstance(route, ast.FunctionDef | ast.AsyncFunctionDef) else ():
                if not (isinstance(made, ast.Call) and isinstance(made.func, ast.Attribute) and ast.unparse(made.func.value) == "api" and made.args):
                    continue
                name = (made.func.attr, ast.literal_eval(made.args[0]) if isinstance(made.args[0], ast.Constant) else "")
                called = {ast.unparse(call.func) for call in ast.walk(route) if isinstance(call, ast.Call)}
                if called & QUEUEING or "workspace_analysis_runs.insert" in called:
                    queueing.add(name)
                if any(word.arg == "status_code" and ast.unparse(word.value) == "202" for word in made.keywords):
                    accepted.add(name)
    assert accepted - queueing == {("post", "/v1/app/update")} and queueing <= accepted and len(queueing) == 21
