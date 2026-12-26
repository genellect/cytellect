"""Do these pictures show one place in several colours, or several places? (same-place/1.0.0)

Names such as ``WT_c1`` and ``WT_c2`` can mean both: two stains of one field, or two coverslips. The pixels tell. Two stains of
one place look different, but where one of them has something, the other has more, or less, than beside it: their patterns agree,
or oppose each other, when the pictures lie exactly on each other, and at no other shift. Pictures of two places agree there no
better than anywhere else.

Pictures with one thing in the middle, as of single cells, always agree best where they lie on each other, whatever they show. So
those of one name have to agree clearly better than pictures that cannot show the same place: those of two names, and a picture
with the other one turned round. Where they do not, the pixels do not tell. How often all this is right on public images:
docs/validation.md, "One place or several".
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from itertools import combinations

import numpy as np
from scipy import fft, ndimage

LONGEST = 320  # px of the longer side on which the patterns are compared
FINE, WIDE = 1.0, 8.0  # px: what is smaller is noise, what is larger is the light of the microscope
CLOSE, FAR = 2, 16  # px: two colours may lie this far apart; from here on the pictures do not lie on each other
CHANCE = 4.0  # pictures of several places seldom agree more than this
SINGLE = 2.5  # and one pair of them hardly ever by this much more. The mean of several pairs needs less.
MOST = 12.0  # one pair that agrees very well does not speak for the others
MORE = 1.5  # times as much as pictures that cannot show the same place do
ROUND = ((-1, 1), (1, -1), (-1, -1))  # turned over, to the side, and by half a turn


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
    return (own - own.mean()) * np.hanning(plane.shape[0] + 2)[1:-1, None] * np.hanning(plane.shape[1] + 2)[None, 1:-1]


def _agreement(one: np.ndarray, other: np.ndarray) -> float | None:
    """How much better (or worse) two patterns agree on each other than at the other shifts, in standard deviations of these. None
    when that cannot be said: of pictures of two sizes, small ones, and those in which every pixel is the same."""
    if one.shape != other.shape:
        return None
    at_shift = fft.irfft2(fft.rfft2(one) * np.conj(fft.rfft2(other)), one.shape)
    down, across = (np.minimum(np.arange(side), side - np.arange(side)) for side in one.shape)
    distance = np.hypot(down[:, None], across[None])
    elsewhere = at_shift[distance > FAR]
    if elsewhere.size == 0 or not (spread := float(elsewhere.std())):
        return None
    return min(float(np.abs(at_shift[distance <= CLOSE] - elsewhere.mean()).max()) / spread, MOST)


def one_place(fields: Sequence[Sequence[np.ndarray]]) -> bool | None:
    """``fields``: for every name the pictures that would be its colours. One answer for all of them: whoever wrote the names
    meant the same by the last number everywhere. None: the pixels do not tell."""
    patterns = [[_pattern(reduced(plane)) for plane in pictures] for pictures in fields]
    within, turned, between = list[float | None](), list[float | None](), list[float | None]()
    for own, others in zip(patterns, [*patterns[1:], *patterns[:1]], strict=True):
        for a, b in combinations(range(len(own)), 2):
            within.append(_agreement(own[a], own[b]))
            turned += [_agreement(own[a], own[b][::down, ::across]) for down, across in ROUND]
            if own is not others and b < len(others):
                between.append(_agreement(own[a], others[b]))
    found, *controls = ([one for one in some if one is not None] for some in (within, turned, between))
    if not found:
        return None
    if (agree := float(np.mean(found))) < CHANCE:
        return False
    sure = agree >= CHANCE + SINGLE / math.sqrt(len(found)) and all(agree >= MORE * float(np.mean(control)) for control in controls if control)
    return True if sure else None
