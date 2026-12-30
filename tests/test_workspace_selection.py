"""Cross-tab adoption, no silent omission and immutable comparison provenance."""
import copy

import pytest
from cytellect_api.db import revisions
from fastapi.testclient import TestClient
from sqlalchemy import update
from test_api_worker import HEADERS
from test_common_statistics_api import common_request
from test_region_api import make_field
from test_region_cohorts import finish_analysis, setup_cohort


def save(client, wid, value):
    response = client.post(f"/v1/workspaces/{wid}/selection", headers=HEADERS, json=value)
    assert response.status_code == 200, response.text
    return response.json()


def test_undo_is_shared_and_stale_tab_cannot_overwrite_or_compare(tmp_path):
    client, app, settings, wid, body, _ = setup_cohort(tmp_path)
    path = f"/v1/workspaces/{wid}/selection"
    selection = save(client, wid, client.get(path).json())
    before = copy.deepcopy(selection)
    fid = body["sources"][0]["field_id"]
    original = body["sources"][0]["revision_id"]
    client.post(f"/v1/workspaces/{wid}/current", headers=HEADERS, json={"revision_id": original})
    config = app.state.store.one(revisions, id=original)["config"]
    queued = client.post(f"/v1/revisions/{original}/region-reconfigure", headers=HEADERS,
        json={key: config[key] for key in ("field_ids", "recipe", "measurement", "backgrounds")} | {"exclusions": []})
    assert queued.status_code == 202, queued.text
    finish_analysis(app, settings)
    changed = queued.json()["revision_id"]
    selection["entries"][0]["revision_id"] = changed
    selection = save(client, wid, selection)
    # Undo is an adoption change, not a sessionStorage-only pointer.
    selection["entries"][0]["revision_id"] = original
    selection = save(client, wid, selection)
    second = TestClient(app)
    second.cookies.update(client.cookies)
    assert second.get(path).json() == selection
    assert second.post(path, headers=HEADERS, json=before).status_code == 409
    # A new cohort cannot submit stale selections even after refreshing active_revision.
    before["entries"][0]["revision_id"] = changed
    request = {**body, "expected_active_revision_id": changed, "workspace_selection": before}
    request["sources"] = [{"field_id": entry["field_id"], "revision_id": entry["revision_id"]} for entry in before["entries"]]
    assert client.post(f"/v1/workspaces/{wid}/region-cohorts", headers=HEADERS, json=request).json()["detail"] == "workspace_selection_changed"
    assert client.get(path).json()["entries"][0] == {"id": fid, "field_id": fid, "revision_id": original, "exclusion_reason": None}
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert foreign.get(path).status_code == 404


def ask_for_edit(client, app, wid, revision, *, adopt=True, route="region-edits", left_out=()):
    client.post(f"/v1/workspaces/{wid}/current", headers=HEADERS, json={"revision_id": revision})
    config = app.state.store.one(revisions, id=revision)["config"]
    body = ({"field_id": config["field_ids"][0], "region_set_id": config["recipe"]["region_set_id"], "operation": "add", "polygon": [[7, 7], [9, 7], [9, 9], [7, 9]]}
            if route == "region-edits" else {key: config[key] for key in ("field_ids", "recipe", "measurement", "backgrounds")}
            | {"exclusions": [*config["exclusions"], *({"field_id": config["field_ids"][0], "region_id": rid, "reason": "out of focus"} for rid in left_out)]})
    queued = client.post(f"/v1/revisions/{revision}/{route}{'?adopt=true' if adopt else ''}", headers=HEADERS, json=body)
    assert queued.status_code == 202, queued.text
    return queued.json()


