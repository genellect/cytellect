"""Durable job orchestration, private ownership and explicit adoption only."""
import io
import json

import numpy as np
import pytest
import tifffile
from cytellect_analysis.region_contracts import role_evidence
from cytellect_api import region_enqueue, workspace_runs
from cytellect_api.analysis_spec import RequestedMetric
from cytellect_api.app import create_app
from cytellect_api.channel_assignments import effective_assignments, entries_of
from cytellect_api.db import Store, jobs, revisions, rows_by_id, workspace_analysis_runs, workspace_selections
from cytellect_api.workspace_runs import _earlier_steps, adoption, advance_workspace_runs
from fastapi.testclient import TestClient
from pydantic import ValidationError
from region_bundles import unpacked
from sqlalchemy import event, update
from test_api_worker import HEADERS, authenticated
from test_region_api import make_field
from test_region_cohorts import finish_analysis
from test_region_ome import upload


def setup(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "run"}).json()["id"]
    fid = make_field(client, wid, labels=False).json()["id"]
    assert (
        client.put(
            f"/v1/workspaces/{wid}/channel-assignments",
            headers=HEADERS,
            json={"version": 0, "assignments": [{"channel_id": "actin", "stain": None, "role": "measure"}]},
        ).status_code
        == 200
    )
    spec = {"channel_assignment_version": 1, "target": "cell"}
    assert (
        client.put(
            f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": 0, "spec": spec}
        ).status_code
        == 200
    )
    path = f"/v1/workspaces/{wid}/runs"
    body = {"request_id": "first", "spec_version": 1, "target": "cell", "field_ids": [fid]}
    return client, app, settings, wid, fid, path, body


def complete(app, settings):
    assert advance_workspace_runs(app.state.store, settings)
    finish_analysis(app, settings)
    assert advance_workspace_runs(app.state.store, settings)


def test_manual_cell_initialization_without_stain_or_role_assignment(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "manual"}).json()["id"]
    fid = make_field(client, wid, labels=False).json()["id"]
    saved = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS,
                       json={"version": 0, "spec": {"channel_assignment_version": 0, "target": "cell"}})
    assert saved.status_code == 200, saved.text
    path = f"/v1/workspaces/{wid}/runs"
    created = client.post(path, headers=HEADERS, json={"request_id": "manual-without-roles",
                          "spec_version": 1, "target": "cell", "field_ids": [fid]})
    assert created.status_code == 202, created.text
    complete(app, settings)
    result = client.get(f"{path}/{created.json()['id']}").json()
    assert result["state"] == "succeeded", result
    assert result["steps"][0]["recipe"]["source"] == "manual"
    assert result["steps"][0]["recipe"]["defining_channel_id"] is None
    assert client.post(f"{path}/{created.json()['id']}/accept", headers=HEADERS).status_code == 200


def test_manual_cell_runs_survive_restart_without_adoption_and_accept_exact_candidate(tmp_path):
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    original = client.get(f"/v1/workspaces/{wid}/selection").json()
    response = client.post(path, headers=HEADERS, json=body)
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    assert client.post(path, headers=HEADERS, json=body).json()["id"] == run_id
    complete(app, settings)
    assert client.get(f"/v1/workspaces/{wid}/selection").json() == original
    saved = client.get(f"{path}/{run_id}").json()
    assert saved["state"] == "succeeded"
    assert saved["steps"][0]["recipe"]["source"] == "manual"
    restarted = TestClient(create_app(settings))
    restarted.cookies.update(client.cookies)
    assert restarted.get(f"{path}/{run_id}").json() == saved
    accepted = restarted.post(f"{path}/{run_id}/accept", headers=HEADERS)
    assert accepted.status_code == 200, accepted.text
    selected = restarted.get(f"/v1/workspaces/{wid}/selection").json()
    assert selected["entries"][0]["target_revisions"]["cell"] == saved["steps"][0]["revision_id"]
    assert restarted.post(f"{path}/{run_id}/accept", headers=HEADERS).status_code == 200
    assert restarted.get(f"/v1/workspaces/{wid}/selection").json() == selected


def test_submission_owner_cas_unknown_fields_and_request_id_conflict(tmp_path):
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert foreign.post(path, headers=HEADERS, json=body).status_code == 404
    assert foreign.get(path).status_code == 404
    assert client.post(path, json=body).status_code == 403
    assert client.post(path, headers=HEADERS, json={**body, "spec_version": 9}).status_code == 409
    assert client.post(path, headers=HEADERS, json={**body, "field_ids": ["missing"]}).status_code == 422
    created = client.post(path, headers=HEADERS, json=body).json()
    assert foreign.get(f"{path}/{created['id']}").status_code == 404
    assert client.post(path, headers=HEADERS, json={**body, "target": "nuclei"}).status_code == 409
    assert len(app.state.store.rows(workspace_analysis_runs, workspace_id=wid)) == 1


def test_repeated_coordinator_does_not_duplicate_jobs(tmp_path):
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    advance_workspace_runs(app.state.store, settings)
    advance_workspace_runs(Store(settings.data_dir), settings)
    assert len(app.state.store.rows(jobs, workspace_id=wid)) == 1
    assert client.get(f"{path}/{run['id']}").json()["steps"][0]["state"] == "queued"


def test_successful_job_with_failed_field_keeps_specific_reason(tmp_path):
    from cytellect_api.storage import write_json

    client, app, settings, _, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    advance_workspace_runs(app.state.store, settings)
    claimed = app.state.store.claim()
    output = app.state.store.safe_path("results", claimed["id"])
    write_json(output / "measurements.json", {
        "field_tables": {},
        "field_failures": [{"field_id": fid, "reason": "cellpose_model_integrity_failed"}],
    })
    assert app.state.store.finish(claimed, app.state.store.relative_path(output))
    advance_workspace_runs(app.state.store, settings)
    saved = client.get(f"{path}/{run['id']}").json()
    assert saved["state"] == "failed"
    assert saved["steps"][0]["error"] == "cellpose_model_integrity_failed"
    assert client.post(f"{path}/{run['id']}/accept", headers=HEADERS).status_code == 409


def test_changed_spec_or_adoption_refuses_candidate_adoption(tmp_path):
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    complete(app, settings)
    saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    saved["spec"]["settings"]["nuclearProbability"] = 0.7
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved).status_code == 200
    assert client.post(f"{path}/{run['id']}/accept", headers=HEADERS).status_code == 409
    assert client.get(f"/v1/workspaces/{wid}/selection").json()["entries"][0]["revision_id"] is None


def test_declaring_only_the_primary_measure_keeps_candidate_adoption(tmp_path):
    """genellect/cytellect#257 RP-04: a save that only declares (or withdraws) the primary measure leaves detection and
    measurement unchanged, so the complete candidate stays adoptable; the version alone does not decide."""
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    complete(app, settings)
    saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    declared = {"metric": "area_px", "region_set_id": "cell", "channel_id": None}
    saved["spec"]["primary_outcome"] = declared
    response = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved)
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2 and response.json()["spec"]["primary_outcome"]["declared_at"]
    accepted = client.post(f"{path}/{run['id']}/accept", headers=HEADERS)
    assert accepted.status_code == 200, accepted.text
    candidate = client.get(f"{path}/{run['id']}").json()["steps"][0]["revision_id"]
    assert client.get(f"/v1/workspaces/{wid}/selection").json()["entries"][0]["target_revisions"]["cell"] == candidate


def test_statistics_conditions_keep_candidate_adoption(tmp_path):
    """genellect/cytellect#317 D4 (U05): the statistics and figure conditions and the experiment design are read from
    results, so saving them before adopting keeps a run's candidates adoptable and current; a detection setting does not."""
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    complete(app, settings)
    saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    before = saved["spec"]
    from cytellect_api.workspace_runs import READING_ONLY, same_detection_spec
    changed = {**before, **{key: f"changed {key}" for key in READING_ONLY}}
    assert same_detection_spec(changed, before)
    assert not same_detection_spec({**changed, "settings": {**before["settings"], "nuclearProbability": 0.7}}, before)
    assert not same_detection_spec({**changed, "processing": {"changed": True}}, before)
    saved["spec"]["figure_presentation"] = None
    saved["spec"]["additional_analyses"] = []
    saved["spec"]["metrics"] = []
    response = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved)
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2
    assert [value["spec_current"] for value in client.get(path).json()] == [True]
    accepted = client.post(f"{path}/{run['id']}/accept", headers=HEADERS)
    assert accepted.status_code == 200, accepted.text


def test_a_run_made_under_other_stains_is_not_current(tmp_path):
    """genellect/cytellect#337: naming a stain after the detection leaves a run that accept refuses, so the list must
    not offer its candidates again."""
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    complete(app, settings)
    assert [value["spec_current"] for value in client.get(path).json()] == [True]
    assert client.get(f"{path}/current").json()["id"] == run["id"]
    url = f"/v1/workspaces/{wid}/channel-assignments"
    stored = client.get(url).json()
    channels = client.get(f"/v1/workspaces/{wid}/region-fields").json()[0]["image_info"]["channels"]
    renamed = [{"channel_id": channel["channel_id"], "stain": f"stain {index}", "role": "measure" if index else "nuclear"}
               for index, channel in enumerate(channels)]
    saved = client.put(url, headers=HEADERS, json={"version": stored["version"], "assignments": renamed, "field_ids": [fid]})
    assert saved.status_code == 200, saved.text
    assert [value["spec_current"] for value in client.get(path).json()] == [False]
    assert client.get(f"{path}/current").json() is None
    assert client.post(f"{path}/{run['id']}/accept", headers=HEADERS).json()["detail"] == "channel_assignments_changed"


def test_the_requested_metric_is_shown_without_changing_candidates(tmp_path):
    """genellect/cytellect#317 B6 (GD-05): the measure the image screen shows is saved with the analysis settings, apart
    from the primary-measure declaration; choosing another one keeps a run's candidates adoptable and current."""
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    complete(app, settings)
    saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    requested = {"metric": "area_px", "region_set_id": "cell", "channel_id": None}
    saved["spec"]["requested_metric"] = requested
    response = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved)
    assert response.status_code == 200, response.text
    assert response.json()["spec"]["requested_metric"] == {**requested, "version": "1.0.0"}
    assert "primary_outcome" not in response.json()["spec"]
    assert [run["spec_current"] for run in client.get(path).json()] == [True]
    accepted = client.post(f"{path}/{run['id']}/accept", headers=HEADERS)
    assert accepted.status_code == 200, accepted.text
    # A measure no result can have is refused, as a declaration is.
    saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    saved["spec"]["requested_metric"] = {"metric": "nucleolar_area_fraction", "region_set_id": "nuclei", "channel_id": None}
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved).status_code == 422
    with pytest.raises(ValidationError, match="requested_metric_region_mismatch"):
        RequestedMetric(metric="nucleolar_area_fraction", region_set_id="nuclei")
    with pytest.raises(ValidationError, match="requested_metric_channel_mismatch"):
        RequestedMetric(metric="mean", region_set_id="nucleoplasm")
    assert RequestedMetric(metric="mean", region_set_id="nucleoplasm", channel_id="c2").channel_id == "c2"


def test_declaration_with_a_detection_change_refuses_candidate_adoption(tmp_path):
    """The declaration exempts nothing else: a detection setting changed in the same save still refuses the run."""
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    complete(app, settings)
    saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    saved["spec"]["primary_outcome"] = {"metric": "area_px", "region_set_id": "cell", "channel_id": None}
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved).status_code == 200
    saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    saved["spec"]["settings"]["nuclearProbability"] = 0.7
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved).status_code == 200
    refused = client.post(f"{path}/{run['id']}/accept", headers=HEADERS)
    assert refused.status_code == 409 and refused.json()["detail"] == "analysis_spec_changed"
    assert client.get(f"/v1/workspaces/{wid}/selection").json()["entries"][0]["revision_id"] is None


