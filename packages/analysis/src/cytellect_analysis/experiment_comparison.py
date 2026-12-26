"""Groups compared over independent experiments or animals (region comparison 3.0.0): what is compared with what, and how.

All cells of one experiment (of one animal) make one value, and only these values are tested, so more cells or images
never raise n. ``compare_units`` makes one record of every comparison (``Compared``): between which groups, over which values,
within the experiments or as independent, or why not at all. The tests, n, the means, the figure, the differences and what is
said about the images are read from it.

1. Where nothing that matters differs among all images of two groups, the shape of the experiment, never a value, says whether
   they are compared within the experiments or as independent. Their own values decide it: other groups can only join them.
2. Where something differs, a comparison stays within the experiments that hold all of its groups. Only where these are too
   few are the groups compared as independent. Groups that were mostly taken differently are not compared (``_Choice``).
3. The spread is that of all groups that were taken exactly like those compared: within experiments also of sets of groups that
   share no experiment with them (two cell lines, each with its own runs); as independent only of groups that are independent
   of each other, and two that are compared within experiments are not. Their number gives the test:

   groups      within the experiments   test
   2           no                       Welch t
   2           yes                      paired t
   3 or more   no                       one-way analysis of variance; contrasts with the residual of all groups
   3 or more   yes                      the same with the experiments as blocks (randomised block design)

4. A group has a P value from three experiments, or from two when this is asked for. Asking adds P values and changes none
   (apart from the adjustment for their number).
5. The figure shows the plain mean of the values that count (``Shown``); a difference is that of the values it compares
   (``Change``), which can be others where some experiments lack a group.

Definitions, and the simulations the defaults rest on: docs/methods.md, "Group comparison 3.0.0". The model is calculated
without a library of linear algebra: a saved result has to come out the same, to the last bit, on every processor.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import combinations
from typing import Any

import scipy
from scipy import stats

from .common_unit_inference import compare_common_units, friedman_common_blocks, omnibus_common_units
from .experiment_comparison_images import STORAGE, Taken, differences
from .unit_inference import apply_holm

VERSION = "1.0.0"
AGGREGATION = "unit-mean-of-observations-v1"
FAMILY = "chosen-contrasts"
# A p value needs three independent experiments or animals in a group; the researcher can ask for it from two.
UNITS_FOR_P = 3
# What the tests say when there is nothing to test against: the values, or the differences, are all the same.
NO_SPREAD = frozenset({"comparison_not_estimable", "common_statistics_constant_units", "common_statistics_not_estimable",
                       "common_statistics_insufficient_nonzero_pairs"})
# Why a difference has no p value although its groups were not mostly taken differently.
TOO_FEW, NO_VARIATION = "units_needed", "no_variation"
# Why nothing is said of all groups together where some are compared within experiments and others are not: nobody asked.
IN_PARTS = "in_parts"
# Values, or changes, that differ by no more than this part of the values are the same: decimals such as 0.1 are rounded
# in the last of their 53 bits, and a mean and a difference round again.
ROUNDING = 2.0 ** -50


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
    """How some groups are compared with each other: the one record that everything else reads."""
    # Two groups, or more for the test of all together, in the order of the request.
    groups: tuple[str, ...]
    # The values that the comparison rests on, those of the other groups in ``spread`` with them.
    units: tuple[Unit, ...]
    # Within the experiments that hold these groups, or as independent.
    within: bool
    # The groups, with all others that were taken exactly like them (``_Choice.tested``): together they say how much values spread.
    spread: tuple[str, ...]
    # Why the groups are not compared: too few experiments, or the respect in which they were mostly taken differently.
    why: str | None = None

    def of(self, group: str) -> list[Unit]:
        return [unit for unit in self.units if unit.group == group]

    def both(self, a: str, b: str) -> tuple[list[Unit], list[Unit]]:
        """The values of two of the groups: within experiments, those of every experiment that holds both, in one order."""
        first, second = self.of(a), self.of(b)
        if not self.within:
            return first, second
        shared = {unit.block for unit in first} & {unit.block for unit in second}
        first, second = (sorted((unit for unit in own if unit.block in shared), key=lambda unit: str(unit.block)) for own in (first, second))
        return first, second


@dataclass(frozen=True)
class Change:
    """The difference a − b, over the values that are compared: ``mean_b`` is the mean of the second group, ``mean_a`` that of the
    first, or what the first would have in the experiments of the second where the two are not in the same ones."""
    mean_a: float
    mean_b: float
    first: Sequence[Unit]
    second: Sequence[Unit]
    within: bool


@dataclass(frozen=True)
class Shown:
    """The values of a group that count: those that its comparisons rest on. The mean and n that the figure shows are theirs; the
    others are drawn pale. In a group without a comparison all count, but one whose experiment holds nothing to set beside it."""
    units: Sequence[Unit]

    @property
    def mean(self) -> float:
        return _mean_of(self.units)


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

def _shared(units: Sequence[Unit]) -> list[Unit]:
    """The values that say something within experiments: their experiment holds another group that is left as well, and their
    group has another such value. A group with a single value changes nothing."""
    while True:
        groups = Counter(unit.group for unit in units)
        several = [unit for unit in units if unit.block is not None and groups[unit.group] > 1]
        held = Counter(unit.block for unit in several)
        left = [unit for unit in several if held[unit.block] > 1]
        if len(left) == len(units):
            return left
        units = left


def _parts(units: Iterable[Unit], groups: Sequence[str]) -> list[list[str]]:
    """The sets of groups that shared experiments join, also through a third group."""
    held: dict[str | None, set[str]] = defaultdict(set)
    for unit in units:
        held[unit.block].add(unit.group)
    parts: list[set[str]] = []
    for own in held.values():
        parts = [*(part for part in parts if not part & own), own.union(*(part for part in parts if part & own))]
    return sorted(([group for group in groups if group in part] for part in parts), key=lambda part: groups.index(part[0]))


@dataclass(frozen=True)
class _Shape:
    """What the experiments of some groups that were taken alike say about these."""
    units: list[Unit]
    shared: list[Unit]
    parts: list[list[str]]
    sizes: Counter[str]
    kept: Counter[str]

    def within(self, a: str, b: str) -> bool:
        """Whether two groups are compared within experiments: these join them, also through a third group; setting aside at
        most one value in five of the two; and leaving three values to each, or two where one of them has no more than two.
        So the number from which a P value is asked for has no part in it, and another group never takes it away."""
        size, kept = self.sizes[a] + self.sizes[b], self.kept[a] + self.kept[b]
        return (min(self.kept[a], self.kept[b]) >= (3 if min(self.sizes[a], self.sizes[b]) > 2 else 2) and 5 * (size - kept) <= size
                and any(a in part and b in part for part in self.parts))


class _Choice:
    """How any of the groups are compared. Groups that have no part in the answer never change it."""

    def __init__(self, units: Sequence[Unit], groups: Sequence[str], taken: Taken):
        self.units, self.groups, self.taken = units, groups, taken
        self.of = {group: [unit for unit in units if unit.group == group] for group in groups}
        self.several = [group for group in groups if len(self.of[group]) > 1]
        self._kinds = {group: taken.kinds(own) for group, own in self.of.items() if own}
        self._found: dict[frozenset[str], Compared] = {}
        self._shapes: dict[frozenset[str], _Shape] = {}

    def compared(self, *names: str) -> Compared:
        key = frozenset(names)
        if key not in self._found:
            self._found[key] = self._decided([group for group in self.groups if group in key])
        return self._found[key]

    def tested(self, *names: str) -> Compared:
        """The same record with all other groups that say with these how much values spread."""
        own = self.compared(*names)
        if own.why is not None or not own.within or self._alike(names):
            return own
        mixtures: dict[str | None, list[tuple[int, ...]]] = defaultdict(list)
        for unit in own.units:
            mixtures[unit.block].append(self.taken.mixture(unit))
        near = {}
        for group in self.several:
            units = [unit for unit in self.of[group] if unit.block in mixtures]
            if group not in own.groups and len(units) > 1 and all(
                    not a or not b or a == b for unit in units for other in mixtures[unit.block] for a, b in zip(self.taken.mixture(unit), other, strict=True)):
                near[group] = units
        spread = {*own.groups, *self._agreeing(near, True)}
        return replace(own, units=tuple(unit for unit in self.units if unit.group in spread and unit.block in mixtures),
                       spread=tuple(group for group in self.groups if group in spread))

    def _decided(self, core: list[str]) -> Compared:
        own = [unit for group in core for unit in self.of[group]]
        held: Counter[str | None] = Counter(unit.block for unit in own if unit.block is not None)
        inside = [unit for unit in own if held[unit.block] == len(core)]
        if self._alike(core):
            return self._by_shape(core, own, inside)
        # Without a comparison the groups are described over the experiments that hold all of them, where there are any.
        described = Compared(tuple(core), tuple(inside or own), bool(inside), tuple(core), TOO_FEW)
        if not self.taken.same(own, [STORAGE]):
            return replace(described, why=STORAGE)  # The numbers of an 8-bit and a 16-bit file mean different things.
        ways, refused = {False}, None
        if len(core) > 2:
            # All together only when every two of them can be compared, and side by side only when no two are compared within
            # their experiments.
            pairs = [self.compared(a, b) for a, b in combinations(core, 2)]
            ways = {pair.within for pair in pairs}
            if (why := next((pair.why for pair in pairs if pair.why not in (None, TOO_FEW)), None)) is not None:
                return replace(described, why=why)
        # From three experiments first: what is compared with two when this is asked for changes no P value that was there.
        for enough in (UNITS_FOR_P, 2):
            if len(inside) >= enough * len(core):
                return replace(described, why=self._why_not(described))
            if refused is None and ways == {False} and min(len(self.of[group]) for group in core) >= enough:
                apart = Compared(tuple(core), tuple(own), False, tuple(core))
                if (why := self._why_not(apart)) is None:
                    return apart
                refused = replace(apart, why=why)
        return refused or replace(described, why=self._why_not(described) or (IN_PARTS if len(ways) > 1 else TOO_FEW))

    def _alike(self, names: Iterable[str]) -> bool:
        """Whether nothing that matters differs among all images of these groups."""
        return all(len(set[Any]().union(*own)) < 2 for own in zip(*(self._kinds[group] for group in names), strict=True))

    def _agreeing(self, others: Mapping[str, Sequence[Unit]], within: bool) -> list[str]:
        """Those of these groups that were taken like every other of them, in each experiment or in all images. What is not
        recorded agrees with each of two that differ from each other: of these neither stays."""
        found = [(group, (unit.block if within else None, way), kind) for group, own in others.items() for unit in own for way, kind in enumerate(self.taken.mixture(unit)) if kind]
        kinds: dict[Any, set[int]] = defaultdict(set)
        for _, place, kind in found:
            kinds[place].add(kind)
        odd = {group for group, place, _ in found if len(kinds[place]) > 1}
        return [group for group in others if group not in odd]

    def _why_not(self, own: Compared) -> str | None:
        return next((why for a, b in combinations(own.groups, 2) if (why := self.taken.why_not(own.of(a), own.of(b), own.within)) is not None), None)

    def _by_shape(self, core: Sequence[str], own: Sequence[Unit], inside: Sequence[Unit]) -> Compared:
        """Groups that were all taken alike, together with all others that were taken in the same way."""
        near = {*core, *self._agreeing({group: self.of[group] for group in self.several if group not in core and self._alike([*core, group])}, False)}
        shape = self._shaped(frozenset(near))
        ways = {shape.within(a, b) for a, b in combinations(core, 2)}
        if ways == {True}:
            return Compared(tuple(core), tuple(shape.shared), True, tuple(group for group in self.groups if shape.kept[group]))
        if len(ways) > 1 or min(shape.sizes[group] for group in core) < 2:
            return Compared(tuple(core), tuple(inside or own), bool(inside), tuple(core), IN_PARTS if len(ways) > 1 else TOO_FEW)
        # Values of groups that are compared within experiments move together: beside one of them the others say nothing new
        # about how much independent values spread, and of two others neither does.
        others = [group for group in near if group not in core and shape.sizes[group] > 1 and not any(shape.within(group, one) for one in core)]
        spread = {*core, *(group for group in others if not any(shape.within(group, other) for other in others if other != group))}
        return Compared(tuple(core), tuple(unit for unit in shape.units if unit.group in spread), False, tuple(group for group in self.groups if group in spread))

    def _shaped(self, names: frozenset[str]) -> _Shape:
        if names not in self._shapes:
            units = [unit for unit in self.units if unit.group in names]
            shared = _shared(units)
            self._shapes[names] = _Shape(units, shared, _parts(shared, self.groups), Counter(unit.group for unit in units), Counter(unit.group for unit in shared))
        return self._shapes[names]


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
    within the experiments; one that lacks a group still counts for the groups that it holds. Groups that no experiment joins
    are parts of their own: differences exist only within a part, the residual is that of all."""

    def __init__(self, units: Sequence[Unit], groups: Sequence[str], *, blocks: bool):
        centre = mean([unit.value for unit in units])
        self._sizes = Counter(unit.group for unit in units)
        self._lower: dict[str, list[list[float]]] = {}  # with what else is known of the part of every group
        self._right: dict[str, list[float]] = {}
        self._part, self._effects, self.freedom = dict[str, list[str]](), dict[str, float](), len(units) - len(groups)
        residuals: list[float] = []
        for part in _parts(units, groups) if blocks else [[group] for group in groups]:
            place = {group: index for index, group in enumerate(part)}
            rows = [(place[unit.group], unit.block, unit.value - centre) for unit in units if unit.group in place]
            if blocks:
                lower, right, effects, shifts = _additive(rows, len(part))
                residuals += [value - effects[group] - shifts[block] for group, block, value in rows]
                self.freedom -= len(shifts) - 1
                self._lower.update(dict.fromkeys(part, lower))
                self._right.update(dict.fromkeys(part, right))
            else:
                effects = [math.fsum(value for *_, value in rows) / len(rows)]
                residuals += [value - effects[0] for *_, value in rows]
            self._part.update(dict.fromkeys(part, part))
            self._effects.update(zip(part, effects, strict=True))
        squares, largest = math.fsum(value * value for value in residuals), max(abs(unit.value - centre) for unit in units)
        # Whether the values leave nothing to test against: all that is left of them is rounding.
        rounding = max(2.0 ** -52 * len(units) * largest, ROUNDING * max(abs(unit.value) for unit in units))
        self.flat = self.freedom < 1 or squares <= rounding ** 2 * len(units)
        self.square = squares / max(1, self.freedom)

    def _weights(self, a: str, b: str) -> list[float]:
        return [float((group == a) - (group == b)) for group in self._part[a][1:]]

    def apart(self, a: str, b: str) -> float:
        return self._effects[a] - self._effects[b]

    def contrast(self, a: str, b: str) -> dict[str, Any]:
        spread = _product(self._weights(a, b), _solve(self._lower[a], self._weights(a, b))) if self._lower else 1 / self._sizes[a] + 1 / self._sizes[b]
        estimate, error = self.apart(a, b), math.sqrt(spread * self.square)
        statistic, half = estimate / error, float(stats.t.ppf(.975, self.freedom)) * error
        return {"estimate": estimate, "ci_low": estimate - half, "ci_high": estimate + half, "standard_error": error,
                "statistic": statistic, "degrees_of_freedom": float(self.freedom),
                "p_value": float(2 * stats.t.sf(abs(statistic), self.freedom)), "alternative": "two-sided", "confidence_level": .95}

    def together(self, groups: Sequence[str]) -> float:
        """The F statistic of no difference between these groups (of one part), over the residual of all."""
        first, *others = groups
        if not self._lower:
            grand = math.fsum(self._sizes[group] * self._effects[group] for group in groups) / sum(self._sizes[group] for group in groups)
            between = math.fsum(self._sizes[group] * (self._effects[group] - grand) ** 2 for group in groups)
        elif len(groups) == len(self._part[first]):
            between = _product([self._effects[group] for group in self._part[first]], self._right[first])
        else:
            weights = [self._weights(group, first) for group in others]
            columns, apart = [_solve(self._lower[first], row) for row in weights], [self.apart(group, first) for group in others]
            between = _product(apart, _solve(_factor([[_product(row, column) for column in columns] for row in weights]), apart))
        return max(0.0, between) / len(others) / self.square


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


