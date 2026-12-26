"""What docs/methods.md, "Group comparison 3.0.0", says of an experiment, worked out a second time for the tests of it.

Nothing of the product is used: the t tests are those of SciPy, the test of all groups that of statsmodels, or within experiments the
one that follows from the covariances of orthonormal contrasts. The product adds the same up by hand, so a fault in one does not
repeat in the other."""
from collections import Counter
from fractions import Fraction
from itertools import combinations, product
from types import SimpleNamespace

import numpy as np
from scipy import linalg, stats
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.oneway import anova_oneway

CHANGES = {"log": np.log, "arcsine": lambda values: np.arcsin(np.sqrt(values)), "plain": np.asarray}
BITS, OTHERS = "storage_differs", ("settings_differ", "pixel_sizes_differ")


def exact(numbers, within):
    """The P value of ranks by counting: of all signs of the changes, or of all ways to divide the values, as many as lie as far out."""
    first, second = map(np.asarray, numbers)
    if within:
        ranks = stats.rankdata(np.abs(changes := (first - second)[first != second]))
        sums, own = np.array(list(product((0, 1), repeat=len(ranks)))) @ ranks, ranks[changes > 0].sum()
    else:
        ranks = stats.rankdata([*first, *second])
        sums, own = np.array([sum(chosen) for chosen in combinations(ranks, len(first))]), ranks[:len(first)].sum()
    return min(1.0, 2 * min(np.mean(sums <= own + 1e-9), np.mean(sums >= own - 1e-9)))


def blocks(numbers):
    """All groups together within experiments: the F test with Greenhouse and Geisser's epsilon, from the covariances of orthonormal
    contrasts between the groups."""
    contrasts = linalg.helmert(len(numbers)) @ np.asarray(numbers)
    runs, spread = contrasts.shape[1], np.atleast_2d(np.cov(contrasts))
    statistic, epsilon = runs * np.sum(contrasts.mean(axis=1) ** 2) / np.trace(spread), np.trace(spread) ** 2 / np.sum(np.linalg.eigvalsh(spread) ** 2)
    return SimpleNamespace(statistic=statistic, pvalue=stats.f.sf(statistic, epsilon, epsilon * (runs - 1)))


def moments(rate, whole, scale):
    """How far values counted over ``whole`` lie from their rate on average, and their variance, by summing all that can happen."""
    if scale == "plain":
        return 0.0, rate / whole
    law = stats.binom(int(whole), rate) if scale == "arcsine" else stats.poisson(rate * whole)
    if law.var() == 0:
        return 0.0, 0.0
    events = np.arange(int(max(scale == "log", law.mean() - 14 * law.std() - 40)), int(law.mean() + 14 * law.std() + 40))
    events = events[events <= whole] if scale == "arcsine" else events
    values, chances = CHANGES[scale](events / whole) - CHANGES[scale](rate), law.pmf(events)
    middle = np.average(values, weights=chances)
    return float(middle), float(np.average((values - middle) ** 2, weights=chances))


def near_zero(values):
    return min(values) <= 0 or min(values) < np.mean(values) / 10