def test_declaration_keeps_a_preview_reusable_and_listed_current_but_a_detection_change_does_not(tmp_path):
    """After a declaration-only save, a later run reuses the earlier preview instead of detecting again, and the run list
    reports the preview current (recovered after a reload); after a detection change, neither."""
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    preview = client.post(path, headers=HEADERS, json={**body, "purpose": "preview"}).json()
    complete(app, settings)
    candidate = client.get(f"{path}/{preview['id']}").json()["steps"][0]["revision_id"]
    saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    saved["spec"]["primary_outcome"] = {"metric": "area_px", "region_set_id": "cell", "channel_id": None}
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved).status_code == 200
    assert [run["spec_current"] for run in client.get(path).json()] == [True]
    measured = client.post(path, headers=HEADERS, json={**body, "request_id": "declared", "spec_version": 2}).json()
    advance_workspace_runs(app.state.store, settings)
    steps = client.get(f"{path}/{measured['id']}").json()["steps"]
    assert [(step["state"], step["revision_id"]) for step in steps] == [("reused", candidate)]

    # A change of settings this step's request does not read (the nuclear detector, for a manual cell set) leaves
    # its earlier result reusable, though the earlier runs are no longer current for adoption (plan §13.14).
    saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    saved["spec"]["settings"]["nuclearProbability"] = 0.7
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved).status_code == 200
    assert {run["id"]: run["spec_current"] for run in client.get(path).json()} == {
        preview["id"]: False, measured["id"]: False}
    unrelated = client.post(path, headers=HEADERS, json={**body, "request_id": "unrelated", "spec_version": 3}).json()
    advance_workspace_runs(app.state.store, settings)
    assert [(step["state"], step["revision_id"]) for step in client.get(f"{path}/{unrelated['id']}").json()["steps"]] == [
        ("reused", candidate)]

    # A change the step's request reads (its measurement policy) measures again.
    saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    saved["spec"]["measurement"] = {"version": "1.2.0", "mode": "automatic_background"}
    saved["spec"]["settings"]["background"] = "automatic"
    response = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved)
    assert response.status_code == 200, response.text
    changed = client.post(path, headers=HEADERS, json={**body, "request_id": "changed", "spec_version": 4}).json()
    advance_workspace_runs(app.state.store, settings)
    assert client.get(f"{path}/{changed['id']}").json()["steps"][0]["state"] != "reused"


def test_cancel_keeps_adopted_results_and_never_starts_pending_steps(tmp_path):
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    assert client.post(f"{path}/{run['id']}/cancel", headers=HEADERS).json()["state"] == "cancelled"
    assert not advance_workspace_runs(app.state.store, settings)
    assert app.state.store.rows(jobs, workspace_id=wid) == []
    assert client.post(f"{path}/{run['id']}/accept", headers=HEADERS).status_code == 409


def test_dependency_candidates_pin_parent_masks_and_adopt_together(tmp_path, monkeypatch):
    import numpy as np
    from cytellect_analysis.background_candidate import occupied_sha256
    from cytellect_analysis.compartment_engine import derive_compartment_masks
    from cytellect_analysis.region_exports import replay_region_bundle
    from cytellect_api.storage import read_json
    from cytellect_worker.main import process_one

    client, app, settings, wid, fid, path, body = setup(tmp_path)
    assert (
        client.put(
            f"/v1/workspaces/{wid}/channel-assignments",
            headers=HEADERS,
            json={"version": 1, "assignments": [{"channel_id": "actin", "stain": None, "role": "nuclear"}]},
        ).status_code
        == 200
    )
    spec = {"channel_assignment_version": 2, "target": "nucleoplasm", "settings": {"nuclearMaxSide": 128}}
    assert (
        client.put(
            f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": 1, "spec": spec}
        ).status_code
        == 200
    )
    nuclei = np.zeros((12, 12), np.uint32)
    nuclei[2:10, 2:10] = 17
    nucleoli = np.zeros_like(nuclei)
    nucleoli[5:7, 5:7] = 53
    monkeypatch.setattr(
        "cytellect_worker.regions.detect_nuclei", lambda *a, **kw: (nuclei, {"engine": "synthetic-test"})
    )
    monkeypatch.setattr(
        "cytellect_worker.regions.detect_compartments",
        lambda **kw: derive_compartment_masks(kw["nuclei"], nucleoli, {17: "candidate"}),
    )
    run = client.post(path, headers=HEADERS, json={**body, "spec_version": 2, "target": "nucleoplasm"}).json()
    advance_workspace_runs(app.state.store, settings)
    for _ in range(3):
        report = finish_analysis(app, settings)
        assert report["field_failures"] == []
        advance_workspace_runs(app.state.store, settings)
    saved = client.get(f"{path}/{run['id']}").json()
    assert saved["state"] == "succeeded", saved
    nucleus, child, plasm = saved["steps"]
    assert child["recipe"]["nuclear_revision_id"] == nucleus["revision_id"]
    assert plasm["recipe"]["nuclear_revision_id"] == nucleus["revision_id"]
    assert plasm["recipe"]["nucleolar_revision_id"] == child["revision_id"]
    assert client.get(f"/v1/workspaces/{wid}/selection").json()["entries"][0]["revision_id"] is None
    accepted = client.post(f"{path}/{run['id']}/accept", headers=HEADERS)
    assert accepted.status_code == 200, accepted.text
    selected = client.get(f"/v1/workspaces/{wid}/selection").json()["entries"][0]["target_revisions"]
    assert selected == {step["target"]: step["revision_id"] for step in saved["steps"]}
    # The background of the nucleoli and the nucleoplasm is looked for outside the whole nuclei, and found again on replay.
    revision = app.state.store.one(revisions, id=plasm["revision_id"])
    table = read_json(app.state.store.safe_path(revision["result_dir"], "measurements.json"))["field_tables"][fid]
    assert revision["config"]["measurement"] == {"version": "1.3.0", "mode": "raw_intensity"}
    assert {entry["background"]["exclusion_mask_sha256"] for entry in table["channel_provenance"]} == {occupied_sha256(nuclei > 0)}
    assert client.post(f"/v1/revisions/{plasm['revision_id']}/review", headers=HEADERS, json={}).status_code == 200
    export = client.post(f"/v1/revisions/{plasm['revision_id']}/export?include_raw=true", headers=HEADERS).json()["job_id"]
    process_one(app.state.store, settings)
    bundle = unpacked(app.state.store.safe_path(app.state.store.one(jobs, id=export)["result_dir"]))
    assert replay_region_bundle(bundle, bundle / "raw", tmp_path / "replayed")["matched_saved_measurements"]
    # An unchanged request reuses corrected/adopted definitions instead of detecting again.
    again = client.post(
        path,
        headers=HEADERS,
        json={**body, "request_id": "again", "spec_version": 2, "target": "nucleoplasm"},
    ).json()
    advance_workspace_runs(app.state.store, settings)
    assert {step["state"] for step in client.get(f"{path}/{again['id']}").json()["steps"]} == {"reused"}


@pytest.mark.parametrize("excluded", [False, True])
def test_compartments_follow_nuclei_measured_again_unless_a_nucleus_was_excluded(tmp_path, monkeypatch, excluded):
    """合成の 12×12 画像: nuclei measured under another policy keep their outlines, so the nucleoli and the nucleoplasm made
    from them are measured again on the new revision and not detected again. A nucleus left out in between changes what
    they were made from: they are detected again."""
    import numpy as np
    from cytellect_analysis.compartment_engine import derive_compartment_masks
    from cytellect_api.db import revisions

    client, app, settings, wid, fid, path, body = setup(tmp_path)
    store = app.state.store
    assert client.put(f"/v1/workspaces/{wid}/channel-assignments", headers=HEADERS, json={
        "version": 1, "assignments": [{"channel_id": "actin", "stain": None, "role": "nuclear"}]}).status_code == 200
    nuclei, nucleoli, detected = np.zeros((12, 12), np.uint32), np.zeros((12, 12), np.uint32), []
    nuclei[2:5, 2:5], nuclei[7:10, 2:10], nucleoli[8, 5:7] = 17, 18, 53

    def detect_nuclei(*args, **kwargs):
        detected.append("nuclei")
        return nuclei, {"engine": "synthetic-test"}

    def detect_compartments(**kwargs):
        detected.append("nucleoli")
        states = {int(label): "candidate" if label == 18 else "no_candidate" for label in np.unique(kwargs["nuclei"]) if label}
        return derive_compartment_masks(kwargs["nuclei"], nucleoli, states)

    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", detect_nuclei)
    monkeypatch.setattr("cytellect_worker.regions.detect_compartments", detect_compartments)

    def run(name, version, **measurement):
        spec = {"channel_assignment_version": 2, "target": "nucleoplasm", **measurement,
                "settings": {"nuclearMaxSide": 128, "background": "automatic" if measurement else "raw"}}
        saved = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": version, "spec": spec})
        assert saved.status_code == 200, saved.text
        run_id = client.post(path, headers=HEADERS, json={**body, "request_id": name, "target": "nucleoplasm",
                                                          "spec_version": version + 1}).json()["id"]
        advance_workspace_runs(store, settings)
        for _ in range(3):
            assert finish_analysis(app, settings)["field_failures"] == []
            advance_workspace_runs(store, settings)
        result = client.get(f"{path}/{run_id}").json()
        assert result["state"] == "succeeded", result
        assert client.post(f"{path}/{run_id}/accept", headers=HEADERS).status_code == 200
        return [store.one(revisions, id=step["revision_id"]) for step in result["steps"]]

    first = run("first", 1)
    assert detected == ["nuclei", "nucleoli"]
    source = first[0]
    if excluded:
        assert client.post(f"/v1/workspaces/{wid}/current", headers=HEADERS,
                           json={"revision_id": source["id"]}).status_code == 200
        made = client.post(f"/v1/revisions/{source['id']}/region-reconfigure", headers=HEADERS, json={
            "recipe": source["config"]["recipe"], "measurement": source["config"]["measurement"],
            "exclusions": [{"field_id": fid, "region_id": 17, "reason": "out of focus"}]})
        assert made.status_code == 202, made.text
        finish_analysis(app, settings)
        source = store.one(revisions, id=made.json()["revision_id"])
        selection = client.get(f"/v1/workspaces/{wid}/selection").json()
        selection["entries"][0]["revision_id"] = source["id"]
        assert client.post(f"/v1/workspaces/{wid}/selection", headers=HEADERS, json=selection).status_code == 200
    again = run("again", 2, measurement={"version": "1.2.0", "mode": "automatic_background"})
    reused = [revision["config"]["reuse_revision"] for revision in again]
    assert reused[0] == source["id"] and again[1]["config"]["recipe"]["nuclear_revision_id"] == again[0]["id"]
    if excluded:
        assert detected == ["nuclei", "nucleoli", "nucleoli"] and reused[1:] == [None, None]
    else:
        assert detected == ["nuclei", "nucleoli"] and reused[1:] == [first[1]["id"], first[2]["id"]]


