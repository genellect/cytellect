"""The ring around every nucleus (stain-ring/1.0.0): the brightness of the cell next to its nucleus, without an outline of the cell.

A pixel belongs to the ring of a nucleus when it lies in no nucleus, more than ``GAP_UM`` and at most ``REACH_UM`` from the
outline of this one, and nearer to it than to every other. A pixel as near to two nuclei belongs to neither. Where the cells
stand so close that nothing is left between them a nucleus has no ring: that is said, and stops nothing.

Lengths are those of the recorded pixel size. Without one the middle nucleus of the image is taken to be ``NUCLEUS_UM`` wide.
Every nucleus is read in its own window, so a field of any size needs no more memory than its largest nucleus.

Definitions and the images that it was tried on: docs/methods.md, "The ring around a nucleus 1.0.0".
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from scipy import ndimage

from .field_bands import label_areas, let_go
from .pixel_values import mean, numbers
from .regions import Calibration2D

VERSION: Literal["stain-ring/1.0.0"] = "stain-ring/1.0.0"
GAP_UM, REACH_UM, NUCLEUS_UM = .5, 3.0, 12.0
# How many nuclei are read before the pages of the planes are let go.
NUCLEI_AT_ONCE = 1024

Positive = Annotated[FiniteFloat, Field(gt=0)]


class RingProvenance(BaseModel):
    """What the rings of one field were: the lengths that were asked for, and the size of a pixel that they were measured with."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, revalidate_instances="always")
    version: Literal["stain-ring/1.0.0"] = VERSION
    gap_um: Positive
    reach_um: Positive
    pixel_size_y_um: Positive
    pixel_size_x_um: Positive
    # "nuclei": no pixel size is recorded, and the middle nucleus was taken to be 12 µm wide.
    pixel_size_from: Literal["calibration", "nuclei"]


@dataclass(frozen=True)
class Ring:
    """The ring of one nucleus: how many of its pixels hold a number, and their mean, by channel."""
    pixels: dict[str, int]
    mean: dict[str, float | None]


def ring_size(labels: np.ndarray, calibration: Calibration2D | None) -> RingProvenance:
    """The lengths for one field. A ring is never thinner than a pixel, and begins at the first pixel outside the nucleus."""
    if calibration is not None:
        down, across, source = calibration.pixel_size_y_um, calibration.pixel_size_x_um, "calibration"
    else:
        areas = list(label_areas(labels).values())
        down = across = NUCLEUS_UM / (2 * math.sqrt(float(np.median(areas)) / math.pi)) if areas else 1.0
        source = "nuclei"
    return RingProvenance(gap_um=min(GAP_UM, down / 2, across / 2), reach_um=max(REACH_UM, down, across),
                          pixel_size_y_um=down, pixel_size_x_um=across, pixel_size_from=source)  # type: ignore[arg-type]


def ring_mask(labels: np.ndarray, label: int, size: RingProvenance) -> np.ndarray:
    """The pixels of the ring of one nucleus in a part of the field that holds it and twice its reach around it."""
    steps = (size.pixel_size_y_um, size.pixel_size_x_um)
    distance = ndimage.distance_transform_edt(labels != label, sampling=steps)
    ring = (labels == 0) & (distance > size.gap_um) & (distance <= size.reach_um)
    others = (labels != 0) & (labels != label)
    if others.any():
        ring &= distance < ndimage.distance_transform_edt(~others, sampling=steps)
    return ring


def measure_rings(channels: Mapping[str, np.ndarray], labels: np.ndarray, boxes: Mapping[int, tuple[slice, slice]], size: RingProvenance) -> dict[int, Ring]:
    """``boxes``: the bounding box of every nucleus (masks.region_boxes). Nothing is modified."""
    margin = [math.ceil(2 * size.reach_um / step) + 1 for step in (size.pixel_size_y_um, size.pixel_size_x_um)]
    found: dict[int, Ring] = {}
    for number, (label, box) in enumerate(boxes.items()):
        window = tuple(slice(max(0, side.start - more), side.stop + more) for side, more in zip(box, margin, strict=True))
        ring = ring_mask(np.asarray(labels[window]), label, size)
        pixels, means = {}, dict[str, float | None]()
        for channel, plane in channels.items():
            held = numbers(np.asarray(plane[window])[ring])
            pixels[channel], means[channel] = int(held.size), mean(held) if held.size else None
        found[label] = Ring(pixels, means)
        if number % NUCLEI_AT_ONCE == 0:
            let_go(labels, *channels.values())
    return found