@pytest.mark.parametrize("route", ["region-edits", "region-reconfigure"])
def test_a_correction_is_adopted_as_it_finishes_and_only_then(tmp_path, route):
    """No screen has to be open: in the Web service it can wait for days."""
    client, app, settings, wid, body, _ = setup_cohort(tmp_path)
    path, waiting = f"/v1/workspaces/{wid}/selection", f"/v1/workspaces/{wid}/waiting-edits"
    before = save(client, wid, client.get(path).json())
    fid, original, left_out = body["sources"][1]["field_id"], body["sources"][1]["revision_id"], [17]
    queued = ask_for_edit(client, app, wid, original, route=route, left_out=left_out)
    assert client.get(path).json() == before and client.get(waiting).json() == [{
        **queued, "corrected_revision_id": original, "field_id": fid, "target": None, "state": "queued", "waiting": None,
        **({"operation": "add", "ids": [], "polygon": [[7, 7], [9, 7], [9, 9], [7, 9]]} if route == "region-edits"
           else {"operation": "exclude", "ids": left_out, "polygon": []})}]
    finish_analysis(app, settings)
    after = client.get(path).json()
    assert after["version"] == before["version"] + 1 and client.get(waiting).json() == []
    assert after["entries"] == [before["entries"][0], {**before["entries"][1], "revision_id": queued["revision_id"]}]
    # An undo stays.
    after["entries"][1]["revision_id"] = original
    undone = save(client, wid, after)
    assert client.get(path).json() == undone and client.get(waiting).json() == []
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert foreign.get(waiting).status_code == 404


def test_a_correction_does_not_replace_what_was_chosen_since_or_what_a_screen_adopts(tmp_path):
    client, app, settings, wid, body, _ = setup_cohort(tmp_path)
    path, original = f"/v1/workspaces/{wid}/selection", body["sources"][0]["revision_id"]
    save(client, wid, client.get(path).json())
    first = ask_for_edit(client, app, wid, original)
    second = ask_for_edit(client, app, wid, original)  # Another screen corrects the same outlines meanwhile.
    finish_analysis(app, settings)
    adopted = client.get(path).json()
    assert adopted["entries"][0]["revision_id"] == first["revision_id"]
    finish_analysis(app, settings)
    assert app.state.store.one(revisions, id=second["revision_id"])["state"] == "succeeded" and client.get(path).json() == adopted
    # Asked for as a PC's screen does, which adopts it itself.
    ask_for_edit(client, app, wid, first["revision_id"], adopt=False)
    assert client.get(f"/v1/workspaces/{wid}/waiting-edits").json() == []
    finish_analysis(app, settings)
    assert client.get(path).json() == adopted


@pytest.mark.parametrize(("since", "wanted"), [(False, True), (True, True), (True, False)])
def test_a_correction_of_nuclei_keeps_nucleoli_that_were_adopted_while_it_waited(tmp_path, monkeypatch, since, wanted):
    """Those that were there when it was asked for go, as with every correction of their nuclei. Later ones stay, and it can be adopted by hand."""
    client, app, settings, wid, body, _ = setup_cohort(tmp_path, nuclear=True, monkeypatch=monkeypatch)
    path, waiting, store = f"/v1/workspaces/{wid}/selection", f"/v1/workspaces/{wid}/waiting-edits", app.state.store
    fid, nuclei = body["sources"][0]["field_id"], body["sources"][0]["revision_id"]
    recipe = {"source": "fiji_nuclear_compartment", "compartment": "nucleoli", "nuclear_revision_id": nuclei, "nuclear_channel_id": "ch1"}
    with store.transaction() as conn:
        conn.execute(revisions.insert().values(id="nucleoli", workspace_id=wid, state="succeeded", reviewed=False, created=1.0,
                                               config={"field_ids": [fid], "recipe": recipe}))
    save(client, wid, client.get(path).json())

    def adopt(rid):
        selection = client.get(path).json()
        selection["entries"][0]["revision_id"] = rid
        return save(client, wid, selection)["entries"][0]["target_revisions"]

    adopt(nuclei)
    if not since:
        assert adopt("nucleoli") == {"nuclei": nuclei, "nucleoli": "nucleoli"}
    corrected = ask_for_edit(client, app, wid, nuclei)["revision_id"]
    if since:
        adopt("nucleoli")
    finish_analysis(app, settings)
    entry = client.get(path).json()["entries"][0]
    if not since:
        assert entry["target_revisions"] == {"nuclei": corrected} and client.get(waiting).json() == []
        return
    assert entry["target_revisions"] == {"nuclei": nuclei, "nucleoli": "nucleoli"} and entry["revision_id"] == "nucleoli"
    [kept] = client.get(waiting).json()
    assert (kept["revision_id"], kept["corrected_revision_id"], kept["target"], kept["state"]) == (corrected, nuclei, "nuclei", "kept")
    if not wanted:
        assert client.post(f"/v1/jobs/{kept['job_id']}/cancel", headers=HEADERS).json() == {"cancelled": True}
        assert client.get(waiting).json() == [] and client.post(f"/v1/jobs/{kept['job_id']}/cancel", headers=HEADERS).json() == {"cancelled": False}
        assert client.get(path).json()["entries"][0] == entry
        return
    assert adopt(corrected) == {"nuclei": corrected} and client.get(waiting).json() == []


