"""How often group comparison 3.0.0 finds a difference, and how often it finds one that is not there.

The rules in docs/methods.md, "Group comparison 3.0.0", rest on these numbers. The studies go through the code of the product
(``compare_units``), not through a second version of its formulas; only ``ways``, which compares the rule with the ones that were
not taken, has formulas of its own. A study draws one value for every group and experiment: the
level of the group, times a factor for the experiment (all groups of one experiment share it), times a factor for the value, plus
the noise of the background. The factors are log-normal with standard deviations of 0.3 and 0.12, the noise is 2 where the
control is 100. Rates are parts of the studies with P < 0.05, without adjustment for the number of differences unless it is said.

Usage: uv run python scripts/simulate_group_tests.py [--studies 20000] [--processes 2]   (about 20 minutes)
"""
import argparse
import gc
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import partial
from multiprocessing import Pool

import numpy as np
from cytellect_analysis.experiment_comparison import Unit, compare_units
from cytellect_analysis.experiment_comparison_images import SETTINGS, Taken
from scipy import stats

DAY, CELL, NOISE = .3, .12, 2.0


@dataclass(frozen=True)
class Design:
    """The first two groups are those compared. ``held``: the experiments of every group (None: all). ``own``: no two values share
    an experiment. ``spread``: how much wider the values of a group spread."""
    levels: Sequence[float]
    runs: int = 3
    held: Sequence[Sequence[int]] | None = None
    own: bool = False
    spread: Sequence[float] | None = None
    noise: float = NOISE
    cell: float = CELL


def drawn(design: Design, rng: np.random.Generator) -> list[Unit]:
    days = np.exp(rng.normal(0, DAY, design.runs))
    units = []
    for place, level in enumerate(design.levels):
        for run in design.held[place] if design.held else range(design.runs):
            day = math.exp(rng.normal(0, DAY)) if design.own else days[run]
            value = level * day * math.exp(rng.normal(0, design.cell * (design.spread[place] if design.spread else 1))) + rng.normal(0, design.noise)
            units.append(Unit(f"g{place}", f"g{place} {run}", float(value), None if design.own else f"run {run}"))
    return units


def proportions(levels, cells, rng, runs=3, own=False, known=True):
    """Positive cells among ``cells`` of every group in each experiment; the proportion itself differs a little between experiments.
    ``known``: whether the product is told how many cells there are."""
    days, units = rng.normal(0, DAY, runs), []
    for place, (level, whole) in enumerate(zip(levels, cells, strict=True)):
        for run in range(runs):
            odds = math.log(level / (1 - level)) + (rng.normal(0, DAY) if own else days[run]) + rng.normal(0, CELL)
            events = int(rng.binomial(whole, 1 / (1 + math.exp(-odds))))
            units.append(Unit(f"g{place}", f"g{place} {run}", events / whole, None if own else f"run {run}", (events, whole) if known else None))
    return units


def numbers(rate, images, runs, own, known, rng):
    """Cells counted in ``images`` images of every group, ``rate`` in each on average."""
    days, units = np.exp(rng.normal(0, DAY, runs)), []
    for place, whole in enumerate(images):
        for run in range(runs):
            events = int(rng.poisson(rate * whole * (math.exp(rng.normal(0, DAY)) if own else days[run]) * math.exp(rng.normal(0, CELL))))
            units.append(Unit(f"g{place}", f"g{place} {run}", events / whole, None if own else f"run {run}", (events, whole) if known else None))
    return units


def longer(factor, others, runs, own, rng):
    """Two groups without a difference, of which one was exposed ``factor`` times as long in ``others`` of the experiments."""
    return [replace(unit, value=unit.value * factor) if unit.group == "g1" and int(unit.unit.split()[1]) < others else unit
            for unit in drawn(Design((100, 100), runs, own=own), rng)]


