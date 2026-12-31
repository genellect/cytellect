"""Requests and workers that act at the same moment: as many get through as should, and the database stays right.

The scenes have the numbers of docs/drafts/cloud-migration/units-database.md, K2-3 (DB-02, DB-03 and DB-04 in tests.md).
They hold because one write transaction runs at a time (db.py) and reads inside it what it depends on (app.py, regions.py,
analysis_spec.py, workspace_selection.py, workspace_runs.py, proposals.py; `dev.py check --related` runs this file when one
of these changes). Every read is followed by a pause, as if the database were on another machine: without it, writers that
nothing keeps apart would not meet every time. Only the API and the Store are used, no statement of one database: the same
tests run on PostgreSQL (postgres_store.py). The images are registered public ones (BBBC013), but for the 25 MB one of
DB-03: 合成, numbers in a row that show no cells.
"""

import json
import os
import shutil
import statistics
import threading
import time
from collections import Counter
from functools import partial
from pathlib import Path
from uuid import uuid4

import numpy as np
import postgres_store
import pytest
from cytellect_api import app as app_module
from cytellect_api.config import Settings
from cytellect_api.db import (
    Store,
    fields,
    jobs,
    revisions,
    sessions,
    uid,
    workspace_analysis_runs,
    workspaces,
)
from cytellect_api.upload_guard import UploadGuardMiddleware
from cytellect_api.workspace_runs import advance_workspace_runs
from fastapi.testclient import TestClient
from sqlalchemy import event, update
from test_api_worker import HEADERS as HEADERS_OF_CONFIGURED
from test_proposals import FakeResponse, configured
from test_proposals_persistence import BODY, REPLY
from test_region_api import tiff_bytes

# "manual" (a workspace stays until it is deleted) is refused for an address other than this computer's own.
HEADERS = {"origin": "http://localhost", "x-cytellect-request": "1"}
PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public/bbbc013"
IMAGES = [(PUBLIC / f"{well}-{stain}.tif").read_bytes() for well in ("A01", "A06", "A12") for stain in ("dapi", "gfp")]
ROUND_TRIP = 0.015
STUCK = 300  # A thread that is not back by then will not come back. No result depends on this number.
# A stage is judged with jobs of half a second, five times over (DB-02).
JOB_SECONDS, ROUNDS = (0.5, 5) if os.environ.get("CYTELLECT_TEST_STAGE") == "1" else (0.05, 1)

# With "ttl", saving and uploading begin by moving the workspace's deadline: a write, which orders them on its own.
both_retentions = pytest.mark.parametrize("retention", ["ttl", "manual"])


@pytest.fixture(autouse=True)
def _eighteen_uploads_at_once(monkeypatch):
    """The API takes two at once and refuses a third. It counts them in one event loop; each tab here has its own."""
    monkeypatch.setattr(app_module, "UploadGuardMiddleware", partial(UploadGuardMiddleware, concurrency=18))


def together(store, *actions, round_trip=ROUND_TRIP):
    """What each action returns when all start at the same moment, each in its own thread, and every read takes a while."""
    start, results = threading.Barrier(len(actions), timeout=STUCK), [None] * len(actions)

    def run(index, action):
        try:
            start.wait()
            results[index] = action()
        except Exception as error:
            results[index] = error

    def pause(_connection, _cursor, statement, *_):
        if statement.startswith("SELECT"):
            time.sleep(round_trip)

    # Daemons: one that hangs fails this test, and keeps neither the other tests nor the end of the run waiting.
    threads = [threading.Thread(target=run, args=entry, daemon=True) for entry in enumerate(actions)]
    event.listen(store.engine, "after_cursor_execute", pause)
    try:
        for thread in threads:
            thread.start()
        deadline = time.monotonic() + STUCK
        for thread in threads:
            thread.join(max(0, deadline - time.monotonic()))
    finally:
        event.remove(store.engine, "after_cursor_execute", pause)
    assert not any(thread.is_alive() for thread in threads), "a thread hangs"
    for result in results:
        if isinstance(result, Exception):
            raise result
    return results