def test_a_correction_that_could_not_be_measured_is_not_adopted(tmp_path):
    client, app, _settings, wid, body, _ = setup_cohort(tmp_path)
    path, store, source = f"/v1/workspaces/{wid}/selection", app.state.store, body["sources"][0]
    before = save(client, wid, client.get(path).json())
    for ending in ({"error": "worker_interrupted"}, {"result_dir": "results/none", "outcome": {"measured": [], "masks": {}, "failures": {source["field_id"]: "no_regions"}}}):
        ask_for_edit(client, app, wid, source["revision_id"])
        assert store.finish(store.claim(), **ending) and client.get(path).json() == before


def test_a_failed_upload_never_blocks_the_cohort_and_its_record_is_kept(tmp_path):
    """Every registered field is measured; an image that never became a field is counted, not excluded (#284)."""
    client, _app, _settings, wid, body, _ = setup_cohort(tmp_path)
    path = f"/v1/workspaces/{wid}/selection"
    selection = client.get(path).json()
    rejected = {"id": "rejected-upload", "field_id": None, "revision_id": None, "exclusion_reason": None,
                "intake": {"names": ["synthetic-a9-C01.tif", "synthetic-a9-C02.tif"], "state": "rejected", "stage": "register",
                           "code": "region_image_unreadable", "target": {"run_id": "run-1", "group_id": "control", "sample": None}}}
    selection["entries"].append(rejected)
    selection = save(client, wid, selection)
    # Omitted values stay omitted: the saved row compares equal to what the app sent.
    assert selection["entries"][-1]["intake"] == {**rejected["intake"], "target": {"run_id": "run-1", "group_id": "control", "sample": None}}
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", json={**body, "workspace_selection": selection}, headers=HEADERS)
    assert queued.status_code == 202, queued.text
    rid = queued.json()["revision_id"]
    assert client.get(f"/v1/revisions/{rid}/workspace-selection").json() == selection


def test_intake_rows_are_validated_and_only_field_less_rows_can_be_removed(tmp_path):
    client, _app, _settings, wid, _body, _ = setup_cohort(tmp_path)
    path = f"/v1/workspaces/{wid}/selection"
    selection = client.get(path).json()
    pending = {"id": "pending-upload", "field_id": None, "revision_id": None, "exclusion_reason": None,
               "intake": {"names": ["synthetic.tif"], "state": "pending"}}
    for intake in ({"names": ["synthetic.tif"], "state": "registered"},  # a registered row needs its field
                   {"names": [], "state": "pending"}, {"names": ["a\nb.tif"], "state": "pending"},
                   {"names": ["synthetic.tif"], "state": "pending", "code": "Not a code"},
                   {"names": ["synthetic.tif"], "state": "pending", "path": "/home/x"},
                   {"names": ["synthetic.tif"], "state": "pending", "separate": False}):
        invalid = copy.deepcopy(selection)
        invalid["entries"].append({**pending, "intake": intake})
        assert client.post(path, headers=HEADERS, json=invalid).status_code == 422, intake
    measured = copy.deepcopy(selection)
    measured["entries"][0]["intake"] = {"names": ["synthetic.tif"], "state": "pending"}
    assert client.post(path, headers=HEADERS, json=measured).status_code == 422
    selection["entries"].append(pending)
    selection = save(client, wid, selection)
    # "追加をやめる" removes the row of an image that never became a field...
    removed = save(client, wid, {**selection, "entries": selection["entries"][:-1]})
    assert all(entry["id"] != "pending-upload" for entry in removed["entries"])
    # ...but never the row of a registered field.
    assert client.post(path, headers=HEADERS, json={**removed, "entries": removed["entries"][1:]}).json()["detail"] == "workspace_entries_cannot_disappear"


