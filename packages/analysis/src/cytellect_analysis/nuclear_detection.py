"""Nuclei at the size at which they explain the image (protocol nuclear-size/1.2.0).

Until 1.1.0 (nuclear_scale.py) one estimate of the nucleus size decided the detection copy, and whatever the detector
found there was the result. Where nuclei touch (tissue, embryos, confluent cultures) that estimate is the size of the
clump, and in an empty field that of the noise: a whole embryo, or the field, became one nucleus. Cutting the clumps at
their necks gives a second estimate, which is right there and wrong elsewhere: in a nucleus that fills much of the field
it is the size of the texture, in a noisy image that of the noise. Nothing that is known before a detection tells these
cases apart. After it, the image does. So this protocol

1. makes both estimates (``estimate_nuclear_size``). Where they agree, that of 1.1.0 is used, and a field that it sized
   well gets the detection copy it had before. Where they part, the detector looks at both sizes;
2. measures how much of the image's structure the nuclei found explain (``_Structure``). Most fields need no more than
   this one detection. Where the nuclei explain little, are much smaller than they were looked for, or could be clumps
   that span the field, the detector looks again, up to three times in all: on the finest copy, and on one three times
   coarser, where the texture of a nucleus is gone;
3. keeps the detection that explains the image best, whatever its nuclei measure. No nuclei is a result, too.

Nothing here looks at where an image comes from, and measurements use the original pixels as before. The methods that
were compared, the images and the results, failures included: docs/public-nuclear-size-validation.md.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy import ndimage as ndi
from skimage.feature import peak_local_max
from skimage.filters import threshold_otsu
from skimage.segmentation import watershed
from skimage.transform import resize

from .engine import nuclear_detection_shape
from .nuclear_scale import (
    MINIMUM_DETECTION_SIDE,
    TARGET_DIAMETER_PX,
    background_opening_side,
    estimate_nuclear_diameter,
)
from .nuclear_scale import PROTOCOL as COMPONENT_PROTOCOL
from .nuclear_scale import PROTOCOLS as EARLIER_PROTOCOLS

PROTOCOL = "nuclear-size/1.2.0"
PROTOCOLS = (*EARLIER_PROTOCOLS, PROTOCOL)
MAXIMUM_LOOKS = 3  # detections of one field

# Set on the development images of the validation page, where the result hardly depends on them.
GRID_SIDE = 1024  # nuclei of 10 px in a field of 2,048 px are still 5 px wide
SURROUNDINGS = 0.10  # the foreground is brighter than its surroundings, too: side of the window / long side of the field
MINIMUM_PART_AREA = 9  # grid pixels
AGREEMENT = 1.6  # up to this ratio of the two estimates, the one of 1.1.0 is used
COARSER = 3  # on a copy so much coarser, the texture of a nucleus of 40 px is gone, and StarDist still finds the nucleus
GLARE = 1.5  # brightness beyond this many times that of the usual nucleus, both above the background, does not count
ABOVE_NOISE = 3  # standard deviations of the noise that a nucleus stands above its background
EXPLAINED_WELL = 0.65  # share of the image's structure that the nuclei found explain
EXPLAINED_EQUALLY = 0.9  # two results explain the image equally well: at least this part of the better one
NOTHING_EXPLAINED = 0.02
EXPLAINED_MOSTLY = 0.5  # more than is left open
UNEVEN = 1 / 8  # the background of a field without nuclei varies over no less than this part of its long side
BACKGROUND_SHOWN = 2  # a background shows itself in a field that is this many times wider than it is smooth
SMALLER_THAN_EXPECTED = 0.6  # diameter found / looked for: nuclei in pieces, or touching ones in the estimate
WIDE = 0.25  # a typical object wider than this part of the field's long side can be a clump: the finest copy tells
SAME_SIZE = 1.35  # a copy within this ratio of one already looked at is not looked at again
SAME_NUMBER = 1.5  # up to this ratio, two results count the same nuclei
MINIMUM_SHORT_SIDE = 16  # px of a detection copy: with fewer there is nothing to see, and the detector can fail


def _block_mean(image: np.ndarray, factor: int) -> np.ndarray:
    """Means of whole blocks; a remainder at the lower and right edge is left out."""
    rows, columns = (length // factor for length in image.shape)
    blocks = image[:rows * factor, :columns * factor].reshape(rows, factor, columns, factor)
    return blocks.mean(axis=(1, 3), dtype=np.float64)


def _grid(image: np.ndarray, sigma: float) -> tuple[np.ndarray, int]:
    factor = max(1, min(math.ceil(max(image.shape) / GRID_SIDE), *image.shape))
    return ndi.gaussian_filter(_block_mean(image, factor), sigma), factor


def _typical_diameter(labels: np.ndarray, least: int = 1) -> tuple[float, int]:
    """Equivalent diameter of the object size that covers half of what the objects cover, as in the estimate of 1.1.0,
    so that specks do not count; 0 without objects. And the number of objects, of ``least`` pixels or more."""
    areas = np.sort(np.bincount(labels.ravel())[1:])
    areas = areas[areas >= least]
    if not areas.size:
        return 0.0, 0
    typical = float(areas[np.searchsorted(np.cumsum(areas), areas.sum() / 2.0)])
    return 2.0 * math.sqrt(typical / math.pi), int(areas.size)


def _separated_diameter(image: np.ndarray) -> float | None:
    """Typical diameter (original pixels) of the foreground's parts, touching nuclei cut at their necks."""
    grid, factor = _grid(image, 1.0)
    flat = _flattened(grid)
    if float(flat.max()) == float(flat.min()):
        return None
    window = 2 * math.ceil(max(grid.shape) * SURROUNDINGS / 2) + 1
    foreground = ndi.binary_fill_holes((flat > threshold_otsu(flat))
                                       & (grid > ndi.uniform_filter(grid, window, mode="nearest")))
    depth = ndi.gaussian_filter(ndi.distance_transform_edt(foreground), 1.0)
    peaks = peak_local_max(depth, min_distance=2, threshold_abs=1.0, labels=foreground.astype(np.uint8),
                           exclude_border=False)
    if not len(peaks):
        return None
    seeds = np.zeros(grid.shape, np.int32)
    seeds[tuple(peaks.T)] = np.arange(1, len(peaks) + 1)
    parts = watershed(-depth, seeds, mask=foreground)
    return _typical_diameter(parts, MINIMUM_PART_AREA)[0] * factor or None


