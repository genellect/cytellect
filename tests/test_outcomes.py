"""What a finished analysis leaves in the database for the next steps (`revisions.outcome`): written once with its success,
the same as its report, and filled in for results of earlier versions. Images are 合成の 12×12 画像, and public ones where a
result of an earlier release is read."""

import contextlib
import errno
import json
import shutil
import sqlite3
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from alembic.script import ScriptDirectory
from cytellect_analysis.region_contracts import RegionAnalysisRequest, RegionCompartmentRecipe
from cytellect_api import outcomes, workspace_runs
from cytellect_api.app import create_app
from cytellect_api.db import Store, jobs, migrations, revisions, schema_head, uid, workspaces
from cytellect_api.files import LocalFiles, StorageError
from cytellect_api.mask_dependencies import can_rebind_compartment
from cytellect_api.outcomes import analysis_outcome, ensure_outcomes, outcome_of, outcome_with_fields
from cytellect_api.region_enqueue import enqueue_region
from cytellect_api.storage import read_json, write_json
from cytellect_api.workspace_runs import advance_workspace_runs
from cytellect_showcase._executor import drain
from cytellect_worker.main import process_one
from fastapi import HTTPException
from fastapi.testclient import TestClient
from older_database import older_database
from sqlalchemy import select, update
from test_api_worker import HEADERS, authenticated
from test_region_api import make_field, region_request, tiff_bytes
from test_region_cohorts import finish_analysis
from test_workspace_runs import complete, setup

SEED = Path(__file__).resolve().parents[1] / "apps/web/public/showcase/seed.zip"
UNREADABLE = {"version": 2, "measured": [], "masks": {}, "failures": {}, "fields": {}, "unreadable": True}


def report_of(store, revision):
    return read_json(store.safe_path(revision["result_dir"], "measurements.json"))


def forget(store):
    """As a result saved before the column existed."""
    with store.transaction() as conn:
        conn.execute(update(revisions).values(outcome=None))


def count_reads(monkeypatch, *failures):
    """The reports the outcomes are read from, or asked for and not there; the first reads raise the given errors."""
    reads, errors, get = [], list(failures), LocalFiles.get

    def read(path):
        reads.append(path)
        if errors:
            raise errors.pop(0)
        return read_json(path)

    def ask(files, *parts):
        try:
            return get(files, *parts)
        except FileNotFoundError:
            reads.append(parts)
            raise

    monkeypatch.setattr(outcomes, "read_report", read)
    monkeypatch.setattr(LocalFiles, "get", ask)
    return reads


def test_an_outcome_repeats_what_was_measured_the_outlines_and_the_first_reasons():
    report = {"field_tables": {"b": {"rows": [{"region_id": 1, "channel_id": "actin"}]}, "a": {"rows": []}},
              "field_masks": {"b": {"mask_sha256": "1", "file": {"bytes": 1}}, "a": {}, "failed": {"mask_sha256": "2"}},
              "field_failures": [{"field_id": "failed", "reason": "first"}, {"field_id": "failed", "reason": "second"}],
              "exclusions": [{"field_id": "a", "region_id": None, "reason": "out of focus"}]}
    assert analysis_outcome(report) == {
        "version": 2, "measured": ["b", "a"], "masks": report["field_masks"], "failures": {"failed": "first"},
        # Without its rows: the counts the screen shows (tests/test_many_fields.py has the saturated and the excluded).
        "fields": {"b": {"regions": 1, "channels": ["actin"], "saturated": [], "saturated_regions": {}, "saturation_unknown_regions": {}, "provenance": []},
                   "a": {"regions": 0, "channels": [], "saturated": [], "saturated_regions": {}, "saturation_unknown_regions": {}, "provenance": []}}}
    assert analysis_outcome({}) == {"version": 2, "measured": [], "masks": {}, "failures": {}, "fields": {}}


def queued(store, kind="analysis"):
    """A workspace with one revision and a job on it."""
    wid, rid, jid = uid(), uid(), uid()
    with store.transaction() as conn:
        conn.execute(workspaces.insert().values(id=wid, owner="o", title="t", created=1, expires=1e12, bytes=0))
        conn.execute(revisions.insert().values(id=rid, workspace_id=wid, config={}, state="queued", created=1))
        conn.execute(jobs.insert().values(id=jid, workspace_id=wid, revision_id=rid, kind=kind, state="queued", payload={},
                                          created=1, attempts=0))
    return wid, rid, jid


