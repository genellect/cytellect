"""Region comparison 3.0.0: one value per experiment or animal, and the test that follows from the shape of the experiment.

The numbers are written by hand or drawn at random; no image is imitated. Published answers: test_statistics_published.py."""
import copy
import gc
import html
import itertools
import json
import re
from collections import Counter
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest
import statsmodels.formula.api as smf
from comparison_rules import Rules
from cytellect_analysis import experiment_comparison_text
from cytellect_analysis.acquisition_record import imaged_area_way
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.common_statistics_contracts import (
    RegionComparisonRequestV3,
    RegionComparisonResultV3,
    parse_common_statistics_request,
)
from cytellect_analysis.common_statistics_figures import render_common_statistics
from cytellect_analysis.common_unit_inference import friedman_common_blocks
from cytellect_analysis.experiment_comparison import (
    Unit,
    compare_units,
    near_zero,
    unit_value,
)
from cytellect_analysis.experiment_comparison_images import PIXELS, SETTINGS, STORAGE, Taken
from cytellect_analysis.experiment_comparison_result import with_record
from cytellect_analysis.figure_images import representative_fields
from cytellect_analysis.nuclear_scale import TARGET_DIAMETER_PX
from pydantic import ValidationError
from scipy import stats
from test_compartment_observations import compartment_fixture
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


def names_of_tests(found):
    """The names of the tests of the differences, or "none"."""
    return {row["test"] for row in found["comparisons"]} or {"none"}



@pytest.mark.parametrize("groups,shared,test,omnibus", [
    (2, False, "welch-t", None), (2, True, "paired-t", None), (3, False, "anova-t", "anova"), (3, True, "block-anova-t", "block-anova"),
    (6, True, "block-anova-t", "block-anova")])
def test_the_shape_of_the_experiment_decides_the_test(groups, shared, test, omnibus):
    rows = {f"g{index}": [index + 1, index + 2.5, index + 2.75 + .1 * index] for index in range(groups)}
    found = compare(rows, shared, "g0")
    assert (names_of_tests(found), found["omnibus_test"], found["kind"]) == ({test}, omnibus, "paired" if shared else "independent")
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
    assert found["omnibus"]["statistic"] == pytest.approx(float((between / 3) / (left / 12)), rel=1e-11)
    assert found["omnibus"]["p_value"] == pytest.approx(stats.f.sf(70 / 3 / (226 / 12), 3, 12), rel=1e-11)
    row = found["comparisons"][1]
    assert row["estimate"] == pytest.approx(5) and row["degrees_of_freedom"] == 12
    assert row["standard_error"] == pytest.approx(float(left / 12 * Fraction(2, 5)) ** .5, rel=1e-11)


@pytest.mark.parametrize("scale,change", [("plain", np.asarray), ("log", np.log), ("arcsine", lambda value: np.arcsin(np.sqrt(value)))])
@pytest.mark.parametrize("shared", [False, True])
def test_two_groups_are_the_t_tests_everybody_knows(shared, scale, change):
    first, second = [.31, .47, .52, .44], [.50, .61, .83, .66]
    row = compare({"control": first, "drug": second}, shared, "control", scale=scale)["comparisons"][0]
    a, b = change(np.array(second)), change(np.array(first))
    expected = stats.ttest_rel(a, b) if shared else stats.ttest_ind(a, b, equal_var=False)
    assert (row["p_value"], row["statistic"]) == (pytest.approx(expected.pvalue), pytest.approx(expected.statistic))
    assert (row["ci_low"], row["ci_high"]) == pytest.approx(tuple(expected.confidence_interval()))
    assert row["method_settings"]["scale"] == scale and row["estimate"] == pytest.approx(a.mean() - b.mean())


def test_an_experiment_that_lost_a_group_still_counts_for_the_others():
    """Every difference is the mean over the experiments that hold both groups, which everybody can check by hand; its spread is
    what least squares leaves of all values."""
    rows = {"DMSO": [1.0, 2.2, 3.1, 2.0], "A": [2.0, 3.9, 4.2, 3.3], "B": [1.4, None, 3.9, 2.1]}
    found = compare(rows, True, "DMSO")
    fit = smf.ols("value ~ C(group) + C(block)", pd.DataFrame([vars(unit) for unit in table(rows, True)])).fit()
    a, b = found["comparisons"]
    assert names_of_tests(found) == {"block-anova-t"} and a["degrees_of_freedom"] == b["degrees_of_freedom"] == fit.df_resid == 5
    assert (a["n_a"], b["n_a"], b["n_b"]) == (4, 3, 3)
    assert a["estimate"] == pytest.approx(np.mean([1, 1.7, 1.1, 1.3])) and b["estimate"] == pytest.approx(np.mean([.4, .8, .1]))
    for row, runs in ((a, 4), (b, 3)):
        assert row["standard_error"] == pytest.approx((fit.mse_resid * 2 / runs) ** .5)
        assert row["p_value"] == pytest.approx(2 * stats.t.sf(abs(row["estimate"]) / row["standard_error"], 5))


@pytest.mark.parametrize("control", [4, 6, 10])
def test_later_experiments_of_the_control_alone_change_nothing(control):
    """The drug in three experiments and a fifth higher in each; the control also in later ones, twice as bright. However many
    these are, the difference is that of the three, and the later values are neither in n nor in the line."""
    days, later = [100, 112, 95], [230, 205, 214, 226, 198, 240, 219]
    rows = {"DMSO": [*days, *later][:control], "drug": [day * factor for day, factor in zip(days, (1.21, 1.18, 1.2), strict=True)]}
    found = compare(rows, True, "DMSO", scale="log")
    row, = found["comparisons"]
    assert (row["test"], row["n_a"], row["n_b"]) == ("paired-t", 3, 3) and row["p_value"] == pytest.approx(stats.ttest_rel(np.log(rows["drug"]), np.log(days)).pvalue)
    assert np.exp(row["estimate"]) == pytest.approx((1.21 * 1.18 * 1.2) ** (1 / 3)) and [unit.unit for unit in found["shown"]["DMSO"]] == ["DMSO0", "DMSO1", "DMSO2"]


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
    assert (names_of_tests(alone), alone["comparisons"][0]["estimate"]) == ({"paired-t"}, pytest.approx(found["comparisons"][0]["estimate"]))
    # Nobody asked whether the control of one line equals the drug of the other, and no run could say it.
    assert (found["omnibus"], found["omnibus_state"], {own.state for own in found["differences"].values()}) == (None, None, {None})
    nothing = compare_units(lines(LINES), list(LINES))
    assert (nothing["omnibus"], nothing["omnibus_state"], nothing["reason"], nothing["kind"]) == (None, None, "none_chosen", "paired")
    # A difference between the lines is one of independent values, and leaves the others as they are. The drug says nothing new about
    # the spread: in a run with a high control it is high as well.
    both = compare_units(lines(LINES), list(LINES), contrasts=[*wanted, ("A549 DMSO", "HeLa DMSO")])["comparisons"]
    assert (both[2]["test"], both[2]["p_value"]) == ("welch-t", pytest.approx(stats.ttest_ind(LINES["A549 DMSO"], LINES["HeLa DMSO"], equal_var=False).pvalue))
    assert [row["p_value"] for row in both[:2]] == [row["p_value"] for row in found["comparisons"]]


