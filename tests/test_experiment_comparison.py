"""Region comparison 3.0.0: one value per experiment or animal, and the test that follows from the shape of the experiment.

The numbers are written by hand or drawn at random; no image is imitated. Published answers: test_statistics_published.py."""
import copy
import gc
import html
import itertools
import json
import re
from collections import Counter
from dataclasses import replace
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
from cytellect_analysis.experiment_comparison import Unit, compare_units, mean, unit_value
from cytellect_analysis.experiment_comparison_images import SETTINGS, Taken
from cytellect_analysis.figure_images import representative_fields
from cytellect_analysis.unit_inference import holm
from pydantic import ValidationError
from scipy import stats
from statsmodels.stats.multitest import multipletests
from test_compartment_observations import compartment_fixture
from test_region_comparison import comparison_fixture, comparison_request

SELECTION = comparison_request(metric="mean").model_dump(mode="json")["selection"]


def table(rows, shared=False):
    """{group: [value of experiment 1, 2, …]} as units; ``shared``: every experiment holds all the groups."""
    return [Unit(group, f"{group}{index}", float(value), f"run {index}" if shared else None)
            for group, values in rows.items() for index, value in enumerate(values) if value is not None]


def compare(rows, shared=False, control=None, **more):
    """compare_units over these values, every group against the control."""
    against = {"contrasts": [(group, control) for group in rows if group != control]} if control else {}
    return compare_units(table(rows, shared), list(rows), **against, **more)


def recorded(units, settings):
    """What the files record about these values, for ``compare_units``: every one has a single image, with the setting that
    ``settings`` gives for the unit, or none where it gives None."""
    return Taken({(unit.group, unit.unit): [unit.unit] for unit in units}, {SETTINGS: [{unit.unit: own for unit in units if (own := settings(unit)) is not None}]})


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
    assert found["test"] == "block-anova-t" and sum(map(len, found["tested"].values())) == 11
    for row in found["comparisons"]:
        name = f"C(group, Treatment('DMSO'))[T.{row['group_a']}]"
        assert (row["estimate"], row["p_value"]) == (pytest.approx(fit.params[name]), pytest.approx(fit.pvalues[name]))
        assert (row["ci_low"], row["ci_high"]) == pytest.approx(tuple(fit.conf_int().loc[name]))
        # A difference has the mean of the control, and what the group would have in its experiments; the figure shows the plain ones.
        change = found["changes"][row["group_a"], "DMSO"]
        assert change.mean_a - change.mean_b == pytest.approx(row["estimate"]) and change.mean_b == pytest.approx(np.mean(rows["DMSO"]))
    assert found["shown"]["B"].mean == pytest.approx((1.4 + 3.9 + 2.1) / 3) != pytest.approx(found["changes"]["B", "DMSO"].mean_a)


def test_a_value_whose_experiment_holds_no_other_group_is_set_aside_until_too_many_are():
    rows = {"DMSO": [1.0, 2.2, 3.1, 2.0], "drug": [2.0, 3.9, 4.2, None]}
    found = compare(rows, True, "DMSO")
    assert found["test"] == "paired-t" and {name: [unit.unit for unit in own.units] for name, own in found["shown"].items()} == {name: [f"{name}{index}" for index in range(3)] for name in rows}
    assert found["comparisons"][0]["n_b"] == 3 and found["comparisons"][0]["p_value"] == pytest.approx(stats.ttest_rel([2, 3.9, 4.2], [1, 2.2, 3.1]).pvalue)
    # With two of seven set aside the test of all values finds more: every experiment counts, as an independent one.
    rows = {"DMSO": [1.0, 2.2, 3.1, 2.0], "drug": [2.0, 3.9, None, None]}
    found = compare(rows, True, "DMSO", least=2)
    assert (found["test"], found["kind"], [len(own.units) for own in found["shown"].values()]) == ("welch-t", "independent", [4, 2])


@pytest.mark.parametrize("control,drug,test", [(6, 4, "paired-t"), (5, 3, "welch-t")])
def test_one_value_in_five_is_the_most_that_is_set_aside(control, drug, test):
    """Two of ten values stand alone in their experiment, or two of eight."""
    found = compare({"DMSO": [1.0, 2.2, 3.1, 2.0, 2.6, 1.7][:control], "drug": [2.0, 3.9, 4.2, 2.9][:drug]}, True, "DMSO")
    assert found["test"] == test and len(found["shown"]["DMSO"].units) == (drug if test == "paired-t" else control)


LINES = {"HeLa DMSO": [100, 160, 230], "HeLa drug": [118, 181, 247], "A549 DMSO": [90, 150, 240], "A549 drug": [110, 168, 262]}


def lines(rows):
    """Cell lines of which each has runs of its own; every run holds the control and the drug."""
    return [Unit(group, f"{group}{index}", float(value), f"{group.split()[0]} {index}") for group, values in rows.items() for index, value in enumerate(values)]


def test_a_second_cell_line_takes_nothing_from_the_first():
    """The drug adds about 19 in every run, and the runs differ much more. Every line is compared within its own runs, with the
    residual of both: four degrees of freedom instead of the two that a line has alone."""
    wanted = [("HeLa drug", "HeLa DMSO"), ("A549 drug", "A549 DMSO")]
    found, alone = compare_units(lines(LINES), list(LINES), contrasts=wanted), compare_units(lines(LINES)[:6], list(LINES)[:2], contrasts=wanted[:1])
    fit = smf.ols("value ~ 0 + C(group) + C(block)", pd.DataFrame([vars(unit) for unit in lines(LINES)])).fit()
    for row in found["comparisons"]:
        reference = fit.t_test(f"C(group)[{row['group_a']}] - C(group)[{row['group_b']}]")
        assert (row["test"], row["degrees_of_freedom"], row["estimate"]) == ("block-anova-t", 4, pytest.approx(float(np.squeeze(reference.effect))))
        assert row["p_value"] == pytest.approx(float(reference.pvalue)) and row["p_value"] < .001
    assert (alone["comparisons"][0]["test"], alone["comparisons"][0]["estimate"]) == ("paired-t", pytest.approx(found["comparisons"][0]["estimate"]))
    # Nobody asked whether the control of one line equals the drug of the other, and no run could say it.
    assert (found["omnibus"], found["omnibus_state"], found["untested"], found["withheld"]) == (None, None, [], [])
    nothing = compare_units(lines(LINES), list(LINES))
    assert (nothing["omnibus"], nothing["omnibus_state"], nothing["reason"], nothing["kind"]) == (None, None, "none_chosen", "paired")
    # A difference between the lines is one of independent values, and leaves the others as they are. The drug says nothing new about
    # the spread: in a run with a high control it is high as well.
    both = compare_units(lines(LINES), list(LINES), contrasts=[*wanted, ("A549 DMSO", "HeLa DMSO")])["comparisons"]
    assert (both[2]["test"], both[2]["p_value"]) == ("welch-t", pytest.approx(stats.ttest_ind(LINES["A549 DMSO"], LINES["HeLa DMSO"], equal_var=False).pvalue))
    assert [row["p_value"] for row in both[:2]] == [row["p_value"] for row in found["comparisons"]]


def test_a_group_with_cultures_of_its_own_takes_nothing_from_the_others():
    """The control and the drug share three experiments; the third group shares one of its four."""
    rows = {"DMSO": [100, 160, 230], "drug": [118, 181, 247], "other": [130, 90, 170, 150]}
    units = [Unit(group, f"{group}{index}", float(value), f"run {index}" if group != "other" or index == 0 else None) for group, values in rows.items() for index, value in enumerate(values)]
    drug, other = compare_units(units, list(rows), contrasts=[("drug", "DMSO"), ("other", "DMSO")])["comparisons"]
    assert (drug["test"], drug["p_value"]) == ("paired-t", pytest.approx(stats.ttest_rel(rows["drug"], rows["DMSO"]).pvalue))
    assert (other["test"], other["n_a"], other["n_b"]) == ("welch-t", 4, 3)