def test_an_outcome_is_kept_only_with_the_success_of_its_own_attempt(tmp_path):
    store = Store(tmp_path)
    first, second = analysis_outcome({"field_tables": {"first": {}}}), analysis_outcome({"field_tables": {"second": {}}})

    def saved(rid):
        row = store.one(revisions, id=rid)
        return row["state"], row["result_dir"], row["outcome"]

    # A failed attempt leaves none, whatever it was given.
    _, rid, _ = queued(store)
    assert store.finish(store.claim(), error="analysis_failed", outcome=first)
    assert saved(rid) == ("failed", None, None)

    # An attempt that lost its lease publishes nothing; its successor does, once.
    _, rid, jid = queued(store)
    stale = store.claim()
    with store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.id == jid).values(lease_until=1))
    successor = store.claim()
    assert successor["id"] == jid and successor["lease"] != stale["lease"]
    assert not store.finish(stale, "runs/stale/output", outcome=first)
    assert saved(rid) == ("running", None, None)
    assert store.finish(successor, "runs/successor/output", outcome=second)
    assert not store.finish(successor, "runs/successor/output", outcome=first)
    assert not store.finish(stale, "runs/stale/output", outcome=first)
    assert saved(rid) == ("succeeded", "runs/successor/output", second)

    # Another kind of job on the same revision does not touch it.
    with store.transaction() as conn:
        conn.execute(jobs.insert().values(id="export", workspace_id=successor["workspace_id"], revision_id=rid, kind="export",
                                          state="queued", payload={}, created=1, attempts=0))
    assert store.finish(store.claim(), "runs/export/output", outcome=first)
    assert saved(rid) == ("succeeded", "runs/successor/output", second)

    # Nor does an attempt whose workspace was deleted meanwhile.
    wid, rid, _ = queued(store)
    late = store.claim()
    with store.transaction() as conn:
        conn.execute(update(workspaces).where(workspaces.c.id == wid).values(deleted=True))
    assert not store.finish(late, "runs/late/output", outcome=first)
    assert saved(rid) == ("running", None, None)


@pytest.mark.parametrize("executor", ["worker", "showcase"])
def test_a_finished_analysis_keeps_the_outcome_of_its_report(tmp_path, executor):
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "outcome"}).json()["id"]
    fid = make_field(client, wid).json()["id"]

    def finished(url, body):
        response = client.post(url, headers=HEADERS, json=body)
        assert response.status_code == 202, response.text
        if executor == "worker":
            assert process_one(store, settings)
        else:
            assert drain(store, settings) == 1
        revision = store.one(revisions, id=response.json()["revision_id"])
        assert revision["state"] == "succeeded" and revision["outcome"] == analysis_outcome(report_of(store, revision))
        return revision

    source = finished(f"/v1/workspaces/{wid}/region-analyses", region_request(fid))
    assert source["outcome"]["measured"] == [fid]
    if executor == "worker":
        return  # Each further job starts a process; the rest is the same for both.
    # An edit and an exclusion make revisions of their own; the source's outcome stays its own.
    edited = finished(f"/v1/revisions/{source['id']}/region-edits", {
        "field_id": fid, "region_set_id": "objects", "operation": "add", "ids": [], "polygon": [[7, 7], [9, 7], [9, 9], [7, 9]]})
    masks = [value["outcome"]["masks"][fid] for value in (source, edited)]
    assert masks[0]["mask_sha256"] != masks[1]["mask_sha256"] and masks[1]["mask_revision_id"] == edited["id"]
    exclusions = [{"field_id": fid, "region_id": 17, "reason": "out of focus"}]
    excluded = finished(f"/v1/revisions/{edited['id']}/region-reconfigure", {
        **region_request(fid), "exclusions": exclusions})
    assert excluded["outcome"]["masks"] == edited["outcome"]["masks"]
    # Exclusions are read from the configuration: the report repeats them.
    assert excluded["config"]["exclusions"] == report_of(store, excluded)["exclusions"] == exclusions
    assert store.one(revisions, id=source["id"]) == source and store.one(revisions, id=edited["id"]) == edited


