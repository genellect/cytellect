"""Durable job orchestration, private ownership and explicit adoption only."""

import json

import pytest
from cytellect_api.analysis_spec import RequestedMetric
from cytellect_api.app import create_app
from cytellect_api.db import Store, jobs, revisions, workspace_analysis_runs
from cytellect_api.workspace_runs import advance_workspace_runs
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_api_worker import HEADERS, authenticated
from test_region_api import make_field
from test_region_cohorts import finish_analysis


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
    url = f"/v1/workspaces/{wid}/channel-assignments"
    stored = client.get(url).json()
    channels = client.get(f"/v1/workspaces/{wid}/region-fields").json()[0]["image_info"]["channels"]
    renamed = [{"channel_id": channel["channel_id"], "stain": f"stain {index}", "role": "measure" if index else "nuclear"}
               for index, channel in enumerate(channels)]
    saved = client.put(url, headers=HEADERS, json={"version": stored["version"], "assignments": renamed, "field_ids": [fid]})
    assert saved.status_code == 200, saved.text
    assert [value["spec_current"] for value in client.get(path).json()] == [False]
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
    from cytellect_analysis.compartment_engine import derive_compartment_masks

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


def test_changed_adoption_ledger_refuses_complete_candidate(tmp_path):
    client, app, settings, wid, fid, path, body = setup(tmp_path)
    run = client.post(path, headers=HEADERS, json=body).json()
    complete(app, settings)
    selection = client.get(f"/v1/workspaces/{wid}/selection").json()
    selection["entries"][0]["exclusion_reason"] = "explicit researcher decision"
    assert client.post(f"/v1/workspaces/{wid}/selection", headers=HEADERS, json=selection).status_code == 200
    response = client.post(f"{path}/{run['id']}/accept", headers=HEADERS)
    assert response.status_code == 409 and response.json()["detail"] == "workspace_selection_changed"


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
    from cytellect_api import workspace_runs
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


def test_an_analysis_keeps_the_way_in_which_its_nuclei_were_sized(tmp_path, monkeypatch):
    """Requirement A18: what one figure compares was found in one way, without a question. Images added to an analysis
    are detected as those it holds, in every run, repeat and new detection; a new analysis uses the present way."""
    from dataclasses import replace

    import numpy as np
    from test_region_api import tiff_bytes

    client, app, settings = authenticated(tmp_path)
    earlier = replace(settings, nuclear_scale="nuclear-size/1.1.0")  # what the analysis was begun with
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
    assert begun["state"] == "succeeded" and ways == ["nuclear-size/1.1.0"]
    # After the update of the server: an image added later, before and after the first nuclei are adopted.
    assert run(wid, [second], "second", 1, settings)[1] == ["nuclear-size/1.1.0"]
    assert client.post(f"/v1/workspaces/{wid}/runs/{begun['id']}/accept", headers=HEADERS).status_code == 200
    # A new detection of all of them with another threshold, and a repeat.
    assert run(wid, [first, second, third], "again", 2, settings, nuclearProbability=0.7)[1] == ["nuclear-size/1.1.0"] * 3
    assert run(wid, [third], "repeat", 3, settings, nuclearProbability=0.7)[1] == ["nuclear-size/1.1.0"]
    # Where several ways were used all the same (a request that names one), images follow that of most fields.
    other = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json={
        "field_ids": [third], "measurement": {"version": "1.1.0", "mode": "raw_intensity"}, "backgrounds": {},
        "recipe": {"version": "1.9.0", "source": "stardist_nuclear", "region_set_id": "nuclei", "label": "Nuclei",
                   "defining_channel_id": "dna", "nuclear_role_source": "recorded_stain"}})
    assert other.status_code == 202, other.text
    finish_analysis(app, settings)
    assert run(wid, [second], "most", 4, settings, nuclearProbability=0.8)[1] == ["nuclear-size/1.1.0"]
    # The next analysis uses the present way, and keeps it when the setting takes the earlier one back into use: also
    # while its first nuclei are still being detected. What was cancelled is not there.
    wid, (first, second) = analysis("begun after", 2)
    under_way, ways = run(wid, [first], "first", 0, settings, finish=False)
    assert under_way["steps"][0]["state"] == "queued" and ways == ["nuclear-size/1.2.0"]
    assert run(wid, [second], "second", 1, earlier, finish=False)[1] == ["nuclear-size/1.2.0"]
    for view in client.get(f"/v1/workspaces/{wid}/runs").json():
        assert client.post(f"/v1/workspaces/{wid}/runs/{view['id']}/cancel", headers=HEADERS).status_code == 200
    assert run(wid, [first], "begun-again", 2, earlier)[1] == ["nuclear-size/1.1.0"]
