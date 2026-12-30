"""The level of the background of an image, protocol 2.0.0: the dark end of what the nuclei leave free.

Protocol 1.0.0 (background_candidate.py) looks for clean tiles in three quarters of the image. Where cells lie close together it
finds none, or it takes the cytoplasm for background. This one asks for less, and says a lower level where cells cover much:

1. A pixel is free when it holds a number and lies more than ``PERINUCLEAR_MARGIN_PX`` from every measured region and every
   nucleus.
2. The image is cut into blocks of ``BLOCK_PX`` pixels a side, from the origin; what is left over at the far edges is not used.
   A block is looked at when at least half of its pixels are free. Its level is the median of these.
3. The background is the ``DARK`` quantile of the levels: the median of a block hardly moves with the noise of its pixels, and
   the darkest blocks are those that hold the least of the cells.

A block of one single value is no part of what the microscope saw, but the border that stitching and turning leave. Such blocks
are looked at only when there are no others. Without any block there is no level, but a reason, and never a background of zero.

Definitions and the images that it was tried on: docs/methods.md, "Background level 2.0.0". Saved analyses keep protocol 1.0.0.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import numpy as np

from .background_candidate import (
    PERINUCLEAR_MARGIN_PX,
    Occupied,
    Regions,
    perinuclear_rows,
)
from .field_bands import band_rows, let_go
from .pixel_values import is_plane

ALGORITHM = "cytellect-background-level"
PROTOCOL_VERSION = "2.0.0"
BLOCK_PX = 16
DARK = .05
Failure = Literal["background_level_no_free_block", "background_level_saturated"]
NO_FREE_BLOCK: Failure = "background_level_no_free_block"
SATURATED: Failure = "background_level_saturated"
# Where cameras of 10 to 16 bits end. An image whose darkest places hold the largest value that there is shows no background.
ENDS = frozenset(2 ** bits - 1 for bits in range(10, 17))
CONSTANTS = {"block_px": BLOCK_PX, "perinuclear_margin_px": PERINUCLEAR_MARGIN_PX, "margin_metric": "euclidean",
             "min_free_fraction": .5, "level_of_block": "median", "quantile_of_levels": DARK, "quantile_method": "linear"}
# How many pixels are read at once: a large field never has to be held as a whole.
PIXELS_AT_ONCE = 2 ** 22


@dataclass(frozen=True)
class BackgroundLevel:
    """``level``: in the values of the image, None with a ``reason``. ``blocks``: how many it was found from, ``of`` how many the
    image holds, and ``uniform`` how many of one single value were left aside."""
    level: float | None
    blocks: int
    of: int
    uniform: int
    reason: Failure | None = None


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


def background_levels(channels: Mapping[str, np.ndarray], regions: Regions) -> dict[str, BackgroundLevel]:
    """The background of every colour of a field, or the reason why there is none.

    ``channels``: whole numbers or fractions, single planes or the planes of a stack added up. ``regions``: a label array, or
    what gives its rows; every nonzero pixel belongs to a region or a nucleus. Nothing is modified."""
    if not isinstance(regions, (np.ndarray, Occupied)) or any(image.shape != regions.shape for image in channels.values()):
        raise ValueError("region_background_exclusion_invalid")
    if not all(is_plane(image) for image in channels.values()):
        raise ValueError("region_source_shape_or_dtype_invalid")
    parts: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {cid: [] for cid in channels}
    largest = dict.fromkeys(channels, 0)
    for rows in band_rows(regions.shape, PIXELS_AT_ONCE, BLOCK_PX):
        free = ~perinuclear_rows(regions, rows)
        for cid, image in channels.items():
            pixels = np.asarray(image[rows])
            if pixels.dtype.kind == "u":
                largest[cid] = max(largest[cid], int(pixels.max()))
            parts[cid].append(_levels(pixels, free & np.isfinite(pixels) if pixels.dtype.kind == "f" else free))
            let_go(image)
        let_go(*regions.labels if isinstance(regions, Occupied) else (regions,))
    of = (regions.shape[0] // BLOCK_PX) * (regions.shape[1] // BLOCK_PX)

    def level(found: np.ndarray, uniform: np.ndarray, end: float) -> BackgroundLevel:
        aside = int(uniform.sum()) if not uniform.all() else 0
        if aside:
            found = found[~uniform]
        if not found.size:
            return BackgroundLevel(None, 0, of, 0, NO_FREE_BLOCK)
        dark = float(np.quantile(found, DARK))
        return BackgroundLevel(None, 0, of, 0, SATURATED) if dark >= end else BackgroundLevel(dark, int(found.size), of, aside)

    def end_of(cid: str) -> float:
        """The value at which an image is cut off, as far as its type and its largest value say."""
        kind = channels[cid].dtype
        return math.inf if kind.kind != "u" or kind.itemsize > 2 else largest[cid] if largest[cid] in ENDS else int(np.iinfo(kind).max)
    return {cid: level(np.concatenate([found for found, _ in bands]), np.concatenate([uniform for _, uniform in bands]), end_of(cid)) for cid, bands in parts.items()}
