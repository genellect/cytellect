"""The comparison answered at once: the same numbers as a saved one, with nothing stored and no job."""
import pytest
from cytellect_analysis import descriptive
from cytellect_analysis.region_exports import replay_region_bundle
from cytellect_analysis.region_measurement_v2 import region_table_from_json
from cytellect_api import live_comparison
from cytellect_api.db import fields, jobs, revisions
from cytellect_api.live_tables import LiveTables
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


@pytest.fixture(autouse=True)
def nothing_read_before(experiment):
    """Each test begins as after a start of the service: some of them write other numbers under the name of one result."""
    if (tables := getattr(experiment[1].state, "live_tables", None)) is not None:
        tables.clear()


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
    assert [(note["code"], note["conditions"]) for note in moved["notes"]] == [("units_needed", ["A"])]
    # The same culture in both groups makes pairs, and an image without a group is not shown.
    assert live(experiment, design=layout(fids, units="1212"))["comparisons"][0]["spec"]["design"]["kind"] == "paired"
    alone = live(experiment, design=layout(fids, "AAB "))["comparisons"][0]
    assert fids[3] not in alone["images"] and len(alone["units"]) == 3


def measured_anew(experiment, fids, mode, version, **more):
    """The same outlines measured in another way, as the workspace does after a detection."""
    client, app, settings, wid, rid, _ = experiment
    response = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json={
        "field_ids": list(fids), "recipe": app.state.store.one(revisions, id=rid)["config"]["recipe"], "backgrounds": {}, "measurement": {"version": version, "mode": mode}, **more})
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
    assert mixed["measured_otherwise"] == [fids[3]] and mixed["without_result"] == [] and len(mixed["comparisons"][0]["units"]) == 3
    # Whether the background is subtracted is not asked for.
    assert live(experiment, measure(selection={**SELECTION, "metric": "mean_corrected"}))["comparisons"] == ["live_comparison_unsupported"]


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
    assert {"positive-limits.csv", "positive-nuclei.csv"} <= set(saved["figure"]["source_files"])
    assert {name: client.get(f"/v1/jobs/{job}/files/{name}").status_code for name in saved["figure"]["source_files"]} == dict.fromkeys(saved["figure"]["source_files"], 200)
    # With the analysis it is written into the ZIP, from which both are calculated again.
    exported = client.post(f"/v1/revisions/{rid}/export?include_raw=true", headers=HEADERS).json()["job_id"]
    process_one(app.state.store, settings)
    bundle = app.state.store.safe_path(app.state.store.one(jobs, id=exported)["result_dir"], "bundle")
    again = replay_region_bundle(bundle, bundle / "raw", tmp_path / "again")
    assert again["matched_saved_measurements"] and again["matched_saved_comparisons"] and len(list(bundle.glob("statistics/*/positive-nuclei.csv"))) == 1
    # Another experiment is made of the same tables.
    live(experiment, positive, design=layout(fids, units="1212"))
    assert len(read) == 1


def test_after_a_correction_only_the_image_that_was_corrected_is_read(experiment, monkeypatch):
    """The other images are used as they were read and checked, for every measure, and the numbers are those of a first reading."""
    _, app, _, _, rid, fids = experiment
    read, checked = [], []
    monkeypatch.setattr(live_comparison, "read_json", lambda path: read.append(path) or read_json(path))
    monkeypatch.setattr(descriptive, "region_table_from_json", lambda text: checked.append(text) or region_table_from_json(text))
    results = [{"field_id": fid, "revision_id": copied(experiment, f"own-{index}")} for index, fid in enumerate(fids)]
    area = measure(selection={**SELECTION, "metric": "area_px", "channel_id": None})
    before = live(experiment, measure(), area, results=results)
    assert (len(read), len(checked)) == (4, 4)
    corrected = [*results[:3], {**results[3], "revision_id": copied(experiment, "corrected")}]
    after = live(experiment, measure(), area, measure(selection=POSITIVE), results=corrected)
    assert (len(read), len(checked)) == (5, 5) and after["comparisons"][:2] == before["comparisons"]
    app.state.live_tables.clear()
    assert live(experiment, measure(), area, measure(selection=POSITIVE), results=corrected) == after and len(checked) == 9


