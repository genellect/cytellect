"""Experiment design 2.0.0: groups and experiments as they were read and corrected, and what the comparison makes of them."""
import random
from pathlib import Path

import pytest
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.experiment_design import field_metadata, parse_design
from cytellect_analysis.experiment_layout import ComparedGroup, ExperimentLayout, comparison_of
from cytellect_analysis.experiment_layout import field_metadata as metadata_of
from cytellect_analysis.experiment_strata import design_sha256
from cytellect_api import region_cohorts
from cytellect_api.db import jobs, revisions
from cytellect_api.region_cohorts import AUTOMATIC_REASONS
from cytellect_worker.main import process_one
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_api_worker import HEADERS, authenticated
from test_live_comparison import images, layout, measure, same
from test_region_cohorts import setup_cohort
from test_region_comparison import comparison_fixture, comparison_request
from test_region_comparison_api import reviewed_units


def named(*labels):
    return [{"id": f"i{index}", "label": label} for index, label in enumerate(labels)]


def design(fields, *, groups=("DMSO", "Drug"), units=("Rep1", "Rep2", "Rep3"), **more):
    """``fields``: the place of the group and of the experiment of every image, and of the level when there is one."""
    names = ("group_id", "unit_id", "level_id")
    return parse_design({"version": "2.0.0", "groups": named(*groups), "units": named(*units), "fields": {
        f"f{index}": {name: f"i{place}" for name, place in zip(names, own, strict=False) if place is not None} for index, own in enumerate(fields)}, **more})


def read(value):
    return [(own.condition, own.experimental_unit, own.pair) for own in field_metadata(value).values()]


def test_a_run_matches_its_groups_and_what_is_not_known_stays_open():
    value = design([(0, 0), (1, 0), (0, 1), (1, None), (None, 1), (None, None)])
    assert isinstance(value, ExperimentLayout)
    assert read(value) == [("DMSO", "Rep1", "Rep1"), ("Drug", "Rep1", "Rep1"), ("DMSO", "Rep2", "Rep2"), ("Drug", None, None),
                           (None, None, None), (None, None, None)]


def test_what_no_image_has_yet_does_not_count():
    lines = {"second": {"label": "Cells", "levels": [{"id": "i0", "label": "HeLa"}, {"id": "i1", "label": "A549"}]}}

    def shown(fields, **more):
        value = design(fields, **more)
        return comparison_of(value)["conditions"], read(value)

    # Only the experiments are known: one group, and n counts them.
    assert shown([(None, 0), (None, 1), (None, None)]) == (["All images"], [("All images", "Rep1", "Rep1"), ("All images", "Rep2", "Rep2"), ("All images", None, None)])
    assert metadata_of(design([]), ["new"])["new"].condition == "All images" and comparison_of(design([]))["conditions"] == ["All images"]
    # A further difference was added, and no image has a level yet.
    assert shown([(0, 0), (1, 0)], **lines) == shown([(0, 0), (1, 0)])
    # Only the cell lines are known: they are the groups, never one mean over both.
    assert shown([(None, 0, 0), (None, 0, 1)], **lines) == (["HeLa", "A549"], [("HeLa", "Rep1", "Rep1"), ("A549", "Rep1", "Rep1")])
    # No image has both: the groups stand, and the image without one waits for it.
    assert shown([(0, 0), (1, 0), (None, 0, 1)], **lines) == (["DMSO", "Drug"], [("DMSO", "Rep1", "Rep1"), ("Drug", "Rep1", "Rep1"), (None, None, None)])
    # The first image has both: now the others wait for their level.
    assert shown([(0, 0, 0), (1, 0)], **lines) == (["HeLa · DMSO"], [("HeLa · DMSO", "Rep1", "Rep1"), (None, None, None)])
    # An image that the design does not name has no group while others have one.
    assert metadata_of(design([(0, 0)]), ["new"])["new"].condition is None


