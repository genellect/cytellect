"""Which colour of an image shows the nuclei, by its pixels: asked only where no name says it.

Nuclei are compact and lie apart, whatever they were stained with; the skeleton, the membranes, the organelles and the body of a
cell are not. So the bright parts of each colour are outlined roughly, and a colour whose parts are nearly convex, while those of
every other colour are clearly less so, shows the nuclei. Of several such colours it is the one that fills them evenly: a nucleolus
or a spot is brighter than its nucleus. In doubt it says nothing: two even colours of the nuclei (DAPI and EdU), cells that lie
apart, a single cell, sections that are full of nuclei. It can be wrong in one image, so all images with the same colours are asked
together. What it says decides where the detector looks first, and no value: the researcher sees the outlines before they are used,
and can name another colour. How often it was right: docs/validation.md.

In doubt the colour that comes first in the same order is still named, as the likely one: something has to be looked at first. It is
kept apart, and counts only where nothing else says which colour it is. In a colour picture, whose red, green and blue were chosen for
the eye, it is blue: that is how nuclei are drawn. Blue that shows next to nothing beside the others is no answer, though: a JPEG leaves
a trace of every colour in it.
"""
from __future__ import annotations

from collections.abc import Mapping

import numpy as np
from scipy import ndimage

SIDE = 512  # pixels of the small copy that is looked at
SMALLEST = 30  # pixels of a part
FEWEST = 5  # parts: nuclei come in numbers
CONVEX, AHEAD = 0.9, 0.1  # how much of its convex hull a part fills (weighted by area), and how far the next colour stays behind
UNEVEN = 0.7  # the most that the brightness varies within a part
EVEN, EVENER = 0.5, 1.4  # the same of one among several colours with convex parts, and how much more it has to vary in the next
COVERED = (0.005, 0.5)  # share of the image
SHOWN = 0.25  # the least contrast of blue in a colour picture, as a share of the strongest colour's


def _parts(plane: np.ndarray) -> tuple[int, float, float, float] | None:
    """The bright parts of a plane: how many, how convex, how uneven, and how much of the image they cover."""
    from skimage.filters import threshold_otsu
    from skimage.measure import label, regionprops

    step = max(1, round(max(plane.shape) / SIDE))
    height, width = (side // step * step for side in plane.shape)
    if min(height, width) < 32 * step:
        return None
    small = np.add.reduceat(np.add.reduceat(plane[:height, :width].astype(np.float32), np.arange(0, height, step), axis=0), np.arange(0, width, step), axis=1)
    if not np.isfinite(small).all():
        return None
    low, high = np.percentile(small, (1, 99.8))
    if high <= low:
        return None
    small = np.clip((small - low) / (high - low), 0, 1)
    smooth = ndimage.gaussian_filter(small, 1.5)
    ground = ndimage.minimum_filter(ndimage.gaussian_filter(smooth, 8), 101)
    root = np.sqrt(np.maximum(smooth - ground, 0))
    if root.max() <= root.min():
        return None
    parts = label(ndimage.binary_fill_holes(ndimage.binary_opening(root > threshold_otsu(root))))
    found = [part for part in regionprops(parts, intensity_image=small) if part.area >= SMALLEST]
    if not found:
        return None
    areas = np.array([part.area for part in found], np.float64)
    inside = [small[part.slice][part.image] for part in found]
    uneven = np.array([values.std() / max(float(values.mean()), 1e-6) for values in inside])
    share = areas / areas.sum()
    return len(found), float(share @ np.array([part.solidity for part in found])), float(share @ uneven), float(areas.sum() / small.size)


def _contrast(plane: np.ndarray) -> float:
    step = max(1, round(max(plane.shape) / SIDE))
    low, high = np.percentile(plane[::step, ::step], (1, 99.8))
    return float(high) - float(low)


def nuclei_among(planes: Mapping[str, np.ndarray], *, drawn: bool = False) -> tuple[str | None, str | None]:
    """The colour of an image that shows its nuclei, or None where the pixels do not tell; and, only there, the one that is most like
    it, or None where no colour shows anything. ``planes``: at least two of its colours, without transmitted light.
    ``drawn``: they are the red, green and blue of a colour picture."""
    told = {name: parts for name, plane in planes.items() if (parts := _parts(plane)) is not None} if len(planes) > 1 else {}
    if not told:
        return None, None
    best = max(convex for _, convex, _, _ in told.values())
    near = sorted((name for name in told if best - told[name][1] < AHEAD), key=lambda name: told[name][2])
    count, convex, uneven, covered = told[near[0]]
    evenest = len(near) == 1 or uneven <= EVEN and told[near[1]][2] >= EVENER * uneven
    if evenest and count >= FEWEST and convex >= CONVEX and uneven <= UNEVEN and COVERED[0] <= covered <= COVERED[1]:
        return near[0], None
    if drawn and "blue" in told and _contrast(planes["blue"]) >= SHOWN * max(map(_contrast, planes.values())):
        return None, "blue"
    return None, near[0]