def test_the_tables_that_were_not_used_for_longest_go_first():
    tables, read = LiveTables(), []
    tables.MOST_ROWS = 5

    def report(name, rows=2):
        return tables.report({"id": name, "result_dir": "d"}, "f", None, "live", lambda: read.append(name) or {
            "protocol_version": "3.0.0", "field_tables": {"f": {"calibration": None, "rows": [{"region_id": at} for at in range(rows)]}} if rows else {}})
    for name in ("a", "b", "a", "c", "a", "b"):
        assert report(name)["field_tables"]["f"]["rows"][0] == {"region_id": 0, "analysis_revision_id": "live"}
    assert read == ["a", "b", "c", "b"]
    # One that is larger than all is held as well: it is the one that is looked at. An image without a table is asked for again.
    report("large", 9), report("large", 9), report("gone", 0), report("gone", 0)
    assert read[4:] == ["large", "gone", "gone"]


def copied(experiment, name, **config):
    """The same result under another name, as if it had been made with another configuration."""
    _, app, _, _, rid, _ = experiment
    store = app.state.store
    own = store.one(revisions, id=rid)
    with store.transaction() as conn:
        conn.execute(revisions.insert().values(**{**own, "id": name, "config": {**own["config"], **config}}))
    return name


def test_images_that_were_detected_with_other_settings_are_named_and_not_compared(experiment):
    _, app, _, _, rid, fids = experiment
    recipe = app.state.store.one(revisions, id=rid)["config"]["recipe"]
    other = copied(experiment, "other-settings", recipe={**recipe, "label": "Found with another threshold"})
    answer = live(experiment, results=[*images(rid, fids)[:3], *images(other, fids)[3:]])
    assert answer["measured_otherwise"] == [fids[3]] and answer["without_result"] == [] and len(answer["comparisons"][0]["units"]) == 3
    # Who said which colour shows the nuclei is no setting of the detection.
    said = [copied(experiment, f"said-{source}", recipe={**recipe, "nuclear_role_source": source}) for source in ("recorded_stain", "user_selected_role")]
    assert live(experiment, results=[*images(said[0], fids)[:3], *images(said[1], fids)[3:]])["measured_otherwise"] == []
    # Cells that were found together with the nuclei name the nuclei of their own image: they were all found in one way.
    cells = [copied(experiment, f"cells-{index}", recipe={**recipe, "source": "cellpose_cell", "nuclear_revision_id": f"nuclei-{index}"}) for index in range(4)]
    together = live(experiment, results=[images(cell, fids)[index] for index, cell in enumerate(cells)])
    assert together["measured_otherwise"] == [] and len(together["comparisons"][0]["units"]) == 4


def test_an_image_whose_colours_were_named_since_is_named_and_not_compared(experiment):
    """A saved set of results refuses colours of two meanings: what is shown could not be kept."""
    _, app, _, _, rid, fids = experiment
    own = app.state.store.one(revisions, id=rid)["config"]
    channel = own["field_snapshot"][fids[0]]["image_info"]["channels"][0]["channel_id"]
    later = copied(experiment, "named-since", channel_assignments={"version": 1, "assignments": [{"channel_id": channel, "role": "nuclei"}]})
    answer = live(experiment, results=[*images(rid, fids)[:3], *images(later, fids)[3:]])
    assert answer["measured_otherwise"] == [fids[3]] and len(answer["comparisons"][0]["units"]) == 3
    assert live(experiment, results=images(later, fids))["measured_otherwise"] == []