def test_an_interrupted_upload_that_reached_the_api_resolves_its_row(tmp_path):
    client, _app, _settings, wid, _body, _ = setup_cohort(tmp_path)
    path = f"/v1/workspaces/{wid}/selection"
    selection = client.get(path).json()
    selection["entries"].append({"id": "5b0c7c7e-2f40-4c1e-9a1e-0d6b8f1a2c3d", "field_id": None, "revision_id": None, "exclusion_reason": None,
                                 "intake": {"names": ["synthetic.tif"], "state": "rejected", "stage": "register", "code": "upload_unanswered"}})
    selection = save(client, wid, selection)
    field = make_field(client, wid, client_upload_id="5b0c7c7e-2f40-4c1e-9a1e-0d6b8f1a2c3d").json()["id"]
    row = next(entry for entry in client.get(path).json()["entries"] if entry["id"] == "5b0c7c7e-2f40-4c1e-9a1e-0d6b8f1a2c3d")
    assert row["field_id"] == field and row["intake"] == {"names": ["synthetic.tif"], "state": "registered"}


def test_an_unmeasured_field_requires_a_reasoned_exclusion_and_the_selection_is_saved(tmp_path):
    """A registered field without an adopted result is the researcher's to exclude; a failed upload is not (#284)."""
    client, app, settings, wid, body, _ = setup_cohort(tmp_path)
    failed_field = make_field(client, wid).json()["id"]
    path = f"/v1/workspaces/{wid}/selection"
    selection = client.get(path).json()
    selection["entries"].append({"id": "interrupted-upload", "field_id": None, "revision_id": None, "exclusion_reason": None})
    selection = save(client, wid, selection)
    request = {**body, "workspace_selection": selection}
    refused = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=request, headers=HEADERS)
    assert refused.status_code == 409 and refused.json()["detail"] == "workspace_selection_incomplete"
    invalid = copy.deepcopy(selection)
    invalid["entries"][-1]["exclusion_reason"] = " "
    assert client.post(path, headers=HEADERS, json=invalid).status_code == 422
    for entry in selection["entries"]:
        if not entry["revision_id"]:
            entry["exclusion_reason"] = "Acquisition file incomplete; excluded before comparison"
    selection = save(client, wid, selection)
    dropped = {**selection, "entries": [entry for entry in selection["entries"] if entry["field_id"] != failed_field]}
    assert client.post(path, headers=HEADERS, json=dropped).status_code == 409
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", headers=HEADERS, json={**body, "workspace_selection": selection})
    assert queued.status_code == 202, queued.text
    report = finish_analysis(app, settings)
    assert report["field_failures"] == [] and failed_field not in report["field_tables"]
    rid = queued.json()["revision_id"]
    saved = app.state.store.one(revisions, id=rid)
    assert saved["config"]["workspace_selection"] == selection
    assert client.get(f"/v1/revisions/{rid}/workspace-selection").json() == selection
    # Changing adoption after preparation also invalidates inference submission.
    client.post(f"/v1/revisions/{rid}/review", headers=HEADERS, json={})
    next(entry for entry in selection["entries"] if entry["field_id"] == failed_field)["exclusion_reason"] = None
    save(client, wid, selection)
    request = common_request()
    request["selection"].update(metric="area_px", channel_id=None)
    response = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=request)
    assert response.status_code == 409 and response.json()["detail"] == "workspace_selection_changed"


def test_selection_rejects_foreign_revision_and_migrates_existing_database(tmp_path):
    client, app, _, wid, body, _ = setup_cohort(tmp_path)
    path = f"/v1/workspaces/{wid}/selection"
    selection = client.get(path).json()
    selection["entries"][0]["revision_id"] = body["sources"][1]["revision_id"]
    assert client.post(path, headers=HEADERS, json=selection).status_code == 409
    selection = client.get(path).json()
    with app.state.store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == selection["entries"][0]["revision_id"]).values(state="failed"))
    assert client.post(path, headers=HEADERS, json=selection).status_code == 409


