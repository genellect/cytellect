"""Groups compared over independent experiments or animals (region comparison 3.0.0): what is compared with what, and how.

All cells of one experiment (of one animal) make one value, and only these values are tested, so more cells or images
never raise n. ``compare_units`` decides everything in one place; the figure, n, the means, the differences and the
sentences are read from its answer.

1. Groups that were mostly taken differently are not compared and have no influence on each other. A difference is judged
   among its two groups and the others that were taken like them (``joined``).
2. The shape of the experiment, never a value, says whether these are compared within the experiments that hold several of
   them, or as independent (``shape``). Every group with two values or more takes part.
3. The number of these groups gives the test:

   groups      within the experiments   test
   2           no                       Welch t
   2           yes                      paired t
   3 or more   no                       one-way analysis of variance; contrasts with the residual of all groups
   3 or more   yes                      the same with the experiments as blocks (randomised block design)

4. A group has a P value from three experiments, or from two when this is asked for. Asking adds P values and changes none
   (apart from the adjustment for their number).
5. The means belong to the differences: groups compared within experiments stand as far apart as the comparison found, also
   where an experiment lacks a group. A group without a test stands where its experiments put it (``_figure``).

Definitions, and the simulations the defaults rest on: docs/methods.md, "Group comparison 3.0.0". The model is calculated
without a library of linear algebra: a saved result has to come out the same, to the last bit, on every processor.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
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
# Values, or changes, that differ by no more than this part of the values are the same: decimals such as 0.1 are rounded
# in the last of their 53 bits, and a mean and a difference round again.
ROUNDING = 2.0 ** -50
# Why two groups cannot be compared, or None where they can; the third argument: within the experiments that hold both.
Verdict = Callable[[str, str, bool], str | None]


@dataclass(frozen=True)
class Unit:
    """The value of one independent experiment or animal in one group."""
    group: str
    unit: str
    value: float
    # The experiment or animal, when it can hold other groups as well (cells of one culture divided, two sides of one mouse).
    block: str | None = None


@dataclass(frozen=True)
class Compared:
    """Groups that are compared with each other, the values that say something about their differences, and whether they
    are compared within the experiments."""
    groups: tuple[str, ...]
    units: tuple[Unit, ...]
    within: bool

    def of(self, group: str) -> list[Unit]:
        return [unit for unit in self.units if unit.group == group]


@dataclass
class Shown:
    """A group in the figure: its mean, and the values that this mean and n are made of."""
    mean: float
    units: list[Unit]
    # The mean is not that of these values but as if every experiment held every group.
    adjusted: bool = False


def unit_value(rows: Sequence[Mapping[str, Any]]) -> float | None:
    """The sum over all observations divided by what they are counted over: the mean of all cells, and for a proportion or
    a density all positive cells over all cells, or all cells over the whole area. None when there is nothing to divide by."""
    whole = math.fsum(row["whole"] for row in rows)
    return math.fsum(row["part"] for row in rows) / whole if whole > 0 else None


def mean(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values)


def _mean_of(units: Iterable[Unit]) -> float:
    return mean([unit.value for unit in units])


# ---- What is compared with what ----

def _shared(units: Iterable[Unit], groups: Iterable[str]) -> list[Unit]:
    """The values of these groups whose experiment holds another one of them."""
    groups = set(groups)
    chosen = [unit for unit in units if unit.group in groups and unit.block is not None]
    held: dict[str | None, set[str]] = defaultdict(set)
    for unit in chosen:
        held[unit.block].add(unit.group)
    return [unit for unit in chosen if len(held[unit.block]) > 1]


def _linked(units: Iterable[Unit], first: str) -> set[str]:
    """The groups that shared experiments join with this one, also through a third group."""
    held: dict[str | None, set[str]] = defaultdict(set)
    for unit in units:
        held[unit.block].add(unit.group)
    linked, more = {first}, True
    while more:
        more = False
        for own in held.values():
            if own & linked and not own <= linked:
                linked |= own
                more = True
    return linked


def shape(units: Sequence[Unit], groups: Sequence[str]) -> Compared | None:
    """How these groups are compared: within the experiments, or as independent. None where fewer than two of them have two
    values.

    A value whose experiment holds none of the other groups says nothing within experiments. The groups are compared within
    them where this sets aside at most one value in five and no group loses its P value by it. The groups with three values
    decide this; where fewer than two groups have as many, those with two. So the number from which a P value is asked for
    has no part in it. A group with two values that shares fewer than two experiments with the others is then left out."""
    counts = Counter(unit.group for unit in units)
    several = [group for group in groups if counts[group] > 1]
    if len(several) < 2:
        return None
    own = [unit for unit in units if unit.group in several]
    enough = 3 if sum(counts[group] > 2 for group in several) > 1 else 2
    deciding = [group for group in several if counts[group] >= enough]
    chosen = [unit for unit in own if unit.group in deciding]
    used = _shared(chosen, deciding)
    kept = Counter(unit.group for unit in used)
    if (5 * (len(chosen) - len(used)) > len(chosen) or any(kept[group] < enough for group in deciding)
            or not _linked(used, deciding[0]).issuperset(deciding)):
        return Compared(tuple(several), tuple(own), False)
    members: list[str] = []
    while members != several:
        members = several
        used = _shared(own, members)
        kept, near = Counter(unit.group for unit in used), _linked(used, deciding[0])
        several = [group for group in members if kept[group] > 1 and group in near]
    return Compared(tuple(members), tuple(used), True)


class _Choice:
    """Which groups are compared together: those that were taken alike, every one with every other."""

    def __init__(self, units: Sequence[Unit], groups: Sequence[str], verdict: Verdict):
        self.units, self.groups, self.verdict = units, groups, verdict
        self.counts = Counter(unit.group for unit in units)
        self.several = [group for group in groups if self.counts[group] > 1]
        # The pairs that were not compared because of how they were taken, with the reason.
        self.refused: dict[frozenset[str], str] = {}
        self._shapes: dict[frozenset[str], Compared | None] = {}
        self._unlike: dict[bool, dict[str, dict[str, str]]] = {}

    def shaped(self, names: Iterable[str]) -> Compared | None:
        key = frozenset(names)
        if key not in self._shapes:
            self._shapes[key] = shape(self.units, [group for group in self.groups if group in key])
        return self._shapes[key]

    def unlike(self, within: bool) -> dict[str, dict[str, str]]:
        """For every group those that were mostly taken differently, with the reason."""
        if within not in self._unlike:
            found: dict[str, dict[str, str]] = {group: {} for group in self.groups}
            for a, b in combinations([group for group in self.groups if self.counts[group]], 2):
                if (why := self.verdict(a, b, within)) is not None:
                    found[a][b] = found[b][a] = why
            self._unlike[within] = found
        return self._unlike[within]

    def refuses(self, names: Sequence[str], within: bool) -> bool:
        """Whether two of these groups were mostly taken differently; the pairs are noted."""
        unlike = self.unlike(within)
        found = {frozenset((a, b)): unlike[a][b] for a, b in combinations(names, 2) if b in unlike[a]}
        self.refused.update(found)
        return bool(found)

    def beside(self, a: str, b: str) -> str | None:
        """Why two groups that no test compares could not be compared, or None: judged as they would be if they were alone."""
        alone = self.shaped((a, b))
        self.refuses((a, b), alone.within if alone is not None else bool(_shared(self.units, (a, b))))
        return self.refused.get(frozenset((a, b)))

    def joined(self, core: Sequence[str]) -> Compared | None:
        """The comparison that holds these groups and all others that were taken like them; of two others that were taken
        differently from each other neither takes part. None where these have too few values or were mostly taken
        differently themselves. The answer is the same when only the groups that take part are asked for."""
        others = [group for group in self.several if group not in core]
        while True:
            found = self.shaped([*core, *others])
            if found is None:
                return None
            # A group without a place in this comparison stays: without the ones left out here it can have one.
            unlike, placed = self.unlike(found.within), [group for group in others if group in found.groups]
            close = [group for group in placed if unlike[group].keys().isdisjoint(core)]
            close = [group for group in close if unlike[group].keys().isdisjoint(close)]
            if close == placed:
                break
            others = [group for group in others if group not in placed or group in close]
        # Groups for which the others leave no place are compared alone, if this is done in the same way.
        for own in (found, self.shaped(core)):
            if own is not None and own.within == found.within and set(own.groups).issuperset(core) and not self.refuses(core, own.within):
                return own
        return None


# ---- The arithmetic of one comparison ----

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


def _additive(rows: Sequence[tuple[int, Any, float]], count: int):
    """Least squares for value = row + column, where shared columns join all ``count`` rows: Cholesky's factor of the
    equations of the rows, what stands on their right, the rows (the first is held at zero), and the columns."""
    members: dict[Any, list[tuple[int, float]]] = defaultdict(list)
    for row, column, value in rows:
        members[column].append((row, value))
    sizes, places = Counter(row for row, *_ in rows), range(count)
    totals = [math.fsum(value for own, _, value in rows if own == row) for row in places]
    # What each column holds of every row, its sum and its size.
    held = [([sum(row == own for row, _ in part) for own in places], math.fsum(value for _, value in part), len(part)) for part in members.values()]
    matrix = [[(sizes[a] if a == b else 0) - math.fsum(own[a] * own[b] / size for own, _, size in held) for b in places] for a in places]
    right = [totals[a] - math.fsum(own[a] * total / size for own, total, size in held) for a in places]
    # Only differences between rows are defined: the first one is held at zero.
    lower = _factor([row[1:] for row in matrix[1:]])
    effects = [0.0, *_solve(lower, right[1:])]
    return lower, right, effects, {column: (total - _product(own, effects)) / size for column, (own, total, size) in zip(members, held, strict=True)}


class AdditiveModel:
    """Least squares for value = group, or value = group + experiment. With experiments as blocks the differences are those
    within the experiments; one that lacks a group still counts for the groups that it holds."""

    def __init__(self, units: Sequence[Unit], groups: Sequence[str], *, blocks: bool):
        self.groups, count = list(groups), range(len(groups))
        centre = mean([unit.value for unit in units])
        place = {group: index for index, group in enumerate(groups)}
        rows = [(place[unit.group], unit.block, unit.value - centre) for unit in units]
        self._sizes = Counter(group for group, *_ in rows)
        self._lower: list[list[float]] = []
        if blocks:
            self._lower, self._right, self._effects, shifts = _additive(rows, len(groups))
            residuals = [value - self._effects[group] - shifts[block] for group, block, value in rows]
            level = mean(list(shifts.values()))
            self.freedom = len(rows) - len(groups) - len(shifts) + 1
        else:
            totals = [math.fsum(value for own, _, value in rows if own == group) for group in count]
            self._effects = [totals[group] / self._sizes[group] for group in count]
            residuals = [value - self._effects[group] for group, _, value in rows]
            level = 0.0
            self.freedom = len(rows) - len(groups)
        # The mean of each group as it would be if every experiment held all of them: the plain mean where they do.
        self.means = {group: centre + level + effect for group, effect in zip(groups, self._effects, strict=True)}
        squares, largest = math.fsum(value * value for value in residuals), max(abs(value) for *_, value in rows)
        # Whether the values leave nothing to test against: all that is left of them is rounding.
        rounding = max(2.0 ** -52 * len(rows) * largest, ROUNDING * max(abs(unit.value) for unit in units))
        self.flat = self.freedom < 1 or squares <= rounding ** 2 * len(rows)
        self.square = squares / max(1, self.freedom)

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
                "statistic": statistic, "degrees_of_freedom": float(self.freedom),
                "p_value": float(2 * stats.t.sf(abs(statistic), self.freedom)), "alternative": "two-sided", "confidence_level": .95}

    def together(self, groups: Sequence[str]) -> float:
        """The F statistic of no difference between these groups, over the residual of all."""
        own = [self.groups.index(group) for group in groups]
        if not self._lower:
            grand = math.fsum(self._sizes[group] * self._effects[group] for group in own) / sum(self._sizes[group] for group in own)
            between = math.fsum(self._sizes[group] * (self._effects[group] - grand) ** 2 for group in own)
        elif len(own) == len(self.groups):
            between = _product(self._effects, self._right)
        else:
            first, *others = own
            weights = [[float((index == group) - (index == first)) for index in range(1, len(self.groups))] for group in others]
            columns = [_solve(self._lower, row) for row in weights]
            apart = [self._effects[group] - self._effects[first] for group in others]
            between = _product(apart, _solve(_factor([[_product(row, column) for column in columns] for row in weights]), apart))
        return max(0.0, between) / (len(own) - 1) / self.square


def _both(own: Compared, a: str, b: str) -> tuple[list[Unit], list[Unit]]:
    """The values of two groups: within experiments, those of every experiment that holds both, in one order."""
    first, second = own.of(a), own.of(b)
    if not own.within:
        return first, second
    of, other = ({str(unit.block): unit for unit in values} for values in (first, second))
    shared = sorted(of.keys() & other.keys())
    return [of[block] for block in shared], [other[block] for block in shared]


def _pair(first: Sequence[Unit], second: Sequence[Unit], test: str) -> dict[str, Any] | None:
    """The test of two groups alone, or None where there is no spread to test against."""
    a, b = ([unit.value for unit in own] for own in (first, second))
    if test in ("welch-t", "paired-t"):
        spread = [[x - y for x, y in zip(a, b, strict=True)]] if test == "paired-t" else [a, b]
        if all(max(own) - min(own) <= ROUNDING * max(map(abs, [*a, *b])) for own in spread):
            return None
    try:
        return compare_common_units(a, b, test)
    except ValueError as error:
        if str(error) not in NO_SPREAD:
            raise
        return None


def _welch_anova(groups: Sequence[Sequence[float]]) -> dict[str, Any] | None:
    """Welch's analysis of variance (1951): all groups together, each with a spread of its own. None where one has none.
    Calculated here because the last digits of SciPy's depend on the processor."""
    centre, count = mean([value for own in groups for value in own]), len(groups)
    if any(max(own) - min(own) <= ROUNDING * max(map(abs, own)) for own in groups):
        return None
    middles = [mean([value - centre for value in own]) for own in groups]
    weights = [len(own) * (len(own) - 1) / math.fsum((value - centre - middle) ** 2 for value in own) for own, middle in zip(groups, middles, strict=True)]
    whole = math.fsum(weights)
    grand = _product(weights, middles) / whole
    rest = math.fsum((1 - weight / whole) ** 2 / (len(own) - 1) for own, weight in zip(groups, weights, strict=True))
    statistic = math.fsum(weight * (middle - grand) ** 2 for weight, middle in zip(weights, middles, strict=True)) / (count - 1) / (1 + 2 * (count - 2) / (count ** 2 - 1) * rest)
    freedom = (count ** 2 - 1) / (3 * rest)
    return {"method": "Welch ANOVA", "statistic": statistic, "p_value": float(stats.f.sf(statistic, count - 1, freedom)), "group_sizes": [len(own) for own in groups],
            "correction_family": None, "multiplicity": "one test over all groups; separate from the chosen contrasts",
            "method_settings": _settings(selection="chosen by the researcher", p_value_method="Welch F approximation", alternative="omnibus", equal_variance=False,
                                         degrees_of_freedom_numerator=count - 1, degrees_of_freedom_denominator=freedom)}