def test_names_that_look_alike_are_one_name():
    # A folder of a Mac holds "ド" as two characters, one of Windows as one.
    apart = "コンドロイチン"
    import unicodedata
    assert design([(0, 0)], groups=(unicodedata.normalize("NFD", apart), "Drug")).groups[0].label == apart
    with pytest.raises(ValidationError):
        design([(0, 0)], groups=(unicodedata.normalize("NFD", apart), apart))
    # Its length is that of the form which is kept, so what is answered can be saved: this letter becomes two.
    longest = "\u0958" * 40
    kept = design([(0, 0)], groups=(longest, "Drug"))
    assert len(kept.groups[0].label) == 80 and parse_design(kept.model_dump(mode="json")) == kept
    with pytest.raises(ValidationError):
        design([(0, 0)], groups=("\u0958" * 41, "Drug"))


def test_animals_of_one_number_have_names_that_can_be_read():
    genotypes, days = ("W" * 80, "K" * 80), {"second": {"label": "Day", "levels": [{"id": f"i{day}", "label": f"day {day}"} for day in range(9)]}}
    fields = [(genotype, genotype, day) for genotype in (0, 1) for day in range(9)]
    names = {own for _, own, _ in read(design(fields, groups=genotypes, units=("mouse 1", "mouse 1"), unit="animal", **days))}
    assert names == {f"mouse 1 · {'W' * 80}", f"mouse 1 · {'K' * 80}"}
    # Two of one group, and one that holds several groups.
    several = design([(0, 0), (0, 1), (0, 2), (1, 2)], groups=("WT", "KO"), units=("1", "1", "1"), unit="animal")
    assert [own for _, own, _ in read(several)] == ["1 · WT", "1 · WT (2)", "1 · WT +1", "1 · WT +1"]
    # Numbered anew in every group of every cell line: the level says which one it is.
    second = {"label": "Cells", "levels": named("HeLa", "A549")}
    anew = design([(0, 0, 0), (1, 1, 0), (0, 2, 1), (1, 3, 1), (1, 4, 1)], units=("1",) * 5, unit="animal", second=second)
    assert [own for _, own, _ in read(anew)] == ["1 · HeLa · DMSO", "1 · HeLa · Drug", "1 · A549 · DMSO", "1 · A549 · Drug", "1 · A549 · Drug (2)"]
    # A run of one line that holds both groups, and lines alone.
    both = design([(0, 0, 0), (1, 0, 0), (0, 1, 1), (1, 1, 1)], units=("Rep1", "Rep1"), second=second)
    assert [own for _, own, _ in read(both)] == ["Rep1 · HeLa · DMSO +1"] * 2 + ["Rep1 · A549 · DMSO +1"] * 2
    assert [own for _, own, _ in read(design([(None, 0, 0), (None, 1, 1)], units=("1", "1"), unit="animal", second=second))] == ["1 · HeLa", "1 · A549"]


def test_every_design_that_can_be_saved_has_names_for_its_animals():
    """However long the names are, and however often one is given: each animal has its own, which the records can hold."""
    long = design([(0, 0, 0), (0, 1, 1)], groups=("G" * 80, "Drug"), units=("m" * 60, "m" * 60), unit="animal", second={"levels": named("L" * 80, "K" * 80)})
    assert [own for _, own, _ in read(long)] == [f"{'m' * 60} · {'G' * 80}", f"{'m' * 60} · {'G' * 80} (2)"]
    chance = random.Random(417)

    def label():
        return chance.choice("ab") * chance.choice((1, 40, 79, 80))

    for _ in range(400):
        groups, levels = ([f"{index}{label()}"[:80] for index in range(3)] for _ in range(2))
        units = [chance.choice((label(), "1", "1 · 0a", "1 (2)")) for _ in range(8)]
        fields = [(chance.randrange(3), chance.randrange(8), chance.randrange(3)) for _ in range(12)]
        places = read(design(fields, groups=groups, units=units, unit="animal", second={"levels": named(*levels)}))
        assert len({own for _, own, _ in places}) == len({unit for _, unit, _ in fields})