def later(turn, action):
    """The action, `turn` round trips after the others start: over the turns, each side comes first."""
    time.sleep(turn * ROUND_TRIP)
    return action()


def started(tmp_path, retention="manual", **limits):
    """A researcher who is signed in, the store, and an empty workspace."""
    app = app_module.create_app(Settings(tmp_path, app_origin=HEADERS["origin"], secure_cookies=False,
                                         workspace_retention_mode=retention, **limits))
    client = TestClient(app, headers=HEADERS)
    client.post("/v1/invitations/redeem", json={"token": app.state.store.invite()}).raise_for_status()
    return client, app.state.store, client.post("/v1/workspaces", json={"title": "together"}).json()["id"]


def tab(client):
    """Another browser tab of the same person."""
    other = TestClient(client.app, base_url=str(client.base_url), headers=dict(client.headers))
    other.cookies.update(client.cookies)
    return other


def told(responses):
    """How often each answer was given: the status, and the reason of a refusal."""
    return Counter((response.status_code, response.json().get("detail")) for response in responses)


def accepted(responses):
    """The answer to the one request that was not refused."""
    answer, = [response.json() for response in responses if response.is_success]
    return answer


def upload(client, wid, image, key=None):
    specification = {"version": "1.1.0", "client_upload_id": key or str(uuid4()),
                     "channels": [{"channel_id": "c1", "label": "c1", "identity_source": "unresolved"}]}
    return client.post(f"/v1/workspaces/{wid}/region-fields", data={"specification": json.dumps(specification)},
                       files={"ch0": ("image.tif", image, "image/tiff")})


def finish_next(store, error=None):
    """What the worker records of the next job. Nothing is calculated."""
    job = store.claim()
    measured = store.one(revisions, id=job["revision_id"])["config"]["field_ids"]
    assert store.finish(job, None if error else f"runs/{job['lease']}/output", error,
                        {"version": 1, "measured": measured, "masks": {}, "failures": {}})
    end_lease(store, job)


def end_lease(store, job):
    """As the worker does when the job's process has ended (supervision.execute)."""
    with store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.id == job["id"], jobs.c.lease == job["lease"]).values(lease_until=0))


def analysed(client, store, wid, error=None):
    """An image, and its first analysis: finished, or failed with `error`."""
    fid = upload(client, wid, IMAGES[0]).json()["id"]
    response = client.post(f"/v1/workspaces/{wid}/region-analyses", json={
        "field_ids": [fid], "recipe": {"region_set_id": "cell", "label": "Cells", "source": "manual"},
        "measurement": {"version": "1.1.0", "mode": "raw_intensity"}})
    assert response.status_code == 202, response.text
    finish_next(store, error)
    return fid, response.json()


def waiting_jobs(store, count):
    wid = uid()
    with store.transaction() as conn:
        conn.execute(workspaces.insert().values(id=wid, owner="someone", title="jobs", created=1.0,
                                                expires=time.time() + 86400, bytes=0))
        for index in range(count):
            conn.execute(jobs.insert().values(id=uid(), workspace_id=wid, revision_id="none", kind="statistics",
                                              state="queued", payload={}, created=float(index), attempts=0))


def ready_to_run(client, wid, images=1):
    """Images with saved settings, and the request for a run on one of them."""
    fids = [upload(client, wid, image).json()["id"] for image in IMAGES[:images]]
    client.put(f"/v1/workspaces/{wid}/analysis-spec", json={
        "version": 0, "spec": {"channel_assignment_version": 0, "target": "cell"}}).raise_for_status()

    def request(browser, name, fid=fids[0]):
        return browser.post(f"/v1/workspaces/{wid}/runs", json={
            "request_id": name, "spec_version": 1, "target": "cell", "field_ids": [fid]})

    return fids, request


