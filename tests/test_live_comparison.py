"""The comparison answered at once: the same numbers as a saved one, with nothing stored and no job."""
import copy
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pytest
from cytellect_analysis import descriptive
from cytellect_analysis.experiment_comparison_text import acquisition_sentences, methods
from cytellect_analysis.experiment_comparison_text import test_annotations as annotations
from cytellect_analysis.experiment_layout import ExperimentLayout, field_metadata
from cytellect_analysis.publication_figure import observation_noun, screen_figure
from cytellect_analysis.region_exports import replay_region_bundle
from cytellect_analysis.saturation import methods_lines as saturation_lines
from cytellect_analysis.saved_report import table_parts
from cytellect_api import live_comparison
from cytellect_api.db import fields, jobs, revisions
from cytellect_api.live_tables import LiveTables
from cytellect_api.storage import read_json
from fastapi.testclient import TestClient
from kept_child import kept_child, process_one  # noqa: F401
from open_files import answers_close_files  # noqa: F401
from region_bundles import unpacked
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
    # What the screen draws is what the saved figure has: its axis, intervals, colours of the runs, and the texts of its brackets.
    figure = screen_figure(saved)
    assert {key: answer[key] for key in ("axis", "runs", "brackets")} == {key: figure[key] for key in ("axis", "runs", "brackets")}
    assert {row["condition"]: (row["ci_low"], row["ci_high"]) for row in answer["means"]} == {group: own or (None, None) for group, own in figure["intervals"].items()}
    means = [{name: value for name, value in row.items() if name not in ("ci_low", "ci_high")} for row in answer["means"]]
    assert means == [{name: row.get(name) for name in shown} for shown, row in zip(means, saved["means"], strict=True)]
    for key in ("comparisons", "changes", "counts"):
        assert answer[key] == [{name: row.get(name) for name in shown} for shown, row in zip(answer[key], saved[key], strict=True)], key
    for key in ("p_value", "notes"):
        assert answer[key] == saved[key], key
    assert (answer["omnibus"] is None) == (saved["omnibus"] is None)
    # What stands beside the figure is that of the saved one, and nothing of it twice.
    legend, order = answer["legend"], saved["spec"]["conditions"]
    assert len(set(legend)) == len(legend) and legend[1].startswith("We quantified ") and any(sentence.startswith("n = ") for sentence in legend[:4])
    rest = [sentence.rstrip(".") for sentence in (*annotations(saved, order, "value").legend, *acquisition_sentences(saved), *saturation_lines(saved["selection"], order, observation_noun(saved)[1]))]
    assert [sentence.rstrip(".") for sentence in legend if sentence.rstrip(".") in rest] == rest
    assert any(sentence.startswith("Error bars show the 95%") for sentence in legend) == any(row["ci_low"] is not None for row in answer["means"])
    assert [row["condition"] for row in saved["counts"]] == order and (answer["omnibus"] or {}).get("conditions") == (saved["omnibus"] or {}).get("conditions")
    assert len({note["code"] for note in answer["notes"]}) == len(answer["notes"])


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


def of_other_numbers(experiment, change):
    """The images of these fields as another program saved them: ``change`` gives the new pixels by the place of the image, or None. A
    new result is measured from them by the worker."""
    _, app, _, wid, _, fids = experiment
    store = app.state.store
    for place, fid in enumerate(fids):
        info, path = store.one(fields, id=fid)["image_info"], store.safe_path("workspaces", wid, "fields", fid, "channel-marker.npy")
        if (plane := change(place, np.load(path).astype(np.float64))) is not None:
            np.save(path, plane, allow_pickle=False)
            info = {**info, "channel_arrays": {"marker": {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "bytes": path.stat().st_size}}}
            with store.transaction() as conn:
                conn.execute(update(fields).where(fields.c.id == fid).values(image_info=info))
    return measured_anew(experiment, fids, "raw_intensity", "1.1.0")


def fractions(only):
    return lambda place, plane: (plane / 1000).astype(np.float32) if place in only else None


