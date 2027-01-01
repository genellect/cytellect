"""Where a figure puts the dot of every nucleus. The positions are held to their plain definition, bit for bit: a saved
figure drawn again, or replayed from an export, must be the same drawing. The numbers are made up (合成の数値)."""
import json
import time
from pathlib import Path

import numpy as np
import pytest
from cytellect_analysis.figure_layout import beeswarm

ROOT = Path(__file__).resolve().parents[1]


def by_definition(values, dx, dy):
    """Lowest value first, each point at the first of 0, +1, −1, +2, … half diameters that lies a diameter from every point
    placed within one diameter below it."""
    offsets, placed = np.zeros(len(values)), []
    for index in np.argsort(values, kind="stable"):
        y = float(values[index])
        near = [(x, below) for x, below in placed if below >= y - dy]
        offset, step = 0.0, 0
        while near:
            offset = abs(step) * dx * .5 * (1 if step > 0 else -1)
            if all((offset - x) * (offset - x) / dx ** 2 + (y - below) * (y - below) / dy ** 2 >= 1 for x, below in near):
                break
            step = 1 - step if step <= 0 else -step
        offsets[index] = offset
        placed.append((offset, y))
    return offsets


def samples():
    rng = np.random.default_rng(7)
    yield "spread", rng.lognormal(5, .6, 300)
    yield "whole pixels", np.round(rng.lognormal(5, .3, 300))
    yield "a few values", rng.integers(0, 6, 200).astype(float)
    yield "one value", np.full(80, 3.7)
    yield "far from zero", rng.normal(1e9, 3, 200)
    # An outline of the whole image among the nuclei: every other dot falls in a few rows.
    yield "an outlier", np.concatenate([rng.normal(160, 40, 300), [86_000.0]])


@pytest.mark.parametrize("rows", [4, 60, 170, 3000])
@pytest.mark.parametrize(("name", "values"), list(samples()), ids=lambda value: value if isinstance(value, str) else "")
def test_every_dot_is_where_the_definition_puts_it(name, values, rows):
    dy = float(np.ptp(values) or 1) / rows
    for dx in (.02, 1 / 3):
        assert beeswarm(values, dx=dx, dy=dy, half_width=1e9).tobytes() == by_definition(values, dx, dy).tobytes(), name


def test_a_group_of_fifty_thousand_nuclei_is_placed_in_seconds():
    """A thousand images: compared with each of their neighbours, these dots took more than a minute (2026-12-25)."""
    rng = np.random.default_rng(8)
    values = np.concatenate([np.round(rng.lognormal(5, .5, 50_000)), [86_000.0]])
    start = time.process_time()
    offsets = beeswarm(values, dx=.02, dy=86_000 / 170, half_width=.3)
    assert time.process_time() - start < 20 and np.abs(offsets).max() <= .3 + 1e-12


def test_the_screen_and_the_saved_figure_share_these_places():
    """The screen places its points by the same rule in its own language (apps/web/src/lib/flow/beeswarm.ts). Its test reads the same file:
    whoever changes the rule on one side sees the other."""
    for case in json.loads((ROOT / "fixtures/beeswarm-places.json").read_text(encoding="utf-8"))["cases"]:
        places = beeswarm(case["values"], dx=case["dx"], dy=case["dy"], half_width=case["half"])
        assert np.abs(places - case["offsets"]).max() < 1e-6, case["name"]
