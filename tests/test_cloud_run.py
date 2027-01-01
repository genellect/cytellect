"""One job after another in a container that has nothing but their bundles (cytellect_worker.cloud.run), in processes of their own."""

import json
import threading
import time

import pytest
from bundles import work_of
from cytellect_analysis.steps import step_done
from cytellect_analysis.temporary_storage import claimed_scratch
from cytellect_api.config import Settings
from cytellect_api.db import Store, jobs, revisions, workspaces
from cytellect_worker.child import _run_job
from cytellect_worker.cloud.bundle_store import FOLDER, BundleFiles
from cytellect_worker.cloud.run import _keep_only, run_bundle
from cytellect_worker.main import process_one
from cytellect_worker.supervision import SIGN, AnalysisSession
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


def test_the_level_of_the_background_is_recorded_beside_raw_values_as_on_a_pc(tmp_path):
    """Measurement policy 1.3.0, which the runs of a new analysis have."""
    client, app, settings = authenticated(tmp_path / "service")
    wid = client.post("/v1/workspaces", json={"title": "w"}, headers=HEADERS).json()["id"]
    request = {**region_request(make_field(client, wid).json()["id"]), "backgrounds": {}, "confirmed_channel_ids": [],
               "measurement": {"version": "1.3.0", "mode": "raw_intensity"}}
    queued = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=request)
    assert queued.status_code == 202, queued.text
    store = app.state.store
    ended = run_bundle(tmp_path / "container", work_of(store, store.one(jobs, id=queued.json()["job_id"])))
    assert ended.error is None and process_one(store, settings)
    (there,), (here,) = (json.loads((folder / "measurements.json").read_text(encoding="utf-8"))["field_tables"].values() for folder in (
        ended.output, store.safe_path(store.one(revisions, id=queued.json()["revision_id"])["result_dir"])))
    assert there == here and all(own["background"]["background_source"] == "automatic_level" for own in there["channel_provenance"])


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


def test_the_engine_that_a_session_keeps_running_keeps_its_folder(tmp_path):
    runs = tmp_path / "runs"
    with claimed_scratch(runs, "j-") as engine:
        (engine / "model").write_bytes(b"model")
        (runs / "11111111-1111-4111-8111-111111111111/output").mkdir(parents=True)
        (runs / "left.json").write_text("{}", encoding="utf-8")
        _keep_only(tmp_path, {"files": []})
        assert (engine / "model").is_file() and len([*runs.iterdir()]) == 2  # With its journal.
    _keep_only(tmp_path, {"files": []})
    assert not [*runs.iterdir()]


def test_a_long_fetch_is_not_taken_for_a_hang(tmp_path, monkeypatch):
    signs = []

    def fetch_all(self):
        step_done()
        signs.append((tmp_path / SIGN).is_file())
        raise ValueError("bundle_file_damaged")

    monkeypatch.setattr(BundleFiles, "fetch_all", fetch_all)
    _run_job(None, Settings(tmp_path), {"kind": "analysis"}, tmp_path / "request.json", {"files": [], "absent_rows": [], "absent_files": []})
    assert signs == [True] and json.loads((tmp_path / "status.json").read_text(encoding="utf-8")) == {"error": "bundle_file_damaged"}


@pytest.mark.parametrize(("whole", "without_a_step"), [(180, 180), (540, 540), (7200, 540)])
def test_a_job_that_stands_still_ends_long_before_the_time_of_a_large_image(tmp_path, analysed, monkeypatch, whole, without_a_step):
    """What supervises a job looks for how long no step of it was finished. The container itself looks for the whole time (runner.py)."""
    seen = []

    def stands_still(store, settings, job, *_given, **_named):
        seen.append(settings.job_timeout_seconds)

    monkeypatch.setattr("cytellect_worker.cloud.run.execute", stands_still)
    store, job = analysed
    run_bundle(tmp_path / "container", {**work_of(store, job), "run_seconds": whole})
    assert seen == [without_a_step]


def test_a_storage_that_does_not_answer_lets_the_job_wait_again(tmp_path, analysed):
    work = work_of(*analysed)
    work["files"][0]["url"] = (tmp_path / "nowhere").as_uri()
    assert run_bundle(tmp_path / "container", work).error == "storage_unavailable"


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