def test_an_analysis_keeps_the_version_in_which_it_measures_raw_values(tmp_path):
    """Policy 1.3.0 adds the level of the background. An analysis that began before it stays at 1.1.0, also for images that
    are added later: the brightness of one figure is decided from tables of one kind."""
    def revision_of(app, settings, made):
        assert made.status_code == 202, made.text
        finish_analysis(app, settings)
        return app.state.store.one(revisions, id=made.json()["revision_id"])["config"]["measurement"]["version"]

    recipe = {"region_set_id": "cells", "label": "Cells", "source": "manual"}
    for first, then in (("1.1.0", "1.3.0"), ("1.3.0", "1.1.0")):
        client, app, settings, wid, fid, path, body = setup(tmp_path / first)
        direct = {"field_ids": [fid], "recipe": recipe, "backgrounds": {}}
        assert revision_of(app, settings, client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json={
            **direct, "measurement": {"version": first, "mode": "raw_intensity"}})) == first
        assert revision_of(app, settings, client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json={
            **direct, "measurement": {"version": then, "mode": "raw_intensity"}})) == first
        saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
        saved["spec"]["measurement"] = {"version": then, "mode": "raw_intensity"}
        assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved).status_code == 200
        run = client.post(path, headers=HEADERS, json={**body, "spec_version": 2}).json()
        complete(app, settings)
        step = client.get(f"{path}/{run['id']}").json()["steps"][0]
        assert app.state.store.one(revisions, id=step["revision_id"])["config"]["measurement"]["version"] == first
        # What the settings name afterwards refuses no candidate.
        saved = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
        saved["spec"]["measurement"] = {"version": first, "mode": "raw_intensity"}
        assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=saved).status_code == 200
        assert client.post(f"{path}/{run['id']}/accept", headers=HEADERS).status_code == 200


def test_measurement_policy_change_reuses_original_mask_revision(tmp_path):
    from cytellect_api.db import revisions
    from cytellect_api.storage import read_json

    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    complete(app, settings)
    assert client.post(f"{path}/{run['id']}/accept", headers=HEADERS).status_code == 200
    original = client.get(f"{path}/{run['id']}").json()["steps"][0]["revision_id"]
    spec = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    spec["spec"]["settings"]["background"] = "automatic"
    spec["spec"]["measurement"] = {"version": "1.2.0", "mode": "automatic_background"}
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=spec).status_code == 200
    next_run = client.post(
        path, headers=HEADERS, json={**body, "request_id": "background", "spec_version": 2}
    ).json()
    complete(app, settings)
    revised = client.get(f"{path}/{next_run['id']}").json()["steps"][0]["revision_id"]
    assert app.state.store.one(revisions, id=revised)["config"]["reuse_revision"] == original

    def mask(rid):
        rev = app.state.store.one(revisions, id=rid)
        return read_json(app.state.store.safe_path(rev["result_dir"], "measurements.json"))["field_masks"][
            fid
        ]

    assert mask(revised)["mask_revision_id"] == mask(original)["mask_revision_id"]
    assert mask(revised)["mask_sha256"] == mask(original)["mask_sha256"]


def test_background_pending_preview_cannot_be_adopted_as_confirmed_measurement(tmp_path):
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    spec = client.get(f"/v1/workspaces/{wid}/analysis-spec").json()
    spec["spec"]["settings"]["background"] = "confirmed_roi"
    spec["spec"]["measurement"] = None
    response = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json=spec)
    assert response.status_code == 200, response.text
    run = client.post(path, headers=HEADERS, json={**body, "spec_version": 2, "purpose": "preview"}).json()
    complete(app, settings)
    saved = client.get(f"{path}/{run['id']}").json()
    assert saved["state"] == "succeeded"
    assert saved["steps"][0]["background_pending"] is True
    assert (
        client.post(f"{path}/{run['id']}/accept", headers=HEADERS).json()["detail"]
        == "analysis_run_background_required"
    )
    assert (
        client.get(f"/v1/workspaces/{wid}/analysis-spec").json()["spec"]["settings"]["background"]
        == "confirmed_roi"
    )
    assert client.get(f"/v1/workspaces/{wid}/selection").json()["entries"][0]["revision_id"] is None


def test_a_field_that_was_corrected_since_keeps_its_outlines_and_the_others_are_adopted(growing):
    growing.add(2, 3, 4)
    run, late = growing.start(2, 3, 4), growing.start(3)
    growing.finish()
    growing.ask("POST", f"runs/{late}/accept")  # Another window, or a correction, was faster for the third.
    newer = {row["field_id"]: row["revision_id"] for row in growing.ask("GET", "selection")["entries"]}
    accepted = growing.ask("POST", f"runs/{run}/accept")
    [kept] = accepted["kept"]
    now = {row["field_id"]: row["revision_id"] for row in growing.ask("GET", "selection")["entries"]}
    assert accepted["state"] == "adopted" and now[kept] == newer[kept] is not None and growing.adopted() == {2, 3, 4}
    # An answer that was lost is asked for again.
    assert growing.ask("POST", f"runs/{run}/accept")["kept"] == [kept] == growing.ask("GET", f"runs/{run}")["kept"]


def test_one_image_of_a_run_is_taken_into_use_and_the_others_keep_their_candidates(growing):
    """Nothing is detected or measured again for it, and the others can be used later, also after the analysis was opened again."""
    growing.add(2, 3, 4)
    run = growing.start(2, 3, 4)
    growing.finish()
    found, made = {step["field_id"]: step["revision_id"] for step in growing.ask("GET", f"runs/{run}")["steps"]}, len(growing.app.state.store.rows(jobs))
    [one, two, three] = (growing.fields[width] for width in (2, 3, 4))
    accepted = growing.ask("POST", f"runs/{run}/accept", {"field_ids": [two]})
    assert (accepted["state"], [step["field_id"] for step in accepted["steps"]], accepted.get("kept")) == ("adopted", [two], None)
    assert growing.adopted() == {3} and {row["field_id"]: row["revision_id"] for row in growing.ask("GET", "selection")["entries"]}[two] == found[two]
    # An answer that was lost is asked for again.
    assert growing.ask("POST", f"runs/{run}/accept", {"field_ids": [two]}) == accepted
    # The others wait as before.
    waiting = growing.ask("GET", "runs/current")
    assert (waiting["id"], waiting["state"], {step["field_id"] for step in waiting["steps"]}) == (run, "succeeded", {one, three})
    growing.ask("POST", f"runs/{run}/accept", {"field_ids": [one]})
    assert growing.adopted() == {2, 3} and growing.current()[1] == run
    assert growing.ask("POST", f"runs/{run}/accept")["state"] == "adopted" and growing.adopted() == {2, 3, 4}
    assert {row["field_id"]: row["revision_id"] for row in growing.ask("GET", "selection")["entries"]} == found
    assert growing.detected == [2, 3, 4] and len(growing.app.state.store.rows(jobs)) == made and growing.current()[1] == run


def test_what_was_found_stays_usable_when_another_region_is_worked_on(growing):
    """The region is how a run was asked for, and says nothing of the outlines."""
    growing.add(2, 3)
    first, second = growing.start(2), growing.start(3)
    growing.finish()
    growing.save_conditions(target="nucleoli")
    assert growing.current() == ({first, second}, second)
    assert growing.waiting() == [(second, {3}), (first, {2})]
    growing.ask("POST", f"runs/{second}/accept")
    assert growing.adopted() == {3} and growing.detected == [2, 3]
    # Other conditions still refuse what was found under these.
    growing.save_conditions(probability=.7, target="nucleoli")
    assert growing.ask("POST", f"runs/{first}/accept", status=409) == {"detail": "analysis_spec_changed"}


def test_what_waits_is_read_whatever_run_it_lies_in(growing):
    """For each image the newest that can still be used: not what is in use already, nor what was found under other conditions."""
    growing.add(2, 3, 4)
    first = growing.start(2, 3, 4)
    growing.finish()
    growing.ask("POST", f"runs/{first}/accept", {"field_ids": [growing.fields[3]]})
    assert growing.waiting() == [(first, {2, 4})]
    # A later image is found and used: the run that the screen opens with is in use, and the others wait as before.
    growing.add(5)
    later = growing.start(5)
    growing.finish()
    growing.ask("POST", f"runs/{later}/accept")
    assert growing.current()[1] == later and growing.waiting() == [(first, {2, 4})]
    # Tried once more, one is read from the newer run alone.
    again = growing.start(4)
    growing.finish()
    assert growing.waiting() == [(again, {4}), (first, {2})]
    # Another stain takes its own result away and no other one.
    growing.name(4, dapi="Hoechst")
    assert growing.waiting() == [(first, {2})]
    growing.name(4)
    growing.save_conditions(probability=.7)
    assert growing.waiting() == []


def test_what_was_found_of_an_image_that_was_corrected_since_is_not_shown_when_the_screen_opens(growing):
    """Of the newest run too: the others of it wait as before, and with none left there is nothing to show."""
    growing.add(2, 3, 4)
    run = growing.start(2, 3, 4)
    growing.finish()

    def newer(width):
        """Outlines of this image that are newer than the run's: a correction, or another window."""
        selection = growing.ask("GET", "selection")
        entry = next(entry for entry in selection["entries"] if entry["field_id"] == growing.fields[width])
        entry.update(revision_id=drawn[width], target_revisions={"nuclei": drawn[width]})
        growing.ask("POST", "selection", selection)

    drawn = {}
    for width in (2, 3, 4):
        drawn[width] = f"corrected-{width}"
        with growing.app.state.store.transaction() as conn:
            conn.execute(revisions.insert().values(id=drawn[width], workspace_id=growing.wid, state="succeeded", reviewed=False, created=1.0, config={
                "field_ids": [growing.fields[width]], "recipe": {"source": "stardist_nuclear", "region_set_id": "nuclei", "defining_channel_id": "c0"}}))

    def shown():
        names = {fid: width for width, fid in growing.fields.items()}
        found = growing.ask("GET", "runs/current")
        return found and {names[step["field_id"]] for step in found["steps"]}

    assert shown() == {2, 3, 4}
    newer(3)
    assert shown() == {2, 4} and growing.waiting() == [(run, {2, 4})]
    newer(2)
    newer(4)
    assert shown() == set() and growing.waiting() == []


