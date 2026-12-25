"""The values of a plane, in whatever type its file has them, and the copy that a detector is given.

A measurement is calculated from the values themselves, in 64-bit floats. A pixel that holds no number (NaN, or infinite) is
left out of it and counted. The detectors take 8 or 16 bits: only the copy that they see is brought to 16 bits, on one
straight line, and the line is recorded. A plane of 8 or 16 bits without a sign is its own copy.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Literal, TypeVar

import numpy as np
from pydantic import BaseModel

from .field_bands import band_rows, let_go, scratch_plane

SampleType = Literal["uint8", "uint16", "int8", "int16", "int32", "uint32", "int64", "uint64", "float16", "float32", "float64"]
STEPS = 65535  # of a 16-bit copy
# One stray value far away from all others (a division by almost nothing, a broken pixel) must not press the image into a
# few steps: where the line would be a hundred times longer than all but these percentiles of the pixels need, it ends there.
CENTRAL = (0.01, 99.99)
STRAY = 100
SAMPLE = 2048  # at most so many rows and columns are looked at for these percentiles

Threshold = TypeVar("Threshold", bound=BaseModel)


def is_plane(plane: Any) -> bool:
    """One image plane of whole or floating-point numbers of any size."""
    return isinstance(plane, np.ndarray) and plane.ndim == 2 and plane.dtype.name in SampleType.__args__  # type: ignore[attr-defined]


def sample_code(dtype: np.dtype) -> str:
    """The type as it is written in a hash: |u1 and <u2 for the planes that have always been accepted."""
    return np.dtype(dtype).newbyteorder("<").str


def largest_value(dtype: np.dtype) -> int | float:
    """The largest number that the type holds: a pixel there can be cut off."""
    return int(np.iinfo(dtype).max) if np.dtype(dtype).kind in "iu" else float(np.finfo(dtype).max)


def numbers(pixels: np.ndarray) -> np.ndarray:
    """The pixels that hold a number."""
    return pixels[np.isfinite(pixels)] if pixels.dtype.kind == "f" else pixels


def total(pixels: np.ndarray) -> float:
    """The sum. Whole numbers are added as such, however large they are, and rounded once, at the end."""
    if pixels.dtype.kind == "f" or pixels.dtype.itemsize <= 2:
        return float(pixels.astype(np.float64).sum())
    if pixels.dtype.itemsize <= 4:
        return float(int(pixels.sum(dtype=np.int64)))
    return float((int((pixels >> 32).sum(dtype=np.int64)) << 32) + int((pixels & 0xFFFFFFFF).sum(dtype=np.uint64)))


def mean(pixels: np.ndarray) -> float:
    if pixels.dtype.kind == "f" or pixels.dtype.itemsize <= 2:
        return float(pixels.astype(np.float64).mean())
    return total(pixels) / pixels.size


def missing_pixels(plane: np.ndarray) -> int:
    """How many pixels of a whole plane hold no number."""
    if plane.dtype.kind != "f":
        return 0
    count = 0
    for rows in band_rows(plane.shape):
        count += int(np.count_nonzero(~np.isfinite(plane[rows])))
        let_go(plane)
    return count


def extremes(plane: np.ndarray) -> tuple[float, float] | None:
    """The smallest and the largest number of a plane, or None when it holds none."""
    found = []
    for rows in band_rows(plane.shape):
        values = numbers(plane[rows])
        if values.size:
            found += [float(values.min()), float(values.max())]
        let_go(plane)
    return (min(found), max(found)) if found else None


def whole(plane: np.ndarray) -> bool:
    """Whether a plane holds only whole numbers."""
    if plane.dtype.kind in "iu":
        return True
    for rows in band_rows(plane.shape):
        values = numbers(plane[rows])
        if np.any(values != np.floor(values)):
            return False
        let_go(plane)
    return True


def detector_line(plane: np.ndarray) -> dict[str, Any] | None:
    """How the values become the steps 0 to 65,535 that a detector sees; None for a plane that it takes as it is.

    Whole numbers within 16 bits stay what they are: the same image saved in 16 and in 32 bits is the same to a detector.
    Other values are put on a line from zero, or from the smallest one if any is below zero, to the largest: without
    negative values, the ratio of two of them stays that ratio.
    """
    if plane.dtype in (np.uint8, np.uint16):
        return None
    ends = extremes(plane)
    if ends is None:
        return {"rule": "no pixel holds a number", "value_of_step_0": 0.0, "steps_per_unit": 1.0}
    lowest, highest = ends
    if highest - min(0.0, lowest) <= STEPS and whole(plane):
        return {"rule": "whole numbers, unchanged" if lowest >= 0 else "whole numbers, moved to begin at 0",
                "value_of_step_0": min(0.0, lowest), "steps_per_unit": 1.0}
    black, white = min(0.0, lowest), highest
    step = [math.ceil(length / SAMPLE) for length in plane.shape]
    some = numbers(np.asarray(plane[::step[0], ::step[1]])).astype(np.float64)
    if some.size:
        low, high = (float(value) for value in np.percentile(some, CENTRAL))
        if 0 < STRAY * (high - low) < white - black:
            black, white = low, high
    if not white > black:
        return {"rule": "one value", "value_of_step_0": black, "steps_per_unit": 1.0}
    return {"rule": "linear", "value_of_step_0": black, "steps_per_unit": STEPS / (white - black)}


def on_the_line(values: np.ndarray | float, line: dict[str, Any]) -> np.ndarray:
    """Values as steps of the copy, before they are rounded and cut to 16 bits."""
    return (np.asarray(values, dtype=np.float64) - line["value_of_step_0"]) * line["steps_per_unit"]


def threshold_on_the_line(parameters: Threshold, line: dict[str, Any] | None) -> Threshold:
    """A detector's settings for the copy: the threshold that was given in values of the image, in steps of the copy."""
    if line is None or parameters.threshold is None:  # type: ignore[attr-defined]
        return parameters
    step = float(np.clip(on_the_line(parameters.threshold, line), 0, STEPS))  # type: ignore[attr-defined]
    return parameters.model_copy(update={"threshold": step})


def detector_copy(plane: np.ndarray, file: Path | None = None) -> tuple[np.ndarray, dict[str, Any] | None]:
    """The plane that a detector is given, and the line on which it was made: None, and the plane itself, for 8 and 16 bits.

    A pixel without a number becomes 0, the darkest. The copy of a large field is written to ``file`` if there is one.
    """
    if not is_plane(plane):
        raise ValueError("region_source_shape_or_dtype_invalid")
    line = detector_line(plane)
    if line is None:
        return plane, None
    copy = scratch_plane(plane.shape, np.uint16, file)
    missing = below = above = 0
    for rows in band_rows(plane.shape):
        values = np.asarray(plane[rows])
        held = np.isfinite(values)
        steps = np.rint(on_the_line(np.where(held, values, line["value_of_step_0"]), line))
        missing += int(np.count_nonzero(~held))
        below += int(np.count_nonzero(held & (steps < 0)))
        above += int(np.count_nonzero(held & (steps > STEPS)))
        copy[rows] = np.where(held, np.clip(steps, 0, STEPS), 0).astype(np.uint16)
        let_go(plane, copy)
    return copy, {**line, "source_dtype": plane.dtype.name, "copy_dtype": "uint16", "values_below_the_line": below,
                  "values_above_the_line": above, "pixels_without_a_number": missing}