def estimate_nuclear_size(image: np.ndarray) -> dict[str, Any]:
    """Typical nucleus diameters (original pixels) that the image suggests: one, two when the estimates part, or none."""
    whole = estimate_nuclear_diameter(image, COMPONENT_PROTOCOL)["diameter_px"]
    parts = _separated_diameter(image)
    sizes = [size for size in (whole, parts) if size]
    if len(sizes) == 2:
        sizes = sizes[:1] if max(sizes) <= AGREEMENT * min(sizes) else sorted(sizes)
    return {"component_diameter_px": whole, "separated_diameter_px": parts, "diameters_px": sizes}


def _surroundings(values: np.ndarray, counted: np.ndarray, sigma: float) -> np.ndarray:
    """Mean of the counted pixels around every pixel (Gaussian weights), on a grid of a quarter of sigma. Pixels beyond the
    edge do not count, so that with a wide sigma this is the mean of all counted pixels."""
    factor = max(1, min(int(sigma / 4), *values.shape))
    weight, total = _block_mean(counted, factor), _block_mean(np.where(counted, values, 0.0), factor)
    everywhere = total.sum() / max(weight.sum(), 1e-9)
    weight, total = (ndi.gaussian_filter(part, sigma / factor, mode="constant") for part in (weight, total))
    mean = (total + 1e-3 * everywhere) / (weight + 1e-3)
    return mean if factor == 1 else resize(mean, values.shape, order=1, mode="edge", anti_aliasing=False)


def _flattened(grid: np.ndarray) -> np.ndarray:
    """The grid without its large-scale background, as in the estimate of 1.1.0."""
    side = background_opening_side(grid.shape)
    return grid - ndi.grey_opening(grid, size=(side, side), mode="nearest")


def _without_glare(grid: np.ndarray) -> np.ndarray:
    """The grid with nothing much brighter than its nuclei usually are.

    A few very bright spots (chromocentres, the condensed bodies of dying cells, dirt) hold more of the squared differences
    than all nuclei together, and a detection of nothing but the spots would explain the image best. What counts is where
    the nuclei are, not how bright a spot in one is. The usual nucleus is what lies above Otsu's threshold, taken on the
    square root, which spots do not set, and above the noise, which it would otherwise be in a nearly empty field.
    """
    flat = np.maximum(_flattened(grid), 0.0)
    contrast = np.sqrt(flat)
    if contrast.max() == contrast.min():
        return grid
    level = float(np.median(flat))
    noise = 1.4826 * float(np.median(np.abs(flat - level)))
    bright = (contrast > threshold_otsu(contrast)) & (flat > level + ABOVE_NOISE * noise)
    if not bright.any():
        return grid
    background, usual = float(np.median(grid[~bright])), float(np.median(grid[bright]))
    return np.minimum(grid, background + GLARE * (usual - background)) if usual > background else grid