def test_nuclei_are_used_without_the_nucleoli_that_were_tried_with_them(growing):
    """These wait on, are used later without a run, and are found again by a later run."""
    growing.add(2)
    fid, store = growing.fields[2], growing.app.state.store
    recipes = {"nuclei": {"source": "stardist_nuclear", "region_set_id": "nuclei", "defining_channel_id": "c0"},
               "nucleoli": {"source": "fiji_nuclear_compartment", "compartment": "nucleoli", "region_set_id": "nucleoli",
                            "nuclear_revision_id": "found-nuclei", "nuclear_channel_id": "c0"}}
    version = growing.save_conditions()
    run = growing.ask("POST", "runs", {"request_id": "run", "spec_version": version, "target": "nuclei", "field_ids": [fid]}, status=202)["id"]
    with store.transaction() as conn:
        for target, recipe in recipes.items():
            conn.execute(revisions.insert().values(id=f"found-{target}", workspace_id=growing.wid, state="succeeded", reviewed=False, created=1.0,
                                                   config={"field_ids": [fid], "recipe": recipe}))
        steps = [{"field_id": fid, "target": target, "state": "succeeded", "revision_id": f"found-{target}", "job_id": None, "error": None, "recipe": recipe}
                 for target, recipe in recipes.items()]
        conn.execute(update(workspace_analysis_runs).where(workspace_analysis_runs.c.id == run).values(state="succeeded", target="nucleoli", steps=steps))

    def row():
        return next(entry for entry in growing.ask("GET", "selection")["entries"] if entry["field_id"] == fid)["target_revisions"]

    def earlier():
        with store.read() as conn:
            now = {"id": "now", "workspace_id": growing.wid, "selection_snapshot": growing.ask("GET", "selection")}
            return [step["revision_id"] for step in _earlier_steps(conn, now)(fid, "nucleoli")]

    assert earlier() == ["found-nucleoli"]
    assert growing.ask("POST", f"runs/{run}/accept", {"target": "cell"}, status=422) == {"detail": "analysis_run_target_mismatch"}
    growing.exclude(2)
    named = {"target": "nuclei", "field_ids": [fid]}
    taken = growing.ask("POST", f"runs/{run}/accept", named)
    assert row() == {"nuclei": "found-nuclei"} and [step["target"] for step in taken["steps"]] == ["nuclei"] and "kept" not in taken
    assert growing.ask("POST", f"runs/{run}/accept", named) == taken
    growing.exclude(2, reason=None)
    assert [step["target"] for step in growing.ask("GET", f"runs/{run}")["steps"]] == ["nucleoli"] and earlier() == ["found-nucleoli"]
    # Of nuclei that are corrected since they say nothing: the screen that opens does not have them, until the nuclei are those again.
    with store.transaction() as conn:
        conn.execute(revisions.insert().values(id="corrected", workspace_id=growing.wid, state="succeeded", reviewed=False, created=2.0,
                                               config={"field_ids": [fid], "recipe": recipes["nuclei"], "reuse_revision": "found-nuclei"}))
    for nuclei, shown in (("corrected", []), ("found-nuclei", ["nucleoli"])):
        selection = growing.ask("GET", "selection")
        next(entry for entry in selection["entries"] if entry["field_id"] == fid).update(revision_id=nuclei, target_revisions={"nuclei": nuclei})
        growing.ask("POST", "selection", selection)
        assert [step["target"] for step in growing.ask("GET", "runs/current")["steps"]] == shown
        assert [step["target"] for one in growing.ask("GET", "runs/waiting") for step in one["steps"]] == shown
    # Nor does it matter that the image was left out when its nuclei were used, by its name.
    assert store.one(workspace_analysis_runs, id=run)["selection_snapshot"]["entries"][0]["exclusion_reason"] == "out of focus"
    used = growing.ask("POST", f"runs/{run}/accept")
    assert row() == {"nuclei": "found-nuclei", "nucleoli": "found-nucleoli"} and "kept" not in used


@pytest.mark.parametrize("before", ["alone", "with the others", "nothing"])
def test_an_image_that_was_left_out_and_taken_back_has_what_was_found_of_it(growing, before):
    """What can be used is what is shown, and the other way round: one rule (changed_fields) says both, whatever was used meanwhile."""
    growing.add(2, 3, 4)
    run = growing.start(2, 3, 4)
    growing.finish()
    growing.exclude(4)
    assert growing.waiting() == [(run, {2, 3, 4})] and len(growing.ask("GET", "runs/current")["steps"]) == 3
    if before == "alone":
        growing.ask("POST", f"runs/{run}/accept", {"field_ids": [growing.fields[2]]})
        assert growing.waiting() == [(run, {3, 4})]
    elif before == "with the others":  # nobody approved its own: they wait
        growing.ask("POST", f"runs/{run}/accept")
        assert growing.adopted() == {2, 3} and growing.waiting() == [(run, {4})]
    growing.exclude(4, reason=None)
    assert 4 in growing.waiting()[0][1] and 4 in {width for width, fid in growing.fields.items() if fid in {
        step["field_id"] for step in growing.ask("GET", "runs/current")["steps"]}}
    growing.ask("POST", f"runs/{run}/accept", {"field_ids": [growing.fields[4]]})
    assert 4 in growing.adopted() and growing.detected == [2, 3, 4]


def test_an_image_is_taken_from_a_run_whatever_became_of_the_others(growing):
    growing.add(2, 3, 4)
    run = growing.start(2, 3, 4)
    growing.finish()
    growing.name(4, dapi="Hoechst")
    assert growing.ask("POST", f"runs/{run}/accept", status=409) == {"detail": "channel_assignments_changed"}
    assert growing.ask("POST", f"runs/{run}/accept", {"field_ids": [growing.fields[4]]}, status=409) == {"detail": "channel_assignments_changed"}
    growing.ask("POST", f"runs/{run}/accept", {"field_ids": [growing.fields[2]]})
    assert growing.adopted() == {2}
    # Run once more for those that are left, the image is not detected again.
    made = len(growing.app.state.store.rows(jobs))
    again = growing.start(3)
    growing.finish()
    assert growing.steps(again) == {3: "reused"} and len(growing.app.state.store.rows(jobs)) == made
    growing.ask("POST", f"runs/{again}/accept")
    assert growing.adopted() == {2, 3}
    assert growing.ask("POST", f"runs/{run}/accept", {"field_ids": ["other"]}, status=422) == {"detail": "analysis_run_unknown_field"}


@pytest.mark.parametrize(("ran", "changed", "earlier", "keeps"), [
    ("nuclei", "cell", True, False), ("nuclei", "cell", False, False), ("nuclei", "nucleoli", True, True), ("nuclei", "nucleoli", False, True),
    ("cell", "nuclei", True, False), ("cell", "nuclei", False, False), ("cell", "cell", False, True)])
def test_only_newer_outlines_of_the_same_family_keep_a_field_from_a_run(growing, ran, changed, earlier, keeps):
    """Cells stand alone; nuclei, nucleoli and nucleoplasm are made from one another."""
    growing.add(2)
    fid, store = growing.fields[2], growing.app.state.store

    def row():
        return next(entry for entry in growing.ask("GET", "selection")["entries"] if entry["field_id"] == fid)

    def draw(target):
        """Another window adopts outlines of this target."""
        recipe = {"nuclei": {"source": "stardist_nuclear", "region_set_id": "nuclei", "defining_channel_id": "c0"},
                  "cell": {"source": "manual", "region_set_id": "cell"},
                  "nucleoli": {"source": "fiji_nuclear_compartment", "compartment": "nucleoli", "region_set_id": "nucleoli",
                               "nuclear_revision_id": row().get("target_revisions", {}).get("nuclei"), "nuclear_channel_id": "c0"}}[target]
        with store.transaction() as conn:
            conn.execute(revisions.insert().values(id=f"drawn-{target}", workspace_id=growing.wid, state="succeeded", reviewed=False, created=1.0,
                                                   config={"field_ids": [fid], "recipe": recipe}))
        selection = growing.ask("GET", "selection")
        next(entry for entry in selection["entries"] if entry["field_id"] == fid)["revision_id"] = f"drawn-{target}"
        growing.ask("POST", "selection", selection)

    if earlier:
        draw("nuclei")
        with store.transaction() as conn:
            conn.execute(update(revisions).where(revisions.c.id == "drawn-nuclei").values(id="earlier-nuclei"))
            selections = store.one(workspace_selections, workspace_id=growing.wid)["entries"]
            conn.execute(update(workspace_selections).values(entries=json.loads(json.dumps(selections).replace("drawn-nuclei", "earlier-nuclei"))))
    # A run whose results are there, as it began: before the other window.
    with store.transaction() as conn:
        found = {"nuclei": {"source": "stardist_nuclear", "region_set_id": "nuclei", "defining_channel_id": "c0"},
                 # Found by Cellpose while the earlier nuclei were adopted.
                 "cell": {"source": "cellpose_cell", "region_set_id": "cell", "nuclear_revision_id": "earlier-nuclei", "nuclear_channel_id": "c0"}}[ran]
        conn.execute(revisions.insert().values(id="found", workspace_id=growing.wid, state="succeeded", reviewed=False, created=1.0, config={"field_ids": [fid], "recipe": found}))
    version = growing.save_conditions()
    run = growing.ask("POST", "runs", {"request_id": "run", "spec_version": version, "target": "nuclei", "field_ids": [fid]}, status=202)["id"]
    with store.transaction() as conn:
        steps = [{"field_id": fid, "target": ran, "state": "succeeded", "revision_id": "found", "job_id": None, "error": None}]
        conn.execute(update(workspace_analysis_runs).where(workspace_analysis_runs.c.id == run).values(state="succeeded", target=ran, steps=steps))
    if changed == "nucleoli" and not earlier:
        draw("nuclei")
    draw(changed)
    before = row()["target_revisions"]
    accepted = growing.ask("POST", f"runs/{run}/accept")
    assert accepted.get("kept") == ([fid] if keeps else None)
    assert row()["target_revisions"] == (before if keeps else {**before, ran: "found"})


def test_a_run_of_which_every_image_was_left_out_is_not_used_without_a_name(growing):
    growing.add(3)
    run = growing.start(3)
    growing.finish()
    growing.exclude(3)
    assert growing.ask("POST", f"runs/{run}/accept", status=409) == {"detail": "workspace_selection_changed"}
    assert growing.adopted() == set() and growing.ask("GET", f"runs/{run}")["state"] == "succeeded"


@pytest.mark.parametrize("named", [False, True])
def test_an_image_that_was_left_out_does_not_make_the_outlines_of_the_others_unusable(growing, named):
    """Its own are not used with them, whether the request names the others or no image: they wait for a person who sees them. A comparison
    is made of all its images, and refuses it (same_sources)."""
    growing.add(3, 4)
    run = growing.start(3, 4)
    growing.finish()
    growing.exclude(4)
    used = growing.ask("POST", f"runs/{run}/accept", {"field_ids": [growing.fields[3]]} if named else None)
    assert used["state"] == "adopted" and [step["field_id"] for step in used["steps"]] == [growing.fields[3]]
    rows = {row["field_id"]: row for row in growing.ask("GET", "selection")["entries"]}
    assert [bool(rows[growing.fields[width]]["revision_id"]) for width in (3, 4)] == [True, False]
    assert [rows[growing.fields[width]]["exclusion_reason"] for width in (3, 4)] == [None, "out of focus"]
    # Only the image that is out is left: asked for again without a name, as after a lost answer, it is what was used; by its name it is used.
    assert growing.ask("POST", f"runs/{run}/accept") == used and growing.adopted() == {3}
    assert growing.ask("POST", f"runs/{run}/accept", {"target": "nuclei"}) == used
    assert growing.ask("POST", f"runs/{run}/accept", {"field_ids": [growing.fields[4]]})["state"] == "adopted" and growing.adopted() == {3, 4}


@pytest.mark.parametrize("state", ["failed", "succeeded"])
def test_an_image_that_failed_holds_up_the_others_only_until_it_is_left_out(growing, state):
    from cytellect_api.db import workspace_analysis_runs
    from sqlalchemy import select, update
    growing.add(3, 4)
    run = growing.start(3, 4)
    growing.finish()
    with growing.app.state.store.transaction() as conn:
        runs = workspace_analysis_runs
        steps = conn.execute(select(runs.c.steps).where(runs.c.id == run)).scalar_one()
        steps = [{**step, **({"state": "failed"} if state == "failed" else {"background_pending": True})} if step["field_id"] == growing.fields[4] else step for step in steps]
        conn.execute(update(runs).where(runs.c.id == run).values(state=state, steps=steps))
    growing.ask("POST", f"runs/{run}/accept", status=409)
    growing.exclude(4)
    growing.ask("POST", f"runs/{run}/accept")
    rows = {row["field_id"]: row for row in growing.ask("GET", "selection")["entries"]}
    assert [bool(rows[growing.fields[width]]["revision_id"]) for width in (3, 4)] == [True, False]