def test_the_slider_names_the_images_that_are_not_in_the_figure_each_time(experiment, monkeypatch):
    """What was read is held while the limit moves, and with it which images it does not hold."""
    _, app, _, _, rid, fids = experiment
    recipe, read = app.state.store.one(revisions, id=rid)["config"]["recipe"], []
    monkeypatch.setattr(live_comparison, "read_json", lambda path: read.append(path) or read_json(path))
    other = copied(experiment, "found-otherwise", recipe={**recipe, "label": "Found with yet another threshold"})
    with app.state.store.transaction() as conn:
        conn.execute(revisions.insert().values(**{**app.state.store.one(revisions, id=rid), "id": "files-gone", "result_dir": "results/files-gone"}))
    results = [*images(rid, fids)[:2], *images(other, fids)[2:3], *images("files-gone", fids)[3:]]
    answers = [live(experiment, measure(selection={**POSITIVE, "positivity": {**POSITIVE["positivity"], "shift": shift}}), results=results) for shift in (0, 1, -1)]
    assert [(answer["measured_otherwise"], answer["without_result"]) for answer in answers] == [([fids[2]], [fids[3]])] * 3
    assert len({len(answer["comparisons"][0]["units"]) for answer in answers}) == 1 and len(read) == 2  # the two results that are there, once
    # Another image in the figure is read, and is named no more.
    whole = live(experiment, measure(selection=POSITIVE), results=[*results[:2], *images(rid, fids)[2:3], *results[3:]])
    assert (whole["measured_otherwise"], whole["without_result"]) == ([], [fids[3]])


def test_nucleoli_are_left_to_the_statistics_job(experiment):
    _, app, _, _, rid, fids = experiment
    recipe = app.state.store.one(revisions, id=rid)["config"]["recipe"]
    inside = copied(experiment, "nucleoli", recipe={**recipe, "source": "fiji_nuclear_compartment"})
    assert live(experiment, results=images(inside, fids))["comparisons"] == ["live_comparison_unsupported"]


def test_what_the_researcher_took_out_is_not_in_the_figure(experiment):
    fids, mean = experiment[-1], measure(selection={**SELECTION, "metric": "mean"})
    without_cell = measured_anew(experiment, fids, "raw_intensity", "1.1.0", exclusions=[{"field_id": fids[0], "region_id": 1, "reason": "Debris"}])
    answer = live(experiment, mean, results=images(without_cell, fids))["comparisons"][0]
    assert [row["value"] for row in answer["units"]] == [14, 15, 17] and [row["observations"] for row in answer["counts"]] == [1, 2]
    without_image = measured_anew(experiment, fids, "raw_intensity", "1.1.0", exclusions=[{"field_id": fids[3], "region_id": None, "reason": "Out of focus"}])
    assert [row["value"] for row in live(experiment, mean, results=images(without_image, fids))["comparisons"][0]["units"]] == [12, 14, 15]


def test_an_experiment_without_the_other_group_is_drawn_pale(experiment):
    # Only culture 1 holds both groups: what 2 and 3 hold cannot be compared with anything of theirs.
    *_, fids = experiment
    answer = live(experiment, design=layout(fids, "ABAA", "1123"))["comparisons"][0]
    assert [(row["condition"], row["unit"], row["compared"]) for row in answer["units"]] == [
        ("A", "culture 1", True), ("A", "culture 2", False), ("A", "culture 3", False), ("B", "culture 1", True)]
    assert next(note["units"] for note in answer["notes"] if note["code"] == "units_not_compared") == ["culture 2", "culture 3"]


@pytest.mark.parametrize("groups,units", [("ABAA", "1123"), ("ABAB", "1123"), ("AABB", "1234")])
def test_a_line_is_the_mean_of_the_points_that_are_drawn_full(experiment, groups, units):
    """The screen draws ``means`` through the points that are ``compared``; a percentage is of the means in its own row."""
    answer = live(experiment, design=layout(experiment[-1], groups, units))["comparisons"][0]
    full = {group: [row["value"] for row in answer["units"] if row["condition"] == group and row["compared"]] for group in "AB"}
    assert {row["condition"]: row["mean"] for row in answer["means"]} == {group: pytest.approx(sum(own) / len(own)) for group, own in full.items()}
    assert all(row["percent_change"] == pytest.approx(100 * (row["mean_a"] - row["mean_b"]) / row["mean_b"]) for row in answer["changes"])


