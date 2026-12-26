"""How often group comparison 3.0.0 finds a difference, and how often it finds one that is not there.

The rules in docs/methods.md, "Group comparison 3.0.0", rest on these numbers. The studies go through the code of the product
(``compare_units``), not through a second version of its formulas. A study draws one value for every group and experiment: the
level of the group, times a factor for the experiment (all groups of one experiment share it), times a factor for the value, plus
the noise of the background. The factors are log-normal with standard deviations of 0.3 and 0.12, the noise is 2 where the
control is 100. Rates are parts of the studies with P < 0.05, without adjustment for the number of differences unless it is said.

Usage: uv run python scripts/simulate_group_tests.py [--studies 20000] [--processes 2]   (about 20 minutes)
"""
import argparse
import gc
import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from multiprocessing import Pool

import numpy as np
from cytellect_analysis.experiment_comparison import Unit, compare_units

DAY, CELL, NOISE = .3, .12, 2.0
AUTOMATIC, ALONE = "automatic", "separate-variance"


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


def proportions(levels, cells, rng):
    """Positive cells among ``cells`` in three experiments; the proportion itself differs a little between experiments."""
    odds = [math.log(level / (1 - level)) for level in levels]
    days = rng.normal(0, DAY, 3)
    return [Unit(f"g{place}", f"g{place} {run}", rng.binomial(cells, 1 / (1 + math.exp(-own - days[run] - rng.normal(0, CELL)))) / cells, f"run {run}")
            for place, own in enumerate(odds) for run in range(3)]


def answers(draw, methods, scale, contrasts, seeds):
    """For every method: how many studies find the first difference, find it upwards, find any difference after the adjustment, and
    find one of all groups together."""
    found = np.zeros((len(methods), 4), int)
    for seed in range(*seeds):
        units = draw(rng=np.random.default_rng([414, seed]))
        groups = list(dict.fromkeys(unit.group for unit in units))
        for place, method in enumerate(methods):
            result = compare_units(units, groups, contrasts=contrasts, method=method, scale=scale)
            rows = result["comparisons"]
            first = next((row for row in rows if (row["group_a"], row["group_b"]) == contrasts[0]), None)
            hit = first is not None and first["p_value"] < .05
            found[place] += [hit, hit and first["estimate"] > 0, any(row["p_holm"] < .05 for row in rows), result["omnibus"] is not None and result["omnibus"]["p_value"] < .05]
    return found


class Studies:
    def __init__(self, count, pool, processes):
        self.count, self.pool, self.processes = count, pool, processes

    def __call__(self, draw, methods=(AUTOMATIC, ALONE), scale="log", contrasts=(("g1", "g0"),)):
        """Percent of the studies: one row for every method, see ``answers``."""
        if isinstance(draw, Design):
            draw = partial(drawn, draw)
        edges = np.linspace(0, self.count, 8 * self.processes + 1).astype(int)
        parts = self.pool.map(partial(answers, draw, methods, scale, contrasts), list(zip(edges, edges[1:], strict=False)))
        return 100 * sum(parts) / self.count


def table(title, heads):
    print(f"\n{title}\n\n| " + " | ".join(heads) + " |\n|" + "---|" * len(heads), flush=True)


def line(name, *cells):
    print(f"| {name} | " + " | ".join(cell if isinstance(cell, str) else f"{cell:.1f}%" for cell in cells) + " |", flush=True)


def spreads(study):
    """Whose spread a difference is judged by: the rule of the factor of ten, beside the two groups alone."""
    table("The spread of several groups (default) or of the two alone; +40%, and no difference", [
        "Groups (levels)", "Experiments", "Found, default", "Found, two alone", "Not there, default", "Not there, two alone"])
    for name, levels in (("four alike", (1, 1, 1, 1)), ("beside a control ten times as bright", (1, 1, 1, 10)), ("beside one thirty times as bright", (1, 1, 1, 30)),
                         ("beside two near zero", (1, 1, .01, .01)), ("both at a third of two others", (.33, .33, 1, 1)), ("both at a fifth of two others", (.2, .2, 1, 1)),
                         ("both at a tenth of two others", (.1, .1, 1, 1)), ("two pairs, one ten times as bright", (1, 1, 10, 10))):
        for runs, own in ((3, False), (4, False), (3, True)) if levels == (1, 1, 1, 1) else ((3, False),):
            cells = [study(Design((100 * levels[0], 100 * levels[1] * factor, *(100 * level for level in levels[2:])), runs, own=own))[:, 0] for factor in (1.4, 1)]
            line(name, f"{runs}{', each group its own' if own else ''}", *(rate for both in cells for rate in both))