@pytest.mark.parametrize("change,units,reason,words,without", [
    (fractions(range(6)), "123123", None, "Whether pixels are saturated is unknown", ""),
    (fractions((2, 5)), "123123", None, "the groups are compared within the experiments", "AB"),
    (fractions((3, 4, 5)), "123456", "storage_differs", "so that their values can lie on different scales", ""),
    (fractions((3,)), "123123", "storage_differs", "so that their values can lie on different scales", "B"),
    (lambda place, plane: np.where(plane > 10, 65535, 10).astype(np.uint16) if place == 5 else None, "123123", None, "Saturated pixels, which hold the largest value", "")],
    ids=["fractions", "one experiment in fractions", "one group in fractions", "one image in fractions", "saturated"])
def test_images_of_any_type_have_the_same_answer_at_once_and_saved(tmp_path_factory, answers_close_files, change, units, reason, words, without):  # noqa: F811
    """Measured by the worker from their pixels. The numbers, the reasons and the sentences are those of the saved figure, each of
    them stands in its legend, and none twice."""
    client, app, settings = authenticated(tmp_path_factory.mktemp("types"))
    wid, rid, fids = reviewed_units(client, app, settings, values=(200, 230, 185, 260, 280, 235))
    own = (client, app, settings, wid, rid, fids)
    result = of_other_numbers(own, change)
    design = layout(fids, "AAABBB", units)
    answer = live(own, measure(selection={**SELECTION, "metric": "mean"}, p_from=3), design=design, results=images(result, fids))["comparisons"][0]
    assert answer["p_value"]["reason"] == reason and sum(words in sentence for sentence in answer["legend"]) == 1, answer["legend"]
    places = {fid: place.model_dump(mode="json") for fid, place in field_metadata(ExperimentLayout.model_validate(design), fids).items()}
    config = copy.deepcopy(app.state.store.one(revisions, id=result)["config"])
    for fid in fids:
        config["field_snapshot"][fid]["metadata"] = places[fid]
    with app.state.store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == result).values(config=config))
    assert client.post(f"/v1/revisions/{result}/review", headers=HEADERS, json={}).status_code == 200
    response = client.post(f"/v1/revisions/{result}/common-statistics", headers=HEADERS, json=answer["spec"])
    assert response.status_code == 202, response.text
    process_one(app.state.store, settings)
    job = app.state.store.one(jobs, id=response.json()["job_id"])
    assert job["state"] == "succeeded", job["error"]
    same(answer, read_json(app.state.store.files.get(job["result_dir"], "result.json")))
    # A mean of values on different scales is nowhere: not for the screen, and not in the tables.
    assert {row["condition"] for row in answer["means"] if row["mean"] is None} == {*without}
    assert all((row["mean"] is None) == (row["mean_missing_reason"] == "values_on_different_scales") for row in answer["means"])
    if without and reason is None:
        with (app.state.store.files.get(job["result_dir"], "comparisons.csv")).open(encoding="utf-8-sig") as file:
            row, = csv.DictReader(file)
        assert (row["mean_a"], row["mean_b"], row["mean_missing_reason"]) == ("", "", "values_on_different_scales") and float(row["p_value"]) < .05
    figure = app.state.store.files.get(job["result_dir"], "figure-legend.md").read_text(encoding="utf-8")
    # The saved figure says the same, its error bars beside.
    told = answer["legend"][1:]
    assert [figure.count(sentence.rstrip(".")) for sentence in told] == [1] * len(told) and figure.startswith(f"**{answer['legend'][0]}**")
    # Nothing stays open after an error either: with a result that is not there, and with a measure that has no value.
    live(own, design=design, results=images("nothing", fids), status=404)
    assert isinstance(live(own, measure(selection={**SELECTION, "metric": "area_um2", "channel_id": None}), design=design, results=images(result, fids))["comparisons"][0], str)


def recorded(app, name, rid, fids, metadata, gains):
    """The result ``rid`` under another name, as if the images had been placed so and their files recorded these gains, which nothing makes up for."""
    store = app.state.store
    own = store.one(revisions, id=rid)
    config = copy.deepcopy(own["config"])
    with store.transaction() as conn:
        for fid, gain in zip(fids, gains, strict=True):
            info = {**store.one(fields, id=fid)["image_info"], "acquisition": {"version": "acquisition-record/1.0.0", "channels": {"marker": {"gain": gain}}}}
            conn.execute(update(fields).where(fields.c.id == fid).values(image_info=info))
            config["field_snapshot"][fid].update(image_info=info, metadata=metadata[fid].model_dump(mode="json"))
        conn.execute(revisions.insert().values(**{**own, "id": name, "config": config}))