@pytest.mark.parametrize("error", [PermissionError("in use"), MemoryError()])
def test_a_report_the_worker_cannot_read_does_not_fail_the_analysis(tmp_path, monkeypatch, error):
    """The result is published as before; its outcome is read again before the first step that needs it."""
    client, app, settings, _, _, path, body = setup(tmp_path)
    store = app.state.store
    run = client.post(path, headers=HEADERS, json=body).json()
    assert advance_workspace_runs(store, settings)
    reads = count_reads(monkeypatch, error)
    assert drain(store, settings) == 1
    revision, = store.rows(revisions)
    assert len(reads) == 2 and revision["outcome"] == analysis_outcome(report_of(store, revision))
    assert client.get(f"{path}/{run['id']}").json()["state"] == "succeeded"


def test_results_of_an_earlier_version_are_read_once_and_the_run_goes_on(tmp_path, monkeypatch):
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    store = app.state.store
    client.post(path, headers=HEADERS, json=body).raise_for_status()
    complete(app, settings)
    kept = store.one(revisions, workspace_id=wid)
    forget(store)
    reads = count_reads(monkeypatch)
    second = client.post(path, headers=HEADERS, json={**body, "request_id": "second"}).json()
    assert advance_workspace_runs(store, settings)
    step, = client.get(f"{path}/{second['id']}").json()["steps"]
    assert (step["state"], step["revision_id"]) == ("reused", kept["id"])
    assert len(reads) == 1 and store.one(revisions, workspace_id=wid) == kept
    assert kept["outcome"] == analysis_outcome(report_of(store, kept)) and kept["outcome"]["measured"] == [fid]
    third = client.post(path, headers=HEADERS, json={**body, "request_id": "third"}).json()
    assert advance_workspace_runs(store, settings) and not advance_workspace_runs(store, settings)
    assert client.get(f"{path}/{third['id']}").json()["state"] == "succeeded" and len(reads) == 1


@pytest.mark.parametrize("saved", ["without counts", "without an outcome"])
def test_the_counts_the_screen_asks_for_are_read_once_from_a_result_of_an_earlier_version(tmp_path, monkeypatch, saved):
    """It asks after each change. What is read is not saved, and one that cannot be read is asked for again."""
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    store = app.state.store
    run = client.post(path, headers=HEADERS, json=body).json()
    complete(app, settings)
    client.post(f"{path}/{run['id']}/accept", headers=HEADERS).raise_for_status()

    def listed():
        return client.get(f"/v1/workspaces/{wid}/adopted-results").json()

    expected = listed()
    assert [(value["field_id"], value["failure"]) for value in expected] == [(fid, None)]
    outcome = store.one(revisions, workspace_id=wid)["outcome"]
    earlier = None if saved == "without an outcome" else {**{key: outcome[key] for key in outcome if key != "fields"}, "version": 1}
    with store.transaction() as conn:
        conn.execute(update(revisions).values(outcome=earlier))
    monkeypatch.setattr(outcomes, "_counted", {})
    monkeypatch.setattr(outcomes.time, "sleep", lambda seconds: None)
    reads = count_reads(monkeypatch, *[OSError("held by another program")] * 3)
    assert listed()[0]["failure"] == "region_field_analysis_failed" and len(reads) == 3
    assert listed() == expected and len(reads) == 4
    assert listed() == expected and len(reads) == 4
    assert store.one(revisions, workspace_id=wid)["outcome"] == earlier
    monkeypatch.setattr(outcomes, "COUNTED_KEPT", 1)
    outcomes._counted.clear()
    outcomes._counted["another"] = {}
    assert listed() == expected and list(outcomes._counted) == [expected[0]["revision_id"]]


def run_step_finished(tmp_path):
    """A run whose only step an earlier version's worker has just finished: no outcome, and not yet taken by the run."""
    client, app, settings, wid, _, path, body = setup(tmp_path)
    store = app.state.store
    run = client.post(path, headers=HEADERS, json=body).json()
    assert advance_workspace_runs(store, settings)
    finish_analysis(app, settings)
    revision = store.one(revisions, workspace_id=wid)
    assert revision["outcome"] is None
    return store, settings, lambda: client.get(f"{path}/{run['id']}").json(), revision