def test_as_many_runs_of_one_name_as_a_design_holds():
    # The time grows with their number, not with its power: this took minutes.
    many = design([(0, index) for index in range(5000)], units=("1",) * 5000)
    assert len({own for _, own, _ in read(many)}) == 5000
    from cytellect_api.proposals import _labels
    assert len(set(_labels([{"id": index, "label": "an animal with a very long name"} for index in range(5000)]).values())) == 5000


def test_an_animal_matches_groups_only_when_it_holds_several():
    sides = design([(0, 0), (1, 0), (0, 1), (1, 1)], groups=("left", "right"), units=("mouse 1", "mouse 2"), unit="animal")
    assert [pair for *_, pair in read(sides)] == ["mouse 1", "mouse 1", "mouse 2", "mouse 2"]
    # Mice are numbered anew in every group: mouse 1 of the knockout is not mouse 1 of the wild type.
    alike = design([(0, 0), (0, 1), (1, 2), (1, 3)], groups=("WT", "KO"), units=("1", "2", "1", "3"), unit="animal")
    assert read(alike) == [("WT", "1 · WT", None), ("WT", "2", None), ("KO", "1 · KO", None), ("KO", "3", None)]
    # One mouse of one group, followed over three days: its days are matched.
    second = {"label": "Day", "levels": named("day 0", "day 1", "day 2")}
    followed = design([(0, 0, day) for day in range(3)], units=("mouse 1",), unit="animal", second=second)
    assert [pair for *_, pair in read(followed)] == ["mouse 1"] * 3
    # Two mice of one name in one group are still two mice.
    twice = design([(0, 0), (0, 1)], units=("1", "1"), unit="animal")
    assert len({unit for _, unit, _ in read(twice)}) == 2


def test_a_further_difference_is_never_averaged_over():
    second = {"label": "Cells", "levels": named("HeLa", "A549")}
    value = design([(0, 0, 0), (1, 0, 0), (0, 0, 1), (1, 0, 1), (1, 1, None)], second=second, control_group_id="i0")
    assert [condition for condition, *_ in read(value)] == ["HeLa · DMSO", "HeLa · Drug", "A549 · DMSO", "A549 · Drug", None]
    asked = comparison_of(value)
    assert asked["conditions"] == ["HeLa · DMSO", "HeLa · Drug", "A549 · DMSO", "A549 · Drug"] and asked["control"] is None
    assert asked["contrasts"] == [["HeLa · Drug", "HeLa · DMSO"], ["A549 · Drug", "A549 · DMSO"]]
    # A level without the control group has nothing to be compared with, unless it holds just two groups.
    partly = design([(0, 0, 0), (1, 0, 0), (1, 0, 1), (2, 0, 1)], groups=("DMSO", "low", "high"), second=second, control_group_id="i0")
    assert comparison_of(partly)["contrasts"] == [["HeLa · low", "HeLa · DMSO"], ["A549 · high", "A549 · low"]]


def test_the_pairs_that_were_chosen_take_the_place_of_those_with_the_control():
    pair = [{"group_id": "i2"}, {"group_id": "i1"}]
    chosen = design([(0, 0), (1, 0), (2, 0)], groups=("DMSO", "low", "high"), control_group_id="i0", contrasts=[pair])
    assert {**comparison_of(chosen), "conditions": None} == {"conditions": None, "control": None, "contrasts": [["high", "low"]], "unit": "run"}
    assert parse_design(chosen.model_dump(mode="json")) == chosen
    # A group without an image is not in the figure, and neither is its pair. Of what the design does not know nothing is said.
    assert comparison_of(design([(0, 0), (1, 0)], groups=("DMSO", "low", "high"), contrasts=[pair]))["contrasts"] == []
    assert not {"contrasts", "p_from"} & design([(0, 0)]).model_dump(mode="json").keys() and design([(0, 0)], p_from=2).p_from == 2
    for unknown in ({"group_id": "x"}, {"group_id": "i1", "level_id": "x"}):
        with pytest.raises(ValidationError):
            design([(0, 0), (1, 0)], contrasts=[[unknown, {"group_id": "i0"}]])


