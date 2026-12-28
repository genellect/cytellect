"""What the Web service does every ten minutes (cloud/maintenance.py). The container that starts the jobs is a list; the time goes on where
the database says what time it is (Store.now)."""

import base64
import json
import time

import pytest
from cytellect_api.app import create_app
from cytellect_api.cloud import job_queue, maintenance
from cytellect_api.db import Store, jobs, revisions, uid, workspaces
from cytellect_api.purge import WORKSPACE_ROWS, purge_workspace
from fake_containers import cloud, do, job, step, workspace
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from statements import KEYS
from test_concurrent_actions import together

CLOCK = "tick@example.invalid"
TICK = "/v1/internal/maintenance/tick"
DAY = 86400.0


class Asked:
    """Each container that is asked for is gone at once: nobody hears of it again."""

    def __init__(self):
        self.pools = []

    def spawn(self, pool, ticket):
        self.pools.append(pool)
        return uid()


def token(**claims):
    """As Cloud Run hands it on: checked, and without its signature."""
    part = base64.urlsafe_b64encode(json.dumps({"email": CLOCK, "email_verified": True, **claims}).encode()).rstrip(b"=").decode()
    return f"Bearer e30.{part}.SIGNATURE_REMOVED_BY_GOOGLE"


def service(folder, **settings):
    from cytellect_api.cloud.cli import prepare_database
    chosen = cloud(folder, identity_keys=KEYS, maintenance_callers=(CLOCK,), **settings)
    store = Store.open(chosen)
    do(store, prepare_database, chosen.workspace_retention_mode)
    api = create_app(chosen)
    api.state.spawner = Asked()
    return api, TestClient(api, base_url="https://api.example", raise_server_exceptions=False)


@pytest.fixture
def later(monkeypatch):
    """Lets this many seconds pass."""
    passed, now = [0.0], Store.now
    monkeypatch.setattr(Store, "now", lambda self, conn: now(self, conn) + passed[0])
    return lambda seconds: passed.__setitem__(0, passed[0] + seconds)


def tick(client, **headers):
    return client.post(TICK, headers={"authorization": token(), **headers})


OTHER = token(email="entry@example.invalid")


@pytest.mark.parametrize("headers, status", [
    ({"Authorization": token()}, 200),
    ({"X-Serverless-Authorization": token()}, 200),
    ({"X-Serverless-Authorization": token(), "Authorization": OTHER}, 200),
    # The entry sends its own account in the first and can be made to hand on the second.
    ({"X-Serverless-Authorization": OTHER, "Authorization": token()}, 403),
    ({"X-Serverless-Authorization": "", "Authorization": token()}, 403),
    ({"Authorization": OTHER}, 403),
    ({}, 403),
    ({"Authorization": token(email_verified=False)}, 403),
    ({"Authorization": token(email_verified="true")}, 403),
    ({"Authorization": token(email=None)}, 403),
    ({"Authorization": token(email=[CLOCK])}, 403),
    *(({"Authorization": value}, 403) for value in (
        "", "Bearer", "Bearer ", CLOCK, f"Bearer {CLOCK}", "Bearer a.b", "Bearer a.b.c", "Bearer a.e30.c", "Bearer a.W10.c", "Bearer a.MQ.c",
        "Bearer a.=.c", "Bearer a.%.c", "Basic " + token().split()[1], token() + " more", token() + ".more")),
])
def test_only_the_clock_may_call(tmp_path, headers, status):
    _, client = service(tmp_path)
    answer = client.post(TICK, headers=headers)
    assert answer.status_code == status and (status == 200 or answer.json() == {"detail": "caller_not_allowed"})


def test_two_of_the_same_header_say_nothing(tmp_path):
    _, client = service(tmp_path)
    assert client.post(TICK, headers=[("authorization", token()), ("authorization", token())]).status_code == 403


def test_jobs_whose_containers_are_gone_are_handed_over_again(tmp_path, later):
    """JB-08 of tests.md."""
    api, client = service(tmp_path, cpu_containers=18)
    store = api.state.store
    mine = [step(store, workspace(store, f"lab-{index % 3}")) for index in range(18)]
    assert tick(client).json() == {"returned": 0, "handed": 18, "expired": 0, "running": 18, "waiting": 0}
    before = {row["id"]: row["lease"] for row in store.rows(jobs)}
    for jid, attempt in before.items():
        with store.transaction() as conn:
            assert job_queue.start(conn, jid, attempt, "main", "a version", store.now(conn))
    later(job_queue.REPORT_SECONDS - 5)
    assert tick(client).json()["returned"] == 0
    later(6)
    assert tick(client).json() == {"returned": 18, "handed": 18, "expired": 0, "running": 18, "waiting": 0}
    after = {row["id"]: row["lease"] for row in store.rows(jobs)}
    assert set(after) == set(mine) and not set(after.values()) & set(before.values()) and len(api.state.spawner.pools) == 36