def _flat(values: Sequence[float]) -> bool:
    return max(values) - min(values) <= ROUNDING * max(map(abs, values))


def _welch_anova(groups: Sequence[Sequence[float]]) -> dict[str, Any] | None:
    """Welch's analysis of variance (1951): all groups together, each with a spread of its own. None where one has none.
    Calculated here because the last digits of SciPy's depend on the processor."""
    centre, count = mean([value for own in groups for value in own]), len(groups)
    if any(map(_flat, groups)):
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


# ---- The comparisons of one request ----

class _Tests:
    """The tests of one request, what they found, and why others gave nothing."""

    def __init__(self, choice: _Choice, method: str, least: int):
        self.choice, self.method, self.least = choice, method, least
        self.rows: list[dict[str, Any]] = []
        self.states: dict[tuple[str, str], str] = {}
        self.whole: dict[str, Any] | None = None
        self.flat: list[str] = []  # the groups without any spread, where these alone leave no test of all groups
        self.whole_test: str | None = None
        self.whole_state: str | None = None
        # How the groups were compared: for every wanted difference, and for all of them together where they can be.
        self.compared: list[Compared] = []
        self.changes: dict[tuple[str, str], Change] = {}
        # The values of every group that its comparisons rest on, those behind its P values, and how many more experiments a
        # pair needs that has none.
        self.counted: dict[str, set[Unit]] = defaultdict(set)
        self.tested: dict[str, set[Unit]] = defaultdict(set)
        self.needed: dict[tuple[str, str], int] = {}
        self.from_two = False
        self._models: dict[Any, AdditiveModel] = {}

    def _model(self, own: Compared) -> AdditiveModel | None:
        """The model of a comparison whose spread is that of three groups or more."""
        if self.method != "automatic" or own.why is not None or len(own.spread) < 3:
            return None
        key = own.within, own.units
        if key not in self._models:
            self._models[key] = AdditiveModel(own.units, own.spread, blocks=own.within)
        return self._models[key]

    def _enough(self, size: int, found: bool) -> str | None:
        """Why a test of groups with ``size`` values has no P value, or None; ``found``: whether it has one from two."""
        if size < self.least:
            self.from_two = self.from_two or found
            return TOO_FEW
        return None if found else NO_VARIATION

    def difference(self, a: str, b: str) -> None:
        """The wanted difference a − b: its test, or why it has none."""
        own = self.choice.tested(a, b)
        self.compared.append(own)
        model, row, test = self._model(own), None, ""
        first, second = (own.of(a), own.of(b)) if model is not None else own.both(a, b)
        # Values of groups that no experiment holds together are put side by side only when they are compared.
        size = min(len(first), len(second)) if own.within or own.why is None else 0
        if size:
            mean_b = _mean_of(second)
            self.changes[a, b] = Change(mean_b + model.apart(a, b) if model is not None else _mean_of(first), mean_b, first, second, own.within)
        if own.why is None and size > 1:
            self.counted[a].update(first)
            self.counted[b].update(second)
            if model is not None:
                test = "block-anova-t" if own.within else "anova-t"
                row = None if model.flat else {
                    **model.contrast(a, b), "n_a": len(first), "n_b": len(second),
                    "method": ("randomised-block" if own.within else "one-way") + " ANOVA, contrast with the common residual",
                    "method_settings": _settings(p_value_method="Student t reference distribution", residual="common to all groups", residual_groups=list(own.spread),
                                                 blocks="experiments" if own.within else None)}
            else:
                test = ({"rank": ("mann-whitney-u", "wilcoxon")}.get(self.method) or ("welch-t", "paired-t"))[own.within]
                if (row := _pair(first, second, test)) is not None:
                    row["method_settings"].update(selection=_settings()["selection"] if self.method == "automatic" else "chosen by the researcher")
        why = own.why or self._enough(size, row is not None)
        if row is None or why is not None:
            self.states[a, b], self.needed[a, b] = why or NO_VARIATION, max(1, self.least - size) if why == TOO_FEW else 0
            return
        self.rows.append({"group_a": a, "group_b": b, **row, "test": test, "n_unit": "independent experiments or animals"})
        self.tested[a].update(first)
        self.tested[b].update(second)

    def together(self) -> None:
        """One test of all groups with three values or more; where fewer than three groups have as many, of those with two."""
        core = [group for group in self.choice.several if len(self.choice.of[group]) >= UNITS_FOR_P]
        core = core if len(core) > 2 else self.choice.several
        own = self.choice.tested(*core) if len(core) > 2 else None
        if own is None or own.why is not None:
            self.whole_state = TOO_FEW if own is None else own.why if own.why != IN_PARTS else None
            return
        self.compared.append(own)
        test = {"rank": ("kruskal-wallis", "friedman"), "separate-variance": ("welch-anova", None)}.get(self.method, ("anova", "block-anova"))[own.within]
        if test is None:
            return  # Tests with a spread of its own for every group have none of all groups within experiments.
        values = {group: own.of(group) for group in core}
        if test == "friedman":
            full = set.intersection(*({unit.block for unit in of} for of in values.values()))
            values = {group: sorted((unit for unit in of if unit.block in full), key=lambda unit: str(unit.block)) for group, of in values.items()}
        size, numbers = min(map(len, values.values())), [[unit.value for unit in of] for of in values.values()]
        found: dict[str, Any] | None = None
        if (model := self._model(own)) is not None:
            if not model.flat:
                statistic = model.together(core)
                found = {"method": "randomised-block ANOVA" if own.within else "one-way ANOVA", "statistic": statistic,
                         "p_value": float(stats.f.sf(statistic, len(core) - 1, model.freedom)), "group_sizes": [len(of) for of in numbers],
                         "correction_family": None, "multiplicity": "one test over all groups; separate from the chosen contrasts",
                         "method_settings": _settings(p_value_method="F distribution", alternative="omnibus", degrees_of_freedom_numerator=len(core) - 1,
                                                      degrees_of_freedom_denominator=model.freedom, blocks="experiments" if own.within else None,
                                                      residual="common to all groups", residual_groups=list(own.spread))}
        elif size > 1:
            try:
                found = _welch_anova(numbers) if test == "welch-anova" else friedman_common_blocks(numbers) if test == "friedman" else omnibus_common_units(numbers, test)
            except ValueError as error:
                if str(error) not in NO_SPREAD:
                    raise
        self.whole_state = self._enough(size, found is not None)
        if test == "welch-anova" and self.whole_state == NO_VARIATION:
            self.flat = [group for group, of in zip(core, numbers, strict=True) if _flat(of)]
        for group in core if size > 1 else ():
            self.counted[group].update(values[group])
            if self.whole_state is None:
                self.tested[group].update(values[group])
        if self.whole_state is None and found is not None:
            self.whole, self.whole_test = {**found, "conditions": core}, test


