"""What chance in counting alone does to a comparison of proportions, or of numbers of cells (comparison 3.0.0).

No positive cell among 20 is not a precise 0%: three experiments that all show it hardly spread, and a t test takes that for
certainty. Here the values are held against what so few cells give by chance when the groups have one share, or one number per
image, in common: how far every value then lies from it on average (the arcsine of a small share comes out too low where few cells
are counted) and how much it varies, both exact sums over the binomial or the Poisson distribution. A P value is never smaller, and
an interval never narrower, than this allows. Definitions and simulations: docs/methods.md, "Group comparison 3.0.0"."""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from functools import lru_cache

import numpy as np
from scipy import stats

# (events, what they are counted over): positive cells and all cells, or cells and images or area.
Count = tuple[float, float]


def common(counts: Iterable[Count]) -> float:
    """The share, or the number for each image, of several counts together."""
    counts = list(counts)
    return math.fsum(events for events, _ in counts) / math.fsum(whole for _, whole in counts)


def own_rate(counts: Sequence[Count], *, share: bool) -> float:
    """The rate of one group for its own error, with half an event more, because nothing found is not known to be nothing."""
    return (math.fsum(events for events, _ in counts) + .5) / (math.fsum(whole for _, whole in counts) + share)


@lru_cache(maxsize=65536)
def by_chance(rate: float, whole: float, scale: str) -> tuple[float, float]:
    """How far a value counted over ``whole`` lies from ``rate`` on average, and its variance, on the scale of the comparison:
    shares by the arcsine, numbers by the logarithm (of those that are not zero) or as they are."""
    if scale == "plain":
        return 0.0, rate / whole
    expected = rate * whole
    if expected <= 0 or scale == "arcsine" and rate >= 1:
        return 0.0, 0.0
    width = 12 * math.sqrt(expected * (1 - rate if scale == "arcsine" else 1)) + 30
    first, last = max(int(expected - width), 0 if scale == "arcsine" else 1), int(expected + width)
    if scale == "arcsine":
        events = np.arange(first, min(last, round(whole)) + 1)
        chances, values, right = stats.binom.pmf(events, round(whole), rate), np.arcsin(np.sqrt(events / round(whole))), math.asin(math.sqrt(rate))
    else:
        events = np.arange(first, last + 1)
        chances, values, right = stats.poisson.pmf(events, expected), np.log(events), math.log(expected)
    chances, values = chances / chances.sum(), values - right
    middle = float(chances @ values)
    # Nine digits: the last ones of the distributions depend on the processor.
    away, variance = (float(f"{value:.9g}") for value in (middle, float(chances @ (values - middle) ** 2)))
    return away, variance


def difference(terms: Sequence[tuple[float, float, Count]], scale: str) -> tuple[float, float]:
    """What chance does to a sum of values, each (its weight in the sum, the rate that it has in common with others, its count):
    how far it lies from zero on average, and its standard error."""
    found = [(weight, *by_chance(rate, whole, scale)) for weight, rate, (_, whole) in terms]
    return abs(math.fsum(weight * away for weight, away, _ in found)), math.sqrt(math.fsum(weight ** 2 * variance for weight, _, variance in found))


def p_value(estimate: float, away: float, error: float) -> float:
    """How often chance in counting alone gives a difference as large as this one."""
    beyond = abs(estimate) - away
    return 1.0 if beyond <= 0 else float(2 * stats.norm.sf(beyond / error)) if error > 0 else 0.0


def half_width(away: float, error: float) -> float:
    """What the 95% interval has at least on either side; it holds zero exactly when ``p_value`` is not below 0.05."""
    return away + float(stats.norm.ppf(.975)) * error


def p_value_together(groups: Sequence[tuple[float, Sequence[tuple[float, Count]]]], scale: str) -> tuple[float, float]:
    """The same for several groups at once, each (its mean, the rate and the count of all its values): chi-squared and the P value."""
    found = [(mean, *difference([(1 / len(values), rate, count) for rate, count in values], scale)) for mean, values in groups]
    if any(error <= 0 for *_, error in found):
        return 0.0, 1.0
    middle = math.fsum(mean / error ** 2 for mean, _, error in found) / math.fsum(1 / error ** 2 for *_, error in found)
    squares = math.fsum((max(abs(mean - middle) - away, 0) / error) ** 2 for mean, away, error in found)
    return squares, float(stats.chi2.sf(squares, len(found) - 1))
