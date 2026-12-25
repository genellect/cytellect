"""The level of the background of an image, protocol 2.0.0: the dark end of what the nuclei leave free.

Protocol 1.0.0 (background_candidate.py) looks for clean tiles in three quarters of the image. Where cells lie close together it
finds none, or it takes the cytoplasm for background. This one asks for less, and says a lower level where cells cover much:

1. A pixel is free when it holds a number and lies more than ``PERINUCLEAR_MARGIN_PX`` from every nucleus.
2. The image is cut into blocks of ``BLOCK_PX`` pixels a side, from the origin; what is left over at the far edges is not used.
   A block is looked at when at least half of its pixels are free. Its level is the median of these.
3. The background is the ``DARK`` quantile of the levels: the median of a block hardly moves with the noise of its pixels, and
   the darkest blocks are those that hold the least of the cells.

A block of one single value is no part of what the microscope saw, but the border that stitching and turning leave. Such blocks
are looked at only when there are no others. Without any block there is no level, but a reason, and never a background of zero.

Definitions and the images that it was tried on: docs/methods.md, "Background level 2.0.0". Saved analyses keep protocol 1.0.0.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .background_candidate import PERINUCLEAR_MARGIN_PX

ALGORITHM = "cytellect-background-level"
PROTOCOL_VERSION = "2.0.0"
BLOCK_PX = 16
DARK = .05
NO_FREE_BLOCK = "background_level_no_free_block"
CONSTANTS = {"block_px": BLOCK_PX, "perinuclear_margin_px": PERINUCLEAR_MARGIN_PX, "margin_metric": "euclidean",
             "min_free_fraction": .5, "level_of_block": "median", "quantile_of_levels": DARK, "quantile_method": "linear"}
# How many rows of blocks are read at once: a large field never has to be held as a whole.
ROWS_AT_ONCE = 32


@dataclass(frozen=True)
class BackgroundLevel:
    """``level``: in the values of the image, None with a ``reason``. ``blocks``: how many it was found from, ``of`` how many the
    image holds, and ``uniform`` how many of one single value were left aside."""
    level: float | None
    blocks: int
    of: int
    uniform: int
    reason: str | None = None


def _levels(image: np.ndarray, free: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The level of every block of some rows that is looked at, and whether all of its free pixels hold one value."""
    rows, columns = image.shape[0] // BLOCK_PX, image.shape[1] // BLOCK_PX

    def blocks(plane: np.ndarray) -> np.ndarray:
        cut = plane[:rows * BLOCK_PX, :columns * BLOCK_PX].reshape(rows, BLOCK_PX, columns, BLOCK_PX)
        return cut.transpose(0, 2, 1, 3).reshape(rows * columns, BLOCK_PX ** 2)

    kept = blocks(free)
    count = kept.sum(axis=1)
    use = np.flatnonzero(2 * count >= BLOCK_PX ** 2)
    kept, count = kept[use], count[use]
    # What is not free becomes the largest number there is, which sorts it behind the rest.
    largest = np.inf if np.issubdtype(image.dtype, np.floating) else np.iinfo(image.dtype).max
    ordered = np.sort(np.where(kept, blocks(image)[use], largest), axis=1)
    at = np.arange(use.size)
    middle = (ordered[at, (count - 1) // 2].astype(np.float64) + ordered[at, count // 2].astype(np.float64)) / 2
    return middle, ordered[:, 0] == ordered[at, count - 1]


def background_level(image: np.ndarray, near: np.ndarray) -> BackgroundLevel:
    """The background of one colour of a field, or the reason why there is none.

    ``image``: whole numbers or fractions, a single plane or the planes of a stack added up. ``near``: every pixel of a nucleus
    and within the margin of one (``background_candidate.perinuclear``), the same for all colours. Nothing is modified."""
    if not isinstance(image, np.ndarray) or image.ndim != 2 or image.dtype.kind not in "uif":
        raise ValueError("region_source_shape_or_dtype_invalid")
    if not isinstance(near, np.ndarray) or near.shape != image.shape or near.dtype != np.bool_:
        raise ValueError("region_background_exclusion_invalid")
    levels, single = [np.zeros(0)], [np.zeros(0, dtype=bool)]
    band = ROWS_AT_ONCE * BLOCK_PX
    for top in range(0, image.shape[0] - BLOCK_PX + 1, band):
        part = np.asarray(image[top:top + band])
        free = ~near[top:top + band]
        if part.dtype.kind == "f":
            free = free & np.isfinite(part)
        own, one = _levels(part, free)
        levels.append(own)
        single.append(one)
    found, uniform = np.concatenate(levels), np.concatenate(single)
    of = (image.shape[0] // BLOCK_PX) * (image.shape[1] // BLOCK_PX)
    aside = int(uniform.sum()) if not uniform.all() else 0
    if aside:
        found = found[~uniform]
    if not found.size:
        return BackgroundLevel(None, 0, of, 0, NO_FREE_BLOCK)
    return BackgroundLevel(float(np.quantile(found, DARK)), int(found.size), of, aside)