def test_a_second_cell_line_takes_nothing_from_the_comparison_of_the_first():
    """Every line has runs of its own, numbered anew, which hold the control and the drug. The drug adds about 19 in each of them,
    and they differ much more: each line is compared within its runs, whatever else the design holds."""
    values = {(0, 0): (100, 160, 230), (1, 0): (118, 181, 247), (0, 1): (90, 150, 240), (1, 1): (110, 168, 262)}  # by group and line

    def compared(lines):
        places = [(group, 3 * line + run, line) for group, line in values if line in lines for run in range(3)]
        saved = design(places, units=("Rep1", "Rep2", "Rep3") * 2, second={"label": "Cells", "levels": named("HeLa", "A549")}, control_group_id="i0")
        report, config = comparison_fixture(tuple((f"f{index}", [values[group, line][unit % 3]]) for index, (group, unit, line) in enumerate(places)))
        for fid, own in field_metadata(saved).items():
            config["field_snapshot"][f"{fid}0"]["metadata"] = own.model_dump(mode="json")
        selection = comparison_request(metric="mean").model_dump(mode="json")["selection"]
        return analyze_region_comparison(report, config, {"mode": "region-experimental-unit", "version": "3.0.0", "selection": selection, **comparison_of(saved)})

    both, alone = compared((0, 1)), compared((0,))
    assert [row["test"] for row in both["comparisons"]] == ["paired-t"] * 2 and [row["test"] for row in alone["comparisons"]] == ["paired-t"]
    assert both["comparisons"][0]["estimate"] == pytest.approx(alone["comparisons"][0]["estimate"])
    # The first line has the P value that it has alone; only the adjustment counts both.
    assert both["comparisons"][0]["p_value"] == alone["comparisons"][0]["p_value"] < both["comparisons"][0]["p_holm"]
    # Nothing is missing: whether the four groups are all equal is no question of this design.
    assert (both["omnibus"], both["notes"], both["p_value"]["shown"]) == (None, [], True)


def test_the_figure_holds_the_groups_that_have_images_in_the_order_of_the_design():
    value = design([(2, 0), (0, 0)], groups=("DMSO", "low", "high"), control_group_id="i0")
    assert comparison_of(value) == {"conditions": ["DMSO", "high"], "control": "DMSO", "contrasts": None, "unit": "run"}
    # A control without images is no control, and a chosen pair without images is not compared.
    assert comparison_of(design([(1, 0), (2, 0)], groups=("DMSO", "low", "high"), control_group_id="i0"))["control"] is None
    chosen = [[ComparedGroup(group_id="i2"), ComparedGroup(group_id="i0")], [ComparedGroup(group_id="i1"), ComparedGroup(group_id="i0")]]
    assert comparison_of(value, chosen)["contrasts"] == [["high", "DMSO"]]
    # The same difference the other way round is not a second one.
    assert comparison_of(value, [chosen[0], chosen[0][::-1]])["contrasts"] == [["high", "DMSO"]]


@pytest.mark.parametrize("change, code", [
    ({"groups": named("DMSO", "DMSO")}, "experiment_design_duplicate"),
    ({"groups": [{"id": "i0", "label": "a"}, {"id": "i0", "label": "b"}]}, "experiment_design_duplicate"),
    ({"groups": named("DMSO ", "Drug")}, "experiment_design_invalid_label"),
    ({"groups": named("a\tb", "Drug")}, "experiment_design_invalid_label"),
    # Half of an emoji cannot be written to any file.
    ({"groups": named("\ud83d", "Drug")}, "string_unicode"),
    ({"control_group_id": "elsewhere"}, "experiment_design_unknown_group"),
    ({"fields": {"f0": {"group_id": "elsewhere"}}}, "experiment_design_unknown_group"),
    ({"fields": {"f0": {"unit_id": "elsewhere"}}}, "experiment_design_unknown_run"),
    ({"fields": {"f0": {"level_id": "i0"}}}, "experiment_design_unknown_level"),
    # "HeLa · DMSO" in the figure must be one group.
    ({"groups": named("DMSO", "b · DMSO"), "second": {"levels": named("a · b", "a")}}, "experiment_design_duplicate"),
])
def test_a_design_that_cannot_be_told_apart_or_refers_to_nothing_is_refused(change, code):
    with pytest.raises(ValidationError) as refused:
        parse_design({"version": "2.0.0", "groups": named("DMSO", "Drug"), "units": [], "fields": {}, **change})
    assert code in str(refused.value) or code in {error["type"] for error in refused.value.errors()}


