"""Groups compared over independent experiments or animals (region comparison 3.0.0): what is compared with what, and how.

All cells of one experiment (of one animal) make one value, and only these values are tested, so more cells or images never
raise n. ``compare_units`` makes one record of every comparison (``Compared``); tests, n, sizes and sentences are read from it.

1. Two groups are compared within the experiments that hold both, from three on. Where fewer hold both, other groups can join
   them (each beside the control on its own days). Else all their values are compared as independent. Then the same from two.
2. Values are compared on a scale on which they spread alike at every level: amounts by their logarithms (a difference is a
   ratio), proportions of cells by the arcsine of their square root. A group near zero (``near_zero``) has no ratios: it is
   compared by the plain values.
3. The spread is that of all groups whose means lie within a factor of ten of both: within experiments what is left of value =
   group + experiment; as independent only where no experiment holds two groups. Groups near zero, or with images taken otherwise
   than most of their experiment, do not count for others. The two alone give a paired or a Welch t test.
4. A P value needs three experiments, or two when this is asked for. Asking adds P values and changes nothing else.

So a further group can join two others, and says with them how much values spread; it never changes which values are compared.
Definitions and simulations: docs/methods.md, "Group comparison 3.0.0". Sums are exact, and numbers are kept with twelve digits,
because the last digits of logarithms and of P values depend on the processor."""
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
from .experiment_comparison_images import Taken, differences
from .unit_inference import apply_holm

VERSION = "1.0.0"
AGGREGATION = "unit-mean-of-observations-v1"
FAMILY = "chosen-contrasts"
# A P value needs three independent experiments or animals in a group; the researcher can ask for it from two.
UNITS_FOR_P = 3
# Groups share a spread while their means are within this factor of each other.
NEAR = 10
SCALES = {"log": math.log, "arcsine": lambda value: math.asin(math.sqrt(value)), "plain": float}
# Why a difference has no P value although its groups can be compared.
TOO_FEW, NO_VARIATION = "units_needed", "no_variation"
# What the shared tests say when there is nothing to test against.
NOTHING_TO_TEST = frozenset({"comparison_not_estimable", "common_statistics_constant_units", "common_statistics_not_estimable",
                             "common_statistics_insufficient_nonzero_pairs"})
# Values, or changes, that differ by less than this part of them are the same: decimals such as 0.1 are rounded.
ROUNDING = 1e-12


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
    """How two groups are compared: the one record that everything else reads."""
    first: Sequence[Unit]
    second: Sequence[Unit]
    # Within the experiments, in the same order; or as independent.
    within: bool
    scale: str
    # The groups that can say together how much values spread, the two among them.
    spread: tuple[str, ...]
    # The groups that join the two where too few experiments hold both.
    through: tuple[str, ...] = ()
    # The respect in which the two were mostly taken differently, so that they are not compared.
    why: str | None = None

    @property
    def size(self) -> int:
        return min(len(self.first), len(self.second))


def unit_value(rows: Sequence[Mapping[str, Any]]) -> float | None:
    """The sum over all observations divided by what they are counted over: the mean of all cells, and for a proportion or
    a density all positive cells over all cells, or all cells over the whole area. None when there is nothing to divide by."""
    whole = math.fsum(row["whole"] for row in rows)
    return math.fsum(row["part"] for row in rows) / whole if whole > 0 else None


def mean(values: Iterable[float]) -> float:
    values = list(values)
    return math.fsum(values) / len(values)


def near_zero(values: Sequence[float]) -> bool:
    """Whether ratios to these amounts say nothing: one of them is not above zero, or less than a tenth of their mean."""
    return min(values) <= 0 or min(values) * NEAR < mean(values)


def _squares(values: Sequence[float]) -> float:
    middle = mean(values)
    return math.fsum((value - middle) ** 2 for value in values)


# ---- The model behind a common spread ----

Row = tuple[str, str | None, float]  # group, experiment, value


def _telling(rows: Sequence[Row]) -> list[Row]:
    """The values that say something about a difference: their experiment holds another group that is left as well, and their
    group has another such value."""
    while True:
        groups = Counter(group for group, *_ in rows)
        several = [row for row in rows if groups[row[0]] > 1]
        held = Counter(run for _, run, _ in several)
        left = [row for row in several if held[row[1]] > 1]
        if len(left) == len(rows):
            return left
        rows = left