# ---- Where the groups stand in the figure ----

@dataclass
class _Body:
    """Groups that stand as far apart as a comparison found them, and the values that it used."""
    means: dict[str, float]
    units: dict[str, list[Unit]]
    within: bool
    # Where comparisons contradict each other the higher ones give way: 0 for a wanted difference of groups with three values
    # or more, 1 for one with two, 2 for all groups of a model or a test together, 3 for a difference in one experiment.
    turn: int = 0


def _same(a: float, b: float, largest: float) -> bool:
    return abs(a - b) <= 1e-12 * largest


def _apart(parts: Sequence[_Body], known: Mapping[str, tuple[str, float]]) -> dict[str, tuple[str, float]]:
    """How far groups stand apart by these comparisons (least squares, where they contradict each other): for every group the
    name of the set that they join, and its place in this. Groups that are ``known`` to stand together keep their distances."""
    places = {group: known.get(group, (group, 0.0)) for part in parts for group in part.means} | dict(known)
    marks = [Unit(places[group][0], f"{index} {group}", value - places[group][1], str(index)) for index, part in enumerate(parts) for group, value in part.means.items()]
    found: dict[str, float] = {}
    sets: dict[str, str] = {}
    for name in dict.fromkeys(mark.group for mark in marks):
        if name not in sets:
            near = list(dict.fromkeys(mark.group for mark in marks if mark.group in _linked(marks, name)))
            own = [mark for mark in marks if mark.group in near]
            centre = _mean_of(own)
            effects = _additive([(near.index(mark.group), mark.block, mark.value - centre) for mark in own], len(near))[2]
            sets.update(dict.fromkeys(near, name))
            found.update(zip(near, effects, strict=True))
    return {group: (sets.get(name, name), place + found.get(name, 0.0)) for group, (name, place) in places.items()}