class Rules:
    """``units``: values with ``group``, ``unit``, ``value`` and ``block`` (the run, or None). ``images``: {(group, unit): images}.
    ``ways``: for every respect the ways in which images can differ, each {image: what it was taken with}. ``raw``: whether the values
    are brightnesses as the file holds them."""

    def __init__(self, units, groups, *, scale, method="automatic", least=3, images=None, ways=None, raw=True):
        self.scale, self.method, self.least, self.images, self.ways = scale, method, least, images or {}, ways or {}
        self.raw = raw
        self.of = {group: own for group in groups if (own := [unit for unit in units if unit.group == group])}
        self.zero = {group for group, own in self.of.items() if scale == "log" and near_zero([unit.value for unit in own])}
        held = Counter(unit.block for unit in units if unit.block is not None)
        self.shared = {run for run, count in held.items() if count > 1}
        self.pairs = {}

    # ---- How the images were taken ----

    def kinds(self, codes, units):
        """What the images of every value were taken with, all settings together: {combination: part of its images}, None without any
        record. A combination of which a file records only some settings is the most frequent full one that it does not contradict."""
        ways = [way for code in codes for way in self.ways.get(code, ())]
        taken = {image: tuple(way.get(image) for way in ways) for unit in units for image in self.images.get((unit.group, unit.unit), ())}
        full = Counter(key for key in taken.values() if None not in key)
        ranked = sorted(full, key=lambda key: [-full[key], *map(repr, key)])
        found = []
        for unit in units:
            keys = [taken[image] for image in self.images.get((unit.group, unit.unit), ()) if {*taken[image]} - {None}]
            keys = [next((other for other in ranked if all(value in (None, of) for value, of in zip(key, other, strict=True))), key) for key in keys]
            found.append({key: Fraction(keys.count(key), len(keys)) for key in keys} or None)
        return found

    def bits(self, own):
        """Whether the files have the same bits in every run, and for brightnesses in all of them."""
        units = [*own.first, *own.second]
        places = [units] if self.raw and not own.within else [[unit for unit in units if unit is one or None is not unit.block == one.block] for one in units]
        return all(len({key for kind in self.kinds([BITS], place) if kind for key in kind}) < 2 for place in places)

    def apart(self, codes, own):
        """The runs, of those that hold both, whose two values were not taken with the same settings."""
        return {a.block for a, b in zip(own.first, own.second, strict=True) if None not in (found := self.kinds(codes, [a, b])) and found[0] != found[1]}

    def surplus(self, own):
        """As independent: how many values of a group were taken in ways in which fewer of the other were, and whether all were. Of the
        group with more values that were not taken as most of all were."""
        kinds = [None if kind is None else tuple(sorted(kind.items(), key=repr)) for kind in self.kinds(OTHERS, [*own.first, *own.second])]
        a, b = ([kind for kind in side if kind is not None] for side in (kinds[:len(own.first)], kinds[len(own.first):]))
        if not a or not b:
            return 0, False
        most, found = max((a + b).count(kind) for kind in a + b), []
        for usual in {kind for kind in a + b if (a + b).count(kind) == most}:
            one, two = sorted((a, b), key=lambda own: (Fraction(len(own) - own.count(usual), len(own)), len(own)), reverse=True)
            found.append(sum(max(Fraction(0), one.count(kind) - Fraction(len(one) * two.count(kind), len(two))) for kind in {*one}))
        return max(found), not {*a} & {*b}

    def refused(self, own):
        """Other bits; or other settings in more than one of the runs compared (as independent: of the values), or in all of them."""
        if not self.bits(own):
            return BITS
        count, every = (len(runs := self.apart(OTHERS, own)), len(runs) == len(own.first)) if own.within else self.surplus(own)
        if count <= 1 and not every:
            return None
        named = [code for code in OTHERS if (self.apart([code], own) if own.within else len({repr(sorted(kind.items(), key=repr)) for kind in self.kinds([code], [*own.first, *own.second]) if kind}) > 1)]
        return [*named, *(code for code in OTHERS if self.ways.get(code))][0]

    # ---- What is compared with what ----

    def pair(self, a, b):
        if (a, b) not in self.pairs:
            self.pairs[a, b] = self._pair(a, b)
        return self.pairs[a, b]

    def _pair(self, a, b):
        runs = [{unit.block: unit for unit in self.of[group] if unit.block is not None} for group in (a, b)]
        both, refused = [run for run in runs[0] if run in runs[1]], []
        for enough in (3, 2, 1):
            if len(both) >= enough:
                return self.direct([runs[0][run] for run in both], [runs[1][run] for run in both], True)
            if enough > 1 and self.method == "automatic" and not {a, b} & self.zero:
                joined = [own for third in self.of if third not in self.zero | {a, b} and (own := self.joined(a, b, third, enough))]
                if joined:
                    return self.tested(sorted(joined, key=lambda own: (-min(map(len, own.numbers)), -sum(map(len, own.numbers))))[0])
            if min(len(self.of[a]), len(self.of[b])) >= enough:
                found = self.direct(self.of[a], self.of[b], False)
                if found.why is None:
                    return found
                refused.append(found)
        return refused[0]

    def direct(self, first, second, within):
        a, b = first[0].group, second[0].group
        scale = "plain" if {a, b} & self.zero else self.scale
        numbers = [CHANGES[scale]([unit.value for unit in own]) for own in (first, second)]
        own = SimpleNamespace(a=a, b=b, first=first, second=second, within=within, scale=scale, through=None, numbers=numbers, estimate=float(np.mean(numbers[0]) - np.mean(numbers[1])))
        own.why = self.refused(own)
        return self.tested(own)

    def joined(self, a, b, third, enough):
        """Both groups by their changes from a third one, in all the runs that each shares with it, if both were taken alike in
        every one of these runs."""
        by, sides, numbers = {unit.block: unit for unit in self.of[third]}, [], []
        for group in (a, b):
            side = [unit for unit in self.of[group] if unit.block is not None and unit.block in by]
            beside = SimpleNamespace(first=side, second=[by[unit.block] for unit in side], within=True)
            if len(side) < enough or not self.bits(beside) or self.apart(OTHERS, beside):
                return None
            sides.append(side)
            numbers.append(np.array([float(CHANGES[self.scale](unit.value) - CHANGES[self.scale](by[unit.block].value)) for unit in side]))
        beside = [[by[unit.block] for unit in side] for side in sides]
        return SimpleNamespace(a=a, b=b, beside=beside, first=sides[0], second=sides[1], within=True, scale=self.scale, through=third, numbers=numbers, why=None,
                               estimate=float(np.mean(numbers[0]) - np.mean(numbers[1])))

    def tested(self, own):
        """Adds the test: ``p`` is None where the two are not compared, or nothing is left to test the difference against."""
        own.test = own.p = own.statistic = own.freedom = own.low = own.high = None
        own.size = min(len(own.first), len(own.second))
        if own.why or own.size < 2:
            return own
        if self.method == "rank":
            own.test = "wilcoxon" if own.within else "mann-whitney-u"
            if not own.within or np.any(own.numbers[0] != own.numbers[1]):
                own.p = float(exact(own.numbers, own.within))
            return self.counted(own)
        paired = own.within and not own.through
        own.test = "paired-t" if paired else "joined-welch-t" if own.through else "welch-t"
        level = max(abs(CHANGES[own.scale](unit.value)) for unit in (*own.first, *own.second))
        if max(np.ptp(numbers) for numbers in ([own.numbers[0] - own.numbers[1]] if paired else own.numbers)) > 1e-11 * level:
            test = stats.ttest_rel(*own.numbers) if paired else stats.ttest_ind(*own.numbers, equal_var=False)
            own.p, own.statistic, own.freedom, (own.low, own.high) = float(test.pvalue), float(test.statistic), float(test.df), test.confidence_interval()
        return self.counted(own)

    def counted(self, own):
        """P not smaller, and the interval not wider on neither side, than chance in counting the cells gives where the two groups have one
        rate: within runs one in each, else one in all, and a third group its own."""
        units = [*own.first, *own.second, *(unit for side in getattr(own, "beside", ()) for unit in side)]
        if own.p is None or any(getattr(unit, "counted", None) is None for unit in units):
            return own
        def rate(some):
            return sum(unit.counted[0] for unit in some) / sum(unit.counted[1] for unit in some)
        away, variance = 0.0, 0.0
        for sign, side, other in ((1, own.first, own.second), (-1, own.second, own.first)):
            for place, unit in enumerate(side):
                off, spread = moments(rate([unit, other[place]] if own.within and not own.through else [*own.first, *own.second]), unit.counted[1], own.scale)
                away, variance = away + sign * off / len(side), variance + spread / len(side) ** 2
        for sign, side in zip((-1, 1), own.beside, strict=True) if own.through else ():
            for unit in side:
                off, spread = moments(rate([*own.beside[0], *own.beside[1]]), unit.counted[1], own.scale)
                away, variance = away + sign * off / len(side), variance + spread / len(side) ** 2
        normal = stats.norm(0, variance ** .5 or 1e-300)
        own.p = max(own.p, float(min(1, 2 * normal.sf(max(0, abs(own.estimate) - abs(away))))))
        if own.low is not None:
            half = abs(away) + normal.ppf(.975)
            own.low, own.high = min(own.low, own.estimate - half), max(own.high, own.estimate + half)
        return own

    # ---- All groups, and all differences ----

    def together(self):
        """The test of all groups: ``groups`` and ``p`` (of ranks: the ``statistic``), None where the question does not arise or the groups are not all compared
        in one way; ``values``: those that it rests on."""
        nothing = SimpleNamespace(groups=None, core=(), p=None, statistic=None, values=set(), test=None)
        core = next((own for enough in (3, 2) if len(own := [group for group, units in self.of.items() if len(units) >= enough]) > 2), None)
        if core is None:
            return nothing
        pairs = [self.pair(a, b) for a, b in combinations(core, 2)]
        within = pairs[0].within
        if any(own.why or own.through or own.within != within or own.scale != self.scale for own in pairs):
            return nothing
        units, p, statistic = {group: self.of[group] for group in core}, None, None
        if within:
            full = set.intersection(*({unit.block for unit in own} - {None} for own in units.values()))
            units = {group: sorted((unit for unit in own if unit.block in full), key=lambda unit: str(unit.block)) for group, own in units.items()}
        numbers = [CHANGES[self.scale]([unit.value for unit in own]) for own in units.values()]
        test = ("friedman" if within else "kruskal-wallis") if self.method == "rank" else "block-anova" if within else "brown-forsythe"
        if min(map(len, numbers)) > 1:
            # Within runs the changes between the groups have to spread, as independent the values of any group.
            spread = np.ptp(np.array(numbers) - np.array(numbers).mean(axis=0), axis=1).max() if within else max(map(np.ptp, numbers))
            if spread > 1e-9 if self.method == "automatic" else np.ptp(np.concatenate(numbers)) > 1e-9:
                own = (blocks(numbers) if within else anova_oneway(numbers, use_var="bf")) if self.method == "automatic" else (stats.friedmanchisquare if within else stats.kruskal)(*numbers)
                p, statistic = float(own.pvalue), float(own.statistic)
                p = max(p, self.counted_together([*units.values()], numbers, within))
        given = p is not None and min(map(len, units.values())) >= self.least
        return SimpleNamespace(groups=core if given else None, core=core, p=p if given else None, statistic=statistic, test=test,
                               values={unit for own in units.values() for unit in own})

    def counted_together(self, groups, numbers, within):
        """The chi-squared test of one rate for all groups (in each run, or in all values), with the errors of counting alone."""
        if any(getattr(unit, "counted", None) is None for own in groups for unit in own):
            return 0.0
        away, variance = np.zeros(len(groups)), np.zeros(len(groups))
        for place, own in enumerate(groups):
            for index, unit in enumerate(own):
                like = [other[index] for other in groups] if within else [unit for other in groups for unit in other]
                off, spread = moments(sum(one.counted[0] for one in like) / sum(one.counted[1] for one in like), unit.counted[1], self.scale)
                away[place], variance[place] = away[place] + off / len(own), variance[place] + spread / len(own) ** 2
        if not variance.all():
            return 1.0
        middles = np.array([np.mean(own) for own in numbers])
        beyond = np.maximum(0, np.abs(middles - np.average(middles, weights=1 / variance)) - np.abs(away))
        return float(stats.chi2.sf(np.sum(beyond ** 2 / variance), len(groups) - 1))

    def answer(self, wanted):
        """Every wanted difference with its P value where it has one (``holm``: adjusted for their number), the test of all, and
        the values that are drawn full."""
        found = {(a, b): self.pair(a, b) for a, b in wanted if a in self.of and b in self.of}
        given = [own for own in found.values() if own.p is not None and own.size >= self.least]
        for own, holm in zip(given, multipletests([own.p for own in given], method="holm")[1] if given else (), strict=True):
            own.holm = float(holm)
        whole = self.together()
        used = whole.values | {unit for own in found.values() if own.why is None for unit in (*own.first, *own.second)}
        full = {group: [unit for unit in own if unit in used] or own for group, own in self.of.items()}
        return SimpleNamespace(differences=found, given={(own.a, own.b): own for own in given}, together=whole, full=full)


def size(own, metric="amount"):
    """A difference as it is read: its kind, and the value with the ends of its interval (None without a test)."""
    ends = [own.estimate, own.low, own.high]
    second = [unit.value for unit in own.second]
    if own.scale == "log":
        ratios = [None if end is None else float(np.exp(end)) for end in ends]
        return ("times", ratios) if ratios[0] >= 2 else ("percent", [None if ratio is None else 100 * ratio - 100 for ratio in ratios])
    assert own.scale == "plain" and metric == "amount"
    return ("plain", ends) if near_zero(second) else ("percent", [None if end is None else 100 * end / np.mean(second) for end in ends])
