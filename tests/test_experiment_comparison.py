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
import pytest
from comparison_rules import Rules
from cytellect_analysis import experiment_comparison_result, experiment_comparison_text, field_summary_source
from cytellect_analysis.acquisition_record import imaged_area_way, taken_alike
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
from statsmodels.stats.oneway import anova_oneway
from test_compartment_observations import compartment_fixture
from test_region_comparison import comparison_fixture, comparison_request

SELECTION = comparison_request(metric="mean").model_dump(mode="json")["selection"]
GATE = {"version": "1.1.0", "gate_protocol": "gfp-gate/3.0.0", "gfp_channel_id": "actin", "method": "manual", "threshold": 10.0, "keep": "positive"}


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
    (2, False, "welch-t", None), (2, True, "paired-t", None), (3, False, "welch-t", "brown-forsythe"), (3, True, "paired-t", "block-anova"),
    (6, True, "paired-t", "block-anova")])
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
    # Greenhouse and Geisser's correction of the degrees of freedom, from the sums of products of what is left over.
    rest = [[value - sum(column) / 4 - sum(row) / 5 + grand for value, column in zip(row, zip(*grid, strict=True), strict=True)] for row in grid]
    part = left ** 2 / sum(sum(a * b for a, b in zip(one, other, strict=True)) ** 2 for one in rest for other in rest)
    settings = found["omnibus"]["method_settings"]
    assert 1 < part < 3 and (settings["degrees_of_freedom_numerator"], settings["degrees_of_freedom_denominator"]) == (pytest.approx(float(part)), pytest.approx(float(4 * part)))
    assert found["omnibus"]["p_value"] == pytest.approx(stats.f.sf(70 / 3 / (226 / 12), float(part), float(4 * part)), rel=1e-11)
    row, changes = found["comparisons"][1], [Fraction(b - a) for a, b in zip(ways["A"], ways["C"], strict=True)]
    assert row["estimate"] == 5 and row["degrees_of_freedom"] == 4
    assert row["standard_error"] == pytest.approx(float(sum((value - 5) ** 2 for value in changes) / 4 / 5) ** .5, rel=1e-11)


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
    """Every difference is the paired t test over the experiments that hold both groups, which everybody can check by hand; the
    test of all groups rests on those that hold all of them."""
    rows = {"DMSO": [1.0, 2.2, 3.1, 2.0], "A": [2.0, 3.9, 4.2, 3.3], "B": [1.4, None, 3.9, 2.1]}
    found = compare(rows, True, "DMSO")
    a, b = found["comparisons"]
    assert names_of_tests(found) == {"paired-t"} and (a["n_a"], b["n_a"], b["n_b"]) == (4, 3, 3) and found["omnibus"]["group_sizes"] == [3, 3, 3]
    assert a["estimate"] == pytest.approx(np.mean([1, 1.7, 1.1, 1.3])) and b["estimate"] == pytest.approx(np.mean([.4, .8, .1]))
    assert a["p_value"] == pytest.approx(stats.ttest_rel(rows["A"], rows["DMSO"]).pvalue) and b["p_value"] == pytest.approx(stats.ttest_rel([1.4, 3.9, 2.1], [1.0, 3.1, 2.0]).pvalue)


def test_what_other_groups_do_changes_no_p_value():
    """The others move with the control and hardly vary: with their spread the difference would have P = 0.0001 instead of 0.04."""
    rows = {"DMSO": [100, 131, 90, 118], "wide": [180, 152, 155, 280], "x": [101, 130, 91, 117], "y": [99, 132, 90, 119], "z": [100, 130, 89, 118]}
    for shared, test in ((True, stats.ttest_rel), (False, lambda a, b: stats.ttest_ind(a, b, equal_var=False))):
        alone, beside = (compare({name: rows[name] for name in names}, shared, contrasts=[("wide", "DMSO")], scale="log")["comparisons"] for names in (("DMSO", "wide"), rows))
        assert alone == beside and alone[0]["p_value"] == pytest.approx(test(np.log(rows["wide"]), np.log(rows["DMSO"])).pvalue)


@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.parametrize("wider", [(3, 1, 1, 1), (10, 1, 1, 1), (3, 3, 1, 1)])
def test_a_group_that_spreads_wider_gives_no_difference_that_is_not_there(shared, wider, monkeypatch):
    """The rate of P < 0.05 without any difference stays near five in a hundred; with a spread common to all groups it was 13 and 21."""
    monkeypatch.setattr(gc, "collect", lambda *_: 0)  # statsmodels empties the memory at every adjustment
    rng, repeats, hits, together = np.random.default_rng([414, *wider]), 1500, 0, 0
    for _ in range(repeats):
        day = rng.normal(size=3) * 2 if shared else np.zeros(3)
        found = compare({f"g{index}": rng.normal(size=3) * width + day for index, width in enumerate(wider)}, shared, contrasts=[("g1", "g0")])
        hits += found["comparisons"][0]["p_value"] < .05
        together += found["omnibus"]["p_value"] < .05
    # Three standard errors above six (one difference) and seven (all groups) in a hundred.
    assert hits / repeats < .06 + 3 * (.06 * .94 / repeats) ** .5 and together / repeats < .07 + 3 * (.07 * .93 / repeats) ** .5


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
    """The drug adds about 19 in every run, and the runs differ much more. Every line is compared within its own runs, and has the
    P value that it has alone."""
    wanted = [("HeLa drug", "HeLa DMSO"), ("A549 drug", "A549 DMSO")]
    found, alone = compare_units(lines(LINES), list(LINES), contrasts=wanted), compare_units(lines(LINES)[:6], list(LINES)[:2], contrasts=wanted[:1])
    for row in found["comparisons"]:
        assert (row["test"], row["p_value"]) == ("paired-t", pytest.approx(stats.ttest_rel(LINES[row["group_a"]], LINES[row["group_b"]]).pvalue))
    assert {**alone["comparisons"][0], "p_holm": None} == {**found["comparisons"][0], "p_holm": None}
    # Nobody asked whether the control of one line equals the drug of the other, and no run could say it.
    assert (found["omnibus"], found["omnibus_state"], {own.state for own in found["differences"].values()}) == (None, None, {None})
    nothing = compare_units(lines(LINES), list(LINES))
    assert (nothing["omnibus"], nothing["omnibus_state"], nothing["reason"], nothing["kind"]) == (None, None, "none_chosen", "paired")
    # A difference between the lines is one of independent values, and leaves the others as they are.
    both = compare_units(lines(LINES), list(LINES), contrasts=[*wanted, ("A549 DMSO", "HeLa DMSO")])["comparisons"]
    assert (both[2]["test"], both[2]["p_value"]) == ("welch-t", pytest.approx(stats.ttest_ind(LINES["A549 DMSO"], LINES["HeLa DMSO"], equal_var=False).pvalue))
    assert [row["p_value"] for row in both[:2]] == [row["p_value"] for row in found["comparisons"]]


def test_how_many_experiments_a_pair_needs_is_counted_from_those_that_hold_both():
    """a and b share one experiment, and each of them only one with c, which cannot join them: all their values are compared."""
    rows = {"a": [1, 2, 3.4, None, None], "b": [None, None, 3.1, 4.4, 5.2], "c": [None, None, 3.3, None, None]}
    assert names_of_tests(compare(rows, True, contrasts=[("a", "b")])) == {"welch-t"}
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
        rows = {name: np.array(values, float) for name, values in joined(b_effect=effect).items()}
        ratios = np.log(rows["B"][3:] / rows["DMSO"][3:]), np.log(rows["A"][:3] / rows["DMSO"][:3])
        assert (own.through, row["n_a"], row["n_b"], row["test"]) == ("DMSO", 3, 3, "joined-welch-t")
        assert (row["estimate"], row["p_value"]) == (pytest.approx(ratios[0].mean() - ratios[1].mean()), pytest.approx(stats.ttest_ind(*ratios, equal_var=False).pvalue))
        assert np.exp(row["estimate"]) == pytest.approx(effect / 1.2, rel=.01) and (row["p_value"] < .05) == (effect < 1)
    # Of several groups that stand beside both, the one in most experiments joins them, and of equal ones the first.
    days = joined()["DMSO"]
    for rows, third in (({"C": [None, *days[1:]], **joined()}, "DMSO"), ({"C": days, **joined()}, "C"), ({**joined(), "C": days}, "DMSO")):
        assert compare(rows, True, contrasts=[("B", "A")], scale="log")["differences"]["B", "A"].own.through == third
    # With one more experiment that holds both nothing changes: one or two are too few to take the place of the six.
    more = {group: [*values, 100 * factor] for (group, values), factor in zip(joined().items(), (1, 1.19, 1.23), strict=True)}
    assert compare(more, True, contrasts=[("B", "A")], scale="log")["differences"]["B", "A"].own.through == "DMSO"


def test_a_further_group_never_changes_which_values_are_compared():
    """A and the control have the same difference alone, beside B on the later days, and beside groups at any height."""
    rows = joined()
    alone, beside, bright = (compare({name: own[name] for name in names}, True, contrasts=[("A", "DMSO")], scale="log")["differences"]["A", "DMSO"]
                             for own, names in ((rows, ("DMSO", "A")), (rows, ("DMSO", "A", "B")), ({**rows, "P": [3000, 9000, 2500, 8000, 1000, 1200]}, ("DMSO", "A", "P"))))
    assert (alone.own.first, alone.own.second, alone.estimate) == (beside.own.first, beside.own.second, beside.estimate) == (bright.own.first, bright.own.second, bright.estimate)
    assert alone.row == beside.row == bright.row