# How the ten images of an experiment of group 0 or 1 were taken: exposure times, and whether each has twice the gain.
TAKEN = {
    "alike": lambda rng, group, run: ([100] * 10, [0] * 10),
    "exposure 2% longer in two": lambda rng, group, run: ([102 if group and run < 2 else 100] * 10, [0] * 10),
    "one image of ten at 120 ms in two": lambda rng, group, run: ([120 if group and run < 2 else 100, *[100] * 9], [0] * 10),
    "5 and 5 images against 5 and 6 at two exposures": lambda rng, group, run: ([100] * 5 + [200] * (5 + group), [0] * (10 + group)),
    "automatic exposure within 5%, three images": lambda rng, group, run: ([*rng.uniform(95, 105, 3)], [0] * 3),
    "automatic exposure within 20%, three images": lambda rng, group, run: ([*rng.uniform(80, 120, 3)], [0] * 3),
    "one of two gains by chance, four images": lambda rng, group, run: ([100] * 4, [*rng.integers(0, 2, 4)]),
    "exposure 5% longer in all": lambda rng, group, run: ([105 if group else 100] * 10, [0] * 10),
    "exposure 10% longer in all": lambda rng, group, run: ([110 if group else 100] * 10, [0] * 10),
    "twice the gain in one image of ten in all": lambda rng, group, run: ([100] * 10, [group, *[0] * 9]),
    "twice the gain in three images of twenty in all": lambda rng, group, run: ([100] * 20, [group] * 3 + [0] * 17),
    "twice the gain in one": lambda rng, group, run: ([100] * 10, [int(group and run < 1)] * 10),
    "exposure 20% longer in two": lambda rng, group, run: ([120 if group and run < 2 else 100] * 10, [0] * 10),
    "twice the exposure in two": lambda rng, group, run: ([200 if group and run < 2 else 100] * 10, [0] * 10)}


def settings_alone(name, runs, own, seeds):
    """How many studies find a difference, and how many are given no P value, where only the settings differ."""
    found = np.zeros(2, int)
    for seed in range(*seeds):
        rng = np.random.default_rng([415, seed])
        units, images, exposures, gains = [], {}, {}, {}
        for unit in drawn(Design((100, 100), runs, own=own), rng):
            times, high = TAKEN[name](rng, int(unit.group[1]), int(unit.unit.split()[1]))
            images[unit.group, unit.unit] = [f"{unit.unit} {index}" for index in range(len(times))]
            exposures.update(zip(images[unit.group, unit.unit], map(float, times), strict=True))
            gains.update(zip(images[unit.group, unit.unit], high, strict=True))
            units.append(replace(unit, value=unit.value * float(np.mean(np.array(times) * (1 + np.array(high)))) / 100))
        rows = compare_units(units, ["g0", "g1"], contrasts=[("g1", "g0")], scale="log", taken=Taken(images, {SETTINGS: [gains]}, exposures=exposures))["comparisons"]
        found += [bool(rows) and rows[0]["p_value"] < .05, not rows]
    return found


def answers(draw, scale, contrasts, seeds):
    """How many studies find the first difference, find any difference after the adjustment, and find one of all groups together."""
    found = np.zeros(3, int)
    for seed in range(*seeds):
        units = draw(rng=np.random.default_rng([414, seed]))
        result = compare_units(units, list(dict.fromkeys(unit.group for unit in units)), contrasts=contrasts, scale=scale)
        rows = result["comparisons"]
        first = next((row for row in rows if (row["group_a"], row["group_b"]) == contrasts[0]), None)
        found += [first is not None and first["p_value"] < .05, any(row["p_holm"] < .05 for row in rows), result["omnibus"] is not None and result["omnibus"]["p_value"] < .05]
    return found


class Studies:
    def __init__(self, count, pool, processes):
        self.count, self.pool, self.processes = count, pool, processes

    def __call__(self, draw, scale="log", contrasts=(("g1", "g0"),)):
        """Percent of the studies, see ``answers``."""
        if isinstance(draw, Design):
            draw = partial(drawn, draw)
        edges = np.linspace(0, self.count, 8 * self.processes + 1).astype(int)
        return 100 * sum(self.pool.map(partial(answers, draw, scale, contrasts), list(zip(edges, edges[1:], strict=False)))) / self.count


def table(title, heads):
    print(f"\n{title}\n\n| " + " | ".join(heads) + " |\n|" + "---|" * len(heads), flush=True)


def line(name, *cells):
    print(f"| {name} | " + " | ".join(cell if isinstance(cell, str) else f"{cell:.1f}%" for cell in cells) + " |", flush=True)