def test_random_experiments_have_the_same_answer_at_once_and_saved(tmp_path_factory):
    """Up to three groups in up to six experiments or animals with gaps, some images with a higher gain, of a brightness:
    the numbers, the reasons, the lines and the sentences are those of the statistics job."""
    client, app, settings = authenticated(tmp_path_factory.mktemp("random"))
    rng, seen = np.random.default_rng(417), Counter()
    wid, rid, fids = reviewed_units(client, app, settings, values=[int(value) for value in rng.integers(40, 160, 18)])
    for number in range(14):
        groups, longer = "ABC"[:int(rng.integers(2, 4))], float(rng.choice([1, 1.04, 2]))
        places = [(group, unit) for unit in range(18 // len(groups)) for group in groups]
        fields_ = {fid: {"group_id": group if rng.random() < .93 else None, "unit_id": f"u{unit}" if rng.random() < .95 else None} for fid, (group, unit) in zip(fids, places, strict=True)}
        design = {"version": "2.0.0", "control_group_id": "A", "unit": str(rng.choice(["run", "run", "animal"])), "groups": [{"id": name, "label": name} for name in groups],
                  "units": [{"id": f"u{unit}", "label": f"Rep {unit}"} for unit in range(9)], "fields": fields_}
        name = f"random-{number}"
        recorded(app, name, rid, fids, field_metadata(ExperimentLayout.model_validate(design), fids),
                 [100.0 * (longer if group == "B" and (longer < 2 or unit < number % 3) else 1) for group, unit in places])
        selection = {**SELECTION, "metric": "mean"}
        answer = live((client, app, settings, wid, rid, fids), measure(selection=selection, p_from=int(rng.choice([2, 3])), method=str(rng.choice(["automatic", "automatic", "rank"]))),
                      design=design, results=images(name, fids))["comparisons"][0]
        response = client.post(f"/v1/revisions/{name}/common-statistics", headers=HEADERS, json=answer["spec"])
        assert response.status_code == 202, response.text
        process_one(app.state.store, settings)
        job = app.state.store.one(jobs, id=response.json()["job_id"])
        assert job["state"] == "succeeded", (number, job["error"])
        # Read as it was saved: to the service the files of this copy belong to another result.
        saved = read_json(app.state.store.files.get(job["result_dir"], "result.json"))
        same(answer, saved)
        assert answer["spec"] == saved["spec"]
        seen.update([*(row["test"] for row in saved["comparisons"]), *(note["code"] for note in answer["notes"]), ])
    assert {"paired-t", "settings_differ", "settings_differ_in_units"} <= seen.keys(), seen


def told(design, fids, away, corrected, shown):
    """What the legend says about the images left out and the outlines corrected, counted here from the design alone; empty where there was nothing."""
    number, animal = ["no", "one", "two", "three", "four", "five"], design["unit"] == "animal"
    grouped = any(own["group_id"] for own in design["fields"].values())
    label = {own["id"]: own["label"] for own in design["units"]}
    placed = {fid: (own["group_id"], label.get(own["unit_id"])) for fid in fids if (own := design["fields"].get(fid, {"group_id": None, "unit_id": None})) and (own["group_id"] or not grouped)}
    kept = {unit for fid, (_, unit) in placed.items() if fid not in away}
    units, groups = Counter(placed[fid][1] for fid in away if fid in placed and placed[fid][1]), Counter(placed[fid][0] for fid in away if fid in placed and placed[fid][0] and not placed[fid][1])
    whole, part = sorted(set(units) - kept), sorted(set(units) & kept)
    parts, named = [], lambda names: ", ".join(names[:-1]) + f" and {names[-1]}" if len(names) > 1 else names[0]
    def left(count, words):
        parts.append(f"{number[count]} {words} {'was' if count == 1 else 'were'} left out by the researcher")
    if whole:
        left(len(whole), ("animal" if animal else "experiment") + ("" if len(whole) == 1 else "s") + " (" + "; ".join(f"{unit}, {units[unit]} image{'' if units[unit] == 1 else 's'}" for unit in whole) + ")")
    for own, names in ((units, part), (groups, sorted(groups))):
        if names:
            count = sum(own[name] for name in names)
            left(count, f"image{'' if count == 1 else 's'} of {named(names)}")
    if rest := len(away) - sum(units.values()) - sum(groups.values()):
        left(rest, f"{'further ' if parts else ''}image{'' if rest == 1 else 's'}")
    if corrected:
        parts.append(f"outlines were corrected by hand in {corrected} of {shown} images")
    return "; ".join(parts)[:1].upper() + "; ".join(parts)[1:]


def test_images_left_out_are_named_and_counted_at_once_and_saved(tmp_path_factory):
    """Groups, runs or animals known for all, some or no image, up to three images left out, also ones that the design does not
    name: through the set of results that the screen keeps, the legend is that of the quick answer, and it counts right."""
    client, app, settings = authenticated(tmp_path_factory.mktemp("away"))
    store, rng, seen = app.state.store, np.random.default_rng(4170), Counter()
    wid, rid, fids = reviewed_units(client, app, settings, values=[int(value) for value in rng.integers(40, 160, 9)])
    own = (client, app, settings, wid, rid, fids)
    revision = {fid: measured_anew(own, [fid], "raw_intensity", "1.1.0") for fid in (fids[0], *fids[2:], fids[1])}
    # The outlines of one image were corrected by hand.
    mask = read_json(store.files.get(store.one(revisions, id=revision[fids[1]])["result_dir"], "measurements.json"))["field_masks"][fids[1]]
    edit = client.post(f"/v1/revisions/{revision[fids[1]]}/region-edits", headers=HEADERS, json={
        "field_id": fids[1], "region_set_id": "objects", "operation": "add", "ids": [], "polygon": [[7, 7], [10, 7], [10, 10], [7, 10]], "expected_mask_revision_id": mask["mask_revision_id"]})
    assert edit.status_code == 202, edit.text
    process_one(store, settings)
    revision[fids[1]] = edit.json()["revision_id"]
    version = 0
    for number in range(18):
        knows, runs, count = ("all", "some", "none")[number % 3], ("all", "some", "none")[number // 3 % 3], (number + number // 9) % 4
        # Two images are those of one experiment or animal, which is then not in the figure at all.
        away = sorted(fids[2:4] if count == 2 else (str(fid) for fid in rng.choice(fids, count, replace=False)))
        chance = {"all": 1, "some": .7, "none": 0}
        unit, places = ("run", "animal")[number % 2], {}
        for index, fid in enumerate(fids):
            place = {"group_id": "AB"[index % 2] if rng.random() < chance[knows] else None, "unit_id": f"u{index // 2 % 4}" if rng.random() < chance[runs] else None}
            if any(place.values()) or rng.random() < .5:
                places[fid] = place
        design = {"version": "2.0.0", "control_group_id": "A", "unit": unit, "groups": named_ones("A", "B"), "units": [{"id": f"u{index}", "label": f"p{index}"} for index in range(4)], "fields": places}
        path = f"/v1/workspaces/{wid}/analysis-spec"
        saved = client.put(path, headers=HEADERS, json={"version": version, "spec": {"channel_assignment_version": 0, "experiment": design}})
        assert saved.status_code == 200, saved.text
        version = saved.json()["version"]
        selection = client.get(f"/v1/workspaces/{wid}/selection").json()
        for entry in selection["entries"]:
            entry.update(revision_id=revision[entry["field_id"]], exclusion_reason="out of focus" if entry["field_id"] in away else None)
        selection = client.post(f"/v1/workspaces/{wid}/selection", headers=HEADERS, json=selection)
        assert selection.status_code == 200, selection.text
        kept = [fid for fid in fids if fid not in away]
        sources = [{"field_id": fid, "revision_id": revision[fid]} for fid in kept]
        whole = live(own, measure(selection={**SELECTION, "metric": "mean"}), design=design, results=sources, left_out=away)
        answer = whole["comparisons"][0]
        if isinstance(answer, str):
            continue
        cohort = client.post(f"/v1/workspaces/{wid}/region-cohorts", headers=HEADERS, json={
            "sources": sources, "expected_active_revision_id": client.get(f"/v1/workspaces/{wid}").json()["active_revision"],
            "experiment_sha256": whole["experiment_sha256"], "workspace_selection": selection.json()})
        assert cohort.status_code == 202, cohort.text
        process_one(store, settings)
        cohort = cohort.json()["revision_id"]
        assert client.post(f"/v1/revisions/{cohort}/review", headers=HEADERS, json={}).status_code == 200
        response = client.post(f"/v1/revisions/{cohort}/common-statistics", headers=HEADERS, json=answer["spec"])
        assert response.status_code == 202, response.text
        process_one(store, settings)
        saved = client.get(f"/v1/jobs/{response.json()['job_id']}/common-statistics").json()
        same(answer, saved)
        corrected, shown = saved["record"]["corrected"], saved["record"]["images"]
        assert corrected == (fids[1] in answer["images"]) and saved["record"]["left_out_complete"]
        sentence, where = told(design, fids, away, corrected, shown), (number, knows, runs, away)
        assert [own for own in answer["legend"] if "left out by the researcher" in own or "corrected by hand" in own] == ([f"{sentence}."] if sentence else []), where
        text = methods(saved, [])
        assert ("No image was left out" in text) == (not away) and sentence[1:] in text and text.count("corrected by hand") == 1, where
        assert "All images were left" not in text and " of All images" not in sentence
        seen.update([f"{len(away)} away", *(word for word in ("experiment", "animal", "of A", "further", "corrected") if word in sentence)])
    assert {"0 away", "1 away", "2 away", "3 away", "experiment", "animal", "of A", "further", "corrected"} <= seen.keys(), seen


def named_ones(*names):
    return [{"id": name, "label": name} for name in names]


def test_nothing_is_said_about_images_left_out_where_nobody_told(experiment):
    """An analysis of a part of the images does not know why the others are not in it, and a request need not say it."""
    client, app, settings, wid, rid, fids = experiment
    answer = live(experiment)["comparisons"][0]
    job = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=answer["spec"]).json()["job_id"]
    process_one(app.state.store, settings)
    saved = client.get(f"/v1/jobs/{job}/common-statistics").json()
    text = methods(saved, [])
    assert not saved["record"]["left_out_complete"] and "No outline was corrected by hand." in text and "left out by the researcher" not in text
    live(experiment, left_out=[fids[0]], status=422)
    live(experiment, left_out=["nothing"], status=404)


def test_settings_that_can_make_the_difference_leave_no_p_value_and_no_size(experiment):
    """Group B was taken with twice the gain in every culture: the reason is the one of the saved comparison, said once."""
    client, app, settings, wid, rid, fids = experiment
    design = layout(fids, units="1212")
    kept = {fid: app.state.store.one(fields, id=fid)["image_info"] for fid in fids}
    recorded(app, "exposed-longer", rid, fids, field_metadata(ExperimentLayout.model_validate(design), fids), [100.0, 100.0, 200.0, 200.0])
    try:
        answer = live(experiment, design=design, results=images("exposed-longer", fids))["comparisons"][0]
    finally:
        with app.state.store.transaction() as conn:
            for fid, info in kept.items():
                conn.execute(update(fields).where(fields.c.id == fid).values(image_info=info))
    assert answer["p_value"]["reason"] == "settings_differ" and answer["comparisons"] == [] and [row["change"] for row in answer["changes"]] == [None]
    assert [(note["code"], note["conditions"]) for note in answer["notes"]].count(("settings_differ", ["B"])) == 1
    assert sum("so that a difference may come from the settings" in sentence for sentence in answer["legend"]) == 1


def test_a_choice_of_the_test_that_is_gone_is_refused(experiment):
    live(experiment, measure(method="separate-variance"), status=422)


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


def tables_read(monkeypatch):
    """The tables of saved results that are read from here on, one after the other."""
    read = []
    monkeypatch.setattr(live_comparison, "read_json", lambda path: (read.append(path) if path.name == "measurements.json" else None, read_json(path))[1])
    return read


def test_positive_nuclei_come_with_their_limits_and_the_slider_reads_nothing_again(experiment, monkeypatch, tmp_path):
    client, app, settings, wid, rid, fids = experiment
    read = tables_read(monkeypatch)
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
    bundle = unpacked(app.state.store.safe_path(app.state.store.one(jobs, id=exported)["result_dir"]))
    again = replay_region_bundle(bundle, bundle / "raw", tmp_path / "again")
    assert again["matched_saved_measurements"] and again["matched_saved_comparisons"] and len(list(bundle.glob("statistics/*/positive-nuclei.csv"))) == 1
    # Another experiment is made of the same tables.
    live(experiment, positive, design=layout(fids, units="1212"))
    assert len(read) == 1


def test_after_a_correction_only_the_image_that_was_corrected_is_read(experiment, monkeypatch):
    """The other images are used as they were read and checked, for every measure, and the numbers are those of a first reading."""
    _, app, _, _, rid, fids = experiment
    read, checked = tables_read(monkeypatch), []
    monkeypatch.setattr(descriptive, "table_parts", lambda table: checked.append(table) or table_parts(table))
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
            "protocol_version": "3.0.0", "field_tables": {"f": {"calibration": None, "rows": [{"region_id": at} for at in range(rows)]}} if rows else {}, "field_masks": {"f": {}}}, dict)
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