def test_how_many_experiments_a_pair_needs_is_counted_from_those_that_hold_both():
    """a and b share one experiment, and with a spread for each pair nothing joins them: all their values are compared."""
    rows = {"a": [1, 2, 3.4, None, None], "b": [None, None, 3.1, 4.4, 5.2], "c": [1.5, 2.7, 3.3, 4.9, 6]}
    assert names_of_tests(compare(rows, True, contrasts=[("a", "b")], method="separate-variance")) == {"welch-t"}
    # Two experiments hold both, and one group has no third value: one more experiment is needed.
    own = compare({"a": [1, 2], "b": [2, 3.5, 4]}, True, contrasts=[("a", "b")])["differences"]["a", "b"]
    assert (own.state, own.needed, own.own.within, own.own.size) == ("units_needed", 1, True, 2)


def joined(a_effect=1.2, b_effect=1.2):
    """The control on six days, A on the first three, B on the later, which were twice as bright."""
    days, noise = [100, 110, 95, 205, 190, 210], (1.01, .985, 1.004)
    return {"DMSO": days, "A": [day * a_effect * own for day, own in zip(days, noise, strict=False)] + [None] * 3,
            "B": [None] * 3 + [day * b_effect * own for day, own in zip(days[3:], noise[::-1], strict=True)]}



def test_two_groups_that_share_no_experiment_are_compared_through_the_control():
    """A and B do the same. Side by side B is twice as high as A, because its days were brighter."""
    for effect in (1.2, .8):
        found = compare(joined(b_effect=effect), True, contrasts=[("B", "A")], scale="log")
        own, row = found["differences"]["B", "A"].own, found["comparisons"][0]
        fit = smf.ols("np.log(value) ~ 0 + C(group) + C(block)", pd.DataFrame([vars(unit) for unit in table(joined(b_effect=effect), True)])).fit()
        reference = fit.t_test("C(group)[B] - C(group)[A]")
        assert (own.through, row["n_a"], row["n_b"], row["test"]) == (("DMSO",), 3, 3, "block-anova-t")
        assert (row["estimate"], row["p_value"]) == (pytest.approx(float(np.squeeze(reference.effect))), pytest.approx(float(reference.pvalue)))
        assert np.exp(row["estimate"]) == pytest.approx(effect / 1.2, rel=.01) and (row["p_value"] < .05) == (effect < 1)
    # With one more experiment that holds both nothing changes: one or two are too few to take the place of the six.
    more = {group: [*values, 100 * factor] for (group, values), factor in zip(joined().items(), (1, 1.19, 1.23), strict=True)}
    assert compare(more, True, contrasts=[("B", "A")], scale="log")["differences"]["B", "A"].own.through == ("DMSO",)



def test_a_further_group_never_changes_which_values_are_compared():
    """A and the control have the same difference alone, beside B on the later days, and beside groups at any height."""
    rows = joined()
    alone, beside, bright = (compare({name: own[name] for name in names}, True, contrasts=[("A", "DMSO")], scale="log")["differences"]["A", "DMSO"]
                             for own, names in ((rows, ("DMSO", "A")), (rows, ("DMSO", "A", "B")), ({**rows, "P": [3000, 9000, 2500, 8000, 1000, 1200]}, ("DMSO", "A", "P"))))
    assert (alone.own.first, alone.own.second, alone.estimate) == (beside.own.first, beside.own.second, beside.estimate) == (bright.own.first, bright.own.second, bright.estimate)
    # Only the spread takes B in, and not the group that is more than ten times as bright.
    assert [own.row["method_settings"]["residual_groups"] for own in (alone, beside, bright)] == [["DMSO", "A"], ["DMSO", "A", "B"], ["DMSO", "A"]] and bright.row == alone.row



@pytest.mark.parametrize("scale,taken_in", [("log", False), ("plain", True)])
def test_a_bright_control_does_not_hide_a_small_difference(scale, taken_in):
    """+42, +36 and +42% in three experiments, beside a positive control about eleven times as bright that varies by thousands."""
    rows = {"DMSO": [1000, 1180, 920], "drug": [1420, 1610, 1310], "positive": [10800, 13900, 9700]}
    row = compare(rows, True, "DMSO", scale=scale)["comparisons"][0]
    assert (row["method_settings"]["residual_groups"] == list(rows)) == taken_in == (row["p_value"] > .5)
    assert taken_in or row["p_value"] == pytest.approx(stats.ttest_rel(np.log(rows["drug"]), np.log(rows["DMSO"])).pvalue)



def test_a_group_near_zero_is_compared_by_its_plain_values_and_counts_for_nobody():
    """A knock-out whose brightness is that of the background, once below it: its logarithm says nothing, or does not exist."""
    rows = {"DMSO": [100, 120, 90], "A": [130, 160, 119], "KO": [3, -2, 1]}
    for shared in (True, False):
        found = {row["group_a"]: row for row in compare(rows, shared, "DMSO", scale="log")["comparisons"]}
        test = stats.ttest_rel if shared else lambda a, b: stats.ttest_ind(a, b, equal_var=False)
        assert found["KO"]["method_settings"]["scale"] == "plain" and found["KO"]["p_value"] == pytest.approx(test(rows["KO"], rows["DMSO"]).pvalue)
        assert found["A"]["method_settings"]["residual_groups"] == ["DMSO", "A"] and found["A"]["p_value"] == pytest.approx(test(np.log(rows["A"]), np.log(rows["DMSO"])).pvalue)
        assert compare(rows, shared, "DMSO", scale="log")["omnibus"] is None
    assert [near_zero(values) for values in ([3, 3, 3], [1, 14, 14], [0, 5, 5], [2, 9, 9])] == [False, False, True, False] and near_zero([.9, 14, 14])


