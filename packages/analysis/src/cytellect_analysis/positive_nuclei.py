"""Positive and negative nuclei by their brightness (positive-nuclei/1.0.0 and 1.1.0).

The limits are found from all nuclei, those of all groups together, by one rule for all experiments:

1. Where the nuclei of every experiment make two populations, its limit lies in the middle of the stretch between them that
   holds few nuclei. Two are believed only when the smaller one cannot be the end of the larger one: a broad tail (Ki67, c-Fos)
   or a few nuclei that happen to lie apart are no population of their own.
2. Where one of them does not divide by itself, and a brightness means the same in all experiments, the place of the limit is
   looked for once, in the nuclei of all of them. Each experiment only says how strongly it was stained: the factor by which its
   nuclei have to be multiplied to lie on those of the others (``_stained``). So the limit stands at the same place in all that
   do not divide by themselves, also where the populations overlap; the others keep their own.
   An experiment that does not show both populations itself (nearly all of its nuclei positive, or nearly none) looks the same
   however it was stained: it keeps this limit only where one half as high and one twice as high say the same.
3. Two limits are not believed: one more than tenfold above or below those of the other experiments, where a brightness means the
   same in all (it lies inside the dark nuclei of a run that holds no others), and one with at most a tenth of the nuclei below it
   (a few outlines on empty places below nuclei that are all negative look the same as a few negative nuclei).
4. A control without the first antibody gives a least limit. With it, nuclei that make one population can be called: those
   above the upper end of the control are positive.
5. Without all this nothing tells whether all nuclei of an experiment are positive or none, and no share is given
   (``measured`` is false). Its limit then stands where the slider starts; once the researcher has set the slider, also to
   0, the shares are those of the limit that the researcher chose.

The place between two populations hardly depends on how many nuclei each of them has, as Otsu's threshold does. One number
moves the limits of all experiments together: it multiplies every limit, counted from the background, so it means the same
whatever the staining or the exposure of a day was, and any limit can be reached.

1.1.0 (``find_limits_alike``) is the same rule for each class of images that were taken with the same settings: one limit for
images of another gain or laser fits none of them. Where one class of them cannot be judged, no share is given.

Values are those of the comparison (brightness.py). Every number that the screen draws and that a saved figure needs is in the
result; ``is_positive`` classifies by the limits that are written there and calculates none. Definitions, and the images that
the rule was tried on: docs/methods.md, "Positive nuclei 1.0.0".
"""
from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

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
# A stretch without any nucleus counts as far as it is empty, when the nuclei on both sides of it lie at least fourfold apart. The
# largest probability that the smaller population is the end of the larger one is then this.
EMPTY, EMPTY_CHANCE = math.log(4), 1e-3
# Two populations that overlap, in the nuclei of several experiments: their tops lie at least 2.5-fold apart, and between them
# the nuclei are clearly fewer than at the top of the smaller one, by more than chance (``CHANCE``).
APART, DEPTH = math.log(2.5), .8
# An experiment shows both populations when its nuclei are this much less dense at the limit than on both sides of it.
VISIBLE = .85
# Limits of experiments whose brightness means the same lie no further apart than this. Days differ in their staining by much less.
ORDER = 10
# With no more than this part of the nuclei below the limit, it is not known whether these are the negative ones.
FEW = .1
# The share of positive nuclei of an experiment is known when half and twice the limit change it by no more than this.
SAME = .05
# How strongly an experiment was stained beside the others: factors of up to three are tried, in steps of 4%, and those near 1 are
# preferred as if days differed by about 30%. At most so many nuclei of an experiment, evenly drawn, are used for it.
FACTORS, USUAL, ENOUGH, ROUNDS = math.log(3), .3, 1500, 12
# The largest probability that the smaller population is the end of the larger one, and how many nuclei can show two at all.
CHANCE, FEWEST = 1e-4, 10
# How many spreads above their middle the negative nuclei end: 99 in 100 of them lie below, if they spread as far to the bright
# side as to the dark one.
REACH = 2.326
# Of a control without the first antibody all nuclei are known to be negative: this part of them lies below the limit.
KNOWN = .95
# The scale turns from linear to logarithmic at the brightness of the darkest hundredth of the nuclei, and at least at this part
# of what lies between them and the brightest hundredth.
DARKEST, LINEAR = .01, .01
BINS = 60
# A limit is written, shown and used with this many digits, counted from where the brightness is zero.
DIGITS = 4

