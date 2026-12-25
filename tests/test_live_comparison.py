"""The comparison answered at once: the same numbers as a saved one, with nothing stored and no job."""
import pytest
from cytellect_analysis.region_exports import replay_region_bundle
from cytellect_api import live_comparison
from cytellect_api.db import fields, jobs, revisions
from cytellect_api.storage import read_json
from cytellect_worker.main import process_one
from fastapi.testclient import TestClient
from sqlalchemy import update
from test_api_worker import HEADERS, authenticated
from test_region_comparison_api import comparison_request, reviewed_units

SELECTION = {**comparison_request()["selection"], "metric": "mean"}
POSITIVE = {"source": "field-summary", "region_set_id": "objects", "metric": "positive_count",
            "positivity": {"gate_protocol": "positive-nuclei/1.0.0", "channel_id": "marker", "shift": 0}}


@pytest.fixture(scope="module")
def experiment(tmp_path_factory):
    client, app, settings = authenticated(tmp_path_factory.mktemp("live"))
    wid, rid, fids = reviewed_units(client, app, settings)
    return client, app, settings, wid, rid, fids


def layout(fids, groups="AABB", units="1234", **more):
    """The experiment as the screen has it: a letter and a number for each image, or a blank where it is not known."""
    return {"version": "2.0.0", "control_group_id": "A", "groups": [{"id": name, "label": name} for name in "AB"],
            "units": [{"id": f"u{name}", "label": f"culture {name}"} for name in sorted(set(units) - {" "})],
            "fields": {fid: {"group_id": group.strip() or None, "unit_id": f"u{unit}" if unit != " " else None}
                       for fid, group, unit in zip(fids, groups, units, strict=True)}, **more}


def images(rid, fids):
    return [{"field_id": fid, "revision_id": rid} for fid in fids]


def measure(**more):
    return {"selection": SELECTION, "p_from": 2, **more}


def live(experiment, *measures, design=None, results=None, status=200, **more):
    client, _, _, wid, rid, fids = experiment
    response = client.post(f"/v1/workspaces/{wid}/live-comparison", headers=HEADERS,
                           json={"experiment": design or layout(fids), "images": results or images(rid, fids),
                                 "measures": list(measures) or [measure()], **more})
    assert response.status_code == status, response.text
    return response.json()


def same(answer, saved):
    """Everything the screen has is in the saved result, with the same values."""
    for key in ("comparisons", "counts", "means"):
        assert answer[key] == [{name: row[name] for name in shown} for shown, row in zip(answer[key], saved[key], strict=True)], key
    for key in ("p_value", "notes"):
        assert answer[key] == saved[key], key
    assert (answer["omnibus"] is None) == (saved["omnibus"] is None)


def test_the_answer_is_the_one_a_saved_comparison_has(experiment):
    client, app, settings, wid, rid, fids = experiment
    before = [app.state.store.rows(table, workspace_id=wid) for table in (jobs, revisions)]
    whole = live(experiment)
    answer = whole["comparisons"][0]
    assert whole["groups"] == [{"condition": name, "group_id": name, "level_id": None} for name in "AB"]
    assert [app.state.store.rows(table, workspace_id=wid) for table in (jobs, revisions)] == before
    # The specification that comes back is the request that keeps this figure.
    job = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=answer["spec"]).json()["job_id"]
    process_one(app.state.store, settings)
    saved = client.get(f"/v1/jobs/{job}/common-statistics").json()
    same(answer, saved)
    assert answer["spec"] == saved["spec"]
    assert [(row["condition"], row["value"]) for row in answer["units"]] == [(row["condition"], row["value"]) for row in saved["unit_summary"]]
    shown = answer["points"]
    assert sorted((answer["images"][image], region, value) for image, region, value in zip(shown["image"], shown["region"], shown["value"], strict=True)) \
        == sorted((row["field_id"], row["region_id"], row["value"]) for row in saved["plot_data"])


def test_moving_an_image_changes_the_figure_at_once(experiment):
    *_, rid, fids = experiment
    moved = live(experiment, design=layout(fids, "ABBB"))["comparisons"][0]
    assert [(row["condition"], row["experimental_units"]) for row in moved["counts"]] == [("A", 1), ("B", 3)]
    assert moved["p_value"]["shown"] is False and moved["left_out"] == [{"condition": "A", "units": 1, "needed": 1}]
    # The same culture in both groups makes pairs, and an image without a group is not shown.
    assert live(experiment, design=layout(fids, units="1212"))["comparisons"][0]["spec"]["design"]["kind"] == "paired"
    alone = live(experiment, design=layout(fids, "AAB "))["comparisons"][0]
    assert fids[3] not in alone["images"] and len(alone["units"]) == 3


def measured_anew(experiment, fids, mode, version):
    """The same outlines measured in another way, as the workspace does after a detection."""
    client, app, settings, wid, rid, _ = experiment
    response = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json={
        "field_ids": list(fids), "recipe": app.state.store.one(revisions, id=rid)["config"]["recipe"], "backgrounds": {}, "measurement": {"version": version, "mode": mode}})
    assert response.status_code == 202, response.text
    process_one(app.state.store, settings)
    return response.json()["revision_id"]


