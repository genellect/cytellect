"""Groups compared over independent experiments or animals (region comparison 3.0.0): the arithmetic.

All cells of one experiment (of one animal) make one value, and only these values are tested, so more cells or images
never raise n. Which test is used follows from the shape of the experiment alone, never from the values or a p value:

  groups      every experiment holds all of them   test
  2           no                                   Welch t
  2           yes                                  paired t
  3 or more   no                                   one-way analysis of variance; contrasts with the residual of all groups
  3 or more   yes                                  the same with the experiments as blocks (randomised block design)

Definitions, and the simulations the defaults rest on: docs/methods.md, "Group comparison 3.0.0".
"""
from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import scipy
from scipy import stats

from .common_unit_inference import compare_common_units, friedman_common_blocks, omnibus_common_units
from .unit_inference import apply_holm

VERSION = "1.0.0"
AGGREGATION = "unit-mean-of-observations-v1"
FAMILY = "chosen-contrasts"
# A p value needs three independent experiments or animals in a group; the researcher can ask for it from two.
UNITS_FOR_P = 3


@dataclass(frozen=True)
class Unit:
    """The value of one independent experiment or animal in one group."""
    group: str
    unit: str
    value: float
    # The experiment or animal that also holds other groups (cells of one culture divided, two sides of one mouse).
    block: str | None = None


def unit_value(rows: Sequence[Mapping[str, Any]]) -> float | None:
    """The sum over all observations divided by what they are counted over: the mean of all cells, and for a proportion or
    a density all positive cells over all cells, or all cells over the whole area. None when there is nothing to divide by."""
    whole = math.fsum(row["whole"] for row in rows)
    return math.fsum(row["part"] for row in rows) / whole if whole > 0 else None


def full_blocks(units: Sequence[Unit], groups: Sequence[str]) -> list[str]:
    """The experiments or animals that hold every one of these groups."""
    held: dict[str, set[str]] = defaultdict(set)
    for unit in units:
        if unit.block is not None:
            held[unit.block].add(unit.group)
    return sorted(block for block, own in held.items() if own.issuperset(groups))


def _settings(**kwargs) -> dict[str, Any]:
    return {"inference_version": VERSION, "scipy_version": scipy.__version__, "alternative": "two-sided",
            "selection": "by the shape of the experiment; no pretest and no choice by p value", **kwargs}


def _dummies(labels: Sequence[Any], order: Sequence[Any]) -> np.ndarray:
    return np.array([[label == own for own in order] for label in labels], dtype=float)


def _residual(design: np.ndarray, values: np.ndarray) -> tuple[np.ndarray, float, int]:
    coefficients, _, rank, _ = np.linalg.lstsq(design, values, rcond=None)
    left = values - design @ coefficients
    return coefficients, float(left @ left), len(values) - int(rank)


def additive_model(units: Sequence[Unit], groups: Sequence[str], *, blocks: bool) -> dict[str, Any]:
    """Least squares for value = group, or value = group + experiment. With blocks the differences are those within the
    experiments; an experiment that lacks a group still counts for the others."""
    centre = math.fsum(unit.value for unit in units) / len(units)
    values = np.array([unit.value - centre for unit in units])
    own = _dummies([unit.group for unit in units], groups)
    if blocks:
        labels = [("shared", unit.block) if unit.block is not None else ("alone", f"{unit.group}\0{unit.unit}") for unit in units]
        reduced = _dummies(labels, sorted(set(labels)))
        design = np.hstack([own, reduced[:, 1:]])
    else:
        reduced, design = np.ones((len(values), 1)), own
    coefficients, squares, freedom = _residual(design, values)
    _, without, _ = _residual(reduced, values)
    if freedom < 1 or squares <= (np.finfo(float).eps * len(values) * float(np.max(np.abs(values)))) ** 2 * len(values):
        raise ValueError("comparison_not_estimable")
    square = squares / freedom
    return {"coefficients": coefficients, "covariance": np.linalg.pinv(design.T @ design) * square, "freedom": freedom,
            "statistic": max(0.0, without - squares) / (len(groups) - 1) / square}


def _contrast(model: dict[str, Any], groups: Sequence[str], pair: tuple[str, str]) -> dict[str, Any]:
    weight = np.zeros(len(model["coefficients"]))
    weight[groups.index(pair[0])], weight[groups.index(pair[1])] = 1, -1
    estimate, error = float(weight @ model["coefficients"]), float(math.sqrt(weight @ model["covariance"] @ weight))
    statistic, half = estimate / error, float(stats.t.ppf(.975, model["freedom"])) * error
    return {"estimate": estimate, "ci_low": estimate - half, "ci_high": estimate + half, "standard_error": error,
            "statistic": statistic, "degrees_of_freedom": float(model["freedom"]),
            "p_value": float(2 * stats.t.sf(abs(statistic), model["freedom"])), "alternative": "two-sided", "confidence_level": .95}


def _paired(units: Sequence[Unit], pair: tuple[str, str], blocks: Sequence[str]) -> tuple[list[float], list[float]]:
    of = {(unit.block, unit.group): unit.value for unit in units}
    both = [block for block in blocks if (block, pair[0]) in of and (block, pair[1]) in of]
    return [of[block, pair[0]] for block in both], [of[block, pair[1]] for block in both]