def test_an_image_whose_colours_have_other_roles_is_compared_all_the_same(experiment):
    """What a colour is said to show is asked where one is read (one_colour.py), as for a saved set of results."""
    _, app, _, _, rid, fids = experiment
    own = app.state.store.one(revisions, id=rid)["config"]
    channel = own["field_snapshot"][fids[0]]["image_info"]["channels"][0]["channel_id"]
    later = copied(experiment, "named-since", channel_assignments={"version": 1, "assignments": [{"channel_id": channel, "role": "nuclei"}]})
    answer = live(experiment, results=[*images(rid, fids)[:3], *images(later, fids)[3:]])
    assert answer["measured_otherwise"] == [] and answer["comparisons"][0]["other_stains"] == [] and len(answer["comparisons"][0]["units"]) == 4


def test_the_slider_names_the_images_that_are_not_in_the_figure_each_time(experiment, monkeypatch):
    """What was read is held while the limit moves, and with it which images it does not hold."""
    _, app, _, _, rid, fids = experiment
    recipe, read = app.state.store.one(revisions, id=rid)["config"]["recipe"], tables_read(monkeypatch)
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
    assert all(row["change"]["kind"] in ("percent", "times") and row["through"] == [] for row in answer["changes"])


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


MATCHED = json.loads((Path(__file__).parents[1] / "apps/web/src/lib/flow/matched-cases.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", MATCHED, ids=[case["name"] for case in MATCHED])
def test_the_count_the_lines_and_the_test_come_from_one_decision(experiment, case):
    """The screen counts the units of the design; the figure joins what the comparison matched. Both name the same animals."""
    *_, fids = experiment
    design = layout(fids, case["groups"], unit=case["unit"], units_=[{"id": own, "label": label} for own, label in case["units"]])
    design["units"] = design.pop("units_")
    for fid, own in zip(fids, case["of"], strict=True):
        design["fields"][fid]["unit_id"] = own
    levels = case.get("levels", "")
    if levels:
        design["second"] = {"label": "line", "levels": [{"id": name, "label": name} for name in sorted(set(levels))]}
        for fid, level in zip(fids, levels, strict=True):
            design["fields"][fid]["level_id"] = level
    whole = live(experiment, design=design)
    answer = whole["comparisons"][0]
    assert {own["unit_id"]: own["unit"] for own in whole["units"]} == case["called"]
    assert answer["spec"]["design"]["kind"] == case["kind"]
    assert {(own["unit"], own["condition"], own["pair"]) for own in answer["units"]} == {
        (case["called"][own], group, case["called"][own] if own in case["matched"] else None)
        for own, group in zip(case["of"], [f"{level} · {group}" for level, group in zip(levels, case["groups"], strict=True)] if levels else case["groups"], strict=True)}
    # n of every group is the number of its mice, and the test is the one for matched or for different mice.
    assert [row["experimental_units"] for row in answer["counts"]] == ([1] * 4 if levels else [2, 2])
    if levels:
        return  # One mouse in each has no test.
    assert answer["spec"]["test"] == ("paired-t" if case["kind"] == "paired" else "welch-t")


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
