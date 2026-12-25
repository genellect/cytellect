"""Region comparison 3.0.0: one value per experiment or animal, and the test that follows from the shape of the experiment.

The numbers are written by hand or drawn at random; no image is imitated. Published answers: test_statistics_published.py."""
import copy
import gc
import itertools
import json
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest
import statsmodels.formula.api as smf
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.common_statistics_contracts import (
    RegionComparisonRequestV3,
    parse_common_statistics_request,
)
from cytellect_analysis.common_statistics_figures import render_common_statistics
from cytellect_analysis.common_unit_inference import friedman_common_blocks
from cytellect_analysis.experiment_comparison import Unit, compare_units, unit_value
from pydantic import ValidationError
from scipy import stats
from test_region_comparison import comparison_fixture, comparison_request

SELECTION = comparison_request().model_dump(mode="json")["selection"]


def table(rows, shared=False):
    """{group: [value of experiment 1, 2, …]} as units; ``shared``: every experiment holds all the groups."""
    return [Unit(group, f"{group}{index}", float(value), f"run {index}" if shared else None)
            for group, values in rows.items() for index, value in enumerate(values) if value is not None]


def request(conditions, **more):
    return {"mode": "region-experimental-unit", "version": "3.0.0", "selection": SELECTION, "conditions": list(conditions), **more}


def measured(values, *, shared=True, **more):
    """A saved result for cells whose mean brightness is ``value`` in the only image of each experiment."""
    report, config = comparison_fixture(tuple(values.items()))
    if not shared:
        for field in config["field_snapshot"].values():
            field["metadata"]["pair"] = None
    return report, config, request(values, **more)


@pytest.mark.parametrize("groups,shared,test,omnibus", [
    (2, False, "welch-t", None), (2, True, "paired-t", None), (3, False, "anova-t", "anova"), (3, True, "block-anova-t", "block-anova"),
    (6, True, "block-anova-t", "block-anova")])
def test_the_shape_of_the_experiment_decides_the_test(groups, shared, test, omnibus):
    rows = {f"g{index}": [index + 1, index + 2.5, index + 2.75 + .1 * index] for index in range(groups)}
    found = compare_units(table(rows, shared), list(rows), control="g0")
    assert (found["test"], found["omnibus_test"], found["kind"]) == (test, omnibus, "paired" if shared else "independent")
    assert [(row["group_a"], row["group_b"]) for row in found["comparisons"]] == [(name, "g0") for name in list(rows)[1:]]
    assert {row["n_a"] for row in found["comparisons"]} == {3}


def test_a_randomised_block_design_by_exact_arithmetic():
    """Four ways to make penicillin in five batches (Box, Hunter and Hunter, Statistics for Experimenters): the sums of
    squares are whole numbers, 70 between the ways and 226 left over."""
    ways = {"A": [89, 84, 81, 87, 79], "B": [88, 77, 87, 92, 81], "C": [97, 92, 87, 89, 80], "D": [94, 79, 85, 84, 88]}
    grid = [[Fraction(value) for value in values] for values in ways.values()]
    grand = sum(map(sum, grid)) / 20
    between = 5 * sum((sum(row) / 5 - grand) ** 2 for row in grid)
    batches = 4 * sum((sum(column) / 4 - grand) ** 2 for column in zip(*grid, strict=True))
    left = sum((value - grand) ** 2 for row in grid for value in row) - between - batches
    assert (between, left) == (70, 226)
    found = compare_units(table(ways, shared=True), list(ways), control="A")
    assert found["omnibus"]["statistic"] == pytest.approx(float((between / 3) / (left / 12)), rel=1e-12)
    assert found["omnibus"]["p_value"] == pytest.approx(stats.f.sf(70 / 3 / (226 / 12), 3, 12), rel=1e-12)
    row = found["comparisons"][1]
    assert row["estimate"] == pytest.approx(5) and row["degrees_of_freedom"] == 12
    assert row["standard_error"] == pytest.approx(float(left / 12 * Fraction(2, 5)) ** .5, rel=1e-12)