@pytest.mark.parametrize("damage", ["missing", "cut", "not a report", "too large", "locked"])
def test_a_report_that_cannot_be_read_fails_its_step_and_not_the_worker(tmp_path, monkeypatch, damage):
    store, settings, view, revision = run_step_finished(tmp_path)
    report = store.safe_path(revision["result_dir"], "measurements.json")
    waits = []
    monkeypatch.setattr(outcomes.time, "sleep", waits.append)
    reads = count_reads(monkeypatch, *{"locked": [PermissionError("in use")] * 9, "too large": [MemoryError()]}.get(damage, []))
    if damage == "missing":
        report.unlink()
    elif damage == "cut":
        report.write_text(report.read_text(encoding="utf-8")[:-20], encoding="utf-8")
    elif damage == "not a report":
        report.write_text("[]", encoding="utf-8")
    assert advance_workspace_runs(store, settings)
    run = view()
    assert run["state"] == "failed" and run["steps"][0]["error"] == "analysis_run_field_failed"
    assert store.one(revisions, id=revision["id"])["outcome"] == UNREADABLE
    assert (len(reads), len(waits)) == ((3, 2) if damage == "locked" else (1, 0))
    # Nothing asks for the file again, and the worker goes on.
    assert not advance_workspace_runs(store, settings) and not process_one(store, settings)
    assert len(reads) == (3 if damage == "locked" else 1)


def test_a_report_in_use_for_a_moment_is_read_again(tmp_path, monkeypatch):
    store, settings, view, revision = run_step_finished(tmp_path)
    waits = []
    monkeypatch.setattr(outcomes.time, "sleep", waits.append)
    reads = count_reads(monkeypatch, PermissionError("in use"), PermissionError("in use"))
    assert advance_workspace_runs(store, settings)
    assert view()["state"] == "succeeded" and len(reads) == 3 and len(waits) == 2
    assert store.one(revisions, id=revision["id"])["outcome"] == analysis_outcome(report_of(store, revision))


