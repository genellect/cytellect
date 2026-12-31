"""Circularity of one labelled object: ``4πA / P²`` with a resolution-robust perimeter.

Definitions are in docs/methods.md, "Circularity (2026-12-21)". ``A`` is the object's pixel count. ``P`` is the length
of its outer outline traced at sub-pixel precision (marching squares at the half level of the binary mask) and
smoothed along the outline with a Gaussian whose standard deviation is a fixed fraction of the object's equivalent
radius ``sqrt(A/π)``. The pixel-edge perimeter (scikit-image ``perimeter`` or ``perimeter_crofton``) grows with the
staircase of a jagged outline, so its circularity changed by up to 0.17 (90th percentile) when public nucleus masks
were sampled at half resolution; the smoothed outline changed by at most 0.034 for nuclei of 384 px or more. Scaling the
smoothing to the object's size keeps the definition the same at any pixel size. Pixel values are never read.
"""
from __future__ import annotations

import math

import numpy as np

# The smoothing of the outline, as a fraction of the equivalent radius (chosen on public nucleus masks, see methods).
SMOOTHING_FRACTION = 0.1


def circularity(mask: np.ndarray) -> float | None:
    """``4πA/P²`` of the object in a 2-D boolean ``mask`` (one object, cropped or not), clipped to 1; None when the
    outline cannot be traced (fewer than 3 pixels)."""
    from scipy import ndimage

    mask = np.asarray(mask, dtype=bool)
    area = int(mask.sum())
    if mask.ndim != 2 or area < 3:
        return None
    from skimage.measure import find_contours

    contours = find_contours(np.pad(mask, 2).astype(np.float64), 0.5)
    if not contours:
        return None
    outline = max(contours, key=len)
    if len(outline) < 4:
        return None
    sigma = SMOOTHING_FRACTION * math.sqrt(area / math.pi)
    if sigma > 0:
        outline = np.stack([ndimage.gaussian_filter1d(outline[:, axis], sigma, mode="wrap") for axis in (0, 1)], axis=1)
    steps = np.diff(np.vstack([outline, outline[:1]]), axis=0)
    perimeter = float(np.hypot(steps[:, 0], steps[:, 1]).sum())
    if not perimeter > 0:
        return None
    return min(1.0, 4.0 * math.pi * area / perimeter ** 2)