class _Structure:
    """The image on the grid of the estimate, and how much of its structure labels leave open.

    Every nucleus is given its own mean, and the rest the mean of its surroundings: a background as smooth as a Gaussian of
    ``sigma`` (grid pixels). What is left open is the part of the squared differences from the same background without
    nuclei: 0 nothing, 1 as much as without any nucleus, more where the labels are wrong.
    """
    def __init__(self, image: np.ndarray) -> None:
        grid, self.factor = _grid(image, 0.7)
        self.grid = _without_glare(grid)
        self.places = np.ix_(*(np.arange(length) * self.factor + self.factor // 2 for length in self.grid.shape))
        self.differences: dict[float, float] = {}

    def smoothness(self, diameter_px: float) -> float:
        """Of a background that follows a glow wider than nuclei of this size, and not the nuclei themselves, however wide
        they are."""
        return max(2.0, 2.0 * diameter_px / self.factor)

    def left_open(self, found: np.ndarray, sigma: float) -> float:
        grid, outside = self.grid, found == 0
        if sigma not in self.differences:
            background = _surroundings(grid, np.ones(grid.shape, bool), sigma)
            self.differences[sigma] = float(((grid - background) ** 2).sum()) + 1e-12
        size, total = np.bincount(found.ravel()), np.bincount(found.ravel(), grid.ravel())
        model = np.where(outside, _surroundings(grid, outside, sigma), (total / np.maximum(size, 1))[found])
        return float(((grid - model) ** 2).sum()) / self.differences[sigma]


def explained_share(image: np.ndarray, labels: np.ndarray, diameter_px: float) -> float:
    """How much of the image's structure the nuclei found explain: 1 all of it, 0 no more than an empty field would. A glow
    wider than nuclei of ``diameter_px`` counts neither for them nor against them."""
    if not labels.any():
        return 0.0
    structure = _Structure(image)
    return 1.0 - structure.left_open(labels[structure.places], structure.smoothness(diameter_px))


@dataclass(frozen=True, eq=False)
class _Look:
    """One detection, and what can be said of it without knowing the truth."""
    expected: float | None  # the diameter that the copy was made for, in original pixels
    side: int | None  # the longest side asked for; None: the finest copy the engine takes
    copy: int  # long side of the detection copy
    labels: np.ndarray
    engine: dict
    nuclei: int
    diameter: float  # typical diameter in original pixels, 0 without nuclei
    reason: str  # why this size was looked at
    structure: _Structure
    opened: dict[float, float] = field(default_factory=dict)

    def left_open(self, sigma: float) -> float:
        """The part of the image's structure that these nuclei do not explain, against a background of this smoothness."""
        if sigma not in self.opened:
            self.opened[sigma] = self.structure.left_open(self.labels[self.structure.places], sigma)
        return self.opened[sigma]

    @property
    def explained(self) -> float:
        """What the nuclei explain on their own terms."""
        return 1.0 - self.left_open(self.structure.smoothness(self.diameter)) if self.nuclei else 0.0


def _shares(looks: list[_Look]) -> list[float]:
    """What every detection explains when each is judged on the terms of all.

    How smooth the background of an image is, is not known. The pieces of a wide nucleus explain its texture as long as the
    background may follow the nucleus around them; a clump, or a whole embryo, explains the image as long as the background
    may not follow a glow. So every detection is judged against the backgrounds that go with the nuclei of each. It has to
    hold against all of them: the root mean square of what is left open counts, in which one good value does not hide a bad
    one, as it would for an embryo, which against the background of its nuclei explains nothing. A background as smooth as
    the field is wide, or smoother, hardly shows itself in the field: it counts in proportion.
    """
    looks_with = [look for look in looks if look.nuclei]
    if not looks_with:
        return [0.0] * len(looks)
    structure = looks_with[0].structure
    terms = [structure.smoothness(look.diameter) for look in looks_with]
    weights = [min(1.0, max(structure.grid.shape) / (BACKGROUND_SHOWN * sigma)) for sigma in terms]

    def share(look: _Look) -> float:
        squares = [weight * look.left_open(sigma) ** 2 for sigma, weight in zip(terms, weights, strict=True)]
        return 1.0 - math.sqrt(sum(squares) / sum(weights))

    return [share(look) if look.nuclei else 0.0 for look in looks]


def _is_nothing(look: _Look, looks: list[_Look]) -> bool:
    """Whether the nuclei found are none: what a coarse copy shows of an empty field explains no more than an uneven
    background would, which varies as much as one can. A nucleus as wide as the field is hard to tell from such a
    background: nuclei that explain more than they leave open, on their own terms, pass as well, unless the detector sees
    nothing at all on the finest copy. In a noisy field a coarser copy can show nuclei that the finest one does not."""
    if look.explained < NOTHING_EXPLAINED:
        return True
    if 1.0 - look.left_open(max(look.structure.grid.shape) * UNEVEN) >= NOTHING_EXPLAINED:
        return False
    return look.explained < EXPLAINED_MOSTLY or not max(looks, key=lambda other: other.copy).nuclei


def _choose(looks: list[_Look], length: int) -> _Look:
    """The detection that explains the image best; among equal ones the one with whole nuclei, not with their pieces."""
    shares = _shares(looks)
    best = max(shares)
    equal = [look for look, share in zip(looks, shares, strict=True) if look.nuclei and share >= EXPLAINED_EQUALLY * best]
    if best <= 0 or not equal:
        return min(looks, key=lambda look: (look.nuclei, -look.copy))
    fewest = min(look.nuclei for look in equal)
    return min((look for look in equal if look.nuclei <= SAME_NUMBER * fewest),
               key=lambda look: abs(math.log(look.diameter * look.copy / length / TARGET_DIAMETER_PX)))


def detect_sized_nuclei(image: np.ndarray, detect: Callable[[int | None, int], tuple[np.ndarray, dict]], *,
                        diameter_px: float | None = None) -> tuple[np.ndarray, dict, dict[str, Any]]:
    """The labels that are kept, the engine's record of them, and how their size was found.

    ``detect(side, number)`` runs the detector on a copy whose long side is at most ``side`` (None: the finest copy the
    engine takes) and returns labels in original coordinates; ``number`` counts from 0. ``diameter_px`` is the diameter
    of a nucleus when it is given: the image is then not asked, and the detection nearest to that size is kept.
    """
    record: dict[str, Any] = {"protocol": PROTOCOL, "diameter_source": "image" if diameter_px is None else "given"}
    if diameter_px is None:
        record.update(estimate_nuclear_size(image))
    elif math.isfinite(diameter_px) and diameter_px > 0:
        record["diameters_px"] = [float(diameter_px)]
    else:
        raise ValueError("nuclear_scale_diameter_invalid")
    length, finest = max(image.shape), max(nuclear_detection_shape(image.shape))
    coarsest = min(finest, max(MINIMUM_DETECTION_SIDE, math.ceil(MINIMUM_SHORT_SIDE * length / min(image.shape))))
    structure = _Structure(image)
    looks: list[_Look] = []

    def look(size: float, expected: float | None = None, *, reason: str) -> bool:
        """One more detection; False if there were enough, or one at about this size already."""
        size = min(finest, max(coarsest, round(size)))
        if len(looks) == MAXIMUM_LOOKS or any(max(size, old.copy) <= SAME_SIZE * min(size, old.copy) for old in looks):
            return False
        side = None if size == finest else int(size)
        labels, engine = detect(side, len(looks))
        diameter, nuclei = _typical_diameter(labels)
        looks.append(_Look(expected, side, max(nuclear_detection_shape(image.shape, detection_max_side=side)), labels,
                           engine, nuclei, diameter, reason, structure))
        return True

    def in_pieces(found: _Look) -> bool:
        return found.expected is not None and found.diameter < SMALLER_THAN_EXPECTED * found.expected

    for size in record["diameters_px"]:
        origin = ("given" if diameter_px is not None else
                  "components" if size == record["component_diameter_px"] else "parts")
        look(length * TARGET_DIAMETER_PX / size, size, reason=origin)
    if diameter_px is not None:
        if in_pieces(looks[0]):
            look(looks[0].copy / COARSER, reason="coarser")
        kept = min((old for old in looks if not _is_nothing(old, looks)), default=looks[0],
                   key=lambda old: abs(math.log(old.diameter / diameter_px)))
    else:
        if not looks:
            look(finest, reason="finest")
        best = _choose(looks, length)
        if best.explained < EXPLAINED_WELL or best.diameter > WIDE * length:
            look(finest, reason="finest")
            best = _choose(looks, length)
            if best.explained < EXPLAINED_WELL:
                look(min(old.copy for old in looks) / COARSER, reason="coarser")
        elif in_pieces(best):
            look(best.copy / COARSER, reason="coarser")
        kept = _choose(looks, length)
    nothing = _is_nothing(kept, looks)
    if nothing:  # one that found none, if there is one: objects that explain nothing are not nuclei
        kept = max(looks, key=lambda old: (-old.nuclei, old.copy))
    shares = _shares(looks)
    share = shares[looks.index(kept)]
    because = ("nothing_explained" if nothing else "nearest_to_the_given" if diameter_px is not None and len(looks) > 1
               else "only_detection" if len(looks) == 1 else "explains_most" if share == max(shares) else "explains_as_much")
    record.update(
        diameter_px=None if nothing else kept.expected or kept.diameter,
        detection_max_side_px=kept.side, kept=looks.index(kept), kept_because=because,
        looks=[{"reason": old.reason, "looked_for_diameter_px": old.expected, "detection_max_side_px": old.side,
                "detection_long_side_px": old.copy, "nuclei": old.nuclei, "typical_diameter_px": old.diameter or None,
                "explained_share": round(share, 4)} for old, share in zip(looks, shares, strict=True)])
    return np.zeros_like(kept.labels) if nothing else kept.labels, kept.engine, record
