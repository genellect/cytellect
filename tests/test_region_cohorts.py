"""Cohorts remeasure pinned masks without inventing review or independent units."""
import copy
import itertools
import json

import numpy as np
import pytest
from cytellect_analysis.descriptive import describe_regions
from cytellect_analysis.figure_legend import _nuclear_stains
from cytellect_analysis.one_colour import Image, colours_of
from cytellect_analysis.region_contracts import role_evidence
from cytellect_api.db import fields, jobs, revisions
from cytellect_api.region_cohorts import image_identity, nuclei_shown, one_definition
from cytellect_api.storage import read_json
from cytellect_worker.regions import run_region_analysis
from fastapi.testclient import TestClient
from region_bundles import unpacked
from sqlalchemy import update
from test_api_worker import HEADERS, authenticated
from test_region_api import make_field, region_request, tiff_bytes


def image(name, *channels, nuclear=None, mode="native"):
    """An image of a set: its channels as (ID, stain)."""
    return Image(name, [{"channel_id": cid, "label": stain or cid, "stain": stain, "identity_source": "filename"} for cid, stain in channels], nuclear, mode)


def fit(images, defining=None):
    """Whether they are one set, by ``defining``: the channel beside the nuclei that defines their regions."""
    return one_definition(images, dict.fromkeys((one.id for one in images), defining))


def test_images_belong_together_by_what_defines_their_regions():
    dapi = image("a", ("c1", "DAPI"), ("c2", "NPM1"), nuclear="c1")
    # Another stain of the nuclei under any ID, also one that no list knows; another colour beside them, or none.
    for other in (image("b", ("c1", "Hoechst"), ("c2", "FBL"), nuclear="c1"), image("b", ("c1", "H2B-GFP"), nuclear="c1"), image("b", ("c2", None), ("c1", None), nuclear="c2")):
        assert fit([dapi, other]) and fit([other, dapi])
    # What defines the regions beside the nuclei is one stain; a missing name between two of them hides nothing.
    ncl, fbl, unnamed = (image(str(stain), ("c1", "DAPI"), ("c2", stain), nuclear="c1") for stain in ("NCL", "FBL", None))
    assert fit([ncl, unnamed], "c2") and not fit([ncl, unnamed, fbl], "c2") and fit([ncl, unnamed, fbl])
    # Values that were displayed colours are no values of a camera.
    assert not fit([image("a", ("c1", "GFP")), image("b", ("c1", "GFP"), mode="display-rgb")])


def test_the_nuclei_in_one_image_are_nothing_else_in_the_other():
    """The recorded role counts, also where regions were drawn and no recipe names a channel."""
    def role(name):
        config = {"recipe": {"source": "manual"}, "channel_assignments": {"version": 1, "assignments": [{"channel_id": "c1", "stain": None, "role": name}, {"channel_id": "c2", "stain": None, "role": "nuclear" if name == "measure" else "measure"}]}}
        return nuclei_shown(config, "f")
    images = [image(name, ("c1", None), ("c2", None), nuclear=role(own)) for name, own in (("a", "nuclear"), ("b", "measure"))]
    assert [one.nuclear for one in images] == ["c1", "c2"]
    assert not any({("a", "c1"), ("b", "c1")} <= {*colour.ids.items()} for colour in colours_of(images))


def test_confirmation_evidence_changes_do_not_change_raw_identity():
    info = {"inputs": {"ch0": {"sha256": "original"}}, "channels": [{"channel_id": "c1", "stain": "DAPI", "identity_source": "filename"}]}
    confirmed = copy.deepcopy(info)
    confirmed["channels"][0].update(identity_source="user_entered", identity_confirmed=True)
    assert image_identity(info) == image_identity(confirmed)
    confirmed["inputs"]["ch0"]["sha256"] = "different"
    assert image_identity(info) != image_identity(confirmed)


def finish_analysis(app, settings):
    store = app.state.store
    claimed = store.claim()
    assert claimed is not None and claimed["kind"] == "analysis"
    output = store.safe_path("results", claimed["id"])
    run_region_analysis(store, settings, claimed, output)
    assert store.finish(claimed, store.relative_path(output))
    return read_json(output / "measurements.json")