@pytest.mark.parametrize("scale,change", [("log", np.log), ("plain", np.asarray)])
def test_a_bright_control_does_not_hide_a_small_difference(scale, change):
    """+42, +36 and +42% in three experiments, beside a positive control about eleven times as bright that varies by thousands."""
    rows = {"DMSO": [1000, 1180, 920], "drug": [1420, 1610, 1310], "positive": [10800, 13900, 9700]}
    row = compare(rows, True, "DMSO", scale=scale)["comparisons"][0]
    assert row["p_value"] == pytest.approx(stats.ttest_rel(change(rows["drug"]), change(rows["DMSO"])).pvalue) and row["p_value"] < .01


def test_a_group_near_zero_is_compared_by_its_plain_values_and_counts_for_nobody():
    """A knock-out whose brightness is that of the background, once below it: its logarithm says nothing, or does not exist."""
    rows = {"DMSO": [100, 120, 90], "A": [130, 160, 119], "KO": [3, -2, 1]}
    for shared in (True, False):
        found = {row["group_a"]: row for row in compare(rows, shared, "DMSO", scale="log")["comparisons"]}
        test = stats.ttest_rel if shared else lambda a, b: stats.ttest_ind(a, b, equal_var=False)
        assert found["KO"]["method_settings"]["scale"] == "plain" and found["KO"]["p_value"] == pytest.approx(test(rows["KO"], rows["DMSO"]).pvalue)
        assert found["A"]["p_value"] == pytest.approx(test(np.log(rows["A"]), np.log(rows["DMSO"])).pvalue)
        assert compare(rows, shared, "DMSO", scale="log")["omnibus"] is None
    assert [near_zero(values) for values in ([3, 3, 3], [1, 14, 14], [0, 5, 5], [2, 9, 9])] == [False, False, True, False] and near_zero([.9, 14, 14])


def test_a_pair_is_compared_in_every_experiment_that_holds_both():
    rows = {"a": [1, 2, 3, 2.4, 2.8], "b": [2, 3.5, 4.1, 3, 4], "c": [4, 6, 5.5, None, None]}
    for method, test in (("automatic", stats.ttest_rel), ("rank", stats.wilcoxon)):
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
    ("rank", False, "mann-whitney-u", "kruskal-wallis"), ("rank", True, "wilcoxon", "friedman")])
def test_the_researcher_can_choose_another_kind_of_test(method, shared, test, omnibus):
    rows = {"a": [1, 2, 3.5, 2.2], "b": [2, 3.7, 4.1, 5], "c": [4, 6, 5.5, 9]}
    found = compare(rows, shared, "a", method=method)
    assert (names_of_tests(found), found["omnibus_test"]) == ({test}, omnibus) and found["omnibus"]["method_settings"]["scale"] == "plain"
    assert len(found["comparisons"]) == 2 and all(row["p_holm"] >= row["p_value"] for row in found["comparisons"])


def test_the_analysis_of_variance_with_a_spread_for_every_group_is_that_of_brown_and_forsythe():
    """With the degrees of freedom of Mehrotra, as statsmodels has them; one group whose values are all equal does not stop it."""
    rows = {"a": [1000.1, 1002.4, 1003.5, 1002.2], "b": [1002.3, 1003.7, 1004.1], "c": [1004.4, 1019.6, 1005.5, 1009.9, 1007.1]}
    for own in (rows, {**rows, "d": [1005, 1005, 1005]}):
        found, expected = compare(own)["omnibus"], anova_oneway(list(own.values()), use_var="bf")
        assert (found["statistic"], found["p_value"]) == (pytest.approx(expected.statistic, rel=1e-9), pytest.approx(expected.pvalue, rel=1e-9))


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
    found = compare(rows, True, "a")
    assert [row["group_a"] for row in found["comparisons"]] == ["b"] and {pair: own.state for pair, own in found["differences"].items()} == {
        ("same", "a"): "no_variation", ("b", "a"): None}


def test_no_wanted_difference_is_not_said_to_lack_experiments():
    assert compare({"a": [1, 2, 3.5, 4, 2], "b": [2, 3, 4.6, 9, 1]}, True)["reason"] == "none_chosen"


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
    # Both values of the experiment are drawn hollow, and the difference is said that a comparison without it gives.
    assert [row["experimental_unit"] for row in result["unit_summary"] if row["other_settings"]] == ["p1", "p1"] and result["without_other_settings"]["units"] == ["p1"]
    fewer, short, _ = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    fewer["exclusions"] = short["exclusions"] = [{"field_id": fid, "region_id": None, "reason": "other settings"} for fid in ("DMSO1", "drug1")]
    assert result["without_other_settings"]["changes"] == analyze_region_comparison(fewer, short, asked)["changes"]
    assert "The values of p1 are drawn hollow; without them the difference would be 3.5 times as high." in " ".join(experiment_comparison_text.acquisition_sentences(result))
    # Without one experiment in which the groups were taken alike, the difference may be that of the settings: it has no size either.
    gains(config, lambda fid: 200.0 if fid.startswith("drug") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["reason"] == "settings_differ" and result["comparisons"] == [] and len(result["unit_summary"]) == 6
    assert result["changes"][0]["change"] is None and result["changes"][0]["mean_a"] == pytest.approx(6)
    assert result["without_other_settings"] is None and not any(row["other_settings"] for row in result["unit_summary"])
    # What does not depend on brightness is compared all the same.
    size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
    assert size["notes"] == [{"code": "no_variation", "conditions": [], "units": [], "needed": None, "fields": None, "limit_from": None}]


def test_settings_are_judged_by_the_images_that_are_compared():
    """One experiment with both groups taken alike does not make eight independent ones comparable, and how often a setting
    was used counts, not only that it occurs. One value of the four can have another setting, two cannot."""
    values = {"DMSO": [1, 2, 3.5, 2], "drug": [4, 5, 9, 7]}
    report, config, asked = measured(values, shared=False, control="DMSO")
    gains(config, lambda fid: 100.0 if fid.startswith("DMSO") or fid in ("drug0", "drug1") else 400.0)
    assert analyze_region_comparison(report, config, asked)["p_value"]["reason"] == "settings_differ"
    # One of the four values taken otherwise: compared, and said.
    gains(config, lambda fid: 100.0 if fid != "drug3" else 400.0)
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
        ("settings_differ", ["a"], ["p0", "p1", "p2"]), ("settings_differ_in_units", ["b"], ["p1"])]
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
    """One of four cultures of the drug was taken with the other setting: that it has nine of the twelve images does not matter."""
    report, config, asked = measured({"DMSO": [10, 12, 11, 13], "drug": [15, 18, *range(20, 30)]}, shared=False, control="DMSO")
    for index in range(12):
        config["field_snapshot"][f"drug{index}"]["metadata"]["experimental_unit"] = f"drug {min(index, 3)}"
    gains(config, lambda fid: 400.0 if fid.startswith("drug") and int(fid[4:]) > 2 else 100.0)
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
    assert result["p_value"]["reason"] == "pixel_sizes_differ" and "not all images of drug have the same area as those of DMSO, so that a difference may come from this" in pictured(result, tmp_path)[0]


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
        # The ratios are the same; of values on two scales there is no mean.
        means = {"mean_a": None, "mean_b": None, "mean_missing_reason": "values_on_different_scales"}
        assert result["comparisons"] == ([{**row, **means} for row in whole["comparisons"]] if shown else []) and [note["code"] for note in result["notes"]] == ([] if shown else ["storage_differs"])
        for mode in ("value", "stars"):
            legend = " ".join(experiment_comparison_text.test_annotations(result, ["DMSO", "drug"], mode).legend)
            assert shown or not re.search(r"%|times|\*", legend)
        size = analyze_region_comparison(own, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
        assert "storage_differs" not in [note["code"] for note in size["notes"]]


def eight_bits(report, *fids):
    """The files of these images hold 8 bits, those of the others 16."""
    for fid in fids:
        for channel in report["field_tables"][fid]["channel_provenance"]:
            channel["dtype"] = "uint8"


def test_only_a_brightness_needs_files_with_the_same_bits_in_all_experiments():
    """Group B in files of 8 bits, A in files of 16, in experiments of their own: brightnesses have no common unit, but the ratio of two
    of them in one nucleus has the same meaning everywhere."""
    report, config, summaries = compartment_fixture()
    asked = {"mode": "region-experimental-unit", "version": "3.0.0", "conditions": ["A", "B"], "control": "A",
             "selection": {"source": "compartment-summary", "version": "1.0.0", "region_set_id": "nucleoplasm", "metric": "log2_nucleoplasm_over_nucleolus", "channel_id": "ncl"}}
    alike = analyze_region_comparison(report, config, asked, summaries=summaries)
    eight_bits(report, *(fid for fid in report["field_tables"] if fid.startswith("b")))
    ratio = analyze_region_comparison(report, config, asked, summaries=summaries)
    assert alike["comparisons"] == ratio["comparisons"] != [] and ratio["notes"] == alike["notes"]
    report, config, asked = measured({"A": [10, 11, 9.5], "B": [14, 15, 13.5]}, shared=False, control="A")
    eight_bits(report, "B0", "B1", "B2")
    result = analyze_region_comparison(report, config, asked)
    assert (result["comparisons"], result["p_value"]["reason"]) == ([], "storage_differs")


def nuclei_stained_with(stains, report, config):
    """The outlines are those of the nuclei, shown by the channel "dna", which these images have in another stain than Hoechst."""
    report["recipe"] = config["recipe"] = {**config["recipe"], "source": "stardist_nuclear", "defining_channel_id": "dna", "nuclear_role_source": "recorded_stain", "version": "1.2.0",
                                           "detector": {"model": "Versatile (fluorescent nuclei)"}}
    for fid, table in report["field_tables"].items():
        table["region_set"].update(source="stardist_nuclear", defining_channel_id="dna")
        for channel in (table["channel_provenance"][1]["channel"], config["field_snapshot"][fid]["image_info"]["channels"][1]):
            assert channel["channel_id"] == "dna"
            channel.update(stain=stains.get(fid, "Hoechst"), label=stains.get(fid, "Hoechst") or "dna")


@pytest.mark.parametrize("version", ["2.1.0", "3.0.0"])
def test_the_brightness_of_different_nuclear_stains_has_no_common_unit(version, tmp_path):
    """DAPI and Hoechst show the same nuclei, but not equally bright. Everything else of these images is compared as ever."""
    def result(stains, metric="mean", channel="dna", shared=True):
        report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO", shared=shared)
        nuclei_stained_with(stains, report, config)
        asked = {**asked, "selection": {**SELECTION, "metric": metric, "channel_id": channel}}
        if version == "2.1.0":
            asked = {"mode": asked["mode"], "version": version, "selection": asked["selection"], "conditions": ["DMSO", "drug"], "acquisition_review": {"basis": "file-records", "version": "acquisition-record/1.0.0"},
                     "design": {"kind": "paired" if shared else "independent", "runs": "separate", "unit_definition": "culture", "pairing_basis": "p" if shared else None}, "comparison_family": {"family_id": "f", "kind": "planned", "contrasts": [["drug", "DMSO"]]}, "test": "paired-t" if shared else "welch-t"}
        return analyze_region_comparison(report, config, asked)
    drug = dict.fromkeys(("drug0", "drug1", "drug2"), "DAPI")
    withheld = result(drug)
    assert withheld["comparisons"] == [] and withheld["acquisition"]["test_withheld"] == ["acquisition_nuclear_stains_differ"] and len(withheld["unit_summary"]) == 6
    assert withheld["channel"]["stain"] == "DAPI or Hoechst"
    # The brightness of another stain, another way to write the same one, and one that nobody named.
    for other in (result(drug, channel="actin"), result(dict.fromkeys(drug, "Hoechst 33342")), result(dict.fromkeys(drug, None))):
        assert other["acquisition"]["test_withheld"] == [] and len(other["comparisons"]) == 1
    run = result({"DMSO2": "DAPI", "drug2": "DAPI"})
    if version == "2.1.0":
        assert run["comparisons"] == []
        return
    # (All areas are equal here, and that is the reason why nothing is tested.)
    assert result(drug, "area_px", None)["p_value"]["reason"] == "no_variation"
    assert withheld["p_value"]["reason"] == "nuclear_stains_differ" and [note["code"] for note in withheld["notes"]] == ["nuclear_stains_differ"]
    assert "not all nuclei of drug were stained with the same dye as those of DMSO, so that their brightness cannot be compared" in pictured(withheld, tmp_path)[0]
    # An experiment that has one dye throughout is compared within itself, by the ratio; as independent values it is not.
    # (Its groups have no mean of their own: that would be one over two dyes.)
    def tested(own):
        return [{key: value for key, value in row.items() if not key.startswith("mean")} for row in own["comparisons"]]
    assert tested(run) == tested(result({})) != [] and [row["mean"] for row in run["means"]] == [None, None] and run["acquisition"]["nuclear_stains_differ_between_units"] is True
    assert "types_differ_between_units" not in run["acquisition"]
    assert any("not stained with the same dye" in sentence and "no mean is drawn" in sentence for sentence in experiment_comparison_text.acquisition_sentences(run))
    assert result({"DMSO2": "DAPI", "drug2": "DAPI"}, shared=False)["p_value"]["reason"] == "nuclear_stains_differ"


def test_a_comparison_holds_the_images_that_have_its_stain():
    """One image of the drug has NPM1 where the others have phalloidin."""
    report, config, asked = measured({"DMSO": [1, 2, 3.5, 3], "drug": [4, 5, 9, 7]}, control="DMSO")
    for fid, stain in (("drug3", "NPM1"),):
        for channel in (report["field_tables"][fid]["channel_provenance"][0]["channel"], config["field_snapshot"][fid]["image_info"]["channels"][0]):
            channel.update(stain=stain, label=stain or channel["channel_id"])
    result = analyze_region_comparison(report, config, asked)
    assert result["other_stains"] == [{"channel_id": "actin", "stain": "NPM1", "field_ids": ["drug3"]}] and result["channel"]["stain"] == "phalloidin"
    assert {row["field_id"] for row in result["plot_data"]} == {*report["field_tables"]} - {"drug3"} == {row["field_id"] for row in result["source_field_ledger"]}
    assert result["source_fingerprint"] == analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})["source_fingerprint"]
    assert "other_stains" not in analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})