def test_an_invitation_admits_one_person(tmp_path):
    """Scene 1."""
    client, store, _ = started(tmp_path)
    invitation = {"token": store.invite()}
    people = [TestClient(client.app, headers=HEADERS) for _ in range(6)]
    responses = together(store, *(partial(person.post, "/v1/invitations/redeem", json=invitation) for person in people))
    assert told(responses) == {(200, None): 1, (401, "invitation_invalid"): 5}
    assert len(store.rows(sessions)) == 2  # The researcher of `started`, and one of the six.


@pytest.mark.parametrize("waiting, workers, capacity", [(1, 6, 100), (5, 5, 1)], ids=["one-job", "one-slot"])
def test_one_worker_takes_a_job(tmp_path, waiting, workers, capacity):
    """Scenes 2 and 3."""
    store = Store(tmp_path, workspace_retention_mode="manual")
    waiting_jobs(store, waiting)
    taken = together(store, *[partial(store.claim, capacity=capacity)] * workers)
    assert Counter(job is not None for job in taken) == {True: 1, False: workers - 1}
    assert Counter(job["state"] for job in store.rows(jobs)) == Counter(running=1, queued=waiting - 1)


@postgres_store.on_postgres
def test_without_the_lock_a_job_is_taken_more_than_once(tmp_path):
    """That these tests notice a lock that does nothing: scene 2, on PostgreSQL, where the lock is one statement."""
    store = Store(tmp_path, workspace_retention_mode="manual")
    waiting_jobs(store, 1)
    store._begin_write, _, lock = store._begin_write.rpartition("; ")
    assert lock.startswith("SELECT pg_advisory_xact_lock(")
    taken = together(store, *[partial(store.claim, capacity=100)] * 6)
    assert sum(job is not None for job in taken) >= 2


@both_retentions
def test_one_tab_saves_the_selection(tmp_path, retention):
    """Scenes 4 and 5."""
    client, store, wid = started(tmp_path, retention)
    path = f"/v1/workspaces/{wid}/selection"
    rows = [{"id": f"tab-{index}", "intake": {"names": ["image.tif"], "state": "pending"}} for index in range(4)]
    responses = together(store, *(partial(tab(client).post, path, json={"version": 0, "entries": [row]}) for row in rows))
    assert told(responses) == {(200, None): 1, (409, "workspace_selection_changed"): 3}
    assert client.get(path).json() == accepted(responses)


@both_retentions
def test_one_tab_saves_the_settings(tmp_path, retention):
    """Scenes 6 and 7."""
    client, store, wid = started(tmp_path, retention)
    path = f"/v1/workspaces/{wid}/analysis-spec"

    def save(browser, version, probability):
        return browser.put(path, json={"version": version, "spec": {
            "channel_assignment_version": 0, "settings": {"nuclearProbability": probability}}})

    save(client, 0, 0.5).raise_for_status()
    responses = together(store, *(partial(save, tab(client), 1, value) for value in (0.1, 0.2, 0.3, 0.4)))
    assert told(responses) == {(200, None): 1, (409, "analysis_spec_changed"): 3}
    assert client.get(path).json() == accepted(responses)


@both_retentions
def test_one_tab_renames_the_condition(tmp_path, retention):
    """Scenes 8 and 9."""
    client, store, wid = started(tmp_path, retention)
    fid, first = analysed(client, store, wid)
    path = f"/v1/revisions/{first['revision_id']}/region-metadata"
    responses = together(store, *(partial(tab(client).post, path, json={"fields": {fid: {"condition": name}}})
                                  for name in ("A", "B", "C", "D")))
    assert told(responses) == {(202, None): 1, (409, "stale_revision"): 3}
    renamed = accepted(responses)["revision_id"]
    assert {row["id"] for row in store.rows(revisions, workspace_id=wid)} == {first["revision_id"], renamed}
    assert store.one(workspaces, id=wid)["active_revision"] == renamed


