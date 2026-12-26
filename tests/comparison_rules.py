"""What docs/methods.md, "Group comparison 3.0.0", says of an experiment, worked out a second time for the tests of it.

Nothing of the product is used: least squares are those of numpy on a design matrix that is written out, the tests those of SciPy
and statsmodels. The product solves the same equations by hand and with other sums, so a fault in one does not repeat in the other."""
from collections import Counter
from fractions import Fraction
from itertools import combinations, product
from types import SimpleNamespace

import numpy as np
from scipy import stats
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.oneway import anova_oneway

CHANGES = {"log": np.log, "arcsine": lambda values: np.arcsin(np.sqrt(values)), "plain": np.asarray}
BITS, OTHERS = "storage_differs", ("settings_differ", "pixel_sizes_differ")


def telling(rows):
    """Values (group, run, number) whose run holds another group, of groups with two such values."""
    while True:
        groups = Counter(group for group, *_ in rows)
        left = [row for row in rows if groups[row[0]] > 1]
        held = Counter(run for _, run, _ in left)
        left = [row for row in left if held[row[1]] > 1]
        if len(left) == len(rows):
            return rows
        rows = left


def fitted(rows):
    """number = group + run: the columns of the groups, the matrix, the effects, what is left, and its degrees of freedom."""
    groups, held = sorted({group for group, *_ in rows}), sorted({str(run) for _, run, _ in rows})
    matrix = np.array([[group == own for own in groups] + [str(run) == own for own in held] for group, run, _ in rows], float)
    numbers = np.array([number for *_, number in rows])
    effects, _, rank, _ = np.linalg.lstsq(matrix, numbers, rcond=None)
    left = numbers - matrix @ effects
    return SimpleNamespace(groups=groups, matrix=matrix, effects=effects, left=float(left @ left), freedom=len(rows) - int(rank), level=np.abs(numbers).max())


def reach(rows, start):
    """The groups that shared runs join with this one, also through others."""
    found = {start} & {group for group, *_ in rows}
    while True:
        runs = {run for group, run, _ in rows if group in found}
        more = {group for group, run, _ in rows if run in runs}
        if more == found:
            return found
        found = more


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


def near_zero(values):
    return min(values) <= 0 or min(values) < np.mean(values) / 10