def compare_units(units: Sequence[Unit], groups: Sequence[str], *, contrasts: Sequence[Sequence[str]] = (), method: str = "automatic",
                  least: int = UNITS_FOR_P, taken: Taken | None = None) -> dict[str, Any]:
    """What these values say about the groups: the tests, or why there are none, and what the figure shows.

    ``contrasts``: the pairs [a, b] whose difference a − b is wanted. ``least``: the smallest number of experiments or
    animals that a group with a P value has. ``taken``: what the files record about the images behind the values.

    ``comparisons`` and ``omnibus`` of the answer are the P values. A wanted difference without one is in ``withheld`` when
    its groups were mostly taken differently, in ``untested`` when they share too few experiments or their values are all
    the same; ``flat``: the groups whose equal values alone leave no test of all; ``left_out``: those with too few values. ``changes`` holds every wanted difference over the values that
    it compares, ``shown`` the values of every group that count, ``joined`` the groups whose experiments join them in the
    figure, ``tested`` the values behind the P values, ``taken`` what is said about how the images were taken, ``from_two``
    whether two values would give more P values. All of it is in the order of the groups and the units."""
    groups, wanted = list(groups), [(a, b) for a, b in contrasts]
    keys = Counter((unit.group, unit.block if unit.block is not None else unit.unit) for unit in units)
    if max(keys.values(), default=1) > 1 or any(unit.group not in groups or not math.isfinite(unit.value) for unit in units):
        raise ValueError("comparison_units_invalid")
    taken = taken or Taken()
    choice = _Choice(units, groups, taken)
    tests, counts, present = _Tests(choice, method, least), {group: len(own) for group, own in choice.of.items()}, {group: own for group, own in choice.of.items() if own}
    known = [(a, b) for a, b in wanted if a in present and b in present]
    for a, b in wanted:
        if (a, b) in known:
            tests.difference(a, b)
        else:
            tests.states[a, b], tests.needed[a, b] = TOO_FEW, least
    if len(present) > 2:
        tests.together()
    apply_holm(tests.rows, FAMILY)
    # Experiments join the groups that are compared or described within them. Groups that nothing is asked about stand with
    # those that they could be compared with; but where every comparison is one of independent values, no line joins any.
    asked, compared = {group for own in tests.compared for group in own.groups}, [own for own in tests.compared if own.why is None]
    beside = [choice.compared(a, b) for a, b in combinations(present, 2) if not asked.issuperset((a, b))]
    joined = {group for own in [*tests.compared, *beside] if own.within for group in own.groups} if not compared or any(own.within for own in compared) else set()
    held = Counter(unit.block for unit in units if unit.block is not None)
    shown = {group: Shown([unit for unit in own if unit in tests.counted[group]] or [unit for unit in own if group in joined and unit.block is not None and held[unit.block] > 1] or own)
             for group, own in present.items()}
    reasons = [*tests.states.values(), *([tests.whole_state] if tests.whole_state is not None else [])]
    reason = None if tests.tested else "one_group" if len(present) < 2 else next(
        (code for code in (TOO_FEW, *(own for own in reasons if own != NO_VARIATION), NO_VARIATION) if code in reasons), "none_chosen")
    tested, compared_with = {group: [unit for unit in units if unit in tests.tested[group]] for group in groups if group in tests.tested}, {b for _, b in wanted}
    return {
        "kind": "paired" if joined else "independent", "test": tests.rows[0]["test"] if tests.rows else "none", "omnibus_test": tests.whole_test,
        "comparisons": tests.rows, "omnibus": tests.whole, "omnibus_state": tests.whole_state, "flat": tests.flat, "reason": reason, "from_two": tests.from_two,
        "withheld": [{"group_a": a, "group_b": b, "reason": why} for (a, b), why in tests.states.items() if why not in (TOO_FEW, NO_VARIATION)],
        "untested": [{"group_a": a, "group_b": b, "reason": why, **({"needed": more} if (more := tests.needed[a, b]) else {})}
                     for (a, b), why in tests.states.items() if why == NO_VARIATION or why == TOO_FEW and min(counts[a], counts[b]) >= least],
        "left_out": [{"condition": group, "units": counts[group], "needed": least - counts[group]} for group in groups if counts[group] < least],
        "groups": list(tested), "shown": shown, "joined": [group for group in groups if group in joined], "tested": tested,
        # Groups that nothing puts side by side are described by the means of the figure.
        "changes": {(a, b): tests.changes.get((a, b)) or Change(shown[a].mean, shown[b].mean, shown[a].units, shown[b].units, False) for a, b in known},
        "taken": differences(taken, present, choice.compared, known, next(iter(compared_with)) if len(compared_with) == 1 else None)}