def setup_cohort(tmp_path, *, nuclear=False, monkeypatch=None, mode="raw", recipes=({}, {}), pixels=None, stains=("DAPI", "DAPI"), names=("ch1", "ch1"), exclude=True):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", json={"title": "cohort"}, headers=HEADERS).json()["id"]
    sources, originals, metadata = [], {}, {}
    if nuclear:
        labels = np.zeros((12, 12), np.uint32)
        labels[4:6, 4:6] = 17
        monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", lambda *a, **kw: (labels, {"engine": "test-fixture"}))
    for index in range(2):
        if nuclear:
            upload = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
                data={"specification": json.dumps({"version": "1.1.0", "channels": [{
                    "channel_id": names[index], "label": stains[index], "stain": stains[index], "identity_source": "filename"}]})},
                files={"ch0": ("fixture.tif", tiff_bytes(np.arange(144, dtype=np.uint16).reshape(12, 12) if pixels is None else pixels), "image/tiff")})
            assert upload.status_code == 201, upload.text
            fid = upload.json()["id"]
            request = {"field_ids": [fid], "recipe": {"version": "1.2.0", "region_set_id": "nuclei", "label": "Nuclei",
                "source": "stardist_nuclear", "defining_channel_id": names[index], "nuclear_role_source": "recorded_stain",
                **recipes[index]}}
        else:
            fid = make_field(client, wid).json()["id"]
            request = region_request(fid)
        if mode == "raw":
            request.update(measurement={"version": "1.1.0", "mode": "raw_intensity"}, backgrounds={})
        elif mode == "automatic":
            request.update(measurement={"version": "1.2.0", "mode": "automatic_background"}, backgrounds={})
        if index == 0 and exclude:
            request["exclusions"] = [{"field_id": fid, "region_id": 17, "reason": "manual quality exclusion"}]
        queued = client.post(f"/v1/workspaces/{wid}/region-analyses", json=request, headers=HEADERS)
        assert queued.status_code == 202, queued.text
        report = finish_analysis(app, settings)
        assert report["field_failures"] == []
        originals[fid] = report
        sources.append({"field_id": fid, "revision_id": queued.json()["revision_id"]})
        metadata[fid] = {"condition": "A" if index == 0 else "B", "experimental_unit": None,
                         "sample": None, "acquisition_date": None, "pair": None}
    body = {"sources": sources, "metadata": metadata, "expected_active_revision_id": sources[-1]["revision_id"]}
    return client, app, settings, wid, body, originals


@pytest.mark.parametrize("mode", ["automatic", "confirmed"])
def test_cohort_preserves_nonraw_measurement_policy_and_backgrounds(tmp_path, mode):
    client, app, settings, wid, body, originals = setup_cohort(tmp_path, mode=mode)
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert queued.status_code == 202, queued.text
    report = finish_analysis(app, settings)
    assert report["field_failures"] == []
    saved = app.state.store.one(revisions, id=queued.json()["revision_id"])
    assert saved["config"]["cohort_version"] == "1.1.0"
    for fid, original in originals.items():
        for current, previous in zip(report["field_tables"][fid]["rows"], original["field_tables"][fid]["rows"], strict=True):
            assert current == {**previous, "analysis_revision_id": saved["id"]}
    assert bool(saved["config"]["backgrounds"]) == (mode == "confirmed")