@pytest.mark.parametrize("raw,mixed,why", [(False, False, None), (False, True, STORAGE), (True, False, STORAGE)])
def test_a_proportion_is_not_compared_where_one_experiment_mixes_the_bits(raw, mixed, why):
    """``mixed``: the first experiment holds both groups, one in a file of 16 bits and the other in one of 8."""
    units = [Unit(group, f"{group}{index}", value, "run 0" if mixed and not index else None) for group, own in (("DMSO", (.2, .25, .31)), ("drug", (.5, .42, .61)))
             for index, value in enumerate(own)]
    taken = Taken({(unit.group, unit.unit): [unit.unit] for unit in units}, {STORAGE: [{unit.unit: unit.group for unit in units}]}, raw=raw)
    found = compare_units(units, ["DMSO", "drug"], contrasts=[("drug", "DMSO")], taken=taken, scale="arcsine")
    assert (found["differences"]["drug", "DMSO"].own.why, len(found["comparisons"]), [item["code"] for item in found["taken"]]) == (why, why is None, [why] if why else [])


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
    assert "percentage points" in legend and "transformed proportions" in legend and "the arcsines of the square roots of the values" in methods and "carried back" in methods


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
    # The brightness added up over a cell is too small when a part of the cell is missing.
    for metric, channel in (("area_px", None), ("integrated", SELECTION["channel_id"])):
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
    assert ("blocks" in legend) == (unit == "run") and "(Holm)" in legend and "Saturated pixels" in legend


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
        assert all((f"Without a P value: a versus DMSO, because {'in p0, p1, p2 and p3 ' if shared else ''}not all images of a were taken with the same settings of the microscope as those of DMSO, "
                    "so that a difference may come from the settings" in text) == asked_for for text in (legend, methods))


