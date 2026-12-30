"""The pixels of a drawn outline, row by row: exactly those of ``skimage.draw.polygon``.

That function asks for every pixel in turn on which side of every edge it lies, and stops all other threads of the process meanwhile: a
long outline around a large cell took minutes. Here every edge is asked once for each row that it crosses.

Its rule: from the centre of a pixel one ray goes to the right and one to the left. The pixel is taken when either crosses an odd number of
edges, or when a corner lies on it (within ``ON_CORNER``). So a pixel on an edge is taken as well. Whether an edge is crossed is the sign of
one expression in 64-bit numbers. Mathematically it is the distance of the crossing from the pixel. The two heights in its divisor never
have the same sign, so what rounding changes is about 1e-11 pixels in an image of 100,000: only for the pixel next to the crossing can it
change the sign. For that one the expression is calculated as skimage does, and the result is the same to the last pixel.
"""
from __future__ import annotations

import numpy as np

from .field_bands import band_rows

ON_CORNER = 1e-12
BLOCK_PIXELS = 2 ** 22  # that are decided together
CROSSINGS_AT_ONCE = 2 ** 19  # of an edge with a row


def outline_pixels(ys: np.ndarray, xs: np.ndarray, shape: tuple[int, ...]) -> tuple[tuple[int, int], np.ndarray]:
    """The mask of the part of the image in which the outline lies, and the first row and column of this part. The corners are given
    in pixels, with whole numbers at the centres."""
    top, left = max(int(ys.min()), 0), max(int(xs.min()), 0)
    bottom, right = (min(side, int(np.ceil(end)) + 1) for side, end in zip(shape, (ys.max(), xs.max()), strict=True))
    mask = np.zeros((max(bottom - top, 0), max(right - left, 0)), dtype=bool)
    if not mask.size:
        return (top, left), mask
    previous = np.roll(ys, 1), np.roll(xs, 1)
    low, high = np.minimum(ys, previous[0]), np.maximum(ys, previous[0])
    for rows in band_rows(mask.shape, BLOCK_PIXELS):
        start, stop = rows.start + top, rows.stop + top
        # For each side: at which column the number of crossed edges changes by one.
        changes = [np.zeros((stop - start, mask.shape[1] + 1), np.uint8) for _ in range(2)]
        first = np.maximum(np.ceil(low), start).astype(np.int64)
        count = np.where(low < high, np.minimum(np.floor(high), stop - 1).astype(np.int64) - first + 1, 0)
        edges = np.flatnonzero(count > 0)
        parts = np.cumsum(count[edges]) // CROSSINGS_AT_ONCE
        for some in np.split(edges, np.flatnonzero(np.diff(parts)) + 1):
            _cross(ys, xs, previous, some, first[some], count[some], (start, left), changes)
        for change in changes:
            np.add.accumulate(change, axis=1, out=change)
        mask[rows] = (changes[0] | changes[1])[:, :-1] & 1
    corner = np.rint(ys), np.rint(xs)
    on = ((np.abs(ys - corner[0]) < ON_CORNER) & (np.abs(xs - corner[1]) < ON_CORNER)
          & (corner[0] >= top) & (corner[0] < bottom) & (corner[1] >= left) & (corner[1] < right))
    mask[corner[0][on].astype(np.int64) - top, corner[1][on].astype(np.int64) - left] = True
    return (top, left), mask


def _cross(ys: np.ndarray, xs: np.ndarray, previous: tuple[np.ndarray, np.ndarray], edges: np.ndarray, first: np.ndarray, count: np.ndarray,
           origin: tuple[int, int], changes: list[np.ndarray]) -> None:
    """Record where these edges cross ``count`` rows each, beginning with the ``first``."""
    if not len(edges):
        return
    edge = np.repeat(edges, count)
    row = np.arange(len(edge)) - np.repeat(np.cumsum(count) - count, count) + np.repeat(first, count)
    y0, y1, x0, x1 = ys[edge] - row, previous[0][edge] - row, xs[edge], previous[1][edge]
    column = np.rint((x0 * y1 - x1 * y0) / (y1 - y0))
    x0, x1 = x0 - column, x1 - column
    beyond = (x0 * y1 - x1 * y0) / (y1 - y0)  # how far to the right of this pixel the edge crosses: as skimage calculates it
    width = changes[0].shape[1] - 1
    for change, crosses, there in ((changes[0], (y0 > 0) != (y1 > 0), beyond > 0), (changes[1], (y0 < 0) != (y1 < 0), beyond >= 0)):
        # To the right lie the crossings beyond the pixel, to the left those before it.
        at = np.clip(column[crosses] + there[crosses] - origin[1], 0, width).astype(np.int64)
        np.add.at(change.reshape(-1), (row[crosses] - origin[0]) * (width + 1) + at, np.uint8(1))
