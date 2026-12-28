"""One job after another in a container that has nothing but their bundles (cytellect_worker.cloud.run), in processes of their own."""

import json
import threading
import time

import pytest
from bundles import work_of
from cytellect_api.db import Store, jobs, revisions, workspaces
from cytellect_worker.cloud.bundle_store import FOLDER
from cytellect_worker.cloud.run import run_bundle
from cytellect_worker.supervision import AnalysisSession
from sqlalchemy import update
from test_api_worker import HEADERS, authenticated
from test_region_api import make_field, region_request


@pytest.fixture
def analysed(tmp_path):
    """An image with imported outlines, and its analysis, which waits."""
    client, app, _ = authenticated(tmp_path / "service")
    wid = client.post("/v1/workspaces", json={"title": "w"}, headers=HEADERS).json()["id"]
    queued = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=region_request(make_field(client, wid).json()["id"]))
    assert queued.status_code == 202, queued.text
    return app.state.store, app.state.store.one(jobs, id=queued.json()["job_id"])


def test_an_analysis_that_was_made_days_ago_is_done(tmp_path, analysed):
    store, job = analysed
    with store.transaction() as conn:
        conn.execute(update(workspaces).values(created=1.0, expires=time.time() - 2 * 86400))
    ended = run_bundle(tmp_path / "container", work_of(store, job))
    assert ended.error is None and ended.outcome["measured"] == store.one(revisions, id=job["revision_id"])["config"]["field_ids"]
    assert ended.peak_rss_mb > 50 and json.loads((ended.output / "measurements.json").read_text(encoding="utf-8"))["field_failures"] == []


def test_a_session_does_the_next_job_in_the_same_process_and_nothing_stays_of_the_one_before(tmp_path, analysed):
    store, job = analysed
    root, session = tmp_path / "container", AnalysisSession()
    try:
        first = run_bundle(root, work_of(store, job), session)
        process = session.process.pid
        result = json.loads((first.output / "measurements.json").read_text(encoding="utf-8"))
        second = run_bundle(root, work_of(store, job), session)
        assert (first.error, second.error, session.process.pid) == (None, None, process)
        assert json.loads((second.output / "measurements.json").read_text(encoding="utf-8")) == result and not first.output.exists()
        # Another workspace: neither its rows nor its files are there with the next one.
        work = work_of(store, job)
        other = json.loads(json.dumps(work).replace(job["workspace_id"], "another"))
        for file, own in zip(other["files"], work["files"], strict=True):
            file["url"] = own["url"]
        assert run_bundle(root, other, session).error is None
        assert {row["id"] for row in Store(root).rows(workspaces)} == {"another"}
        assert {path.name for path in (root / FOLDER / "workspaces").iterdir() if any(path.rglob("*.*"))} == {"another"}
    finally:
        session.stop()


def test_a_job_whose_bundle_lacks_something_fails_and_says_so(tmp_path, analysed):
    work = work_of(*analysed)
    lost = work["files"].pop()
    ended = run_bundle(tmp_path / "container", work)
    assert (ended.error, ended.output, ended.outcome) == ("bundle_incomplete", None, None)
    work["files"].append({**lost, "sha256": "0" * 64})
    assert run_bundle(tmp_path / "container", work).error == "bundle_file_damaged"
    work["files"][-1] = {**lost, "url": (tmp_path / "nowhere").as_uri()}


def test_a_job_that_is_cancelled_ends_at_once(tmp_path, analysed):
    cancel = threading.Event()
    cancel.set()
    begun = time.monotonic()
    assert run_bundle(tmp_path / "container", work_of(*analysed), cancel=cancel).error == "job_cancelled_or_lease_lost"
    assert time.monotonic() - begun < 30
