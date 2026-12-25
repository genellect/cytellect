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
from cytellect_analysis.acquisition_record import imaged_area_way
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


def compare(rows, shared=False, control=None, **more):
    """compare_units over these values, every group against the control."""
    against = {"contrasts": [(group, control) for group in rows if group != control]} if control else {}
    return compare_units(table(rows, shared), list(rows), **against, **more)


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
    found = compare(rows, shared, "g0")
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
    found = compare(ways, True, "A")
    assert found["omnibus"]["statistic"] == pytest.approx(float((between / 3) / (left / 12)), rel=1e-12)
    assert found["omnibus"]["p_value"] == pytest.approx(stats.f.sf(70 / 3 / (226 / 12), 3, 12), rel=1e-12)
    row = found["comparisons"][1]
    assert row["estimate"] == pytest.approx(5) and row["degrees_of_freedom"] == 12
    assert row["standard_error"] == pytest.approx(float(left / 12 * Fraction(2, 5)) ** .5, rel=1e-12)


@pytest.mark.parametrize("shared", [False, True])
def test_two_groups_are_the_t_tests_everybody_knows(shared):
    first, second = [3.1, 4.7, 5.2, 4.4], [5.0, 6.1, 8.3, 6.6]
    row = compare({"control": first, "drug": second}, shared, "control")["comparisons"][0]
    expected = stats.ttest_rel(second, first) if shared else stats.ttest_ind(second, first, equal_var=False)
    assert (row["p_value"], row["statistic"]) == (pytest.approx(expected.pvalue), pytest.approx(expected.statistic))
    assert row["ci_low"] == pytest.approx(expected.confidence_interval().low)


def test_an_experiment_that_lost_a_group_still_counts_for_the_others():
    rows = {"DMSO": [1.0, 2.2, 3.1, 2.0], "A": [2.0, 3.9, 4.2, 3.3], "B": [1.4, None, 3.9, 2.1]}
    found = compare(rows, True, "DMSO")
    fit = smf.ols("value ~ C(group, Treatment('DMSO')) + C(block)", pd.DataFrame([vars(unit) for unit in table(rows, True)])).fit()
    assert found["test"] == "block-anova-t" and len(found["units"]) == 11
    for row in found["comparisons"]:
        name = f"C(group, Treatment('DMSO'))[T.{row['group_a']}]"
        assert (row["estimate"], row["p_value"]) == (pytest.approx(fit.params[name]), pytest.approx(fit.pvalues[name]))
        # The means belong to the difference: what the model gives each group over all four experiments.
        assert row["mean_a"] - row["mean_b"] == pytest.approx(row["estimate"]) and row["mean_b"] == pytest.approx(np.mean(rows["DMSO"]))


def test_a_value_whose_experiment_holds_no_other_group_is_set_aside_until_too_many_are():
    rows = {"DMSO": [1.0, 2.2, 3.1, 2.0], "drug": [2.0, 3.9, 4.2, None]}
    found = compare(rows, True, "DMSO")
    assert found["test"] == "paired-t" and {(unit.group, unit.unit) for unit in found["units"]} == {(name, f"{name}{index}") for name in rows for index in range(3)}
    assert found["comparisons"][0]["n_b"] == 3 and found["comparisons"][0]["p_value"] == pytest.approx(stats.ttest_rel([2, 3.9, 4.2], [1, 2.2, 3.1]).pvalue)
    # With two of seven set aside the test of all values finds more: every experiment counts, as an independent one.
    rows = {"DMSO": [1.0, 2.2, 3.1, 2.0], "drug": [2.0, 3.9, None, None]}
    found = compare(rows, True, "DMSO", least=2)
    assert (found["test"], found["kind"], len(found["units"])) == ("welch-t", "independent", 6)


def test_asking_for_a_p_value_from_two_never_changes_the_kind_of_test():
    rows = {"a": [1, 2, 3, 2.4, 2.8, 1.9, None, None], "b": [2, 3.5, None, None, 4, 3.1, 5, 4.2]}
    found = [compare(rows, True, "a", least=least) for least in (3, 2)]
    assert found[0]["test"] == found[1]["test"] == "welch-t" and found[0]["comparisons"] == found[1]["comparisons"]