def test_a_pair_is_compared_in_every_experiment_that_holds_both():
    rows = {"a": [1, 2, 3, 2.4, 2.8], "b": [2, 3.5, 4.1, 3, 4], "c": [4, 6, 5.5, None, None]}
    for method, test in (("separate-variance", stats.ttest_rel), ("rank", stats.wilcoxon)):
        first, second = compare(rows, True, "a", method=method)["comparisons"]
        assert (first["n_a"], first["p_value"]) == (5, pytest.approx(test(rows["b"], rows["a"]).pvalue))
        assert (second["n_a"], second["p_value"]) == (3, pytest.approx(test(rows["c"][:3], rows["a"][:3]).pvalue))


def test_saved_numbers_have_the_digits_that_every_processor_gives():
    """Export and replay compare a saved result number by number, on whatever machine they run; the last digits of a logarithm
    and of a P value differ between processors."""
    rows = {"DMSO": [1.0, 2.2, 3.1, 2.0], "A": [2.0, 3.9, 4.2, 3.3], "B": [1.4, None, 3.9, 2.1]}
    found = compare(rows, True, "DMSO", scale="log")
    numbers = [value for row in [*found["comparisons"], found["omnibus"]] for value in [*row.values(), *row["method_settings"].values()] if isinstance(value, float)]
    assert len(numbers) > 18 and all(value == float(f"{value:.12g}") for value in numbers)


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
    assert (names_of_tests(found), found["omnibus_test"]) == ({test}, omnibus) and (found["omnibus"] is None) == (omnibus is None)
    assert len(found["comparisons"]) == 2 and all(row["p_holm"] >= row["p_value"] for row in found["comparisons"])


def test_the_analysis_of_variance_with_a_spread_for_every_group_is_that_of_welch():
    rows = {"a": [1000.1, 1002.4, 1003.5, 1002.2], "b": [1002.3, 1003.7, 1004.1], "c": [1004.4, 1019.6, 1005.5, 1009.9, 1007.1]}
    found = compare(rows, method="separate-variance")["omnibus"]
    expected = stats.f_oneway(*rows.values(), equal_var=False)
    assert (found["statistic"], found["p_value"]) == (pytest.approx(expected.statistic, rel=1e-9), pytest.approx(expected.pvalue, rel=1e-9))
    assert compare({**rows, "d": [5, 5, 5]}, method="separate-variance")["omnibus"] is None


def test_groups_are_tested_together_and_the_wanted_differences_one_by_one():
    rows = {"a": [1, 2, 3.5], "b": [2, 3.7, 4.1], "c": [4, 6, 5.5]}
    three = compare(rows)
    assert three["comparisons"] == [] and three["omnibus"]["p_value"] < 1
    chosen = compare(rows, contrasts=[["c", "b"]])["comparisons"]
    assert [(row["group_a"], row["group_b"]) for row in chosen] == [("c", "b")] and chosen[0]["p_holm"] == chosen[0]["p_value"]


def test_too_few_experiments_are_drawn_and_not_tested():
    one = compare({"a": [1], "b": [2]}, True, "a")
    assert (one["comparisons"], one["reason"], one["kind"]) == ([], "units_needed", "paired")
    rows = {"a": [1, 2], "b": [4, 5.5]}
    assert compare(rows, False, "a")["comparisons"] == []
    assert compare(rows, False, "a", least=2)["comparisons"][0]["p_value"] == pytest.approx(stats.ttest_ind([4, 5.5], [1, 2], equal_var=False).pvalue)
    # A group with too few is left out of the test and named; the others are tested.
    mixed = compare({"a": [1, 2, 3.2], "b": [4, 5.5, 5], "c": [9]}, False, "a")
    assert names_of_tests(mixed) == {"welch-t"} and mixed["left_out"] == [{"condition": "c", "units": 1, "needed": 2}] and [row["group_a"] for row in mixed["comparisons"]] == ["b"]


def test_values_without_any_spread_have_no_p_value():
    for shared, rows in ((True, {"a": [1, 2, 3], "b": [2, 3, 4]}), (False, {"a": [1, 1, 1], "b": [2, 2, 2], "c": [2, 2, 2]}),
                         (True, {"a": [.1, .2, .3], "b": [.2, .3, .4], "c": [.7, .8, .9]})):
        found = compare(rows, shared, "a")
        assert (found["reason"], found["comparisons"], found["omnibus"]) == ("no_variation", [], None)
    assert compare({"a": [1, 2, 3], "b": [2, 4, 6]}, True, "a", scale="log")["reason"] == "no_variation"


def test_one_pair_without_spread_does_not_take_the_others_with_it():
    rows = {"a": [1, 2, 3.5], "same": [2, 3, 4.5], "b": [2, 3.7, 9]}
    found = compare(rows, True, "a", method="separate-variance")
    assert [row["group_a"] for row in found["comparisons"]] == ["b"] and {pair: own.state for pair, own in found["differences"].items()} == {
        ("same", "a"): "no_variation", ("b", "a"): None}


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
    assert [row["experimental_unit"] for row in result["unit_summary"] if not row["tested"]] == ["p3"]