def test_earlier_designs_keep_their_model():
    earlier = parse_design({"layout": "single", "groups": [{"id": "g", "label": "WT"}], "runs": [{"id": "r", "label": "R1"}],
                            "fields": {"f": {"group_id": "g", "run_id": "r"}}})
    assert earlier.version == "1.0.0" and field_metadata(earlier)["f"].experimental_unit == "R1 · WT"


def test_a_saved_figure_has_the_numbers_of_the_screen(tmp_path, monkeypatch):
    """The saved experiment alone says which image belongs where: for the screen, for the cohort and for the saved result."""
    client, app, settings = authenticated(tmp_path)
    wid, rid, fids = reviewed_units(client, app, settings)
    channel = measure()["selection"]["channel_id"]
    saved = {**layout(fids, units="1212"), "stains": {channel: "NPM1"}}
    body = {"sources": [{"field_id": fid, "revision_id": rid} for fid in fids], "expected_active_revision_id": rid}
    path = f"/v1/workspaces/{wid}/region-cohorts"

    def save(version, experiment):
        answer = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={
            "version": version, "spec": {"channel_assignment_version": 0, "experiment": experiment}})
        assert answer.status_code == 200, answer.text
        return answer.json()

    shown = client.post(f"/v1/workspaces/{wid}/live-comparison", headers=HEADERS, json={
        "experiment": saved, "images": images(rid, fids), "measures": [measure()]}).json()
    screen = shown["comparisons"][0]
    # A set of results says of which experiment it is made: the one that the figure was shown with.
    assert client.post(path, headers=HEADERS, json=body).status_code == 422
    body["experiment_sha256"] = shown["experiment_sha256"]
    assert client.post(path, headers=HEADERS, json=body).json()["detail"] == "cohort_field_metadata_mismatch"
    assert parse_design(save(0, saved)["spec"]["experiment"]) == parse_design(saved)
    # Another window moved an image and saved before this one keeps its figure.
    save(1, layout(fids, "ABBB", "1212"))
    assert client.post(path, headers=HEADERS, json=body).json()["detail"] == "cohort_experiment_changed"
    save(2, saved)
    # The same while the results are being read for it.
    read_result, waiting = region_cohorts.read_json, [layout(fids, "ABBB", "1212")]

    def meanwhile(file):
        if waiting:
            save(3, waiting.pop())
        return read_result(file)

    monkeypatch.setattr(region_cohorts, "read_json", meanwhile)
    assert client.post(path, headers=HEADERS, json=body).json()["detail"] == "cohort_experiment_changed" and not waiting
    save(4, saved)
    queued = client.post(path, headers=HEADERS, json=body)
    assert queued.status_code == 202, queued.text
    cohort = queued.json()["revision_id"]
    process_one(app.state.store, settings)
    snapshot = app.state.store.one(revisions, id=cohort)["config"]["field_snapshot"]
    assert {fid: field["metadata"] for fid, field in snapshot.items()} == {
        fid: own.model_dump(mode="json") for fid, own in field_metadata(parse_design(saved)).items()}
    assert client.post(f"/v1/revisions/{cohort}/review", headers=HEADERS, json={}).status_code == 200
    job = client.post(f"/v1/revisions/{cohort}/common-statistics", headers=HEADERS, json=screen["spec"]).json()["job_id"]
    process_one(app.state.store, settings)
    result = client.get(f"/v1/jobs/{job}/common-statistics").json()
    assert result["spec"] == screen["spec"] and result["spec"]["design"]["kind"] == "paired"
    same(screen, result)
    # The figure and its legend say what the researcher calls the stain.
    files = app.state.store.files
    legend = files.get(app.state.store.one(jobs, id=job)["result_dir"], "figure-legend.md").read_text(encoding="utf-8")
    assert "NPM1 mean intensity" in legend
    # While no group is known, all images are one group, also those that the experiment does not name yet.
    unknown = {"version": "2.0.0", "groups": []}
    alone = client.post(f"/v1/workspaces/{wid}/live-comparison", headers=HEADERS, json={
        "experiment": unknown, "images": images(rid, fids), "measures": [measure()]}).json()
    assert parse_design(save(5, unknown)["spec"]["experiment"]) == parse_design(unknown)
    whole = client.post(path, headers=HEADERS, json={**body, "expected_active_revision_id": cohort, "experiment_sha256": alone["experiment_sha256"]})
    assert whole.status_code == 202, whole.text
    assert {field["metadata"]["condition"] for field in app.state.store.one(revisions, id=whole.json()["revision_id"])["config"]["field_snapshot"].values()} == {"All images"}
    # Nobody else can read the experiment or make a cohort from it.
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert foreign.post(path, headers=HEADERS, json=body).status_code == 404


