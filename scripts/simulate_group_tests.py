"""How often the tests for few experiments find a difference, and how often they find one that is not there.

The defaults of region comparison 3.0.0 (docs/methods.md, "Group comparison 3.0.0") rest on these numbers. Every line is
20,000 simulated studies: normal values of the experiments, one control, the smallest Holm-adjusted p value below 0.05.
The second table: two groups, some experiments hold both and some only one; compared within the experiments that hold
both, or all of them as independent. The third: two cell lines, each with experiments of its own that hold a control and a
drug, and the difference between these in each line. The fourth: the difference between the controls of the two lines.
Usage: uv run python scripts/simulate_group_tests.py   (about 10 seconds)
"""
import numpy as np
from scipy import stats

STUDIES = 20000
DAYS = (.7, 1.5, 3)  # How much the experiments differ, in units of the spread within one.


def holm(p):
    order = np.argsort(p, axis=1)
    raised = np.minimum(np.maximum.accumulate(np.take_along_axis(p, order, 1) * (p.shape[1] - np.arange(p.shape[1])), axis=1), 1)
    adjusted = np.empty_like(p)
    np.put_along_axis(adjusted, order, raised, 1)
    return adjusted


def two_sided(statistic, freedom):
    return holm(2 * stats.t.sf(np.abs(statistic), freedom))


def independent(rng, groups, count, mean, spread):
    """Every value from an experiment (an animal) of its own."""
    x = rng.normal(size=(STUDIES, groups, count)) * spread[None, :, None] + mean[None, :, None]
    centre, variance = x.mean(2), x.var(2, ddof=1)
    apart = centre[:, 1:] - centre[:, :1]
    pair = variance[:, 1:] + variance[:, :1]
    own = pair ** 2 / ((variance[:, 1:] ** 2 + variance[:, :1] ** 2) / (count - 1))
    return {"common spread (default)": two_sided(apart / np.sqrt(variance.mean(1) * 2 / count)[:, None], groups * (count - 1)),
            "a spread for each pair (Welch)": two_sided(apart / np.sqrt(pair / count), own)}


def shared(rng, groups, count, mean, spread):
    """Every experiment holds all groups; the experiments differ by twice the spread within them."""
    x = rng.normal(size=(STUDIES, groups, count)) * spread[None, :, None] + mean[None, :, None] + 2 * rng.normal(size=(STUDIES, 1, count))
    centre = x.mean(2)
    apart = centre[:, 1:] - centre[:, :1]
    left = x - x.mean(1, keepdims=True) - x.mean(2, keepdims=True) + x.mean((1, 2), keepdims=True)
    freedom = (groups - 1) * (count - 1)
    within = x[:, 1:] - x[:, :1]
    return {"experiments as blocks (default)": two_sided(apart / np.sqrt((left ** 2).sum((1, 2)) / freedom * 2 / count)[:, None], freedom),
            "each pair alone (paired t)": two_sided(apart / (within.std(2, ddof=1) / np.sqrt(count)), count - 1),
            "as if independent": two_sided(apart / np.sqrt(x.var(2, ddof=1).mean(1) * 2 / count)[:, None], groups * (count - 1))}


def partly_shared(rng, both, first, second, days, difference):
    """``both`` experiments hold both groups, ``first`` and ``second`` only one of them; the experiments differ by ``days``
    times the spread within them. The part of the studies with P < 0.05: within experiments, and as independent."""
    day = rng.normal(size=(STUDIES, both + first + second)) * days
    a = np.concatenate([day[:, :both], day[:, both:both + first]], 1) + rng.normal(size=(STUDIES, both + first))
    b = np.concatenate([day[:, :both], day[:, both + first:]], 1) + rng.normal(size=(STUDIES, both + second)) + difference
    return [(test.pvalue < .05).mean() for test in (stats.ttest_rel(a[:, :both], b[:, :both], axis=1), stats.ttest_ind(a, b, axis=1, equal_var=False))]


def two_lines(rng, count, days, difference):
    """Two lines with ``count`` experiments each; the drug adds ``difference`` in the first line. Holm-adjusted for both lines."""
    x = rng.normal(size=(STUDIES, 2, count, 2)) + rng.normal(size=(STUDIES, 2, count, 1)) * days
    x[:, 0, :, 1] += difference
    within = x[..., 1] - x[..., 0]
    apart, variance = within.mean(2), within.var(2, ddof=1)
    return {"within the experiments, spread of both lines (default)": two_sided(apart / np.sqrt(variance.mean(1) / count)[:, None], 2 * (count - 1)),
            "each line alone (paired t)": two_sided(apart / np.sqrt(variance / count), count - 1),
            "all as independent": two_sided(apart / np.sqrt(x.var(2, ddof=1).mean((1, 2)) * 2 / count)[:, None], 4 * (count - 1))}