def test_the_brightness_is_above_the_background_where_every_image_has_one(experiment):
    fids = experiment[-1]
    outlined = live(experiment)["comparisons"][0]
    assert outlined["brightness"] == {"basis": "above_background", "without_background": [], "exposure_ms": None}
    assert [row["value"] for row in outlined["units"]] == [2, 4, 5, 7] and not any(row["other_settings"] for row in outlined["units"])
    raw = measured_anew(experiment, fids, "raw_intensity", "1.1.0")
    answer = live(experiment, results=images(raw, fids))
    assert [row["value"] for row in answer["comparisons"][0]["units"]] == [12, 14, 15, 17] and answer["without_result"] == []
    assert answer["comparisons"][0]["brightness"] == {"basis": "as_recorded", "without_background": sorted(fids), "exposure_ms": None}
    # One image measured in another way than the others is named, not mixed with them.
    mixed = live(experiment, results=[*images(raw, fids)[:3], *images(experiment[4], fids)[3:]])
    assert mixed["without_result"] == [fids[3]] and len(mixed["comparisons"][0]["units"]) == 3
    # Whether the background is subtracted is not asked for.
    assert live(experiment, measure(selection={**SELECTION, "metric": "mean_corrected"}), status=422)["detail"] == "live_comparison_unsupported"


def test_positive_nuclei_come_with_their_limits_and_the_slider_reads_nothing_again(experiment, monkeypatch, tmp_path):
    client, app, settings, wid, rid, fids = experiment
    read = []
    monkeypatch.setattr(live_comparison, "read_json", lambda path: read.append(path) or read_json(path))
    positive = measure(selection=POSITIVE)
    found = live(experiment, positive)["comparisons"][0]
    decided = found["positive"]
    assert len(read) == 1 and found["brightness"]["basis"] == "above_background" and decided["shift"] == 0
    # Four cultures with one nucleus each: none of them divides, and the brightest is no brighter than the limit.
    assert [(own["unit"], own["conditions"], own["nuclei"], own["divided"], sum(own["counts"])) for own in decided["units"]] == [
        (f"culture {number}", [group], 1, False, 1) for number, group in zip("1234", "AABB", strict=True)]
    assert len(decided["axis"]["edges"]) == len(decided["units"][0]["counts"]) + 1 and [note["code"] for note in found["notes"]] == ["no_variation", "one_population"]
    lower = {**POSITIVE, "positivity": {**POSITIVE["positivity"], "shift": -2}}
    moved = live(experiment, measure(selection=lower))["comparisons"][0]
    assert len(read) == 1 and moved["positive"]["axis"] == decided["axis"]
    assert all(after["limit"] == pytest.approx(before["limit"] / 4) for before, after in zip(decided["units"], moved["positive"]["units"], strict=True))
    nuclei, limits = moved["positive"]["nuclei"], {own["unit"]: own["limit"] for own in moved["positive"]["units"]}
    brightness = dict(zip(fids, (2, 4, 5, 7), strict=True))
    place = {fid: f"culture {number}" for fid, number in zip(fids, "1234", strict=True)}
    assert nuclei["region"] == [1] * 4 and nuclei["positive"] == [brightness[moved["images"][index]] > limits[place[moved["images"][index]]] for index in nuclei["image"]]
    assert any(nuclei["positive"]) and [row["value"] for row in moved["units"]] == [
        sum(positive for index, positive in zip(nuclei["image"], nuclei["positive"], strict=True) if place[moved["images"][index]] == row["unit"]) for row in moved["units"]]
    # The figure that is kept has the same limits, and lists the nuclei.
    job = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=moved["spec"]).json()["job_id"]
    process_one(app.state.store, settings)
    saved = client.get(f"/v1/jobs/{job}/common-statistics").json()
    same(moved, saved)
    assert [own["limit"] for own in saved["positive"]["units"]] == [own["limit"] for own in moved["positive"]["units"]] and len(saved["nucleus_ledger"]) == 4
    # With the analysis it is written into the ZIP, from which both are calculated again.
    exported = client.post(f"/v1/revisions/{rid}/export?include_raw=true", headers=HEADERS).json()["job_id"]
    process_one(app.state.store, settings)
    bundle = app.state.store.safe_path(app.state.store.one(jobs, id=exported)["result_dir"], "bundle")
    again = replay_region_bundle(bundle, bundle / "raw", tmp_path / "again")
    assert again["matched_saved_measurements"] and again["matched_saved_comparisons"] and len(list(bundle.glob("statistics/*/positive-nuclei.csv"))) == 1
    # Another experiment, or other results, are read; what was read before is not held for ever.
    live(experiment, positive, design=layout(fids, units="1212"))
    assert len(read) == 2


