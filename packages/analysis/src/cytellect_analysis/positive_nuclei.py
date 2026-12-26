"""Positive and negative nuclei by their brightness (positive-nuclei/1.0.0 and 1.1.0).

The limit is found for every experiment from all of its nuclei, those of all its groups together, by one rule:

1. Where the nuclei make two populations, the limit lies in the middle of the stretch between them that holds few nuclei. Two
   are believed only when the smaller one cannot be the end of the larger one: a broad tail (Ki67, c-Fos) or a few nuclei that
   happen to lie apart are no population of their own.
2. An experiment whose nuclei do not divide takes the limit of those that do, or that of all of them together when only so many
   nuclei show two populations. When its nuclei lie above that limit, they are the positive ones.
3. Where none divides, the limit is the upper end of the negative nuclei: their middle and ``REACH`` times the spread that they
   have below it, and at most the brightness of the brightest nucleus. The nuclei above the middle, among which the positive
   ones are, do not move it.

The place between two populations hardly depends on how many nuclei each of them has, as Otsu's threshold does. One number
moves the limits of all experiments together: it multiplies every limit, counted from the background, so it means the same
whatever the staining or the exposure of a day was, and any limit can be reached.

Rule 3 takes the only population for the negative one. Where nearly every nucleus is positive in every experiment, that is
wrong, and nothing in the values tells it: the result says that the nuclei do not divide (``divided``), and a control without
the first antibody, or the shift, sets it right.

1.1.0 (``decide_positive_alike``) is the same rule for each class of images that were taken with the same settings: one limit
for images of another gain or laser fits none of them. Saved figures keep 1.0.0.

Values are those of the comparison (brightness.py). Every number that the screen draws and that a saved figure needs is in the
result; ``is_positive`` classifies by the limits that are written there and calculates none. Definitions, and the images that
the rule was tried on: docs/methods.md, "Positive nuclei 1.0.0".
"""
from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import ndimage, stats

from .positive_nuclei_contracts import (
    AxisTick,
    BrightnessAxis,
    PositiveDecision,
    PositiveDecisionAlike,
    PositiveUnit,
    PositiveUnitAlike,
    Source,
)

# Nuclei of one kind differ in brightness by about a half: the width, on the scale of the logarithm, that their distribution
# is smoothed with (times 1.06 / n^(1/5), Scott's rule). The middle of one kind is looked for with twice that width: its top is
# flat, and would else be found anywhere on it.
KIND_WIDTH, MIDDLE = .5, 2
# A stretch between two populations: the nuclei lie at most half as dense as at the top of the smaller one, and it reaches as
# far as they hardly become denser than at its lowest point (a tenth of the way up to that top).
VALLEY, FLAT = .5, .1
# The largest probability that the smaller population is the end of the larger one, and how many nuclei can show two at all.
CHANCE, FEWEST = 1e-4, 10
# How many spreads above their middle the negative nuclei end: 99 in 100 of them lie below, if they spread as far to the bright
# side as to the dark one.
REACH = 2.326
# The scale turns from linear to logarithmic at the brightness of the darkest hundredth of the nuclei, and at least at this part
# of what lies between them and the brightest hundredth.
DARKEST, LINEAR = .01, .01
BINS = 60
# A limit is written, shown and used with this many digits, counted from where the brightness is zero.
DIGITS = 4

Values = np.ndarray


@dataclass(frozen=True)
class Populations:
    """What the values of some nuclei show. ``limit``: between two populations, None where there is one. ``middle``, ``end`` and
    ``lower_end`` are those of the negative nuclei: of the lower population, or of the only one."""
    limit: float | None
    middle: float
    end: float
    lower_end: float
    brightest: float


def _scale(values: Values) -> float:
    """Where the scale turns from linear to logarithmic. The darkest nuclei say it, whatever part of all the negative ones are:
    around a background of zero they spread to both sides of it, and there a logarithm would tear them apart."""
    low, high = (float(value) for value in np.quantile(values, [DARKEST, 1 - DARKEST]))
    return max(abs(low), LINEAR * (high - low), 1e-9)