def judged(values, own):
    """The P values of the first two groups of many studies (studies × groups × experiments, logarithms) for each way to say how much
    values spread. ``own``: no two values share an experiment."""
    groups, runs = values.shape[1:]
    centred = values - values.mean(axis=2, keepdims=True)
    if not own:
        centred = centred - centred.mean(axis=1, keepdims=True)
    difference, freedom = values[:, 0].mean(axis=1) - values[:, 1].mean(axis=1), np.full(len(values), runs - 1.)
    if own:
        both = centred[:, :2].var(axis=2, ddof=1)
        alone, count, freedom = both.mean(axis=1), 2 * (runs - 1), (runs - 1) * both.sum(axis=1) ** 2 / (both ** 2).sum(axis=1)
    else:
        alone, count = (values[:, 0] - values[:, 1]).var(axis=1, ddof=1) / 2, runs - 1
    whole = groups * (runs - 1) if own else (groups - 1) * (runs - 1)
    squares = (centred ** 2).sum(axis=(1, 2))
    rest = (squares - count * alone) / (whole - count)

    def p(variance, degrees):
        return 2 * stats.t.sf(np.abs(difference) / np.sqrt(2 * variance / runs), degrees)

    common, separate = p(squares / whole, whole), p(alone, freedom)
    few = count + 2
    return {"the two alone": separate, "common to all": common, "common, unless the two spread more (F test, P < 0.05)": np.where(stats.f.sf(alone / rest, count, whole - count) < .05, separate, common),
            "the larger of both": np.where(alone > rest, separate, common), "shrunk towards the common one (weight of 2)": p((count * alone + 2 * rest) / few, few)}