def test_two_sets_of_groups_are_compared_each_within_itself(tmp_path):
    """Two cell lines taken with different settings, each with runs and a control of its own: nothing has to be said of them."""
    values = {"line1 control": [10, 15, 20], "line1 drug": [13, 19, 25], "line2 control": [40, 62, 81], "line2 drug": [52, 70, 97]}
    contrasts = [["line1 drug", "line1 control"], ["line2 drug", "line2 control"]]
    report, config, asked = named(values, contrasts=contrasts)
    for fid, field in config["field_snapshot"].items():
        field["metadata"]["pair"] = f"{'first' if fid[:2] in ('g0', 'g1') else 'second'} {fid[-1]}"
    gains(config, lambda fid: 400.0 if fid[:2] in ("g2", "g3") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert [row["test"] for row in result["comparisons"]] == ["paired-t"] * 2 and result["notes"] == [] and result["omnibus"] is None
    for a, b in contrasts:
        alone = analyze_region_comparison(*named({key: values[key] for key in (b, a)}, control=b))
        assert change_of(result, a)["value"] == pytest.approx(change_of(alone, a)["value"])
    # A difference between the lines is not given.
    result = analyze_region_comparison(report, config, {**asked, "contrasts": [*contrasts, ["line2 control", "line1 control"]]})
    assert change_of(result, "line2 control") is None and len(result["comparisons"]) == 2
    assert "Without a P value: line2 control versus line1 control, because not all images of line2 control were taken with the same settings of the microscope as those of line1 control" in pictured(result, tmp_path)[0]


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
    assert "Without a P value: C versus DMSO (0%), because C has 1 experiment, and a P value needs 3" in pictured(result, tmp_path)[0]


@pytest.mark.parametrize("contrasts", [[["drug", "DMSO"]], []])
def test_experiments_without_a_partner_never_stop_the_calculation(tmp_path, contrasts):
    report, config, asked = measured({"DMSO": [10, 14, 18, 22, 11], "drug": [15, 20, 25, 30, 19]}, contrasts=contrasts)
    for fid in ("DMSO4", "drug4"):
        config["field_snapshot"][fid]["metadata"]["pair"] = None
    gains(config, lambda fid: 400.0 if fid.startswith("drug") else 100.0)
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["reason"] == ("settings_differ" if contrasts else "none_chosen") and [row["pair"] for row in result["pair_ledger"]] == ["p0", "p1", "p2", "p3"]
    pictured(result, tmp_path)


@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.parametrize("experiments", [3, 4, 6])
def test_settings_that_differ_in_two_experiments_leave_no_p_value(experiments, shared, monkeypatch):
    """One group was exposed two and a half times as long in some experiments, and nothing else differs. In one experiment this is
    hardly ever taken for a difference; in three of four it was in every third study."""
    monkeypatch.setattr(gc, "collect", lambda *_: 0)
    for others in range(experiments + 1):
        rng, hits = np.random.default_rng([414, experiments, others]), 0
        for _ in range(400 if others == 1 else 2):
            values = {name: 100 * np.exp(rng.normal(size=experiments) * .12) for name in ("a", "b")}
            values["b"][:others] *= 2.5
            units = table(values, shared)
            found = compare_units(units, ["a", "b"], contrasts=[("b", "a")], scale="log", taken=recorded(units, lambda unit, others=others: 250 if unit.group == "b" and int(unit.unit[1:]) < others else 100))
            assert found["differences"]["b", "a"].own.why == (SETTINGS if others > 1 else None) and (found["comparisons"] == []) == (others > 1)
            hits += others == 1 and found["comparisons"][0]["p_value"] < .05
        assert hits / 400 < .05 + 3 * (.05 * .95 / 400) ** .5


def test_settings_are_compared_all_together():
    """Of both groups half of the images have the higher gain and half the stronger laser: each setting looks alike, and no image of
    one group was taken like one of the other."""
    ways = [{"a1": 1, "a2": 2, "b1": 1, "b2": 2}, {"a1": 1, "a2": 2, "b1": 2, "b2": 1}]
    assert len({*taken_alike(ways[0], ways[:1]).values()}) == 2 and len({*taken_alike(ways[0], ways).values()}) == 4
    units = table({"a": [100, 120, 90], "b": [150, 190, 130]}, True)
    images = {(unit.group, unit.unit): [f"{unit.group}1", f"{unit.group}2"] for unit in units}
    for own, why in ((ways[:1], None), (ways[1:], None), (ways, SETTINGS)):
        assert compare_units(units, ["a", "b"], contrasts=[("b", "a")], scale="log", taken=Taken(images, {SETTINGS: own}))["differences"]["b", "a"].own.why == why
    # What a file does not record contradicts nothing; its image goes to the largest class that it can belong to. Two records of which
    # neither is complete belong together as well, and each tells the other what it lacks.
    classes = taken_alike(["x", "y", "z", "one", "none"], [{"x": 1, "y": 1, "z": 1, "one": 1}, {"x": 5, "y": 5, "z": 7}])
    assert classes == {"x": 0, "y": 0, "one": 0, "z": 1}
    assert taken_alike("abc", [{"a": 1, "b": 1, "c": 1}, {"a": 2}, {"b": 3, "c": 4}]) == {"a": 0, "b": 0, "c": 1}


def of_exposures(times, *, gains=None, shared=True, switch=True):
    """a is 40% brighter than b. ``times``, ``gains``: what the files of an image of a group (0 or 1) in an experiment record, for each
    of its images."""
    values = {"b": [100, 102, 98, 105, 97, 101], "a": [140, 145, 135, 142, 138, 144]}
    runs = len(times(0, 0)) and next(run for run in range(7) if run == 6 or not times(0, run))
    units = table({name: own[:runs] for name, own in values.items()}, shared)
    images = {(unit.group, unit.unit): [f"{unit.unit} {index}" for index in range(len(times(int(unit.group == "a"), int(unit.unit[1:]))))] for unit in units}
    known, other = {}, {}
    for unit in units:
        for index, image in enumerate(images[unit.group, unit.unit]):
            known[image] = float(times(int(unit.group == "a"), int(unit.unit[1:]))[index])
            other[image] = gains(int(unit.group == "a"), int(unit.unit[1:]))[index] if gains else 0
    found = compare_units(units, ["b", "a"], contrasts=[("a", "b")], scale="log", taken=Taken(images, {SETTINGS: [other]}, exposures=known if switch else None))
    return found["comparisons"], found["taken"]


@pytest.mark.parametrize("shared", [True, False])
def test_settings_that_hardly_differ_do_not_matter(shared):
    """An exposure noted as 102 for 100 ms in two of four experiments; automatic exposure within 5%; one image of ten at 120 ms in two of
    six; five and five images against five and six at two exposures in every experiment, the same for two gains; every experiment with
    an exposure of its own. Each has its P value, and nothing is said."""
    rng = np.random.default_rng(1)
    automatic = {(group, run): list(rng.uniform(95, 105, 3)) for group in (0, 1) for run in range(6)}
    ten = lambda *_: [100] * 10  # noqa: E731
    for times, gains in ((lambda group, run: [102 if group and run < 2 else 100] * 3 if run < 4 else [], None), (lambda group, run: automatic[group, run], None),
                         (lambda group, run: [120 if group and run < 2 else 100, *[100] * 9], None), (lambda group, run: [100] * 5 + [200] * (5 + group), None),
                         (lambda group, run: [100] * (10 + group), lambda group, run: [0] * 5 + [1] * (5 + group)), (lambda group, run: [100 + 20 * run] * 3, None),
                         (ten, lambda group, run: [group, *[0] * 9])):
        rows, said = of_exposures(times, gains=gains, shared=shared)
        assert rows[0]["p_value"] < .001 and said == []


def test_settings_matter_beyond_a_tenth_of_the_exposure_or_a_quarter_of_the_images():
    """What counts is the mean over the six experiments when one of them counts as taken alike: one can differ by any factor, and is
    named; two cannot, nor can small differences in all of them. Where the values were divided by the exposure time, or do not
    depend on it, it does not count."""
    for others, percent, given, named in ((1, 12, True, 1), (1, 900, True, 1), (2, 100, False, 2), (2, 9, True, 0), (6, 9, False, 6), (6, 5, True, 0), (5, 9, False, 5)):
        rows, said = of_exposures(lambda group, run, others=others, percent=percent: [100 + percent * (group and run < others)] * 2)
        assert bool(rows) == given and [len(item["units"]) for item in said] == ([named] if named else []), (others, percent)
        assert of_exposures(lambda group, run, others=others, percent=percent: [100 + percent * (group and run < others)] * 2, switch=False)[0]
    for others, part, given in ((1, 10, True), (2, 10, False), (2, 3, True), (6, 1, True), (6, 2, False)):
        assert bool(of_exposures(lambda *_: [100] * 10, gains=lambda group, run, others=others, part=part: [1] * (part * (group and run < others)) + [0] * (10 - part * (group and run < others)))[0]) == given
    # A longer exposure in the images with the other gain counts: half of the images of each group, and a quarter more of the light.
    traded = of_exposures(lambda group, run: [100] * 5 + [300] * 5, gains=lambda group, run: [group] * 5 + [1 - group] * 5)
    assert traded[0] == [] and traded[1][0]["code"] == SETTINGS


def without_background(monkeypatch):
    """As if no table held a background: the brightness is compared as recorded, and no exposure is made up for."""
    monkeypatch.setattr("cytellect_analysis.experiment_comparison_brightness.recorded_background", lambda provenance: None)


def test_what_differs_on_average_is_said_where_it_withholds_nothing(tmp_path, monkeypatch):
    """The drug was exposed 4% longer in every experiment: too little to withhold the P value, and in the direction of the difference."""
    for percent, said in ((4, "On average the exposure time of drug was 4% longer than that of DMSO."), (-3, "On average the exposure time of drug was 3% shorter than that of DMSO."), (1, None)):
        report, config, asked = measured({"DMSO": [10, 12, 9], "drug": [20, 25, 17]}, control="DMSO")
        for fid, field in config["field_snapshot"].items():
            field["image_info"]["acquisition"] = {"version": "acquisition-record/1.0.0", "channels": {"actin": {"exposure_ms": 100.0 + percent * fid.startswith("drug")}}}
        # Above a known background the values are divided by the exposure: nothing is left of it.
        assert analyze_region_comparison(report, config, asked)["acquisition"]["shifts"] == []
        with monkeypatch.context() as patched:
            without_background(patched)
            result = analyze_region_comparison(report, config, asked)
        legend, methods, _ = pictured(result, tmp_path / str(percent))
        # The screen has no further line.
        assert result["comparisons"] and result["notes"] == []
        for text in (legend, methods):
            assert ("On average" in text) == (said is not None) and (said is None or said in text)
        # What does not depend on the brightness does not depend on the exposure.
        size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
        assert size["acquisition"]["shifts"] == []


@pytest.mark.parametrize("shared", [True, False])
def test_other_settings_that_differ_on_average_are_said_once(shared):
    """As independent, a third of the images of two of six values at twice the gain: 11% of all. In one experiment all of them are named already."""
    def said(gains):
        values = {"b": [100, 102, 98, 105, 97, 101], "a": [140, 145, 135, 142, 138, 144]}
        units = table(values, shared)
        images = {(unit.group, unit.unit): [f"{unit.unit} {index}" for index in range(3)] for unit in units}
        way = {image: gains(int(unit.unit[1:]))[index] if unit.group == "a" else 1 for unit in units for index, image in enumerate(images[unit.group, unit.unit])}
        found = compare_units(units, ["b", "a"], contrasts=[("a", "b")], scale="log", taken=Taken(images, {SETTINGS: [way]}))
        assert found["comparisons"]
        return found["shifts"], [item["code"] for item in found["taken"]]
    shifts, named = said(lambda run: [2 if run < 2 else 1, 1, 1])
    assert (shifts == [], named) == ((True, ["settings_differ_in_units"]) if shared else (False, []))
    if not shared:
        assert shifts == [{"condition": "a", "other": "b", "of": SETTINGS, "percent": pytest.approx(100 / 9, rel=1e-5)}]
    shifts, named = said(lambda run: [2] * 3 if run == 0 else [1] * 3)
    assert (shifts, named) == ([], ["settings_differ_in_units" if shared else "settings_differ_in_part"])


def test_settings_that_differ_by_chance_make_values_spread_and_no_difference():
    """Twice the exposure in one group in two experiments, and in the other in two more: they are named, and compared. All in the same
    group, they are not."""
    for other_way in (True, False):
        rows, said = of_exposures(lambda group, run, other_way=other_way: [200 if run < 4 and (group == run % 2 if other_way else group) else 100] * 2)
        assert bool(rows) == other_way and [(item["code"], len(item["units"])) for item in said] == [("settings_differ_in_units" if other_way else SETTINGS, 4)]


def test_the_exposure_does_not_count_for_a_ratio_of_two_brightnesses(monkeypatch):
    report, config, summaries = compartment_fixture()
    asked = {"mode": "region-experimental-unit", "version": "3.0.0", "conditions": ["A", "B"], "control": "A",
             "selection": {"source": "compartment-summary", "version": "1.0.0", "region_set_id": "nucleoplasm", "metric": "log2_nucleoplasm_over_nucleolus", "channel_id": "ncl"}}
    for fid, field in config["field_snapshot"].items():
        field["image_info"]["acquisition"] = {"version": "acquisition-record/1.0.0", "channels": {"ncl": {"exposure_ms": 300.0 if fid.startswith("b") else 100.0}}}
    assert analyze_region_comparison(report, config, asked, summaries=summaries)["comparisons"]
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    without_background(monkeypatch)
    for longer, shown in ((1.05, True), (3.0, False)):
        for fid, field in config["field_snapshot"].items():
            field["image_info"]["acquisition"] = {"version": "acquisition-record/1.0.0", "channels": {"actin": {"exposure_ms": 100.0 * (longer if fid.startswith("drug") else 1)}}}
        result = analyze_region_comparison(report, config, asked)
        assert bool(result["comparisons"]) == shown and [note["code"] for note in result["notes"]] == ([] if shown else ["settings_differ"])


# ---- Few cells ----

RARE = {"DMSO": [(8, 400), (10, 400), (7, 400)], "drug": [(0, 20), (0, 20), (0, 20)]}


def of_counts(rows, shared=True):
    return [Unit(group, f"{group}{index}", events / whole, f"run {index}" if shared else None, (events, whole)) for group, own in rows.items() for index, (events, whole) in enumerate(own)]


def shares_of(rows, shared=True, **more):
    return compare_units(of_counts(rows, shared), list(rows), contrasts=[(name, next(iter(rows))) for name in list(rows)[1:]], scale="arcsine", **more)


@pytest.mark.parametrize("shared", [True, False])
def test_no_positive_cell_among_twenty_is_not_a_precise_nought(shared):
    """2% of 400 cells against none of 20 in three experiments: with 2% one expects 0.4 cells. The t test takes the three noughts for
    certain (P = 0.003 within the experiments). The other way round, 98 against 100%, it is the same."""
    for rows in (RARE, {group: [(whole - events, whole) for events, whole in own] for group, own in RARE.items()}):
        row, = shares_of(rows, shared)["comparisons"]
        change, base = [np.arcsin(np.sqrt([events / whole for events, whole in own])) for own in rows.values()][::-1]
        assert (stats.ttest_rel(change, base) if shared else stats.ttest_ind(change, base, equal_var=False)).pvalue < .01
        assert row["p_value"] > .2 and row["ci_low"] < 0 < row["ci_high"] and row["method_settings"]["chance_in_counting"] == "gives the P value"
    # A clear difference stays clear with as few cells, and with many cells the t test is as it was.
    row, = shares_of({"DMSO": [(0, 20), (1, 20), (0, 20)], "drug": [(6, 20), (7, 20), (5, 20)]}, shared)["comparisons"]
    assert row["p_value"] < .05 and row["ci_low"] > 0
    rows = {"DMSO": [(80, 400), (96, 400), (70, 400)], "drug": [(120, 400), (150, 400), (100, 400)]}
    many, plain = shares_of(rows, shared)["comparisons"][0], compare_units([replace(unit, counted=None) for unit in of_counts(rows, shared)], list(rows), contrasts=[("drug", "DMSO")], scale="arcsine")["comparisons"][0]
    assert [many[key] for key in ("p_value", "ci_low", "ci_high")] == [plain[key] for key in ("p_value", "ci_low", "ci_high")]


def test_few_cells_do_not_give_a_difference_through_a_third_group_or_of_all_groups():
    """The control in six experiments, A in the first three and B in the others; then three groups at once."""
    control = [(120, 400), (130, 400), (118, 400), (122, 400), (131, 400), (119, 400)]
    rows = {"DMSO": control, "A": [(8, 400), (10, 400), (7, 400)]}
    units = [*of_counts(rows), *(Unit("B", f"B{index}", 0.0, f"run {index}", (0, 20)) for index in range(3, 6))]
    row, = compare_units(units, ["DMSO", "A", "B"], contrasts=[("B", "A")], scale="arcsine")["comparisons"]
    plain, = compare_units([replace(unit, counted=None) for unit in units], ["DMSO", "A", "B"], contrasts=[("B", "A")], scale="arcsine")["comparisons"]
    assert row["test"] == "joined-welch-t" and plain["p_value"] < .05 < row["p_value"]
    for shared in (True, False):
        for method in ("automatic", "rank"):
            rows = {**RARE, "other": [(7, 400), (9, 400), (8, 400)]}
            together, plain = (compare_units([replace(unit, counted=unit.counted if known else None) for unit in of_counts(rows, shared)], list(rows), method=method, scale="arcsine")["omnibus"]
                               for known in (True, False))
            assert together["p_value"] >= plain["p_value"] and together["p_value"] > .1, (shared, method)
            assert method == "rank" or plain["p_value"] < .06, shared


def test_numbers_of_cells_are_known_only_as_well_as_they_are_counted():
    """One positive cell in an image on average: twenty images of the control, one of the drug."""
    rows = {"DMSO": [(21, 20), (19, 20), (20, 20)], "drug": [(0, 1), (0, 1), (0, 1)]}
    for shared in (True, False):
        found = compare_units(of_counts(rows, shared), list(rows), contrasts=[("drug", "DMSO")], scale="log")["comparisons"][0]
        assert found["method_settings"]["scale"] == "plain" and found["p_value"] > .05 and found["ci_low"] < 0 < found["ci_high"]
    many = {"DMSO": [(410, 2), (520, 2), (380, 2)], "drug": [(810, 2), (1050, 2), (790, 2)]}
    assert compare_units(of_counts(many), list(many), contrasts=[("drug", "DMSO")], scale="log")["comparisons"][0]["method_settings"]["chance_in_counting"] == "would give a smaller P value"


def test_the_interval_holds_the_error_of_the_smaller_number():
    """Three cells per image against a hundred: 9 cells are known to within about two thirds, whatever the common rate says."""
    rows = {"DMSO": [(100, 1), (103, 1), (98, 1)], "drug": [(3, 1), (3, 1), (3, 1)]}
    for shared in (True, False):
        row, = compare_units(of_counts(rows, shared), list(rows), contrasts=[("drug", "DMSO")], scale="log")["comparisons"]
        assert (row["ci_high"] - row["ci_low"]) / 2 > 1.96 * (1 / 9) ** .5 and row["p_value"] < 1e-4


@pytest.mark.parametrize("shared", [True, False])
def test_the_interval_holds_the_true_difference_of_shares(shared, monkeypatch):
    """2% of 20 cells against 30% of 400: with the error of the common rate alone 85 of 100 intervals held it."""
    monkeypatch.setattr(gc, "collect", lambda *_: 0)
    rng, held, given, right = np.random.default_rng(414), 0, 0, np.arcsin(.02 ** .5) - np.arcsin(.3 ** .5)
    for _ in range(600):
        rows = shares_of({"a": [(int(own), 400) for own in rng.binomial(400, .3, 3)], "b": [(int(own), 20) for own in rng.binomial(20, .02, 3)]}, shared)["comparisons"]
        given += len(rows)
        held += bool(rows) and rows[0]["ci_low"] <= right <= rows[0]["ci_high"]
    assert held / given > .91


def test_a_p_value_of_chance_in_counting_says_so(tmp_path):
    """Neither the row nor the legend claim the paired t test, whose P value is another one."""
    row, = shares_of(RARE)["comparisons"]
    assert (row["method"], row["degrees_of_freedom"], row["method_settings"]["p_value_method"]) == ("chance in counting the cells", None, "normal distribution")
    assert row["p_value"] == pytest.approx(2 * stats.norm.sf(abs(row["statistic"])))
    together = shares_of({**RARE, "other": [(7, 400), (9, 400), (8, 400)]})["omnibus"]
    assert together["method"] == row["method"] and together["p_value"] == pytest.approx(stats.chi2.sf(together["statistic"], together["method_settings"]["degrees_of_freedom"]))
    result = analyze_region_comparison(*measured({"DMSO": [10, 12, 9], "a": [20, 25, 17], "b": [11, 13, 8.5]}, control="DMSO"))
    for own in (result["comparisons"][0], result["omnibus"]):
        own["method_settings"]["chance_in_counting"] = "gives the P value"
    legend, methods, _ = pictured(result, tmp_path)
    assert "random error of the cell counts (a versus DMSO); paired t test on the logarithms of the values (b versus DMSO)" in legend
    assert "paired t test on the logarithms of the values, but with the P value of chance in counting the cells, which is larger (a versus DMSO)" in methods.split("## Protocol")[0]
    assert "(random error of the cell counts)" in legend and "together were compared by the chance" not in methods


def test_error_bars_are_explained_for_the_pairs_within_the_experiments(tmp_path):
    """a stands beside the control in every experiment, b in cultures of its own."""
    report, config, asked = measured({"DMSO": [10, 12, 9, 11], "a": [20, 25, 17, 23], "b": [30, 33, 28, 36]}, control="DMSO")
    for fid, field in config["field_snapshot"].items():
        if fid.startswith("b"):
            field["metadata"]["pair"] = None
    legend, _, _ = pictured(analyze_region_comparison(report, config, asked), tmp_path)
    assert "they also hold the differences between experiments, and the P value of a versus DMSO does not." in legend


@pytest.mark.parametrize("cells", [(20, 400), (10, 10), (50, 400), (10, 100)])
@pytest.mark.parametrize("share", [.02, .3, .98])
def test_a_share_that_is_the_same_is_not_found_to_differ(share, cells, monkeypatch):
    monkeypatch.setattr(gc, "collect", lambda *_: 0)
    for shared in (True, False):
        rng, hits, repeats = np.random.default_rng([414, *cells]), 0, 400
        for _ in range(repeats):
            days = 1 / (1 + np.exp(-(np.log(share / (1 - share)) + rng.normal(size=(1 if shared else 2, 4)) * .3)))
            rows = shares_of({name: [(int(rng.binomial(whole, day)), whole) for day in days[place * (not shared)]] for place, (name, whole) in enumerate(zip("ab", cells, strict=True))}, shared)["comparisons"]
            hits += bool(rows) and rows[0]["p_value"] < .05
        assert hits / repeats < .05 + 3 * (.05 * .95 / repeats) ** .5


@pytest.mark.parametrize("metric", ["nucleus_count", "nucleus_density_per_mm2", "positive_count", "positive_fraction"])
def test_the_cells_behind_a_proportion_or_a_number_are_counted(metric, monkeypatch):
    """Two images of each experiment, two nuclei in each, of which one is positive."""
    class Seen(Exception):
        pass
    def compared(units, *_, **__):
        raise Seen(units)
    monkeypatch.setattr(experiment_comparison_result, "compare_units", compared)
    monkeypatch.setattr(field_summary_source, "gate_source_observations", lambda report, recipe, snapshot, selector, regions, excluded, nuclear=None: (
        [{**row, "gfp_positive": row["region_id"] < 10, "gfp_gate_reason": "above_exploratory_threshold" if row["region_id"] < 10 else "at_or_below_exploratory_threshold"} for row in regions],
        {"control_field_ids": [], "filter": GATE}))
    report, config, asked = measured({"DMSO": [10, 11, 9.5, 12, 13, 14], "drug": [14, 15, 13.5, 16, 17, 18]}, control="DMSO")
    size = {"pixel_size_x_um": 100.0, "pixel_size_y_um": 100.0, "source": "file"}
    for fid, field in config["field_snapshot"].items():
        group, index = fid[:-1], int(fid[-1])
        field["metadata"].update(experimental_unit=f"{group}{index // 2}", pair=f"p{index // 2}")
        report["field_tables"][fid]["calibration"] = field["image_info"]["calibration"] = size
        for row in report["field_tables"][fid]["rows"]:
            row.update(area_um2=row["area_px"] * 1e4, area_missing_reason=None)
    with pytest.raises(Seen) as found:
        analyze_region_comparison(report, config, {**asked, "selection": {"source": "field-summary", "version": "1.0.0", "region_set_id": "regions", "metric": metric,
                                                                         **({"positivity": GATE} if "positive" in metric else {})}})
    seen = found.value.args[0]
    area = 2 * float(np.prod(config["field_snapshot"]["DMSO0"]["image_info"]["shape"][-2:])) * .01
    assert len({unit.counted for unit in seen}) == 1 and seen[0].counted == {"nucleus_count": (4.0, 2.0), "nucleus_density_per_mm2": (4.0, pytest.approx(area)), "positive_count": (2.0, 2.0), "positive_fraction": (2.0, 4.0)}[metric]


def test_a_test_of_ranks_says_what_it_can_never_find(tmp_path):
    """Three experiments: the smallest P value of the signed ranks is 0.25, so nothing is said to be alike."""
    report, config, asked = measured({"DMSO": [10, 12, 9], "drug": [20, 25, 17]}, control="DMSO", method="rank")
    legend, methods, _ = pictured(analyze_region_comparison(report, config, asked), tmp_path)
    for text in (legend, methods):
        assert "With 3 experiments a test of ranks never gives a P value below 0.25" in text and "did not differ" not in text
    six = analyze_region_comparison(*measured({"DMSO": [10, 12, 9, 11, 13, 8], "drug": [20, 25, 17, 23, 24, 15]}, control="DMSO", method="rank"))
    assert six["comparisons"][0]["p_value"] < .05 and experiment_comparison_text._limits(six) == []


def test_methods_name_the_test_of_all_groups_and_one_has_no_plural(tmp_path):
    result = analyze_region_comparison(*measured({"DMSO": [10, 12, 9], "a": [20, 25, 17], "b": [11, 13, 8.5]}, control="DMSO"))
    legend, methods, _ = pictured(result, tmp_path / "three")
    assert "All groups together were compared by the analysis of variance with the experiments as blocks and the Greenhouse–Geisser correction." in methods.split("## Protocol")[0]
    assert "Error bars show the 95% confidence interval of the mean of experiments; they also hold the differences between experiments, and the P values do not." in legend
    legend, methods, _ = pictured(analyze_region_comparison(*measured({"DMSO": [10], "drug": [20]}, control="DMSO")), tmp_path / "one")
    assert "n = 1 experiment per condition" in legend and "from 1 field per condition" in legend and "1 image," in methods


def test_two_experiments_give_no_test_of_all_groups_through_a_third():
    """A and B stand beside the control in two experiments each, and never beside one another."""
    rows = {"DMSO": [100, 110, 95, 120], "A": [150, 170, None, None], "B": [None, None, 140, 190]}
    found = compare(rows, True, "DMSO", scale="log", least=2)
    assert len(found["comparisons"]) == 2 and (found["omnibus"], found["omnibus_state"]) == (None, None)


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
@pytest.mark.parametrize("method", ["automatic", "rank"])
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
    # A group with two experiments gets its P value; the other one is the same.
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
    """P values of several differences are adjusted, and so are their stars. Where the differences have different tests, the
    sentence says which is which."""
    values = {"DMSO": [100, 118, 92], "a": [124, 150, 97], "b": [108, 133, 108]}
    result = analyze_region_comparison(*measured(values, control="DMSO"))
    first, second = result["comparisons"]
    assert first["p_value"] < .05 < first["p_holm"] or second["p_value"] < .05 < second["p_holm"]
    marks = [bracket.lines[-1] for bracket in experiment_comparison_text.test_annotations(result, list(values), "stars").brackets]
    assert marks == ["n.s." if row["p_holm"] >= .05 else "*" for row in (first, second)]
    legend = experiment_comparison_text.test_annotations(result, list(values), "value").legend
    assert legend[2] == "Test: paired t test on the logarithms of the values; P values adjusted for the number of comparisons (Holm), confidence intervals not adjusted"
    # Beside a knock-out: the drug is compared on logarithms, the knock-out on the values.
    values = {"DMSO": [100, 118, 92], "drug": [142, 161, 131], "KO": [2, -1, 1]}
    result = analyze_region_comparison(*measured(values, control="DMSO"))
    legend = experiment_comparison_text.test_annotations(result, list(values), "value").legend
    assert "Tests: paired t test on the logarithms of the values (drug versus DMSO); paired t test on the values (KO versus DMSO); P values adjusted" in legend[2]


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


def test_groups_kept_within_their_experiments_are_not_put_side_by_side_with_a_third():
    """The control and A share four runs, of which two were taken with another setting; B has cultures of its own, taken half and
    half as well. B can be compared with either of them, and all three have no common way."""
    rows = {"DMSO": [100, 420, 110, 395], "A": [120, 460, 133, 440], "B": [90, 400, 118, 470]}
    units = [Unit(group, f"{group}{index}", float(value), f"run {index}" if group != "B" else None) for group, values in rows.items() for index, value in enumerate(values)]
    found = compare_units(units, list(rows), taken=recorded(units, lambda unit: 400 if int(unit.unit[-1]) % 2 else 100))
    assert (found["omnibus"], found["omnibus_state"], found["reason"]) == (None, None, "none_chosen")
    chosen = compare_units(units, list(rows), contrasts=[("A", "DMSO"), ("B", "DMSO")], taken=recorded(units, lambda unit: 400 if int(unit.unit[-1]) % 2 else 100))
    assert [row["test"] for row in chosen["comparisons"]] == ["paired-t", "welch-t"] and chosen["omnibus"] is None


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
        "left_out": [{"unit": unit, "images": images, "kept": kept} for unit, images, kept in (("p1", 1, 2), ("p2", 2, 0), ("p9", 1, 0))], "left_out_complete": False,
        "corrected": 1, "images": 6, "detector": {"model": "Versatile (fluorescent nuclei)", "versions": ["0.3.0-scijava"], "stain": "Hoechst", "diameter_px": TARGET_DIAMETER_PX}}
    RegionComparisonResultV3.model_validate(result)
    sentence = ("Two experiments (p2, 2 images; p9, 1 image) were left out by the researcher; one image of p1 was left out by the researcher; "
                "outlines were corrected by hand in 1 of 6 images")
    render_common_statistics(result, tmp_path, formats=("svg",))
    legend, methods = ((tmp_path / name).read_text(encoding="utf-8") for name in ("figure-caption.md", "methods.md"))
    assert sentence in legend and methods.count(sentence) == 1
    assert (f"Nuclei were outlined with StarDist (version 0.3.0-scijava for Fiji, model “Versatile (fluorescent nuclei)”) in the Hoechst channel, on copies reduced so that a nucleus is about "
            f"{TARGET_DIAMETER_PX} pixels wide; all values were measured in the original pixels.") in methods
    # Images with DAPI and images with Hoechst belong together: both stains are named.
    mixed = copy.deepcopy(fields)
    next(item for item in mixed["drug0"]["image_info"]["channels"] if item["channel_id"] == "dna")["stain"] = "DAPI"
    assert "in the DAPI or Hoechst channel" in experiment_comparison_text.methods(with_record(calculated, report, {**config, "field_snapshot": mixed, "recipe": detected}, provenance), [])
    # Without anything left out or corrected Methods say so, and the legend is silent. Outlines from another source name no detector.
    report["exclusions"], config["exclusions"], config["left_out"] = [], [], []
    for fid, own in provenance["fields"].items():
        own["history"], report["field_masks"][fid] = [start], {"mask_revision_id": "r1"}
    result = with_record(analyze_region_comparison(report, config, asked), report, config, provenance)
    assert result["record"] == {"left_out": [], "left_out_complete": True, "corrected": 0, "images": 8, "detector": None}
    assert experiment_comparison_text.by_hand(result) == [] and "No image was left out by the researcher; no outline was corrected by hand." in experiment_comparison_text.methods(result, [])
    # Only what is known is denied: a selection names images that the set does not hold, an outline has no history, or no set tells it.
    def said(**more):
        return experiment_comparison_text.by_hand(with_record(analyze_region_comparison(report, config, asked), report, {**config, **more}, provenance), always=True)
    away = {"version": 1, "entries": [{"id": name, "field_id": name, "exclusion_reason": "out of focus"} for name in ("gone1", "gone2")]}
    config.pop("left_out")
    assert said(cohort_sources={}, workspace_selection=away) == ["Two images were left out by the researcher; no outline was corrected by hand"]
    assert said() == ["No outline was corrected by hand"]
    assert said(cohort_sources={}, left_out=[{"field_id": "gone1", "condition": "another", "experimental_unit": None, "pair": None}]) == ["No outline was corrected by hand"]
    # A corrected outline is told in the legend too, also where no image was left out.
    corrected = with_record(calculated, report, config, provenance)
    corrected["record"].update(left_out=[], corrected=1)
    assert experiment_comparison_text.by_hand(corrected) == [f"Outlines were corrected by hand in 1 of {corrected['record']['images']} images"]
    provenance["fields"]["DMSO0"]["history"] = []
    assert said(cohort_sources={}) == ["No image was left out by the researcher"]
    assert said() == []
    # Without named experiments the images are those of their group, never those of a name that nobody gave.
    for field in fields.values():
        field["metadata"] = {"condition": field["metadata"]["condition"]}
    report["exclusions"] = config["exclusions"] = [{"field_id": fid, "region_id": None, "reason": "out of focus"} for fid in ("DMSO2", "DMSO3")]
    assert said(cohort_sources={})[0].startswith("Two images of DMSO were left out by the researcher")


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
        images[name, units[-1].unit] = [f"{name}{run}{index}" for index in range(int(rng.integers(1, 5)))]
        for (code, (by, without)), (index, image) in itertools.product(kinds.items(), enumerate(images[name, units[-1].unit])):
            key = code, *[(), (run,), (name,), (name, run), (name, run, index)][by]
            if rng.random() >= without:
                ways[code][image] = drawn.setdefault(key, int(rng.integers(2)))
    return names, units, images, {code: [way] for code, way in ways.items()}