def test_an_animal_matches_groups_only_when_it_holds_both(experiment):
    *_, fids = experiment
    both = live(experiment, design=layout(fids, units="1212", unit="animal"))["comparisons"][0]
    assert both["spec"]["design"]["kind"] == "paired" and both["spec"]["unit"] == "animal"
    # Animal 1 of one group is not animal 1 of the other: the names are alike, the animals are not.
    alike = {**layout(fids, unit="animal"), "units": [{"id": f"u{name}", "label": label} for name, label in zip("1234", "1212", strict=True)]}
    apart = live(experiment, design=alike)["comparisons"][0]
    assert apart["spec"]["design"]["kind"] == "independent"
    assert [row["unit"] for row in apart["units"]] == ["1 · A", "2 · A", "1 · B", "2 · B"]


def test_a_further_difference_gives_every_level_its_own_groups(experiment):
    *_, fids = experiment
    second = {"label": "Cells", "levels": [{"id": "hela", "label": "HeLa"}, {"id": "a549", "label": "A549"}]}
    design = layout(fids, "ABAB", "1111", second=second)
    for index, place in enumerate(design["fields"].values()):
        place["level_id"] = "hela" if index < 2 else "a549"
    answer = live(experiment, design=design)
    assert [group["condition"] for group in answer["groups"]] == ["HeLa · A", "HeLa · B", "A549 · A", "A549 · B"]
    assert answer["comparisons"][0]["spec"]["contrasts"] == [["HeLa · B", "HeLa · A"], ["A549 · B", "A549 · A"]]
    # The researcher asks for the difference between the cell lines instead.
    chosen = live(experiment, design=design, contrasts=[[{"group_id": "A", "level_id": "a549"}, {"group_id": "A", "level_id": "hela"}]])
    assert chosen["comparisons"][0]["spec"]["contrasts"] == [["A549 · A", "HeLa · A"]]


def test_images_without_any_group_are_shown_and_not_compared(experiment):
    *_, fids = experiment
    answer = live(experiment, design=layout(fids, "    "))
    shown = answer["comparisons"][0]
    assert answer["groups"] == [] and sorted(shown["images"]) == sorted(fids) and shown["comparisons"] == []
    assert shown["p_value"] == {"shown": False, "reason": "one_group", "from_two": False}


def test_several_measures_in_one_answer(experiment):
    signal, area, no_scale = (live(experiment, measure(), measure(selection={**SELECTION, "metric": "area_px", "channel_id": None}),
                                  measure(selection={**SELECTION, "metric": "area_um2", "channel_id": None}))["comparisons"])
    assert (signal["measured_in"], area["measured_in"]) == ("a.u.", "pixel²") and {row["value"] for row in area["units"]} == {4}
    # Without a pixel size there is no area in µm²: this measure says so and the others are answered.
    assert no_scale == "no_valid_selected_measurements"


def test_a_corrected_pixel_size_counts_from_the_next_answer(experiment):
    _, app, _, _, _, fids = experiment
    area = measure(selection={**SELECTION, "metric": "area_um2", "channel_id": None})
    store, saved = app.state.store, {}
    with store.transaction() as conn:
        for fid in fids:
            info = saved[fid] = store.one(fields, id=fid)["image_info"]
            conn.execute(update(fields).where(fields.c.id == fid).values(
                image_info={**info, "calibration": {"pixel_size_x_um": .5, "pixel_size_y_um": .5, "source": "entered"}}))
    try:
        assert {row["value"] for row in live(experiment, area)["comparisons"][0]["units"]} == {1}
    finally:
        with store.transaction() as conn:
            for fid, info in saved.items():
                conn.execute(update(fields).where(fields.c.id == fid).values(image_info=info))


def test_only_the_owners_results_are_read(experiment):
    client, app, settings, wid, rid, fids = experiment
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    body = {"experiment": layout(fids), "images": images(rid, fids), "measures": [measure()]}
    assert foreign.post(f"/v1/workspaces/{wid}/live-comparison", headers=HEADERS, json=body).status_code == 404
    other = foreign.post("/v1/workspaces", headers=HEADERS, json={"title": "Another"}).json()["id"]
    assert foreign.post(f"/v1/workspaces/{other}/live-comparison", headers=HEADERS, json=body).status_code == 404
    live(experiment, results=[{**images(rid, fids)[0], "field_id": "nothing"}], status=404)
    live(experiment, results=[images(rid, fids)[0]] * 2, status=422)


def test_a_measure_that_needs_the_outlines_is_left_to_the_statistics_job(experiment):
    assert live(experiment, measure(selection={**SELECTION, "region_set_id": "nuclei", "metric": "circularity", "channel_id": None}),
                status=422)["detail"] == "live_comparison_unsupported"


def test_an_image_whose_detection_failed_is_named(experiment):
    _, app, _, wid, rid, fids = experiment
    store = app.state.store
    unfinished = {**store.one(revisions, id=rid), "id": "unfinished", "state": "failed", "result_dir": None}
    with store.transaction() as conn:
        conn.execute(revisions.insert().values(**unfinished))
    results = images(rid, fids)
    answer = live(experiment, results=[*results[:3], {**results[3], "revision_id": "unfinished"}])
    assert answer["without_result"] == [fids[3]] and len(answer["comparisons"][0]["units"]) == 3