def test_cohort_preserves_masks_exclusions_and_values_but_never_auto_reviews(tmp_path, monkeypatch):
    client, app, settings, wid, body, originals = setup_cohort(tmp_path)
    def forbid_detection(*args, **kwargs):
        raise AssertionError("cohort must reuse original masks")
    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", forbid_detection)
    path = f"/v1/workspaces/{wid}/region-cohorts"
    queued = client.post(path, json=body, headers=HEADERS)
    assert queued.status_code == 202, queued.text
    assert client.post(path, json=body, headers=HEADERS).json() == queued.json()
    report = finish_analysis(app, settings)
    assert report["field_failures"] == []
    rid = queued.json()["revision_id"]
    saved = app.state.store.one(revisions, id=rid)
    assert saved["reviewed"] is False and saved["review_record"] is None
    for fid, original in originals.items():
        assert report["field_masks"][fid]["mask_sha256"] == original["field_masks"][fid]["mask_sha256"]
        assert report["field_masks"][fid]["mask_revision_id"] == original["field_masks"][fid]["mask_revision_id"]
        for current, previous in zip(report["field_tables"][fid]["rows"], original["field_tables"][fid]["rows"], strict=True):
            assert current == {**previous, "analysis_revision_id": rid}
        assert saved["config"]["field_snapshot"][fid]["metadata"]["experimental_unit"] is None
        assert saved["config"]["cohort_sources"][fid]["revision_id"] == original["revision_id"]
    assert report["exclusions"] == originals[body["sources"][0]["field_id"]]["exclusions"]
    provenance = read_json(app.state.store.safe_path(saved["result_dir"], "provenance.json"))
    assert provenance["detector_executed"] is False and provenance["cohort_sources"] == saved["config"]["cohort_sources"]
    for entry in provenance["fields"].values():
        assert entry["history"][-1]["operation"] == "cohort_assembly"
    assert client.post(f"/v1/revisions/{rid}/review", json={}, headers=HEADERS).status_code == 200
    assert app.state.store.one(revisions, id=rid)["reviewed"] is True


def test_cohort_cannot_omit_fields_or_use_stale_metadata_or_cross_ownership(tmp_path):
    client, app, _, wid, body, _ = setup_cohort(tmp_path)
    path = f"/v1/workspaces/{wid}/region-cohorts"
    missing = copy.deepcopy(body)
    removed = missing["sources"].pop()["field_id"]
    del missing["metadata"][removed]
    assert client.post(path, json=missing, headers=HEADERS).json()["detail"] == "cohort_all_workspace_fields_required"
    assert client.post(path, json={**body, "metadata": {}}, headers=HEADERS).status_code == 422
    stale = {**body, "expected_active_revision_id": body["sources"][0]["revision_id"]}
    assert client.post(path, json=stale, headers=HEADERS).json()["detail"] == "stale_revision"
    stranger = TestClient(app)
    stranger.post("/v1/invitations/redeem", json={"token": app.state.store.invite()}, headers=HEADERS)
    assert stranger.post(path, json=body, headers=HEADERS).status_code == 404
    assert len(app.state.store.rows(jobs, workspace_id=wid)) == 2


@pytest.mark.parametrize("own_word", [0, -1])
def test_the_word_for_one_image_is_not_said_to_stand_in_all_files(tmp_path, monkeypatch, own_word):
    client, app, _, wid, body, _ = setup_cohort(tmp_path, nuclear=True, monkeypatch=monkeypatch)
    with app.state.store.transaction() as conn:
        for index, source in enumerate(sorted(body["sources"], key=lambda one: one["field_id"])):  # as the endpoint reads them
            config = copy.deepcopy(conn.execute(revisions.select().where(revisions.c.id == source["revision_id"])).mappings().one()["config"])
            config["recipe"]["nuclear_role_source"] = "user_selected_role" if index == own_word % len(body["sources"]) else "recorded_stain"
            conn.execute(update(revisions).where(revisions.c.id == source["revision_id"]).values(config=config))
    made = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert made.status_code == 202, made.text
    assert app.state.store.one(revisions, id=made.json()["revision_id"])["config"]["recipe"]["nuclear_role_source"] == "user_selected_role"


def test_a_set_with_a_guess_does_not_say_that_a_person_chose(tmp_path, monkeypatch):
    client, app, _, wid, body, _ = setup_cohort(tmp_path, nuclear=True, monkeypatch=monkeypatch)
    with app.state.store.transaction() as conn:
        for source, word in zip(body["sources"], itertools.cycle((None, "image"))):
            config = copy.deepcopy(conn.execute(revisions.select().where(revisions.c.id == source["revision_id"])).mappings().one()["config"])
            config["recipe"]["nuclear_role_source"] = "user_selected_role"
            config.update({"nuclear_roles": {source["field_id"]: word}} if word else {})
            conn.execute(update(revisions).where(revisions.c.id == source["revision_id"]).values(config=config))
    made = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert made.status_code == 202, made.text
    config = app.state.store.one(revisions, id=made.json()["revision_id"])["config"]
    assert set(config["nuclear_roles"].values()) == {"image"} and len(config["nuclear_roles"]) < len(body["sources"])
    # The recipe has no value that an earlier version, or a computer of the cloud that still has it, does not know.
    source = config["recipe"]["nuclear_role_source"]
    assert source == "user_selected_role" and role_evidence(source, config) == "automatic_role"
    names = {**config, "nuclear_roles": dict.fromkeys(config["field_ids"], "name")}
    assert role_evidence(source, names) == "recorded_name" and role_evidence("recorded_stain", names) == "recorded_stain"
    assert role_evidence(source, {**config, "nuclear_roles": {}}) == source