def exposure_times(images, rng):
    """Exposure times that vary a little from image to image, or that are longer in some groups, experiments or images."""
    jitter, by, factor = float(rng.choice([0, .03, .15])), int(rng.integers(4)), float(rng.choice([1.04, 1.08, 1.5]))
    longer = {}
    return {image: 100 * float(np.exp(rng.normal() * jitter)) * (factor if longer.setdefault([group, name, (group, name[-1]), image][by], rng.random() < .3) else 1)
            for (group, name), own in images.items() for image in own if rng.random() < .97}


def counted(units, kind, rng):
    """The same experiments with numbers of cells in one to twenty images, or with shares of ten to four hundred cells."""
    found, usual = [], float(rng.choice([.02, .2, .97] if kind == "shares" else [.3, 5, 60]))
    for unit in units:
        whole, rate = int(rng.choice([10, 20, 60, 400] if kind == "shares" else [1, 2, 5, 20])), usual * max(unit.value, 1) / 100
        events = int(rng.binomial(whole, min(rate, 1)) if kind == "shares" else rng.poisson(rate * whole))
        found.append(replace(unit, value=events / whole, counted=(events, whole)))
    return found


def test_random_experiments_are_compared_by_the_rules(monkeypatch):
    """Which values are compared, how and on what scale; estimate, interval, P value, its adjustment, the test of
    all groups and the values drawn full: for a thousand experiments, with the tests of SciPy and statsmodels."""
    monkeypatch.setattr(gc, "collect", lambda *_: 0)  # statsmodels empties the memory at every adjustment
    seen = Counter()
    for number in range(1000):
        rng = np.random.default_rng([20261226, number])
        names, units, images, ways = random_experiment(rng)
        method, least, scale = str(rng.choice(["automatic"] * 3 + ["rank"])), int(rng.choice([3, 3, 2])), str(rng.choice(["log", "log", "plain"]))
        raw = bool(rng.random() < .5)
        pairs = [pair for pair in itertools.combinations(names[::-1], 2) if rng.random() < .7]
        kind = str(rng.choice(["measured", "measured", "numbers", "shares"]))
        if kind != "measured":
            units, scale = counted(units, kind, rng), "log" if kind == "numbers" else "arcsine"
        if SETTINGS in ways and rng.random() < .5:  # a second setting, that some files do not record
            ways[SETTINGS].append({image: int(rng.random() < .3) for own in images.values() for image in own if rng.random() < .8})
        times = exposure_times(images, rng) if rng.random() < .5 else {}
        found = compare_units(units, names, contrasts=pairs, method=method, least=least, scale=scale, taken=Taken(images, ways, raw=raw, exposures=times))
        rules = Rules(units, names, scale=scale, method=method, least=least, images=images, ways=ways, raw=raw, exposures=times)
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
            seen["chance"] += got.row["method_settings"].get("chance_in_counting") == "gives the P value"
            assert (got.row["test"], got.row["n_a"], got.row["n_b"]) == (own.test, len(own.first), len(own.second)), (where, pair)
            assert (got.row["p_value"], got.row["p_holm"]) == pytest.approx((own.p, own.holm), rel=1e-6, abs=1e-12), (where, pair)
            if method != "rank":
                assert [got.row[key] for key in ("ci_low", "ci_high")] == pytest.approx([own.low, own.high], rel=1e-6, abs=1e-9), (where, pair)
                by_chance = getattr(own, "chance", False)
                assert (got.row["method"] == "chance in counting the cells") == by_chance or own.p > 1 - 1e-9, (where, pair)
                assert by_chance or own.p > 1 - 1e-9 or [got.row[key] for key in ("statistic", "degrees_of_freedom")] == pytest.approx([own.statistic, own.freedom], rel=1e-6, abs=1e-9), (where, pair)
        assert (found["omnibus"] or {}).get("conditions") == right.together.groups, where
        if right.together.groups:
            seen[right.together.test] += 1
            chance = found["omnibus"]["method"] == "chance in counting the cells"
            key, value = ("p_value", right.together.floor) if chance else ("statistic", right.together.statistic) if method == "rank" else ("p_value", right.together.p)
            assert (found["omnibus_test"], found["omnibus"][key]) == (right.together.test, pytest.approx(value, rel=1e-6, abs=1e-12)), where
        shifts = rules.shifts([pair for pair in pairs if pair in right.differences] or [(name, next(iter(rules.of))) for name in [*rules.of][1:]])
        assert {(item["condition"], item["other"], item["of"]): item["percent"] for item in found["shifts"]} == {own[:3]: pytest.approx(own[3], rel=1e-4) for own in shifts}, where
        seen["shifts"] += bool(shifts)
        assert {group: {*own} for group, own in found["shown"].items()} == {group: {*own} for group, own in right.full.items()}, where
        seen["near zero"] += bool(rules.zero)
        seen["other bits"] += any(not own.within and own.why is None and rules.varying([STORAGE], rules.pictures([*own.first, *own.second])) for own in right.differences.values())
        # One more group never changes which values two others are compared with, and no group taken away does so for one that needs no third.
        gone = str(rng.choice(names))
        rest = compare_units([unit for unit in units if unit.group != gone], names, contrasts=pairs, method=method, least=least, scale=scale, taken=Taken(images, ways, raw=raw, exposures=times))["differences"]
        for pair in rest.keys() & found["differences"].keys():
            before, after = rest[pair].own, found["differences"][pair].own
            if not before.through and not after.through and after.within == before.within:
                assert (before.first, before.second, rest[pair].estimate) == (after.first, after.second, found["differences"][pair].estimate), (where, pair, gone)
        # Two values asked for instead of three: more P values, and the same ones.
        if least == 3:
            two = compare_units(units, names, contrasts=pairs, method=method, least=2, scale=scale, taken=Taken(images, ways, raw=raw, exposures=times))["differences"]
            assert all(two[pair].row and two[pair].row["p_value"] == own.row["p_value"] and two[pair].estimate == own.estimate for pair, own in found["differences"].items() if own.row), where
    assert all(seen[kind] > 9 for kind in ("within", "independent", "through", STORAGE, SETTINGS, PIXELS, "paired-t", "welch-t", "joined-welch-t", "wilcoxon", "mann-whitney-u",
                                           "block-anova", "brown-forsythe", "kruskal-wallis", "friedman", "near zero", "other bits", "chance", "shifts")), seen