def test_a_pair_is_compared_in_every_experiment_that_holds_both():
    rows = {"a": [1, 2, 3, 2.4, 2.8], "b": [2, 3.5, 4.1, 3, 4], "c": [4, 6, 5.5, None, None]}
    for method, test in (("separate-variance", stats.ttest_rel), ("rank", stats.wilcoxon)):
        first, second = compare(rows, True, "a", method=method)["comparisons"]
        assert (first["n_a"], first["p_value"]) == (5, pytest.approx(test(rows["b"], rows["a"]).pvalue))
        assert (second["n_a"], second["p_value"]) == (3, pytest.approx(test(rows["c"][:3], rows["a"][:3]).pvalue))


def test_the_model_is_the_same_to_the_last_bit_on_every_processor():
    """Export and replay compare a saved result bit by bit, on whatever machine they run."""
    rows = {"DMSO": [0.1, 0.22, 0.31, 0.2], "A": [0.2, 0.39, 0.42, 0.33], "B": [0.14, None, 0.39, 0.21]}
    row = compare(rows, True, "DMSO")["comparisons"][1]
    assert [row[key].hex() for key in ("estimate", "standard_error", "statistic", "mean_a")] == [
        "0x1.9d0369d0369cfp-5", "0x1.5aaf38702c5d7p-6", "0x1.30fa9372a90fdp+1", "0x1.081b4e81b4e82p-2"]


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
    found = compare(rows, shared, "a", method=method)
    assert (found["test"], found["omnibus_test"]) == (test, omnibus) and (found["omnibus"] is None) == (omnibus is None)
    assert len(found["comparisons"]) == 2 and all(row["p_holm"] >= row["p_value"] for row in found["comparisons"])


def test_groups_are_tested_together_and_the_wanted_differences_one_by_one():
    rows = {"a": [1, 2, 3.5], "b": [2, 3.7, 4.1], "c": [4, 6, 5.5]}
    three = compare(rows)
    assert three["comparisons"] == [] and three["omnibus"]["p_value"] < 1
    chosen = compare(rows, contrasts=[["c", "b"]])["comparisons"]
    assert [(row["group_a"], row["group_b"]) for row in chosen] == [("c", "b")] and chosen[0]["p_holm"] == chosen[0]["p_value"]


def test_too_few_experiments_are_drawn_and_not_tested():
    one = compare({"a": [1], "b": [2]}, True, "a")
    assert (one["test"], one["reason"], one["kind"]) == ("none", "units_needed", "paired")
    rows = {"a": [1, 2], "b": [4, 5.5]}
    assert compare(rows, False, "a")["test"] == "none"
    assert compare(rows, False, "a", least=2)["comparisons"][0]["p_value"] == pytest.approx(stats.ttest_ind([4, 5.5], [1, 2], equal_var=False).pvalue)
    # A group with too few is left out of the test and named; the others are tested.
    mixed = compare({"a": [1, 2, 3.2], "b": [4, 5.5, 5], "c": [9]}, False, "a")
    assert mixed["test"] == "welch-t" and mixed["left_out"] == [{"condition": "c", "units": 1, "needed": 2}] and mixed["groups"] == ["a", "b"]


def test_values_without_any_spread_have_no_p_value():
    for shared, rows in ((True, {"a": [1, 2, 3], "b": [2, 3, 4]}), (False, {"a": [1, 1, 1], "b": [2, 2, 2], "c": [2, 2, 2]}),
                         (True, {"a": [.1, .2, .3], "b": [.2, .3, .4], "c": [.7, .8, .9]})):
        found = compare(rows, shared, "a")
        assert (found["test"], found["reason"], found["comparisons"], found["omnibus"]) == ("none", "no_variation", [], None)


