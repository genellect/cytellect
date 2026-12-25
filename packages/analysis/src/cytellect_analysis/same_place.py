"""Do these pictures show one place in several colours, or several places? (same-place/1.0.0)

Names such as ``WT_c1`` and ``WT_c2`` can mean both: two stains of one field, or two coverslips. The pixels tell. Two stains of
one place look different, but where one of them has something, the other has more, or less, than beside it: their patterns agree,
or oppose each other, when the pictures lie exactly on each other, and at no other shift. Pictures of two places agree there no
better than anywhere else. How often that is right on public images: docs/validation.md, "One place or several".
"""
from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations

import numpy as np
from scipy import fft, ndimage

LONGEST = 320  # px of the longer side on which the patterns are compared
FINE, WIDE = 1.0, 8.0  # px: what is smaller is noise, what is larger is the light of the microscope
CLOSE, FAR = 2, 16  # px: two colours may lie this far apart; from here on the pictures do not lie on each other
ENOUGH = 5.0  # an agreement that chance hardly ever gives
MOST = 12.0  # one pair that agrees very well does not speak for the others


def reduced(plane: np.ndarray) -> np.ndarray:
    """A copy to compare: the mean of blocks of pixels, so many that the longer side is at most ``LONGEST``."""
    by = max(1, -(-max(plane.shape) // LONGEST))
    rows, columns = (max(1, side // by) for side in plane.shape)
    own = plane[:rows * by, :columns * by].astype(np.float64)
    if not np.isfinite(own).all():
        known = own[np.isfinite(own)]
        own = np.where(np.isfinite(own), own, np.median(known) if known.size else 0.0)
    return own.reshape(rows, -1, columns, own.shape[1] // columns).mean((1, 3))


def _pattern(plane: np.ndarray) -> np.ndarray:
    """What the picture shows, without how bright it is: every value by its rank, without noise and without slow changes."""
    values, place, count = np.unique(plane, return_inverse=True, return_counts=True)
    ranks = (np.cumsum(count) - (count + 1) / 2)[place].reshape(plane.shape) / plane.size
    own = ndimage.gaussian_filter(ranks, FINE) - ndimage.gaussian_filter(ranks, WIDE)
    own = (own - own.mean()) * np.hanning(plane.shape[0] + 2)[1:-1, None] * np.hanning(plane.shape[1] + 2)[None, 1:-1]
    return fft.rfft2(own)


def _agreement(one: np.ndarray, other: np.ndarray, shape: tuple[int, int]) -> float:
    """How much better (or worse) two patterns agree on each other than at the other shifts, in standard deviations of these."""
    at_shift = fft.irfft2(one * np.conj(other), shape)
    down, across = (np.minimum(np.arange(side), side - np.arange(side)) for side in shape)
    distance = np.hypot(down[:, None], across[None])
    elsewhere = at_shift[distance > FAR]
    if elsewhere.size == 0 or not (spread := float(elsewhere.std())):
        return 0.0
    return float(np.abs(at_shift[distance <= CLOSE] - elsewhere.mean()).max()) / spread


def one_place(fields: Sequence[Sequence[np.ndarray]]) -> bool:
    """``fields``: for every name the pictures that would be its colours. One answer for all of them: whoever wrote the names
    meant the same by the last number everywhere."""
    found = []
    for pictures in fields:
        copies = [reduced(plane) for plane in pictures]
        patterns = [_pattern(copy) for copy in copies]
        for a, b in combinations(range(len(pictures)), 2):
            same = pictures[a].shape == pictures[b].shape
            found.append(min(_agreement(patterns[a], patterns[b], copies[a].shape), MOST) if same else 0.0)
    return bool(found) and float(np.mean(found)) >= ENOUGH