def test_claimed_step_reads_running_with_its_start_and_records_its_finish(tmp_path):
    """#317 A3: the run shows the step a worker is executing, not the first queued one."""
    import time

    from cytellect_api.db import attempts
    from cytellect_api.storage import read_json
    from cytellect_worker.regions import run_region_analysis

    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run_id = client.post(path, headers=HEADERS, json=body).json()["id"]
    store = app.state.store
    assert advance_workspace_runs(store, settings)
    assert client.get(f"{path}/{run_id}").json()["steps"][0]["state"] == "queued"
    claimed = store.claim()
    started = time.time()
    with store.transaction() as conn:
        conn.execute(attempts.insert().values(id=claimed["lease"], workspace_id=wid, job_id=claimed["id"],
                                              created=started))
    running = client.get(f"{path}/{run_id}").json()
    assert running["steps"][0]["state"] == "running"
    assert running["steps"][0]["started"] == started
    assert client.get(path).json()[0]["steps"][0]["state"] == "running"
    output = store.safe_path("results", claimed["id"])
    run_region_analysis(store, settings, claimed, output)
    assert store.finish(claimed, store.relative_path(output))
    assert read_json(output / "measurements.json")["field_tables"][fid]
    assert advance_workspace_runs(store, settings)
    done = client.get(f"{path}/{run_id}").json()["steps"][0]
    assert done["state"] == "succeeded"
    assert done["started"] == started and done["finished"] >= started


def test_region_result_is_the_report_masks_and_settings_in_one_request(tmp_path):
    """#317 A4: one request per finished step returns what the three separate reads return."""
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run_id = client.post(path, headers=HEADERS, json=body).json()["id"]
    complete(app, settings)
    step = client.get(f"{path}/{run_id}").json()["steps"][0]
    rid = step["revision_id"]
    combined = client.get(f"/v1/revisions/{rid}/region-result", params={"field_id": fid})
    assert combined.status_code == 200, combined.text
    value = combined.json()
    assert value["report"] == client.get(f"/v1/revisions/{rid}/region-measurements").json()
    assert value["masks"] == client.get(f"/v1/revisions/{rid}/region-masks", params={"field_id": fid}).json()
    config = client.get(f"/v1/revisions/{rid}").json()["config"]
    assert value["config"] == {"recipe": config["recipe"], "measurement": config.get("measurement"),
                               "backgrounds": config.get("backgrounds", {}),
                               "confirmed_channel_ids": config.get("confirmed_channel_ids", [])}
    assert client.get(f"/v1/revisions/{rid}/region-result", params={"field_id": "other"}).status_code == 404
    # A field without outlines, as one that failed, has its report and no contours.
    result = app.state.store.one(revisions, id=rid)["result_dir"]
    app.state.store.safe_path(result, fid, "labels.npy").unlink()
    without = client.get(f"/v1/revisions/{rid}/region-result", params={"field_id": fid})
    assert without.json() == {**value, "masks": None}


def test_queued_run_steps_are_bounded_and_the_rest_wait_in_field_order(tmp_path, monkeypatch):
    """#317 A1 (合成の 12×12 画像): run steps skip the cap of direct requests, so the coordinator bounds them per
    workspace; a step over the bound stays pending and is queued when an earlier one finishes."""
    from sqlalchemy import update

    monkeypatch.setattr(workspace_runs, "RUN_STEPS_PER_WORKSPACE", 2)
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    others = [make_field(client, wid, labels=False).json()["id"] for _ in range(2)]
    run_id = client.post(path, headers=HEADERS, json={**body, "field_ids": [fid, *others]}).json()["id"]
    store = app.state.store
    assert advance_workspace_runs(store, settings)
    steps = client.get(f"{path}/{run_id}").json()["steps"]
    assert [step["state"] for step in steps] == ["queued", "queued", "pending"]
    assert len(store.rows(jobs, workspace_id=wid)) == 2
    advance_workspace_runs(store, settings)
    assert len(store.rows(jobs, workspace_id=wid)) == 2
    with store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.id == steps[0]["job_id"]).values(state="failed", error="x"))
    assert advance_workspace_runs(store, settings)
    assert [step["state"] for step in client.get(f"{path}/{run_id}").json()["steps"]] == ["failed", "queued", "queued"]


def test_run_steps_do_not_hold_back_the_researchers_own_requests(tmp_path):
    """#317 A1: while a run's steps wait or run, a direct request (an analysis, a statistic, a figure) is still
    accepted; ten direct jobs refuse the next one (`queue_full`). The run bounds its own steps (above)."""
    from cytellect_api.db import DIRECT_JOBS_WAITING, direct_jobs_waiting
    from cytellect_api.region_enqueue import enqueue_region_job
    from fastapi import HTTPException

    _client, app, settings, wid, _fid, _path, _body = setup(tmp_path)
    with app.state.store.transaction() as conn:
        for index in range(12):
            conn.execute(jobs.insert().values(
                id=f"step-{index}", workspace_id=wid, revision_id="r", kind="analysis",
                state="queued" if index % 2 else "running", created=float(index), attempts=0,
                payload={"run_step": {"run": "run", "created": 0.0, "field": index, "step": 0}}))
        assert direct_jobs_waiting(conn) == 0
        for _ in range(DIRECT_JOBS_WAITING):
            enqueue_region_job(conn, settings, wid, "r")
        assert direct_jobs_waiting(conn) == DIRECT_JOBS_WAITING
        with pytest.raises(HTTPException) as refused:
            enqueue_region_job(conn, settings, wid, "r")
        assert refused.value.detail == "queue_full"
        # A run's step is never refused by the cap of direct requests.
        enqueue_region_job(conn, settings, wid, "r", run_step={"run": "run", "created": 0.0, "field": 12, "step": 0})


def test_nuclei_detected_on_a_proposed_stain_are_measured_again_once_it_is_saved(tmp_path, monkeypatch):
    """IN-05: right after registration the nuclei are detected on the stain proposed from the file's record. The candidates
    cannot be adopted while no stain is saved; saving it detects nothing again: the same outlines are measured under it.
    The file's pixel size counts from the start, and another one changes the areas in µm² without a new measurement."""
    import io

    import numpy as np
    import tifffile
    from cytellect_api.db import revisions
    from cytellect_api.storage import read_json
    from test_region_ome import upload

    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "early"}).json()["id"]
    stream = io.BytesIO()
    tifffile.imwrite(stream, np.arange(2 * 12 * 16, dtype=np.uint16).reshape(2, 12, 16), ome=True, photometric="minisblack",
                     metadata={"axes": "CYX", "Channel": {"Name": ["DAPI", "NPM1"]}, "PhysicalSizeX": 0.5,
                               "PhysicalSizeXUnit": "µm", "PhysicalSizeY": 0.5, "PhysicalSizeYUnit": "µm"})
    field = upload(client, wid, stream.getvalue()).json()
    fid = field["id"]
    dapi, npm1 = [channel["channel_id"] for channel in field["image_info"]["channels"]]
    labels = np.zeros((12, 16), np.uint32)
    labels[2:6, 2:6] = 1
    detected = []

    def detect(*args, **kwargs):
        detected.append(1)
        return labels, {"engine": "synthetic-test"}

    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", detect)
    spec = {"channel_assignment_version": 0, "target": "nuclei", "settings": {"nuclearMaxSide": 128}}
    saved = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": 0, "spec": spec})
    assert saved.status_code == 200, saved.text
    path = f"/v1/workspaces/{wid}/runs"
    body = {"request_id": "early", "spec_version": 1, "target": "nuclei", "field_ids": [fid], "purpose": "preview",
            "nuclear_channels": {fid: dapi}}
    # Only a preview of nuclei may use a proposed stain, on a channel the field has.
    assert client.post(path, headers=HEADERS, json={**body, "purpose": "measurement"}).status_code == 422
    assert client.post(path, headers=HEADERS, json={**body, "nuclear_channels": {fid: "missing"}}).status_code == 422
    early = client.post(path, headers=HEADERS, json=body)
    assert early.status_code == 202, early.text
    complete(app, settings)
    first = client.get(f"{path}/{early.json()['id']}").json()
    assert first["state"] == "succeeded", first
    refused = client.post(f"{path}/{first['id']}/accept", headers=HEADERS)
    assert refused.status_code == 409 and refused.json()["detail"] == "analysis_run_nuclear_stain_unconfirmed"

    assert client.put(f"/v1/workspaces/{wid}/channel-assignments", headers=HEADERS, json={"version": 0, "assignments": [
        {"channel_id": dapi, "stain": "DAPI", "role": "nuclear"},
        {"channel_id": npm1, "stain": "NPM1", "role": "measure"}]}).status_code == 200
    spec["channel_assignment_version"] = 1
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": 1, "spec": spec}).status_code == 200
    again = client.post(path, headers=HEADERS, json={"request_id": "confirmed", "spec_version": 2, "target": "nuclei",
                                                     "field_ids": [fid], "purpose": "preview"}).json()
    complete(app, settings)
    second = client.get(f"{path}/{again['id']}").json()
    assert second["state"] == "succeeded", second
    assert len(detected) == 1

    def report(run):
        return read_json(app.state.store.safe_path(
            app.state.store.one(revisions, id=run["steps"][0]["revision_id"])["result_dir"], "measurements.json"))

    before, after = report(first), report(second)
    assert after["field_masks"][fid]["mask_sha256"] == before["field_masks"][fid]["mask_sha256"]
    old, new = before["field_tables"][fid]["rows"], after["field_tables"][fid]["rows"]
    assert [row["mean"] for row in new] == [row["mean"] for row in old]
    assert {row["area_um2"] for row in old} == {row["area_um2"] for row in new} == {16 * 0.25}
    # Another pixel size (M-02, genellect/cytellect#337) leaves the candidates adoptable, and may follow the adoption too.
    other = f"/v1/workspaces/{wid}/region-fields/{fid}/calibration"
    revision = second["steps"][0]["revision_id"]

    def areas():
        report = client.get(f"/v1/revisions/{revision}/region-measurements")
        assert report.status_code == 200, report.text
        return {row["area_um2"] for row in report.json()["field_tables"][fid]["rows"]}

    assert client.put(other, headers=HEADERS, json={"pixel_size_x_um": 1, "pixel_size_y_um": 1}).status_code == 200
    accepted = client.post(f"{path}/{second['id']}/accept", headers=HEADERS)
    assert accepted.status_code == 200, accepted.text
    assert areas() == {16.0}
    assert client.put(other, headers=HEADERS, json={"pixel_size_x_um": 0.5, "pixel_size_y_um": 0.5}).status_code == 200
    assert areas() == {4.0}


def early_detection(tmp_path, monkeypatch):
    """A registered two-stain image whose nuclei a fake detector finds; the calls are counted."""
    import io

    import numpy as np
    import tifffile
    from test_region_ome import upload

    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "early"}).json()["id"]
    stream = io.BytesIO()
    tifffile.imwrite(stream, np.arange(2 * 12 * 16, dtype=np.uint16).reshape(2, 12, 16), ome=True, photometric="minisblack",
                     metadata={"axes": "CYX", "Channel": {"Name": ["DAPI", "NPM1"]}})
    field = upload(client, wid, stream.getvalue()).json()
    labels = np.zeros((12, 16), np.uint32)
    labels[2:6, 2:6] = 1
    detected = []

    def detect(*args, **kwargs):
        detected.append(1)
        return labels, {"engine": "synthetic-test"}

    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", detect)

    def run(name, assignments, version, *, measures=True, **extra):
        spec = {"channel_assignment_version": assignments, "target": "nuclei", "settings": {"nuclearMaxSide": 128}}
        saved = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": version, "spec": spec})
        assert saved.status_code == 200, saved.text
        started = client.post(f"/v1/workspaces/{wid}/runs", headers=HEADERS, json={
            "request_id": name, "spec_version": saved.json()["version"], "target": "nuclei", "field_ids": [field["id"]],
            "purpose": "preview", **extra})
        assert started.status_code == 202, started.text
        if measures:
            complete(app, settings)
        else:
            assert advance_workspace_runs(app.state.store, settings)
            assert app.state.store.claim() is None
        return client.get(f"/v1/workspaces/{wid}/runs/{started.json()['id']}").json()

    return client, wid, field["id"], [value["channel_id"] for value in field["image_info"]["channels"]], detected, run


