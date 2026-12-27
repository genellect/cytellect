"""What docs/methods.md, "Group comparison 3.0.0", says of an experiment, worked out a second time for the tests of it.

Nothing of the product is used: the t tests are those of SciPy, the test of all groups that of statsmodels, or within experiments the
one that follows from the covariances of orthonormal contrasts. The product adds the same up by hand, so a fault in one does not
repeat in the other."""
from collections import Counter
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
    are brightnesses as the file holds them. ``exposures``: {image: exposure time}, where the values grow with it."""

    def __init__(self, units, groups, *, scale, method="automatic", least=3, images=None, ways=None, raw=True, exposures=None):
        self.scale, self.method, self.least, self.images, self.ways = scale, method, least, images or {}, ways or {}
        self.raw, self.exposures = raw, exposures or {}
        self.of = {group: own for group in groups if (own := [unit for unit in units if unit.group == group])}
        self.zero = {group for group, own in self.of.items() if scale == "log" and any(near_zero(some) for some in self.scales(own))}
        held = Counter(unit.block for unit in units if unit.block is not None)
        self.shared = {run for run, count in held.items() if count > 1}
        self.pairs = {}

    def scales(self, units):
        """The values that can stand beside each other: brightnesses only of images with one type of numbers."""
        held = {}
        for unit in units:
            kind = tuple(sorted({way[image] for way in self.ways.get(BITS, ()) for image in self.pictures([unit]) if image in way})) if self.raw else ()
            held.setdefault(kind, []).append(unit.value)
        return list(held.values())

    # ---- How the images were taken ----

    def pictures(self, units):
        return [image for unit in units for image in self.images.get((unit.group, unit.unit), ())]

    def varying(self, codes, images):
        """The settings in which any two of these images differ."""
        return [way for code in codes for way in self.ways.get(code, ()) if len({way.get(image) for image in images} - {None}) > 1]

    def bits(self, own):
        """Whether the files have the same bits in every run, and for brightnesses in all of them."""
        units = [*own.first, *own.second]
        places = [units] if self.raw and not own.within else [[unit for unit in units if unit is one or None is not unit.block == one.block] for one in units]
        return not any(self.varying([BITS], self.pictures(place)) for place in places)

    def complete(self, records):
        """Records {image: {setting: value}}: images whose records contradict each other in no setting are one class, the fullest and then
        the most frequent first, and every image knows what its class does."""
        frozen = {image: tuple(sorted(record.items())) for image, record in records.items() if record}
        often, known, found = Counter(frozen.values()), [], {}
        width = 1 + max((place for record in frozen.values() for place, _ in record), default=0)
        for key in sorted(often, key=lambda key: (-len(key), -often[key], [repr(dict(key).get(place)) for place in range(width)])):
            fits = [other for other in known if all(other.get(name, value) == value for name, value in key)] or [{}]
            known += [] if any(own is fits[0] for own in known) else fits
            found[key] = fits[0]
            found[key].update(key)
        return {image: dict(found[key]) for image, key in frozen.items()}

    def read(self, codes, places):
        """{value: (its mean exposure time, {combination of settings: part of its light})}, records completed in each place, then in all."""
        times = self.exposures if "settings_differ" in codes else {}
        ways = self.varying(codes, self.pictures([unit for place in places for unit in place]))
        records = {}
        for place in places:
            records.update(self.complete({image: {index: way[image] for index, way in enumerate(ways) if image in way} for image in self.pictures(place)}))
        records, found = self.complete(records), {}
        for place in places:
            whole = {*self.pictures(place)} <= times.keys()
            for unit in place:
                images, light = self.pictures([unit]), Counter()
                for image in images:
                    if image in records:
                        light[tuple(sorted(records[image].items()))] += times[image] if whole else 1
                found[unit] = np.mean(known) if (known := [times[image] for image in images if image in times]) else None, {kind: own / sum(light.values()) for kind, own in light.items()}
        return found

    def deviations(self, codes, own):
        """For every run that holds both: the logarithm of the ratio of the exposure times, and what one group has more of every combination."""
        pairs = [*zip(own.first, own.second, strict=True)]
        read, found = self.read(codes, pairs), []
        kinds = sorted({kind for _, mixture in read.values() for kind in mixture}, key=repr)
        for a, b in pairs:
            (one, mine), (two, other) = read[a], read[b]
            found.append((float(np.log(one / two)) if one and two else 0.0, np.array([mine.get(kind, 0) - other.get(kind, 0) if mine and other else 0 for kind in kinds])))
        return [a.block for a in own.first], np.array([longer for longer, _ in found]), np.array([more for _, more in found]).reshape(len(pairs), len(kinds))

    def apart(self, codes, own):
        """The runs that are named: a tenth longer exposed, or more than a quarter of the images with other settings."""
        runs, longer, more = self.deviations(codes, own)
        return {run for run, time, part in zip(runs, longer, np.abs(more).sum(axis=1) / 2, strict=True) if abs(time) > np.log(1.1) + 1e-9 or part > .25 + 1e-9}

    def shift(self, codes, own):
        """What differs on average, no value left aside: the logarithm of the ratio of the exposure times, and the part of the images."""
        if own.within:
            _, longer, more = self.deviations(codes, own)
            return float(longer.mean()), float(np.abs(more.mean(axis=0)).sum() / 2)
        read = self.read(codes, [[*own.first, *own.second]])
        times = [[read[unit][0] for unit in side if read[unit][0]] for side in (own.first, own.second)]
        mixtures = [[read[unit][1] for unit in side if read[unit][1]] for side in (own.first, own.second)]
        kinds = {kind for side in mixtures for row in side for kind in row}
        part = sum(abs(np.mean([row.get(kind, 0) for row in mixtures[0]]) - np.mean([row.get(kind, 0) for row in mixtures[1]])) for kind in kinds) / 2 if all(mixtures) else 0.0
        return float(np.log(np.mean(times[0]) / np.mean(times[1]))) if all(times) else 0.0, float(part)

    def shifts(self, wanted):
        """[group, other group, "exposure_ms" or the respect, percent] of every sentence about what differs on average."""
        found = []
        for a, b in wanted:
            own = self.pair(a, b)
            legs = [own] if not own.through else [SimpleNamespace(a=group, b=own.through, first=side, second=beside, within=True, why=None)
                                                  for group, side, beside in zip((a, b), (own.first, own.second), own.beside, strict=True)]
            for leg in legs:
                for code in (code for code in OTHERS if self.ways.get(code) or code == "settings_differ"):
                    longer, part = self.shift([code], leg)
                    if abs(longer) > np.log(1.02) + 1e-9:
                        found.append((leg.a, leg.b, "exposure_ms", 100 * float(np.exp(longer)) - 100))
                    if part > .05 + 1e-9 and leg.why != code and not (self.apart([code], leg) if leg.within else self.aside([code], leg)):
                        found.append((leg.a, leg.b, code, 100 * part))
        return found

    def aside(self, codes, own):
        """Whether all was taken alike enough on average (0), or is with one run or independent value counted as alike (1), or not (2)."""
        if own.within:
            _, longer, more = self.deviations(codes, own)
            def alike(without):
                keep = np.arange(len(longer)) != without
                return abs((longer * keep).mean()) <= np.log(1.05) + 1e-9 and np.abs((more * keep[:, None]).mean(axis=0)).sum() / 2 <= .15 + 1e-9
            return 0 if alike(-1) else 1 if len(longer) > 1 and any(alike(place) for place in range(len(longer))) else 2
        read = self.read(codes, [[*own.first, *own.second]])
        kinds = sorted({kind for _, mixture in read.values() for kind in mixture}, key=repr)
        rows = [[{unit: np.array([read[unit][0]]) for unit in side if read[unit][0]} for side in (own.first, own.second)],
                [{unit: np.array([read[unit][1].get(kind, 0) for kind in kinds]) for unit in side if read[unit][1]} for side in (own.first, own.second)]]
        def alike_all(like=None):
            found = []
            for sides in rows:
                if not all(sides):
                    found.append(None)
                    continue
                means = [np.mean([*side.values()], axis=0) for side in sides]
                found.append([np.mean([*{**side, **({like: means[1 - index]} if like in side else {})}.values()], axis=0) for index, side in enumerate(sides)])
            return ((found[0] is None or abs(np.log(found[0][0] / found[0][1]))[0] <= np.log(1.1) + 1e-9) and (found[1] is None or np.abs(found[1][0] - found[1][1]).sum() / 2 <= .15 + 1e-9))
        return 0 if alike_all() else 1 if min(len(own.first), len(own.second)) > 1 and any(alike_all(one) for one in (*own.first, *own.second)) else 2

    def refused(self, own):
        """Other bits; or images taken so differently that the difference can come from it, whatever single run counts as alike."""
        if not self.bits(own) or own.scale == "plain" and len(self.scales([*own.first, *own.second])) > 1:
            return BITS
        codes = [code for code in OTHERS if any(len(set(way.values())) > 1 for way in self.ways.get(code, ())) or code == "settings_differ" and len(set(self.exposures.values())) > 1]
        return [*(code for code in codes if self.aside([code], own) > 1), codes[0]][0] if codes and self.aside(codes, own) > 1 else None

    def named(self, code, own, refused):
        """The runs in a sentence about this respect: those far apart, or where many small differences add up all that differ."""
        for codes in ([code], OTHERS) if refused else ([code],):
            if found := self.apart(codes, own):
                return found
        runs, longer, more = self.deviations(OTHERS, own)
        return {run for run, time, row in zip(runs, longer, more, strict=True) if abs(time) > 1e-9 or np.abs(row).sum() > 2e-9} if refused else set()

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
        """P not smaller, and the interval not narrower on either side, than chance in counting the cells gives: where the two groups have
        one rate (within runs one in each, else one in all), and where each has its own; a third group always has its own."""
        beside = getattr(own, "beside", None) or ()
        if own.p is None or any(getattr(unit, "counted", None) is None for side in (own.first, own.second, *beside) for unit in side):
            return own
        def rate(some, more=0.0):
            return (sum(unit.counted[0] for unit in some) + more) / (sum(unit.counted[1] for unit in some) + 2 * more * (own.scale == "arcsine"))
        for alike in (True, False):
            away, variance = 0.0, 0.0
            for sign, side, other in ((1, own.first, own.second), (-1, own.second, own.first)):
                for place, unit in enumerate(side):
                    common = rate(side, .5) if not alike else rate([unit, other[place]]) if own.within and not beside else rate([*own.first, *own.second])
                    off, spread = moments(common, unit.counted[1], own.scale)
                    away, variance = away + sign * off / len(side), variance + spread / len(side) ** 2
            for sign, side in zip((-1, 1), beside, strict=False):
                for unit in side:
                    off, spread = moments(rate([*beside[0], *beside[1]]), unit.counted[1], own.scale)
                    away, variance = away + sign * off / len(side), variance + spread / len(side) ** 2
            normal = stats.norm(0, variance ** .5 or 1e-300)
            p = float(min(1, 2 * normal.sf(max(0, abs(own.estimate) - abs(away)))))
            own.chance = p > own.p or getattr(own, "chance", False)
            own.p = max(own.p, p)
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
        units, p, statistic, floor = {group: self.of[group] for group in core}, None, None, None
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
                floor = self.counted_together([*units.values()], numbers, within)
                p = max(p, floor)
        given = p is not None and min(map(len, units.values())) >= self.least
        return SimpleNamespace(groups=core if given else None, core=core, p=p if given else None, floor=floor, statistic=statistic, test=test,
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
