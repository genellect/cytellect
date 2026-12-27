"""Answers that other people published for their own data (EQ-06), next to the independent derivations in
test_statistics_reference.py. Data, answers and sources: fixtures/public/statistics/reference.json."""
import json
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from cytellect_analysis.common_unit_inference import (
    compare_common_units,
    correlate_common_units,
    omnibus_common_units,
)
from cytellect_analysis.comparison_estimates import _group
from cytellect_analysis.experiment_comparison import Unit, compare_units

REFERENCE = Path(__file__).resolve().parents[1] / "fixtures/public/statistics/reference.json"
# Fractions keep every printed digit until the value is handed to the product as a double.
CASES = json.loads(REFERENCE.read_text(encoding="utf-8"), parse_int=Fraction, parse_float=Fraction)["cases"]


def series(case, subtract="0"):
    return [np.array([float(value - Fraction(subtract)) for value in values])
            for values in CASES[case]["data"].values()]


def silver_f(subtract="0"):
    # Two groups of equal size: the one-way F equals the square of Welch's t.
    return compare_common_units(*series("atmwtag", subtract), "welch-t")["statistic"] ** 2


def silicon():
    units = [Unit(name, str(index), float(value)) for name, values in CASES["sirstv"]["data"].items() for index, value in enumerate(values)]
    first, *others = CASES["sirstv"]["data"]
    return compare_units(units, [first, *others], contrasts=[*zip([first, *others], [*others, first], strict=True)])


ANSWERS = {
    "lew-mean": ("lew", "mean", lambda: _group("y", *series("lew"))["mean"], 1e-9),
    "lew-sd": ("lew", "sd", lambda: _group("y", *series("lew"))["sd"], 1e-9),
    "michelso-mean": ("michelso", "mean", lambda: _group("y", *series("michelso"))["mean"], 1e-9),
    "michelso-sd": ("michelso", "sd", lambda: _group("y", *series("michelso"))["sd"], 1e-9),
    # The first seven digits of every value are the same, so the difference of the two means keeps only
    # eight digits of a double. Without those digits the same data reach the common limit.
    "atmwtag-as-printed": ("atmwtag", "f", silver_f, 1e-8),
    "atmwtag-minus-107.868": ("atmwtag", "f", lambda: silver_f("107.868"), 1e-9),
    "sirstv-f": ("sirstv", "f", lambda: silicon()["omnibus"]["statistic"], 1e-9),
    # The variance of a difference is a fifth of the sum of both variances, so those of the ring of differences add up to twice the residual variance.
    "sirstv-sd": ("sirstv", "residual_sd", lambda: (sum(row["standard_error"] ** 2 for row in silicon()["comparisons"]) / 2) ** .5, 1e-9),
    "norris": ("norris", "r_squared", lambda: correlate_common_units(*series("norris"), "pearson")["statistic"] ** 2, 1e-9),
    "tuna": ("tuna", "rho", lambda: correlate_common_units(*series("tuna"), "spearman")["statistic"], 1e-9),
    "depression": ("depression", "p_two_sided", lambda: compare_common_units(*series("depression"), "wilcoxon")["p_value"], 1e-9),
    "permeability-u": ("permeability", "u",
                       lambda: compare_common_units(*series("permeability"), "mann-whitney-u")["statistic"], 1e-9),
    "permeability-p": ("permeability", "p_two_sided",
                       lambda: compare_common_units(*series("permeability"), "mann-whitney-u")["p_value"], 1e-9),
    "mucociliary": ("mucociliary", "h", lambda: omnibus_common_units(series("mucociliary"), "kruskal-wallis")["statistic"], 1e-9),
}


@pytest.mark.parametrize("name", ANSWERS)
def test_published_reference_values(name):
    case, key, computed, limit = ANSWERS[name]
    published = Fraction(CASES[case]["published"][key])
    assert abs(Fraction(computed()) - published) <= Fraction(limit) * abs(published)


def test_every_published_value_is_checked():
    assert {(case, key) for case, key, *_ in ANSWERS.values()} \
        == {(case, key) for case, entry in CASES.items() for key in entry["published"]}