def _merged(parts: Sequence[_Body], of: Mapping[str, list[Unit]], largest: float) -> _Body:
    """Comparisons that share groups as one, every difference as it was found. Where they used different experiments, the
    groups with the most of them keep their plain mean."""
    if len(parts) == 1:
        return parts[0]
    found = [(group, value) for part in parts for group, value in part.means.items()]
    used: dict[str, set[Unit]] = defaultdict(set)
    for part in parts:
        for group, values in part.units.items():
            used[group].update(values)
    means = dict(reversed(found))
    own = {group: [unit for unit in of[group] if unit in used[group]] for group in means}
    if not all(_same(value, means[group], largest) for group, value in found):
        places: dict[str, tuple[str, float]] = {}
        for turn in sorted({part.turn for part in parts}):
            places = _apart([part for part in parts if part.turn == turn], places)
        most = max(map(len, own.values()))
        level = mean([_mean_of(own[group]) - places[group][1] for group in means if len(own[group]) == most])
        means = {group: level + places[group][1] for group in means}
    return _Body(means, own, any(part.within for part in parts))


def _bodies(parts: Sequence[_Body], of: Mapping[str, list[Unit]], largest: float) -> list[_Body]:
    bodies, rest = [], list(parts)
    while rest:
        own, names = [rest.pop(0)], set[str]()
        while names != (names := set().union(*(part.means for part in own))):
            own += [part for part in rest if not names.isdisjoint(part.means)]
            rest = [part for part in rest if names.isdisjoint(part.means)]
        bodies.append(_merged(own, of, largest))
    return bodies


