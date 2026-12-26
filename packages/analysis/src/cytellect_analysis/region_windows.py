"""The part of the image that a step reads for one region: its bounding box, or the whole image on the earlier path."""
from __future__ import annotations

import numpy as np

from .field_bands import in_bands
from .masks import region_boxes
from .options import fast

Window = tuple[slice, slice]


def region_windows(labels: np.ndarray) -> dict[int, Window]:
    """The window of every nonzero label, in label order.

    Both paths give a window with bounds for the same labels, so one loop serves both and only the time differs. A field
    too large to be read in one piece always goes by boxes.
    """
    if fast("measurement") or in_bands(labels.shape):
        return region_boxes(labels)
    whole = (slice(0, labels.shape[0]), slice(0, labels.shape[1]))
    return {int(label): whole for label in np.unique(labels[labels > 0])}


def grown(window: Window, margin: int, shape: tuple[int, ...]) -> Window:
    """The window with ``margin`` more pixels on each side, cut at the border of the image."""
    rows, columns = window
    return (slice(max(rows.start - margin, 0), min(rows.stop + margin, shape[0])),
            slice(max(columns.start - margin, 0), min(columns.stop + margin, shape[1])))


def inside(inner: Window, outer: Window) -> Window:
    """Where ``inner`` lies in an array that was cut out with ``outer``."""
    return (slice(inner[0].start - outer[0].start, inner[0].stop - outer[0].start),
            slice(inner[1].start - outer[1].start, inner[1].stop - outer[1].start))