Values = np.ndarray


@dataclass(frozen=True)
class Populations:
    """What the values of some nuclei show. ``limit``: between two populations, None where there is one. ``middle`` and ``end`` are
    those of the lower population, or of the only one."""
    limit: float | None
    middle: float
    end: float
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
        empty = 0.0 if between else float(places[below] - places[below - 1])
        if apart := empty >= EMPTY:
            length = empty  # the smoothed density of few nuclei hides how far they really lie apart
        if above <= below:
            chance = _is_the_end(above, between, places[(places > grid[left]) & (places <= grid[start])] - grid[left], length)
        else:
            chance = _is_the_end(below, between, grid[right] - places[(places < grid[right]) & (places >= grid[end])], length, 1.0)
        if chance <= (EMPTY_CHANCE if apart else CHANCE):
            widest, cut = length, float(grid[(start + end) // 2])
    return cut


def _overlapping(places: Values) -> float | None:
    """The place between two populations that overlap: a dip in the density that is no chance. ``places`` in rising order."""
    grid, density = _density(places)
    tops = [i for i in range(1, density.size - 1) if density[i] > density[i - 1] and density[i] >= density[i + 1]]
    step = float(grid[1] - grid[0])
    counts = np.histogram(places, np.append(grid - step / 2, grid[-1] + step / 2))[0]
    least, cut = CHANCE, None
    for first, second in zip(tops, tops[1:], strict=False):
        lowest = first + int(np.argmin(density[first:second + 1]))
        left, right = int(np.argmax(density[:lowest])), lowest + int(np.argmax(density[lowest:]))
        smaller = float(min(density[left], density[right]))
        if grid[right] - grid[left] < APART or density[lowest] > DEPTH * smaller:
            continue

        def stretch(part: float, lowest: int = lowest, smaller: float = smaller) -> tuple[int, int]:
            edge, start, end = density[lowest] + part * (smaller - density[lowest]), lowest, lowest
            while density[start - 1] <= edge:
                start -= 1
            while density[end + 1] <= edge:
                end += 1
            return start, end
        start, end = stretch(.5)
        # How probable so few nuclei are where as many as at the smaller top would lie.
        chance = float(stats.poisson.cdf(int(counts[start:end + 1].sum()), smaller * (end - start + 1)))
        if chance <= least:
            start, end = stretch(FLAT)
            least, cut = chance, float(grid[(start + end) // 2])
    return cut


def _stained(nuclei: Sequence[Values], scale: float) -> Values:
    """How strongly every experiment was stained beside the others, as the logarithm of a factor. All experiments are described by the
    same two kinds of nuclei (normal curves on the scale of the density), each with a share of its own and a factor of its own, which
    are improved in turns. Only the factors are used: whether there are two kinds is seen in the nuclei, not in the curves."""
    held = [own if own.size <= ENOUGH else np.sort(own)[np.linspace(0, own.size - 1, ENOUGH).astype(int)] for own in nuclei]
    weights = [own.size / part.size for own, part in zip(nuclei, held, strict=True)]
    tried = np.arange(-round(FACTORS / .04), round(FACTORS / .04) + 1) * .04
    every = np.arcsinh(np.concatenate(nuclei) / scale)
    middle, spread = np.quantile(every, [.15, .85]), np.array([.4, .4])
    factors, shares = np.zeros(len(held)), [np.array([.5, .5]) for _ in held]
    for turn in range(ROUNDS):
        grid = tried if turn > 1 else np.zeros(1)  # first the two kinds, with the experiments as they are
        count, total, parts = np.zeros(2), np.zeros(2), []
        for index, own in enumerate(held):
            places = np.arcsinh(own * np.exp(-grid)[:, None] / scale)
            kinds = np.exp(-.5 * ((places[..., None] - middle) / spread) ** 2) / spread
            share = np.tile(shares[index], (grid.size, 1))
            for _ in range(6):
                each = kinds * share[:, None]
                share = (each / (each.sum(-1, keepdims=True) + 1e-300)).mean(1) * .98 + .01
            fit = np.log((kinds * share[:, None]).sum(-1) + 1e-12).sum(1) * weights[index] - grid ** 2 / (2 * USUAL ** 2)
            best = int(np.argmax(np.round(fit, 6)))
            factors[index], shares[index] = grid[best], share[best]
            each = kinds[best] * share[best]
            each /= each.sum(-1, keepdims=True) + 1e-300
            count, total = count + each.sum(0) * weights[index], total + (each * places[best][:, None]).sum(0) * weights[index]
            parts.append((places[best], each, weights[index]))
        factors -= np.median(factors)
        middle = total / np.maximum(count, 1e-9)
        spread = np.clip(np.sqrt(sum((each * (places[:, None] - middle) ** 2).sum(0) * weight for places, each, weight in parts) / np.maximum(count, 1e-9)), .12, 1.2)
        if middle[0] > middle[1]:
            middle, spread, shares = middle[::-1], spread[::-1], [own[::-1] for own in shares]
    return factors


def _shows_both(places: Values, cut: float) -> bool:
    """Whether the nuclei of one experiment lie on both sides of a place, and more densely there than at it."""
    grid, density = _density(places)
    at = int(np.clip(np.searchsorted(grid, cut), 1, grid.size - 1))
    return .05 < float((places > cut).mean()) < .95 and density[at] <= VISIBLE * min(density[:at].max(), density[at:].max())


def _far_from(limit: float, others: Sequence[float]) -> bool:
    """Whether a limit is of another order than those of the other experiments."""
    usual = statistics.median(others) if others else limit
    return limit != usual and (min(limit, usual) <= 0 or max(limit, usual) > ORDER * min(limit, usual))


def _is_certain(values: Values, limit: float) -> bool:
    """Whether the share of positive nuclei stays the same, if an experiment was stained half or twice as strongly as was thought."""
    shares = [float((values > limit * times).mean()) for times in (.5, 1, 2)]
    return max(shares) - min(shares) <= SAME


def _at_one_place(nuclei: Sequence[Values], above_background: bool) -> list[tuple[float, bool]] | None:
    """The limits of several experiments at the same place between the populations that all their nuclei make together, and whether
    each of them is known; None where they make none."""
    scale = statistics.median(_scale(own) for own in nuclei)
    # A factor needs a brightness that is counted from the background.
    factors = _stained(nuclei, scale) if above_background else np.zeros(len(nuclei))
    places = [np.arcsinh(own * math.exp(-factor) / scale) for own, factor in zip(nuclei, factors, strict=True)]
    every = np.sort(np.concatenate(places))
    if every.size < FEWEST:
        return None
    cut = _between(every)
    overlap = cut is None
    if cut is None and (cut := _overlapping(every)) is None:
        return None
    both = [_shows_both(own, cut) for own in places]
    # Populations of the nuclei and not of the days: more than half of the experiments show both.
    if 2 * sum(both) <= len(places) and (overlap or len({float(np.median(own)) > cut for own in places}) > 1):
        return None
    limits = [scale * math.sinh(cut) * math.exp(factor) for factor in factors]
    return [(limit, shown or _is_certain(own, limit)) for own, limit, shown in zip(nuclei, limits, both, strict=True)]


def _end(below: Values, middle: float) -> float:
    """How far a population reaches, from the nuclei below its middle alone: ``REACH`` spreads above it, on a scale that
    is logarithmic above the middle, because the spread of a brightness grows with it, and linear where the middle is about zero."""
    spread = 1.4826 * float(np.median(middle - below)) if below.size else 0.0
    turn = max(abs(middle), spread, 1e-9)
    place = math.asinh(middle / turn)
    step = REACH * 1.4826 * float(np.median(place - np.arcsinh(below / turn))) if below.size else 0.0
    return turn * math.sinh(place + step)


def populations(values: Sequence[float] | Values, above: float = -math.inf) -> Populations:
    """The two populations of the values, or the one that they make: also where they would divide at ``above`` or below it."""
    brightness = np.asarray(values, dtype=np.float64)
    if brightness.ndim != 1 or not brightness.size or not np.isfinite(brightness).all():
        raise ValueError("positive_nuclei_values_invalid")
    scale = _scale(brightness)
    cut = _between(np.sort(np.arcsinh(brightness / scale))) if brightness.size >= FEWEST else None
    limit = None if cut is None or scale * math.sinh(cut) <= above else scale * math.sinh(cut)
    negative = brightness if limit is None else brightness[brightness <= limit]
    scale = _scale(negative)
    grid, density = _density(np.arcsinh(negative / scale), MIDDLE)
    # The top of the density, among the values: the grid is no finer than it has to be.
    middle = float(np.clip(scale * math.sinh(float(grid[int(np.argmax(density))])), negative.min(), negative.max()))
    return Populations(limit, middle, _end(negative[negative <= middle], middle), float(brightness.max()))


def _end_of_control(values: Values) -> float:
    """How bright the nuclei without the first antibody are: as far as their dark side says, and at least 19 in 20 of them. The few
    brightest can be debris. A control that divides holds some positive nuclei, too: only those below its limit are counted, when they
    are most of them. Else the limit lies in the noise of negative nuclei."""
    found = populations(values)
    negative = values if found.limit is None else values[values <= found.limit]
    return max(found.end, float(np.quantile(negative if 2 * negative.size > values.size else values, KNOWN)))


@dataclass(frozen=True)
class Found:
    """The limits of all experiments as the rule finds them, and what is needed to move them: the slider changes nothing of it."""
    units: list[tuple[str, list[str], Values, float, float, Source, bool]]  # name, groups, nuclei, limit, zero, where from, divided
    measured: bool
    one_limit: bool
    axis: BrightnessAxis
    place: Callable[[float], float]
    settings: list[int] | None = None  # of 1.1.0: the class of settings of every unit


def find_limits(values: Mapping[str, Mapping[str, Sequence[float] | Values]], *, above_background: bool, comparable: bool = True,
                control: str | None = None) -> Found:
    """The limit of every experiment. ``values``: the brightness of its nuclei by experiment (or animal) and group.

    ``above_background`` and ``comparable``: ``BrightnessDecision.basis`` and ``.comparable`` (brightness.py); without the second
    a brightness of one experiment says nothing of another. ``control``: the group without the first antibody. No limit lies
    below its upper end, and its nuclei are not counted."""
    kept = {unit: {group: np.asarray(those, dtype=np.float64) for group, those in own.items() if len(those)} for unit, own in values.items()}
    controls = {unit: _end_of_control(own[control]) for unit, own in kept.items() if control is not None and control in own}
    held = {unit: there for unit, own in kept.items() if (there := {group: those for group, those in own.items() if group != control})}
    if not held:
        raise ValueError("positive_nuclei_values_invalid")
    nuclei = {unit: np.concatenate(list(own.values())) for unit, own in held.items()}
    # No limit lies at the background or below it: what is darker are outlines on dark places, and the slider, which multiplies the
    # distance from the background, would not reach the nuclei from there.
    least = 0.0 if above_background else -math.inf
    seen = {unit: populations(own, least) for unit, own in nuclei.items()}
    # Groups that never share an experiment (animals of two genotypes) can only be compared by one limit.
    together = comparable and len(held) > 1 and len({group for own in held.values() for group in own}) > 1 and all(len(own) == 1 for own in held.values())
    every = np.concatenate(list(nuclei.values()))
    if together:
        seen = dict.fromkeys(seen, populations(every, least))
    divided = [own for own in seen.values() if own.limit is not None]
    one_place = (dict(zip(nuclei, limits, strict=True)) if comparable and not together and len(nuclei) > 1 and len(divided) < len(nuclei)
                 and (limits := _at_one_place(list(nuclei.values()), above_background)) and min(limit for limit, _ in limits) > least else {})
    # An experiment that divides by itself has its own limit.
    own_place = {unit: (own.limit, True) if own.limit is not None else one_place.get(unit, (None, False)) for unit, own in seen.items()}
    known = {unit: limit for unit, (limit, sure) in own_place.items() if limit is not None and sure}
    beside = {unit: [controls[unit]] if unit in controls else list(controls.values()) if comparable else [] for unit in seen}
    if comparable:
        # A limit of another order than those of the others lies inside one kind of nuclei.
        known = {unit: limit for unit, limit in known.items() if beside[unit] or not _far_from(limit, [own for other, own in known.items() if other != unit])}
    # Where nearly all nuclei are positive, the few others can as well be outlines on empty places, and all nuclei negative.
    believed = {unit: limit for unit, limit in known.items() if beside[unit] or float(((every if together else nuclei[unit]) <= limit).mean()) > FEW}
    found: dict[str, tuple[float, Source]] = {}
    for unit, own in seen.items():
        end = max(beside[unit], default=-math.inf)
        if unit in believed:
            source: Source = "own" if own.limit is not None and not together else "all_units"
            found[unit] = (believed[unit], source) if believed[unit] >= end else (end, "control")
        elif beside[unit]:
            found[unit] = end, "control"
        else:
            # The slider starts at its own limit, though it is not believed, else at that of the others or at the upper end of the
            # only population.
            start = known.get(unit) or (statistics.median(known.values()) if known and comparable else own.limit or min(own.end, own.brightest))
            found[unit] = start, "undivided"
    # Where the brightness is counted from: the background, or without one the darkest nuclei.
    darkest = {unit: float(np.quantile(every if together else own, DARKEST)) for unit, own in nuclei.items()}
    axis, place = _axis(nuclei, [limit for limit, _ in found.values()])  # it stays where it is while the slider moves
    return Found([(unit, list(held[unit]), own, found[unit][0], min(darkest[unit], 0.0) if above_background else darkest[unit], found[unit][1],
                   seen[unit].limit is not None) for unit, own in nuclei.items()],
                 all(source != "undivided" for _, source in found.values()), together, axis, place)


def find_limits_alike(values: Mapping[int, Mapping[str, Mapping[str, Sequence[float] | Values]]], *, above_background: bool, control: str | None = None) -> Found:
    """The limit of every experiment for each class of settings that its images were taken with (1.1.0).

    ``values``: the brightness by class (brightness.taken_alike), experiment and group. Every class is judged by the rule of 1.0.0
    as if there were no other: a brightness means the same in all of its images, and nothing in those of another class. With one
    class the limits are those of 1.0.0."""
    classes = {settings: find_limits(those, above_background=above_background, control=control) for settings, those in sorted(values.items())
               if any(len(nuclei) for own in those.values() for group, nuclei in own.items() if group != control)}
    if not classes:
        raise ValueError("positive_nuclei_values_invalid")
    units, settings = [own for found in classes.values() for own in found.units], [name for name, found in classes.items() for _ in found.units]
    axis, place = _axis({str(index): own[2] for index, own in enumerate(units)}, [own[3] for own in units])
    return Found(units, all(found.measured for found in classes.values()), any(found.one_limit for found in classes.values()), axis, place, settings)


def place_limits(found: Found, shift: float | None = None) -> PositiveDecision:
    """``shift``: what the slider says, None as long as the researcher has not set it."""
    measured, units, moved = found.measured or shift is not None, [], shift or 0.0
    for unit, groups, own, limit, zero, source, divided in found.units:
        at = _written(zero + (limit - zero) * 2 ** moved, zero)
        units.append(dict(unit=unit, conditions=groups, nuclei=own.size, positive=int((own > at).sum()) if measured else None, limit=at, found=limit, zero=zero,
                                  found_from=source, divided=divided, counts=np.histogram(own, found.axis.edges)[0].tolist(), limit_at=found.place(at)))
    if found.settings is None:
        return PositiveDecision(shift=shift, measured=measured, one_limit=found.one_limit, units=[PositiveUnit(**own) for own in units], axis=found.axis)
    return PositiveDecisionAlike(shift=shift, measured=measured, one_limit=found.one_limit, axis=found.axis,
                                 units=[PositiveUnitAlike(**own, settings=settings) for own, settings in zip(units, found.settings, strict=True)])


def decide_positive(values: Mapping[str, Mapping[str, Sequence[float] | Values]], *, above_background: bool, comparable: bool = True,
                    control: str | None = None, shift: float | None = None) -> PositiveDecision:
    """``find_limits``, moved by the slider."""
    return place_limits(find_limits(values, above_background=above_background, comparable=comparable, control=control), shift)


def decide_positive_alike(values: Mapping[int, Mapping[str, Mapping[str, Sequence[float] | Values]]], *, above_background: bool,
                          control: str | None = None, shift: float | None = None) -> PositiveDecision:
    """``find_limits_alike``, moved by the slider."""
    return place_limits(find_limits_alike(values, above_background=above_background, control=control), shift)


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