def assign(client, wid, version, dapi, npm1, role):
    saved = client.put(f"/v1/workspaces/{wid}/channel-assignments", headers=HEADERS, json={"version": version, "assignments": [
        {"channel_id": dapi, "stain": "DAPI", "role": role}, {"channel_id": npm1, "stain": "NPM1", "role": "measure"}]})
    assert saved.status_code == 200, saved.text


def test_nuclei_are_detected_on_the_proposed_stain_when_the_saved_stains_name_no_nuclear_one(tmp_path, monkeypatch):
    """Saving only the stains' names leaves each role at 測定: the proposal still detects, and is still not adoptable."""
    client, wid, fid, (dapi, npm1), detected, run = early_detection(tmp_path, monkeypatch)
    assign(client, wid, 0, dapi, npm1, "measure")
    early = run("early", 1, 0, nuclear_channels={fid: dapi})
    assert early["state"] == "succeeded", early
    refused = client.post(f"/v1/workspaces/{wid}/runs/{early['id']}/accept", headers=HEADERS)
    assert refused.status_code == 409 and refused.json()["detail"] == "analysis_run_nuclear_stain_unconfirmed"
    # Confirmed, the same outlines are measured again and can be adopted.
    assign(client, wid, 1, dapi, npm1, "nuclear")
    again = run("confirmed", 2, 1)
    assert again["state"] == "succeeded", again
    assert len(detected) == 1
    assert client.post(f"/v1/workspaces/{wid}/runs/{again['id']}/accept", headers=HEADERS).status_code == 200


def test_a_changed_pixel_size_neither_detects_again_nor_closes_the_adoption(tmp_path, monkeypatch):
    client, wid, fid, (dapi, npm1), detected, run = early_detection(tmp_path, monkeypatch)
    assign(client, wid, 0, dapi, npm1, "nuclear")
    for version, size in enumerate((None, 0.5, 0.25)):
        if size:
            saved = client.put(f"/v1/workspaces/{wid}/region-fields/{fid}/calibration", headers=HEADERS,
                               json={"pixel_size_x_um": size, "pixel_size_y_um": size})
            assert saved.status_code == 200, saved.text
        # Only the first run measures: another size is applied when the areas are read.
        value = run(f"measurement-{version}", 1, version, measures=not size)
        assert value["state"] == "succeeded", value
    assert len(detected) == 1
    assert client.post(f"/v1/workspaces/{wid}/runs/{value['id']}/accept", headers=HEADERS).status_code == 200


def test_earlier_runs_are_read_as_far_back_as_a_step_asks_and_as_its_field_goes(tmp_path, monkeypatch):
    """Newest first, and each once. A run that found the field otherwise adopted is passed over; one made before
    the field was added ends the search."""
    store, read = Store(tmp_path), []
    monkeypatch.setattr("cytellect_api.workspace_runs._earlier_runs", {})
    monkeypatch.setattr("cytellect_api.workspace_runs.EARLIER_RUNS_KEPT", 5)

    def add(name, rows, state="succeeded"):
        entries = [{"id": fid, "field_id": fid, "revision_id": rid, "exclusion_reason": None} for fid, rid in rows.items()]
        with store.transaction() as conn:
            conn.execute(workspace_analysis_runs.insert().values(
                id=name, workspace_id="w", request_id=name, request_fingerprint="f", spec_version=1, spec_snapshot={},
                selection_snapshot={"version": len(store.rows(workspace_analysis_runs)), "entries": entries}, assignments_snapshot={},
                target="nuclei", state=state, created=float(len(store.rows(workspace_analysis_runs))), updated=0.0,
                steps=[{"field_id": fid, "target": "nuclei", "state": "succeeded", "revision_id": f"{name}-{fid}"} for fid in rows]))

    for name, rows in (("oldest", {"a": None}), ("first", {"a": None, "b": None}), ("adopted", {"a": "x", "b": None}),
                       ("cancelled", {"a": None, "b": None}), ("newest", {"a": None, "b": "y"})):
        add(name, rows, state="cancelled" if name == "cancelled" else "succeeded")
    add("own", {"a": None, "b": None, "c": None}, state="running")
    event.listen(store.engine, "before_cursor_execute", lambda _c, _cursor, statement, parameters, *_: read.append(parameters) if "steps" in statement else None)

    def asked():
        names = [value for parameters in read for value in (parameters.values() if isinstance(parameters, dict) else parameters)]
        read.clear()
        return names

    with store.read() as conn:
        run = store.one(workspace_analysis_runs, id="own")
        assert asked() == ["own"]
        finished = _earlier_steps(conn, run)
        assert next(finished("a", "nuclei"))["revision_id"] == "newest-a" and asked() == ["newest"]
        # Added after all of them, and a region none of them has.
        assert not list(finished("c", "nuclei")) and asked() == []
        assert [step["revision_id"] for step in finished("b", "nuclei")] == ["cancelled-b", "adopted-b", "first-b"]
        assert asked() == ["cancelled", "adopted", "first", "oldest"]
        assert [step["revision_id"] for step in finished("a", "nuclei")] == ["newest-a", "cancelled-a", "first-a", "oldest-a"]
        assert not list(finished("a", "nucleoli")) and asked() == []
        # A search that waits while another one reads on finds what that one read.
        finished = _earlier_steps(conn, run)
        waiting = finished("a", "nuclei")
        assert [next(waiting), *finished("a", "nuclei")][1:] == [*finished("a", "nuclei")] and len(list(waiting)) == 3
        read.clear()
    # The next pass reads none of them again.
    with store.read() as conn:
        assert len(list(_earlier_steps(conn, run)("a", "nuclei"))) == 4 and asked() == []
        # More runs than are kept: a pass still reads each once for all fields, and the newest stay for the next one.
        kept = {"of another workspace": (0.0, {}, {}, {})}
        monkeypatch.setattr("cytellect_api.workspace_runs._earlier_runs", kept)
        monkeypatch.setattr("cytellect_api.workspace_runs.EARLIER_RUNS_KEPT", 2)
        for reads in (["newest", "cancelled", "adopted", "first", "oldest"], ["adopted", "first", "oldest"]):
            finished = _earlier_steps(conn, run)
            assert [len(list(finished(fid, "nuclei"))) for fid in ("a", "b", "a", "c")] == [4, 3, 4, 0]
            assert asked() == reads and list(kept) == ["newest", "cancelled"]


def test_what_a_field_was_found_with_holds_every_adopted_result_and_not_the_exclusion():
    plain = {"revision_id": "r", "target_revisions": {"nuclei": "n", "cell": "c"}, "exclusion_reason": None}
    assert adoption(plain) == adoption({"target_revisions": {"cell": "c", "nuclei": "n"}, "revision_id": "r"})
    assert len({adoption(row) for row in (plain, {**plain, "revision_id": "s"}, {**plain, "target_revisions": {"nuclei": "n"}},
                                          {**plain, "target_revisions": {"nuclei": "m", "cell": "c"}})}) == 4
    # Left out and taken back, it is not detected again.
    assert adoption({**plain, "exclusion_reason": "blurred"}) == adoption(plain)


def test_the_entries_of_many_fields_are_those_of_each():
    entries, others = [[{"channel_id": name, "stain": name, "role": "measure"}] for name in ("dapi", "npm1")]
    groups = [{"id": "1", "field_ids": ["a", "b"], "assignments": others}, {"id": "2", "field_ids": ["b", "c"], "assignments": entries}]
    for snapshot in ({"version": 3, "assignments": entries, "global_field_ids": ["d"], "groups": groups}, {"version": 1, "assignments": entries},
                     {"version": 0, "assignments": [], "global_field_ids": [], "groups": []}):
        assert [entries_of(snapshot)(fid) for fid in "abcde"] == [effective_assignments(snapshot, fid)["assignments"] for fid in "abcde"]


class Growing:
    """An analysis to which images are added as the screen adds them: the image, its row, its stains, each saved by itself. A
    fake detector finds one nucleus as wide as the image is bright, and notes which images it was given."""

    def __init__(self, folder, monkeypatch):
        self.client, self.app, self.settings = authenticated(folder)
        self.wid = self.client.post("/v1/workspaces", headers=HEADERS, json={"title": "growing"}).json()["id"]
        self.detected, self.fields = [], {}

        def detect(image, *args, **kwargs):
            labels, width = np.zeros(image.shape, np.uint32), int(image[0, 0])
            labels[2:6, 2:2 + width] = 1
            self.detected.append(width)
            return labels, {"engine": "synthetic-test"}

        monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", detect)

    def ask(self, method, path, body=None, status=200):
        response = self.client.request(method, f"/v1/workspaces/{self.wid}/{path}", headers=HEADERS, json=body)
        assert response.status_code == status, response.text
        return response.json()

    def add(self, *widths):
        """Images named by the width of their nucleus."""
        for width in widths:
            stream = io.BytesIO()
            tifffile.imwrite(stream, np.full((2, 12, 16), width, np.uint16), ome=True, photometric="minisblack",
                             metadata={"axes": "CYX", "Channel": {"Name": ["DAPI", "NPM1"]}})
            added = upload(self.client, self.wid, stream.getvalue(), key=f"10000000-0000-0000-0000-{width:012d}")
            assert added.status_code == 201, added.text
            self.fields[width] = added.json()["id"]
            self.ask("POST", "selection", self.ask("GET", "selection"))
            self.name(width)

    def name(self, width, dapi="DAPI", nuclei=0, **how):
        """Saves the stains of one image. None: no colour is said to show the nuclei. ``nuclei``: which one does."""
        channels = {row["id"]: row for row in self.ask("GET", "region-fields")}[self.fields[width]]["image_info"]["channels"]
        entries = [{"channel_id": channel["channel_id"], "stain": stain, "role": role}
                   for channel, stain, role in zip(channels, (dapi or "DAPI", "NPM1"), [("nuclear" if dapi and place == nuclei else "measure") for place in (0, 1)], strict=True)]
        self.ask("PUT", "channel-assignments", {"version": self.ask("GET", "channel-assignments")["version"],
                                                "field_ids": [self.fields[width]], "assignments": entries, **how})

    def exclude(self, width, reason="out of focus"):
        selection = self.ask("GET", "selection")
        for entry in selection["entries"]:
            if entry["field_id"] == self.fields[width]:
                entry["exclusion_reason"] = reason
        self.ask("POST", "selection", selection)

    def save_conditions(self, probability=.5, target="nuclei"):
        spec = {"channel_assignment_version": self.ask("GET", "channel-assignments")["version"], "target": target,
                "settings": {"nuclearMaxSide": 128, "nuclearProbability": probability}}
        return self.ask("PUT", "analysis-spec", {"version": self.ask("GET", "analysis-spec")["version"], "spec": spec})["version"]

    def start(self, *widths, **conditions):
        version = self.save_conditions(**conditions)
        return self.ask("POST", "runs", {"request_id": f"run-{version}", "spec_version": version, "target": "nuclei",
                                         "field_ids": [self.fields[width] for width in widths]}, status=202)["id"]

    def finish(self):
        store, moved = self.app.state.store, True
        while moved:
            while store.rows(jobs, workspace_id=self.wid, state="queued"):
                finish_analysis(self.app, self.settings)
            moved = advance_workspace_runs(store, self.settings)

    def steps(self, run):
        """The state of each image's step, and the reason of one that failed."""
        names = {fid: width for width, fid in self.fields.items()}
        return {names[step["field_id"]]: step["error"] or step["state"] for step in self.ask("GET", f"runs/{run}")["steps"]}

    def current(self):
        """The runs that the list calls current, and the one the screen reads after it is opened."""
        found = self.ask("GET", "runs/current")
        return {run["id"] for run in self.ask("GET", "runs") if run["spec_current"]}, found and found["id"]

    def waiting(self):
        """What was found and is not in use, by run, as the screen reads it when it is opened."""
        names = {fid: width for width, fid in self.fields.items()}
        found = self.ask("GET", "runs/waiting")
        assert all(step["result"] and not step["result"].get("failure") for run in found for step in run["steps"])
        return [(run["id"], {names[step["field_id"]] for step in run["steps"]}) for run in found]

    def adopted(self):
        names = {fid: width for width, fid in self.fields.items()}
        return {names[entry["field_id"]] for entry in self.ask("GET", "selection")["entries"] if entry["revision_id"]}

    def values(self):
        """What is measured of each image under its adopted result."""
        reads = {entry["field_id"]: entry["revision_id"] for entry in self.ask("GET", "selection")["entries"]}
        found = {}
        for width, fid in self.fields.items():
            answer = self.client.get(f"/v1/revisions/{reads[fid]}/region-result", params={"field_id": fid}).json()
            rows = answer["report"]["field_tables"][fid]["rows"]
            found[width] = [{key: row[key] for key in ("region_id", "area_px", "mean", "median", "integrated")} for row in rows], answer["masks"]["regions"]
        return found


