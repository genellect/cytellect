"""What the Web service asks for a comparison of few images and of many: its database and its storage are other computers, and each question
is a way there and back. Images are 合成の 12×12 画像 without outlines; no detector runs."""
import re
import threading
import time
from collections import Counter

import pytest
from cytellect_api.cloud.bundle import job_bundle
from cytellect_api.cloud.dispatch import dispatch
from cytellect_api.db import attempts, jobs, revisions, workspace_selections, workspaces
from cytellect_api.files import StoredFileDamaged
from cytellect_api.outcomes import attempt_outcome
from cytellect_api.workspace_runs import advance_workspace_runs
from cytellect_worker.regions import run_region_analysis
from fake_containers import step, workspace
from fake_s3 import FakeS3
from sqlalchemy import event, update
from test_api_worker import HEADERS, authenticated
from test_cloud_dispatch import Provider, settings, store  # noqa: F401
from test_cloud_files import entered
from test_region_api import make_field
from web_service import moved


def statements_of(engine):
    seen = []
    event.listen(engine, "before_cursor_execute", lambda _conn, _cursor, statement, *_: seen.append(statement))
    return seen


def finish_next(there, own):
    """The worker's part, with the result where a worker leaves it."""
    job = there.claim()
    with there.transaction() as conn:
        conn.execute(attempts.insert().values(id=job["lease"], workspace_id=job["workspace_id"], job_id=job["id"], created=time.time()))
    output = there.safe_path("runs", job["lease"], "output")
    run_region_analysis(there, own, job, output)
    assert there.finish(job, there.relative_path(output), outcome=attempt_outcome(job, output))


def measured(root, images):
    """An analysis with a result of each image in use, and the request for its comparison."""
    client, app, own = authenticated(root)
    base = f"/v1/workspaces/{client.post('/v1/workspaces', headers=HEADERS, json={'title': 'many'}).json()['id']}"
    ids = [make_field(client, base.rsplit("/", 1)[1], labels=False).json()["id"] for _ in range(images)]
    client.put(f"{base}/analysis-spec", headers=HEADERS, json={"version": 0, "spec": {
        "channel_assignment_version": 0, "target": "cell", "settings": {"background": "raw"}, "measurement": {"version": "1.1.0", "mode": "raw_intensity"}}})
    run = client.post(f"{base}/runs", headers=HEADERS, json={"request_id": "a", "spec_version": 1, "target": "cell", "field_ids": ids}).json()
    advance_workspace_runs(app.state.store, own)
    for _ in ids:
        finish_next(app.state.store, own)
        advance_workspace_runs(app.state.store, own)
    assert client.post(f"{base}/runs/{run['id']}/accept", headers=HEADERS, json={}).is_success
    selection = client.get(f"{base}/selection").json()
    entries = {entry["field_id"]: entry["revision_id"] or entry["target_revisions"]["cell"] for entry in selection["entries"]}
    recorded = {field["id"]: field["metadata"] for field in client.get(f"{base}/region-fields").json()}
    return client, app, base, {
        "sources": [{"field_id": fid, "revision_id": entries[fid]} for fid in ids],
        "metadata": {fid: {**recorded[fid], "condition": "ab"[index % 2]} for index, fid in enumerate(ids)},
        "workspace_selection": selection, "expected_active_revision_id": client.get(base).json()["active_revision"]}


def compared(tmp_path, images, look=lambda service, storage, request: None):
    """The comparison on a PC and in the service, and what the service asked."""
    with FakeS3() as storage:
        client, app, base, request = measured(tmp_path / "pc", images)
        moved(app.state.store, tmp_path / "service", storage).engine.dispose()
        service, reader = entered(tmp_path / "service", storage)
        look(service, storage, request)
        reader.headers.update({"origin": "https://app.example", "x-cytellect-request": "1"})
        with service.state.store.transaction() as conn:
            conn.execute(workspace_selections.insert(), [dict(row) for row in app.state.store.rows(workspace_selections)])
        there, seen = service.state.store, statements_of(service.state.store.engine)
        answer = reader.post(f"{base}/region-cohorts", json=request)
        taken = {"cohort": len(seen)}
        if not answer.is_success:
            return answer, None, None
        pc = client.post(f"{base}/region-cohorts", headers=HEADERS, json=request).json()
        assert there.one(revisions, id=answer.json()["revision_id"])["config"] == app.state.store.one(revisions, id=pc["revision_id"])["config"]
        job = dict(there.one(jobs, id=answer.json()["job_id"]))
        seen.clear()
        with there.files.known():
            bundle = job_bundle(there, job)
            files = there.files.sources(bundle.files)
        return answer, {**taken, "bundle": len(seen)}, (bundle, files, job, there)


