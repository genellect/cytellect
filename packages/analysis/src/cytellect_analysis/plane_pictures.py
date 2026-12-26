"""Pictures of planes of any type and size, for the screen only; nothing is measured on them.

A plane of 8 or 16 bits up to 4,096 px a side is drawn pixel by pixel in images.py, as ever. A larger one is made smaller by
a whole number, so that the longest side of its picture is at most 4,096 px: what a screen shows of it at once, and what
every browser draws. Values of other types are put between black and white by their own range, not by steps of 1.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .field_bands import band_rows, let_go
from .pixel_values import extremes, numbers

LONGEST_SIDE = 4096
SAMPLED = 2 ** 24  # pixels from which a percentile between the extremes is taken: all of a plane up to 4,096 x 4,096


def drawn_as_before(plane: np.ndarray) -> bool:
    return plane.dtype in (np.uint8, np.uint16) and max(plane.shape) <= LONGEST_SIDE


def percentile_values(plane: np.ndarray, low: float, high: float) -> tuple[float, float] | None:
    """Two percentiles of the pixels that hold a number; None if there are none. The smallest and the largest value are
    exact; between them a plane of more pixels than ``SAMPLED`` is asked at every second, third ... row and column."""
    ends = extremes(plane)
    if ends is None:
        return None
    step = max(1, math.ceil(math.sqrt(plane.size / SAMPLED)))
    some = numbers(np.asarray(plane[::step, ::step]))
    let_go(plane)
    if not some.size:
        return ends
    return (ends[0] if low == 0 else float(np.percentile(some, low)), ends[1] if high == 100 else float(np.percentile(some, high)))


def reduction(shape: tuple[int, ...], side: int = LONGEST_SIDE) -> int:
    """How many pixels of the plane, across and down, make one of its picture."""
    return max(1, math.ceil(max(shape) / side))


def means_of_squares(gray: np.ndarray, by: int) -> np.ndarray:
    """An 8-bit gray picture in which one pixel is the mean of a square of ``by`` x ``by``, at the edge of those that exist."""
    starts = [np.arange(0, length, by) for length in gray.shape]
    sums = np.add.reduceat(np.add.reduceat(gray, starts[0], axis=0, dtype=np.uint32), starts[1], axis=1)
    counts = np.outer(*(np.minimum(by, length - own) for own, length in zip(starts, gray.shape, strict=True)))
    return ((2 * sums + counts) // (2 * counts)).astype(np.uint8)


def gray_picture(plane: np.ndarray, low: float, high: float, gain: float = 1.0, side: int = LONGEST_SIDE
                 ) -> tuple[np.ndarray, dict[str, Any]]:
    """The plane as 8-bit gray, and how it was made. A pixel without a number is black."""
    by = reduction(plane.shape, side)
    ends, levels = extremes(plane) or (0.0, 0.0), percentile_values(plane, low, high) or (0.0, 0.0)
    span = levels[1] - levels[0]
    if plane.dtype in (np.uint8, np.uint16):
        span = max(span, 1.0)
    elif not span > 0:
        span = 1.0
    parts = []
    for rows in band_rows(plane.shape, multiple=by):
        values = np.asarray(plane[rows], dtype=np.float64)
        held = np.isfinite(values)
        gray = (np.clip((np.where(held, values, levels[0]) - levels[0]) / span * gain, 0, 1) * 255).astype(np.uint8)
        let_go(plane)
        parts.append(gray if by == 1 else means_of_squares(gray, by))
    return np.concatenate(parts), {
        "source_min": ends[0], "source_max": ends[1], "percentile_low_value": levels[0], "percentile_high_value": levels[1],
        "normalization_span": span, "display_black_value": levels[0], "display_white_value": levels[0] + span / gain,
        "constant_plane": ends[0] == ends[1], **({"pixels_per_picture_pixel": by} if max(plane.shape) > LONGEST_SIDE else {})}