def test_the_screen_and_the_api_know_the_same_reasons_that_nobody_chose():
    screen = (Path(__file__).parents[1] / "apps/web/src/lib/flow/left-out.ts").read_text(encoding="utf-8")
    assert all(f'"{reason}"' in screen for reason in AUTOMATIC_REASONS)


@pytest.mark.parametrize("reason", ["out of focus", *sorted(AUTOMATIC_REASONS)])
def test_an_image_that_the_researcher_left_out_is_named_with_its_place(tmp_path, reason):
    """The set of results does not hold it; the legend and Methods say from which experiment it was."""
    client, app, settings, wid, body, _ = setup_cohort(tmp_path)
    fids = [source["field_id"] for source in body["sources"]]
    design = {"version": "2.0.0", "control_group_id": "i0", "groups": named("A", "B"), "units": [{"id": "u", "label": "Rep1"}],
              "fields": {fid: {"group_id": group, "unit_id": "u"} for fid, group in zip(fids, ("i0", "i1"), strict=True)}}
    saved = client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": 0, "spec": {"channel_assignment_version": 0, "experiment": design}})
    assert saved.status_code == 200, saved.text
    path = f"/v1/workspaces/{wid}/selection"
    selection = client.get(path).json()
    next(entry for entry in selection["entries"] if entry["field_id"] == fids[0])["exclusion_reason"] = reason
    selection = client.post(path, headers=HEADERS, json=selection)
    assert selection.status_code == 200, selection.text
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", headers=HEADERS, json={
        "sources": body["sources"][1:], "expected_active_revision_id": body["expected_active_revision_id"],
        "experiment_sha256": design_sha256(parse_design(design)), "workspace_selection": selection.json()})
    assert queued.status_code == 202, queued.text
    cohort = queued.json()["revision_id"]
    chosen = reason not in AUTOMATIC_REASONS
    assert app.state.store.one(revisions, id=cohort)["config"]["left_out"] == [{"field_id": fids[0], "condition": "A", "experimental_unit": "Rep1", "pair": "Rep1"}][:chosen]
    process_one(app.state.store, settings)
    assert client.post(f"/v1/revisions/{cohort}/review", headers=HEADERS, json={}).status_code == 200
    recipe = app.state.store.one(revisions, id=cohort)["config"]["recipe"]
    asked = {**measure()["selection"], "region_set_id": recipe["region_set_id"], "channel_id": None, "metric": "area_px"}
    response = client.post(f"/v1/revisions/{cohort}/common-statistics", headers=HEADERS, json={
        "mode": "region-experimental-unit", "version": "3.0.0", "selection": asked, "conditions": ["A", "B"], "control": "A"})
    assert response.status_code == 202, response.text
    process_one(app.state.store, settings)
    assert client.get(f"/v1/jobs/{response.json()['job_id']}").json()["error"] is None
    result = client.get(f"/v1/jobs/{response.json()['job_id']}/common-statistics").json()
    assert [(own["unit"], own["images"], own["kept"]) for own in result["record"]["left_out"]] == [("Rep1", 1, 1)][:chosen] and result["record"]["left_out_complete"]