def _settled(body: _Body, placed: Sequence[_Body], of: Mapping[str, list[Unit]], largest: float) -> _Body | None:
    """A body where the experiments put it that it shares with those that have their place: at the mean of its differences
    from the level of each. None where it shares none. A group without a comparison then stands for the values in them."""
    levels: dict[str | None, list[float]] = defaultdict(list)
    for other in placed:
        for group, middle in other.means.items():
            for unit in of[group]:
                levels[unit.block].append(unit.value - middle)
    there = {group: [unit for unit in (of if body.within else body.units)[group] if unit.block is not None and unit.block in levels] for group in body.means}
    apart = [unit.value - body.means[group] - mean(levels[unit.block]) for group, own in there.items() for unit in own]
    if not apart:
        return None
    shift = 0.0 if _same(mean(apart), 0.0, largest) else mean(apart)
    return _Body({group: middle + shift for group, middle in body.means.items()}, body.units if body.within else there, True)


def _figure(units: Sequence[Unit], groups: Sequence[str], parts: Sequence[_Body], reference: str | None, within: bool) -> tuple[dict[str, Shown], set[str]]:
    """The mean of every group with the values that it is made of, and the groups that experiments join in the figure.

    ``parts``: what the comparisons found. Another group keeps the plain mean of all its values; but in a figure within
    experiments it stands where the experiments that it shares with the others put it (``_settled``). ``within``: whether
    the figure is one without any comparison."""
    of, largest = {group: [unit for unit in units if unit.group == group] for group in groups}, max(abs(unit.value) for unit in units)
    bodies = sorted(_bodies(parts, of, largest), key=lambda body: (reference not in body.means, -len(body.means)))
    compared = {group for body in bodies for group in body.means}
    alone = {group: _Body({group: _mean_of(of[group])}, {group: of[group]}, False) for group in groups if group not in compared and of[group]}
    if not bodies and within:
        shared = _shared(units, groups)
        sizes = Counter(unit.group for unit in shared)
        first = reference if reference is not None and sizes[reference] else max(groups, key=lambda group: sizes[group])
        own = [unit for unit in shared if unit.group == first]
        bodies = [_Body({first: _mean_of(own)}, {first: own}, True)]
        del alone[first]
    done, placed = [body for body in bodies if not body.within], [body for body in bodies if body.within][:1]
    waiting = [body for body in bodies if body.within][1:] + (list(alone.values()) if bodies and bodies[0].within else [])
    done += [] if bodies and bodies[0].within else list(alone.values())
    while waiting:
        near = [(body, _settled(body, placed, of, largest)) for body in waiting]
        placed += [own for _, own in near if own is not None]
        waiting = [body for body, own in near if own is None]
        if len(waiting) == len(near):
            break
    shown = {group: Shown(middle, body.units[group], not _same(middle, _mean_of(body.units[group]), largest))
             for body in [*done, *placed, *waiting] for group, middle in body.means.items()}
    return {group: shown[group] for group in groups if group in shown}, {group for body in [*placed, *waiting] if body.within for group in body.means}