@pytest.mark.parametrize("shared", [False, True])
def test_two_groups_are_the_t_tests_everybody_knows(shared):
    first, second = [3.1, 4.7, 5.2, 4.4], [5.0, 6.1, 8.3, 6.6]
    row = compare_units(table({"control": first, "drug": second}, shared), ["control", "drug"], control="control")["comparisons"][0]
    expected = stats.ttest_rel(second, first) if shared else stats.ttest_ind(second, first, equal_var=False)
    assert (row["p_value"], row["statistic"]) == (pytest.approx(expected.pvalue), pytest.approx(expected.statistic))
    assert row["ci_low"] == pytest.approx(expected.confidence_interval().low)


def test_an_experiment_that_lost_a_group_still_counts_for_the_others():
    rows = {"DMSO": [1.0, 2.2, 3.1, 2.0], "A": [2.0, 3.9, 4.2, 3.3], "B": [1.4, None, 3.9, 2.1]}
    units = table(rows, shared=True)
    found = compare_units(units, list(rows), control="DMSO")
    data = pd.DataFrame([vars(unit) for unit in units])
    fit = smf.ols("value ~ C(group, Treatment('DMSO')) + C(block)", data).fit()
    assert found["test"] == "block-anova-t" and found["full_blocks"] == ["run 0", "run 2", "run 3"]
    for row in found["comparisons"]:
        name = f"C(group, Treatment('DMSO'))[T.{row['group_a']}]"
        assert (row["estimate"], row["p_value"]) == (pytest.approx(fit.params[name]), pytest.approx(fit.pvalues[name]))


def test_ranks_within_experiments_are_enumerated():
    rows = np.array([[1.0, 2, 3], [1.5, 2.5, 2.0], [0.5, 4, 3.5]])
    found = friedman_common_blocks(rows.T.tolist())
    ranks = [stats.rankdata(row) for row in rows]
    def statistic(table):
        return stats.friedmanchisquare(*np.array(table).T).statistic
    null = [statistic(chosen) for chosen in itertools.product(*[list(itertools.permutations(row)) for row in ranks])]
    assert found["p_value"] == pytest.approx(np.mean(np.array(null) >= statistic(ranks) - 1e-9))
    many = np.random.default_rng(3).normal(size=(12, 4))
    assert friedman_common_blocks(many.T.tolist())["p_value"] == pytest.approx(stats.friedmanchisquare(*many.T).pvalue)


@pytest.mark.parametrize("method,shared,test,omnibus", [
    ("separate-variance", False, "welch-t", "welch-anova"), ("separate-variance", True, "paired-t", None),
    ("rank", False, "mann-whitney-u", "kruskal-wallis"), ("rank", True, "wilcoxon", "friedman")])
def test_the_researcher_can_choose_another_kind_of_test(method, shared, test, omnibus):
    rows = {"a": [1, 2, 3.5, 2.2], "b": [2, 3.7, 4.1, 5], "c": [4, 6, 5.5, 9]}
    found = compare_units(table(rows, shared), list(rows), control="a", method=method)
    assert (found["test"], found["omnibus_test"]) == (test, omnibus) and (found["omnibus"] is None) == (omnibus is None)
    assert len(found["comparisons"]) == 2 and all(row["p_holm"] >= row["p_value"] for row in found["comparisons"])


def test_without_a_control_two_groups_are_compared_and_more_only_together():
    rows = {"a": [1, 2, 3.5], "b": [2, 3.7, 4.1], "c": [4, 6, 5.5]}
    two = compare_units(table({key: rows[key] for key in "ab"}), ["a", "b"])
    assert [(row["group_a"], row["group_b"]) for row in two["comparisons"]] == [("b", "a")]
    three = compare_units(table(rows), list("abc"))
    assert three["comparisons"] == [] and three["omnibus"]["p_value"] < 1
    chosen = compare_units(table(rows), list("abc"), contrasts=[["c", "b"]])["comparisons"]
    assert [(row["group_a"], row["group_b"]) for row in chosen] == [("c", "b")] and chosen[0]["p_holm"] == chosen[0]["p_value"]


