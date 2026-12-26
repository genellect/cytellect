"""Deterministic point placement for category plots (presentation only)."""
from __future__ import annotations

import math
from collections import deque
from heapq import heappop, heappush

import numpy as np


def beeswarm(values, *, dx: float, dy: float, half_width: float) -> np.ndarray:
    """Horizontal offsets that keep every point visible.

    ``dx`` and ``dy`` are one marker diameter in data units along x and y. Points are taken
    in value order and each takes the free offset closest to the centre. Where a row of values is
    too dense for ``half_width``, only that row is narrowed: each point takes the factor of the
    points within one diameter of its value, so sparse values keep their spacing and the swarm keeps
    the shape of the distribution (genellect/cytellect#257, owner decision 2026-11-21; narrowing every
    point by the densest row's factor drew sparse values as a thin column). The result depends only
    on the values and their order, never on a random seed.
    """
    values = np.asarray(values, dtype=float)
    offsets = np.zeros(len(values))
    if len(values) < 2 or dx <= 0 or dy <= 0:
        return offsets
    order = np.argsort(values, kind="stable")
    offsets[order] = _nearest_free(values[order].tolist(), float(dx), float(dy))
    return _narrow_dense_rows(values, offsets, dy=dy, half_width=half_width)


def _nearest_free(ordered: list[float], dx: float, dy: float) -> list[float]:
    """For each value, lowest first, the free offset closest to the centre: 0, +1, −1, +2, −2, … half diameters. An offset is
    free where no point placed before lies within one diameter.

    Only the point placed last at an offset, and at the two beside it on each side, can be that near. So each offset waits
    until the value at which it can be free again, instead of being compared with every point of a dense row: a comparison
    of a thousand images has 50,000 values in a group, most of them in a few rows. When that value comes it is still tested
    exactly; the waiting only leaves out tests that would fail."""
    dx_squared, dy_squared = dx ** 2, dy ** 2
    # How far above a point its own offset is taken, and the ones a half and a whole diameter beside it (the last by rounding).
    reach = (dy, dy * .75 ** .5, 0.0)
    last: dict[int, float] = {}  # The value placed last at each step of half a diameter,
    places: dict[int, float] = {}  # and the offset of that step.
    free: list[int] = []  # Steps that may be free, by their distance from the centre (`rank`: 0, +1, −1, +2, …).
    waiting: list[tuple[float, int]] = []  # The others, by the value from which they may be.
    untried = 0
    previous = -math.inf
    chosen: list[float] = []
    for y in ordered:
        bottom = y - dy
        early = dy * 1e-9 + 8 * math.ulp(abs(y) + dy)  # Released a little early: rounding never hides a free offset.
        later = math.nextafter(y, math.inf)
        while waiting and waiting[0][0] <= y:
            heappush(free, heappop(waiting)[1])
        while True:
            if not free:
                free.append(untried)
                untried += 1
            rank = heappop(free)
            step = (rank + 1) // 2 if rank % 2 else -(rank // 2)
            x = abs(step) * dx * .5 * (1 if step > 0 else -1)
            until = None
            for beside in (-2, -1, 0, 1, 2):
                below = last.get(step + beside)
                if below is None or below < bottom:
                    continue
                across, rise = x - places[step + beside], y - below
                if across * across / dx_squared + rise * rise / dy_squared < 1:
                    until = max(until or later, below + reach[abs(beside)] - early)
            if until is None:
                break
            heappush(waiting, (until, rank))
        # A point with none within one diameter below it stands at the centre.
        offset = x if previous >= bottom else 0.0
        last[step], places[step], previous = y, offset, y
        heappush(waiting, (max(later, y + dy - early), rank))
        chosen.append(offset)
    return chosen


def _narrow_dense_rows(values: np.ndarray, offsets: np.ndarray, *, dy: float, half_width: float) -> np.ndarray:
    """Scale each point by ``half_width`` over the widest offset among the points within ``dy`` of its value."""
    spread = np.abs(offsets)
    if not len(values) or float(spread.max()) <= half_width:
        return offsets
    order = np.argsort(values, kind="stable")
    ordered, width = values[order], spread[order]
    low = np.searchsorted(ordered, ordered - dy, side="left")
    high = np.searchsorted(ordered, ordered + dy, side="right")
    # Both window edges only move upwards, so a decreasing queue gives each window's widest offset.
    widest = np.empty(len(ordered))
    queue: deque[int] = deque()
    end = 0
    for index in range(len(ordered)):
        while end < high[index]:
            while queue and width[queue[-1]] <= width[end]:
                queue.pop()
            queue.append(end)
            end += 1
        while queue[0] < low[index]:
            queue.popleft()
        widest[index] = width[queue[0]]
    narrowed = offsets.copy()
    narrowed[order] = offsets[order] * np.minimum(1.0, half_width / np.maximum(widest, np.finfo(float).tiny))
    return narrowed