class Rules:
    """``units``: values with ``group``, ``unit``, ``value`` and ``block`` (the run, or None). ``images``: {(group, unit): images}.
    ``ways``: for every respect the ways in which images can differ, each {image: what it was taken with}."""

    def __init__(self, units, groups, *, scale, method="automatic", least=3, images=None, ways=None):
        self.scale, self.method, self.least, self.images, self.ways = scale, method, least, images or {}, ways or {}
        self.of = {group: own for group in groups if (own := [unit for unit in units if unit.group == group])}
        self.level = {group: np.mean([unit.value for unit in own]) for group, own in self.of.items()}
        self.zero = {group for group, own in self.of.items() if scale == "log" and near_zero([unit.value for unit in own])}
        held = Counter(unit.block for unit in units if unit.block is not None)
        self.shared = {run for run, count in held.items() if count > 1}
        self.odd = self._odd([unit for own in self.of.values() for unit in own])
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
        return ({a.block: self.alike(code, [a], [b]) for a, b in zip(own.first, own.second, strict=True)} if own.within
                else {"": self.alike(code, own.first, own.second)})

    def refused(self, own):
        """Other bits in any run that is compared; or less than half taken alike in every one of them."""
        for code in (BITS, *OTHERS):
            parts = self.parts(code, own).values()
            if min(parts) < 1 if code == BITS else max(parts) < Fraction(1, 2):
                return code
        return None

    def _odd(self, units):
        """The groups that were in some run mostly taken otherwise than more than half of it (where no run holds two groups: than
        more than half of all values), or that have a record where no way has more than half."""
        found = set()
        places = [[unit for unit in units if unit.block == run] for run in {unit.block for unit in units}] if self.shared else [units]
        for own in places:
            for way in (way for code in (BITS, *OTHERS) for way in self.ways.get(code, ())):
                whole = self.shares(own, way)
                most = [kind for kind, part in whole.items() if part > Fraction(1, 2)]
                if len(whole) > 1:
                    found |= {unit.group for unit in own if (part := self.shares([unit], way)) and (not most or part.get(most[0], 0) < Fraction(1, 2))}
        return found

    # ---- What is compared with what ----

    def near(self, *levels):
        return self.scale != "log" or max(levels) <= 10 * min(levels)

    def common(self, a, b, levels):
        """The groups whose spread counts for the two: the two themselves, and every other that is near both."""
        return [group for group, own in self.of.items() if group in (a, b) or self.method == "automatic" and self.near(*levels) and len(own) > 1
                and group not in self.zero | self.odd and self.near(self.level[group], levels[0]) and self.near(self.level[group], levels[1])]

    def rows(self, spread, scale, within):
        return telling([(unit.group, unit.block if within else "all", float(CHANGES[scale](unit.value))) for group in spread for unit in self.of[group]
                        if not within or unit.block in self.shared])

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
            if enough > 1 and self.method == "automatic" and self.shared and not {a, b} & (self.zero | self.odd):
                spread = self.common(a, b, (self.level[a], self.level[b]))
                rows = self.rows(spread, self.scale, True)
                own = [[run for group, run, _ in rows if group == name] for name in (a, b)]
                if len(spread) > 2 and b in reach(rows, a) and min(map(len, own)) >= enough:
                    return self.through(a, b, spread, rows, own)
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
        # As independent others count only where no run of the figure holds two groups; near zero nobody else does.
        shared = not {a, b} & self.zero and (within or not self.shared)
        spread = self.common(a, b, [np.mean([unit.value for unit in own]) for own in (first, second)]) if shared else [a, b]
        own = SimpleNamespace(a=a, b=b, first=first, second=second, within=within, scale=scale, through=(), numbers=numbers,
                              spread=[group for group in self.of if group in spread], common=spread, estimate=float(np.mean(numbers[0]) - np.mean(numbers[1])))
        own.why = self.refused(own)
        return self.tested(own, 2 / len(first) if within else 1 / len(first) + 1 / len(second))

    def through(self, a, b, spread, rows, runs):
        fit, joined = fitted(rows), reach(rows, a)
        contrast = np.zeros(fit.matrix.shape[1])
        contrast[fit.groups.index(a)], contrast[fit.groups.index(b)] = 1, -1
        beside = {group: {run for own, run, _ in rows if own == group} for group in spread}
        third = [group for group in spread if group in joined - {a, b}]
        own = SimpleNamespace(a=a, b=b, within=True, scale=self.scale, spread=spread, common=spread, why=None, estimate=float(contrast @ fit.effects),
                              through=tuple([group for group in third if beside[group] & beside[a] and beside[group] & beside[b]] or third),
                              **{side: [unit for unit in self.of[group] if unit.block in own] for side, group, own in zip(("first", "second"), (a, b), runs, strict=True)})
        return self.tested(own, float(contrast @ np.linalg.pinv(fit.matrix.T @ fit.matrix) @ contrast))

    def tested(self, own, factor):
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
        if own.within or len(own.spread) > 2:
            rows = self.rows(own.spread, own.scale, own.within)
            fit = fitted(rows)
            own.spread = [group for group in own.spread if group in fit.groups]
            own.test = ("block-anova-t" if own.within else "anova-t") if len(own.spread) > 2 else "paired-t"
            if fit.freedom < 1 or fit.left < len(rows) * (1e-11 * fit.level) ** 2:
                return own
            own.freedom, error = fit.freedom, np.sqrt(factor * fit.left / fit.freedom)
            own.statistic, half = own.estimate / error, stats.t.ppf(.975, fit.freedom) * error
            own.p, own.low, own.high = 2 * stats.t.sf(abs(own.statistic), fit.freedom), own.estimate - half, own.estimate + half
        else:
            own.test = "welch-t"
            if max(np.ptp(numbers) for numbers in own.numbers) > 1e-11 * max(np.abs(numbers).max() for numbers in own.numbers):
                test = stats.ttest_ind(*own.numbers, equal_var=False)
                own.p, own.statistic, own.freedom, (own.low, own.high) = float(test.pvalue), float(test.statistic), float(test.df), test.confidence_interval()
        return own

    # ---- All groups, and all differences ----

    def together(self):
        """The test of all groups: ``groups`` and ``p`` (of ranks: the ``statistic``), None where the question does not arise or the groups are not all compared
        in one way; ``values``: those that it rests on."""
        nothing = SimpleNamespace(groups=None, core=(), spread=[], p=None, statistic=None, values=set(), test=None)
        core = next((own for enough in (3, 2) if len(own := [group for group, units in self.of.items() if len(units) >= enough]) > 2), None)
        if core is None:
            return nothing
        pairs = [self.pair(a, b) for a, b in combinations(core, 2)]
        within = pairs[0].within
        if any(own.why or own.within != within or own.scale != self.scale for own in pairs) or within and self.method == "separate-variance":
            return nothing
        units, change, p, statistic, spread = {group: self.of[group] for group in core}, CHANGES[self.scale], None, None, []
        if self.method == "automatic":
            spreads = [{*own.common} for own in pairs]
            if not all({*core} <= spread for spread in spreads):
                return nothing
            rows = self.rows([group for group in self.of if group in set.intersection(*spreads)], self.scale, within)
            if not {*core} <= reach(rows, core[0]):
                return nothing
            told = {(group, run) for group, run, _ in rows}
            units = {group: [unit for unit in own if not within or (group, unit.block) in told] for group, own in units.items()}
            whole, one = fitted(rows), fitted([("one" if group in core else group, run, number) for group, run, number in rows])
            test, spread = "block-anova" if within else "anova", [group for group in self.of if group in whole.groups]
            if whole.freedom > 0 and whole.left > len(rows) * (1e-11 * whole.level) ** 2:
                p = float(stats.f.sf(max(0, one.left - whole.left) / (len(core) - 1) / (whole.left / whole.freedom), len(core) - 1, whole.freedom))
        else:
            if within:
                full = set.intersection(*({unit.block for unit in own} - {None} for own in units.values()))
                units = {group: sorted((unit for unit in own if unit.block in full), key=lambda unit: str(unit.block)) for group, own in units.items()}
            numbers = [change([unit.value for unit in own]) for own in units.values()]
            test = ("friedman" if within else "kruskal-wallis") if self.method == "rank" else "welch-anova"
            if min(map(len, numbers)) > 1 and (min(map(np.ptp, numbers)) > 1e-9 if test == "welch-anova" else np.ptp(np.concatenate(numbers)) > 1e-9):
                own = (anova_oneway(numbers, use_var="unequal", welch_correction=True) if test == "welch-anova"
                       else (stats.friedmanchisquare if within else stats.kruskal)(*numbers))
                p, statistic = float(own.pvalue), float(own.statistic)
        given = p is not None and min(map(len, units.values())) >= self.least
        return SimpleNamespace(groups=core if given else None, core=core, spread=spread, p=p if given else None, statistic=statistic, test=test,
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