def of_type(report, fids, dtype):
    """The files of these images hold numbers of this type; of calculated ones nobody knows whether they were saturated."""
    for fid in fids:
        for channel in report["field_tables"][fid]["channel_provenance"]:
            channel["dtype"] = dtype
        for row in report["field_tables"][fid]["rows"]:
            row.update(storage_limit_fraction=None, acquisition_saturation_fraction=None)


OTHER_TYPES = "the type of the numbers is not the same in all images of drug and of DMSO, so that their values can lie on different scales"


def test_numbers_of_as_many_bits_and_another_type_are_not_compared(tmp_path):
    """Fractions beside whole numbers, both of 32 bits: it is their scales that can differ, not the number of bits."""
    report, config, asked = measured({"DMSO": [10, 11, 9.5], "drug": [14, 15, 13.5]}, shared=False, control="DMSO")
    of_type(report, ("DMSO0", "DMSO1", "DMSO2"), "uint32")
    of_type(report, ("drug0", "drug1", "drug2"), "float32")
    result = analyze_region_comparison(report, config, asked)
    assert (result["comparisons"], result["p_value"]["reason"]) == ([], "storage_differs") and result["changes"][0]["change"] is None
    legend, methods, _ = pictured(result, tmp_path)
    for words in (legend, methods):
        assert words.count(OTHER_TYPES) == 1 and "number of bits" not in words and words.count("Whether pixels are saturated is unknown") == 1
    size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
    assert "storage_differs" not in [note["code"] for note in size["notes"]] and size["p_value"]["reason"] != "storage_differs"