def test_a_report_on_a_drive_that_does_not_answer_for_a_moment_is_read_again(tmp_path, monkeypatch):
    store, settings, view, revision = run_step_finished(tmp_path)
    waits, ask = [], Path.stat

    def stat(path, *, follow_symlinks=True):
        if path.name == "measurements.json" and follow_symlinks and len(waits) < 2:
            raise OSError(errno.EBADF, "not now")
        return ask(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(outcomes.time, "sleep", waits.append)
    monkeypatch.setattr(Path, "stat", stat)
    assert advance_workspace_runs(store, settings)
    assert view()["state"] == "succeeded" and len(waits) == 2
    assert store.one(revisions, id=revision["id"])["outcome"] == analysis_outcome(report_of(store, revision))


def test_a_storage_that_does_not_answer_is_not_told_as_a_result_that_cannot_be_read(tmp_path, monkeypatch):
    """The researcher would see a failed analysis, and a run would end with it. Nothing is saved: the next pass asks again."""
    store, settings, view, revision = run_step_finished(tmp_path)
    with monkeypatch.context() as silent:
        count_reads(silent, *[StorageError("Timeout")] * 9)
        assert not advance_workspace_runs(store, settings)
        assert view()["state"] == "running" and store.one(revisions, id=revision["id"])["outcome"] is None
        for ask in (outcome_of, outcome_with_fields):
            with pytest.raises(StorageError):
                ask(store, store.one(revisions, id=revision["id"]))
    assert advance_workspace_runs(store, settings) and view()["state"] == "succeeded"


def test_a_report_that_was_held_for_longer_is_looked_at_once_more_when_a_run_starts(tmp_path, monkeypatch):
    """Otherwise a virus scanner that holds a file for two seconds would make an adopted result unusable for good."""
    client, app, settings, wid, _, _, rid, nucleoli, _ = nuclei_and_requests(tmp_path, monkeypatch)
    store, request, waits = app.state.store, RegionAnalysisRequest.model_validate(nucleoli), []
    monkeypatch.setattr(outcomes.time, "sleep", waits.append)
    reads = count_reads(monkeypatch, *[PermissionError("in use")] * 4)

    def built_on_it():
        with contextlib.suppress(HTTPException), store.transaction() as conn:
            return bool(enqueue_region(store, settings, wid, request, conn=conn, activate=False)["revision_id"])
        return False

    ensure_outcomes(store, [wid], starting=[wid])
    assert store.one(revisions, id=rid)["outcome"] == UNREADABLE and not built_on_it() and (len(reads), len(waits)) == (3, 2)
    ensure_outcomes(store, [wid])  # A run under way does not ask again.
    ensure_outcomes(store, [wid, "other"], starting=["other"])
    assert len(reads) == 3
    ensure_outcomes(store, [wid], starting=[wid])  # Still held: one look, without a wait.
    assert store.one(revisions, id=rid)["outcome"] == UNREADABLE and (len(reads), len(waits)) == (4, 2)
    ensure_outcomes(store, [wid], starting=[wid])
    assert store.one(revisions, id=rid)["outcome"] == analysis_outcome(report_of(store, store.one(revisions, id=rid)))
    assert built_on_it() and len(reads) == 5
    ensure_outcomes(store, [wid], starting=[wid])
    assert len(reads) == 5


def test_only_the_first_pass_of_a_run_looks_again(tmp_path, monkeypatch):
    client, app, settings, wid, _, path, body = setup(tmp_path)
    store = app.state.store
    client.post(path, headers=HEADERS, json=body).raise_for_status()
    complete(app, settings)
    earlier = store.one(revisions, workspace_id=wid)

    def not_readable():
        with store.transaction() as conn:
            conn.execute(update(revisions).where(revisions.c.id == earlier["id"]).values(outcome=UNREADABLE))

    def start(name, **changes):
        run = client.post(path, headers=HEADERS, json={**body, "request_id": name, **changes})
        assert run.status_code == 202, run.text
        assert advance_workspace_runs(store, settings)
        return client.get(f"{path}/{run.json()['id']}").json()["state"]

    not_readable()
    reads = count_reads(monkeypatch, PermissionError("in use"))
    assert start("held") == "succeeded" and store.one(revisions, id=earlier["id"])["outcome"] == UNREADABLE
    assert start("free") == "succeeded" and store.one(revisions, id=earlier["id"]) == earlier and len(reads) == 2
    spec = {"channel_assignment_version": 1, "target": "cell", "settings": {"background": "automatic"},
            "measurement": {"version": "1.2.0", "mode": "automatic_background"}}
    saved = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": 1, "spec": spec})
    assert saved.status_code == 200, saved.text
    assert start("another-policy", spec_version=2) == "running" and len(reads) == 2
    not_readable()
    assert not advance_workspace_runs(store, settings) and len(reads) == 2


def test_the_workers_slots_read_a_report_once_between_them(tmp_path, monkeypatch):
    store, settings, view, _ = run_step_finished(tmp_path)
    reads, together = [], threading.Barrier(4)

    def slow(path):
        reads.append(path)
        time.sleep(0.2)
        return read_json(path)

    def slot(_):
        together.wait(10)
        advance_workspace_runs(store, settings)

    monkeypatch.setattr(outcomes, "read_report", slow)
    with ThreadPoolExecutor(4) as slots:
        list(slots.map(slot, range(4)))
    assert len(reads) == 1 and view()["state"] == "succeeded"


def test_a_step_that_finishes_while_the_run_advances_waits_for_the_next_pass(tmp_path, monkeypatch):
    store, settings, view, _ = run_step_finished(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(workspace_runs, "ensure_outcomes", lambda *_, **__: None)
        assert not advance_workspace_runs(store, settings)
    assert view()["state"] == "running" and view()["steps"][0]["state"] == "queued"
    assert advance_workspace_runs(store, settings) and view()["state"] == "succeeded"


def test_a_run_that_starts_while_reports_are_read_waits_for_the_next_pass(tmp_path, monkeypatch):
    """It builds on a result of an earlier version whose outcome nobody has asked for yet: advanced in this pass, it would
    be told that these outlines cannot be measured again."""
    client, app, settings, wid, _, path, body = setup(tmp_path)
    store = app.state.store
    first = client.post(path, headers=HEADERS, json=body).json()
    complete(app, settings)
    assert client.post(f"{path}/{first['id']}/accept", headers=HEADERS).status_code == 200
    kept, = store.rows(revisions)
    spec = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    spec["spec"]["settings"]["background"] = "automatic"
    spec["spec"]["measurement"] = {"version": "1.2.0", "mode": "automatic_background"}
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=spec).status_code == 200
    forget(store)
    other, *_, other_path, other_body = setup(tmp_path)
    other.post(other_path, headers=HEADERS, json=other_body).raise_for_status()
    started, ensure = [], workspace_runs.ensure_outcomes

    def start_meanwhile(*args, **options):
        ensure(*args, **options)
        if not started:
            started.append(client.post(path, headers=HEADERS, json={**body, "request_id": "second", "spec_version": 2}))

    def step():
        return client.get(f"{path}/{started[0].json()['id']}").json()["steps"][0]

    monkeypatch.setattr(workspace_runs, "ensure_outcomes", start_meanwhile)
    assert advance_workspace_runs(store, settings)
    assert (step()["state"], step()["error"]) == ("pending", None)
    assert advance_workspace_runs(store, settings) and step()["state"] == "queued"
    assert store.one(revisions, id=step()["revision_id"])["config"]["reuse_revision"] == kept["id"]


def test_an_idle_worker_opens_no_transaction_for_runs(tmp_path, monkeypatch):
    client, app, settings, _, _, path, body = setup(tmp_path)
    store = app.state.store
    client.post(path, headers=HEADERS, json=body).raise_for_status()
    complete(app, settings)
    monkeypatch.setattr(store, "transaction", lambda: pytest.fail("a write lock without a run to advance"))
    assert advance_workspace_runs(store, settings) is False


def nuclei_and_requests(tmp_path, monkeypatch):
    """A nuclear revision, and the requests that build on it: nucleoli in its nuclei, and its remeasurement."""
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "sources"}).json()["id"]
    image = tiff_bytes(np.arange(144, dtype=np.uint16).reshape(12, 12))
    field = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS, files={"ch0": image, "ch1": image}, data={
        "specification": json.dumps({"channels": [{"channel_id": stain.lower(), "label": stain, "stain": stain,
                                                   "identity_confirmed": True} for stain in ("DAPI", "NPM1")]})})
    assert field.status_code == 201, field.text
    fid = field.json()["id"]
    labels = np.zeros((12, 12), np.uint32)
    labels[2:10, 2:10] = 17
    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", lambda *a, **kw: (labels, {"engine": "synthetic-test"}))
    measurement = {"version": "1.1.0", "mode": "raw_intensity"}
    nuclear = {"field_ids": [fid], "measurement": measurement, "recipe": {
        "version": "1.2.0", "region_set_id": "nuclei", "label": "Nuclei", "source": "stardist_nuclear",
        "defining_channel_id": "dapi", "nuclear_role_source": "recorded_stain"}}
    url = f"/v1/workspaces/{wid}/region-analyses"
    made = client.post(url, headers=HEADERS, json=nuclear)
    assert made.status_code == 202, made.text
    finish_analysis(app, settings)
    rid = made.json()["revision_id"]
    recipe = RegionCompartmentRecipe(region_set_id="nucleoli", label="Nucleoli", compartment="nucleoli",
                                     nuclear_revision_id=rid, nuclear_channel_id="dapi", defining_channel_id="npm1")
    nucleoli = {"field_ids": [fid], "measurement": measurement, "recipe": recipe.model_dump(mode="json")}
    return client, app, settings, wid, fid, url, rid, nucleoli, {**nuclear, "reuse_revision": rid}