class _Tests:
    """The tests of one request, what they found, and why others gave nothing."""

    def __init__(self, choice: _Choice, method: str, least: int):
        self.choice, self.method, self.least = choice, method, least
        self.rows: list[dict[str, Any]] = []
        self.states: dict[tuple[str, str], str] = {}
        self.whole: dict[str, Any] | None = None
        self.whole_test: str | None = None
        self.whole_state: str | None = None
        # What the comparisons found about the places of the groups, with or without a P value.
        self.parts: list[_Body] = []
        # The values behind the P values of every group, and how many more experiments a pair needs that has none.
        self.tested: dict[str, set[Unit]] = defaultdict(set)
        self.needed: dict[tuple[str, str], int] = {}
        self.from_two = False
        self._models: dict[Compared, AdditiveModel] = {}

    def _model(self, own: Compared) -> AdditiveModel:
        if own not in self._models:
            self._models[own] = AdditiveModel(own.units, own.groups, blocks=own.within)
            self.parts.append(_Body(dict(self._models[own].means), {group: own.of(group) for group in own.groups}, own.within, 2))
        return self._models[own]

    def _place(self, own: Compared, a: str, b: str, first: Sequence[Unit], second: Sequence[Unit], means: Mapping[str, float]) -> None:
        """Keeps how far apart a wanted difference was found."""
        self.parts.append(_Body({a: means[a], b: means[b]}, {a: list(first), b: list(second)}, own.within, {1: 3, 2: 1}.get(min(len(first), len(second)), 0)))

    def _enough(self, size: int, found: bool) -> str | None:
        """Why a test of groups with ``size`` values has no P value, or None; ``found``: whether it has one from two."""
        if size < self.least:
            self.from_two = self.from_two or found
            return "units_needed"
        return None if found else "no_variation"

    def difference(self, a: str, b: str) -> None:
        """The wanted difference a − b: its test, or why it has none."""
        both = self.choice.counts[a] and self.choice.counts[b]
        own = self.choice.joined((a, b)) if both else None
        if own is None:
            self.states[a, b] = (self.choice.beside(a, b) if both else None) or "units_needed"
            self.needed[a, b] = max(1, self.least - len(_shared(self.choice.units, (a, b))) // 2)
            return
        if self.method == "automatic" and len(own.groups) > 2:
            model, first, second = self._model(own), own.of(a), own.of(b)
            self._place(own, a, b, first, second, model.means)
            test = "block-anova-t" if own.within else "anova-t"
            row = None if model.flat else {
                **model.contrast(a, b), "n_a": len(first), "n_b": len(second),
                "method": ("randomised-block" if own.within else "one-way") + " ANOVA, contrast with the common residual",
                "method_settings": _settings(p_value_method="Student t reference distribution", residual="common to all groups", residual_groups=list(own.groups),
                                             blocks="experiments" if own.within else None)}
        else:
            first, second = _both(own, a, b)
            test = ({"rank": ("mann-whitney-u", "wilcoxon")}.get(self.method) or ("welch-t", "paired-t"))[own.within]
            if first and second:
                self._place(own, a, b, first, second, {a: _mean_of(first), b: _mean_of(second)})
            row = _pair(first, second, test) if min(len(first), len(second)) > 1 else None
            if row is not None:
                row["method_settings"].update(selection=_settings()["selection"] if self.method == "automatic" else "chosen by the researcher")
        size = min(len(first), len(second))
        why = self._enough(size, row is not None)
        if row is None or why is not None:
            self.states[a, b], self.needed[a, b] = why or "no_variation", max(0, self.least - size)
            return
        self.rows.append({"group_a": a, "group_b": b, **row, "test": test, "n_unit": "independent experiments or animals"})
        self.tested[a].update(first)
        self.tested[b].update(second)

    def together(self) -> None:
        """One test of all groups with three values or more; where fewer than three groups have as many, of those with two."""
        choice = self.choice
        core = [group for group in choice.groups if choice.counts[group] >= UNITS_FOR_P]
        core = core if len(core) > 2 else choice.several
        own = choice.joined(core) if len(core) > 2 else None
        if own is None:
            self.whole_state = next((choice.refused[pair] for pair in map(frozenset, combinations(core, 2)) if len(core) > 2 and pair in choice.refused), "units_needed")
            return
        test = {"rank": ("kruskal-wallis", "friedman"), "separate-variance": ("welch-anova", None)}.get(self.method, ("anova", "block-anova"))[own.within]
        values = {group: own.of(group) for group in core}
        if test == "friedman":
            full = set.intersection(*({unit.block for unit in of} for of in values.values()))
            values = {group: sorted((unit for unit in of if unit.block in full), key=lambda unit: str(unit.block)) for group, of in values.items()}
        size, numbers = min(map(len, values.values())), [[unit.value for unit in of] for of in values.values()]
        found: dict[str, Any] | None = None
        if test in ("anova", "block-anova"):
            model = self._model(own)
            if not model.flat:
                statistic = model.together(core)
                found = {"method": "randomised-block ANOVA" if own.within else "one-way ANOVA", "statistic": statistic,
                         "p_value": float(stats.f.sf(statistic, len(core) - 1, model.freedom)), "group_sizes": [len(of) for of in numbers],
                         "correction_family": None, "multiplicity": "one test over all groups; separate from the chosen contrasts",
                         "method_settings": _settings(p_value_method="F distribution", alternative="omnibus", degrees_of_freedom_numerator=len(core) - 1,
                                                      degrees_of_freedom_denominator=model.freedom, blocks="experiments" if own.within else None,
                                                      residual="common to all groups", residual_groups=list(own.groups))}
        elif test is None:
            # Tests with a spread of its own for every group have none of all groups within experiments; the figure needs the means.
            if not self.parts:
                self._model(own)
            return
        elif size > 1:
            try:
                found = _welch_anova(numbers) if test == "welch-anova" else friedman_common_blocks(numbers) if test == "friedman" else omnibus_common_units(numbers, test)
            except ValueError as error:
                if str(error) not in NO_SPREAD:
                    raise
        if test not in ("anova", "block-anova") and size:
            self.parts.append(_Body({group: _mean_of(of) for group, of in values.items()}, values, own.within, 2))
        self.whole_state = self._enough(size, found is not None)
        if self.whole_state is None and found is not None:
            self.whole, self.whole_test = {**found, "conditions": core}, test
            for group in core:
                self.tested[group].update(values[group])


def compare_units(units: Sequence[Unit], groups: Sequence[str], *, contrasts: Sequence[Sequence[str]] = (), method: str = "automatic",
                  least: int = UNITS_FOR_P, verdict: Verdict = lambda a, b, within: None) -> dict[str, Any]:
    """What these values say about the groups: the tests, or why there are none, and what the figure shows.

    ``contrasts``: the pairs [a, b] whose difference a − b is wanted. ``least``: the smallest number of experiments or
    animals that a group with a P value has. ``verdict``: which groups were mostly taken differently.

    ``comparisons`` and ``omnibus`` of the answer are the P values. A wanted difference without one is in ``withheld`` when
    its groups were mostly taken differently, in ``untested`` when they share too few experiments or their values are all
    the same; ``left_out`` are the groups with too few values. ``shown`` holds every group's mean with the values that it
    and n are made of, ``joined`` the groups that experiments join, ``tested`` the values behind the P values, ``refused``
    the pairs that were not compared because of how they were taken, ``from_two`` whether two values would give more. All of
    it is in the order of the groups and the units."""
    groups, wanted = list(groups), [(a, b) for a, b in contrasts]
    keys = Counter((unit.group, unit.block if unit.block is not None else unit.unit) for unit in units)
    if max(keys.values(), default=1) > 1 or any(unit.group not in groups or not math.isfinite(unit.value) for unit in units):
        raise ValueError("comparison_units_invalid")
    choice = _Choice(units, groups, verdict)
    tests, counts, present = _Tests(choice, method, least), choice.counts, [group for group in groups if choice.counts[group]]
    for a, b in wanted:
        tests.difference(a, b)
    if len(present) > 2:
        tests.together()
    apply_holm(tests.rows, FAMILY)
    compared_with, alone = {b for _, b in wanted}, choice.shaped(present)
    shown, joined = _figure(units, groups, tests.parts, next(iter(compared_with)) if len(compared_with) == 1 else None,
                            alone.within if alone is not None else bool(_shared(units, present)))
    for row in tests.rows:
        row.update(mean_a=shown[row["group_a"]].mean, mean_b=shown[row["group_b"]].mean)
    reasons = [*tests.states.values(), *([tests.whole_state] if tests.whole_state is not None else [])]
    reason = None if tests.tested else "one_group" if len(present) < 2 else next(
        (code for code in ("units_needed", *(own for own in reasons if own != "no_variation"), "no_variation") if code in reasons), "none_chosen")
    tested = {group: [unit for unit in units if unit in tests.tested[group]] for group in groups if group in tests.tested}
    used = {unit for own in (tested.values() if tested else [group.units for group in shown.values()]) for unit in own}
    return {
        "kind": "paired" if joined else "independent", "test": tests.rows[0]["test"] if tests.rows else "none", "omnibus_test": tests.whole_test,
        "comparisons": tests.rows, "omnibus": tests.whole, "omnibus_state": tests.whole_state, "reason": reason, "from_two": tests.from_two,
        "withheld": [{"group_a": a, "group_b": b, "reason": why} for (a, b), why in tests.states.items() if why not in ("units_needed", "no_variation")],
        "untested": [{"group_a": a, "group_b": b, "reason": why, **({"needed": more} if (more := tests.needed.get((a, b))) else {})}
                     for (a, b), why in tests.states.items() if why == "no_variation" or why == "units_needed" and min(counts[a], counts[b]) >= least],
        "left_out": [{"condition": group, "units": counts[group], "needed": least - counts[group]} for group in groups if counts[group] < least],
        "groups": list(tested), "units": [unit for unit in units if unit in used], "shown": shown, "joined": [group for group in groups if group in joined],
        "tested": tested, "refused": [(a, b, choice.refused[pair]) for a, b in combinations(groups, 2) if (pair := frozenset((a, b))) in choice.refused]}