def test_too_few_experiments_are_drawn_and_not_tested():
    one = compare_units(table({"a": [1], "b": [2]}, shared=True), ["a", "b"])
    assert (one["test"], one["reason"], one["kind"]) == ("none", "units_needed", "paired")
    rows = {"a": [1, 2], "b": [4, 5.5]}
    assert compare_units(table(rows), ["a", "b"])["test"] == "none"
    assert compare_units(table(rows), ["a", "b"], least=2)["comparisons"][0]["p_value"] == pytest.approx(
        stats.ttest_ind([4, 5.5], [1, 2], equal_var=False).pvalue)
    # A group with too few is left out of the test and named; the others are tested.
    mixed = compare_units(table({"a": [1, 2, 3.2], "b": [4, 5.5, 5], "c": [9]}), ["a", "b", "c"], control="a")
    assert mixed["test"] == "welch-t" and mixed["left_out"] == [{"condition": "c", "units": 1, "needed": 2}]


def test_values_without_any_spread_have_no_p_value():
    for shared, rows in ((True, {"a": [1, 2, 3], "b": [2, 3, 4]}), (False, {"a": [1, 1, 1], "b": [2, 2, 2], "c": [2, 2, 2]})):
        found = compare_units(table(rows, shared), list(rows), control="a")
        assert (found["test"], found["reason"], found["comparisons"], found["omnibus"]) == ("none", "no_variation", [], None)


@pytest.mark.parametrize("shared", [False, True])
def test_without_a_difference_five_in_a_hundred_or_fewer_are_significant(shared, monkeypatch):
    """Four groups, three experiments, the spread the same in all groups: any difference from the control below 0.05."""
    # statsmodels empties the memory at every correction, which takes longer than all the arithmetic.
    monkeypatch.setattr(gc, "collect", lambda *_: 0)
    rng, repeats, names = np.random.default_rng(11), 1200, ["control", "a", "b", "c"]
    hits = 0
    for _ in range(repeats):
        day = rng.normal(size=3) * 2 if shared else np.zeros(3)
        found = compare_units(table({name: rng.normal(size=3) + day for name in names}, shared), names, control="control")
        hits += min(row["p_holm"] for row in found["comparisons"]) < .05
    assert hits / repeats < .05 + 2 * (.05 * .95 / repeats) ** .5


def test_the_value_of_an_experiment_is_that_of_all_its_cells():
    cells = [{"part": value, "whole": 1} for value in (1, 1, 1, 9)]
    assert unit_value(cells) == 3
    # 3 of 4 cells and 0 of 16: 3 of 20, not the mean of 75% and 0%.
    assert unit_value([{"part": 3, "whole": 4}, {"part": 0, "whole": 16}]) == .15
    assert unit_value([{"part": 0, "whole": 0}]) is None


def test_more_cells_and_images_never_raise_n():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    once = analyze_region_comparison(report, config, asked)
    # Every image a second time, as another image of the same experiment.
    for fid in list(config["field_ids"]):
        report["field_tables"][f"{fid}x"] = json.loads(json.dumps(report["field_tables"][fid]).replace(f'"field_id": "{fid}"', f'"field_id": "{fid}x"'))
        config["field_snapshot"][f"{fid}x"] = copy.deepcopy(config["field_snapshot"][fid])
        config["field_ids"].append(f"{fid}x")
    twice = analyze_region_comparison(report, config, asked)
    assert twice["comparisons"] == once["comparisons"] and twice["counts"][0]["experimental_units"] == 3
    assert twice["counts"][0]["observations"] == 2 * once["counts"][0]["observations"]


def test_a_plate_with_a_group_in_every_well_gets_its_figure():
    wells = {f"{row}{column}": [index % 7 + 1] for index, (row, column) in enumerate(itertools.product("ABCDEFGH", range(1, 13)))}
    report, config, asked = measured(wells, control="A1")
    result = analyze_region_comparison(report, config, asked)
    assert len(result["unit_summary"]) == 96 and result["p_value"]["reason"] == "one_unit"


def test_the_order_of_the_images_says_nothing():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "a": [4, 5, 9], "b": [2, 2, 4.5]}, control="DMSO")
    first = analyze_region_comparison(report, config, asked)
    config["field_ids"].reverse()
    config["field_snapshot"] = dict(reversed(config["field_snapshot"].items()))
    report["field_tables"] = dict(reversed(report["field_tables"].items()))
    second = analyze_region_comparison(report, config, asked)
    assert {key: value for key, value in second.items() if key != "source_fingerprint"} == {
        key: value for key, value in first.items() if key != "source_fingerprint"}


