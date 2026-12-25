"""Groups compared over independent experiments or animals (region comparison 3.0.0): the arithmetic.

All cells of one experiment (of one animal) make one value, and only these values are tested, so more cells or images
never raise n. Which test is used follows from the shape of the experiment alone, never from the values or a p value:

  groups      matched   test
  2           no        Welch t
  2           yes       paired t
  3 or more   no        one-way analysis of variance; contrasts with the residual of all groups
  3 or more   yes       the same with the experiments as blocks (randomised block design)

The groups are matched when the experiments hold several of them, as long as this loses no group and at most one value in
five: a value whose experiment holds no other group says nothing in a matched test, so it is drawn, named and not counted
in n. Otherwise every value is compared as independent, which is cautious if some experiments do hold several groups.

Definitions, and the simulations the defaults rest on: docs/methods.md, "Group comparison 3.0.0". The model is calculated
without a library of linear algebra: a saved result has to come out the same, to the last bit, on every processor.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import scipy
from scipy import stats

from .common_unit_inference import compare_common_units, friedman_common_blocks, omnibus_common_units
from .unit_inference import apply_holm

VERSION = "1.0.0"
AGGREGATION = "unit-mean-of-observations-v1"
FAMILY = "chosen-contrasts"
# A p value needs three independent experiments or animals in a group; the researcher can ask for it from two.
UNITS_FOR_P = 3
# What the tests say when there is nothing to test against: the values, or the differences, are all the same.
NO_SPREAD = frozenset({"comparison_not_estimable", "common_statistics_constant_units", "common_statistics_not_estimable",
                       "common_statistics_insufficient_nonzero_pairs"})


@dataclass(frozen=True)
class Unit:
    """The value of one independent experiment or animal in one group."""
    group: str
    unit: str
    value: float
    # The experiment or animal, when it can hold other groups as well (cells of one culture divided, two sides of one mouse).
    block: str | None = None


def unit_value(rows: Sequence[Mapping[str, Any]]) -> float | None:
    """The sum over all observations divided by what they are counted over: the mean of all cells, and for a proportion or
    a density all positive cells over all cells, or all cells over the whole area. None when there is nothing to divide by."""
    whole = math.fsum(row["whole"] for row in rows)
    return math.fsum(row["part"] for row in rows) / whole if whole > 0 else None


def mean(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values)


def matched_units(units: Sequence[Unit], groups: Sequence[str], least: int) -> list[Unit] | None:
    """The values of a matched test of these groups, or None where the groups are not matched."""
    chosen = [unit for unit in units if unit.group in groups]
    held: dict[str, set[str]] = defaultdict(set)
    for unit in chosen:
        if unit.block is not None:
            held[unit.block].add(unit.group)
    used = [unit for unit in chosen if unit.block is not None and len(held[unit.block]) > 1]
    counts = Counter(unit.group for unit in used)
    if len(groups) < 2 or 5 * (len(chosen) - len(used)) > len(chosen) or any(counts[group] < least for group in groups):
        return None
    # Groups that never share an experiment, also not through a third one, cannot be compared within experiments.
    joined, more = {groups[0]}, True
    while more:
        more = False
        for own in held.values():
            if own & joined and not own <= joined:
                joined |= own
                more = True
    return used if joined.issuperset(groups) else None


def _settings(**kwargs) -> dict[str, Any]:
    return {"inference_version": VERSION, "scipy_version": scipy.__version__, "alternative": "two-sided",
            "selection": "by the shape of the experiment; no pretest and no choice by p value", **kwargs}


def _factor(matrix: list[list[float]]) -> list[list[float]]:
    """Cholesky's factor of a symmetric positive definite matrix."""
    lower: list[list[float]] = []
    for i, row in enumerate(matrix):
        lower.append([])
        for j in range(i + 1):
            rest = row[j] - math.fsum(lower[i][k] * lower[j][k] for k in range(j))
            if i == j and rest <= 0:
                raise ValueError("comparison_not_estimable")
            lower[i].append(math.sqrt(rest) if i == j else rest / lower[j][j])
    return lower


def _solve(lower: list[list[float]], right: Sequence[float]) -> list[float]:
    size, found = len(lower), list(right)
    for i in range(size):
        found[i] = (found[i] - math.fsum(lower[i][k] * found[k] for k in range(i))) / lower[i][i]
    for i in reversed(range(size)):
        found[i] = (found[i] - math.fsum(lower[k][i] * found[k] for k in range(i + 1, size))) / lower[i][i]
    return found


def _product(first: Sequence[float], second: Sequence[float]) -> float:
    return math.fsum(a * b for a, b in zip(first, second, strict=True))