def test_legacy_ambiguous_revision_is_not_silently_adopted(tmp_path):
    client, app, _, wid, body, _ = setup_cohort(tmp_path)
    original = dict(app.state.store.one(revisions, id=body["sources"][0]["revision_id"]))
    original.update(id="other-saved-field-version", created=original["created"] + 1)
    with app.state.store.transaction() as conn:
        conn.execute(revisions.insert().values(**original))
    state = client.get(f"/v1/workspaces/{wid}/selection").json()
    first = next(entry for entry in state["entries"] if entry["field_id"] == body["sources"][0]["field_id"])
    assert first["revision_id"] is None
    first["revision_id"] = body["sources"][0]["revision_id"]
    assert save(client, wid, state)["version"] == 1


def selected_four_field_comparison(tmp_path):
    from test_api_worker import authenticated
    from test_region_api import region_request

    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", json={}, headers=HEADERS).json()["id"]
    sources, metadata = [], {}
    for index in range(4):
        fid = make_field(client, wid).json()["id"]
        spec = region_request(fid)
        spec.update(backgrounds={}, measurement={"version": "1.1.0", "mode": "raw_intensity"})
        job = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=spec).json()
        finish_analysis(app, settings)
        sources.append({"field_id": fid, "revision_id": job["revision_id"]})
        metadata[fid] = {"condition": "A" if index < 2 else "B", "sample": f"sample-{index}", "experimental_unit": f"unit-{index}", "acquisition_date": "one-batch"}
    selection = save(client, wid, client.get(f"/v1/workspaces/{wid}/selection").json())
    cohort = client.post(f"/v1/workspaces/{wid}/region-cohorts", headers=HEADERS, json={"sources": sources, "metadata": metadata, "expected_active_revision_id": sources[-1]["revision_id"], "workspace_selection": selection})
    assert cohort.status_code == 202, cohort.text
    rid = cohort.json()["revision_id"]
    finish_analysis(app, settings)
    assert client.post(f"/v1/revisions/{rid}/review", headers=HEADERS, json={}).status_code == 200
    spec = common_request()
    spec["selection"].update(metric="area_px", channel_id=None)
    spec["acquisition_review"]["spatial_sampling_confirmed"] = True
    return client, app, wid, rid, selection, spec


def test_selection_change_after_enqueue_stops_worker_before_calculation(tmp_path, monkeypatch):
    import pytest
    from cytellect_api.db import jobs
    from cytellect_worker.common_statistics import run_common_statistics

    client, app, wid, rid, selection, spec = selected_four_field_comparison(tmp_path)
    queued = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=spec)
    assert queued.status_code == 202, queued.text
    job = app.state.store.claim()
    selection["entries"][0]["exclusion_reason"] = "Changed selection in second tab"
    save(client, wid, selection)
    monkeypatch.setattr("cytellect_analysis.common_statistics.analyze_region_comparison", lambda *args: pytest.fail("stale job must not calculate"))
    with pytest.raises(ValueError, match="workspace_selection_changed"):
        run_common_statistics(app.state.store, job, tmp_path / "stale-output")
    assert app.state.store.finish(job, error="workspace_selection_changed")
    assert app.state.store.one(jobs, id=job["id"])["state"] == "failed"
    assert client.get(f"/v1/jobs/{job['id']}/common-statistics").status_code == 404


def cell_outlines(app, wid, fid, rid="cells"):
    with app.state.store.transaction() as conn:
        conn.execute(revisions.insert().values(id=rid, workspace_id=wid, state="succeeded", reviewed=False, created=1.0,
                                               config={"field_ids": [fid], "recipe": {"source": "manual", "region_set_id": "cell"}}))
    return rid