@pytest.mark.parametrize("callers", [2, 8])
def test_two_calls_at_once_hand_each_job_over_once(tmp_path, callers):
    api, client = service(tmp_path, cpu_containers=30)
    store = api.state.store
    for index in range(20):
        job(store, workspace(store, "lab"), float(index))
    answers = together(store, *[lambda: tick(client)] * callers)
    assert [answer.status_code for answer in answers] == [200] * callers
    assert sum(answer.json()["handed"] for answer in answers) == 20 == len(api.state.spawner.pools)
    assert {row["dispatches"] for row in store.rows(jobs)} == {1}


def test_a_job_that_waits_for_containers_is_tried(tmp_path):
    api, client = service(tmp_path)
    store = api.state.store
    for _ in range(3):
        jid = job(store, workspace(store, "lab"))
        do(store, lambda conn, jid=jid: conn.execute(update(jobs).where(jobs.c.id == jid).values(waiting=job_queue.WORKERS)))
    assert tick(client).json() == {"returned": 0, "handed": 1, "expired": 0, "running": 1, "waiting": 2}


# Staging keeps an analysis for 30 days after its last use

STAGING = {"environment": "staging", "workspace_retention_mode": "ttl", "retention_seconds": 30 * 86400}


def kept(store, expires, **values):
    """A workspace with a file and a row in each of two tables."""
    wid = workspace(store, "lab", expires=expires, **values)
    folder = store.files.work("workspaces") / wid
    folder.mkdir(parents=True)
    (folder / "image.tif").write_bytes(b"pixels")
    do(store, lambda conn: conn.execute(revisions.insert().values(id=uid(), workspace_id=wid, config={}, state="succeeded", created=1.0)))
    job(store, wid)
    do(store, lambda conn: conn.execute(update(jobs).where(jobs.c.workspace_id == wid).values(state="succeeded")))
    return wid


def left(store, wid):
    with store.read() as conn:
        rows = sum(conn.execute(select(func.count()).select_from(table).where(table.c.workspace_id == wid)).scalar_one() for table in WORKSPACE_ROWS)
    return rows, (store.files.work("workspaces") / wid).exists(), store.one(workspaces, id=wid)["title"] != ""


def test_staging_removes_what_nobody_has_used_for_30_days(tmp_path):
    api, client = service(tmp_path, **STAGING)
    store, now = api.state.store, time.time()
    over, over_and_deleted = kept(store, now - 1), kept(store, now - DAY, deleted=True)
    one_day_left, used_again = kept(store, now + DAY), kept(store, now + 30 * DAY)
    assert tick(client).json()["expired"] == 2
    assert [left(store, wid) for wid in (over, over_and_deleted)] == [(0, False, False)] * 2
    assert [left(store, wid) for wid in (one_day_left, used_again)] == [(2, True, True)] * 2
    assert tick(client).json()["expired"] == 0


def test_production_removes_nothing_by_itself(tmp_path):
    api, client = service(tmp_path)
    wid = kept(api.state.store, time.time() - 400 * DAY)
    assert tick(client).json()["expired"] == 0 and left(api.state.store, wid) == (2, True, True)


def test_one_call_removes_five_and_the_next_the_rest(tmp_path):
    api, client = service(tmp_path, **STAGING)
    for index in range(7):
        kept(api.state.store, time.time() - DAY * (index + 1))
    assert [tick(client).json()["expired"] for _ in range(3)] == [5, 2, 0]


def test_a_workspace_that_cannot_be_removed_keeps_no_other_one_and_is_reported(tmp_path, monkeypatch):
    api, client = service(tmp_path, **STAGING)
    store, now = api.state.store, time.time()
    stuck, other, waiting = kept(store, now - 2 * DAY), kept(store, now - DAY), job(store, workspace(store, "lab", expires=now + DAY))

    def purge(store, wid):
        if wid == stuck:
            raise OSError("a private name")
        return purge_workspace(store, wid)

    monkeypatch.setattr(maintenance, "purge_workspace", purge)
    answer = tick(client)
    assert answer.status_code == 500 and "private" not in answer.text
    assert left(store, stuck)[2] and not left(store, other)[2] and store.one(jobs, id=waiting)["state"] == "running"
    monkeypatch.undo()
    assert tick(client).json()["expired"] == 1


def test_a_workspace_whose_container_still_writes_stays_until_it_ends(tmp_path, later):
    api, client = service(tmp_path, **STAGING)
    store = api.state.store
    wid = kept(store, time.time() + 60)
    jid = job(store, wid)
    assert tick(client).json()["handed"] == 1
    later(61)
    assert tick(client).json()["expired"] == 0 and left(store, wid)[2] and store.one(jobs, id=jid)
    later(job_queue.ACCEPT_SECONDS)
    assert tick(client).json()["expired"] == 1 and left(store, wid) == (0, False, False)