def test_cohort_refuses_mismatched_source_recipes(tmp_path):
    client, app, _, wid, body, _ = setup_cohort(tmp_path)
    source = app.state.store.one(revisions, id=body["sources"][0]["revision_id"])
    config = copy.deepcopy(source["config"])
    config["recipe"]["label"] = "Different biological region definition"
    with app.state.store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == source["id"]).values(config=config))
    response = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert response.status_code == 409 and response.json()["detail"] == "cohort_recipe_mismatch"


def test_another_stain_in_one_image_leaves_it_out_of_the_results_that_read_it_and_of_no_other(tmp_path):
    client, app, settings, wid, body, _ = setup_cohort(tmp_path, exclude=False)
    ids = sorted(source["field_id"] for source in body["sources"])
    for entry, stain in zip(body["sources"], ("NPM1", "EdU"), strict=True):
        source = app.state.store.one(revisions, id=entry["revision_id"])
        config = copy.deepcopy(source["config"])
        info = config["field_snapshot"][entry["field_id"]]["image_info"]
        info["channels"][0].update(stain=stain, label=stain)
        name = info["channels"][0]["channel_id"]
        with app.state.store.transaction() as conn:
            conn.execute(update(revisions).where(revisions.c.id == source["id"]).values(config=config))
            conn.execute(update(fields).where(fields.c.id == entry["field_id"]).values(image_info=info))
        path = app.state.store.safe_path(source["result_dir"], "measurements.json")
        saved = read_json(path)
        saved["field_tables"][entry["field_id"]]["channel_provenance"][0]["channel"].update(stain=stain, label=stain)
        path.write_text(json.dumps(saved), encoding="utf-8")
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert queued.status_code == 202, queued.text
    report = finish_analysis(app, settings)
    assert report["field_failures"] == []
    snapshot = app.state.store.one(revisions, id=queued.json()["revision_id"])["config"]["field_snapshot"]
    shown = {}
    for metric in ("mean", "area_px"):
        shown[metric] = describe_regions(report, snapshot, {"mode": "descriptive", "selection": {
            "source": "region", "region_set_id": report["recipe"]["region_set_id"], "metric": metric, "channel_id": name if metric == "mean" else None}})
    assert [field["field_id"] for field in shown["area_px"]["source_fields"]] == ids and "other_stains" not in shown["area_px"]
    (own,), (other,) = shown["mean"]["source_fields"], shown["mean"]["other_stains"]
    stains = {source["field_id"]: stain for source, stain in zip(body["sources"], ("NPM1", "EdU"), strict=True)}
    # One image each: the stain of the first one on the screen, whatever the IDs of the images.
    first, second = (source["field_id"] for source in body["sources"])
    assert report["image_order"] == [first, second]
    assert own["field_id"] == first and other == {"channel_id": name, "stain": stains[second], "field_ids": [second]}