def filled(tmp_path, retention):
    """Six images, two at a time, for a workspace that takes three."""
    client, store, wid = started(tmp_path, retention, max_upload_bytes=3 * len(IMAGES[0]))
    responses = []
    for pair in (IMAGES[:2], IMAGES[2:4], IMAGES[4:]):
        responses += together(store, *(partial(upload, tab(client), wid, image) for image in pair))
    return responses, store, wid


@both_retentions
def test_uploads_stop_at_the_limit(tmp_path, retention):
    """Scenes 10 and 11."""
    responses, store, wid = filled(tmp_path, retention)
    assert told(responses) == {(201, None): 3, (413, "workspace_limit"): 3}
    kept = {response.json()["id"] for response in responses if response.is_success}
    images = store.rows(fields, workspace_id=wid)
    assert ({row["id"] for row in images}, [row["position"] for row in images]) == (kept, [0, 1, 2])
    assert {folder.name for folder in store.safe_path("workspaces", wid, "fields").iterdir()} == kept


@both_retentions
def test_the_bytes_in_use_are_those_of_the_registered_images(tmp_path, retention):
    """Scenes 12 and 13."""
    _, store, wid = filled(tmp_path, retention)
    registered = [row["image_info"]["inputs"]["ch0"]["bytes"] for row in store.rows(fields, workspace_id=wid)]
    assert (store.one(workspaces, id=wid)["bytes"], len(registered)) == (sum(registered), 3)


@both_retentions
def test_an_image_sent_twice_is_registered_once(tmp_path, retention):
    """Scenes 14 and 15."""
    client, store, wid = started(tmp_path, retention)
    key = str(uuid4())
    responses = together(store, *(partial(upload, tab(client), wid, IMAGES[0], key) for _ in range(2)))
    assert told(responses) == {(201, None): 2}
    image, = store.rows(fields, workspace_id=wid)
    assert [response.json()["id"] for response in responses] == [image["id"]] * 2
    assert store.one(workspaces, id=wid)["bytes"] == len(IMAGES[0])


def test_a_failed_analysis_is_retried_once(tmp_path):
    """Scene 16."""
    client, store, wid = started(tmp_path)
    _, failed = analysed(client, store, wid, error="analysis_failed")
    responses = together(store, *(partial(tab(client).post, f"/v1/jobs/{failed['job_id']}/retry") for _ in range(4)))
    assert told(responses) == {(202, None): 1, (409, "revision_already_retried"): 3}
    assert {row["id"] for row in store.rows(jobs, workspace_id=wid)} == {failed["job_id"], accepted(responses)["job_id"]}


def failed_job(store, wid, rid, kind, payload, state="failed"):
    jid = uid()
    with store.transaction() as conn:
        conn.execute(jobs.insert().values(id=jid, workspace_id=wid, revision_id=rid, kind=kind, state=state, payload=payload,
                                          created=time.time(), attempts=2))
    return jid


@pytest.mark.parametrize("kind, payload", [("statistics", {"metric": "area_px"}), ("export", {"include_raw": True})])
def test_other_failed_work_is_done_again_once(tmp_path, kind, payload):
    """Not one of the 21 scenes: they found that every press made one more job of the same work."""
    client, store, wid = started(tmp_path)
    _, analysis = analysed(client, store, wid)
    rid = analysis["revision_id"]
    failed = failed_job(store, wid, rid, kind, payload)

    def press(times, jid=failed):
        responses = together(store, *(partial(tab(client).post, f"/v1/jobs/{jid}/retry") for _ in range(times)))
        assert told(responses) == {(202, None): times}
        return {response.json()["job_id"] for response in responses}

    def end(jid, state):
        with store.transaction() as conn:
            conn.execute(update(jobs).where(jobs.c.id == jid).values(state=state))

    first, = press(4)
    assert first != failed and press(1) == {first} and len(store.rows(jobs, kind=kind)) == 2
    end(first, "failed")
    second, = press(2)  # what failed again is done again
    assert second not in (first, failed)
    for state in ("running", "succeeded"):
        end(second, state)
        assert press(2) == {second}
    assert len(store.rows(jobs, kind=kind)) == 3
    other, = press(1, failed_job(store, wid, rid, kind, {**payload, "include_raw": False}))  # other settings, other work
    assert other not in (first, second)