@pytest.mark.parametrize("scale,compared", [(1 / 1000, True), (1 / 1000, False)])
def test_experiments_on_other_scales_are_compared_by_ratios_only(tmp_path, scale, compared):
    """The third experiment was saved as fractions of a thousand. Beside the others its values are nearly zero, but no group is: the
    ratios within the experiments have their P value. A group that is near zero has no ratios, and plain values of two scales no mean."""
    values = {"DMSO": [200, 230, 185], "drug": [260, 280, 235] if compared else [1, 280, 235]}
    units = [Unit(group, f"{group}{run}", value * (scale if run == 2 else 1), f"run {run}") for group, own in values.items() for run, value in enumerate(own)]
    images = {(unit.group, unit.unit): [unit.unit] for unit in units}
    if not compared:  # near zero among the images of one type
        units.append(Unit("drug", "drug3", 250.0, "run 3"))
        units.append(Unit("DMSO", "DMSO3", 210.0, "run 3"))
        images.update({("drug", "drug3"): ["drug3"], ("DMSO", "DMSO3"): ["DMSO3"]})
    taken = Taken(images, {STORAGE: [{own[0]: "float32" if own[0].endswith("2") else "uint16" for own in images.values()}]})
    found = compare_units(units, ["DMSO", "drug"], contrasts=[("drug", "DMSO")], taken=taken, scale="log")
    if compared:
        alike = compare_units([Unit(unit.group, unit.unit, values[unit.group][int(unit.unit[-1])], unit.block) for unit in units], ["DMSO", "drug"], contrasts=[("drug", "DMSO")], scale="log")
        assert found["comparisons"][0]["p_value"] == pytest.approx(alike["comparisons"][0]["p_value"]) and found["taken"] == []
    else:
        assert found["comparisons"] == [] and found["reason"] == STORAGE