def test_nuclei_under_two_ids_are_one_set_and_every_image_keeps_its_own(tmp_path, monkeypatch):
    """The files of one day call their colours CH1, those of another DAPI: the nuclei of both are compared, with nothing measured again."""
    client, app, settings, wid, body, originals = setup_cohort(tmp_path, nuclear=True, monkeypatch=monkeypatch, stains=("DAPI", "Hoechst"), names=("ch1", "dapi"))
    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", lambda *a, **kw: pytest.fail("cohort reran detector"))
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert queued.status_code == 202, queued.text
    report = finish_analysis(app, settings)
    assert report["field_failures"] == []
    config = app.state.store.one(revisions, id=queued.json()["revision_id"])["config"]
    first, second = (source["field_id"] for source in body["sources"])
    names, shown = {first: "ch1", second: "dapi"}, config["recipe"]["defining_channel_id"]
    assert config["nuclear_channels"] == report["nuclear_channels"] == {fid: name for fid, name in names.items() if name != shown} and len(config["nuclear_channels"]) == 1
    for fid, original in originals.items():
        assert [row["channel_id"] for row in report["field_tables"][fid]["rows"]] == [names[fid]] == [report["field_tables"][fid]["region_set"]["defining_channel_id"]]
        assert [{**row, "analysis_revision_id": ""} for row in report["field_tables"][fid]["rows"]] == [{**row, "analysis_revision_id": ""} for row in original["field_tables"][fid]["rows"]]
    for metric in ("area_px", "mean", "integrated"):
        result = describe_regions(report, config["field_snapshot"], {"mode": "descriptive", "selection": {
            "source": "region", "region_set_id": "nuclei", "metric": metric, "channel_id": None if metric == "area_px" else shown}})
        assert {field["field_id"] for field in result["source_fields"]} == {first, second} and "other_stains" not in result
        assert {row["field_id"]: row["channel_id"] for row in result["plot_data"]} == {row["field_id"]: None if metric == "area_px" else names[row["field_id"]] for row in result["plot_data"]}
    # Whichever of the two IDs is asked for, it is that of the nuclei: no other image holds it for something else.
    selection = {"source": "region", "region_set_id": "nuclei", "metric": "mean"}
    one, other = (describe_regions(report, config["field_snapshot"], {"mode": "descriptive", "selection": {**selection, "channel_id": name}}) for name in ("ch1", "dapi"))
    assert one["plot_data"] == other["plot_data"] and len(one["source_fields"]) == 2 and {field["nuclear_stain"] for field in one["source_fields"]} == {"DAPI", "Hoechst"}
    # Another edit of the set keeps what it knows.
    changed = {**body["metadata"][first], "sample": "s"}
    assert client.post(f"/v1/revisions/{queued.json()['revision_id']}/region-metadata", json={"fields": {first: changed}}, headers=HEADERS).status_code == 202
    assert finish_analysis(app, settings)["nuclear_channels"] == report["nuclear_channels"]


def test_images_with_two_stains_of_the_nuclei_are_compared_and_the_figure_names_both(tmp_path, monkeypatch):
    client, app, settings, wid, body, _ = setup_cohort(tmp_path, nuclear=True, monkeypatch=monkeypatch, stains=("DAPI", "Hoechst 33342"))
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert queued.status_code == 202, queued.text
    report = finish_analysis(app, settings)
    assert report["field_failures"] == [] and len(report["field_tables"]) == 2
    snapshot = app.state.store.one(revisions, id=queued.json()["revision_id"])["config"]["field_snapshot"]
    for metric in ("mean", "area_px"):
        selection = {"source": "region", "region_set_id": "nuclei", "metric": metric, "channel_id": "ch1" if metric == "mean" else None}
        result = describe_regions(report, snapshot, {"mode": "descriptive", "selection": selection})
        assert result["counts"]["input_fields"] == 2
    assert _nuclear_stains(result) == ["Nuclei were outlined on DAPI or Hoechst 33342, whichever the image had."]
    assert _nuclear_stains({"source_fields": result["source_fields"][:1]}) == []


def test_cohort_names_unresolved_nuclear_compartments(tmp_path, monkeypatch):
    client, app, _, wid, body, _ = setup_cohort(tmp_path)
    for entry in body["sources"]:
        source = app.state.store.one(revisions, id=entry["revision_id"])
        config = copy.deepcopy(source["config"])
        config["recipe"]["source"] = "fiji_nuclear_compartment"
        with app.state.store.transaction() as conn:
            conn.execute(update(revisions).where(revisions.c.id == source["id"]).values(config=config))
    # The compartment recipe is only simulated here; its report policy is covered elsewhere.
    monkeypatch.setattr("cytellect_api.region_cohorts.validate_region_report_policy", lambda report, config: None)
    response = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    # Provenance without per-nucleus nucleolar states fails closed, under its own name.
    assert response.status_code == 409 and response.json()["detail"] == "cohort_compartments_unresolved"