@pytest.mark.parametrize("change", ["another target", "the same again", "another image", "other outlines", "left out", "taken back in"])
def test_waiting_statistics_stop_only_for_a_change_of_what_they_read(tmp_path, change):
    """In the Web service they can wait for days, and the researcher goes on: another target in the statistics, other images."""
    client, app, wid, rid, selection, spec = selected_four_field_comparison(tmp_path)
    store, first = app.state.store, selection["entries"][0]
    if change == "taken back in":  # The set was put together without the image.
        with store.transaction() as conn:
            config = store.one(revisions, id=rid)["config"]
            fid = first["field_id"]
            config = {**config, "cohort_sources": {key: value for key, value in config["cohort_sources"].items() if key != fid},
                      "workspace_selection": {**selection, "entries": [{**first, "exclusion_reason": "blurred"}, *selection["entries"][1:]]}}
            conn.execute(update(revisions).where(revisions.c.id == rid).values(config=config))
        assert client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=spec).json()["detail"] == "workspace_selection_changed"
        return
    queued = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=spec)
    before, outlines = selection["version"], first["revision_id"]
    if change in ("another target", "the same again"):
        nuclei = store.one(revisions, id=outlines)["config"]
        with store.transaction() as conn:
            conn.execute(update(revisions).where(revisions.c.id == outlines).values(config={
                **nuclei, "recipe": {**nuclei["recipe"], "source": "stardist_nuclear", "region_set_id": "nuclei"}}))
        first["revision_id"] = cell_outlines(app, wid, first["field_id"])
        selection = save(client, wid, selection)
    if change == "the same again":
        selection["entries"][0]["revision_id"] = outlines
        selection = save(client, wid, selection)
    if change == "another image":
        added = make_field(client, wid).json()["id"]
        selection = client.get(f"/v1/workspaces/{wid}/selection").json()
        selection["entries"][-1]["revision_id"] = cell_outlines(app, wid, added)
        selection = save(client, wid, selection)
    if change == "other outlines":
        old = store.one(revisions, id=outlines)
        with store.transaction() as conn:
            conn.execute(revisions.insert().values(**{**old, "id": "corrected"}))
        first["revision_id"] = "corrected"
        first.pop("target_revisions", None)
        selection = save(client, wid, selection)
    if change == "left out":
        first["exclusion_reason"] = "blurred"
        selection = save(client, wid, selection)
    assert selection["version"] > before
    real = change in ("other outlines", "left out")
    again = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=spec)
    assert (again.status_code, again.json()) == ((409, {"detail": "workspace_selection_changed"}) if real else (202, queued.json()))
    from cytellect_worker.common_statistics import run_common_statistics

    job = store.claim()
    output = store.safe_path("results", job["id"])
    if real:
        with pytest.raises(ValueError, match="workspace_selection_changed"):
            run_common_statistics(store, job, output)
        output.mkdir(parents=True, exist_ok=True)
    else:
        run_common_statistics(store, job, output)
    assert store.finish(job, store.relative_path(output))
    from cytellect_api.db import jobs

    ended = store.one(jobs, id=job["id"])
    assert (ended["state"], ended["error"]) == (("failed", "workspace_selection_changed") if real else ("succeeded", None))


def test_selection_change_during_calculation_is_fenced_without_removing_prior_artifact(tmp_path, monkeypatch):
    from cytellect_analysis import common_statistics
    from cytellect_api.db import jobs
    from cytellect_worker.common_statistics import run_common_statistics

    client, app, wid, rid, selection, spec = selected_four_field_comparison(tmp_path)
    store = app.state.store
    first = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=spec)
    assert first.status_code == 202, first.text
    previous = store.claim()
    first_output = store.safe_path("results", previous["id"])
    run_common_statistics(store, previous, first_output)
    assert store.finish(previous, store.relative_path(first_output))
    original_file = client.get(f"/v1/jobs/{previous['id']}/files/figure.svg").content
    assert original_file.startswith(b"<?xml")
    queued = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=spec)
    assert queued.status_code == 202, queued.text
    running = store.claim()
    original_calculate = common_statistics.analyze_region_comparison
    def change_during_calculation(*args):
        value = original_calculate(*args)
        selection["entries"][0]["exclusion_reason"] = "Changed while another tab calculated"
        save(client, wid, selection)
        return value
    monkeypatch.setattr(common_statistics, "analyze_region_comparison", change_during_calculation)
    output = store.safe_path("results", running["id"])
    run_common_statistics(store, running, output)
    assert (output / "result.json").exists()
    assert store.finish(running, store.relative_path(output))
    rejected = store.one(jobs, id=running["id"])
    assert rejected["state"] == "failed" and rejected["error"] == "workspace_selection_changed"
    assert rejected["result_dir"] is None
    assert client.get(f"/v1/jobs/{running['id']}/files/figure.svg").status_code == 404
    assert client.get(f"/v1/jobs/{previous['id']}/files/figure.svg").content == original_file
    # A stale second completion must not overwrite the finished rejection.
    assert not store.finish(running, store.relative_path(output))


