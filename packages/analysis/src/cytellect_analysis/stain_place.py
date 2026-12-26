"""Where a stain is (stain-place/1.0.0): in the nucleus, or in the cell around it; and the values of a nucleus that follow from it.

The place is decided once for a stain, from the nuclei of all compared images together and never from their groups. It is read
from the nuclei that have the stain: those whose brighter side, the inside or the ring (stain_ring.py), lies above the limit of
positive nuclei (positive_nuclei.py), and at least the brightest tenth, no fewer than ``FEWEST``. The many without the stain show only
what the antibody binds everywhere. Where the inside of these nuclei is ``NUCLEAR`` times as bright as their ring or more, the
stain is in the nucleus. Between ``OPEN`` a widefield or a thick cell shows either stain so, and a name that is known goes before it.

A stain of the cell is measured over the nucleus and its ring together. The ring alone holds few pixels: between small or
wrongly found nuclei its noise makes positive cells (docs/methods.md, "The place of a stain 1.0.0").
"""
from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, FiniteFloat

from .positive_nuclei import populations
from .regions import RegionModel

VERSION: Literal["stain-place/1.0.0"] = "stain-place/1.0.0"
Place = Literal["nucleus", "cell"]
NUCLEAR, OPEN = 1.8, (1.0, 2.0)
PART, FEWEST = .1, 10

_START, _END = r"(?:^|[^a-z0-9])(?:", r")(?:[^a-z0-9]|$)"
# Stains whose place everybody who uses them knows. A name that is not here only leaves the decision to the pixels.
_NUCLEUS = re.compile(_START + r"ki-?67|mib-?1|edu|brdu|5-?eu|p?h3|histone.*|mcm-?[2-7]|pcna|c-?fos|fos|fosb|c-?jun|egr-?1|p-?rb|p21|p27|p53|"
                      r"(?:γ|gamma|g|y)-?h2a\.?x|h2a\.?x|53bp1|rad51|c-?parp|cleaved parp|parp|tunel|neun|sox-?\d+|pax-?\d+|tbr-?[12]|ctip2|satb2|olig2|oct-?4|"
                      r"nanog|foxp3|lamin.*|npm1|fibrillarin|fbl|nucleolin|ncl" + _END, re.I)
_CELL = re.compile(_START + r"(?:[enp]|ve)-?cadherin|cadherin|cdh\d+|epcam|zo-?1|occludin|claudin-?\d*|integrin.*|cd\d+[a-z]?|pecam-?1?|her2|egfr|glut-?\d|"
                   r"(?:f-?)?actin|phalloidin|(?:α|β|alpha|beta|a|b)?-?(?:iii)?-? ?tubulin|tubb3|tuj-?1|vimentin|desmin|gfap|iba-?1|map-?2|keratin|(?:pan)?-?ck-?\d*|"
                   r"cytokeratin.*|(?:α|alpha|a)?-?sma|collagen.*|laminin|fibronectin|wga|mitotracker.*|tom-?20|cox-?iv|calnexin|gm130|lamp-?[12]|lc3b?|albumin|insulin" + _END, re.I)
_MOVES = re.compile(_START + r"p65|rela|nf-?k-?b|nf-?κ-?b|yap1?|taz|yap/taz|foxo-?\d?a?|fkhr|smad-?\d(?:/\d)?|p-?smad.*|p-?stat-?\d|stat-?\d|nfat.*|irf-?3|tfeb|nrf-?2|"
                    r"β-?catenin|beta-?catenin|b-?catenin|(?:erk|jnk|p38|akt)-?ktr|ktr" + _END, re.I)


class PlaceDecision(RegionModel):
    version: Literal["stain-place/1.0.0"] = VERSION
    place: Place
    # "researcher": chosen by one press. "unknown": neither the pixels nor the name say it, and it is measured in the nucleus.
    found_from: Literal["pixels", "name", "researcher", "unknown"]
    # The inside over the ring, of the nuclei that have the stain. None where no background was subtracted or no ring was found,
    # and where the ring is as dark as the background.
    ratio: Annotated[FiniteFloat, Field(ge=0)] | None
    # How many nuclei it was read from, and how many have a ring.
    read: int
    nuclei: int


def known_place(name: str | None) -> Place | None:
    """The place that a stain is known for by its name; None for one that moves between the two, or that nobody told us."""
    if not name or _MOVES.search(name):
        return None
    inside, around = bool(_NUCLEUS.search(name)), bool(_CELL.search(name))
    return None if inside == around else "nucleus" if inside else "cell"


def moves(name: str | None) -> bool:
    """Whether a stain is known for going into the nucleus and out of it: what one asks of it is the ratio of the two."""
    return bool(name and _MOVES.search(name))


def decide_place(inside: Sequence[float] | np.ndarray, ring: Sequence[float] | np.ndarray, *, above_background: bool, name: str | None = None,
                 chosen: Place | None = None) -> PlaceDecision:
    """``inside`` and ``ring``: the compared brightness of every nucleus and of its ring, NaN where it has none, of all images.
    ``above_background``: whether a background was subtracted, without which their ratio says nothing."""
    within, around = np.asarray(inside, dtype=np.float64), np.asarray(ring, dtype=np.float64)
    if within.shape != around.shape or within.ndim != 1:
        raise ValueError("stain_place_values_invalid")
    known = np.isfinite(within) & np.isfinite(around)
    within, around = within[known], around[known]
    ratio, read = _ratio(within, around) if above_background and within.size else (None, 0)
    named = known_place(name)
    if chosen is not None:
        place, source = chosen, "researcher"
    elif named is not None and (ratio is None or OPEN[0] <= ratio <= OPEN[1]):
        place, source = named, "name"
    elif ratio is None:
        place, source = "nucleus", "unknown"
    else:
        place, source = "nucleus" if ratio >= NUCLEAR else "cell", "pixels"
    return PlaceDecision(place=place, found_from=source, ratio=None if ratio == math.inf else ratio, read=read, nuclei=int(within.size))  # type: ignore[arg-type]


def _ratio(within: np.ndarray, around: np.ndarray) -> tuple[float | None, int]:
    brighter = np.maximum(within, around)
    least = min(max(FEWEST, math.ceil(PART * brighter.size)), brighter.size)
    own = populations(brighter)
    limit = min(own.end if own.limit is None else own.limit, float(np.sort(brighter)[-least]))
    has = brighter >= limit
    inside, ring = float(np.median(within[has])), float(np.median(around[has]))
    # Something in the nuclei and nothing around them, and nothing anywhere, are two different things.
    return (max(inside, 0.0) / ring if ring > 0 else math.inf if inside > 0 else None), int(has.sum())


def cell_mean(inside: float | None, pixels: int, ring: float | None, ring_pixels: int | None) -> float | None:
    """The mean over a nucleus and its ring; that of the nucleus alone where it has no ring. ``pixels``: those with a number."""
    if inside is None or ring is None or not ring_pixels:
        return inside
    return (inside * pixels + ring * ring_pixels) / (pixels + ring_pixels)


def log2_ratio(inside: float | None, ring: float | None, background: float | None) -> float | None:
    """How much brighter a nucleus is than its ring, as log2 of the ratio of the two above the background. None where there is no
    ring or no background, or where one of the two is not above it: nothing can be divided there."""
    if inside is None or ring is None or background is None or inside <= background or ring <= background:
        return None
    return math.log2((inside - background) / (ring - background))