def test_animals_numbered_from_one_in_every_group_are_different_animals():
    report, config, asked = measured({"WT": [1, 2, 3.5], "KO": [4, 5, 9]}, shared=False, control="WT", unit="animal")
    for index, field in enumerate(config["field_snapshot"].values()):
        field["metadata"]["experimental_unit"] = f"mouse{index % 3 + 1}"
    result = analyze_region_comparison(report, config, asked)
    assert result["spec"]["design"]["kind"] == "independent" and result["spec"]["test"] == "welch-t"
    assert [row["experimental_units"] for row in result["counts"]] == [3, 3]


def test_images_that_nothing_divides_are_one_experiment():
    report, config, asked = measured({"WT": [1, 2, 3.5], "KO": [4, 5, 9]}, control="WT")
    for field in config["field_snapshot"].values():
        field["metadata"].update(experimental_unit=None, pair=None)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"] == {"shown": False, "reason": "one_unit", "from_two": False}
    assert [note["code"] for note in result["notes"]] == ["one_unit"]
    assert [row["value"] for row in result["unit_summary"]] == [pytest.approx(6), pytest.approx(2)]


def test_an_image_whose_experiment_is_not_known_never_becomes_a_further_experiment(tmp_path):
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9, 90]}, shared=False, control="DMSO",
                                     plot={"kind": "superplot", "presentation": {"version": "1.0.0"}})
    config["field_snapshot"]["drug3"]["metadata"].update(experimental_unit=None)
    result = analyze_region_comparison(report, config, asked)
    assert [row["experimental_units"] for row in result["counts"]] == [3, 3] and result["means"][1]["mean"] == pytest.approx(6)
    assert [(note["code"], note["fields"]) for note in result["notes"]] == [("images_without_unit", 1)]
    assert {row["field_id"]: row["status"] for row in result["source_field_ledger"]}["drug3"] == "experiment_unknown"
    render_common_statistics(result, tmp_path, formats=("svg",))
    assert "1 image whose experiment is not known" in (tmp_path / "figure-legend.md").read_text(encoding="utf-8")


def test_two_experiments_say_what_is_missing_and_answer_when_asked():
    report, config, asked = measured({"DMSO": [1, 2], "drug": [4, 6]}, control="DMSO")
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"] == {"shown": False, "reason": "units_needed", "from_two": True}
    assert result["notes"][0] == {"code": "units_needed", "conditions": ["DMSO", "drug"], "units": [], "needed": 1, "fields": None}
    assert len(result["unit_summary"]) == 4 and result["comparisons"] == []
    # The change is told without a test as well.
    assert result["changes"] == [{"group_a": "drug", "group_b": "DMSO", "mean_a": 5, "mean_b": 1.5, "percent_change": pytest.approx(700 / 3)}]
    now = analyze_region_comparison(report, config, {**asked, "p_from": 2})
    assert now["p_value"]["shown"] and now["comparisons"][0]["method"] == "paired t-test"


def exposures(config, by_field):
    for fid, field in config["field_snapshot"].items():
        field["image_info"]["acquisition"] = {"version": "acquisition-record/1.0.0", "channels": {"actin": {"exposure_ms": by_field(fid)}}}