def test_values_that_were_cut_off_are_counted(experiment, monkeypatch):
    read = live_comparison.read_json

    def cut(path):
        report = read(path)
        for row in report["field_tables"][experiment[-1][1]]["rows"]:
            row["storage_limit_fraction"] = .5
        return report

    monkeypatch.setattr(live_comparison, "read_json", cut)
    answer = live(experiment)["comparisons"][0]
    assert (answer["saturated_observations"], answer["saturated_fields"]) == (1, 1) and len(answer["units"]) == 4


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
    assert answer["groups"] == [{"condition": "All images", "group_id": None, "level_id": None}]
    assert sorted(shown["images"]) == sorted(fids) and shown["comparisons"] == []
    assert shown["p_value"] == {"shown": False, "reason": "one_group", "from_two": False}
    # The cultures that are known count all the same, also of images that the experiment does not name.
    assert [(row["experimental_units"], row["selected_fields"]) for row in shown["counts"]] == [(4, 4)]
    nothing = live(experiment, design={**layout(fids, "    "), "fields": {}})["comparisons"][0]
    assert [(row["experimental_units"], row["selected_fields"]) for row in nothing["counts"]] == [(1, 4)]


def test_what_is_known_of_no_image_yet_does_not_take_the_figure_away(experiment):
    *_, fids = experiment
    second = {"label": "Cells", "levels": [{"id": "hela", "label": "HeLa"}, {"id": "a549", "label": "A549"}]}
    whole, added = live(experiment), live(experiment, design=layout(fids, second=second))
    assert added["groups"] == whole["groups"] and added["comparisons"] == whole["comparisons"]
    # Only the cell lines are known: they are the groups, and no mean is taken over both.
    lines = layout(fids, "    ", second=second)
    for index, place in enumerate(lines["fields"].values()):
        place["level_id"] = "hela" if index < 2 else "a549"
    answer = live(experiment, design=lines)
    assert [group["condition"] for group in answer["groups"]] == ["HeLa", "A549"]
    assert [round(row["mean"], 6) for row in answer["comparisons"][0]["means"]] == [round(row["mean"], 6) for row in whole["comparisons"][0]["means"]]


def test_names_as_long_as_a_design_allows(experiment):
    *_, fids = experiment
    long = {"label": None, "levels": [{"id": "day", "label": "Day " + "3" * 76}]}
    design = layout(fids, second=long)
    design["groups"] = [{"id": name, "label": name * 80} for name in "AB"]
    for place in design["fields"].values():
        place["level_id"] = "day"
    answer = live(experiment, design=design)
    assert [len(group["condition"]) for group in answer["groups"]] == [163, 163]
    assert answer["comparisons"][0]["comparisons"][0]["p_value"] == live(experiment)["comparisons"][0]["comparisons"][0]["p_value"]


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
    outlines = measure(selection={**SELECTION, "region_set_id": "nuclei", "metric": "circularity", "channel_id": None})
    found = live(experiment, measure(), outlines, measure())["comparisons"]
    assert found[1] == "live_comparison_unsupported" and found[0] == found[2] == live(experiment)["comparisons"][0]


def test_an_image_whose_detection_failed_is_named(experiment):
    _, app, _, wid, rid, fids = experiment
    store = app.state.store
    unfinished = {**store.one(revisions, id=rid), "id": "unfinished", "state": "failed", "result_dir": None}
    with store.transaction() as conn:
        conn.execute(revisions.insert().values(**unfinished))
        conn.execute(revisions.insert().values(**{**store.one(revisions, id=rid), "id": "gone", "result_dir": "results/gone"}))
    results = images(rid, fids)
    for name in ("unfinished", "gone"):  # the detection failed, or its files are not there any more
        answer = live(experiment, results=[*results[:3], {**results[3], "revision_id": name}])
        assert answer["without_result"] == [fids[3]] and answer["measured_otherwise"] == [] and len(answer["comparisons"][0]["units"]) == 3