def _parts(rows: Sequence[Row]) -> list[tuple[set[str], set[str | None]]]:
    """The sets of groups that shared experiments join, also through a third group, with these experiments."""
    held: dict[str | None, set[str]] = defaultdict(set)
    for group, run, _ in rows:
        held[run].add(group)
    parts: list[tuple[set[str], set[str | None]]] = []
    for run, groups in held.items():
        met = [part for part in parts if part[0] & groups]
        parts = [part for part in parts if part not in met] + [(groups.union(*(part[0] for part in met)), {run}.union(*(part[1] for part in met)))]
    return parts


def _solved(rows: Sequence[tuple[Any, Any, float]]) -> tuple[dict[Any, float], dict[Any, float]]:
    """Least squares for value = first + second, where the second ones join all first ones: both effects, the first of the first
    ones held at zero (Cholesky's factor of the equations that are left without the second ones)."""
    names, members = list(dict.fromkeys(row[0] for row in rows)), defaultdict[Any, list[tuple[int, float]]](list)
    for first, second, value in rows:
        members[second].append((names.index(first), value))
    places, held = range(1, len(names)), [(Counter(place for place, _ in own), math.fsum(value for _, value in own), len(own)) for own in members.values()]
    lower: dict[tuple[int, int], float] = {}
    half: dict[int, float] = {}
    for i in places:
        for j in range(1, i + 1):
            rest = math.fsum([*((own[i] if i == j else 0) - own[i] * own[j] / size for own, _, size in held if own[i] and own[j]),
                              *(-lower[i, k] * lower[j, k] for k in range(1, j))])
            lower[i, j] = math.sqrt(rest) if i == j else rest / lower[j, j]
        own_sum = math.fsum(value for first, _, value in rows if first == names[i])
        half[i] = math.fsum([own_sum, *(-own[i] * total / size for own, total, size in held if own[i]), *(-lower[i, k] * half[k] for k in range(1, i))]) / lower[i, i]
    effects = dict.fromkeys(range(len(names)), 0.0)
    for i in reversed(places):
        effects[i] = (half[i] - math.fsum(lower[k, i] * effects[k] for k in range(i + 1, len(names)))) / lower[i, i]
    return ({name: effects[place] for place, name in enumerate(names)},
            {second: (total - math.fsum(count * effects[place] for place, count in own.items())) / size for second, (own, total, size) in zip(members, held, strict=True)})


def _fit(rows: Sequence[Row]) -> tuple[dict[str, float], float]:
    """Least squares for value = group + experiment: the effects of the groups, whose differences count within a part, and the sum
    of the squares that are left. The fewer of groups and experiments are solved for."""
    effects: dict[str, float] = {}
    left: list[float] = []
    for groups, runs in _parts(rows):
        own = [row for row in rows if row[0] in groups]
        if len(groups) <= len(runs):
            of_groups, of_runs = _solved(own)
        else:
            of_runs, of_groups = _solved([(run, group, value) for group, run, value in own])
        effects.update(of_groups)
        left += [value - of_groups[group] - of_runs[run] for group, run, value in own]
    return effects, math.fsum(value * value for value in left)


class Model:
    """Values of several groups with one spread: value = group + experiment, or (all in one) value = group."""

    def __init__(self, rows: Sequence[Row]):
        self.rows = _telling(rows)
        self.parts = _parts(self.rows)
        self.effects, self.left = _fit(self.rows)
        self.freedom = len(self.rows) - len(self.effects) - len({run for _, run, _ in self.rows}) + len(self.parts)
        level = max((abs(value) for *_, value in self.rows), default=0.0)
        self.flat = self.freedom < 1 or self.left <= (ROUNDING * level) ** 2 * len(self.rows)

    def joins(self, *groups: str) -> bool:
        return any(part.issuperset(groups) for part, _ in self.parts)

    def count(self, group: str) -> int:
        return sum(own == group for own, *_ in self.rows)

    def variance(self, a: str, b: str) -> float:
        """That of the difference of two effects, in units of the variance of one value: a value of 1 in all of the first group
        is all that is left when the two are taken for one."""
        return 1 / _fit([(b if group == a else group, run, float(group == a)) for group, run, _ in self.rows])[1]

    def together(self, groups: Sequence[str]) -> float:
        """The F statistic of no difference between these groups."""
        one = _fit([(groups[0] if group in groups else group, run, value) for group, run, value in self.rows])[1]
        return max(0.0, one - self.left) / (len(groups) - 1) / (self.left / self.freedom)