def test_a_source_that_cannot_be_used_is_refused_with_the_code_it_had(tmp_path, monkeypatch):
    client, app, settings, wid, _, url, rid, nucleoli, remeasured = nuclei_and_requests(tmp_path, monkeypatch)
    store = app.state.store

    def answers():
        for body in (nucleoli, remeasured):
            response = client.post(url, headers=HEADERS, json=body)
            yield response.status_code, response.json().get("detail")
            with store.transaction() as conn:
                conn.execute(update(jobs).where(jobs.c.state == "queued").values(state="cancelled"))
                conn.execute(update(workspaces).where(workspaces.c.id == wid).values(active_revision=rid))

    refused = [(422, "compartment_nuclear_source_invalid"), (409, "parent_revision_unavailable")]
    # A result of an earlier version answers from its report, one of this version from the database.
    assert store.one(revisions, id=rid)["outcome"] is None
    assert list(answers()) == [(202, None)] * 2
    ensure_outcomes(store, [wid])
    assert list(answers()) == [(202, None)] * 2
    revision = store.one(revisions, id=rid)
    store.safe_path(revision["result_dir"], "measurements.json").rename(tmp_path / "away.json")
    assert list(answers()) == [(202, None)] * 2
    # Without either, both are refused as a source that is not finished.
    forget(store)
    assert list(answers()) == refused
    assert outcome_of(store, store.one(revisions, id=rid)) == UNREADABLE
    ensure_outcomes(store, [wid])
    assert store.one(revisions, id=rid)["outcome"] == UNREADABLE and list(answers()) == refused
    # The report is back: a request reads it again.
    (tmp_path / "away.json").rename(store.safe_path(revision["result_dir"], "measurements.json"))
    assert list(answers()) == [(202, None)] * 2
    # Outlines without a measurement (it failed) can be measured again, but nothing is built on them.
    with store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == rid).values(outcome={**revision["outcome"], "measured": []}))
    assert list(answers()) == [refused[0], (202, None)]