@pytest.mark.parametrize("name", ["measurements.json", "provenance.json"])
def test_cohort_source_change_after_queue_is_visible_failure_and_blocks_review(tmp_path, name):
    client, app, settings, wid, body, _ = setup_cohort(tmp_path)
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert queued.status_code == 202, queued.text
    source = app.state.store.one(revisions, id=body["sources"][0]["revision_id"])
    path = app.state.store.safe_path(source["result_dir"], name)
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    report = finish_analysis(app, settings)
    assert report["field_failures"] == [{"field_id": body["sources"][0]["field_id"], "reason": "cohort_source_changed"}]
    assert client.post(f"/v1/revisions/{queued.json()['revision_id']}/review", json={}, headers=HEADERS).status_code == 409


@pytest.mark.parametrize("nuclear,names", [(False, ("ch1", "ch1")), (True, ("ch1", "ch1")), (True, ("ch1", "dapi"))])
def test_cohort_bundle_replays_pinned_masks_and_preserves_sources_without_redetection(tmp_path, monkeypatch, nuclear, names):
    from cytellect_analysis.region_exports import build_region_bundle, replay_region_bundle
    client, app, settings, wid, body, _ = setup_cohort(tmp_path, nuclear=nuclear, monkeypatch=monkeypatch, names=names)
    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", lambda *a, **kw: pytest.fail("cohort reran detector"))
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    report = finish_analysis(app, settings)
    store = app.state.store
    saved = store.one(revisions, id=queued.json()["revision_id"])
    assert report["field_failures"] == []
    root = store.safe_path(saved["result_dir"])
    output = tmp_path / "export"
    build_region_bundle(output, config=saved["config"], report=report,
        provenance=read_json(root / "provenance.json"),
        mask_files={fid: root / fid / "labels.npy" for fid in report["field_masks"]},
        raw_files=[(f"{fid}/{slot}.tif", store.safe_path("workspaces", wid, "fields", fid, f"{slot}.tif"))
                   for fid, field in saved["config"]["field_snapshot"].items()
                   for slot in field["image_info"]["inputs"]], include_raw=True)
    def forbid_detection(*args, **kwargs):
        raise AssertionError("cohort replay must use canonical masks")
    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", forbid_detection)
    bundle = unpacked(output)
    result = replay_region_bundle(bundle, bundle / "raw", tmp_path / "replay")
    assert result["matched_saved_measurements"]
    assert read_json(tmp_path / "replay" / "measurements.json")["field_tables"] == report["field_tables"]
    assert read_json(bundle / "revision.json")["config"]["cohort_sources"] == saved["config"]["cohort_sources"]
    assert read_json(bundle / "provenance.json")["cohort_sources"] == saved["config"]["cohort_sources"]


def test_cohort_metadata_child_reuses_all_masks_and_source_history(tmp_path):
    client, app, settings, wid, body, _ = setup_cohort(tmp_path)
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    before = finish_analysis(app, settings)
    fid = body["sources"][0]["field_id"]
    changed = {**body["metadata"][fid], "experimental_unit": "explicit-unit", "sample": "explicit-sample"}
    response = client.post(f"/v1/revisions/{queued.json()['revision_id']}/region-metadata",
                           json={"fields": {fid: changed}}, headers=HEADERS)
    assert response.status_code == 202, response.text
    after = finish_analysis(app, settings)
    assert after["field_failures"] == [] and after["field_masks"] == before["field_masks"]
    saved = app.state.store.one(revisions, id=response.json()["revision_id"])
    assert saved["reviewed"] is False
    assert saved["config"]["cohort_sources"]
    assert saved["config"]["field_snapshot"][fid]["metadata"]["experimental_unit"] == "explicit-unit"
    history = read_json(app.state.store.safe_path(saved["result_dir"], "provenance.json"))["fields"][fid]["history"]
    assert [item["operation"] for item in history][-2:] == ["cohort_assembly", "metadata"]