def test_a_comparison_asks_as_often_for_few_images_as_for_many(tmp_path):
    (_, few, _), (_, many, (bundle, files, job, there)) = compared(tmp_path / "few", 3), compared(tmp_path / "many", 18)
    assert few == many and many["cohort"] <= 45 and many["bundle"] <= 16, many
    # The same as without looking ahead.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("cytellect_api.cloud.bundle._Collected.ask_ahead", lambda *_: None)
        alone = job_bundle(there, job)
    assert alone == bundle and len(files) == len(bundle.files) == 18 * 4
    assert Counter(len(rows) for rows in bundle.rows.values()) == Counter(len(rows) for rows in alone.rows.values())


def test_the_reports_of_a_comparison_are_fetched_together(tmp_path):
    under_way, most, lock = [0], [0], threading.Lock()
    all_here = threading.Barrier(4)

    def look(_service, storage, _request):
        def hold(method, _key):
            with lock:
                under_way[0] += 1
                most[0] = max(most[0], under_way[0])
            if method == "GET":
                try:
                    all_here.wait(5)
                except threading.BrokenBarrierError:
                    pass
            with lock:
                under_way[0] -= 1
        storage.hold = hold

    answer, *_ = compared(tmp_path, 4, look)
    assert answer.status_code == 202 and most[0] >= 4


@pytest.mark.parametrize("trouble", ["damaged", "gone"])
def test_a_report_that_does_not_come_is_the_same_fault_as_when_it_is_asked_for_alone(tmp_path, trouble):
    def look(service, storage, request):
        place = service.state.store.one(revisions, id=request["sources"][1]["revision_id"])["result_dir"]
        key = service.state.store.one(attempts, id=place.rsplit("/", 1)[1])["outputs"]["measurements.json"]["key"]
        if trouble == "gone":
            del storage.objects[key]
        else:
            storage.objects[key].data = storage.objects[key].data[:-1]
        with pytest.raises(StoredFileDamaged):
            service.state.store.files.get(place, "measurements.json")

    answer, *_ = compared(tmp_path, 3, look)
    assert (answer.status_code, answer.json()) == (500, {"detail": "stored_file_damaged"})


def test_what_the_database_said_holds_for_one_answer_alone(tmp_path):
    with FakeS3() as storage:
        _, app, _, request = measured(tmp_path / "pc", 1)
        moved(app.state.store, tmp_path / "service", storage).engine.dispose()
        there = entered(tmp_path / "service", storage)[0].state.store
        place = there.one(revisions, id=request["sources"][0]["revision_id"])["result_dir"]
        attempt = place.rsplit("/", 1)[1]
        with there.files.known():
            assert there.files.has(place, "measurements.json")
            with there.transaction() as conn:
                conn.execute(update(attempts).where(attempts.c.id == attempt).values(outputs={}))
            assert there.files.has(place, "measurements.json")
        assert not there.files.has(place, "measurements.json")


def test_many_jobs_are_handed_over_with_as_many_statements_as_few(store, settings):  # noqa: F811
    wid, taken = workspace(store, "lab"), []
    for jobs_waiting in (2, 6):
        for number in range(jobs_waiting):
            step(store, wid, number)
        seen, provider = statements_of(store.engine), Provider()
        assert dispatch(store, settings, provider) == jobs_waiting
        taken.append(sum(bool(re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE)", statement)) for statement in seen))
        with store.transaction() as conn:
            conn.execute(update(jobs).values(state="succeeded"))
    assert taken[0] == taken[1]


def test_a_run_of_many_images_begins_with_as_many_statements_as_one_of_few(store, settings):  # noqa: F811
    taken = []
    for images in (2, 9):
        client, app, _ = authenticated(store.root / str(images))
        wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "run"}).json()["id"]
        ids = [make_field(client, wid, labels=False).json()["id"] for _ in range(images)]
        client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": 0, "spec": {
            "channel_assignment_version": 0, "target": "cell", "settings": {"background": "raw"}, "measurement": {"version": "1.1.0", "mode": "raw_intensity"}}})
        client.post(f"/v1/workspaces/{wid}/runs", headers=HEADERS, json={"request_id": "a", "spec_version": 1, "target": "cell", "field_ids": ids})
        there = app.state.store
        with there.transaction() as conn:
            conn.execute(update(workspaces).values(lab_id="lab"))
        seen = statements_of(there.engine)
        assert dispatch(there, settings, Provider(), [wid]) == images
        taken.append(len(seen))
        assert {row["lab_id"] for row in there.rows(jobs)} == {"lab"} and {row["state"] for row in there.rows(revisions)} == {"running"}
    assert taken[0] == taken[1], taken