def test_a_write_transaction_never_reads_a_report(tmp_path, monkeypatch):
    client, app, settings, wid, _, _, rid, nucleoli, remeasured = nuclei_and_requests(tmp_path, monkeypatch)
    store = app.state.store
    reads = count_reads(monkeypatch)
    assert store.one(revisions, id=rid)["outcome"] is None
    for body, refusal in ((nucleoli, (422, "compartment_nuclear_source_invalid")), (remeasured, (409, "parent_revision_unavailable"))):
        request = RegionAnalysisRequest.model_validate(body)
        with pytest.raises(HTTPException) as refused, store.transaction() as conn:
            assert outcome_of(store, store.one(revisions, id=rid)) is None
            enqueue_region(store, settings, wid, request, conn=conn, activate=False)
        assert (refused.value.status_code, refused.value.detail) == refusal and reads == []
        ensure_outcomes(store, [wid])
        with store.transaction() as conn:
            assert enqueue_region(store, settings, wid, request, conn=conn, activate=False)["revision_id"]
        assert len(reads) == 1
        reads.clear()
        with store.transaction() as conn:
            conn.execute(update(revisions).where(revisions.c.id == rid).values(outcome=None))


def test_nucleoli_move_to_other_nuclei_only_when_these_are_the_same(tmp_path, monkeypatch):
    """What `same_mask_dependency` compares, from the outcomes and, for the exclusions, from the configurations."""
    client, app, settings, wid, fid, _, rid, nucleoli, _ = nuclei_and_requests(tmp_path, monkeypatch)
    store = app.state.store
    ensure_outcomes(store, [wid])
    source, recipe, others = dict(store.one(revisions, id=rid)), nucleoli["recipe"], []

    def moves(**changes):
        others.append(uid())
        with store.transaction() as conn:
            conn.execute(revisions.insert().values(**{**source, "id": others[-1], **changes}))
        return can_rebind_compartment(store, recipe, {**recipe, "nuclear_revision_id": others[-1]}, wid, [fid])

    assert moves()
    mask = source["outcome"]["masks"][fid]
    assert not moves(outcome={**source["outcome"], "masks": {fid: {**mask, "mask_sha256": "0" * 64}}})
    assert not moves(outcome={**source["outcome"], "masks": {}})
    assert not moves(outcome={**source["outcome"], "measured": []})
    assert not moves(state="failed") and not moves(workspace_id="other")
    assert not moves(config={**source["config"], "exclusions": [{"field_id": fid, "region_id": 17, "reason": "blurred"}]})
    assert moves(config={**source["config"], "exclusions": [{"field_id": "other", "region_id": None, "reason": "blurred"}]})
    # A result whose outcome the database does not have: read from its report, except inside a write transaction.
    for outcome in (None, UNREADABLE):
        assert moves(outcome=outcome)
        with store.transaction():
            assert not can_rebind_compartment(store, recipe, {**recipe, "nuclear_revision_id": others[-1]}, wid, [fid])


@pytest.mark.sqlite_only
def test_every_earlier_database_is_upgraded_in_place_and_keeps_its_results(tmp_path):
    versions = sorted(script.revision for script in ScriptDirectory.from_config(migrations()).walk_revisions())
    assert versions[0] == "0001" and versions[-1] == schema_head()
    for version in versions[:versions.index("0015")]:
        with contextlib.closing(sqlite3.connect(older_database(tmp_path / version, version))) as conn:
            conn.execute("INSERT INTO revisions (id, workspace_id, config, state, reviewed, review_record, result_dir, created)"
                         """ VALUES ('r', 'w', '{"kept": 1.5}', 'succeeded', 1, '{"confirmed_at": 1.0}', 'runs/a/output', 2)""")
            conn.commit()
        for _ in range(2):  # The second start migrates nothing.
            store = Store(tmp_path / version)
            saved = store.one(revisions, id="r")
            assert dict(saved) == {"id": "r", "workspace_id": "w", "parent_id": None, "config": {"kept": 1.5},
                                   "state": "succeeded", "reviewed": True, "review_record": {"confirmed_at": 1.0},
                                   "result_dir": "runs/a/output", "created": 2.0, "outcome": None}
            store.engine.dispose()