def test_values_on_other_scales_in_other_experiments_are_said(tmp_path):
    report, config, asked = measured({"DMSO": [10, 11, 9.5], "drug": [14, 15, 13.5]}, control="DMSO")
    of_type(report, ("DMSO2", "drug2"), "float32")
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and result["notes"] == []
    for words in pictured(result, tmp_path)[:2]:
        assert words.count("The type of the numbers is not the same in all images of DMSO and drug, so that no mean is drawn for them; "
                           "the groups are compared within the experiments.") == 1 and "show the mean of" not in words
    assert [row["mean"] for row in pictured(result, tmp_path)[2]["graphical_summary"]] == [None, None]


def test_the_saturated_cells_are_said_once_and_the_unknown_ones_too(tmp_path):
    report, config, asked = measured({"DMSO": [1, 2, 3.5], "drug": [4, 5, 9]}, control="DMSO")
    cut_and_saturate(report, "drug2", 19, storage_limit_fraction=.25)
    result = analyze_region_comparison(report, config, asked)
    for words in pictured(result, tmp_path)[:2]:
        assert words.count("Saturated pixels, which hold the largest value") == 1 and "upper limit of the camera" not in words
    assert [(own["condition"], own["saturated"], own["unknown"]) for own in result["selection"]["saturation"]] == [("DMSO", 0, 0), ("drug", 1, 0)]


def test_the_scales_are_said_where_only_the_test_of_all_groups_is_drawn(tmp_path):
    """Three groups, no control, the third experiment in fractions: no pair is asked for, and the lines would be means of two scales."""
    report, config, asked = measured({"a": [10, 11, 9.5], "b": [14, 15, 13.5], "c": [20, 21, 18]})
    of_type(report, ("a2", "b2", "c2"), "float32")
    result = analyze_region_comparison(report, config, asked)
    assert result["omnibus"] and result["changes"] == []
    legend, methods, data = pictured(result, tmp_path)
    for words in (legend, methods):
        assert words.count("The type of the numbers is not the same in all images of a, b and c, so that no mean is drawn for them; the groups are "
                           "compared within the experiments.") == 1
    # Nor does any table hold such a mean; a representative image is that in the middle.
    assert [(row["mean"], row["mean_missing_reason"]) for row in result["means"]] == [(None, "values_on_different_scales")] * 3
    assert {group: picked for group, (picked, _) in representative_fields(result, ["a", "b", "c"]).items()} == {"a": "a0", "b": "b0", "c": "c0"}
    assert "show the mean of" not in legend and [row["mean"] for row in data["graphical_summary"]] == [None] * 3


@pytest.mark.parametrize("kind", ["points", "unit-mean-bar", "box", "violin", "histogram"])
def test_a_group_on_two_scales_has_no_mean_in_any_form(tmp_path, kind):
    """The others keep theirs. In no experiment of its own can a value of it be compared with those of another scale."""
    report, config, asked = measured({"DMSO": [10, 11, 9.5, 10.2], "drug": [14, 15, 13.5, 14.1]}, shared=False, control="DMSO")
    of_type(report, ("drug1",), "float64")
    result = analyze_region_comparison(report, config, {**asked, "plot": {"kind": kind}} if kind != "points" else asked)
    legend, _, data = pictured(result, tmp_path)
    assert result["p_value"]["reason"] == "storage_differs"
    assert [(row["mean"] is None, "shape" in row) for row in data["graphical_summary"] if "condition" in row and "mean" in row][1] == (True, False)
    assert data["graphical_summary"][0]["mean"] is not None and legend.count("so that no mean is drawn for it.") == 1 and "within the experiments" not in legend


def test_fractions_are_one_type_however_many_digits_they_have():
    report, config, asked = measured({"DMSO": [10, 11, 9.5], "drug": [14, 15, 13.5]}, shared=False, control="DMSO")
    of_type(report, ("DMSO0", "DMSO1", "DMSO2", "drug0"), "float32")
    of_type(report, ("drug1", "drug2"), "float64")
    result = analyze_region_comparison(report, config, asked)
    assert result["p_value"]["shown"] and "without_mean" not in result["acquisition"]


def ranges(config, **given):
    for fid, (smallest, background, largest) in given.items():
        config["field_snapshot"][fid]["image_info"]["value_ranges"] = {SELECTION["channel_id"]: {"smallest": smallest, "background": background, "largest": largest}}


@pytest.mark.parametrize("drug,said", [((0, .02, 1), True), ((-.1, .02, 1), False), ((0, .02, 1.4), False), ((3, 40, 900), False)])
def test_fractions_that_may_lie_on_other_scales_are_said_and_compared(tmp_path, drug, said):
    """An image that was divided by its largest value, beside one that was not. Ratio images can look the same: nothing is withheld."""
    report, config, asked = measured({"DMSO": [10, 11, 9.5], "drug": [14, 15, 13.5]}, shared=False, control="DMSO")
    of_type(report, report["field_tables"], "float32")
    whole = analyze_region_comparison(report, config, asked)
    ranges(config, DMSO0=(2, 35.5, 800), drug0=drug)
    result = analyze_region_comparison(report, config, asked)
    assert result["comparisons"] == whole["comparisons"] != [] and result["notes"] == whole["notes"]
    for words in pictured(result, tmp_path)[:2]:
        assert words.count("hold only values from 0 to 1, while the background of others lies above 1") == said
    size = analyze_region_comparison(report, config, {**asked, "selection": {**SELECTION, "metric": "area_px", "channel_id": None}})
    assert "scales_may_differ" not in size["acquisition"]


def test_a_colour_of_8_bits_is_one_whatever_its_file_holds_beside_it():
    """Stored with the 16 bits of the other colour it still goes to 255: like a file of 8 bits, and unlike one of 16."""
    for other, compared in (("uint8", True), ("uint16", False)):
        report, config, asked = measured({"DMSO": [10, 11, 9.5], "drug": [14, 15, 13.5]}, shared=False, control="DMSO")
        for fid in report["field_tables"]:
            for channel in report["field_tables"][fid]["channel_provenance"]:
                channel["dtype"] = "uint16" if fid.startswith("drug") else other
            if fid.startswith("drug"):
                config["field_snapshot"][fid]["image_info"]["recorded_bits"] = {SELECTION["channel_id"]: 8}
        result = analyze_region_comparison(report, config, asked)
        assert result["p_value"]["shown"] == compared and (result["p_value"]["reason"] == "storage_differs") != compared


@pytest.mark.parametrize("values", [{"DMSO": [100, 118, 92], "drug": [142, 161, 131], "KO": [2, -1, 1]}, {"A": [120, 140], "B": [220, 210]}, {f"g{at}": [at + 1, at + 2, at + 2.5] for at in range(5)}],
                         ids=["tested", "not tested", "five groups"])
def test_the_screen_is_given_what_the_saved_figure_draws(tmp_path, monkeypatch, values):
    """The axis, the intervals, the names of the experiments and the texts of the brackets are the ones that stand in the drawing."""
    from cytellect_analysis import publication_figure

    result, drawings = analyze_region_comparison(*measured(values, control=next(iter(values)))), []
    given, draw = publication_figure.screen_figure(result), publication_figure.draw_comparison

    def record(fig, ax, *args, **more):
        drawn = draw(fig, ax, *args, **more)
        texts = [ax.yaxis.get_major_formatter()(tick) for tick in ax.get_yticks()]
        drawings.append((drawn, ax.spines["left"].get_bounds(), [*ax.get_yticks()], texts, [text.get_text() for text in ax.get_legend().get_texts()], ax.get_ylabel()))
        return drawn

    monkeypatch.setattr(publication_figure, "draw_comparison", record)
    render_common_statistics(result, tmp_path, formats=("svg",))
    drawn, ends, ticks, texts, runs, title = drawings[-1]
    assert (given["axis"]["bottom"], given["axis"]["top"]) == pytest.approx(ends)
    assert [tick["value"] for tick in given["axis"]["ticks"]] == pytest.approx(ticks) and [tick["text"] for tick in given["axis"]["ticks"]] == texts
    assert given["axis"]["multiplier"] in title
    assert given["intervals"] == {row["condition"]: None if row["ci_low"] is None else (row["ci_low"], row["ci_high"]) for row in drawn.summary}
    assert given["runs"] == runs
    assert sorted((own["left"], own["right"], own["lines"][-1]) for own in given["brackets"]) == sorted((own.left, own.right, own.lines[-1]) for own in drawn.annotations.brackets)