# ---- What is compared with what ----

class _Figure:
    """All values of a figure, and how any two of its groups are compared."""

    def __init__(self, units: Sequence[Unit], groups: Sequence[str], taken: Taken, method: str, scale: str):
        self.taken, self.method, self.scale = taken, method, scale
        self.of = {group: own for group in groups if (own := [unit for unit in units if unit.group == group])}
        self.runs = {group: {unit.block: unit for unit in own if unit.block is not None} for group, own in self.of.items()}
        held = Counter(run for own in self.runs.values() for run in own)
        self.shared = {run for run, count in held.items() if count > 1}
        self._odd = taken.odd([unit for own in self.of.values() for unit in own], bool(self.shared))
        self._zero = {group for group, own in self.of.items() if scale == "log" and near_zero([unit.value for unit in own])}
        self._levels = {group: mean(unit.value for unit in own) for group, own in self.of.items()}
        self._models: dict[Any, Model] = {}
        self._found: dict[tuple[str, str], Compared] = {}

    def _near(self, *levels: float) -> bool:
        return self.scale != "log" or max(levels) <= NEAR * min(levels)

    def model(self, own: Compared) -> Model:
        """The values that say how much those of a comparison spread."""
        key = own.spread, own.scale, own.within
        if key not in self._models:
            change = SCALES[own.scale]
            self._models[key] = Model([(unit.group, unit.block if own.within else None, change(unit.value)) for group in own.spread
                                       for unit in self.of[group] if not own.within or unit.block in self.shared])
        return self._models[key]

    def _record(self, first: Sequence[Unit], second: Sequence[Unit], within: bool) -> Compared:
        two = first[0].group, second[0].group
        if self._zero.intersection(two):
            return Compared(first, second, within, "plain", two)
        levels = [mean(unit.value for unit in own) for own in (first, second)]
        # As independent only values share a spread that all are: those of one experiment move together.
        common = self.method == "automatic" and within == bool(self.shared) and self._near(*levels)
        return Compared(first, second, within, self.scale, tuple(
            group for group, own in self.of.items() if group in two or common and len(own) > 1 and group not in self._odd | self._zero
            and self._near(self._levels[group], *levels)))

    def _through(self, a: str, b: str, enough: int) -> Compared | None:
        """Two groups of which too few experiments hold both, joined by others that stand beside each of them."""
        own = self._record(self.of[a], self.of[b], True)
        if self.method != "automatic" or len(own.spread) < 3 or {a, b} & self._odd:
            return None
        model = self.model(own)
        runs = {group: {run for other, run, _ in model.rows if other == group} for group in own.spread}
        if not model.joins(a, b) or min(len(runs[a]), len(runs[b])) < enough:
            return None
        others = [group for group in own.spread if group not in (a, b) and model.joins(a, group)]
        return replace(own, first=[unit for unit in own.first if unit.block in runs[a]], second=[unit for unit in own.second if unit.block in runs[b]],
                       through=tuple([group for group in others if runs[group] & runs[a] and runs[group] & runs[b]] or others))

    def compared(self, a: str, b: str) -> Compared:
        if (a, b) not in self._found:
            self._found[a, b] = self._decided(a, b)
        return self._found[a, b]

    def _decided(self, a: str, b: str) -> Compared:
        """The first of these that has three values in both groups, else two, else one: the experiments that hold both, those of
        groups that others join, all values as independent."""
        both = [run for run in self.runs[a] if run in self.runs[b]]
        refused: list[Compared] = []
        for enough in (UNITS_FOR_P, 2, 1):
            if len(both) >= enough:
                return self._judged(self._record([self.runs[a][run] for run in both], [self.runs[b][run] for run in both], True))
            if enough > 1 and self.shared and (joined := self._through(a, b, enough)) is not None:
                return joined
            if not refused and min(len(self.of[a]), len(self.of[b])) >= enough:
                own = self._judged(self._record(self.of[a], self.of[b], False))
                if own.why is None:
                    return own
                refused.append(own)  # Fewer experiments that hold both can still have been taken alike.
        return refused[0]

    def _judged(self, own: Compared) -> Compared:
        return replace(own, why=self.taken.why_not(own.first, own.second, own.within))

    def estimate(self, own: Compared) -> float:
        """The difference on the scale of the comparison: that of the means, which within the experiments that hold both groups is
        the mean of their differences."""
        if own.through:
            effects = self.model(own).effects
            return effects[own.first[0].group] - effects[own.second[0].group]
        first, second = ([SCALES[own.scale](unit.value) for unit in side] for side in (own.first, own.second))
        return mean(first) - mean(second)