class AdditiveModel:
    """Least squares for value = group, or value = group + experiment. With experiments as blocks the differences are those
    within the experiments; one that lacks a group still counts for the groups that it holds."""

    def __init__(self, units: Sequence[Unit], groups: Sequence[str], *, blocks: bool):
        self.groups, count = list(groups), range(len(groups))
        centre = mean([unit.value for unit in units])
        place = {group: index for index, group in enumerate(groups)}
        rows = [(place[unit.group], unit.block, unit.value - centre) for unit in units]
        self._sizes = Counter(group for group, *_ in rows)
        totals = [math.fsum(value for own, _, value in rows if own == group) for group in count]
        self._lower: list[list[float]] = []
        if blocks:
            members: dict[str | None, list[tuple[int, float]]] = defaultdict(list)
            for group, block, value in rows:
                members[block].append((group, value))
            # What each experiment holds of every group, its sum and its size.
            held = [([sum(group == own for group, _ in part) for own in count], math.fsum(value for _, value in part), len(part)) for part in members.values()]
            matrix = [[(self._sizes[a] if a == b else 0) - math.fsum(own[a] * own[b] / size for own, _, size in held) for b in count] for a in count]
            right = [totals[a] - math.fsum(own[a] * total / size for own, total, size in held) for a in count]
            # Only differences between groups are defined: the first group is held at zero.
            self._lower = _factor([row[1:] for row in matrix[1:]])
            self._effects = [0.0, *_solve(self._lower, right[1:])]
            shifts = {block: (total - _product(own, self._effects)) / size for block, (own, total, size) in zip(members, held, strict=True)}
            residuals = [value - self._effects[group] - shifts[block] for group, block, value in rows]
            level, between = mean(list(shifts.values())), _product(self._effects, right)
            self.freedom = len(rows) - len(groups) - len(held) + 1
        else:
            self._effects = [totals[group] / self._sizes[group] for group in count]
            residuals = [value - self._effects[group] for group, _, value in rows]
            grand = math.fsum(totals) / len(rows)
            level, between = 0.0, math.fsum(self._sizes[group] * (self._effects[group] - grand) ** 2 for group in count)
            self.freedom = len(rows) - len(groups)
        # The mean of each group as it would be if every experiment held all of them: the plain mean where they do.
        self.means = {group: centre + level + effect for group, effect in zip(groups, self._effects, strict=True)}
        squares, largest = math.fsum(value * value for value in residuals), max(abs(value) for *_, value in rows)
        if self.freedom < 1 or squares <= (2.0 ** -52 * len(rows) * largest) ** 2 * len(rows):
            raise ValueError("comparison_not_estimable")
        self.square = squares / self.freedom
        self.statistic = max(0.0, between) / (len(groups) - 1) / self.square

    def contrast(self, a: str, b: str) -> dict[str, Any]:
        first, second = self.groups.index(a), self.groups.index(b)
        if self._lower:
            weights = [float((index == first) - (index == second)) for index in range(1, len(self.groups))]
            spread = _product(weights, _solve(self._lower, weights))
        else:
            spread = 1 / self._sizes[first] + 1 / self._sizes[second]
        estimate, error = self._effects[first] - self._effects[second], math.sqrt(spread * self.square)
        statistic, half = estimate / error, float(stats.t.ppf(.975, self.freedom)) * error
        return {"estimate": estimate, "ci_low": estimate - half, "ci_high": estimate + half, "standard_error": error,
                "statistic": statistic, "degrees_of_freedom": float(self.freedom), "mean_a": self.means[a], "mean_b": self.means[b],
                "p_value": float(2 * stats.t.sf(abs(statistic), self.freedom)), "alternative": "two-sided", "confidence_level": .95}


def _both(units: Sequence[Unit], a: str, b: str, matched: bool) -> tuple[list[Unit], list[Unit]]:
    """The values of two groups: matched, those of every experiment that holds both, in one order."""
    first, second = ([unit for unit in units if unit.group == group] for group in (a, b))
    if not matched:
        return first, second
    of, other = ({str(unit.block): unit for unit in own} for own in (first, second))
    shared = sorted(of.keys() & other.keys())
    return [of[block] for block in shared], [other[block] for block in shared]


