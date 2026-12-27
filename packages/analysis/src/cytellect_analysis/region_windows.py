"""Places in an image: the bounding box in which a region is read (masks.region_boxes), and what lies around it."""
from __future__ import annotations

Window = tuple[slice, slice]


def grown(window: Window, margin: int, shape: tuple[int, ...]) -> Window:
    """The window with ``margin`` more pixels on each side, cut at the border of the image."""
    rows, columns = window
    return (slice(max(rows.start - margin, 0), min(rows.stop + margin, shape[0])),
            slice(max(columns.start - margin, 0), min(columns.stop + margin, shape[1])))


def inside(inner: Window, outer: Window) -> Window:
    """Where ``inner`` lies in an array that was cut out with ``outer``."""
    return (slice(inner[0].start - outer[0].start, inner[0].stop - outer[0].start),
            slice(inner[1].start - outer[1].start, inner[1].stop - outer[1].start))