def test_how_many_experiments_a_pair_needs_is_counted_from_those_that_hold_both():
    """All three groups are linked by experiments; a and b share one of them, so two more are needed."""
    rows = {"a": [1, 2, 3.4, None, None], "b": [None, None, 3.1, 4.4, 5.2], "c": [1.5, 2.7, 3.3, 4.9, 6]}
    found = compare(rows, True, contrasts=[("a", "b")], method="separate-variance")
    assert found["untested"] == [{"group_a": "a", "group_b": "b", "reason": "units_needed", "needed": 2}]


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
    found = compare(rows, True, "DMSO")
    assert [value.hex() for value in (*(found["comparisons"][1][key] for key in ("estimate", "standard_error", "statistic")), found["changes"]["B", "DMSO"].mean_a)] == [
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


def test_the_analysis_of_variance_with_a_spread_for_every_group_is_that_of_welch():
    """The digits of the last place are those of this calculation on every processor; SciPy's change with it."""
    rows = {"a": [1000.1, 1002.4, 1003.5, 1002.2], "b": [1002.3, 1003.7, 1004.1], "c": [1004.4, 1019.6, 1005.5, 1009.9, 1007.1]}
    found = compare(rows, method="separate-variance")["omnibus"]
    expected = stats.f_oneway(*rows.values(), equal_var=False)
    assert (found["statistic"], found["p_value"]) == (pytest.approx(expected.statistic, rel=1e-9), pytest.approx(expected.pvalue, rel=1e-9))
    assert found["statistic"].hex() == "0x1.b1b73bf7eaa1fp+1" and compare({**rows, "d": [5, 5, 5]}, method="separate-variance")["omnibus"] is None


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
    assert result["notes"][0] == {"code": "units_needed", "conditions": ["DMSO", "drug"], "units": [], "needed": 1, "fields": None, "limit_from": None}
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


def gains(config, by_field):
    """What the files record: a setting that nothing makes up for. Exposures: test_experiment_comparison_brightness.py."""
    for fid, field in config["field_snapshot"].items():
        field["image_info"]["acquisition"] = {"version": "acquisition-record/1.0.0", "channels": {"actin": {"gain": by_field(fid)}}}


def test_an_experiment_with_other_settings_is_compared_within_itself():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    gains(config, lambda fid: 200.0 if fid.endswith("1") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and result["notes"] == []


def test_groups_taken_differently_are_named_and_not_taken_out():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    gains(config, lambda fid: 200.0 if fid == "drug1" else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and [(note["code"], note["units"]) for note in result["notes"]] == [("settings_differ_in_units", ["p1"])]
    assert result["counts"][1]["experimental_units"] == 3
    # Both values of the experiment are named, and what the change would be without it.
    assert [row["experimental_unit"] for row in result["unit_summary"] if row["other_settings"]] == ["p1", "p1"]
    assert result["without_other_settings"]["units"] == ["p1"] and result["changes"][0]["percent_change"] == pytest.approx(200)
    assert result["without_other_settings"]["changes"][0]["percent_change"] == pytest.approx(100 * (13 / 4 - 1))
    # Without one experiment in which the groups were taken alike, the difference may be that of the settings.
    gains(config, lambda fid: 200.0 if fid.startswith("drug") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["reason"] == "settings_differ" and result["comparisons"] == [] and len(result["unit_summary"]) == 6
    assert result["without_other_settings"] is None and not any(row["other_settings"] for row in result["unit_summary"])
    assert result["changes"][0]["percent_change"] == pytest.approx(200)
    # What does not depend on brightness is compared all the same.
    size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
    assert size["notes"] == [{"code": "no_variation", "conditions": [], "units": [], "needed": None, "fields": None, "limit_from": None}]


def test_settings_are_judged_by_the_images_that_are_compared():
    """One experiment with both groups taken alike does not make eight independent ones comparable, and how often a setting
    was used counts, not only that it occurs."""
    values = {"DMSO": [1, 2, 3.5, 2], "drug": [4, 5, 9, 7]}
    report, config, asked = measured(values, shared=False, control="DMSO")
    gains(config, lambda fid: 100.0 if fid.startswith("DMSO") or fid == "drug0" else 400.0)
    assert analyze_region_comparison(report, config, asked)["p_value"]["reason"] == "settings_differ"
    # Half of the images alike: compared, and said.
    gains(config, lambda fid: 100.0 if fid.startswith("DMSO") or fid in ("drug0", "drug1") else 400.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and [(note["code"], note["conditions"], note["units"]) for note in result["notes"]] == [
        ("settings_differ_in_part", ["drug"], ["drug2", "drug3"])]
    # Those that were taken in another way than most can be left out.
    assert [row["experimental_unit"] for row in result["unit_summary"] if row["other_settings"]] == ["drug2", "drug3"]
    assert result["without_other_settings"]["changes"][0]["mean_a"] == pytest.approx(4.5) and result["changes"][0]["mean_a"] == pytest.approx(6.25)
    # A group with one experiment, taken differently, says nothing about the others; it is drawn, so it is named.
    report, config, asked = measured({**values, "other": [3]}, shared=False, control="DMSO")
    gains(config, lambda fid: 400.0 if fid.startswith("other") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and [(note["code"], note["conditions"]) for note in result["notes"]] == [("groups_not_tested", ["other"]), ("settings_differ", ["other"])]


def test_only_the_difference_that_was_taken_differently_has_no_p_value():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "a": [4, 5, 9], "b": [2, 2, 4.5]}, shared=False, control="DMSO")
    gains(config, lambda fid: 400.0 if fid.startswith("a") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["acquisition"]["test_withheld"] == ["acquisition_settings_differ"]
    assert [(row["group_a"], row["group_b"]) for row in result["comparisons"]] == [("b", "DMSO")] and result["omnibus"] is None
    assert [(note["code"], note["conditions"]) for note in result["notes"]] == [("settings_differ", ["a"])] and result["method_settings"]["withheld"] == [
        {"group_a": "a", "group_b": "DMSO", "reason": "settings_differ"}]


def test_what_was_taken_differently_is_said_for_every_group():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "a": [4, 5, 9], "b": [2, 2, 4.5]}, control="DMSO")
    gains(config, lambda fid: 400.0 if fid.startswith("a") or fid == "b1" else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert [(note["code"], note["conditions"], note["units"]) for note in result["notes"]] == [
        ("settings_differ", ["a"], []), ("settings_differ_in_units", ["b"], ["p1"])]
    assert result["acquisition"]["units_with_other_settings"] == ["p1"] and [row["group_a"] for row in result["comparisons"]] == ["b"]


def test_the_days_are_said_and_the_p_value_stays():
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, shared=False, control="DMSO")
    for fid, field in config["field_snapshot"].items():
        field["metadata"]["acquisition_date"] = "2026-03-02" if fid.startswith("DMSO") else "2026-06-02"
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and [(note["code"], note["conditions"]) for note in result["notes"]] == [("days_differ", ["drug"])]


def test_one_day_in_common_is_enough_for_the_days():
    """The groups were imaged on one day in the first experiment and on different days in the others: nothing is said. Without the
    one day it is."""
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    for common in (True, False):
        for fid, field in config["field_snapshot"].items():
            field["metadata"]["acquisition_date"] = f"2026-03-0{int(fid[-1]) * 2 + 1 + (fid.startswith('drug') and not (common and fid[-1] == '0'))}"
        assert [note["code"] for note in analyze_region_comparison(report, config, asked)["notes"]] == ([] if common else ["days_differ"])


def test_every_experiment_counts_the_same_however_many_images_it_has():
    """Two of four cultures of the drug were taken with the other setting, with five images each; the others have one."""
    report, config, asked = measured({"DMSO": [10, 12, 11, 13], "drug": [15, 18, *range(20, 30)]}, shared=False, control="DMSO")
    for index in range(12):
        config["field_snapshot"][f"drug{index}"]["metadata"]["experimental_unit"] = f"drug {index if index < 2 else 2 + (index - 2) // 5}"
    gains(config, lambda fid: 400.0 if fid.startswith("drug") and int(fid[4:]) > 1 else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and [note["code"] for note in result["notes"]] == ["settings_differ_in_part"] and result["counts"][1]["experimental_units"] == 4


def test_a_count_per_image_is_not_tested_across_images_that_show_another_area(tmp_path):
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, shared=False, control="DMSO")
    for fid, table in report["field_tables"].items():
        size = {"pixel_size_x_um": .32, "pixel_size_y_um": .32, "source": "file"} if fid.startswith("DMSO") else {"pixel_size_x_um": .16, "pixel_size_y_um": .16, "source": "file"}
        table["calibration"] = config["field_snapshot"][fid]["image_info"]["calibration"] = size
        for row in table["rows"]:
            row.update(area_um2=row["area_px"] * (size["pixel_size_x_um"] * size["pixel_size_y_um"]), area_missing_reason=None)
    counted = {**asked, "selection": {"source": "field-summary", "version": "1.0.0", "region_set_id": "regions", "metric": "nucleus_count"}}
    result = analyze_region_comparison(report, config, counted)
    assert result["p_value"]["reason"] == "pixel_sizes_differ" and "the images of drug mostly have another area than those of DMSO" in pictured(result, tmp_path)[0]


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
    assert ("Drawn pale" in legend) == (name in ("an experiment that says nothing", "nothing can be tested"))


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


# ---- What is compared with what is decided once; the figure, n, the means and the sentences read it ----

def named(values, **more):
    """As ``measured``, for groups whose names cannot be part of an identifier."""
    report, config, asked = measured({f"g{index}": own for index, own in enumerate(values.values())}, **more)
    for field in config["field_snapshot"].values():
        field["metadata"]["condition"] = list(values)[int(field["metadata"]["condition"][1:])]
    return report, config, {**asked, "conditions": list(values)}


def pictured(result, folder):
    """The legend, Methods and the values of the figure."""
    render_common_statistics(result, folder, formats=("svg",))
    data = json.loads((folder / "figure-data.json").read_text(encoding="utf-8"))
    return (folder / "figure-legend.md").read_text(encoding="utf-8"), (folder / "methods.md").read_text(encoding="utf-8"), data


def p_values(result):
    return {(row["group_a"], row["group_b"]): row["p_value"] for row in result["comparisons"]}


@pytest.mark.parametrize("shared", [False, True])
def test_a_group_taken_differently_is_in_no_test_and_changes_none(tmp_path, shared):
    """Without this a difference in the settings alone gives a P value for all groups together, and its spread is taken for theirs."""
    values = {"DMSO": [10, 15, 20, 12], "a": [42, 63, 84, 51], "b": [12, 18, 23, 14]}
    for choice in ({"control": "DMSO"}, {"contrasts": [["b", "DMSO"]]}):
        report, config, asked = measured(values, shared=shared, **choice)
        gains(config, lambda fid: 400.0 if fid.startswith("a") else 100.0)
        result = analyze_region_comparison(report, config, asked)
        alone = analyze_region_comparison(*measured({key: values[key] for key in ("DMSO", "b")}, shared=shared, control="DMSO"))
        assert result["omnibus"] is None and p_values(result) == p_values(alone) and result["spec"]["test"] == ("paired-t" if shared else "welch-t")
        assert [(note["code"], note["conditions"]) for note in result["notes"]] == [("settings_differ", ["a"])]
        legend, methods, _ = pictured(result, tmp_path / str(len(choice)) / next(iter(choice)))
        assert all("a was mostly imaged with other settings of the microscope than DMSO and b" in text for text in (legend, methods))


def test_two_sets_of_groups_are_compared_each_within_itself(tmp_path):
    """Two cell lines taken with different settings, each with its own control."""
    values = {"line1 control": [10, 15, 20], "line1 drug": [13, 19, 25], "line2 control": [40, 62, 81], "line2 drug": [52, 70, 97]}
    contrasts = [["line1 drug", "line1 control"], ["line2 drug", "line2 control"]]
    report, config, asked = named(values, contrasts=contrasts)
    gains(config, lambda fid: 400.0 if fid[:2] in ("g2", "g3") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    for a, b in contrasts:
        alone = analyze_region_comparison(*named({key: values[key] for key in (b, a)}, control=b))
        assert p_values(result)[a, b] == p_values(alone)[a, b]
    assert result["omnibus"] is None and [note["conditions"] for note in result["notes"]] == [["line2 control", "line2 drug"]]
    assert "no P value compares line2 control or line2 drug with line1 control or line1 drug" in pictured(result, tmp_path)[0]


def test_a_group_with_too_few_that_was_taken_differently_is_named(tmp_path):
    report, config, asked = measured({"DMSO": [10, 11, 9.5], "a": [12, 13, 11.5], "c": [40, 44]}, shared=False, control="DMSO")
    gains(config, lambda fid: 400.0 if fid.startswith("c") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert [(note["code"], note["conditions"]) for note in result["notes"]] == [("groups_not_tested", ["c"]), ("settings_differ", ["c"])]
    # One more experiment of it would not give a P value, and asking from two gives none.
    assert result["p_value"]["from_two"] is False and p_values(analyze_region_comparison(report, config, {**asked, "p_from": 2})) == p_values(result)
    assert "of all 6 fields" not in pictured(result, tmp_path)[1] and result["acquisition"]["settings"]["field_count"] == 8


def test_a_group_in_files_with_other_bits_does_not_take_the_p_value_of_the_others():
    report, config, asked = measured({"DMSO": [10, 11, 9.5], "a": [14, 15, 13.5], "c": [6, 7.5, 6.5]}, shared=False, control="DMSO")
    for fid in ("c0", "c1", "c2"):
        for channel in report["field_tables"][fid]["channel_provenance"]:
            channel["dtype"] = "uint8"
    result = analyze_region_comparison(report, config, asked)
    assert list(p_values(result)) == [("a", "DMSO")] and result["omnibus"] is None
    assert [(note["code"], note["conditions"]) for note in result["notes"]] == [("storage_differs", ["c"])]


def test_what_is_saved_has_the_order_of_the_request():
    """The order of a set of names changes from process to process, and an export compares every byte."""
    names = [f"drug {index}" for index in range(9)]
    report, config, asked = named({"DMSO": [10, 11, 9.5], **{name: [40, 41 + index, 39] for index, name in enumerate(names)}}, shared=False, control="DMSO")
    gains(config, lambda fid: 100.0 if fid.startswith("g0") else 400.0)
    result = analyze_region_comparison(report, config, asked)
    assert [row["group_a"] for row in result["method_settings"]["withheld"]] == names == result["notes"][0]["conditions"]


@pytest.mark.parametrize("values,exposed", [({"DMSO": [10, 20, 90], "drug": [15, 29]}, False), ({"DMSO": [10, 20, 30, 150], "drug": [15, 29, 42]}, True)])
def test_a_difference_without_a_p_value_is_the_one_that_a_test_would_compare(tmp_path, values, exposed):
    """The bright day has no drug: the plain means fall, although the drug is higher on every day that has it."""
    report, config, asked = measured(values, control="DMSO")
    gains(config, lambda fid: 400.0 if exposed and fid.startswith("drug") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    count = len(values["drug"])
    change, expected = result["changes"][0], 100 * (sum(values["drug"]) / sum(values["DMSO"][:count]) - 1)
    assert not result["p_value"]["shown"] and change["percent_change"] == pytest.approx(expected)
    assert [row["experimental_units"] for row in result["counts"]] == [count, count] and [row["compared"] for row in result["unit_summary"]].count(False) == 1
    legend, _, data = pictured(result, tmp_path)
    assert f"drug versus DMSO: difference of the means +{expected:.0f}%" in legend and data["annotations"][0]["lines"] == [f"+{expected:.0f}%"]
    assert [row["mean"] for row in data["graphical_summary"]] == pytest.approx([change["mean_b"], change["mean_a"]])
    if not exposed:
        two = analyze_region_comparison(report, config, {**asked, "p_from": 2})
        assert two["p_value"]["shown"] and two["changes"] == result["changes"] and two["means"] == result["means"]


def test_a_group_without_a_test_is_described_in_its_own_experiments(tmp_path):
    """C is equal to the control in the only experiment that holds it, a dim one: it stands at its value, and nothing changes."""
    values = {"DMSO": [10, 21, 33, 90], "A": [15, 26, 39.5, 96], "B": [13, 23, 36], "C": [10]}
    result = analyze_region_comparison(*measured(values, control="DMSO"))
    means, changes = {row["condition"]: row["mean"] for row in result["means"]}, {row["group_a"]: row for row in result["changes"]}
    assert (means["DMSO"], means["C"]) == pytest.approx((38.5, 10)) and changes["C"]["percent_change"] == 0 and changes["C"]["mean_b"] == pytest.approx(10)
    # It has no part in the tests of the others.
    assert p_values(result) == p_values(analyze_region_comparison(*measured({key: values[key] for key in "DMSO A B".split()}, control="DMSO")))
    assert "Not tested, because of too few experiments: C (1 experiment)" in pictured(result, tmp_path)[0]


@pytest.mark.parametrize("contrasts", [[["drug", "DMSO"]], []])
def test_experiments_without_a_partner_never_stop_the_calculation(tmp_path, contrasts):
    report, config, asked = measured({"DMSO": [10, 14, 18, 22, 11], "drug": [15, 20, 25, 30, 19]}, contrasts=contrasts)
    for fid in ("DMSO4", "drug4"):
        config["field_snapshot"][fid]["metadata"]["pair"] = None
    gains(config, lambda fid: 400.0 if fid.startswith("drug") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["reason"] == ("settings_differ" if contrasts else "none_chosen")
    assert [run["pair"] for run in result["estimates"]["runs"]] == ["p0", "p1", "p2", "p3"] if contrasts else "estimates" not in result
    pictured(result, tmp_path)


def test_half_alike_is_half_for_every_number_of_images():
    """Two of four experiments with the other setting are compared, whether an experiment has one image or seven."""
    for images in (1, 3, 5, 7):
        report, config, asked = measured({"DMSO": [10 + index // images for index in range(4 * images)], "drug": [15 + 2 * (index // images) for index in range(4 * images)]},
                                         shared=False, control="DMSO")
        for fid, field in config["field_snapshot"].items():
            group = field["metadata"]["condition"]
            field["metadata"]["experimental_unit"] = f"{group} {int(fid.removeprefix(group)) // images}"
        gains(config, lambda fid, images=images: 400.0 if fid.startswith("drug") and int(fid.removeprefix("drug")) // images > 1 else 100.0)
        result = analyze_region_comparison(report, config, asked)
        assert result["p_value"]["shown"] and [note["code"] for note in result["notes"]] == ["settings_differ_in_part"], images


def test_a_difference_of_logarithms_is_said_as_a_ratio(tmp_path):
    report, config, summaries = compartment_fixture()
    asked = {"mode": "region-experimental-unit", "version": "3.0.0", "conditions": ["A", "B"], "control": "A",
             "selection": {"source": "compartment-summary", "version": "1.0.0", "region_set_id": "nucleoplasm", "metric": "log2_nucleoplasm_over_nucleolus", "channel_id": "ncl"}}
    result = analyze_region_comparison(report, config, asked, summaries=summaries)
    assert result["comparisons"][0]["estimate"] == pytest.approx(1.5)
    legend, methods, _ = pictured(result, tmp_path)
    assert "nucleoplasm/nucleolus ratio was about 2.8 times as large with B as with A" in legend.splitlines()[0]
    assert all("difference of +1.5 log2 units" in text and "a ratio of 2.8" in text for text in (legend, methods))


@pytest.mark.parametrize("annotation", ["value", "stars"])
@pytest.mark.parametrize("method", ["automatic", "separate-variance", "rank"])
def test_a_line_is_the_plain_mean_and_a_difference_is_that_within_the_experiments(tmp_path, method, annotation):
    """B lacks the bright experiment: 27 below 40 in the plain means, and higher in every experiment that holds it. The figure
    then never has a P value without the direction of the difference, and the text says why the lines stand the other way."""
    report, config, asked = measured({"DMSO": [10, 20, 30, 100], "A": [14, 25, 37, 110], "B": [16, 27, 38]}, control="DMSO", method=method,
                                     plot={"kind": "superplot", "presentation": {"version": "1.0.0", "annotation": annotation}})
    result = analyze_region_comparison(report, config, asked)
    means, rows = {row["condition"]: row["mean"] for row in result["means"]}, {row["group_a"]: row for row in result["comparisons"]}
    legend, methods, data = pictured(result, tmp_path)
    assert {row["condition"]: row["mean"] for row in data["graphical_summary"]} == means == pytest.approx({"DMSO": 40, "A": 46.5, "B": 27})
    assert all(row["ci_low"] is not None for row in data["graphical_summary"])
    for row in rows.values():
        assert row["mean_a"] > row["mean_b"] and (row["estimate"] is None or row["estimate"] == pytest.approx(row["mean_a"] - row["mean_b"]))
    assert result["changes"] == [{key: row[key] for key in ("group_a", "group_b", "mean_a", "mean_b", "percent_change")} for row in rows.values()]
    both = "" if method == "automatic" else " that hold both"
    for text in (legend, methods):
        assert f"The difference of B versus DMSO is that within the experiments{both and both + ' groups'}, not that between the means shown." in text
        assert f"Within the experiments{both}, B is higher than DMSO, although its mean in the figure is lower: DMSO also has experiments without B." in text
        assert ("n = 3 experiments that hold both" in text) == bool(both) and "A is higher than DMSO" not in text
    told = {(note["left"], note["right"]): note["lines"] for note in data["annotations"]}
    assert re.fullmatch(r"\+[\d.]+%?, (P = 0\.\d+|\*+|n\.s\.)", *told["DMSO", "B"]) and re.fullmatch(r"P = 0\.\d+|\*+|n\.s\.", *told["DMSO", "A"])


def test_a_percentage_is_of_the_mean_that_the_difference_compares(tmp_path):
    """The control in six experiments, A in the first three, B in the other three, which were taken with another setting: each
    drug is a fifth higher in every experiment that holds it."""
    days, values = [100, 120, 110, 400, 480, 440], {"DMSO": lambda day: day, "A": lambda day: 1.2 * day + day % 7, "B": lambda day: 1.2 * day + day % 11}
    report, config, asked = measured({name: [of(day) for day in days] for name, of in values.items()}, control="DMSO")
    gains(config, lambda fid: 100.0 if int(fid[-1]) < 3 else 400.0)
    empty(report, "A3", "A4", "A5", "B0", "B1", "B2")
    result = analyze_region_comparison(report, config, asked)
    legend, methods, _ = pictured(result, tmp_path)
    for row, own in zip(result["comparisons"], (days[:3], days[3:]), strict=True):
        assert row["mean_b"] == pytest.approx(np.mean(own)) and row["percent_change"] == pytest.approx(100 * row["estimate"] / np.mean(own)) and 19 < row["percent_change"] < 25
        for text in (legend, methods):
            assert f"{row['group_a']} versus DMSO: " in text and text.count("both relative to the mean of DMSO in the experiments compared)") == 2
    assert result["omnibus"] is None and "no P value compares B with A" in legend and "A is higher than DMSO, although its mean in the figure is lower" in legend


def test_a_test_of_ranks_counts_the_experiments_that_it_uses(tmp_path):
    report, config, asked = measured({"DMSO": [10, 20, 30, 100, 90], "A": [14, 25, 37, 110, 101], "B": [16, 27, 38]}, method="rank")
    result = analyze_region_comparison(report, config, asked)
    assert result["omnibus"]["group_sizes"] == [3, 3, 3] == [row["experimental_units"] for row in result["counts"]]
    legend, methods, _ = pictured(result, tmp_path)
    assert all("because not every group tested against them has a value in the same experiment: p3 (DMSO), p4 (DMSO), p3 (A) and p4 (A)" in text for text in (legend, methods))


def test_why_an_experiment_is_not_part_of_the_test_is_true(tmp_path):
    """p3 holds the control and C; C has one experiment and no test."""
    report, config, asked = measured({"DMSO": [10, 21, 33, 18], "A": [15, 26, 39.5], "C": [0, 0, 0, 17.8]}, control="DMSO")
    empty(report, "C0", "C1", "C2")
    result = analyze_region_comparison(report, config, asked)
    legend, methods, _ = pictured(result, tmp_path)
    for text in (legend, methods):
        assert "holds no other group" not in text and "because no group tested against it has a value in the same experiment: p3 (DMSO)" in text
    assert {"DMSO", "C"} in [set(row["units"]) for row in result["pair_ledger"]]


@pytest.mark.parametrize("metric", ["nucleolar_circularity", "nucleolar_eccentricity", "largest_nucleolus_fraction", "nucleolar_area_fraction", "nucleolar_count"])
def test_what_is_read_from_outlines_is_not_tested_across_pixel_sizes(metric):
    report, config, summaries = compartment_fixture(double={fid: (0,) for fid in ("a1f1", "b1f1", "b1f2", "b2f1", "b3f1")})
    for fid, field in report["field_tables"].items():
        size = {"pixel_size_x_um": .32 if fid[0] == "a" else .16, "pixel_size_y_um": .32 if fid[0] == "a" else .16, "source": "file"}
        field["calibration"] = config["field_snapshot"][fid]["image_info"]["calibration"] = size
        for row in field["rows"]:
            row.update(area_um2=row["area_px"] * (size["pixel_size_x_um"] * size["pixel_size_y_um"]), area_missing_reason=None)
    shapes = {fid: {row["nucleus_id"]: {**dict.fromkeys(("nucleolar_eccentricity", "nucleolar_circularity", "largest_nucleolus_fraction"), .2 + .1 * index if row["nucleolar_count"] else None),
                                        "objects": row["nucleolar_count"], "measured_objects": row["nucleolar_count"], "circularity_measured_objects": row["nucleolar_count"],
                                        **dict.fromkeys(("missing_reason", "circularity_missing_reason"), None if row["nucleolar_count"] else "no_nucleolus")}
                    for row in next(iter(document["channels"].values()))["rows"]} for index, (fid, document) in enumerate(summaries.items())}
    asked = {"mode": "region-experimental-unit", "version": "3.0.0", "conditions": ["A", "B"], "control": "A", "selection": {
        "source": "compartment-summary", "version": "1.0.0" if metric in ("nucleolar_area_fraction", "nucleolar_count") else "1.1.0", "region_set_id": "nucleoplasm", "metric": metric}}
    result = analyze_region_comparison(report, config, asked, summaries=summaries, shapes=shapes)
    assert result["p_value"]["reason"] == "pixel_sizes_differ" and [(note["code"], note["conditions"]) for note in result["notes"]] == [("pixel_sizes_differ", ["B"])]


def test_asking_from_two_adds_p_values_and_changes_none():
    """B shares two of its three experiments. Whether two are asked for or three, the other difference is the same."""
    report, config, asked = measured({"DMSO": [10, 16, 23, 13, 0], "A": [13, 20, 26, 17], "B": [12, 18, 0, 0, 14]}, control="DMSO")
    empty(report, "DMSO4", "B2", "B3")
    three, two = (analyze_region_comparison(report, config, {**asked, "p_from": least}) for least in (3, 2))
    assert p_values(three) == p_values(two) and three["means"] == two["means"] and three["p_value"]["from_two"] is False
    # A group with two experiments gets its P value; the spread was that of all groups before as well.
    report, config, asked = measured({"DMSO": [10, 16, 23, 13], "A": [13, 20, 26, 17], "B": [12, 19]}, control="DMSO")
    three, two = (analyze_region_comparison(report, config, {**asked, "p_from": least}) for least in (3, 2))
    assert three["p_value"]["from_two"] and p_values(three) == {("A", "DMSO"): p_values(two)["A", "DMSO"]} and set(p_values(two)) == {("A", "DMSO"), ("B", "DMSO")}
    assert three["means"] == two["means"] and three["omnibus"] is None and two["omnibus"]["conditions"] == ["DMSO", "A", "B"]


# ---- A figure that can be calculated is drawn ----

NAMED = {
    "seven words": (["Untreated", "DMSO", "ActD", "CX-5461", "BMH-21", "Etoposide", "Doxorubicin"], False, "p{}"),
    "two words each": (["Untreated", "Vehicle control", "Actinomycin D", "CX-5461 1 µM", "BMH-21 1 µM", "Etoposide 10 µM"], False, "p{}"),
    "Japanese": (["対照", "アクチノマイシンD", "ノックアウト", "レスキュー", "薬剤A 高濃度"], False, "p{}"),
    "long experiments": (["Untreated", "Actinomycin D", "CX-5461 1 µM", "Rescue"], True, "2026-03-0{} passage 12 MCF7"),
    "a plate": ([f"{row}{column}" for row in "ABCD" for column in range(1, 13)], False, "p{}"),
    "the longest names": (["Actinomycin D 5 nM for 24 hours and then a washout in fresh medium for 48 h", "siRNA_NPM1_clone_12_doxycycline_treated_for_48_hours_and_then_rescued", "DMSO"], True,
                          "An experiment of the third series with a very long name, number {}, by the second person")}


@pytest.mark.parametrize("size", ["single-column", "double-column", "panel", "custom"])
@pytest.mark.parametrize("name", NAMED)
def test_names_of_any_length_and_number_are_drawn_at_every_width(tmp_path, name, size):
    groups, shared, pattern = NAMED[name]
    report, config, asked = named({group: [1000 + 90 * (index % 9), 1200 + 70 * (index % 5), 1330] for index, group in enumerate(groups)}, shared=shared, control=groups[0],
                                  plot={"kind": "superplot", "presentation": {"version": "1.0.0", "size": size}})
    for field in config["field_snapshot"].values():
        if shared:
            field["metadata"]["pair"] = pattern.format(field["metadata"]["pair"][-1])
    render_common_statistics(analyze_region_comparison(report, config, asked), tmp_path, formats=("svg",))
    drawn = json.loads((tmp_path / "figure-data.json").read_text(encoding="utf-8"))["style"]
    # Only a plate has more groups than a column has room for; the others keep the width that was asked for.
    if size != "panel" and len(groups) < 30:
        assert drawn["width_mm"] == pytest.approx({"single-column": 89, "double-column": 183, "custom": 89}[size])
    written = "".join(html.unescape(re.sub(r"<[^>]+>", "", (tmp_path / "figure.svg").read_text(encoding="utf-8"))).split())
    assert written.count("n=3") == len(groups) and all("".join(group.split()) in written for group in groups)


@pytest.mark.parametrize("both,one", [(12, 4), (11, 5), (24, 0)])
def test_the_figure_is_as_high_as_the_names_beside_it(tmp_path, both, one):
    """Animals with two sides, some with one: the list beside the panel holds those that the figure joins."""
    for size, colour in (("panel", None), ("single-column", "run")):
        report, config, asked = measured({"left": [5 + index % 5 for index in range(both + one)], "right": [7 + index % 3 for index in range(both)]}, control="left", unit="animal",
                                         plot={"kind": "superplot", "presentation": {"version": "1.0.0", "size": size, **({"color_by": colour} if colour else {})}})
        result = analyze_region_comparison(report, config, asked)
        _, _, data = pictured(result, tmp_path / size)
        assert sum(not row["compared"] for row in result["unit_summary"]) == one and data["style"]["height_mm"] >= (3 * both if colour or both < 13 else 50)


# ---- Smaller ones ----

def test_a_box_of_the_experiments_holds_those_that_are_compared(tmp_path):
    compared = [10, 11, 9, 13, 12, 8, 10, 14, 11, 10]
    report, config, asked = measured({"DMSO": [*compared, 60, 62], "drug": [12, 14, 11, 15, 15, 9, 13, 16, 14, 12]}, control="DMSO",
                                     plot={"kind": "box", "presentation": {"version": "1.0.0"}})
    _, _, data = pictured(analyze_region_comparison(report, config, asked), tmp_path)
    box = data["graphical_summary"][0]
    assert box["n_units"] == 10 and [box[key] for key in ("q1", "median", "q3")] == pytest.approx(np.quantile(compared, [.25, .5, .75]))


def test_the_image_shown_is_the_one_closest_to_the_mean_drawn():
    report, config, asked = measured({"DMSO": [10, 12, 14, 40], "drug": [15, 17, 19]}, control="DMSO")
    result = analyze_region_comparison(report, config, asked)
    assert result["means"][0]["mean"] == pytest.approx(12) and representative_fields(result, ["DMSO", "drug"]) == {"DMSO": ("DMSO1", "rule"), "drug": ("drug1", "rule")}


def test_every_difference_without_a_test_is_in_the_legend(tmp_path):
    names = ["a", "b", "c", "d", "e"]
    result = analyze_region_comparison(*measured({"DMSO": [10, 11], **{name: [12 + index, 14 + index] for index, name in enumerate(names)}}, control="DMSO"))
    legend, _, data = pictured(result, tmp_path)
    assert all(f"{name} versus DMSO: difference of the means" in legend for name in names) and data["annotations"] == []


def test_an_experiment_holds_several_groups_when_any_of_its_images_says_so():
    """The order of the images, which have random names, does not decide the test."""
    found = []
    for named in (0, 1):
        report, config, asked = measured({"DMSO": [10, 10, 21, 21, 33, 33], "drug": [15, 15, 26, 26, 39.5, 39.5]}, control="DMSO")
        for fid, field in config["field_snapshot"].items():
            index = int(fid[-1])
            field["metadata"].update({"experimental_unit": f"Rep{index // 2}", "pair": f"Rep{index // 2}" if index % 2 == named else None})
        found.append(analyze_region_comparison(report, config, asked))
    assert found[0]["spec"]["test"] == found[1]["spec"]["test"] == "paired-t" and p_values(found[0]) == p_values(found[1])


def test_the_adjustment_of_holm_is_that_of_statsmodels_to_the_last_bit():
    rng = np.random.default_rng(1)
    for count in (1, 2, 3, 7, 40):
        for values in (rng.random(count) ** 4, np.round(rng.random(count), 1)):  # also equal ones
            assert holm(values).tolist() == multipletests(values, method="holm")[1].tolist()
    assert holm([]).tolist() == []


def test_equal_changes_written_as_decimals_are_equal():
    for rows in ({"a": [.1, .2, .3], "b": [.2, .3, .4]}, {"a": [1000.1, 1000.2, 1000.3], "b": [1000.2, 1000.3, 1000.4], "c": [1000.7, 1000.8, 1000.9]}):
        found = compare(rows, True, "a")
        assert (found["reason"], found["comparisons"], found["omnibus"]) == ("no_variation", [], None)
    assert compare({"a": [.1, .2, .3], "b": [.2, .3, .4000001]}, True, "a")["comparisons"]


def test_a_group_whose_files_record_nothing_is_named_beside_others(tmp_path):
    report, config, asked = measured({"DMSO": [10, 11, 9.5], "drug": [14, 15, 13.5]}, shared=False, control="DMSO")
    gains(config, lambda fid: 100.0)
    for fid in ("drug0", "drug1", "drug2"):
        del config["field_snapshot"][fid]["image_info"]["acquisition"]
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and [(note["code"], note["conditions"]) for note in result["notes"]] == [("not_recorded", ["drug"])]
    assert "the image files of drug record no settings of the microscope, those of DMSO do".capitalize()[:20] in pictured(result, tmp_path)[0]


def test_the_test_of_some_groups_over_the_residual_of_all():
    """Two values of B say how much values spread; the test of all groups holds those with three."""
    rows = {"DMSO": [1.0, 2.2, 3.1, 2.0], "A": [2.0, 3.9, 4.2, 3.3], "C": [2.5, 4.4, 5.1, 3.1], "B": [1.4, None, 3.9, None]}
    for shared in (True, False):
        found = compare(rows, shared, "DMSO")
        frame = pd.DataFrame([vars(unit) for unit in table(rows, True)])
        frame["joint"] = frame.group.where(frame.group == "B", "same")
        full, less = (smf.ols(f"value ~ C({name})" + (" + C(block)" if shared else ""), frame).fit() for name in ("group", "joint"))
        statistic = (less.ssr - full.ssr) / 2 / full.mse_resid
        assert found["omnibus"]["conditions"] == ["DMSO", "A", "C"] and found["omnibus"]["statistic"] == pytest.approx(statistic)
        assert found["omnibus"]["p_value"] == pytest.approx(stats.f.sf(statistic, 2, full.df_resid)) and [row["group_a"] for row in found["comparisons"]] == ["A", "C"]


def test_groups_kept_within_their_experiments_are_not_put_side_by_side_with_a_third():
    """The control and A share four runs, of which two were taken with another setting; B has cultures of its own, taken half and
    half as well. B can be compared with either of them, and all three have no common way."""
    rows = {"DMSO": [100, 420, 110, 395], "A": [120, 460, 133, 440], "B": [90, 400, 118, 470]}
    units = [Unit(group, f"{group}{index}", float(value), f"run {index}" if group != "B" else None) for group, values in rows.items() for index, value in enumerate(values)]
    found = compare_units(units, list(rows), taken=recorded(units, lambda unit: 400 if int(unit.unit[-1]) % 2 else 100))
    assert (found["omnibus"], found["omnibus_state"], found["reason"]) == (None, None, "none_chosen")
    chosen = compare_units(units, list(rows), contrasts=[("A", "DMSO"), ("B", "DMSO")], taken=recorded(units, lambda unit: 400 if int(unit.unit[-1]) % 2 else 100))
    assert [row["test"] for row in chosen["comparisons"]] == ["paired-t", "welch-t"] and chosen["omnibus"] is None


def test_of_two_others_that_differ_from_each_other_neither_says_how_much_values_spread():
    """What is not recorded agrees with both of them. With one of them the P value would depend on which one it is."""
    rows = {"DMSO": [5, 6.5, 7], "A": [6, 8.1, 8], "B": [5.5, 7.2, 6.8], "C": [6.1, 7.9, 9], "D": [5.2, 6.1, 7.7]}
    for shared, settings in ((False, {"DMSO": [None] * 3, "A": [None] * 3, "B": [100] * 3, "C": [400] * 3, "D": [None] * 3}),
                             (True, {"DMSO": [100, 400, None], "A": [100, 400, None], "B": [100, 400, 100], "C": [100, 400, 400], "D": [100, 400, None]})):
        units = table(rows, shared)
        found = compare_units(units, list(rows), contrasts=[("A", "DMSO")], taken=recorded(units, lambda unit, settings=settings: settings[unit.group][int(unit.unit[-1])]))
        assert found["comparisons"][0]["method_settings"]["residual_groups"] == ["DMSO", "A", "D"]


def beside(rows):
    """Units of groups given by the experiments that hold them; None is an experiment of its own."""
    return [Unit(group, f"{group}{index}", 100.0 + 13 * index + 7 * len(rows) + (index * 5 + order * 3) % 11, block)
            for order, (group, blocks) in enumerate(rows.items()) for index, block in enumerate(blocks)]


def test_a_group_counts_for_the_spread_with_two_experiments_that_hold_others():
    """D shares one experiment, E none with a group that is left, and B was taken differently from A."""
    rows = {"DMSO": ["1", "2"], "A": ["2", "3"], "B": ["1", "2", "3"], "C": ["0", "1", "3"], "D": [None, "1"], "E": ["5", "6"], "F": ["6"]}
    units = beside(rows)
    found = compare_units(units, list(rows), contrasts=[("A", "DMSO")], least=2, taken=recorded(units, lambda unit: {"A": 100, "B": 400}.get(unit.group)))
    row, = found["comparisons"]
    assert row["test"] == "block-anova-t" and row["method_settings"]["residual_groups"] == ["DMSO", "A", "C"]


@pytest.mark.parametrize("method", ["automatic", "separate-variance", "rank"])
def test_every_difference_has_the_means_of_the_values_that_it_compares(method):
    """B and C were taken differently from each other, so each difference from the control has a model of its own, and every one
    lacks other experiments. The figure shows the plain mean of the values that any of them compares."""
    rows = {"DMSO": "1234567", "A": "123456", "B": "234567", "C": "134567"}
    units = [Unit(group, f"{group}{block}", 50.0 * int(block) + 10 * order + (int(block) * (order + 2) ** 2) % 13, block) for order, (group, blocks) in enumerate(rows.items()) for block in blocks]
    found = compare_units(units, list(rows), contrasts=[(group, "DMSO") for group in "ABC"], method=method, taken=recorded(units, lambda unit: {"B": 100, "C": 400}.get(unit.group)))
    assert len(found["comparisons"]) == 3 and found["omnibus"] is None
    for row in found["comparisons"]:
        change = found["changes"][row["group_a"], "DMSO"]
        assert (len(change.first), len(change.second)) == (row["n_a"], row["n_b"]) and (method == "rank" or row["estimate"] == pytest.approx(change.mean_a - change.mean_b))
    for group, own in found["shown"].items():
        assert own.mean == pytest.approx(mean([unit.value for unit in units if unit.group == group])) and len(own.units) == len(rows[group])


def random_experiment(rng):
    """Two to six groups in one to six experiments, with gaps and a few values outside any experiment, and a setting for the
    image of every value: one for all, for each group, for each experiment, or for each value; some are not recorded."""
    names, count, shared, unknown = ["DMSO", *"ABCDE"][:int(rng.integers(2, 7))], int(rng.integers(1, 7)), rng.random() < .75, float(rng.choice([0, .1, .4]))
    units = [Unit(name, f"{name}{index}", float(10 + index * 3 * shared + rng.normal()), f"run {index}" if shared and rng.random() > .05 else None)
             for name in names for index in range(count) if rng.random() > .2]
    same, found = str(rng.choice(["all", "group", "experiment", "none"])), {}
    settings = {unit.unit: found.setdefault({"all": "", "group": unit.group, "experiment": unit.unit[len(unit.group):], "none": unit.unit}[same],
                                            None if rng.random() < unknown else 100 if rng.random() < .6 else 400) for unit in units}
    return names, units, settings


def test_in_random_experiments_one_decision_is_behind_everything(monkeypatch):
    """Asking from two adds P values and changes nothing. Every difference is that of the values that it compares, and every mean
    shown is the plain one. The other groups can be taken away without changing a P value: these are the groups of its spread."""
    monkeypatch.setattr(gc, "collect", lambda *_: 0)
    rng, tested = np.random.default_rng(5), 0
    for _ in range(200):
        names, units, settings = random_experiment(rng)
        if not units:
            continue
        asked = {"contrasts": [(name, "DMSO") for name in names[1:]], "taken": recorded(units, lambda unit, settings=settings: settings[unit.unit])}
        for method in ("automatic", str(rng.choice(["separate-variance", "rank"]))):
            three, two = (compare_units(units, names, least=least, method=method, **asked) for least in (3, 2))
            rows = {(row["group_a"], row["group_b"]): row for row in two["comparisons"]}
            assert all(rows[row["group_a"], row["group_b"]]["p_value"] == row["p_value"] for row in three["comparisons"])
            for found in (three, two):
                raw = [row["p_value"] for row in found["comparisons"]]
                assert not raw or [row["p_holm"] for row in found["comparisons"]] == pytest.approx(multipletests(raw, method="holm")[1])
            assert (three["shown"], three["changes"], three["taken"]) == (two["shown"], two["changes"], two["taken"])
            assert three["from_two"] == (len(rows) + bool(two["omnibus"]) > len(three["comparisons"]) + bool(three["omnibus"]))
            assert all(own.mean == pytest.approx(np.mean([unit.value for unit in own.units])) for own in two["shown"].values())
            for pair, row in rows.items():
                change = two["changes"][pair]
                assert (row["n_a"], row["n_b"]) == (len(change.first), len(change.second)) and {*change.first, *change.second} <= {
                    unit for group in pair for unit in two["shown"][group].units}
                assert row["estimate"] is None or row["estimate"] == pytest.approx(change.mean_a - change.mean_b)
                tested += 1
            if method != "automatic":
                continue  # The decision is the same for all.
            # What two groups say within experiments alone they say in every figure, and a second line with runs of its own changes no difference.
            for pair in rows:
                alone = compare_units([unit for unit in units if unit.group in pair], list(pair), least=2, **{**asked, "contrasts": [pair]})
                assert two["changes"][pair].within or not alone["changes"][pair].within
            line = [replace(unit, group=f"2 {unit.group}", unit=f"2 {unit.unit}", block=unit.block and f"2 {unit.block}") for unit in units]
            whole = compare_units([*units, *line], [*names, *(f"2 {name}" for name in names)], least=2, **{
                **asked, "taken": recorded([*units, *line], lambda unit, settings=settings: settings[unit.unit.removeprefix("2 ")])})
            for pair, change in two["changes"].items():
                other = whole["changes"][pair]
                assert (other.first, other.second, other.within) == (change.first, change.second, change.within) and (other.mean_a, other.mean_b) == pytest.approx((change.mean_a, change.mean_b))
            assert {(row["group_a"], row["group_b"]) for row in whole["comparisons"]} == rows.keys()
            for row in [*rows.values(), *([two["omnibus"]] if two["omnibus"] else [])]:
                wanted, spread = [(row["group_a"], "DMSO")] if "group_a" in row else [], row["method_settings"].get("residual_groups", [row.get("group_a"), "DMSO"])
                alone = compare_units([unit for unit in units if unit.group in spread], spread, least=2, **{**asked, "contrasts": wanted})
                assert row["p_value"] == (alone["comparisons"][0] if wanted else alone["omnibus"])["p_value"]
    assert tested > 300


def test_the_model_is_least_squares_whatever_the_experiments_join(monkeypatch):
    """Against numpy, for random experiments that can fall into parts: every estimate, its degrees of freedom and P value, and the
    test of all groups against the model in which these are one. As independent only groups say how much values spread of which no
    two are compared within experiments, and there is a test of all groups only when every two of them are compared in one way."""
    monkeypatch.setattr(gc, "collect", lambda *_: 0)
    rng, seen, alone = np.random.default_rng(21), [], 0

    def fitted(own, name):
        groups, blocks = list(dict.fromkeys(name(unit) for unit in own)), list(dict.fromkeys(unit.block for unit in own))
        table = np.array([[name(unit) == group for group in groups] + [unit.block == block for block in blocks] for unit in own], float)
        found, _, rank, _ = np.linalg.lstsq(table, values := np.array([unit.value for unit in own]), rcond=None)
        return groups, found, np.linalg.pinv(table.T @ table), float(((values - table @ found) ** 2).sum()), len(own) - rank
    for _ in range(150):
        names, units, _ = random_experiment(rng)
        # In half of them a second line with runs of its own, of which a tenth is missing.
        second = .9 * (rng.random() < .5)
        line = [replace(unit, group=f"2 {unit.group}", block=unit.block and f"2 {unit.block}", value=unit.value + rng.normal()) for unit in units if rng.random() < second]
        units, names = [*units, *line], [*names, *(f"2 {name}" for name in names)]
        wanted = [(a, b) for a, b in itertools.combinations(names, 2) if rng.random() < .4]
        found = compare_units(units, names, contrasts=wanted, least=2)
        within = {frozenset(pair): change.within for pair, change in compare_units(units, names, contrasts=[*itertools.combinations(names, 2)], least=2)["changes"].items()}
        ways = lambda groups, within=within: {within[frozenset(pair)] for pair in itertools.combinations(groups, 2)}  # noqa: E731
        sizes = Counter(unit.group for unit in units)
        core = next((own for least in (3, 2) if len(own := [name for name in names if sizes[name] >= least]) > 2), [])
        assert (found["omnibus"] is not None) == (len(core) > 2 and len(ways(core)) == 1)
        for row in [*found["comparisons"], *([found["omnibus"]] if found["omnibus"] else [])]:
            if row["method_settings"].get("blocks") is None:
                spread = row["method_settings"].get("residual_groups") or ([row["group_a"], row["group_b"]] if row.get("test") == "welch-t" else [])
                assert ways(spread) <= {False}
                if row.get("test") == "anova-t":
                    assert row["degrees_of_freedom"] == sum(sizes[group] - 1 for group in spread)
                alone += bool(spread)
                continue
            own = [unit for unit in units if unit.group in row["method_settings"]["residual_groups"] and unit.block is not None]
            while len(own) != len(own := [unit for unit in own if any(other.block == unit.block and other is not unit for other in own)]):
                pass
            groups, effects, inverse, left, freedom = fitted(own, lambda unit: unit.group)
            if "group_a" in row:
                weights = np.zeros(len(effects))
                weights[[groups.index(row["group_a"]), groups.index(row["group_b"])]] = 1, -1
                error = (weights @ inverse @ weights * left / freedom) ** .5
                assert (row["estimate"], row["degrees_of_freedom"], row["standard_error"]) == pytest.approx((weights @ effects, freedom, error))
                assert row["p_value"] == pytest.approx(2 * stats.t.sf(abs(weights @ effects) / error, freedom), rel=1e-6)
            else:
                *_, more, fewer = fitted(own, lambda unit, core=row["conditions"]: "same" if unit.group in core else unit.group)
                assert row["statistic"] == pytest.approx((more - left) / (fewer - freedom) / (left / freedom)) and fewer - freedom == len(row["conditions"]) - 1
            seen.append("group_a" in row)
    assert seen.count(True) > 100 and seen.count(False) > 10 and alone > 50


def test_in_random_experiments_groups_taken_differently_never_meet(monkeypatch):
    """Worked out again from the settings of the images: whether a difference stays within the experiments that hold both groups,
    over which of them, whether it has a P value at all, and which other groups say with these how much values spread."""
    monkeypatch.setattr(gc, "collect", lambda *_: 0)
    rng, seen = np.random.default_rng(8), []
    for _ in range(400):
        names, units, settings = random_experiment(rng)
        of, held = {name: [unit for unit in units if unit.group == name] for name in names}, {}
        for unit in units:
            if unit.block is not None:
                held.setdefault(unit.block, {})[unit.group] = unit

        def kinds(own, settings=settings):
            return [settings[unit.unit] for unit in own if settings[unit.unit] is not None]

        def way(a, b, of=of, held=held):
            both, few = [(own[a], own[b]) for own in held.values() if own.keys() >= {a, b}], min(len(of[a]), len(of[b]))
            if len({*kinds([*of[a], *of[b]])}) < 2:
                return "alike"
            first, second = kinds(of[a]), kinds(of[b])
            half = not first or not second or sum(min(Fraction(own.count(kind), len(own)) for own in (first, second)) for kind in (100, 400)) >= Fraction(1, 2)
            if len(both) > 2 or len(both) == 2 and not (few > 2 and half):
                return "within" if any(len({*kinds(own)}) < 2 for own in both) else "unlike"
            return "few" if few < 2 else "independent" if half else "unlike"

        found = compare_units(units, names, contrasts=[(name, "DMSO") for name in names[1:]], least=2, taken=recorded(units, lambda unit, settings=settings: settings[unit.unit]))
        rows, how = {row["group_a"]: row for row in found["comparisons"]}, {name: way(name, "DMSO") for name in names[1:]}
        assert {row["group_a"] for row in found["withheld"]} <= {name for name, own in how.items() if own in ("unlike", "few")}
        for name, own in how.items():
            if own != "alike":
                assert (name in rows) == (own in ("within", "independent"))
            if name not in rows:
                continue
            change, spread = found["changes"][name, "DMSO"], rows[name]["method_settings"].get("residual_groups", [name, "DMSO"])
            both = {block: values for block, values in held.items() if values.keys() >= {name, "DMSO"}}
            if own == "alike":
                assert len({*kinds([unit for group in spread for unit in of[group]])}) < 2
            elif own == "within":
                assert {unit.block for unit in change.first} == {unit.block for unit in change.second} == both.keys()
                assert all(len({*kinds([values[one], values[other]])}) < 2 for values in both.values() for one, other in itertools.combinations(spread, 2)
                           if {one, other} != {name, "DMSO"} and one in values and other in values)
            else:
                assert spread == [name, "DMSO"] and ({*change.first}, {*change.second}) == ({*of[name]}, {*of["DMSO"]})
        # A test of all groups, where nothing else is asked: never of two that cannot be compared, which then is the reason why there
        # is none, and never side by side of two that stay within their experiments because of how they were taken.
        whole = compare_units(units, names, least=2, taken=recorded(units, lambda unit, settings=settings: settings[unit.unit]))
        together = whole["omnibus"]["conditions"] if whole["omnibus"] else []
        ways = {way(a, b) for a, b in itertools.combinations(together, 2)}
        assert not ways & {"unlike", "few"} and ("within" not in ways or whole["omnibus_test"] == "block-anova")
        core = next((own for least in (3, 2) if len(own := [name for name in names if len(of[name]) >= least]) > 2), [])
        assert whole["omnibus_state"] == SETTINGS or "unlike" not in {way(a, b) for a, b in itertools.combinations(core, 2)}
        seen += [*how.values(), *["together"] * bool(together)]
    assert min(map(seen.count, ("alike", "within", "independent", "unlike", "together"))) > 20