@pytest.mark.sqlite_only
def test_a_run_under_way_continues_after_the_update(tmp_path, monkeypatch):
    """The program was updated after the nuclei of a run had finished and while the worker held nothing: the run takes the
    finished step from its report, goes on with the next ones and can be adopted."""
    from cytellect_analysis.compartment_engine import derive_compartment_masks

    client, app, settings, wid, fid, path, body = setup(tmp_path / "before")
    assert client.put(f"/v1/workspaces/{wid}/channel-assignments", headers=HEADERS, json={
        "version": 1, "assignments": [{"channel_id": "actin", "stain": None, "role": "nuclear"}]}).status_code == 200
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": 1, "spec": {
        "channel_assignment_version": 2, "target": "nucleoplasm", "settings": {"nuclearMaxSide": 128}}}).status_code == 200
    nuclei, nucleoli = np.zeros((12, 12), np.uint32), np.zeros((12, 12), np.uint32)
    nuclei[2:10, 2:10], nucleoli[5:7, 5:7] = 17, 53
    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", lambda *a, **kw: (nuclei, {"engine": "synthetic-test"}))
    monkeypatch.setattr("cytellect_worker.regions.detect_compartments",
                        lambda **kw: derive_compartment_masks(kw["nuclei"], nucleoli, {17: "candidate"}))
    run = client.post(path, headers=HEADERS, json={**body, "spec_version": 2, "target": "nucleoplasm"}).json()
    assert advance_workspace_runs(app.state.store, settings)
    finish_analysis(app, settings)
    app.state.store.engine.dispose()

    # The data folder as version 0014 of the schema knows it, opened by this version.
    after = tmp_path / "after"
    shutil.copytree(tmp_path / "before", after, ignore=shutil.ignore_patterns("cytellect.sqlite*"))
    older_database(after, "0014", rows_of=tmp_path / "before")
    settings = replace(settings, data_dir=after)
    updated = create_app(settings)
    store = updated.state.store
    browser = TestClient(updated)
    browser.cookies.update(client.cookies)
    with store.read() as conn:
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == schema_head()
        assert conn.execute(select(revisions.c.outcome)).scalars().all() == [None]
    assert browser.get(f"{path}/{run['id']}").json()["steps"][0]["state"] == "queued"
    assert advance_workspace_runs(store, settings)
    for _ in range(2):
        assert finish_analysis(updated, settings)["field_failures"] == []
        assert advance_workspace_runs(store, settings)
    result = browser.get(f"{path}/{run['id']}").json()
    assert result["state"] == "succeeded", result
    for step in result["steps"]:
        revision = store.one(revisions, id=step["revision_id"])
        assert revision["outcome"] == analysis_outcome(report_of(store, revision))
    assert browser.post(f"{path}/{run['id']}/accept", headers=HEADERS).status_code == 200


@pytest.mark.sqlite_only
def test_results_of_an_earlier_release_get_the_outcomes_of_their_reports(tmp_path):
    """The public demo's workspaces, saved by an earlier release from registered public images."""
    with zipfile.ZipFile(SEED) as seed:
        for name in seed.namelist():
            if name == "cytellect.sqlite" or name.endswith("/measurements.json"):
                seed.extract(name, tmp_path)
    store = Store(tmp_path)
    forget(store)
    before = {row["id"]: dict(row) for row in store.rows(revisions)}
    assert len(before) > 100
    ensure_outcomes(store, {row["workspace_id"] for row in before.values()})
    for row in store.rows(revisions):
        report = report_of(store, row)
        assert row["outcome"] == analysis_outcome(report) and set(row["outcome"]["measured"]) == set(row["config"]["field_ids"])
        assert report["exclusions"] == row["config"]["exclusions"]
        assert {**row, "outcome": None} == before[row["id"]]


def test_the_outcome_is_plain_json_even_for_an_odd_report(tmp_path):
    """A value that JSON has no name for never reaches the column: reports are written without one (storage.clean)."""
    write_json(tmp_path / "measurements.json", {"field_tables": {"a": {}}, "field_masks": {"a": {"score": float("nan")}}})
    outcome = outcomes.attempt_outcome({"kind": "analysis"}, tmp_path)
    assert json.loads(json.dumps(outcome, allow_nan=False)) == outcome and outcome["masks"]["a"]["score"] is None
    assert outcomes.attempt_outcome({"kind": "statistics"}, tmp_path) is None
    assert outcomes.attempt_outcome({"kind": "analysis"}, tmp_path / "absent") is None