@pytest.fixture
def growing(tmp_path, monkeypatch):
    return Growing(tmp_path, monkeypatch)


def test_an_image_that_arrives_leaves_the_candidates_of_the_others_adoptable(growing):
    """Its row and its stains are saved while they wait, and the conditions once more for a run of its own."""
    growing.add(2, 3)
    first = growing.start(2, 3)
    growing.finish()
    growing.add(4)
    assert growing.current() == ({first}, first)
    second = growing.start(4)
    growing.finish()
    assert growing.current() == ({first, second}, second)
    growing.ask("POST", f"runs/{first}/accept")
    assert growing.adopted() == {2, 3}
    # The adoption of the others changes nothing for the new image either.
    growing.ask("POST", f"runs/{second}/accept")
    assert growing.adopted() == {2, 3, 4} and growing.detected == [2, 3, 4]


ADD, RUN, BEGIN, CANCEL, ADOPT, NAME = "add", "run", "begin", "cancel", "adopt", "name"


@pytest.mark.parametrize(("history", "shown"), [
    pytest.param([(ADD, 2), (RUN, 2)], 1, id="tried on one image"),
    pytest.param([(ADD, 2, 3), (RUN, 2), (RUN, 2, 3), (ADOPT, 2)], 2, id="then all are run and adopted"),
    # An older trial must not take the place of what was adopted, whatever was tried or renamed after it.
    pytest.param([(ADD, 2, 3), (RUN, 2), (RUN, 2, 3), (ADOPT, 2), (NAME, 3, "Hoechst")], None, id="a stain is corrected"),
    pytest.param([(ADD, 2, 3), (RUN, 2), (RUN, 2, 3), (ADOPT, 2), (NAME, 3, "Hoechst"), (RUN, 3)], 3, id="and its image is run again"),
    pytest.param([(ADD, 2, 3), (RUN, 2), (RUN, 2, 3), (ADOPT, 2), (RUN, 3), (NAME, 3, "Hoechst")], None, id="a stain is corrected after a trial"),
    pytest.param([(ADD, 2, 3), (RUN, 2), (RUN, 2, 3), (ADOPT, 2), (NAME, 3, "Hoechst"), (RUN, 3), (NAME, 3, "DAPI")], None, id="a stain is set back"),
    pytest.param([(ADD, 2, 3, 4), (RUN, 2, 3), (RUN, 3, 4), (ADOPT, 2), (NAME, 4, "Hoechst")], None, id="one image was adopted from a newer run"),
    # Candidates that wait stay, whatever became of a newer run of their images.
    pytest.param([(ADD, 2, 3), (RUN, 2, 3), (ADD, 4), (BEGIN, 2, 3, 4), (CANCEL, 2), (NAME, 4, "Hoechst")], 1, id="the newer run was cancelled"),
    pytest.param([(ADD, 2, 3), (RUN, 2, 3), (ADD, 4), (BEGIN, 2, 3, 4), (NAME, 4, "Hoechst")], 1, id="the newer run goes on"),
    pytest.param([(ADD, 2, 3), (RUN, 2, 3), (ADD, 4), (NAME, 4, None), (RUN, 2, 3, 4), (NAME, 4, "DAPI")], 1, id="the newer run failed"),
    pytest.param([(ADD, 2, 3, 4), (RUN, 2, 3), (RUN, 3, 4), (NAME, 4, "Hoechst")], 1, id="the newer run shares one image"),
    # What was stopped or failed can never be adopted: it does not stand in front of what still can, nor alone.
    pytest.param([(ADD, 2, 3), (BEGIN, 2, 3), (CANCEL, 1), (ADD, 4), (RUN, 2, 3, 4), (NAME, 4, "Hoechst")], None, id="the older run was stopped"),
    pytest.param([(ADD, 2), (RUN, 2), (ADD, 3), (NAME, 3, None), (RUN, 2, 3), (ADD, 4), (RUN, 2, 4), (NAME, 4, "Hoechst")], 1, id="the run between them failed"),
    pytest.param([(ADD, 2, 3), (RUN, 2), (RUN, 3), (NAME, 3, "Hoechst")], 1, id="the newer run is of another image"),
    pytest.param([(ADD, 2, 3), (RUN, 2), (ADOPT, 1), (RUN, 3), (NAME, 3, "Hoechst")], 1, id="the newer run is of another image than what was adopted"),
    pytest.param([(ADD, 2, 3), (RUN, 2, 3), (NAME, 3, "Hoechst"), (RUN, 3), (NAME, 3, "DAPI")], 1, id="the newer run tried another name"),
])
def test_the_run_that_the_screen_opens_with(growing, history, shown):
    """The runs are counted from 1; None: no results wait, and the screen shows what was adopted. Those that wait can be adopted."""
    runs = []
    for act, *values in history:
        if act in (RUN, BEGIN):
            runs.append(growing.start(*values))
            if act == RUN:
                growing.finish()
            else:
                advance_workspace_runs(growing.app.state.store, growing.settings)
        elif act in (CANCEL, ADOPT):
            growing.ask("POST", f"runs/{runs[values[0] - 1]}/{'cancel' if act == CANCEL else 'accept'}")
        else:
            getattr(growing, act)(*values)
    current = growing.current()[1]
    assert current == (runs[shown - 1] if shown else None)
    if shown and (ADOPT, shown) not in history:
        growing.ask("POST", f"runs/{current}/accept")


def test_a_run_goes_on_while_an_image_arrives(growing, monkeypatch):
    monkeypatch.setattr("cytellect_api.workspace_runs.RUN_STEPS_PER_WORKSPACE", 1)
    growing.add(2, 3)
    run = growing.start(2, 3)
    assert advance_workspace_runs(growing.app.state.store, growing.settings)
    assert growing.steps(run) == {2: "queued", 3: "pending"}
    growing.add(4)
    growing.finish()
    assert growing.steps(run) == {2: "succeeded", 3: "succeeded"}
    growing.ask("POST", f"runs/{run}/accept")
    assert growing.adopted() == {2, 3}


def test_an_analysis_that_grows_detects_each_image_once(growing, tmp_path, monkeypatch):
    """Each run asks for all images there are; the finished ones are taken over, adopted or not. The values are those of one
    run of all images."""
    growing.add(2, 3)
    growing.start(2, 3)
    growing.finish()
    growing.add(4)
    all_there = growing.start(2, 3, 4)
    growing.finish()
    assert growing.steps(all_there) == {2: "reused", 3: "reused", 4: "succeeded"}
    growing.ask("POST", f"runs/{all_there}/accept")
    growing.add(5, 6)
    last = growing.start(2, 3, 4, 5, 6)
    growing.finish()
    assert growing.steps(last) == {2: "reused", 3: "reused", 4: "reused", 5: "succeeded", 6: "succeeded"}
    growing.ask("POST", f"runs/{last}/accept")
    assert growing.detected == [2, 3, 4, 5, 6]
    at_once = Growing(tmp_path / "at once", monkeypatch)
    at_once.add(2, 3, 4, 5, 6)
    run = at_once.start(2, 3, 4, 5, 6)
    at_once.finish()
    at_once.ask("POST", f"runs/{run}/accept")
    assert growing.values() == at_once.values()
    assert [rows[0]["area_px"] for rows, _ in growing.values().values()] == [8, 12, 16, 20, 24]


def test_changed_stains_of_an_image_of_the_run_refuse_its_candidates(growing, monkeypatch):
    growing.add(2, 3)
    run = growing.start(2, 3)
    growing.finish()
    growing.name(3, dapi="Hoechst")
    assert growing.current() == (set(), None)
    assert growing.ask("POST", f"runs/{run}/accept", status=409) == {"detail": "channel_assignments_changed"}
    assert growing.adopted() == set()
    # A run of both takes over the image that is as it was, and measures the other one's outlines again under its new name.
    again = growing.start(2, 3)
    growing.finish()
    assert growing.steps(again) == {2: "reused", 3: "succeeded"} and growing.detected == [2, 3]
    growing.ask("POST", f"runs/{again}/accept")
    # Changed while it waits its turn: this image alone is not analysed, and the run cannot be adopted.
    monkeypatch.setattr("cytellect_api.workspace_runs.RUN_STEPS_PER_WORKSPACE", 1)
    growing.add(4, 5)
    waiting = growing.start(4, 5)
    assert advance_workspace_runs(growing.app.state.store, growing.settings)
    growing.name(5, dapi="Hoechst")
    growing.finish()
    assert growing.steps(waiting) == {4: "succeeded", 5: "channel_assignments_changed"}
    assert growing.ask("POST", f"runs/{waiting}/accept", status=409) == {"detail": "analysis_run_not_complete"}


def test_an_image_that_a_run_does_not_have_changes_nothing_for_it(growing):
    growing.add(2, 3, 4)
    run = growing.start(2, 3)
    growing.finish()
    growing.exclude(4)
    growing.ask("POST", f"runs/{run}/accept")
    assert growing.adopted() == {2, 3}
    # Conditions that changed since still refuse the candidates of every image.
    growing.add(5)
    other = growing.start(5)
    growing.finish()
    growing.save_conditions(probability=.7)
    assert growing.ask("POST", f"runs/{other}/accept", status=409) == {"detail": "analysis_spec_changed"}
    assert growing.current() == (set(), None)