def ways(study):
    """Ways to say how much values spread: what each finds, and how often a difference that is not there."""
    names = ["the two alone", "the larger of both", "common, unless the two spread more (F test, P < 0.05)", "shrunk towards the common one (weight of 2)", "common to all"]
    table("Whose spread judges a difference, three experiments", ["Four groups", *names])
    rng = np.random.default_rng(414)

    def rates(levels, spread, own=False, runs=3, count=study.count):
        groups, wide = len(levels), max(spread) == 10
        days = rng.normal(0, 0 if own else DAY, (count, 1, runs))
        factors = np.exp(days + rng.normal(size=(count, groups, runs)) * (.05 if wide else CELL) * np.array(spread)[:, None])
        values = 100 * np.array(levels)[:, None] * factors + rng.normal(0, NOISE, (count, groups, runs))
        found = judged(np.log(np.maximum(values, 1)), own)
        return [100 * np.mean(found[name] < .05) for name in names]

    alike = (1, 1, 1, 1)
    for own in (False, True):
        how = "each group its own" if own else "within experiments"
        for name, levels, spread in (("+40%, alike", (1.4, 1, 1, 1), alike), ("no difference, alike", alike, alike), ("no difference, one of the two 3 times as wide", alike, (3, 1, 1, 1)),
                                     ("one of the two 10 times", alike, (10, 1, 1, 1)), ("both 3 times", alike, (3, 3, 1, 1)), ("another 3 times", alike, (1, 1, 3, 1))):
            line(f"{name}, {how}", *rates(levels, spread, own))
    line("+40%, both at a fifth of the others", *rates((.28, .2, 1, 1), alike))
    line("no difference, both at a fifth", *rates((.2, .2, 1, 1), alike))
    line("no difference, one of six groups 3 times as wide", *rates((1,) * 6, (3, 1, 1, 1, 1, 1)))
    # Figures in which every group has a spread of its own, as in real ones: the factor of each is log-normal (SD 0.6).
    drawn_spreads = [np.exp(rng.normal(0, .6, 4)) for _ in range(40)]
    for runs in (3, 4):
        for name, first in (("+40%", 1.4), ("no difference", 1)):
            line(f"{name}, 40 figures with spreads of any size, {runs} experiments",
                 *np.mean([rates((first, 1, 1, 1), spread, runs=runs, count=study.count // 10) for spread in drawn_spreads], axis=0))


def spreads(study):
    """The rule, through the code of the product: groups at other levels, and groups that spread wider."""
    table("+40%, and no difference", ["Groups (levels)", "Experiments", "Found", "Not there"])
    for name, levels in (("four alike", (1, 1, 1, 1)), ("both at a third of two others", (.33, .33, 1, 1)), ("both at a fifth of two others", (.2, .2, 1, 1)), ("both at a tenth of two others", (.1, .1, 1, 1))):
        for runs, own in ((3, False), (4, False), (5, False), (3, True), (4, True), (5, True)) if levels == (1, 1, 1, 1) else ((3, False),):
            line(name, f"{runs}{', each group its own' if own else ''}", *(study(Design((100 * levels[0], 100 * levels[1] * factor, *(100 * level for level in levels[2:])), runs, own=own))[0] for factor in (1.4, 1)))


def unequal(study):
    """Groups whose values spread more than those of the others."""
    table("Groups at one level without any difference, three experiments, some spread wider: the first difference, and all groups together", [
        "Wider", "Difference", "All together", "Each group its own: difference", "All together"])
    for name, spread, cell in (("none", (1, 1, 1, 1), CELL), ("one of the two, 3 times", (1, 3, 1, 1), CELL), ("one of the two, 10 times", (1, 10, 1, 1), .05), ("both, 3 times", (3, 3, 1, 1), CELL),
                               ("another, 3 times", (1, 1, 3, 1), CELL), ("another, 10 times", (1, 1, 10, 1), .05), ("one of six, 10 times", (1, 10, 1, 1, 1, 1), .05)):
        line(name, *(rate for own in (False, True) for rate in study(Design((100,) * len(spread), spread=spread, cell=cell, own=own))[[0, 2]]))


def far(study):
    """Two groups that are far apart, or near zero, alone in the figure."""
    table("Two groups, however far apart: logarithms, or plain values where one is near zero", ["Levels", "3 experiments", "4 experiments"])
    for name, levels in (("11 times as bright", (100, 1100)), ("30 times", (100, 3000)), ("a knock-down to 15%", (100, 15)), ("to 8%", (100, 8)), ("to 3%", (100, 3)),
                         ("a knock-out (nothing but background)", (100, 0)), ("no difference, both at 100", (100, 100)), ("no difference, both at 10", (10, 10)),
                         ("no difference, both at 3", (3, 3)), ("no difference, both at the background", (0, 0))):
        line(name, *(study(Design(levels, runs))[0] for runs in (3, 4)))


def incomplete(study):
    """Experiments that lack a group."""
    every, early, late = range(6), range(3), range(3, 6)
    table("Not every experiment holds every group; +40%, and no difference", ["Experiments of the control / A / others", "Compared", "Found", "Not there"])
    for name, pair, levels, held in (("1–6 / 1–3", ("g1", "g0"), (1, 1), (every, early)), ("1–6 / 1–3 / B 1–6", ("g1", "g0"), (1, 1, 1), (every, early, every)),
                                     ("1–6 / 1–3 / B 4–6", ("g1", "g0"), (1, 1, 1), (every, early, late)), ("1–6 / 1–3 / B 4–6", ("g1", "g2"), (1, 1, 1), (every, early, late)),
                                     ("1–6 / 1–3 / B 3–6", ("g1", "g2"), (1, 1, 1), (every, early, range(2, 6)))):
        rates = [study(Design((100, 100 * factor, *(100 * level for level in levels[2:])), 6, held), contrasts=(pair,))[0] for factor in (1.4, 1)]
        line(name, "A with " + ("the control" if pair[1] == "g0" else "B"), *rates)


def shares(study):
    """Proportions of positive cells, 400 cells for each value."""
    table("Proportions of 400 cells, three experiments: arcsine of the square root (default) or the proportions themselves", [
        "Proportions", "Found or not there", "Default", "Plain proportions"])
    for name, levels, there in (("2% and 5%", (.02, .05), "found"), ("20% and 30%", (.2, .3), "found"), ("2% and 2%", (.02, .02), "not there"),
                                ("40% and 40%", (.4, .4), "not there"), ("98% and 98%", (.98, .98), "not there")):
        line(name, there, *(study(partial(proportions, levels, (400, 400)), scale)[0] for scale in ("arcsine", "plain")))


def few(study):
    """Few cells: the t test alone, and with the bound of chance in counting (the product)."""
    table("The same proportion in both groups, or another: the t test alone / with what chance in counting the cells allows", [
        "Proportions", "Cells of each", "Within three experiments", "Within six", "Each group its own, three"])
    for levels, cells in (((.02, .02), (20, 400)), ((.98, .98), (20, 400)), ((.01, .01), (10, 400)), ((.05, .05), (20, 100)), ((.3, .3), (10, 400)), ((.02, .02), (400, 400)), ((.3, .3), (400, 400)),
                          ((.3, .02), (20, 20)), ((.3, .02), (20, 400)), ((.1, .02), (50, 400)), ((.05, .02), (400, 400)), ((.3, .2), (400, 400))):
        rates = [[study(partial(proportions, levels, cells, runs=runs, own=own, known=known), "arcsine")[0] for known in (False, True)] for runs, own in ((3, False), (6, False), (3, True))]
        line(f"{levels[1]:.0%} and {levels[0]:.0%}", " and ".join(map(str, cells[::-1])), *(f"{alone:.1f}% / {bound:.1f}%" for alone, bound in rates))
    table("The same number of cells per image in both groups", ["Cells per image", "Images of each", "Within three experiments", "Each group its own, three"])
    for rate, images in ((.3, (1, 20)), (1, (1, 20)), (3, (2, 5)), (100, (3, 3))):
        rates = [[study(partial(numbers, rate, images, 3, own, known))[0] for known in (False, True)] for own in (False, True)]
        line(f"{rate:g}", f"{images[1]} and {images[0]}", *(f"{alone:.1f}% / {bound:.1f}%" for alone, bound in rates))


def exposed(study):
    """Experiments in which one group was taken with other settings: how often this alone gives P < 0.05."""
    table("No difference but that of the settings, in so many of the experiments: the highest rate for 1.5, 2, 3 and 4 times", [
        "Experiments", *(f"{others} other{'' if others == 1 else 's'}" for others in (1, 2, 3)), "Each group its own: 1 other", "2 others", "3 others"])
    for runs in (3, 4, 5, 6):
        line(str(runs), *(max(study(partial(longer, factor, others, runs, own))[0] for factor in (1.5, 2, 3, 4)) for own in (False, True) for others in (1, 2, 3)))


def limits(study):
    """Which settings are taken for alike enough: the rate of P < 0.05 without any other difference / the part without a P value."""
    table("No difference but that of the settings: P < 0.05 / no P value given", ["Taken in the experiments", "3", "4", "6", "Each group its own: 3", "4", "6"])
    for name in TAKEN:
        edges = np.linspace(0, study.count, 8 * study.processes + 1).astype(int)
        cells = [100 * sum(study.pool.map(partial(settings_alone, name, runs, own), list(zip(edges, edges[1:], strict=False)))) / study.count for own in (False, True) for runs in (3, 4, 6)]
        line(name, *(f"{rate:.1f}% / {none:.0f}%" for rate, none in cells))


def together(study):
    """Every group against the control, and all groups together."""
    table("No difference anywhere, every group against the control: any found after the adjustment (Holm), and all groups together", [
        "Groups × experiments", "Any difference", "All together"])
    for groups, runs, own in ((3, 3, False), (4, 3, False), (6, 3, False), (4, 4, False), (3, 3, True), (4, 3, True), (6, 3, True), (4, 4, True)):
        rates = study(Design((100,) * groups, runs, own=own), contrasts=tuple((f"g{place}", "g0") for place in range(1, groups)))
        line(f"{groups} × {runs}{', each group its own' if own else ''}", rates[1], rates[2])


def no_collection(*_):
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--studies", type=int, default=20000)
    parser.add_argument("--processes", type=int, default=2)
    options = parser.parse_args()
    # statsmodels empties the memory at every adjustment, which takes longer than all the arithmetic.
    with Pool(options.processes, initializer=setattr, initargs=(gc, "collect", no_collection)) as pool:
        study = Studies(options.studies, pool, options.processes)
        print(f"{options.studies:,} studies for each line; a rate of 5% is known to within {196 * math.sqrt(.05 * .95 / options.studies):.1f} points.")
        for part in (ways, spreads, unequal, far, incomplete, shares, few, exposed, limits, together):
            part(study)


if __name__ == "__main__":
    main()