def compare_units(units: Sequence[Unit], groups: Sequence[str], *, control: str | None = None,
                  contrasts: Sequence[Sequence[str]] | None = None, method: str = "automatic",
                  least: int = UNITS_FOR_P) -> dict[str, Any]:
    """The test for these units, or why there is none.

    ``contrasts``: the pairs [a, b] whose difference a − b is wanted; without them every group against the control, two
    groups against each other, and with more groups and no control only the test over all groups. ``least``: the smallest
    number of units a tested group has. A group with fewer is not tested and is named in ``left_out``."""
    groups = list(groups)
    keys = [(unit.group, unit.unit) for unit in units]
    if len(set(keys)) != len(keys) or any(unit.group not in groups or not math.isfinite(unit.value) for unit in units):
        raise ValueError("comparison_units_invalid")
    counts = {group: sum(unit.group == group for unit in units) for group in groups}
    tested = [group for group in groups if counts[group] >= least]
    found: dict[str, Any] = {"kind": "independent", "test": "none", "omnibus_test": None, "comparisons": [], "omnibus": None,
                             "reason": None, "groups": tested, "full_blocks": [],
                             "left_out": [{"condition": group, "units": counts[group], "needed": least - counts[group]}
                                          for group in groups if counts[group] < least]}
    chosen = [unit for unit in units if unit.group in tested]
    # The figure joins the units of one experiment also when nothing is tested.
    present = [group for group in groups if counts[group]]
    if len(present) > 1 and full_blocks(units, present) and all(unit.block is not None for unit in units):
        found["kind"] = "paired"
    if len(groups) < 2 or len(tested) < 2:
        return {**found, "reason": "one_group" if len(groups) < 2 else "units_needed"}
    blocks = full_blocks(chosen, tested)
    matched = len(blocks) >= least
    found.update(kind="paired" if matched else "independent", full_blocks=blocks if matched else [])
    if contrasts is not None:
        pairs = [(a, b) for a, b in contrasts if a in tested and b in tested and a != b]
    elif control is not None:
        pairs = [(group, control) for group in tested if group != control] if control in tested else []
    else:
        pairs = [(tested[1], tested[0])] if len(tested) == 2 else []
    if not pairs and len(tested) < 3:
        return {**found, "reason": "units_needed"}
    values = {group: [unit.value for unit in chosen if unit.group == group] for group in tested}
    rows, omnibus = [], None
    try:
        if len(tested) > 2:
            if method == "automatic":
                model = additive_model(chosen, tested, blocks=matched)
                numerator, freedom = len(tested) - 1, model["freedom"]
                omnibus = {"method": "randomised-block ANOVA" if matched else "one-way ANOVA", "statistic": model["statistic"],
                           "p_value": float(stats.f.sf(model["statistic"], numerator, freedom)),
                           "group_sizes": [len(values[group]) for group in tested], "correction_family": None,
                           "multiplicity": "one test over all groups; separate from the chosen contrasts",
                           "method_settings": _settings(p_value_method="F distribution", alternative="omnibus",
                                                        degrees_of_freedom_numerator=numerator, degrees_of_freedom_denominator=freedom,
                                                        blocks="experiments" if matched else None, residual="common to all groups")}
                found.update(test="block-anova-t" if matched else "anova-t", omnibus_test="block-anova" if matched else "anova")
            elif matched:
                found.update(test="wilcoxon" if method == "rank" else "paired-t", omnibus_test="friedman" if method == "rank" else None)
                if method == "rank":
                    of = {(unit.block, unit.group): unit.value for unit in chosen}
                    omnibus = friedman_common_blocks([[of[block, group] for block in blocks] for group in tested])
            else:
                found.update(test="mann-whitney-u" if method == "rank" else "welch-t",
                             omnibus_test="kruskal-wallis" if method == "rank" else "welch-anova")
                omnibus = omnibus_common_units([values[group] for group in tested], found["omnibus_test"])
        else:
            found["test"] = ({True: "wilcoxon", False: "paired-t"} if matched else {True: "mann-whitney-u", False: "welch-t"})[method == "rank"]
        for a, b in pairs:
            if found["test"] in ("anova-t", "block-anova-t"):
                row = {**_contrast(model, tested, (a, b)), "n_a": len(values[a]), "n_b": len(values[b]),
                       "method": ("randomised-block" if matched else "one-way") + " ANOVA, contrast with the common residual",
                       "method_settings": _settings(p_value_method="Student t reference distribution", residual="common to all groups",
                                                    blocks="experiments" if matched else None)}
                first, second = values[a], values[b]
            else:
                first, second = _paired(chosen, (a, b), blocks) if matched else (values[a], values[b])
                row = compare_common_units(first, second, found["test"])
                row["method_settings"].update(selection=_settings()["selection"] if method == "automatic" else "chosen by the researcher")
            rows.append({"group_a": a, "group_b": b, **row, "n_unit": "independent experiments or animals",
                         "mean_a": math.fsum(first) / len(first), "mean_b": math.fsum(second) / len(second)})
    except ValueError as error:
        if str(error) not in ("comparison_not_estimable", "common_statistics_constant_units", "common_statistics_not_estimable",
                              "common_statistics_insufficient_nonzero_pairs"):
            raise
        # The values are the same in every experiment: there is nothing to test against.
        return {**found, "test": "none", "omnibus_test": None, "reason": "no_variation"}
    apply_holm(rows, FAMILY)
    return {**found, "comparisons": rows, "omnibus": omnibus}