def unequal(study):
    """The price of a common spread: groups whose values spread more than those of the others."""
    table("Four groups at one level without any difference, three experiments, one group spreads wider", [
        "Wider group", "Default", "Two alone", "Each group its own, default", "Each group its own, two alone"])
    for name, spread, cell in (("one of the two, 3 times", (1, 3, 1, 1), CELL), ("one of the two, 10 times", (1, 10, 1, 1), .05),
                               ("another, 3 times", (1, 1, 3, 1), CELL), ("another, 10 times", (1, 1, 10, 1), .05)):
        line(name, *(rate for own in (False, True) for rate in study(Design((100,) * 4, spread=spread, cell=cell, own=own))[:, 0]))


def far(study):
    """Two groups that are far apart, or near zero, alone in the figure."""
    table("Two groups, however far apart: logarithms, or plain values where one is near zero", ["Levels", "3 experiments", "4 experiments"])
    for name, levels in (("11 times as bright", (100, 1100)), ("30 times", (100, 3000)), ("a knock-down to 15%", (100, 15)), ("to 8%", (100, 8)), ("to 3%", (100, 3)),
                         ("a knock-out (nothing but background)", (100, 0)), ("no difference, both at 100", (100, 100)), ("no difference, both at 10", (10, 10)),
                         ("no difference, both at 3", (3, 3)), ("no difference, both at the background", (0, 0))):
        line(name, *(study(Design(levels, runs), (AUTOMATIC,))[0, 0] for runs in (3, 4)))


def incomplete(study):
    """Experiments that lack a group."""
    every, early, late = range(6), range(3), range(3, 6)
    table("Not every experiment holds every group; +40%, and no difference", ["Experiments of the control / A / others", "Compared", "Found", "Not there"])
    for name, pair, levels, held in (("1–6 / 1–3", ("g1", "g0"), (1, 1), (every, early)), ("1–6 / 1–3 / B 1–6", ("g1", "g0"), (1, 1, 1), (every, early, every)),
                                     ("1–6 / 1–3 / B 4–6", ("g1", "g0"), (1, 1, 1), (every, early, late)), ("1–6 / 1–3 / B 4–6", ("g1", "g2"), (1, 1, 1), (every, early, late)),
                                     ("1–6 / 1–3 / B 3–6", ("g1", "g2"), (1, 1, 1), (every, early, range(2, 6)))):
        rates = [study(Design((100, 100 * factor, *(100 * level for level in levels[2:])), 6, held), (AUTOMATIC,), contrasts=(pair,))[0, 0] for factor in (1.4, 1)]
        line(name, "A with " + ("the control" if pair[1] == "g0" else "B"), *rates)


def shares(study):
    """Proportions of positive cells, 400 cells for each value."""
    table("Proportions of 400 cells, three experiments: arcsine of the square root (default) or the proportions themselves", [
        "Proportions", "Found or not there", "Default", "Plain proportions"])
    for name, levels, there in (("2% and 5%, beside 40%", (.02, .05, .4, .4), "found"), ("20% and 30%, beside 25%", (.2, .3, .25, .25), "found"),
                                ("2% and 2%, beside 40%", (.02, .02, .4, .4), "not there"), ("40% and 40%, beside 2%", (.4, .4, .02, .02), "not there"),
                                ("30% and 30%, beside 30%", (.3, .3, .3, .3), "not there")):
        line(name, there, *(study(partial(proportions, levels, 400), (AUTOMATIC,), scale)[0, 0] for scale in ("arcsine", "plain")))


def together(study):
    """Every group against the control, and all groups together."""
    table("No difference anywhere, every group against the control: any found after the adjustment (Holm), and all groups together", [
        "Groups × experiments", "Any difference, default", "Any difference, two alone", "All together"])
    for groups, runs, own in ((3, 3, False), (4, 3, False), (6, 3, False), (4, 4, False), (4, 3, True), (6, 3, True)):
        default, alone = study(Design((100,) * groups, runs, own=own), contrasts=tuple((f"g{place}", "g0") for place in range(1, groups)))
        line(f"{groups} × {runs}{', each group its own' if own else ''}", default[2], alone[2], default[3])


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
        for part in (spreads, unequal, far, incomplete, shares, together):
            part(study)


if __name__ == "__main__":
    main()