def test_an_experiment_with_another_exposure_is_compared_within_itself():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    exposures(config, lambda fid: 200.0 if fid.endswith("1") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and result["notes"] == []


def test_groups_taken_differently_are_named_and_not_taken_out():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    exposures(config, lambda fid: 200.0 if fid == "drug1" else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and [(note["code"], note["units"]) for note in result["notes"]] == [("settings_differ_in_units", ["p1"])]
    assert result["counts"][1]["experimental_units"] == 3
    # Without one experiment in which the groups were taken alike, the difference may be that of the settings.
    exposures(config, lambda fid: 200.0 if fid.startswith("drug") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["reason"] == "settings_differ" and result["comparisons"] == [] and len(result["unit_summary"]) == 6
    # What does not depend on brightness is compared all the same.
    size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
    assert size["notes"] == [{"code": "no_variation", "conditions": [], "units": [], "needed": None, "fields": None}]


def cut_and_saturate(report, fid, region, **more):
    for row in report["field_tables"][fid]["rows"]:
        if row["region_id"] == region:
            row.update(more)


def test_cells_cut_by_the_edge_count_for_brightness_and_not_for_size():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    cut_and_saturate(report, "DMSO0", 7, touches_border=True)
    bright = analyze_region_comparison(report, config, asked)
    assert bright["counts"][0]["observations"] == 6 and "cut_by_image_edge" not in bright["selection"]
    size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
    assert (size["counts"][0]["observations"], size["counts"][0]["cut_observations"], size["selection"]["cut_by_image_edge"]) == (5, 1, 1)
    assert [row["selection_status"] for row in size["observation_ledger"] if row["field_id"] == "DMSO0"] == ["cut_by_image_edge", "selected"]


def test_saturated_cells_are_counted_and_stay():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    whole = analyze_region_comparison(report, config, asked)
    cut_and_saturate(report, "drug2", 19, storage_limit_fraction=.25)
    result = analyze_region_comparison(report, config, asked)
    assert (result["selection"]["saturated_observations"], result["selection"]["saturated_fields"]) == (1, 1)
    assert result["comparisons"] == whole["comparisons"]


def test_the_saved_request_is_calculated_anew_to_the_same_result():
    for shared in (True, False):
        report, config, asked = measured({"DMSO": [1, 2, 3.5], "a": [4, 5, 9], "b": [2, 2, 4.5]}, shared=shared, control="DMSO")
        result = analyze_region_comparison(report, config, asked)
        assert isinstance(parse_common_statistics_request(result["spec"]), RegionComparisonRequestV3)
        assert analyze_region_comparison(report, config, result["spec"]) == result
        # What the calculation filled in is not taken from the request.
        assert analyze_region_comparison(report, config, {**result["spec"], "test": "welch-t", "omnibus": None}) == result


@pytest.mark.parametrize("change", [{"control": "none of them"}, {"contrasts": [["DMSO", "DMSO"]]}, {"contrasts": [["a", "DMSO"], ["DMSO", "a"]]},
                                    {"conditions": ["DMSO", "DMSO"]}, {"p_from": 1}, {"missingness_confirmed": True}])
def test_a_request_that_cannot_be_meant_is_refused(change):
    with pytest.raises(ValidationError):
        RegionComparisonRequestV3.model_validate({**request(["DMSO", "a"]), **change})


@pytest.mark.parametrize("unit,noun", [("run", "experiments"), ("animal", "animals")])
def test_the_words_say_what_was_done(tmp_path, unit, noun):
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "a": [4, 5, 9], "b": [2, 2, 4.5]}, shared=unit == "run", control="DMSO", unit=unit,
                                     plot={"kind": "superplot", "presentation": {"version": "1.0.0"}})
    cut_and_saturate(report, "a0", 7, storage_limit_fraction=.5)
    result = analyze_region_comparison(report, config, asked)
    render_common_statistics(result, tmp_path, formats=("svg",))
    legend, methods = ((tmp_path / name).read_text(encoding="utf-8") for name in ("figure-legend.md", "methods.md"))
    for text in (legend, methods):
        assert noun in text and "median within" not in text and "median of" not in text and "a versus DMSO" in text
    assert f"n = 3 {noun} per condition" in legend and "the mean of all its regions" in legend
    assert ("blocks" in legend) == (unit == "run") and "(Holm)" in legend and "upper limit" in legend


@pytest.mark.parametrize("values,shown", [({"DMSO": [1, 2], "drug": [4, 5.5]}, "fewer than 3 experiments"), ({"DMSO": [1], "drug": [4]}, "one experiment"),
                                          ({"DMSO": [1, 2, 3.5]}, "one group")])
def test_a_figure_without_a_p_value_says_why(tmp_path, values, shown):
    report, config, asked = measured(values, plot={"kind": "superplot", "presentation": {"version": "1.0.0"}})
    result = analyze_region_comparison(report, config, asked)
    render_common_statistics(result, tmp_path, formats=("svg",))
    legend, methods = ((tmp_path / name).read_text(encoding="utf-8") for name in ("figure-legend.md", "methods.md"))
    assert shown in legend and shown in methods and "increased" not in legend
    assert ("drug versus DMSO: difference of the means +" in legend) == ("drug" in values)
