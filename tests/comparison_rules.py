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

    def shares(self, units, way):
        """The part of some values that was taken in each way: every value counts the same, and in it every image with a record."""
        known = [own for unit in units if (own := [way[image] for image in self.images[unit.group, unit.unit] if image in way])]
        return {kind: sum(Fraction(own.count(kind), len(own)) for own in known) / len(known) for kind in {kind for own in known for kind in own}}

    def alike(self, code, first, second):
        """What part of two sets of values was taken alike, in the way in which it is smallest. Numbers of bits are the same or not."""
        if code == BITS:
            return min((int(len(self.shares([*first, *second], way)) < 2) for way in self.ways.get(code, ())), default=1)
        both = [(self.shares(first, way), self.shares(second, way)) for way in self.ways.get(code, ())]
        return min((sum(min(part, b.get(kind, 0)) for kind, part in a.items()) for a, b in both if a and b), default=1)

    def parts(self, code, own):
        """``alike`` for every run of a comparison, or under the name "" for all its values."""
        if code == BITS and not own.within and not self.raw:
            # Only within an experiment have the values to come from files with the same bits.
            both = [*own.first, *own.second]
            return {"": min(self.alike(code, [unit for unit in both if unit is one or None is not unit.block == one.block], []) for one in both)}
        return ({a.block: self.alike(code, [a], [b]) for a, b in zip(own.first, own.second, strict=True)} if own.within
                else {"": self.alike(code, own.first, own.second)})

    def refused(self, own):
        """Other bits in any run that is compared; or less than half taken alike in every one of them."""
        for code in (BITS, *OTHERS):
            parts = self.parts(code, own).values()
            if min(parts) < 1 if code == BITS else max(parts) < Fraction(1, 2):
                return code
        return None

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
        """Both groups by their changes from a third one, in all the runs that each shares with it: taken at least half alike in every
        one of these runs, with the same bits."""
        by, sides, numbers = {unit.block: unit for unit in self.of[third]}, [], []
        for group in (a, b):
            side = [unit for unit in self.of[group] if unit.block is not None and unit.block in by]
            beside = SimpleNamespace(first=side, second=[by[unit.block] for unit in side], within=True)
            if len(side) < enough or any(min(self.parts(code, beside).values()) < limit for code, limit in ((BITS, 1), *((other, Fraction(1, 2)) for other in OTHERS))):
                return None
            sides.append(side)
            numbers.append(np.array([float(CHANGES[self.scale](unit.value) - CHANGES[self.scale](by[unit.block].value)) for unit in side]))
        return SimpleNamespace(a=a, b=b, first=sides[0], second=sides[1], within=True, scale=self.scale, through=third, numbers=numbers, why=None,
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
            return own
        paired = own.within and not own.through
        own.test = "paired-t" if paired else "joined-welch-t" if own.through else "welch-t"
        level = max(abs(CHANGES[own.scale](unit.value)) for unit in (*own.first, *own.second))
        if max(np.ptp(numbers) for numbers in ([own.numbers[0] - own.numbers[1]] if paired else own.numbers)) > 1e-11 * level:
            test = stats.ttest_rel(*own.numbers) if paired else stats.ttest_ind(*own.numbers, equal_var=False)
            own.p, own.statistic, own.freedom, (own.low, own.high) = float(test.pvalue), float(test.statistic), float(test.df), test.confidence_interval()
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
        if any(own.why or own.within != within or own.scale != self.scale for own in pairs):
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
        given = p is not None and min(map(len, units.values())) >= self.least
        return SimpleNamespace(groups=core if given else None, core=core, p=p if given else None, statistic=statistic, test=test,
                               values={unit for own in units.values() for unit in own})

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