def test_one_pair_without_spread_does_not_take_the_others_with_it():
    rows = {"a": [1, 2, 3.5], "same": [2, 3, 4.5], "b": [2, 3.7, 9]}
    found = compare(rows, True, "a", method="separate-variance")
    assert [row["group_a"] for row in found["comparisons"]] == ["b"] and found["groups"] == ["a", "b"]
    assert found["untested"] == [{"group_a": "same", "group_b": "a", "reason": "no_variation"}]


def test_no_wanted_difference_is_not_said_to_lack_experiments():
    rows = {"a": [1, 2, 3.5, 4, 2], "b": [2, 3, 4.6, 9, 1], "c": [2, 3.7, 9, 2, 2]}
    assert compare(rows, True, method="separate-variance")["reason"] == "none_chosen"
    assert compare({key: rows[key] for key in "ab"}, True)["reason"] == "none_chosen"


@pytest.mark.parametrize("shared", [False, True])
def test_without_a_difference_five_in_a_hundred_or_fewer_are_significant(shared, monkeypatch):
    """Four groups, three experiments, the spread the same in all groups: any difference from the control below 0.05."""
    # statsmodels empties the memory at every correction, which takes longer than all the arithmetic.
    monkeypatch.setattr(gc, "collect", lambda *_: 0)
    rng, repeats, names = np.random.default_rng(11), 1200, ["control", "a", "b", "c"]
    hits = 0
    for _ in range(repeats):
        day = rng.normal(size=3) * 2 if shared else np.zeros(3)
        found = compare({name: rng.normal(size=3) + day for name in names}, shared, "control")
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


def test_two_experiments_say_what_is_missing_and_answer_when_asked():
    report, config, asked = measured({"DMSO": [1, 2], "drug": [4, 6]}, control="DMSO")
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"] == {"shown": False, "reason": "units_needed", "from_two": True}
    assert result["notes"][0] == {"code": "units_needed", "conditions": ["DMSO", "drug"], "units": [], "needed": 1, "fields": None}
    assert len(result["unit_summary"]) == 4 and result["comparisons"] == []
    now = analyze_region_comparison(report, config, {**asked, "p_from": 2})
    assert now["p_value"]["shown"] and now["comparisons"][0]["method"] == "paired t-test"


def test_no_p_value_is_promised_from_two_where_two_are_not_there_either():
    result = analyze_region_comparison(*measured({"DMSO": [1], "a": [2, 3], "b": [3, 5]}, shared=False, control="DMSO"))
    assert result["p_value"] == {"shown": False, "reason": "units_needed", "from_two": False}
    # Others are tested, and from two the control could be as well.
    result = analyze_region_comparison(*measured({"DMSO": [1, 2], "a": [2, 3, 5], "b": [3, 5, 4], "c": [7, 5, 6]}, shared=False, control="DMSO"))
    assert result["p_value"] == {"shown": True, "reason": None, "from_two": True} and result["omnibus"]["conditions"] == ["a", "b", "c"]


def test_an_experiment_that_says_nothing_in_the_test_is_not_counted_in_n():
    report, config, asked = measured({"DMSO": [1, 2, 3.5, 60], "drug": [4, 5, 9]}, control="DMSO")
    result = analyze_region_comparison(report, config, asked)
    assert [row["experimental_units"] for row in result["counts"]] == [3, 3] and result["means"][0]["mean"] == pytest.approx(result["comparisons"][0]["mean_b"])
    assert [(note["code"], note["units"], note["conditions"]) for note in result["notes"]] == [("units_not_compared", ["p3"], ["DMSO"])]
    assert [row["experimental_unit"] for row in result["unit_summary"] if not row["tested"]] == ["p3"] and result["estimates"]["n_pairs"] == 3