def test_two_of_one_group_in_one_litter_are_one_value():
    report, config, asked = measured({"WT": [1, 5, 2, 7, 4, 4], "KO": [4, 4, 5, 9, 9, 5]}, control="WT", unit="animal")
    for index, field in enumerate(config["field_snapshot"].values()):
        field["metadata"].update(pair=f"litter{index % 6 // 2}", experimental_unit=f"mouse{index}")
    result = analyze_region_comparison(report, config, asked)
    pairs = [np.log(np.mean(own)) for own in ([1, 5], [2, 7], [4, 4])], [np.log(np.mean(own)) for own in ([4, 4], [5, 9], [9, 5])]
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
    """What the files record: a setting that nothing makes up for."""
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
    # Without one experiment in which the groups were taken alike, the difference may be that of the settings: it has no size either.
    gains(config, lambda fid: 200.0 if fid.startswith("drug") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["reason"] == "settings_differ" and result["comparisons"] == [] and len(result["unit_summary"]) == 6
    assert result["changes"][0]["change"] is None and result["changes"][0]["mean_a"] == pytest.approx(6)
    # What does not depend on brightness is compared all the same.
    size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
    assert size["notes"] == [{"code": "no_variation", "conditions": [], "units": [], "needed": None, "fields": None}]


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
    assert result["p_value"]["shown"] and [(note["code"], note["conditions"]) for note in result["notes"]] == [("settings_differ_in_part", ["drug"])]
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


def test_files_with_different_bits_are_compared_only_within_an_experiment_that_has_one_kind(tmp_path):
    """The numbers of an 8-bit and a 16-bit file mean different things, side by side; a ratio within an experiment does not mind."""
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    whole = analyze_region_comparison(report, config, asked)
    for fids, shown in ((("DMSO2", "drug2"), True), (("DMSO2",), False)):
        own = copy.deepcopy(report)
        for fid in fids:
            for channel in own["field_tables"][fid]["channel_provenance"]:
                channel["dtype"] = "uint8"
        result = analyze_region_comparison(own, config, asked)
        assert result["comparisons"] == (whole["comparisons"] if shown else []) and [note["code"] for note in result["notes"]] == ([] if shown else ["storage_differs"])
        for mode in ("value", "stars"):
            legend = " ".join(experiment_comparison_text.test_annotations(result, ["DMSO", "drug"], mode).legend)
            assert shown or not re.search(r"%|times|\*", legend)
        size = analyze_region_comparison(own, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
        assert "storage_differs" not in [note["code"] for note in size["notes"]]


def test_images_that_show_as_much_are_alike_whatever_their_pixels():
    def info(width, size=None):
        return {"shape": [1000, width], "calibration": size and {"pixel_size_x_um": size, "pixel_size_y_um": size}}
    # A camera with 2 × 2 binning shows the same area; a few rows cut off hardly less.
    assert len(set(imaged_area_way({"a": info(1000, .5), "b": info(250, 1.0), "c": info(980, .5)}).values())) == 1
    assert len(set(imaged_area_way({"a": info(1000, .5), "b": info(1000, .25)}).values())) == 2
    # Without a pixel size in every image only the pixels are known.
    assert len(set(imaged_area_way({"a": info(1000, .5), "b": info(500)}).values())) == 2


def change_of(result, group=None):
    return next(row["change"] for row in result["changes"] if group in (None, row["group_a"]))



@pytest.mark.parametrize("control,drug,kind,value", [
    ((100, 120, 90), (142, 163, 131), "percent", 100 * ((142 * 163 * 131 / 100 / 120 / 90) ** (1 / 3) - 1)),
    ((100, 120, 90), (242, 263, 231), "times", (242 * 263 * 231 / 100 / 120 / 90) ** (1 / 3)),
    ((100, 120, 90), (3, -2, 1), "percent", 100 * (2 - 310) / 310),  # a knock-out: a part of the control
    ((3, -2, 1), (100, 120, 90), "plain", (310 - 2) / 3)])  # nothing can be a part of nothing
def test_the_size_of_a_difference_means_something(control, drug, kind, value):
    """The background is subtracted, so a value can be zero or below."""
    result = analyze_region_comparison(*measured({"DMSO": control, "drug": drug}, control="DMSO"))
    change = change_of(result)
    assert (change["kind"], change["value"]) == (kind, pytest.approx(value)) and change["low"] < change["value"] < change["high"]



def test_an_interval_leaves_out_no_change_exactly_when_p_is_below_five_in_a_hundred():
    rng, seen = np.random.default_rng(4), Counter()
    for _ in range(150):
        shared, height = rng.random() < .5, float(rng.choice([1, 1.3, 1.6, 2.5, .6, .02]))
        rows = {"DMSO": rng.integers(80, 130, 3), "drug": np.round(height * rng.integers(80, 130, 3)).astype(int)}
        result = analyze_region_comparison(*measured({name: own.tolist() for name, own in rows.items()}, shared=shared, control="DMSO"))
        for row in result["comparisons"]:
            change = row["change"]
            nothing = 1 if change["kind"] == "times" else 0
            assert (change["low"] <= nothing <= change["high"]) == (row["p_value"] >= .05)
            title = experiment_comparison_text.headline(result, "Brightness")
            assert ("did not differ clearly" in title) == (row["p_value"] >= .05)
            seen[change["kind"], row["p_value"] < .05] += 1
    assert min(seen[kind, found] for kind, found in (("percent", True), ("percent", False), ("times", True))) > 10



def test_a_proportion_changes_in_percentage_points(tmp_path):
    report, config, summaries = compartment_fixture(double={fid: (0,) for fid in ("a1f1", "b1f1", "b1f2", "b2f1", "b3f1")})
    asked = {"mode": "region-experimental-unit", "version": "3.0.0", "conditions": ["A", "B"], "control": "A",
             "selection": {"source": "compartment-summary", "version": "1.0.0", "region_set_id": "nucleoplasm", "metric": "nucleolar_area_fraction"}}
    result = analyze_region_comparison(report, config, asked, summaries=summaries)
    row, values = result["comparisons"][0], {group: [unit["value"] for unit in result["unit_summary"] if unit["condition"] == group] for group in "AB"}
    a, b = (np.arcsin(np.sqrt(values[group])) for group in "AB")
    assert row["p_value"] == pytest.approx(stats.ttest_ind(b, a, equal_var=False).pvalue)
    base = np.arcsin(np.sqrt(np.mean(values["A"])))
    assert (row["change"]["kind"], row["change"]["value"]) == ("points", pytest.approx(100 * (np.sin(base + b.mean() - a.mean()) ** 2 - np.mean(values["A"]))))
    legend, methods, _ = pictured(result, tmp_path)
    assert "percentage points" in legend and "the arcsines of the square roots of the values" in legend and "carried back" in methods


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
    # The brightness added up over a cell is too small when a part of the cell is missing, with the background subtracted as well.
    for metric, channel in (("area_px", None), ("integrated", SELECTION["channel_id"]), ("integrated_corrected", SELECTION["channel_id"])):
        size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": metric, "channel_id": channel}})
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


@pytest.mark.parametrize("values,shown", [({"DMSO": [1, 2], "drug": [4, 5.5]}, "DMSO has 2 experiments and drug has 2 experiments, and a P value needs 3"),
                                          ({"DMSO": [1], "drug": [4]}, "no group holds more than one experiment"), ({"DMSO": [1, 2, 3.5]}, "there is one group")])
def test_a_figure_without_a_p_value_says_why(tmp_path, values, shown):
    report, config, asked = measured(values, plot={"kind": "superplot", "presentation": {"version": "1.0.0"}})
    result = analyze_region_comparison(report, config, asked)
    render_common_statistics(result, tmp_path, formats=("svg",))
    legend, methods = ((tmp_path / name).read_text(encoding="utf-8") for name in ("figure-legend.md", "methods.md"))
    assert shown in legend and shown in methods and "higher" not in legend and "95% CI" not in legend
    assert ("drug versus DMSO: " in legend) == ("drug" in values)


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
    report, config, asked = measured({"DMSO": [6, 7, 8.5], "drug": [9, 10, 12]}, **({"contrasts": [contrast]} if contrast else {"control": "DMSO"}))
    result = analyze_region_comparison(report, config, {**asked, "conditions": conditions})
    render_common_statistics(result, tmp_path, formats=("svg",))
    legend, change = (tmp_path / "figure-legend.md").read_text(encoding="utf-8"), result["comparisons"][0]["change"]
    assert change["value"] == pytest.approx(100 * ((9 * 10 * 12 / 6 / 7 / 8) ** ((1 if "higher" in title else -1) / 3) - 1))
    size = f"{abs(change['value']):.0f}%"
    assert f"was about {size} {title}" in legend.splitlines()[0] and f": {'+' if change['value'] > 0 else '−'}{size} (95% CI" in legend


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
        # What is said is about the differences that were asked for.
        asked_for = "control" in choice
        assert [(note["code"], note["conditions"]) for note in result["notes"]] == [("settings_differ", ["a"])] * asked_for
        legend, methods, _ = pictured(result, tmp_path / next(iter(choice)))
        assert all(("Without a P value, because a was mostly imaged with other settings of the microscope than DMSO" in text) == asked_for for text in (legend, methods))


def test_two_sets_of_groups_are_compared_each_within_itself(tmp_path):
    """Two cell lines taken with different settings, each with runs and a control of its own: nothing has to be said of them."""
    values = {"line1 control": [10, 15, 20], "line1 drug": [13, 19, 25], "line2 control": [40, 62, 81], "line2 drug": [52, 70, 97]}
    contrasts = [["line1 drug", "line1 control"], ["line2 drug", "line2 control"]]
    report, config, asked = named(values, contrasts=contrasts)
    for fid, field in config["field_snapshot"].items():
        field["metadata"]["pair"] = f"{'first' if fid[:2] in ('g0', 'g1') else 'second'} {fid[-1]}"
    gains(config, lambda fid: 400.0 if fid[:2] in ("g2", "g3") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert [row["test"] for row in result["comparisons"]] == ["block-anova-t"] * 2 and result["notes"] == [] and result["omnibus"] is None
    for a, b in contrasts:
        alone = analyze_region_comparison(*named({key: values[key] for key in (b, a)}, control=b))
        assert change_of(result, a)["value"] == pytest.approx(change_of(alone, a)["value"])
    # A difference between the lines is not given.
    result = analyze_region_comparison(report, config, {**asked, "contrasts": [*contrasts, ["line2 control", "line1 control"]]})
    assert change_of(result, "line2 control") is None and len(result["comparisons"]) == 2
    assert "Without a P value, because line2 control was mostly imaged with other settings of the microscope than line1 control" in pictured(result, tmp_path)[0]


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


@pytest.mark.parametrize("values", [{"DMSO": [10, 20, 90], "drug": [15, 29]}, {"DMSO": [10, 20], "drug": [15, 29, 90]}])
def test_a_difference_without_a_p_value_is_the_one_that_a_test_would_compare(tmp_path, values):
    """One bright day lacks a group: the plain means say the opposite, or far too much."""
    report, config, asked = measured(values, control="DMSO")
    result = analyze_region_comparison(report, config, asked)
    change, expected = change_of(result), 100 * ((15 * 29 / 10 / 20) ** .5 - 1)
    assert not result["p_value"]["shown"] and change == {"kind": "percent", "value": pytest.approx(expected), "low": None, "high": None}
    assert [row["experimental_units"] for row in result["counts"]] == [2, 2] and [row["compared"] for row in result["unit_summary"]].count(False) == 1
    legend, _, data = pictured(result, tmp_path)
    assert f"drug versus DMSO: +{expected:.0f}%" in legend and data["annotations"][0]["lines"] == [f"+{expected:.0f}%"]
    assert [row["mean"] for row in data["graphical_summary"]] == pytest.approx([15, 22])
    two = analyze_region_comparison(report, config, {**asked, "p_from": 2})
    assert two["p_value"]["shown"] and two["means"] == result["means"] and change_of(two)["value"] == change["value"]


def test_a_group_without_a_test_is_described_in_its_own_experiments(tmp_path):
    """C is equal to the control in the only experiment that holds it, a dim one: it stands at its value, and nothing changes."""
    values = {"DMSO": [10, 21, 33, 90], "A": [15, 26, 39.5, 96], "B": [13, 23, 36], "C": [10]}
    result = analyze_region_comparison(*measured(values, control="DMSO"))
    means = {row["condition"]: row["mean"] for row in result["means"]}
    assert (means["DMSO"], means["C"]) == pytest.approx((38.5, 10)) and change_of(result, "C") == {"kind": "percent", "value": 0, "low": None, "high": None}
    # It has no part in the tests of the others.
    assert p_values(result) == p_values(analyze_region_comparison(*measured({key: values[key] for key in "DMSO A B".split()}, control="DMSO")))
    assert "Without a P value, because C has 1 experiment, and a P value needs 3" in pictured(result, tmp_path)[0]


@pytest.mark.parametrize("contrasts", [[["drug", "DMSO"]], []])
def test_experiments_without_a_partner_never_stop_the_calculation(tmp_path, contrasts):
    report, config, asked = measured({"DMSO": [10, 14, 18, 22, 11], "drug": [15, 20, 25, 30, 19]}, contrasts=contrasts)
    for fid in ("DMSO4", "drug4"):
        config["field_snapshot"][fid]["metadata"]["pair"] = None
    gains(config, lambda fid: 400.0 if fid.startswith("drug") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["reason"] == ("settings_differ" if contrasts else "none_chosen") and [row["pair"] for row in result["pair_ledger"]] == ["p0", "p1", "p2", "p3"]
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
    assert result["comparisons"][0]["estimate"] == pytest.approx(1.5) and change_of(result)["kind"] == "times" and change_of(result)["value"] == pytest.approx(2 ** 1.5)
    legend, methods, _ = pictured(result, tmp_path)
    assert "nucleoplasm/nucleolus ratio was about 2.8 times as large with B as with A" in legend.splitlines()[0]
    assert all("B versus A: 2.8 times as high" in legend for text in (legend, methods)) and "2.8 times as high" in methods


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
    assert (rows["B"]["mean_a"], rows["B"]["mean_b"]) == pytest.approx((27, 20)) and rows["B"]["change"]["value"] == pytest.approx(100 * ((1.6 * 1.35 * 38 / 30) ** (1 / 3) - 1))
    assert [row["change"] for row in result["changes"]] == [row["change"] for row in rows.values()]
    for text in (legend, methods):
        assert "In the figure the means of B and DMSO stand the other way round, because the two also have values in different experiments" in text
        assert "n = 3 experiments that hold both" in text and "the means of A and DMSO" not in text
    told = {(note["left"], note["right"]): note["lines"] for note in data["annotations"]}
    assert re.fullmatch(r"\+[\d.]+%, (P = 0\.\d+|\*+|n\.s\.)", *told["DMSO", "B"]) and re.fullmatch(r"P [=<] 0\.\d+|\*+|n\.s\.", *told["DMSO", "A"])


def test_a_percentage_is_of_the_mean_that_the_difference_compares(tmp_path):
    """The control in six experiments, A in the first three, B in the other three, which were taken with another setting: each
    drug is a fifth higher in every experiment that holds it, and B can be held against A through the control."""
    days, values = [100, 120, 110, 400, 480, 440], {"DMSO": lambda day: day, "A": lambda day: 1.2 * day + day % 7, "B": lambda day: 1.2 * day + day % 11}
    report, config, asked = measured({name: [of(day) for day in days] for name, of in values.items()}, contrasts=[["A", "DMSO"], ["B", "DMSO"], ["B", "A"]])
    gains(config, lambda fid: 100.0 if int(fid[-1]) < 3 else 400.0)
    empty(report, "A3", "A4", "A5", "B0", "B1", "B2")
    result = analyze_region_comparison(report, config, asked)
    legend, methods, _ = pictured(result, tmp_path)
    for row, own in zip(result["comparisons"], (days[:3], days[3:]), strict=False):
        assert row["mean_b"] == pytest.approx(np.mean(own)) and row["change"]["kind"] == "percent" and 19 < row["change"]["value"] < 25
    assert [row["through"] for row in result["comparisons"]] == [[], [], ["DMSO"]] and abs(result["comparisons"][2]["change"]["value"]) < 3 and [note["code"] for note in result["notes"]] == ["units_without_value"]
    for text in (legend, methods):
        assert "In the figure the means of A and DMSO stand the other way round" in text and "compared through DMSO, because too few experiments hold both" in text


def test_a_test_of_ranks_counts_the_experiments_that_it_uses(tmp_path):
    report, config, asked = measured({"DMSO": [10, 20, 30, 100, 90], "A": [14, 25, 37, 110, 101], "B": [16, 27, 38]}, method="rank")
    result = analyze_region_comparison(report, config, asked)
    assert result["omnibus"]["group_sizes"] == [3, 3, 3] == [row["experimental_units"] for row in result["counts"]]
    legend, methods, _ = pictured(result, tmp_path)
    assert all("because the test of all groups uses only the experiments that hold all of them: p3 and p4 (DMSO); p3 and p4 (A)" in text for text in (legend, methods))


def test_why_an_experiment_is_not_part_of_the_test_is_true(tmp_path):
    """p3 holds the control and C; C has one experiment and no test."""
    report, config, asked = measured({"DMSO": [10, 21, 33, 18], "A": [15, 26, 39.5], "C": [0, 0, 0, 17.8]}, contrasts=[["A", "DMSO"]])
    empty(report, "C0", "C1", "C2")
    result = analyze_region_comparison(report, config, asked)
    legend, methods, _ = pictured(result, tmp_path)
    assert all("Drawn pale and not compared, because no group that they are compared with has a value in the same experiment: p3 (DMSO)" in text for text in (legend, methods))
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
    assert all(f"{name} versus DMSO: +" in legend for name in names) and data["annotations"] == []



def test_stars_and_names_belong_to_the_p_values_that_are_given():
    """P values of several differences are adjusted, and so are their stars. Where the differences have different tests, or rest
    on the spread of different groups, the sentence says which is which."""
    values = {"DMSO": [100, 118, 92], "a": [124, 150, 97], "b": [108, 133, 108]}
    result = analyze_region_comparison(*measured(values, control="DMSO"))
    first, second = result["comparisons"]
    assert first["p_value"] < .05 < first["p_holm"] or second["p_value"] < .05 < second["p_holm"]
    marks = [bracket.lines[-1] for bracket in experiment_comparison_text.test_annotations(result, list(values), "stars").brackets]
    assert marks == ["n.s." if row["p_holm"] >= .05 else "*" for row in (first, second)]
    legend = experiment_comparison_text.test_annotations(result, list(values), "value").legend
    assert "with the common spread of all groups" in legend[2] and legend[2].endswith("P values adjusted for the number of comparisons (Holm), confidence intervals not adjusted")
    # Beside a knock-out: the drug has the spread of the two groups alone, on logarithms; the knock-out its own, on the values.
    values = {"DMSO": [100, 118, 92], "drug": [142, 161, 131], "KO": [2, -1, 1]}
    result = analyze_region_comparison(*measured(values, control="DMSO"))
    legend = experiment_comparison_text.test_annotations(result, list(values), "value").legend
    assert "Tests: paired t test on the logarithms of the values (drug versus DMSO); paired t test on the values (KO versus DMSO); P values adjusted" in legend[2]
    # A dim group beside two of its height and two that are much brighter.
    values = {"dim": [10, 12, 9], "dimmer": [8, 11, 8], "bright": [150, 165, 141], "brighter": [210, 260, 199]}
    result = analyze_region_comparison(*measured(values, contrasts=[["dimmer", "dim"], ["brighter", "bright"], ["bright", "dim"]]))
    told = experiment_comparison_text.test_annotations(result, list(values), "value").legend[3]
    assert "common spread" not in told and "paired t test on the logarithms of the values" in told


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
    """D shares one experiment, E none with a group that is left, and B was taken otherwise than most of every experiment."""
    rows = {"DMSO": ["1", "2", "3"], "A": ["1", "2", "3"], "B": ["1", "2", "3"], "C": ["0", "1", "3"], "D": [None, "1"], "E": ["5", "6"], "F": ["6"]}
    units = beside(rows)
    found = compare_units(units, list(rows), contrasts=[("A", "DMSO")], taken=recorded(units, lambda unit: 400 if unit.group == "B" else 100))
    row, = found["comparisons"]
    assert row["test"] == "block-anova-t" and row["method_settings"]["residual_groups"] == ["DMSO", "A", "C"]
    # As independent a group with one value says nothing about the spread.
    alone = compare({"a": [1, 2, 3.2], "b": [4, 5.5, 5], "c": [9], "d": [3, 4.4]}, False, "a")
    assert {tuple(row["method_settings"]["residual_groups"]) for row in alone["comparisons"]} == {("a", "b", "d")}


# ---- What the saved analysis knows about how the values came about ----

def test_images_left_out_corrected_outlines_and_the_detector_are_told(tmp_path):
    """p2 is left out in both groups. Of p1 one image of the control is not in the set of results, and one image of an experiment
    that no other image belongs to. Two images were corrected, one of them left out. Images of other groups are nobody's concern."""
    report, config, asked = measured({"DMSO": [10, 16, 23, 13], "drug": [13, 20, 28, 17]}, control="DMSO")
    fields = config["field_snapshot"]
    report["exclusions"] = config["exclusions"] = [{"field_id": fid, "region_id": None, "reason": "out of focus"} for fid in ("DMSO2", "drug2")]
    config["left_out"] = [{"field_id": f"gone{index}", "condition": group, "experimental_unit": unit, "pair": pair}
                          for index, (group, unit, pair) in enumerate((("DMSO", "DMSO1", "p1"), ("drug", "p9", None), ("another", "p1", "p1")))]
    # The comparison reads outlines drawn by hand, as the fixture has them; only the record is told that StarDist made them.
    detected = {**config["recipe"], "source": "stardist_nuclear", "defining_channel_id": "dna", "detector": {"model": "Versatile (fluorescent nuclei)"}, "detection_scale": {"version": "1.0.0"}}
    calculated = analyze_region_comparison(report, config, asked)
    report["field_masks"] = {fid: {"mask_revision_id": "r2" if fid in ("drug0", "drug2") else "r1"} for fid in fields}
    start = {"operation": "initialize", "revision_id": "r1", "source": "stardist_nuclear"}
    change = {"operation": "edit", "revision_id": "r2"}
    engine = {"artifacts": [{"path": "plugins/CSBDeep.jar", "sha256": "0"}, {"path": "jars/StarDist_-0.3.0-scijava.jar", "sha256": "0"}]}
    provenance = {"revision_id": report["revision_id"], "fields": {fid: {"detector": {"engine": engine}, "history": [start, *(
        [{**change, "edit": {"field_id": fid, "region_set_id": "regions", "operation": "delete", "ids": [3], "polygon": [], "expected_mask_revision_id": "r1"}}]
        if fid in ("drug0", "drug2") else [])]} for fid in fields}}
    result = with_record(calculated, report, {**config, "recipe": detected}, provenance)
    assert result["record"] == {
        "left_out": [{"unit": "p1", "images": 1, "kept": 2}, {"unit": "p2", "images": 2, "kept": 0}, {"unit": "p9", "images": 1, "kept": 0}],
        "corrected": 1, "images": 6, "detector": {"model": "Versatile (fluorescent nuclei)", "versions": ["0.3.0-scijava"], "stain": "Hoechst", "diameter_px": TARGET_DIAMETER_PX}}
    RegionComparisonResultV3.model_validate(result)
    sentence = ("Two experiments (p2, 2 images; p9, 1 image) were left out by the researcher; one image of p1 was left out by the researcher; "
                "outlines were corrected by hand in 1 of 6 images")
    render_common_statistics(result, tmp_path, formats=("svg",))
    legend, methods = ((tmp_path / name).read_text(encoding="utf-8") for name in ("figure-caption.md", "methods.md"))
    assert sentence in legend and methods.count(sentence) == 1
    assert (f"Nuclei were outlined with StarDist (version 0.3.0-scijava for Fiji, model “Versatile (fluorescent nuclei)”) in the Hoechst channel, on copies reduced so that a nucleus is about "
            f"{TARGET_DIAMETER_PX} pixels wide; all values were measured in the original pixels.") in methods
    # Without anything left out or corrected Methods say so, and the legend is silent. Outlines from another source name no detector.
    report["exclusions"], config["exclusions"], config["left_out"] = [], [], []
    for fid, own in provenance["fields"].items():
        own["history"], report["field_masks"][fid] = [start], {"mask_revision_id": "r1"}
    result = with_record(analyze_region_comparison(report, config, asked), report, config, provenance)
    assert result["record"] == {"left_out": [], "corrected": 0, "images": 8, "detector": None}
    assert experiment_comparison_text.by_hand(result) == [] and "No image was left out by the researcher, and no outline was corrected by hand." in experiment_comparison_text.methods(result, [])


# ---- Random experiments against the rules, worked out a second time (comparison_rules.py) ----

def random_experiment(rng):
    """Up to six groups in up to eight runs: with gaps, runs of their own for half of the groups or for single values, groups at
    other heights, values at or below zero; and what the files record of one or two images of every value."""
    names, count = [f"g{index}" for index in range(int(rng.integers(2, 7)))], int(rng.integers(1, 9))
    keep, lone, halves = float(rng.choice([1, .9, .7, .5])), float(rng.choice([0, 0, 0, .2, 1])), rng.random() < .25
    levels, days = 100 * np.exp(rng.normal(size=len(names)) * rng.choice([.2, .2, 1.5])), np.exp(rng.normal(size=count) * .5)
    # The setting is that of all, of the run, of the group, of the value or of the image. Some images have no record.
    kinds = {code: (int(rng.integers(5)), .1 * (rng.random() < .3)) for code, part in ((STORAGE, .1), (SETTINGS, .4), (PIXELS, .15)) if rng.random() < part}
    drawn, units, images, ways = {}, [], {}, {code: {} for code in kinds}
    for (place, name), run in itertools.product(enumerate(names), range(count)):
        if rng.random() > keep or halves and (run >= count / 2) != place % 2:
            continue
        value = levels[place] * days[run] * np.exp(rng.normal() * .15) - (120 if rng.random() < .02 else 0)
        units.append(Unit(name, f"{name}u{run}", float(value), None if rng.random() < lone else f"r{run}"))
        images[name, units[-1].unit] = [f"{name}{run}{index}" for index in range(int(rng.integers(1, 3)))]
        for (code, (by, without)), (index, image) in itertools.product(kinds.items(), enumerate(images[name, units[-1].unit])):
            key = code, *[(), (run,), (name,), (name, run), (name, run, index)][by]
            if rng.random() >= without:
                ways[code][image] = drawn.setdefault(key, int(rng.integers(2)))
    return names, units, images, {code: [way] for code, way in ways.items()}


def test_random_experiments_are_compared_by_the_rules(monkeypatch):
    """Which values are compared, how, on what scale and over whose spread; estimate, interval, P value, its adjustment, the test of
    all groups and the values drawn full: for a thousand experiments, with least squares by numpy and tests by SciPy."""
    monkeypatch.setattr(gc, "collect", lambda *_: 0)  # statsmodels empties the memory at every adjustment
    seen = Counter()
    for number in range(1000):
        rng = np.random.default_rng([20261226, number])
        names, units, images, ways = random_experiment(rng)
        method, least, scale = str(rng.choice(["automatic"] * 3 + ["separate-variance", "rank"])), int(rng.choice([3, 3, 2])), str(rng.choice(["log", "log", "plain"]))
        pairs = [pair for pair in itertools.combinations(names[::-1], 2) if rng.random() < .7]
        found = compare_units(units, names, contrasts=pairs, method=method, least=least, scale=scale, taken=Taken(images, ways))
        rules = Rules(units, names, scale=scale, method=method, least=least, images=images, ways=ways)
        right, where = rules.answer(pairs), (number, method, least, scale)
        assert found["differences"].keys() == right.differences.keys(), where
        for pair, own in right.differences.items():
            got = found["differences"][pair]
            assert (got.own.within, got.own.scale, got.own.through, got.own.why) == (own.within, own.scale, own.through, own.why), (where, pair)
            assert {*got.own.first} == {*own.first} and {*got.own.second} == {*own.second}, (where, pair)
            assert got.estimate is None if own.why else got.estimate == pytest.approx(own.estimate, rel=1e-8, abs=1e-10), (where, pair)
            assert (got.row is not None) == (pair in right.given), (where, pair)
            assert (got.state is None) == (pair in right.given) and (got.state != "units_needed" or got.needed == max(1, least - own.size)), (where, pair)
            seen[own.why or ("through" if own.through else "within" if own.within else "independent")] += 1
            if got.row is None:
                continue
            seen[own.test] += 1
            assert (got.row["test"], got.row["n_a"], got.row["n_b"]) == (own.test, len(own.first), len(own.second)), (where, pair)
            assert (got.row["p_value"], got.row["p_holm"]) == pytest.approx((own.p, own.holm), rel=1e-6, abs=1e-12), (where, pair)
            if method != "rank":
                assert [got.row[key] for key in ("statistic", "degrees_of_freedom", "ci_low", "ci_high")] == pytest.approx([own.statistic, own.freedom, own.low, own.high], rel=1e-6, abs=1e-9), (where, pair)
                assert {*got.row["method_settings"]["residual_groups"]} == {*own.spread}, (where, pair)
        assert (found["omnibus"] or {}).get("conditions") == right.together.groups, where
        if right.together.groups:
            seen[right.together.test] += 1
            assert found["omnibus"]["method_settings"].get("residual_groups", []) == right.together.spread, where
            key, value = ("statistic", right.together.statistic) if method == "rank" else ("p_value", right.together.p)
            assert (found["omnibus_test"], found["omnibus"][key]) == (right.together.test, pytest.approx(value, rel=1e-6, abs=1e-12)), where
        assert {group: {*own} for group, own in found["shown"].items()} == {group: {*own} for group, own in right.full.items()}, where
        seen["near zero"] += bool(rules.zero)
        seen["odd"] += bool(rules.odd)
        # One more group never changes which values two others are compared with, and no group taken away does so for one that needs no third.
        gone = str(rng.choice(names))
        rest = compare_units([unit for unit in units if unit.group != gone], names, contrasts=pairs, method=method, least=least, scale=scale, taken=Taken(images, ways))["differences"]
        for pair in rest.keys() & found["differences"].keys():
            before, after = rest[pair].own, found["differences"][pair].own
            if not before.through and not after.through and after.within == before.within:
                assert (before.first, before.second, rest[pair].estimate) == (after.first, after.second, found["differences"][pair].estimate), (where, pair, gone)
        # Two values asked for instead of three: more P values, and the same ones.
        if least == 3:
            two = compare_units(units, names, contrasts=pairs, method=method, least=2, scale=scale, taken=Taken(images, ways))["differences"]
            assert all(two[pair].row and two[pair].row["p_value"] == own.row["p_value"] and two[pair].estimate == own.estimate for pair, own in found["differences"].items() if own.row), where
    assert all(seen[kind] > 9 for kind in ("within", "independent", "through", STORAGE, SETTINGS, PIXELS, "paired-t", "welch-t", "block-anova-t", "anova-t", "wilcoxon", "mann-whitney-u",
                                           "block-anova", "anova", "kruskal-wallis", "friedman", "welch-anova", "near zero", "odd")), seen