def between_lines(rng, count, drugs, days):
    """The controls of two lines that do not differ, and the test of all groups together. The values of one experiment move
    together, so the drugs say little new about how much independent values spread."""
    x = rng.normal(size=(STUDIES, 2, 1 + drugs, count)) + rng.normal(size=(STUDIES, 2, 1, count)) * days
    control, spread = x[:, :, 0], x.var(3, ddof=1).mean((1, 2))
    freedom = 2 * (1 + drugs) * (count - 1)
    return {"the two alone, Welch (default)": stats.ttest_ind(control[:, 0], control[:, 1], axis=1, equal_var=False).pvalue,
            "spread of all groups": 2 * stats.t.sf(np.abs(control[:, 0].mean(1) - control[:, 1].mean(1)) / np.sqrt(spread * 2 / count), freedom),
            "all groups together, one-way (not given)": stats.f_oneway(*np.moveaxis(x.reshape(STUDIES, -1, count), 1, 0), axis=1).pvalue}


def main():
    print("| Experiments | Groups × n | Test | Finds a difference of 3 SD | False, equal spreads | False, one treated group spread 3 times as wide |")
    print("|---|---|---|---|---|---|")
    for name, study in (("each group its own", independent), ("each holds all groups", shared)):
        for groups, count in ((3, 3), (4, 3), (4, 4), (6, 3)):
            flat, one = np.zeros(groups), np.ones(groups)
            moved, wide = flat.copy(), one.copy()
            moved[-1], wide[-1] = 3, 3
            found, equal, unequal = (study(np.random.default_rng(1), groups, count, *case) for case in ((moved, one), (flat, one), (flat, wide)))
            for test in found:
                print(f"| {name} | {groups} × {count} | {test} | {(found[test][:, -1] < .05).mean():.0%} | "
                      f"{(equal[test].min(1) < .05).mean():.1%} | {(unequal[test].min(1) < .05).mean():.1%} |")
    print("\n| Experiments with both / one group | Set aside | " + " | ".join(f"Days differ {days} times" for days in DAYS) + " | Most false positives |")
    print("|---|---|" + "---|" * (len(DAYS) + 1))
    for both, first, second in ((3, 1, 0), (4, 1, 1), (3, 1, 1), (4, 2, 2), (3, 2, 2)):
        cells, false = [], []
        for days in DAYS:
            within, alone = partly_shared(np.random.default_rng(2), both, first, second, days, 2.5)
            false += partly_shared(np.random.default_rng(3), both, first, second, days, 0)
            cells.append(f"{within:.0%} / {alone:.0%}")
        print(f"| {both} / {first + second} | {(first + second) / (2 * both + first + second):.0%} | {' | '.join(cells)} | {max(false):.1%} |")
    print("\n| Two lines × n | Test | " + " | ".join(f"Days differ {days} times" for days in DAYS) + " | Most false positives |")
    print("|---|---|" + "---|" * (len(DAYS) + 1))
    for count in (3, 4):
        found, false = ([two_lines(np.random.default_rng(seed), count, days, difference) for days in DAYS] for seed, difference in ((4, 3), (5, 0)))
        for test in found[0]:
            print(f"| 2 × {count} | {test} | {' | '.join(f'{(own[test][:, 0] < .05).mean():.0%}' for own in found)} | {max((own[test].min(1) < .05).mean() for own in false):.1%} |")
    print("\n| Two lines × n, drugs | Difference between the lines that is not there | " + " | ".join(f"Days differ {days} times" for days in DAYS) + " |")
    print("|---|---|" + "---|" * len(DAYS))
    for count, drugs in ((3, 1), (3, 3)):
        found = [between_lines(np.random.default_rng(6), count, drugs, days) for days in DAYS]
        for test in found[0]:
            print(f"| 2 × {count}, {drugs} | {test} | {' | '.join(f'{(own[test] < .05).mean():.1%}' for own in found)} |")


if __name__ == "__main__":
    main()