def test_the_means_of_the_figure_are_those_that_the_test_compares(tmp_path):
    """The bright day has no B: its plain mean would stand below the control although it is higher on every day."""
    report, config, asked = measured({"DMSO": [10, 20, 30, 100], "A": [14, 25, 37, 110], "B": [16, 27, 38]}, control="DMSO")
    result = analyze_region_comparison(report, config, asked)
    means, rows = {row["condition"]: row["mean"] for row in result["means"]}, {row["group_a"]: row for row in result["comparisons"]}
    assert means["B"] - means["DMSO"] == pytest.approx(rows["B"]["estimate"]) and rows["B"]["estimate"] > 0 and means["DMSO"] == pytest.approx(40)
    figure = render_common_statistics(result, tmp_path, formats=("svg",))
    assert figure and "least squares" in (tmp_path / "figure-legend.md").read_text(encoding="utf-8")


def test_two_of_one_group_in_one_litter_are_one_value():
    report, config, asked = measured({"WT": [1, 5, 2, 7, 4, 4], "KO": [4, 4, 5, 9, 9, 5]}, control="WT", unit="animal")
    for index, field in enumerate(config["field_snapshot"].values()):
        field["metadata"].update(pair=f"litter{index % 6 // 2}", experimental_unit=f"mouse{index}")
    result = analyze_region_comparison(report, config, asked)
    pairs = [np.mean(own) * 2 for own in ([1, 5], [2, 7], [4, 4])], [np.mean(own) * 2 for own in ([4, 4], [5, 9], [9, 5])]
    assert result["comparisons"][0]["n_a"] == 3 and result["comparisons"][0]["p_value"] == pytest.approx(stats.ttest_rel(*pairs).pvalue)


def test_an_image_whose_experiment_is_not_known_never_becomes_a_further_experiment(tmp_path):
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9, 90]}, shared=False, control="DMSO")
    config["field_snapshot"]["drug3"]["metadata"].update(experimental_unit=None)
    result = analyze_region_comparison(report, config, asked)
    assert [row["experimental_units"] for row in result["counts"]] == [3, 3] and result["means"][1]["mean"] == pytest.approx(6)
    assert [(note["code"], note["fields"]) for note in result["notes"]] == [("images_without_unit", 1)]
    assert {row["field_id"]: row["status"] for row in result["source_field_ledger"]}["drug3"] == "experiment_unknown"
    render_common_statistics(result, tmp_path, formats=("svg",))
    assert "1 image whose experiment is not known" in (tmp_path / "figure-legend.md").read_text(encoding="utf-8")


def test_an_experiment_without_any_cell_is_named():
    report, config, asked = measured({"DMSO": [1, 2, 3.5, 2], "drug": [4, 5, 9, 1]}, shared=False, control="DMSO")
    empty(report, "drug3")
    result = analyze_region_comparison(report, config, asked)
    assert [row["experimental_units"] for row in result["counts"]] == [4, 3]
    assert [(note["code"], note["units"], note["conditions"]) for note in result["notes"]] == [("units_without_value", ["drug3"], ["drug"])]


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
    assert result["changes"][0]["percent_change"] == pytest.approx(200)
    # What does not depend on brightness is compared all the same.
    size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
    assert size["notes"] == [{"code": "no_variation", "conditions": [], "units": [], "needed": None, "fields": None}]