def test_an_export_that_would_hold_more_is_made(tmp_path):
    """It gathers the statistics and the review there are when it runs: with one more, the package that is there is not it."""
    client, store, wid = started(tmp_path)
    _, analysis = analysed(client, store, wid)
    rid = analysis["revision_id"]
    failed = failed_job(store, wid, rid, "export", {"include_raw": False})

    def press(end="succeeded"):
        jid = client.post(f"/v1/jobs/{failed}/retry").json()["job_id"]
        with store.transaction() as conn:
            conn.execute(update(jobs).where(jobs.c.id == jid).values(state=end))
        return jid

    alone = press()
    assert press() == alone
    failed_job(store, wid, rid, "statistics", {}, state="succeeded")
    with_statistics = press(end="queued")
    assert with_statistics != alone
    failed_job(store, wid, rid, "statistics", {}, state="succeeded")
    assert press() == with_statistics  # it had not begun, and finds this one, too
    with store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == rid).values(review_record={"confirmed_at": 1.0}))
    assert press() not in (alone, with_statistics) and len(store.rows(jobs, kind="export")) == 4


def test_a_run_requested_again_is_the_same_run(tmp_path):
    """Scene 17."""
    client, store, wid = started(tmp_path)
    _, request = ready_to_run(client, wid)
    responses = together(store, *(partial(request, tab(client), "once") for _ in range(4)))
    assert told(responses) == {(202, None): 4}
    run, = store.rows(workspace_analysis_runs, workspace_id=wid)
    assert {response.json()["id"] for response in responses} == {run["id"]}


def test_a_step_of_a_run_is_queued_once(tmp_path):
    """Scene 18."""
    client, store, wid = started(tmp_path)
    _, request = ready_to_run(client, wid)
    request(client, "run").raise_for_status()
    advanced = together(store, *[partial(advance_workspace_runs, store, client.app.state.settings)] * 4)
    assert (len(store.rows(jobs, workspace_id=wid)), Counter(advanced)) == (1, {True: 1, False: 3})


def test_a_cancelled_run_starts_nothing(tmp_path):
    """Scene 19."""
    client, store, wid = started(tmp_path)
    _, request = ready_to_run(client, wid)
    states = []
    for turn in range(6):
        run = request(client, f"run-{turn}").json()["id"]
        answer, _ = together(store, partial(tab(client).post, f"/v1/workspaces/{wid}/runs/{run}/cancel"),
                             partial(later, turn, partial(advance_workspace_runs, store, client.app.state.settings)))
        states.append((answer.json()["state"], store.one(workspace_analysis_runs, id=run)["state"]))
    assert states == [("cancelled", "cancelled")] * 6
    assert {job["state"] for job in store.rows(jobs, workspace_id=wid)} <= {"cancelled"}


def test_an_image_that_is_left_out_while_its_results_are_adopted_loses_neither(tmp_path):
    """Scene 20: the results of a run are adopted while another tab excludes its image. The outlines that a person named are its own and are
    adopted either way. An exclusion that was saved stays; one that was asked for with the selection of before is refused, and says so."""
    client, store, wid = started(tmp_path)
    fids, request = ready_to_run(client, wid, images=4)
    path = f"/v1/workspaces/{wid}/selection"
    answers, saved, expected = [], [], []
    for turn, fid in enumerate(fids):
        run = request(client, f"run-{turn}", fid).json()["id"]
        advance_workspace_runs(store, client.app.state.settings)
        finish_next(store)
        advance_workspace_runs(store, client.app.state.settings)
        selection = client.get(path).json()
        next(entry for entry in selection["entries"] if entry["field_id"] == fid)["exclusion_reason"] = "out of focus"
        responses = together(store, partial(tab(client).post, f"/v1/workspaces/{wid}/runs/{run}/accept", json={"field_ids": [fid]}),
                             partial(later, turn, partial(tab(client).post, path, json=selection)))
        answers.append(told(responses))
        entry = next(entry for entry in client.get(path).json()["entries"] if entry["field_id"] == fid)
        saved.append([key for key in ("revision_id", "exclusion_reason") if entry[key]])
        expected.append(["revision_id", "exclusion_reason"] if responses[1].is_success else ["revision_id"])
        assert responses[0].is_success
    assert all(answer in ({(200, None): 2}, {(200, None): 1, (409, "workspace_selection_changed"): 1}) for answer in answers)
    assert saved == expected