def compare_units(units: Sequence[Unit], groups: Sequence[str], *, contrasts: Sequence[Sequence[str]] = (), method: str = "automatic",
                  least: int = UNITS_FOR_P, omnibus: bool = True) -> dict[str, Any]:
    """The tests for these values, or why there are none.

    ``contrasts``: the pairs [a, b] whose difference a − b is wanted. ``least``: the smallest number of experiments or
    animals that a tested group has; one with fewer is named in ``left_out``. ``omnibus``: also one test over all groups,
    when there are three or more. ``units`` in the answer are the values that the tests used (all of them when nothing is
    tested), ``groups`` the groups they belong to; the others are only drawn. ``adjusted``: the means of the groups as if
    every experiment held all of them, where the test compares these because some lack a group."""
    groups = list(groups)
    keys = Counter((unit.group, unit.block if unit.block is not None else unit.unit) for unit in units)
    if max(keys.values(), default=1) > 1 or any(unit.group not in groups or not math.isfinite(unit.value) for unit in units):
        raise ValueError("comparison_units_invalid")
    counts = Counter(unit.group for unit in units)
    present, tested = [group for group in groups if counts[group]], [group for group in groups if counts[group] >= least]
    left_out = [{"condition": group, "units": counts[group], "needed": least - counts[group]} for group in groups if counts[group] < least]
    found: dict[str, Any] = {
        "kind": "paired" if matched_units(units, present, 1) else "independent", "test": "none", "omnibus_test": None, "comparisons": [],
        "omnibus": None, "reason": None, "groups": [], "units": list(units), "untested": [], "left_out": left_out, "adjusted": None}
    if len(present) < 2:
        return {**found, "reason": "one_group"}
    pairs = [(a, b) for a, b in contrasts if a in tested and b in tested and a != b]
    overall = omnibus and len(tested) > 2
    if not pairs and not overall:
        return {**found, "reason": "units_needed" if left_out else "none_chosen"}
    within = matched_units(units, tested, least)
    matched, chosen = within is not None, within or [unit for unit in units if unit.group in tested]
    values = {group: [unit.value for unit in chosen if unit.group == group] for group in tested}
    over: str | None = None
    if method == "automatic" and len(tested) > 2:
        test, over = ("block-anova-t", "block-anova") if matched else ("anova-t", "anova")
    else:
        test = ({"rank": ("mann-whitney-u", "wilcoxon")}.get(method) or ("welch-t", "paired-t"))[matched]
        if len(tested) > 2:
            over = {"rank": ("kruskal-wallis", "friedman"), "separate-variance": ("welch-anova", None)}[method][matched]
    model, whole, flat = None, None, False
    try:
        if over in ("anova", "block-anova"):
            model = AdditiveModel(chosen, tested, blocks=matched)
            whole = {"method": "randomised-block ANOVA" if matched else "one-way ANOVA", "statistic": model.statistic,
                     "p_value": float(stats.f.sf(model.statistic, len(tested) - 1, model.freedom)),
                     "group_sizes": [len(values[group]) for group in tested], "correction_family": None,
                     "multiplicity": "one test over all groups; separate from the chosen contrasts",
                     "method_settings": _settings(p_value_method="F distribution", alternative="omnibus", degrees_of_freedom_numerator=len(tested) - 1,
                                                  degrees_of_freedom_denominator=model.freedom, blocks="experiments" if matched else None,
                                                  residual="common to all groups")}
        elif over == "friedman":
            of = {(unit.block, unit.group): unit.value for unit in chosen}
            full = sorted({str(unit.block) for unit in chosen if all((unit.block, group) in of for group in tested)})
            whole = friedman_common_blocks([[of[block, group] for block in full] for group in tested]) if len(full) >= least else None
        elif over is not None:
            whole = omnibus_common_units([values[group] for group in tested], over)
    except ValueError as error:
        if str(error) not in NO_SPREAD:
            raise
        flat = True
    rows, untested, used = [], [], [*chosen] if whole is not None and omnibus else []
    for a, b in pairs:
        first, second = _both(chosen, a, b, matched)
        try:
            if test in ("anova-t", "block-anova-t"):
                if model is None:
                    raise ValueError("comparison_not_estimable")
                first, second = chosen, []
                row = {**model.contrast(a, b), "n_a": len(values[a]), "n_b": len(values[b]),
                       "method": ("randomised-block" if matched else "one-way") + " ANOVA, contrast with the common residual",
                       "method_settings": _settings(p_value_method="Student t reference distribution", residual="common to all groups",
                                                    blocks="experiments" if matched else None)}
            elif min(len(first), len(second)) < least:
                untested.append({"group_a": a, "group_b": b, "reason": "units_needed"})
                continue
            else:
                of_a, of_b = ([unit.value for unit in own] for own in (first, second))
                row = {**compare_common_units(of_a, of_b, test), "mean_a": mean(of_a), "mean_b": mean(of_b)}
                row["method_settings"].update(selection=_settings()["selection"] if method == "automatic" else "chosen by the researcher")
        except ValueError as error:
            if str(error) not in NO_SPREAD:
                raise
            untested.append({"group_a": a, "group_b": b, "reason": "no_variation"})
            continue
        used += [*first, *second]
        rows.append({"group_a": a, "group_b": b, **row, "n_unit": "independent experiments or animals"})
    whole = whole if omnibus else None
    if not rows and whole is None:
        reasons = {row["reason"] for row in untested}
        return {**found, "untested": untested, "reason": "no_variation" if flat or "no_variation" in reasons else "units_needed" if reasons else "none_chosen"}
    apply_holm(rows, FAMILY)
    compared = [unit for unit in units if unit in used]
    return {**found, "kind": "paired" if matched else "independent", "test": test if rows else "none", "omnibus_test": over if whole else None,
            "comparisons": rows, "omnibus": whole, "groups": [group for group in tested if any(unit.group == group for unit in compared)],
            "untested": untested, "units": compared,
            "adjusted": model.means if model is not None and matched and len(chosen) < len(tested) * len({unit.block for unit in chosen}) else None}