def test_target_adoptions_survive_switch_reload_and_nuclear_undo(tmp_path):
    client, app, _, wid, body, _ = setup_cohort(tmp_path)
    original = dict(app.state.store.one(revisions, id=body["sources"][0]["revision_id"]))
    fid = original["config"]["field_ids"][0]
    recipes = {
        "nucleus-a": {"source": "stardist_nuclear", "defining_channel_id": "dna"},
        "nucleus-b": {"source": "stardist_nuclear", "defining_channel_id": "dna"},
        "gfp-a": {"source": "fiji_positive_regions", "region_set_id": "gfp_positive", "defining_channel_id": "green"},
        "nucleoli-b": {"source": "fiji_nuclear_compartment", "compartment": "nucleoli",
                       "nuclear_revision_id": "nucleus-b", "nuclear_channel_id": "dna", "defining_channel_id": "ncl"},
    }
    with app.state.store.transaction() as conn:
        for rid, recipe in recipes.items():
            record = copy.deepcopy(original)
            record.update(id=rid, config={**record["config"], "recipe": recipe})
            conn.execute(revisions.insert().values(**record))
    path = f"/v1/workspaces/{wid}/selection"
    selection = client.get(path).json()
    def adopt(rid):
        nonlocal selection
        entry = next(e for e in selection["entries"] if e["field_id"] == fid)
        entry["revision_id"] = rid
        # An old client that omits the map must not discard other target choices.
        entry.pop("target_revisions", None)
        selection = save(client, wid, selection)
        return next(e for e in selection["entries"] if e["field_id"] == fid)
    adopt("nucleus-b")
    # Simulate an existing pre-map adoption record before the first target switch.
    from cytellect_api.db import workspace_selections
    legacy = copy.deepcopy(selection)
    for entry in legacy["entries"]:
        entry.pop("target_revisions", None)
    with app.state.store.transaction() as conn:
        conn.execute(workspace_selections.update().where(workspace_selections.c.workspace_id == wid)
                     .values(entries=legacy["entries"]))
    selection = legacy
    assert adopt("gfp-a")["target_revisions"]["nuclei"] == "nucleus-b"
    adopt("nucleoli-b")
    assert adopt("gfp-a")["target_revisions"] == {
        "nuclei": "nucleus-b", "nucleoli": "nucleoli-b", "gfp": "gfp-a"}
    assert client.get(path).json() == selection
    assert adopt("nucleus-a")["target_revisions"] == {"nuclei": "nucleus-a", "gfp": "gfp-a"}
    assert adopt("gfp-a")["target_revisions"]["nuclei"] == "nucleus-a"
    stale = copy.deepcopy(selection)
    entry = next(e for e in stale["entries"] if e["field_id"] == fid)
    entry["revision_id"] = "nucleoli-b"
    assert client.post(path, headers=HEADERS, json=stale).json()["detail"] == "workspace_derived_revision_stale"
    invalid = copy.deepcopy(selection)
    entry = next(e for e in invalid["entries"] if e["field_id"] == fid)
    entry["target_revisions"]["ncl"] = "nucleus-a"
    assert client.post(path, headers=HEADERS, json=invalid).json()["detail"] == "workspace_target_revision_mismatch"
    invalid = copy.deepcopy(selection)
    entry = next(e for e in invalid["entries"] if e["field_id"] == fid)
    entry["target_revisions"]["ncl"] = body["sources"][1]["revision_id"]
    assert client.post(path, headers=HEADERS, json=invalid).json()["detail"] == "workspace_selection_invalid_revision"


def adopting(tmp_path, recipes):
    """An analysis whose first field has these finished results: a way to adopt one of them as the screen does, and the row's map."""
    client, app, _, wid, body, _ = setup_cohort(tmp_path)
    original = dict(app.state.store.one(revisions, id=body["sources"][0]["revision_id"]))
    fid = original["config"]["field_ids"][0]
    with app.state.store.transaction() as conn:
        for rid, recipe in recipes.items():
            conn.execute(revisions.insert().values(**{**original, "id": rid, "config": {**original["config"], "recipe": recipe}}))
    path = f"/v1/workspaces/{wid}/selection"

    def adopt(rid):
        selection = client.get(path).json()
        next(entry for entry in selection["entries"] if entry["field_id"] == fid)["revision_id"] = rid
        saved = next(entry for entry in save(client, wid, selection)["entries"] if entry["field_id"] == fid)
        assert saved["revision_id"] == rid
        return saved["target_revisions"]

    return app, wid, fid, adopt