def test_a_question_asked_twice_calls_the_service_once(tmp_path, monkeypatch):
    """Scene 21. The service is a function of this test, and the image the 合成 12×12 array of `configured`."""
    one_is_answered = threading.Event()

    def service(_request):
        if len(calls) == 1:  # It answers after the other request has been.
            one_is_answered.wait(STUCK)
        return FakeResponse(REPLY)

    client, wid, calls = configured(tmp_path, monkeypatch, service)

    def ask(browser):
        response = browser.post(f"/v1/workspaces/{wid}/proposal-drafts", json=BODY, headers=HEADERS_OF_CONFIGURED)
        one_is_answered.set()
        return response

    responses = together(client.app.state.store, partial(ask, tab(client)), partial(ask, tab(client)))
    assert (told(responses), len(calls)) == ({(200, None): 1, (409, "proposal_request_in_progress"): 1}, 1)


@pytest.mark.parametrize("workers", [8, 24])
def test_54_jobs_run_54_times(tmp_path, capsys, workers):
    """DB-02. The time that is shown is the one to compare with 0.5 s (runbooks.md §14): how long the writers waited for the
    lock in the rounds without a pause after each read. A database on another machine takes its own time to answer."""
    waits = []
    for turn, round_trip in enumerate([ROUND_TRIP] * ROUNDS + [0] * ROUNDS):
        store = Store(tmp_path / str(turn), workspace_retention_mode="manual")
        waiting_jobs(store, 54)
        if not round_trip:
            store.on_lock_wait = waits.append

        def work():
            taken = []
            while job := store.claim(capacity=workers):
                time.sleep(JOB_SECONDS)
                taken.append((job["id"], store.finish(job, f"runs/{job['lease']}/output")))
                end_lease(store, job)
            return taken

        taken = [entry for part in together(store, *[work] * workers, round_trip=round_trip) for entry in part]
        assert (len(taken), len({job for job, _ in taken})) == (54, 54)
        assert all(finished for _, finished in taken)
        assert {(job["state"], job["attempts"]) for job in store.rows(jobs)} == {("succeeded", 1)}
        store.engine.dispose()  # A real database has few connections for all ten rounds of a stage.
    assert len(waits) >= 3 * 54 * ROUNDS
    with capsys.disabled():
        print(f"\n{workers} workers on {store.engine.dialect.name}: {statistics.median(waits):.3f} s for the lock (median), "
              f"{statistics.quantiles(waits, n=20)[-1]:.3f} s (95%)")


def test_eighteen_large_images_are_all_counted(tmp_path):
    """DB-03: 25 MB each, with about 1.5 GB of memory in use at once."""
    client, store, wid = started(tmp_path)
    image = tiff_bytes(np.arange(3536 * 3536).astype(np.uint16).reshape(3536, 3536))
    try:
        responses = together(store, *(partial(upload, tab(client), wid, image) for _ in range(18)))
        assert told(responses) == {(201, None): 18}
        assert store.one(workspaces, id=wid)["bytes"] == 18 * len(image)
        assert len(image) > 25_000_000
    finally:
        shutil.rmtree(store.safe_path("workspaces", wid), ignore_errors=True)  # 900 MB.