def test_settings_are_judged_by_the_images_that_are_compared():
    """One experiment with both groups taken alike does not make eight independent ones comparable, and how often a setting
    was used counts, not only that it occurs."""
    values = {"DMSO": [1, 2, 3.5, 2], "drug": [4, 5, 9, 7]}
    report, config, asked = measured(values, shared=False, control="DMSO")
    exposures(config, lambda fid: 100.0 if fid.startswith("DMSO") or fid == "drug0" else 400.0)
    assert analyze_region_comparison(report, config, asked)["p_value"]["reason"] == "settings_differ"
    # Half of the images alike: compared, and said.
    exposures(config, lambda fid: 100.0 if fid.startswith("DMSO") or fid in ("drug0", "drug1") else 400.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and [note["code"] for note in result["notes"]] == ["settings_differ"]
    # A group that is not tested says nothing about the others.
    report, config, asked = measured({**values, "other": [3]}, shared=False, control="DMSO")
    exposures(config, lambda fid: 400.0 if fid.startswith("other") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and [note["code"] for note in result["notes"]] == ["groups_not_tested"]


def test_only_the_difference_that_was_taken_differently_has_no_p_value():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "a": [4, 5, 9], "b": [2, 2, 4.5]}, shared=False, control="DMSO")
    exposures(config, lambda fid: 400.0 if fid.startswith("a") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert [(row["group_a"], row["group_b"]) for row in result["comparisons"]] == [("b", "DMSO")] and result["omnibus"] is None
    assert [(note["code"], note["conditions"]) for note in result["notes"]] == [("settings_differ", ["a"])] and result["method_settings"]["withheld"] == [
        {"group_a": "a", "group_b": "DMSO", "reason": "settings_differ"}]


def test_what_was_taken_differently_is_said_for_every_group():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "a": [4, 5, 9], "b": [2, 2, 4.5]}, control="DMSO")
    exposures(config, lambda fid: 400.0 if fid.startswith("a") or fid == "b1" else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert [(note["code"], note["conditions"], note["units"]) for note in result["notes"]] == [
        ("settings_differ", ["a"], []), ("settings_differ_in_units", [], ["p1"])]
    assert result["acquisition"]["units_with_other_settings"] == ["p0", "p1", "p2"] and [row["group_a"] for row in result["comparisons"]] == ["b"]


def test_the_days_are_said_and_the_p_value_stays():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, shared=False, control="DMSO")
    for fid, field in config["field_snapshot"].items():
        field["metadata"]["acquisition_date"] = "2026-03-02" if fid.startswith("DMSO") else "2026-06-02"
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and [(note["code"], note["conditions"]) for note in result["notes"]] == [("days_differ", ["drug"])]


def test_numbers_of_files_with_different_bits_are_not_averaged_into_one_p_value():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    for fid in ("DMSO2", "drug2"):
        for channel in report["field_tables"][fid]["channel_provenance"]:
            channel["dtype"] = "uint8"
    result = analyze_region_comparison(report, config, asked)
    assert (result["p_value"]["reason"], [note["code"] for note in result["notes"]]) == ("storage_differs", ["storage_differs"])
    size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
    assert "storage_differs" not in [note["code"] for note in size["notes"]]


def test_images_that_show_as_much_are_alike_whatever_their_pixels():
    def info(width, size=None):
        return {"shape": [1000, width], "calibration": size and {"pixel_size_x_um": size, "pixel_size_y_um": size}}
    # A camera with 2 × 2 binning shows the same area; a few rows cut off hardly less.
    assert len(set(imaged_area_way({"a": info(1000, .5), "b": info(250, 1.0), "c": info(980, .5)}).values())) == 1
    assert len(set(imaged_area_way({"a": info(1000, .5), "b": info(1000, .25)}).values())) == 2
    # Without a pixel size in every image only the pixels are known.
    assert len(set(imaged_area_way({"a": info(1000, .5), "b": info(500)}).values())) == 2


def test_a_percentage_is_given_only_where_it_means_something():
    """A brightness above the background can be around zero: a percentage of nearly nothing says nothing."""
    around = analyze_region_comparison(*measured({"DMSO": [1, 4, 9], "drug": [30, 35, 41]}, shared=False, control="DMSO"))
    assert around["comparisons"][0]["percent_change"] == pytest.approx(100 * (106 / 14 - 1))
    noise = analyze_region_comparison(*measured({"DMSO": [.1, .2, 9], "drug": [30, 35, 41]}, shared=False, control="DMSO"))
    assert noise["comparisons"][0]["percent_change"] is None and noise["changes"][0]["percent_change"] is None


def empty(report, *fields):
    for fid in fields:
        report["field_tables"][fid].update(rows=[], status="no_regions")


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
    assert shown in legend and shown in methods and "higher" not in legend
    assert ("drug versus DMSO: difference of the means +" in legend) == ("drug" in values)