# ---- The tests ----

def kept(value: float) -> float:
    """A number with the digits that are the same on every processor."""
    return float(f"{value:.12g}")


def _settings(**kwargs) -> dict[str, Any]:
    return {"inference_version": VERSION, "scipy_version": scipy.__version__, "alternative": "two-sided",
            "selection": "by the shape of the experiment; no pretest and no choice by p value", **kwargs}


def _t_test(figure: _Figure, own: Compared) -> dict[str, Any] | None:
    """The t test of a difference, or None where nothing is left to test it against."""
    estimate, spread = figure.estimate(own), list(own.spread)
    if own.within or len(spread) > 2:
        model = figure.model(own)
        if model.flat:
            return None
        spread = [group for group in spread if group in model.effects]
        a, b = own.first[0].group, own.second[0].group
        factor = 2 / own.size if own.within and not own.through else model.variance(a, b)
        error, freedom = math.sqrt(factor * model.left / model.freedom), float(model.freedom)
        test = ("block-anova-t" if own.within else "anova-t") if len(spread) > 2 else "paired-t"
    else:
        sides = [[SCALES[own.scale](unit.value) for unit in side] for side in (own.first, own.second)]
        parts = [_squares(side) / (len(side) - 1) / len(side) for side in sides]
        if math.fsum(parts) <= (ROUNDING * max(abs(value) for side in sides for value in side)) ** 2:
            return None
        error, test = math.sqrt(math.fsum(parts)), "welch-t"
        freedom = math.fsum(parts) ** 2 / math.fsum(part ** 2 / (len(side) - 1) for part, side in zip(parts, sides, strict=True))
    half = float(stats.t.ppf(.975, freedom)) * error
    return {"test": test, "estimate": kept(estimate), "ci_low": kept(estimate - half), "ci_high": kept(estimate + half), "standard_error": kept(error),
            "statistic": kept(estimate / error), "degrees_of_freedom": kept(freedom), "p_value": kept(float(2 * stats.t.sf(abs(estimate / error), freedom))),
            "alternative": "two-sided", "confidence_level": .95,
            "method": {"welch-t": "Welch t-test", "paired-t": "paired t-test", "anova-t": "one-way ANOVA, contrast with the common residual",
                       "block-anova-t": "randomised-block ANOVA, contrast with the common residual"}[test],
            "method_settings": _settings(p_value_method="Student t reference distribution", scale=own.scale, residual_groups=spread,
                                         blocks="experiments" if own.within else None)}


def _rank_test(own: Compared) -> dict[str, Any] | None:
    test = "wilcoxon" if own.within else "mann-whitney-u"
    first, second = ([SCALES[own.scale](unit.value) for unit in side] for side in (own.first, own.second))
    try:
        row = compare_common_units(first, second, test)
    except ValueError as error:
        if str(error) not in NOTHING_TO_TEST:
            raise
        return None
    row["method_settings"].update(selection="chosen by the researcher", scale=own.scale)
    return {**row, "test": test}


