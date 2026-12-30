"""Groups compared over independent experiments or animals (region comparison 3.0.0): what is compared with what, and how.

All cells of one experiment (of one animal) make one value, and only these values are tested, so more cells or images never
raise n. ``compare_units`` makes one record of every comparison (``Compared``); tests, n, sizes and sentences are read from it.

1. Two groups are compared within the experiments that hold both, from three on. Where fewer hold both, another group can join
   them (the control, beside each of them on its own days). Else all their values are compared as independent. Then the same from two.
2. Values are compared on a scale on which they spread alike at every level: amounts by their logarithms (a difference is a
   ratio), proportions of cells by the arcsine of their square root. A group near zero (``near_zero``) has no ratios: it is
   compared by the plain values.
3. Every difference is judged by the spread of its own values: a paired t test of the changes within the experiments, or a Welch
   t test. Beside joining two others, a further group changes no P value but by the adjustment for their number.
4. No proportion and no number of cells is taken for more precise than chance in counting allows (counting_error.py).
5. A P value needs three experiments, or two when this is asked for. Asking adds P values and changes nothing else.

So a further group can join two others; it never changes which values are compared. Definitions and simulations: docs/methods.md,
"Group comparison 3.0.0". Sums are exact, and numbers are kept with twelve digits, because the last digits of logarithms and of
P values depend on the processor."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import combinations
from typing import Any

import scipy
from scipy import stats

from . import counting_error as counting
from .common_unit_inference import compare_common_units, friedman_common_blocks, omnibus_common_units
from .experiment_comparison_images import Taken, differences, shifts
from .older_results import types_of_images
from .unit_inference import apply_holm

VERSION = "1.0.0"
AGGREGATION = "unit-mean-of-observations-v1"
FAMILY = "chosen-contrasts"
# A P value needs three independent experiments or animals in a group; the researcher can ask for it from two.
UNITS_FOR_P = 3
# A group is near zero when one of its values is this many times smaller than its mean.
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
    # Of a proportion or a number of cells: the positive cells, or the cells, and what they are counted over.
    counted: counting.Count | None = None


@dataclass(frozen=True)
class Compared:
    """How two groups are compared: the one record that everything else reads."""
    first: Sequence[Unit]
    second: Sequence[Unit]
    # Within the experiments, in the same order; or as independent.
    within: bool
    scale: str
    # The values of a third group that joins the two where too few experiments hold both: those beside the first, and beside the second.
    beside: tuple[Sequence[Unit], Sequence[Unit]] | None = None
    # The respect in which the two were taken differently, so that they are not compared.
    why: str | None = None

    @property
    def size(self) -> int:
        return min(len(self.first), len(self.second))

    @property
    def through(self) -> str | None:
        """The group that joins the two."""
        return self.beside[0][0].group if self.beside else None

    def samples(self) -> list[list[float]]:
        """The numbers that the difference and its t test rest on: the changes within the experiments, or the values of both groups,
        or through a third group the changes from it to the first and to the second."""
        change = SCALES[self.scale]
        first, second = ([change(unit.value) for unit in side] for side in (self.first, self.second))
        if self.beside:
            return [[value - change(unit.value) for value, unit in zip(side, third, strict=True)] for side, third in zip((first, second), self.beside, strict=True)]
        return [[a - b for a, b in zip(first, second, strict=True)]] if self.within else [first, second]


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


# ---- What is compared with what ----

class _Figure:
    """All values of a figure, and how any two of its groups are compared."""

    def __init__(self, units: Sequence[Unit], groups: Sequence[str], taken: Taken, method: str, scale: str):
        self.taken, self.method, self.scale = taken, method, scale
        self.of = {group: own for group in groups if (own := [unit for unit in units if unit.group == group])}
        self.runs = {group: {unit.block: unit for unit in own if unit.block is not None} for group, own in self.of.items()}
        held = Counter(run for own in self.runs.values() for run in own)
        self.shared = {run for run, count in held.items() if count > 1}
        self._zero = {group for group, own in self.of.items() if scale == "log" and self._near_zero(own)}
        self._found: dict[tuple[str, str], Compared] = {}

    def _near_zero(self, own: Sequence[Unit]) -> bool:
        """Whether a group is near zero, among the values that can stand beside each other: an image of fractions, such as one divided by
        its largest value, is not nearly dark beside one of 16 bits."""
        if self.taken.on_one_scale(own):
            return near_zero([unit.value for unit in own])
        scales = defaultdict[frozenset[Any], list[float]](list)
        for unit in own:
            scales[self.taken.types(unit)].append(unit.value)
        return any(map(near_zero, scales.values()))

    def _record(self, first: Sequence[Unit], second: Sequence[Unit], within: bool) -> Compared:
        own = Compared(first, second, within, "plain" if self._zero & {first[0].group, second[0].group} else self.scale)
        return replace(own, why=self.taken.why_not(first, second, within, ratios=own.scale != "plain"))

    def _through(self, a: str, b: str, enough: int) -> Compared | None:
        """Two groups of which too few experiments hold both, joined by the group that most experiments of each hold as well, taken
        alike; of equal ones the first of the figure."""
        found: list[Compared] = []
        for third in self.of if self.method == "automatic" and not self._zero & {a, b} else ():
            if third in self._zero | {a, b}:
                continue
            sides = [[(unit, self.runs[third][run]) for run, unit in self.runs[group].items() if run in self.runs[third]] for group in (a, b)]
            if min(map(len, sides)) >= enough and all(self.taken.joins([own for own, _ in side], [other for _, other in side]) for side in sides):
                (first, left), (second, right) = (tuple(zip(*side, strict=True)) for side in sides)
                if types_of_images() and not self.taken.on_one_threshold([*first, *left, *second, *right], True):
                    continue
                found.append(Compared(first, second, True, self.scale, (left, right)))
        return max(found, key=lambda own: (own.size, len(own.first) + len(own.second)), default=None)

    def compared(self, a: str, b: str) -> Compared:
        if (a, b) not in self._found:
            self._found[a, b] = self._decided(a, b)
        return self._found[a, b]

    def _decided(self, a: str, b: str) -> Compared:
        """The first of these that has three values in both groups, else two, else one: the experiments that hold both, those of
        two groups that a third joins, all values as independent."""
        both = [run for run in self.runs[a] if run in self.runs[b]]
        refused: list[Compared] = []
        for enough in (UNITS_FOR_P, 2, 1):
            if len(both) >= enough:
                return self._record([self.runs[a][run] for run in both], [self.runs[b][run] for run in both], True)
            if enough > 1 and self.shared and (joined := self._through(a, b, enough)) is not None:
                return joined
            if not refused and min(len(self.of[a]), len(self.of[b])) >= enough:
                own = self._record(self.of[a], self.of[b], False)
                if own.why is None:
                    return own
                refused.append(own)  # Fewer experiments that hold both can still have been taken alike.
        return refused[0]


# ---- The tests ----

def kept(value: float) -> float:
    """A number with the digits that are the same on every processor."""
    return float(f"{value:.12g}")


def _estimate(own: Compared) -> float:
    """The difference on the scale of the comparison: that of the means, which within the experiments that hold both groups is the
    mean of their changes, and through a third group the difference of two such means."""
    first, *second = map(mean, own.samples())
    return first - math.fsum(second)


def _settings(**kwargs) -> dict[str, Any]:
    return {"inference_version": VERSION, "scipy_version": scipy.__version__, "alternative": "two-sided",
            "selection": "by the shape of the experiment; no pretest and no choice by p value", **kwargs}


def _chance(own: Compared) -> list[tuple[float, float]]:
    """What chance in counting alone does to a difference (``counting.difference``); empty where nothing was counted. Once as if the two
    groups had one rate in common (within the experiments one in each), and once with the rate of each group: where they differ, the
    smaller number is known less well than the common one says."""
    sides = [own.first, own.second, *(own.beside or ())[::-1]]
    if any(unit.counted is None or not unit.counted[1] for side in sides for unit in side):
        return []
    counts = [[unit.counted for unit in side if unit.counted is not None] for side in sides]
    third = [counting.common([*counts[2], *counts[3]])] * 2 if own.beside else []
    if own.within and not own.beside:
        both = [counting.common(pair) for pair in zip(*counts, strict=True)]
        alike = [both, both]
    else:
        both = [counting.common([*counts[0], *counts[1]])]
        alike = [both * len(counts[0]), both * len(counts[1])]
    apart = [[counting.own_rate(side, share=own.scale == "arcsine")] * len(side) for side in counts[:2]]
    return [counting.difference([((-1) ** place / len(side), rate, count) for place, (side, some) in enumerate(zip(counts, [*rates, *([rate] * len(side) for rate, side in zip(third, counts[2:], strict=True))], strict=True))
                                 for count, rate in zip(side, some, strict=True)], own.scale) for rates in (alike, apart)]


def _not_below_chance(own: Compared, row: dict[str, Any]) -> dict[str, Any]:
    """The answer of a test with a P value not smaller, and an interval not narrower, than chance in counting the cells allows."""
    if not (chances := _chance(own)):
        return row
    estimate, settings = _estimate(own), row["method_settings"]
    half = max(counting.half_width(*chance) for chance in chances)
    if row["ci_low"] is not None and half > (row["ci_high"] - row["ci_low"]) / 2:
        row.update(ci_low=kept(estimate - half), ci_high=kept(estimate + half))
    floor, (away, error) = max((counting.p_value(estimate, *chance), chance) for chance in chances)
    settings["chance_in_counting"] = "gives the P value" if floor > row["p_value"] else "would give a smaller P value"
    if floor > row["p_value"]:
        # The row then says what gave its P value: how many standard errors of counting lie between the difference and no difference.
        beyond = max(abs(estimate) - away, 0.0)
        settings["p_value_method"] = "normal distribution"
        row.update(p_value=kept(floor), method="chance in counting the cells", statistic=kept(math.copysign(beyond / error, estimate) if error > 0 else 0.0),
                   standard_error=kept(error), degrees_of_freedom=None)
    return row


def _t_test(own: Compared) -> dict[str, Any] | None:
    """The t test of a difference with the spread of its own values, or None where they do not spread."""
    samples = own.samples()
    parts, level = [_squares(sample) / (len(sample) - 1) / len(sample) for sample in samples], max(abs(SCALES[own.scale](unit.value)) for unit in (*own.first, *own.second))
    if math.fsum(parts) <= (ROUNDING * level) ** 2:
        return None
    estimate, error = _estimate(own), math.sqrt(math.fsum(parts))
    freedom = math.fsum(parts) ** 2 / math.fsum(part ** 2 / (len(sample) - 1) for part, sample in zip(parts, samples, strict=True))
    test = "joined-welch-t" if own.beside else "paired-t" if own.within else "welch-t"
    half = float(stats.t.ppf(.975, freedom)) * error
    return {"test": test, "estimate": kept(estimate), "ci_low": kept(estimate - half), "ci_high": kept(estimate + half), "standard_error": kept(error),
            "statistic": kept(estimate / error), "degrees_of_freedom": kept(freedom), "p_value": kept(float(2 * stats.t.sf(abs(estimate / error), freedom))),
            "alternative": "two-sided", "confidence_level": .95,
            "method": {"welch-t": "Welch t-test", "paired-t": "paired t-test", "joined-welch-t": "Welch t-test of the changes from a third group"}[test],
            "method_settings": _settings(p_value_method="Student t reference distribution", scale=own.scale)}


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
    return {**row, "p_value": kept(row["p_value"]), "test": test}


def _brown_forsythe(groups: Sequence[Sequence[float]]) -> tuple[float, float, float] | None:
    """The analysis of variance of Brown and Forsythe (1974), each group with a spread of its own, with both degrees of freedom of
    Mehrotra (1997): the statistic and these. None where no group spreads."""
    whole, grand = sum(map(len, groups)), mean(value for own in groups for value in own)
    spreads, shares = [_squares(own) / (len(own) - 1) for own in groups], [len(own) / whole for own in groups]
    rest = [(1 - share) * spread for share, spread in zip(shares, spreads, strict=True)]
    if math.fsum(rest) <= (ROUNDING * max(abs(value) for own in groups for value in own)) ** 2:
        return None
    between = math.fsum(len(own) * (mean(own) - grand) ** 2 for own in groups)
    pooled = math.fsum(share * spread for share, spread in zip(shares, spreads, strict=True))
    return (between / math.fsum(rest), math.fsum(rest) ** 2 / math.fsum([pooled ** 2, *((1 - 2 * share) * spread ** 2 for share, spread in zip(shares, spreads, strict=True))]),
            math.fsum(rest) ** 2 / math.fsum(part ** 2 / (len(own) - 1) for part, own in zip(rest, groups, strict=True)))


def _blocks(groups: Sequence[Sequence[float]]) -> tuple[float, float, float] | None:
    """The analysis of variance with the experiments as blocks, with the correction of Greenhouse and Geisser (1959) for changes
    that do not all spread alike: the statistic and both degrees of freedom. None where the changes do not spread."""
    count, runs = len(groups), len(groups[0])
    days, middles = [mean(own) for own in zip(*groups, strict=True)], [mean(own) for own in groups]
    grand = mean(middles)
    left = [[value - day - middle + grand for value, day in zip(own, days, strict=True)] for own, middle in zip(groups, middles, strict=True)]
    rest = math.fsum(value ** 2 for own in left for value in own)
    if rest <= (ROUNDING * max(abs(value) for own in groups for value in own)) ** 2 * count * runs:
        return None
    together = math.fsum(math.fsum(a * b for a, b in zip(one, other, strict=True)) ** 2 for one in left for other in left)
    between, part = runs * math.fsum((middle - grand) ** 2 for middle in middles), rest ** 2 / together
    return between / rest * (runs - 1), part, part * (runs - 1)


def _omnibus(method: str, statistic: float, between: float, freedom: float) -> dict[str, Any]:
    return {"method": method, "statistic": kept(statistic), "p_value": kept(float(stats.f.sf(statistic, between, freedom))), "correction_family": None,
            "multiplicity": "one test over all groups; separate from the chosen contrasts",
            "method_settings": _settings(p_value_method="F distribution", degrees_of_freedom_numerator=kept(between), degrees_of_freedom_denominator=kept(freedom))}


def _together(figure: _Figure, least: int) -> tuple[dict[str, Any] | None, str | None, str | None, list[Unit]]:
    """One test of all groups with three values or more (where fewer than three groups have as many, of those with two), its name,
    why there is none, and its values: within experiments those of the experiments that hold all of them. There is none, and nothing
    to say, where the groups are not all compared in one way, or some through a third."""
    core = next((own for enough in (UNITS_FOR_P, 2) if len(own := [group for group, units in figure.of.items() if len(units) >= enough]) > 2), [])
    pairs = [figure.compared(a, b) for a, b in combinations(core, 2)]
    if not pairs or any(own.why for own in pairs):
        return None, None, next((own.why for own in pairs if own.why), TOO_FEW), []
    within = pairs[0].within
    if any(own.within != within or own.beside or own.scale != figure.scale for own in pairs):
        return None, None, None, []
    test = {"rank": ("kruskal-wallis", "friedman")}.get(figure.method, ("brown-forsythe", "block-anova"))[within]
    values = {group: figure.of[group] for group in core}
    if within:
        runs = set.intersection(*(set(figure.runs[group]) for group in core))
        values = {group: [figure.runs[group][run] for run in sorted(runs, key=str)] for group in core}
    size, numbers = min(map(len, values.values())), [[SCALES[figure.scale](unit.value) for unit in own] for own in values.values()]
    found: dict[str, Any] | None = None
    if size > 1 and figure.method == "automatic":
        if answer := (_blocks if within else _brown_forsythe)(numbers):
            found = _omnibus("randomised-block ANOVA, Greenhouse–Geisser" if within else "Brown–Forsythe ANOVA", *answer)
    elif size > 1:
        try:
            found = friedman_common_blocks(numbers) if within else omnibus_common_units(numbers, test)
        except ValueError as error:
            if str(error) not in NOTHING_TO_TEST:
                raise
    state = None if found is not None and size >= least else TOO_FEW if size < least else NO_VARIATION
    if found is not None:
        counts = [[unit.counted for unit in own if unit.counted is not None and unit.counted[1]] for own in values.values()]
        if [*map(len, counts)] == [*map(len, numbers)]:
            rates = [counting.common(run) for run in zip(*counts, strict=True)] if within else [counting.common(count for own in counts for count in own)] * max(map(len, counts))
            squares, floor = counting.p_value_together([(mean(own), [*zip(rates, count, strict=False)]) for own, count in zip(numbers, counts, strict=True)], figure.scale)
            found["method_settings"]["chance_in_counting"] = "gives the P value" if floor > found["p_value"] else "would give a smaller P value"
            if floor > found["p_value"]:
                found.update(p_value=floor, method="chance in counting the cells", statistic=kept(squares))
                for name in [name for name in found["method_settings"] if name.startswith("degrees_of_freedom")]:
                    del found["method_settings"][name]
                found["method_settings"].update(p_value_method="chi-squared distribution", degrees_of_freedom=len(core) - 1)
        found.update(p_value=kept(found["p_value"]), group_sizes=list(map(len, numbers)), conditions=core)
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
        row = None if own.why or own.size < 2 else _rank_test(own) if method == "rank" else _t_test(own)
        row = row and _not_below_chance(own, row)
        state = own.why or (TOO_FEW if own.size < least else NO_VARIATION if row is None else None)
        from_two = from_two or row is not None and state == TOO_FEW
        found[a, b] = Difference(own, None if own.why else kept(_estimate(own)), None if state or row is None else
                                 {"group_a": a, "group_b": b, **row, "n_a": len(own.first), "n_b": len(own.second), "n_unit": "independent experiments or animals"},
                                 state, max(1, least - own.size) if state == TOO_FEW else 0)
    omnibus, test, state, values = _together(figure, least) if len(present) > 2 else (None, None, None, [])
    from_two = from_two or omnibus is not None and state == TOO_FEW
    rows = [own.row for own in found.values() if own.row is not None]
    apply_holm(rows, FAMILY)
    for row in rows:
        row["p_holm"] = kept(row["p_holm"])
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
        # The groups whose values are all equal, where this leaves no test of all of them.
        "flat": [group for group, own in figure.of.items() if state == NO_VARIATION and len({unit.value for unit in own}) == 1],
        "shown": {group: [unit for unit in own if unit in counted] or own for group, own in figure.of.items()}, "tested": tested,
        "joined": [group for group, own in figure.runs.items() if within and figure.shared & own.keys()],
        "left_out": [{"condition": group, "units": count, "needed": least - count} for group in groups if (count := len(figure.of.get(group, ()))) < least],
        "taken": differences(figure.taken, figure.of, figure.compared, wanted or [(group, present[0]) for group in present[1:]]),
        "shifts": shifts(figure.taken, figure.compared, wanted or [(group, present[0]) for group in present[1:]])}