def _density(places: Values, wider: float = 1.0) -> tuple[Values, Values]:
    """How many nuclei lie around every place of a fine grid, smoothed with a normal curve."""
    width = wider * 1.06 * KIND_WIDTH * places.size ** -.2
    step = width / 6
    grid = np.arange(math.floor((places.min() - 5 * width) / step), math.ceil((places.max() + 5 * width) / step) + 1) * step
    counts = np.histogram(places, np.append(grid - step / 2, grid[-1] + step / 2))[0].astype(np.float64)
    return grid, ndimage.gaussian_filter1d(counts, 6, mode="constant", truncate=5)


def _is_the_end(few: int, between: int, distances: Values, length: float, least: float = 0.0) -> float:
    """The probability that so many nuclei lie beyond a stretch, if they were the end of the population before it: its nuclei
    become fewer with the distance from its middle as fast as those do that lie before the stretch. Below a population they
    do so by e for each unit of the logarithm at most: nuclei that are spread evenly over the brightness look like that."""
    reach = max(float(distances.mean()) if distances.size else 0.0, least)
    return float(stats.binom.sf(few - 1, few + between, math.exp(-length / reach) if reach > 0 else 0.0))


def _between(places: Values) -> float | None:
    """The middle of the widest stretch that divides the nuclei into two populations; ``places`` in rising order."""
    grid, density = _density(places)
    tops = [i for i in range(1, density.size - 1) if density[i] > density[i - 1] and density[i] >= density[i + 1]]
    widest, cut = 0.0, None
    for first, second in zip(tops, tops[1:], strict=False):
        lowest = first + int(np.argmin(density[first:second + 1]))
        left, right = int(np.argmax(density[:lowest])), lowest + int(np.argmax(density[lowest:]))
        smaller = min(density[left], density[right])
        if density[lowest] > VALLEY * smaller:
            continue
        flat = density[lowest] + FLAT * (smaller - density[lowest])
        start = end = lowest
        while density[start - 1] <= flat:
            start -= 1
        while density[end + 1] <= flat:
            end += 1
        length = float(grid[end] - grid[start])
        below, above = int(np.searchsorted(places, grid[start])), places.size - int(np.searchsorted(places, grid[end]))
        if length <= widest or not below or not above:
            continue
        between = places.size - below - above
        if above <= below:
            chance = _is_the_end(above, between, places[(places > grid[left]) & (places <= grid[start])] - grid[left], length)
        else:
            chance = _is_the_end(below, between, grid[right] - places[(places < grid[right]) & (places >= grid[end])], length, 1.0)
        if chance <= CHANCE:
            widest, cut = length, float(grid[(start + end) // 2])
    return cut


def _ends(below: Values, middle: float) -> tuple[float, float]:
    """How far a population reaches, from the nuclei below its middle alone: ``REACH`` spreads to both sides, on a scale that
    is logarithmic above the middle, because the spread of a brightness grows with it, and linear where the middle is about zero."""
    spread = 1.4826 * float(np.median(middle - below)) if below.size else 0.0
    turn = max(abs(middle), spread, 1e-9)
    place = math.asinh(middle / turn)
    step = REACH * 1.4826 * float(np.median(place - np.arcsinh(below / turn))) if below.size else 0.0
    return turn * math.sinh(place - step), turn * math.sinh(place + step)


def populations(values: Sequence[float] | Values) -> Populations:
    """The two populations of the values, or the one that they make."""
    brightness = np.asarray(values, dtype=np.float64)
    if brightness.ndim != 1 or not brightness.size or not np.isfinite(brightness).all():
        raise ValueError("positive_nuclei_values_invalid")
    scale = _scale(brightness)
    cut = _between(np.sort(np.arcsinh(brightness / scale))) if brightness.size >= FEWEST else None
    limit = None if cut is None else scale * math.sinh(cut)
    negative = brightness if limit is None else brightness[brightness <= limit]
    scale = _scale(negative)
    grid, density = _density(np.arcsinh(negative / scale), MIDDLE)
    # The top of the density, among the values: the grid is no finer than it has to be.
    middle = float(np.clip(scale * math.sinh(float(grid[int(np.argmax(density))])), negative.min(), negative.max()))
    lower_end, end = _ends(negative[negative <= middle], middle)
    return Populations(limit, middle, end, lower_end, float(brightness.max()))


def _alone(own: Populations, controls: Sequence[Populations]) -> tuple[float, Source]:
    """The limit from the nuclei themselves, and from a control where there is one."""
    end = max((control.end for control in controls), default=-math.inf)
    if own.limit is not None:
        return (own.limit, "own") if own.limit >= end else (end, "control")
    if own.end < end or controls and own.lower_end > end:  # in the second case all of them are brighter than the control
        return end, "control"
    return min(own.end, own.brightest), "negatives"


def _borrowed(own: Populations, divided: Sequence[Populations], controls: Sequence[Populations], comparable: bool, name: Source) -> tuple[float, Source]:
    """The limit of nuclei that divide, for an experiment whose own do not."""
    if not comparable:
        # As far above its negative nuclei as in the others, measured by how far the negative nuclei themselves reach.
        times = [(other.limit - other.middle) / (other.end - other.middle) for other in divided if other.limit is not None and other.end > other.middle]
        return (min(own.middle + statistics.median(times) * (own.end - own.middle), own.brightest), name) if times else _alone(own, controls)
    limit = statistics.median(other.limit for other in divided if other.limit is not None)
    alone = _alone(own, controls)
    return (limit, name) if own.middle > limit or limit >= alone[0] else alone


@dataclass(frozen=True)
class _Found:
    """What the rule says of one experiment, before the slider."""
    conditions: list[str]
    nuclei: Values
    limit: float
    source: Source
    zero: float
    divided: bool


def _found(values: Mapping[str, Mapping[str, Sequence[float] | Values]], *, above_background: bool, comparable: bool, control: str | None) -> tuple[dict[str, _Found], bool]:
    """The limit of every experiment, and whether they have one together; nothing where there is no nucleus to judge."""
    kept = {unit: {group: np.asarray(those, dtype=np.float64) for group, those in own.items() if len(those)} for unit, own in values.items()}
    controls = {unit: populations(own[control]) for unit, own in kept.items() if control is not None and control in own}
    held = {unit: there for unit, own in kept.items() if (there := {group: those for group, those in own.items() if group != control})}
    if not held:
        return {}, False
    nuclei = {unit: np.concatenate(list(own.values())) for unit, own in held.items()}
    seen = {unit: populations(own) for unit, own in nuclei.items()}
    # Groups that never share an experiment (animals of two genotypes) can only be compared by one limit.
    together = comparable and len(held) > 1 and len({group for own in held.values() for group in own}) > 1 and all(len(own) == 1 for own in held.values())
    divided = [own for own in seen.values() if own.limit is not None]
    name: Source = "other_units"
    every = np.concatenate(list(nuclei.values()))
    if together:
        seen, divided = dict.fromkeys(seen, populations(every)), []
    elif not divided and comparable and len(nuclei) > 1:
        whole = populations(every)
        # Populations of the nuclei and not of the days: the middle nuclei of all experiments lie on one side of the limit.
        if whole.limit is not None and len({float(np.median(own)) > whole.limit for own in nuclei.values()}) == 1:
            divided, name = [whole], "all_units"
    found = {}
    for unit, own in seen.items():
        beside = [controls[unit]] if unit in controls else list(controls.values()) if comparable else []
        limit, source = _borrowed(own, divided, beside, comparable, name) if own.limit is None and divided else _alone(own, beside)
        # Where the brightness is counted from: the background, or without one the darkest nuclei.
        dark = float(np.quantile(every if together else nuclei[unit], DARKEST))
        found[unit] = _Found(list(held[unit]), nuclei[unit], limit, "all_units" if together and source == "own" else source,
                             min(dark, 0.0) if above_background else dark, own.limit is not None)
    return found, together


def _shown(name: str, own: _Found, shift: float, axis: BrightnessAxis, place: Callable[[float], float]) -> dict[str, Any]:
    """One experiment as the result writes it, with the slider at ``shift``."""
    limit = _written(own.zero + (own.limit - own.zero) * 2 ** shift, own.zero)
    return {"unit": name, "conditions": own.conditions, "nuclei": own.nuclei.size, "positive": int((own.nuclei > limit).sum()), "limit": limit, "found": own.limit,
            "zero": own.zero, "found_from": own.source, "divided": own.divided, "counts": np.histogram(own.nuclei, axis.edges)[0].tolist(), "limit_at": place(limit)}


def decide_positive(values: Mapping[str, Mapping[str, Sequence[float] | Values]], *, above_background: bool, comparable: bool = True,
                    control: str | None = None, shift: float = 0.0) -> PositiveDecision:
    """The limit of every experiment (1.0.0). ``values``: the brightness of its nuclei by experiment (or animal) and group.

    ``above_background`` and ``comparable``: ``BrightnessDecision.basis`` and ``.comparable`` (brightness.py); without the second
    a brightness of one experiment says nothing of another. ``control``: the group without the first antibody. No limit lies
    below its upper end, and its nuclei are not counted. ``shift``: what the slider says, 0 where it stands at first."""
    found, together = _found(values, above_background=above_background, comparable=comparable, control=control)
    if not found:
        raise ValueError("positive_nuclei_values_invalid")
    axis, place = _axis({unit: own.nuclei for unit, own in found.items()}, [own.limit for own in found.values()])  # it stays where it is while the slider moves
    return PositiveDecision(shift=shift, one_limit=together, units=[PositiveUnit(**_shown(unit, own, shift, axis, place)) for unit, own in found.items()], axis=axis)


def decide_positive_alike(values: Mapping[int, Mapping[str, Mapping[str, Sequence[float] | Values]]], *, above_background: bool,
                          control: str | None = None, shift: float = 0.0) -> PositiveDecisionAlike:
    """The limit of every experiment for each class of settings that its images were taken with (1.1.0).

    ``values``: the brightness by class (brightness.taken_alike), experiment and group. Every class is judged by the rule of 1.0.0
    as if there were no other: a brightness means the same in all of its images, and nothing in those of another class. With one
    class the limits are those of 1.0.0."""
    classes = {settings: _found(those, above_background=above_background, comparable=True, control=control) for settings, those in sorted(values.items())}
    found = {(settings, unit): own for settings, (units, _) in classes.items() for unit, own in units.items()}
    if not found:
        raise ValueError("positive_nuclei_values_invalid")
    axis, place = _axis({f"{settings} {unit}": own.nuclei for (settings, unit), own in found.items()}, [own.limit for own in found.values()])
    return PositiveDecisionAlike(shift=shift, one_limit=any(together for _, together in classes.values()), axis=axis,
                                 units=[PositiveUnitAlike(settings=settings, **_shown(unit, own, shift, axis, place)) for (settings, unit), own in found.items()])


def _written(value: float, zero: float) -> float:
    """A few digits: the same number in the figure, in the legend and in the calculation."""
    distance = abs(value - zero)
    return round(value, DIGITS - 1 - math.floor(math.log10(distance))) if distance > 0 else value


def _axis(nuclei: Mapping[str, Values], limits: Sequence[float]) -> tuple[BrightnessAxis, Callable[[float], float]]:
    """An axis that holds all nuclei and the limits that were found, linear around the background and logarithmic above, and the
    function that gives the place of a value on it."""
    scale = statistics.median(_scale(own) for own in nuclei.values())
    darkest, brightest = min(float(own.min()) for own in nuclei.values()), max(float(own.max()) for own in nuclei.values())
    low, high = math.asinh(min(darkest, *limits) / scale), math.asinh(max(brightest, *limits) / scale)
    if high <= low:
        low, high = low - .5, high + .5

    def place(value: float) -> float:
        return min(max((math.asinh(value / scale) - low) / (high - low), 0.0), 1.0) * BINS

    edges = [scale * math.sinh(low + (high - low) * index / BINS) for index in range(BINS + 1)]
    edges[0], edges[-1] = min(edges[0], darkest), max(edges[-1], brightest)  # no nucleus is lost by rounding
    powers = [sign * 10.0 ** power for sign in (-1, 1) for power in range(-6, 13)]
    shown = sorted(value for value in (0.0, *powers) if edges[0] <= value <= edges[-1] and (value == 0 or abs(value) >= scale / 3))
    return BrightnessAxis(edges=edges, ticks=[AxisTick(value=value, at=place(value)) for value in shown]), place


def is_positive(brightness: float, unit: str, decision: PositiveDecision) -> bool:
    """Whether a nucleus is positive, by the limits that are written in the decision."""
    return brightness > {own.unit: own.limit for own in decision.units}[unit]