def _welch_anova(groups: Sequence[Sequence[float]]) -> dict[str, Any] | None:
    """Welch's analysis of variance (1951): all groups together, each with a spread of its own. None where one has none."""
    count, middles = len(groups), [mean(own) for own in groups]
    squares = [_squares(own) for own in groups]
    if any(left <= (ROUNDING * max(map(abs, own))) ** 2 for own, left in zip(groups, squares, strict=True)):
        return None
    weights = [len(own) * (len(own) - 1) / left for own, left in zip(groups, squares, strict=True)]
    whole = math.fsum(weights)
    grand = math.fsum(weight * middle for weight, middle in zip(weights, middles, strict=True)) / whole
    rest = math.fsum((1 - weight / whole) ** 2 / (len(own) - 1) for own, weight in zip(groups, weights, strict=True))
    statistic = (math.fsum(weight * (middle - grand) ** 2 for weight, middle in zip(weights, middles, strict=True)) / (count - 1)
                 / (1 + 2 * (count - 2) / (count ** 2 - 1) * rest))
    return _omnibus("Welch ANOVA", statistic, count - 1, (count ** 2 - 1) / (3 * rest), selection="chosen by the researcher", p_value_method="Welch F approximation")


def _omnibus(method: str, statistic: float, between: int, freedom: float, **settings) -> dict[str, Any]:
    return {"method": method, "statistic": kept(statistic), "p_value": kept(float(stats.f.sf(statistic, between, freedom))), "correction_family": None,
            "multiplicity": "one test over all groups; separate from the chosen contrasts",
            "method_settings": _settings(**{"p_value_method": "F distribution", **settings}, degrees_of_freedom_numerator=between, degrees_of_freedom_denominator=kept(freedom))}


def _together(figure: _Figure, least: int) -> tuple[dict[str, Any] | None, str | None, str | None, list[Unit]]:
    """One test of all groups with three values or more (where fewer than three groups have as many, of those with two), its name,
    why there is none, and its values. There is none, and nothing to say, where the groups are not all compared in one way and with
    one spread."""
    core = next((own for enough in (UNITS_FOR_P, 2) if len(own := [group for group, units in figure.of.items() if len(units) >= enough]) > 2), [])
    pairs = [figure.compared(a, b) for a, b in combinations(core, 2)]
    if not pairs or any(own.why for own in pairs):
        return None, None, next((own.why for own in pairs if own.why), TOO_FEW), []
    within = pairs[0].within
    if (any(own.within != within or own.scale != figure.scale or figure.method == "automatic" and not {*core} <= {*own.spread} for own in pairs)
            or within and figure.method == "separate-variance"):
        return None, None, None, []
    test = {"rank": ("kruskal-wallis", "friedman"), "separate-variance": ("welch-anova", "")}.get(figure.method, ("anova", "block-anova"))[within]
    values = {group: figure.of[group] for group in core}
    if figure.method == "automatic":
        spread = tuple(group for group in figure.of if group in core or all(group in own.spread for own in pairs))
        model = figure.model(replace(pairs[0], spread=spread))
        if not model.joins(*core):
            return None, None, None, []
        telling = {(group, run) for group, run, _ in model.rows}
        values = {group: [unit for unit in own if not within or (group, unit.block) in telling] for group, own in values.items()}
    elif within:
        runs = set.intersection(*(set(figure.runs[group]) for group in core))
        values = {group: [figure.runs[group][run] for run in sorted(runs, key=str)] for group in core}
    size, numbers = min(map(len, values.values())), [[SCALES[figure.scale](unit.value) for unit in own] for own in values.values()]
    found: dict[str, Any] | None = None
    if figure.method == "automatic":
        if not model.flat:
            found = _omnibus("randomised-block ANOVA" if within else "one-way ANOVA", model.together(core), len(core) - 1, float(model.freedom),
                             residual_groups=[group for group in spread if group in model.effects], blocks="experiments" if within else None)
    elif size > 1:
        try:
            found = _welch_anova(numbers) if test == "welch-anova" else friedman_common_blocks(numbers) if within else omnibus_common_units(numbers, test)
        except ValueError as error:
            if str(error) not in NOTHING_TO_TEST:
                raise
    state = None if found is not None and size >= least else TOO_FEW if size < least else NO_VARIATION
    if found is not None:
        found.update(group_sizes=list(map(len, numbers)), conditions=core)
        found["method_settings"]["scale"] = figure.scale
    return found, test, state, [unit for own in values.values() for unit in own]


# ---- The comparisons of one request ----

@dataclass(frozen=True)
class Difference:
    """What a wanted difference says: how it is compared, its size on the scale of the comparison, and its test."""
    own: Compared
    # None where the two are not compared.
    estimate: float | None
    row: dict[str, Any] | None
    # Why it has no P value, and how many more experiments would give one.
    state: str | None = None
    needed: int = 0