NUCLEI = {"source": "stardist_nuclear", "region_set_id": "nuclei", "defining_channel_id": "dna"}
FOUND = {"source": "cellpose_cell", "region_set_id": "cell", "defining_channel_id": "actin",
         "nuclear_revision_id": "nuclei-a", "nuclear_channel_id": "dna"}
CELLS = {"nuclei-a": NUCLEI, "nuclei-b": NUCLEI, "cells": FOUND, "cells-corrected": FOUND,
         "cells-drawn": {"source": "manual", "region_set_id": "cell", "defining_channel_id": "actin"},
         "nucleoli-b": {"source": "fiji_nuclear_compartment", "compartment": "nucleoli", "nuclear_revision_id": "nuclei-b",
                        "nuclear_channel_id": "dna", "defining_channel_id": "ncl"}}


def test_cells_found_by_cellpose_stay_adopted_as_drawn_ones_do(tmp_path):
    """They were adopted without a name of their own, so the next nuclei took their place and they were gone."""
    _, _, _, adopt = adopting(tmp_path, CELLS)
    adopt("nuclei-a")
    assert adopt("cells") == {"nuclei": "nuclei-a", "cell": "cells"}
    # 統計 of the nuclei uses the same nuclei again.
    assert adopt("nuclei-a") == {"nuclei": "nuclei-a", "cell": "cells"}
    assert adopt("cells-corrected") == {"nuclei": "nuclei-a", "cell": "cells-corrected"}
    # Other nuclei leave the outlines of the cells as they are, as with drawn cells; nucleoli too.
    assert adopt("nuclei-b") == {"nuclei": "nuclei-b", "cell": "cells-corrected"}
    assert adopt("nucleoli-b") == {"nuclei": "nuclei-b", "nucleoli": "nucleoli-b", "cell": "cells-corrected"}
    # Undo, of the nuclei and of the correction.
    assert adopt("nuclei-a") == {"nuclei": "nuclei-a", "cell": "cells-corrected"}
    assert adopt("cells") == {"nuclei": "nuclei-a", "cell": "cells"}
    # One set of cells is in use, whichever way it was made.
    assert adopt("cells-drawn") == {"nuclei": "nuclei-a", "cell": "cells-drawn"}
    assert adopt("nuclei-b") == {"nuclei": "nuclei-b", "cell": "cells-drawn"}


def test_cells_that_an_earlier_version_saved_without_their_name_are_taken_over(tmp_path):
    from cytellect_api.db import workspace_selections
    app, wid, fid, adopt = adopting(tmp_path, CELLS)
    adopt("nuclei-a")

    def as_before(**row):
        with app.state.store.transaction() as conn:
            saved = conn.execute(workspace_selections.select().where(workspace_selections.c.workspace_id == wid)).mappings().one()
            entries = [{key: value for key, value in {**entry, **row}.items() if value is not None or key == "exclusion_reason"}
                       if entry["field_id"] == fid else entry for entry in saved["entries"]]
            conn.execute(workspace_selections.update().where(workspace_selections.c.workspace_id == wid).values(entries=entries))

    as_before(revision_id="cells-corrected", target_revisions={"nuclei": "nuclei-a"})
    assert adopt("nuclei-b") == {"nuclei": "nuclei-b", "cell": "cells-corrected"}
    # The first result of a field: the row was saved with an empty map or with none.
    for row in ({"target_revisions": {}}, {"target_revisions": None}):
        as_before(revision_id="cells", **row)
        assert adopt("nuclei-a") == {"nuclei": "nuclei-a", "cell": "cells"}
    # Chosen in their own place: the later cells are used, not both.
    as_before(revision_id="cells", target_revisions={"nuclei": "nuclei-a"})
    assert adopt("cells-corrected") == {"nuclei": "nuclei-a", "cell": "cells-corrected"}