PARTIAL = {
    "an experiment lost a group": ({"DMSO": [1, 2, 3.5, 2.2], "A": [4, 5, 9, 6], "B": [3, 4, 4.4]}, True),
    "a group in one experiment only": ({"DMSO": [1, 2, 3.5], "A": [4, 5, 9], "B": [3]}, True),
    "an experiment that says nothing": ({"DMSO": [1, 2, 3.5, 2.2], "drug": [4, 5, 9]}, True),
    "nothing can be tested": ({"DMSO": [1, 2], "drug": [4]}, True),
    "ordinary names": ({"Control": [1, 2, 3.5, 2.6], "Treated": [2, 2.8, 4.4, 3.1]}, False),
    "one group": ({"DMSO": [1, 2, 3.5]}, False),
    "many animals": ({"left": [index % 5 + 1.5 for index in range(24)], "right": [index % 7 + 2.5 for index in range(24)]}, True)}


@pytest.mark.parametrize("name", PARTIAL)
@pytest.mark.parametrize("plot", [{"kind": "superplot", "presentation": {"version": "1.0.0"}}, {"kind": "superplot", "language": "ja"}, None])
def test_every_shape_of_an_experiment_gets_its_figure(tmp_path, name, plot):
    values, shared = PARTIAL[name]
    report, config, asked = measured(values, shared=shared, control=next(iter(values)), **({"plot": plot} if plot else {}))
    result = analyze_region_comparison(report, config, asked)
    render_common_statistics(result, tmp_path, formats=("svg",))
    legend = (tmp_path / "figure-legend.md").read_text(encoding="utf-8")
    assert (tmp_path / "figure.svg").stat().st_size > 1000 and "median" not in legend
    assert ("Drawn pale" in legend) == (name == "an experiment that says nothing")


def test_a_group_without_any_value_keeps_its_place(tmp_path):
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9], "toxic": [2, 2, 2]}, control="DMSO")
    empty(report, "toxic0", "toxic1", "toxic2")
    result = analyze_region_comparison(report, config, asked)
    assert [row["experimental_units"] for row in result["counts"]] == [3, 3, 0] and result["comparisons"][0]["n_a"] == 3
    render_common_statistics(result, tmp_path, formats=("svg",))
    assert "3 experiments without any value: p0 (toxic), p1 (toxic) and p2 (toxic)" in (tmp_path / "figure-legend.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("conditions,contrast,title", [
    (["DMSO", "drug"], None, "higher with drug than with DMSO"), (["drug", "DMSO"], ["drug", "DMSO"], "higher with drug than with DMSO"),
    (["DMSO", "drug"], ["DMSO", "drug"], "lower with DMSO than with drug")])
def test_the_first_sentence_says_what_the_numbers_say(tmp_path, conditions, contrast, title):
    report, config, asked = measured({"DMSO": [6, 7, 8.5], "drug": [9, 9.6, 12]}, **({"contrasts": [contrast]} if contrast else {"control": "DMSO"}))
    result = analyze_region_comparison(report, config, {**asked, "conditions": conditions})
    render_common_statistics(result, tmp_path, formats=("svg",))
    legend = (tmp_path / "figure-legend.md").read_text(encoding="utf-8")
    row = result["comparisons"][0]
    size = f"{abs(row['percent_change']):.0f}%"
    assert f"was about {size} {title}" in legend.splitlines()[0] and f"difference of {'+' if row['estimate'] > 0 else '−'}{size} (95% CI" in legend
    assert result["estimates"]["difference"]["estimate"] == pytest.approx(row["estimate"])


def test_from_two_is_said_only_where_two_are_compared(tmp_path):
    for count, said in ((2, True), (3, False)):
        report, config, asked = measured({"DMSO": [1, 2, 3][:count], "drug": [4, 6, 9][:count]}, control="DMSO", p_from=2)
        render_common_statistics(analyze_region_comparison(report, config, asked), tmp_path / str(count), formats=("svg",))
        assert ("only very large differences" in (tmp_path / str(count) / "methods.md").read_text(encoding="utf-8")) == said