def compare_units(units: Sequence[Unit], groups: Sequence[str], *, contrasts: Sequence[Sequence[str]] = (), method: str = "automatic", least: int = UNITS_FOR_P,
                  taken: Taken | None = None, scale: str = "plain") -> dict[str, Any]:
    """What these values say about the groups: the tests, or why there are none, and what the figure shows.

    ``contrasts``: the pairs [a, b] whose difference a − b is wanted. ``least``: the smallest number of experiments or animals that a
    group with a P value has. ``taken``: what the files record about the images. ``scale``: the one on which these values spread alike.

    ``differences`` of the answer holds every wanted difference of two groups that have values, ``omnibus`` the test of all groups
    (without one, ``omnibus_state`` says why, or nothing where the question does not arise). ``shown``: the values of every group
    that count, because a comparison rests on them; in a group without one all. ``joined``: the groups whose experiments join them in
    the figure. ``taken``: what is said about how the images were taken. ``from_two``: whether two values would give more P values.
    All of it is in the order of the groups and the units."""
    keys = Counter((unit.group, unit.block if unit.block is not None else unit.unit) for unit in units)
    if max(keys.values(), default=1) > 1 or any(unit.group not in groups or not math.isfinite(unit.value) for unit in units):
        raise ValueError("comparison_units_invalid")
    figure = _Figure(units, groups, taken or Taken(), method, scale)
    wanted, present, from_two = [(a, b) for a, b in contrasts if a in figure.of and b in figure.of], list(figure.of), False
    found: dict[tuple[str, str], Difference] = {}
    for a, b in wanted:
        own = figure.compared(a, b)
        row = None if own.why or own.size < 2 else _rank_test(own) if method == "rank" else _t_test(figure, own)
        state = own.why or (TOO_FEW if own.size < least else NO_VARIATION if row is None else None)
        from_two = from_two or row is not None and state == TOO_FEW
        found[a, b] = Difference(own, None if own.why else kept(figure.estimate(own)), None if state or row is None else
                                 {"group_a": a, "group_b": b, **row, "n_a": len(own.first), "n_b": len(own.second), "n_unit": "independent experiments or animals"},
                                 state, max(1, least - own.size) if state == TOO_FEW else 0)
    omnibus, test, state, values = _together(figure, least) if len(present) > 2 else (None, None, None, [])
    from_two = from_two or omnibus is not None and state == TOO_FEW
    rows = [own.row for own in found.values() if own.row is not None]
    apply_holm(rows, FAMILY)
    compared, counted = [own.own for own in found.values() if own.own.why is None], set(values)
    counted.update(unit for own in compared for unit in (*own.first, *own.second))
    tested = {unit for own in found.values() if own.row is not None for unit in (*own.own.first, *own.own.second)} | (counted & set(values) if state is None and omnibus else set())
    within = any(own.within for own in compared) or test is not None and test.startswith(("block", "friedman")) if compared or test else bool(figure.shared)
    reasons = [*(own.state for own in found.values() if own.state), *(TOO_FEW for _ in range(len(contrasts) - len(wanted))), *([state] if state else [])]
    reason = None if tested else "one_group" if len(present) < 2 else next(
        (code for code in (TOO_FEW, *(own for own in reasons if own != NO_VARIATION), NO_VARIATION) if code in reasons), "none_chosen")
    return {
        "kind": "paired" if within else "independent", "differences": found, "comparisons": rows, "omnibus": omnibus if state is None else None, "omnibus_test": test if state is None and omnibus else None,
        "omnibus_state": state, "reason": reason, "from_two": from_two,
        # The groups whose equal values alone leave no test of all with a spread for each.
        "flat": [group for group, own in figure.of.items() if state == NO_VARIATION and len({unit.value for unit in own}) == 1],
        "shown": {group: [unit for unit in own if unit in counted] or own for group, own in figure.of.items()}, "tested": tested,
        "joined": [group for group, own in figure.runs.items() if within and figure.shared & own.keys()],
        "left_out": [{"condition": group, "units": count, "needed": least - count} for group in groups if (count := len(figure.of.get(group, ()))) < least],
        "taken": differences(figure.taken, figure.of, figure.compared, wanted or [(group, present[0]) for group in present[1:]])}