@pytest.mark.parametrize("over", [False, True])
def test_outlines_corrected_by_hand_survive_when_a_person_confirms_the_guessed_colour(growing, over):
    """Who said which colour shows the nuclei changes no outline: nothing is detected again. ``over``: another one was picked first, and then this."""
    growing.add(6)
    growing.name(6, decided="image")
    run = growing.start(6)
    growing.finish()
    growing.ask("POST", f"runs/{run}/accept")
    fid = growing.fields[6]

    def adopted():
        entry, = growing.ask("GET", "selection")["entries"]
        found = growing.client.get(f"/v1/revisions/{entry['revision_id']}/region-result", params={"field_id": fid}).json()
        return entry["revision_id"], found["masks"]

    first, masks = adopted()
    config = growing.app.state.store.one(revisions, id=first)["config"]
    assert (config["recipe"]["nuclear_role_source"], config["nuclear_roles"]) == ("user_selected_role", {fid: "image"})
    assert role_evidence(config["recipe"]["nuclear_role_source"], config) == "automatic_role"
    corrected = growing.client.post(f"/v1/revisions/{first}/region-corrections", headers=HEADERS, json={
        "field_id": fid, "region_set_id": "nuclei", "operation": "replace", "ids": [1], "polygon": [[3, 3], [6, 3], [6, 5], [3, 5]], "reason": None,
        "expected_mask_revision_id": masks["metadata"]["mask_revision_id"], "selection_version": growing.ask("GET", "selection")["version"],
        "channel_assignment_version": growing.ask("GET", "channel-assignments")["version"]})
    assert corrected.status_code == 200, corrected.text
    by_hand, masks = adopted()
    assert by_hand != first
    if over:
        growing.name(6, nuclei=1)
    growing.name(6)
    run = growing.start(6)
    growing.finish()
    assert growing.steps(run) == {6: "reused"}, growing.steps(run)
    growing.ask("POST", f"runs/{run}/accept")
    assert growing.detected == [6] and adopted()[1] == masks


def test_a_colour_that_was_called_otherwise_since_is_still_detected(growing):
    """DAPI by the name of the file, measured and adopted, then called by another name with the role kept: the file does not record it any more."""
    growing.add(6)
    growing.name(6, decided="name")
    run = growing.start(6)
    growing.finish()
    growing.ask("POST", f"runs/{run}/accept")

    def recipe():
        entry, = growing.ask("GET", "selection")["entries"]
        config = growing.app.state.store.one(revisions, id=entry["revision_id"])["config"]
        return config["recipe"]["nuclear_role_source"], config.get("nuclear_roles")

    assert recipe() == ("recorded_stain", {growing.fields[6]: "name"})
    growing.name(6, dapi="NucBlue")
    run = growing.start(6, probability=.4)
    growing.finish()
    assert growing.steps(run) == {6: "succeeded"} and growing.detected == [6, 6]
    growing.ask("POST", f"runs/{run}/accept")
    assert recipe() == ("user_selected_role", None)


@pytest.mark.parametrize("way", ["nuclear-size/1.1.0", "nuclear-size/1.2.0"])
def test_an_analysis_keeps_the_way_in_which_its_nuclei_were_sized(tmp_path, monkeypatch, way):
    """Requirement A18: what one figure compares was found in one way, without a question. Images added to an analysis
    are detected as those it holds, in every run, repeat and new detection; a new analysis uses the present way."""
    from dataclasses import replace

    import numpy as np
    from test_region_api import tiff_bytes

    client, app, settings = authenticated(tmp_path)
    earlier = replace(settings, nuclear_scale=way)  # what the analysis was begun with
    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei",
                        lambda image, *args, **kwargs: (np.zeros(image.shape, np.uint32), {"engine": "synthetic-test"}))

    def analysis(title, count):
        wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": title}).json()["id"]
        added = [client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
                             data={"specification": json.dumps({"version": "1.1.0", "channels": [
                                 {"channel_id": "dna", "label": "DAPI", "stain": "DAPI", "identity_source": "filename"}]})},
                             files={"ch0": ("fixture.tif", tiff_bytes(np.arange(number, number + 144, dtype=np.uint16).reshape(12, 12)),
                                            "image/tiff")}).json()["id"] for number in range(count)]
        assert client.put(f"/v1/workspaces/{wid}/channel-assignments", headers=HEADERS, json={"version": 0, "assignments": [
            {"channel_id": "dna", "stain": "DAPI", "role": "nuclear"}]}).status_code == 200
        return wid, added

    def run(wid, added, name, version, with_settings, *, finish=True, **chosen):
        spec = {"channel_assignment_version": 1, "target": "nuclei", "settings": chosen}
        saved = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": version, "spec": spec}).json()
        started = client.post(f"/v1/workspaces/{wid}/runs", headers=HEADERS, json={
            "request_id": name, "spec_version": saved["version"], "target": "nuclei", "field_ids": added}).json()
        assert started["state"] == "queued", started
        assert advance_workspace_runs(app.state.store, with_settings)
        while finish and app.state.store.rows(jobs, workspace_id=wid, state="queued"):
            finish_analysis(app, with_settings)
            advance_workspace_runs(app.state.store, with_settings)
        view = client.get(f"/v1/workspaces/{wid}/runs/{started['id']}").json()
        return view, [step["recipe"]["detection_scale"] for step in view["steps"]]

    wid, (first, second, third) = analysis("begun before", 3)
    begun, ways = run(wid, [first], "first", 0, earlier)
    assert begun["state"] == "succeeded" and ways == [way]
    # After the update of the server: an image added later, before and after the first nuclei are adopted.
    assert run(wid, [second], "second", 1, settings)[1] == [way]
    assert client.post(f"/v1/workspaces/{wid}/runs/{begun['id']}/accept", headers=HEADERS).status_code == 200
    # A new detection of all of them with another threshold, and a repeat.
    assert run(wid, [first, second, third], "again", 2, settings, nuclearProbability=0.7)[1] == [way] * 3
    assert run(wid, [third], "repeat", 3, settings, nuclearProbability=0.7)[1] == [way]
    # Where several ways were used all the same (a request that names one), images follow that of most fields.
    other = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json={
        "field_ids": [third], "measurement": {"version": "1.1.0", "mode": "raw_intensity"}, "backgrounds": {},
        "recipe": {"version": "1.9.0", "source": "stardist_nuclear", "region_set_id": "nuclei", "label": "Nuclei",
                   "defining_channel_id": "dna", "nuclear_role_source": "recorded_stain"}})
    assert other.status_code == 202, other.text
    finish_analysis(app, settings)
    assert run(wid, [second], "most", 4, settings, nuclearProbability=0.8)[1] == [way]
    # What an analysis was asked for is read once, also after the server started again.
    asked = []
    with monkeypatch.context() as patch, app.state.store.read() as conn:
        patch.setattr(region_enqueue, "_ways", {})
        patch.setattr(region_enqueue, "rows_by_id", lambda conn, table, ids, *columns:
                      asked.extend(ids) or rows_by_id(conn, table, ids, *columns))
        assert [(region_enqueue.nuclear_scale_of(conn, wid), region_enqueue.raw_version_of(conn, wid)) for _ in range(2)] == [(way, "1.3.0")] * 2
        assert len(asked) == len(set(asked)) == len(app.state.store.rows(revisions, workspace_id=wid))
        # With no room to keep them, they are read again.
        patch.setattr(region_enqueue, "WAYS_KEPT", 1)
        assert region_enqueue.nuclear_scale_of(conn, wid) == way
    # The next analysis uses the present way, and keeps it when the setting takes the earlier one back into use: also
    # while its first nuclei are still being detected. What was cancelled is not there.
    wid, (first, second) = analysis("begun after", 2)
    under_way, ways = run(wid, [first], "first", 0, settings, finish=False)
    assert under_way["steps"][0]["state"] == "queued" and ways == ["nuclear-size/1.3.0"]
    assert run(wid, [second], "second", 1, earlier, finish=False)[1] == ["nuclear-size/1.3.0"]
    for view in client.get(f"/v1/workspaces/{wid}/runs").json():
        assert client.post(f"/v1/workspaces/{wid}/runs/{view['id']}/cancel", headers=HEADERS).status_code == 200
    assert run(wid, [first], "begun-again", 2, earlier)[1] == [way]


def test_cells_found_by_cellpose_survive_a_run_of_nuclei_and_statistics(growing, monkeypatch):
    """The whole way: nuclei, cells and a correction of them, statistics of the nuclei, other nuclei, their undo."""
    asked = []

    def cells(image, *args, **kwargs):
        asked.append(image.shape)
        labels = np.zeros(image.shape, np.uint32)
        labels[1:8, 1:9] = 1
        labels[1:8, 10:15] = 2
        return labels, {"engine": "synthetic-test"}

    monkeypatch.setattr("cytellect_worker.regions.detect_cellpose", cells)
    growing.add(3)
    fid = growing.fields[3]
    marker = growing.ask("GET", "region-fields")[0]["image_info"]["channels"][1]["channel_id"]

    def run(target, probability=.5):
        version = growing.ask("PUT", "analysis-spec", {"version": growing.ask("GET", "analysis-spec")["version"], "spec": {
            "channel_assignment_version": growing.ask("GET", "channel-assignments")["version"], "target": target,
            "settings": {"nuclearMaxSide": 128, "nuclearProbability": probability,
                         "cellDefinition": {"source": "cellpose", "channel": marker}}}})["version"]
        made = growing.ask("POST", "runs", {"request_id": f"{target}-{version}", "spec_version": version, "target": target,
                                            "field_ids": [fid]}, status=202)["id"]
        growing.finish()
        assert growing.steps(made) == {3: "succeeded"} or growing.steps(made) == {3: "reused"}
        growing.ask("POST", f"runs/{made}/accept")
        return row()

    def row():
        return growing.ask("GET", "selection")["entries"][0]

    def choose(rid):
        selection = growing.ask("GET", "selection")
        selection["entries"][0]["revision_id"] = rid
        growing.ask("POST", "selection", selection)
        return row()["target_revisions"]

    nuclei = run("nuclei")["revision_id"]
    found = run("cell")
    assert found["target_revisions"] == {"nuclei": nuclei, "cell": found["revision_id"]} and len(asked) == 1
    growing.ask("POST", "current", {"revision_id": found["revision_id"]})
    edit = growing.client.post(f"/v1/revisions/{found['revision_id']}/region-edits?adopt=true", headers=HEADERS, json={
        "field_id": fid, "region_set_id": "cell", "operation": "delete", "ids": [2], "polygon": [],
        "expected_mask_revision_id": found["revision_id"]})
    assert edit.status_code == 202, edit.text
    corrected = edit.json()["revision_id"]
    [waiting] = growing.ask("GET", "waiting-edits")
    assert (waiting["target"], waiting["state"], waiting["corrected_revision_id"]) == ("cell", "queued", found["revision_id"])
    # 統計 of the nuclei while the correction waits: it is adopted all the same.
    assert choose(nuclei) == {"nuclei": nuclei, "cell": found["revision_id"]}
    growing.finish()
    assert row()["target_revisions"] == {"nuclei": nuclei, "cell": corrected} and growing.ask("GET", "waiting-edits") == []
    # The corrected cells stay, and are read with the nuclei.
    assert choose(nuclei) == {"nuclei": nuclei, "cell": corrected}
    assert {(result["revision_id"], result["regions"]) for result in growing.ask("GET", "adopted-results")} == {(nuclei, 1), (corrected, 1)}
    # The same conditions again find the corrected cells in use: nothing is detected.
    assert run("cell")["target_revisions"] == {"nuclei": nuclei, "cell": corrected} and len(asked) == 1
    other = run("nuclei", .6)
    assert other["revision_id"] != nuclei
    assert other["target_revisions"] == {"nuclei": other["revision_id"], "cell": corrected}
    assert choose(nuclei) == {"nuclei": nuclei, "cell": corrected}
