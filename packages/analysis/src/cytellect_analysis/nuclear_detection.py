"""Nuclei at the size at which they explain the image (protocols nuclear-size/1.2.0 and 1.3.0).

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

Under 1.3.0 the copy no longer ends at what one run of the detector holds: where nuclei are narrower than 15 px in the
finest copy of 1.2.0, the detector also looks at an enlarged one, in tiles if need be (field_tiles.py), and a field
beyond 4,096 px is searched in windows of it and then detected as a whole at the size found there
(``detect_sized_field``). And it does not count objects that are far wider than most of the same detection
(``_without_outsized``), nor takes the wide objects of one copy for the whole nuclei of another that lie beside them
(``_misses``): under 1.2.0 a bright band of tissue in the field set the size, and hundreds of small nuclei were lost. Where none of
this applies, the two protocols are the same; ``_misses`` can decide by itself, without anything wide in the image. What an
enlarged copy shows without standing out from the noise of the image does not count, nor do the blocks of a flat JPEG (nuclear_noise.py).

Nothing here looks at where an image comes from, and measurements use the original pixels as before. The methods that
were compared, the images and the results, failures included: docs/public-nuclear-size-validation.md.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from typing import Any

import numpy as np
from scipy import ndimage as ndi
from skimage.feature import peak_local_max
from skimage.filters import threshold_otsu
from skimage.segmentation import watershed
from skimage.transform import resize

from .engine import nuclear_detection_shape
from .field_bands import band_rows, label_areas, let_go
from .nuclear_noise import noise_of, only_blocks, stands_out
from .nuclear_scale import (
    MINIMUM_DETECTION_SIDE,
    TARGET_DIAMETER_PX,
    background_opening_side,
    estimate_nuclear_diameter,
)
from .nuclear_scale import PROTOCOL as COMPONENT_PROTOCOL
from .nuclear_scale import PROTOCOLS as EARLIER_PROTOCOLS

PROTOCOL_1_2 = "nuclear-size/1.2.0"
PROTOCOL = "nuclear-size/1.3.0"
PROTOCOLS = (*EARLIER_PROTOCOLS, PROTOCOL_1_2, PROTOCOL)
MAXIMUM_LOOKS = 3  # detections of one field, and one of an enlarged copy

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

# 1.3.0, set on crops of development images, some of them binned: nuclei of 4.5 to 33 px, copies enlarged up to four times.
# Below 22 px this rule raised F1 at IoU 0.5 from 0.61 to 0.80 (docs/public-nuclear-size-validation.md).
SMALL_DIAMETER_PX = 15  # nuclei narrower than this in the finest copy of one run ask for a larger one ...
ENLARGED_DIAMETER_PX = 20  # ... in which they have the least width that StarDist finds well ...
LARGEST_ENLARGEMENT = 3  # ... at nine times the work at most: four times found hardly more
LEAST_FOUND_PX = 5  # the smallest objects that StarDist finds on any copy: 4 to 6 px in 330 detections of 165 images
OUTSIZED = TARGET_DIAMETER_PX / LEAST_FOUND_PX  # so beside whole nuclei of 40 px there is nothing so many times smaller

# The windows in which the size is looked for in a field beyond one run.
WINDOWS, WINDOW_PX = 3, 2048
BLOCK_PX = 64  # what the windows are chosen by: the contrast within blocks of this size
EMPTY_WINDOW = 0.5  # a window with less than this part of the contrast of the first one says little about nuclei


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


def _without_outsized(labels: np.ndarray) -> tuple[np.ndarray, int, float]:
    """The labels without objects that are no nuclei, because most objects of the same detection are so much smaller: a band
    of bright tissue, a fold, the glow of an edge. And how many those were, and the usual width of the objects.

    A copy that shows whole nuclei as wide as the detector finds them best shows nothing that is ``OUTSIZED`` times smaller.
    So either the wide objects are not nuclei, or the copy is too fine for them, and a coarser one shows them alone.
    """
    width = 2.0 * np.sqrt(np.bincount(labels.ravel()) / math.pi)
    width[0] = 0.0
    ordered = np.sort(width[width > 0])
    usual = float(ordered[ordered.size // 2]) if ordered.size else 0.0
    outsized = width > OUTSIZED * usual
    return (np.where(outsized[labels], 0, labels) if outsized.any() else labels), int(outsized.sum()), usual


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
    judged: np.ndarray  # the labels without outsized objects
    outsized: int  # how many those are
    noise: int  # how many objects were found that are noise or blocks of a JPEG (nuclear_noise.py): then none of them counts
    opened: dict[float, float] = field(default_factory=dict)

    def left_open(self, sigma: float) -> float:
        """The part of the image's structure that these nuclei do not explain, against a background of this smoothness."""
        if sigma not in self.opened:
            self.opened[sigma] = self.structure.left_open(self.judged[self.structure.places], sigma)
        return self.opened[sigma]

    @property
    def on_the_copy(self) -> float:
        """How wide the detector saw the nuclei: their typical diameter in pixels of the detection copy."""
        return self.diameter * self.copy / max(self.labels.shape)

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


def _misses(look: _Look, other: _Look) -> bool:
    """Whether most of the nuclei of another detection lie beside those of this one. Whole nuclei cover their pieces."""
    size = np.bincount(other.judged.ravel())
    covered = np.bincount(other.judged[look.judged > 0], minlength=size.size)
    there = size > 0
    there[0] = False
    return 2 * int((there & (2 * covered < size)).sum()) > int(there.sum())


def _choose(looks: list[_Look], protocol: str) -> _Look:
    """The detection that explains the image best; among equal ones the one with whole nuclei, not with their pieces."""
    shares = _shares(looks)
    best = max(shares)
    equal = [look for look, share in zip(looks, shares, strict=True) if look.nuclei and share >= EXPLAINED_EQUALLY * best]
    if best <= 0 or not equal:
        return min(looks, key=lambda look: (look.nuclei, -look.copy))
    if protocol != PROTOCOL_1_2:  # fewer nuclei are the whole ones only where they cover the others
        first = looks[shares.index(best)]
        equal = [look for look in equal if not _misses(look, first)]
    fewest = min(look.nuclei for look in equal)
    return min((look for look in equal if look.nuclei <= SAME_NUMBER * fewest),
               key=lambda look: abs(math.log(look.on_the_copy / TARGET_DIAMETER_PX)))


def _coarsest(shape: tuple[int, ...]) -> int:
    """The least long side of a detection copy on which there is something to see."""
    return max(MINIMUM_DETECTION_SIDE, math.ceil(MINIMUM_SHORT_SIDE * max(shape) / min(shape)))


def _enlarged_side(shape: tuple[int, ...], diameter_px: float) -> float | None:
    """The long side of the copy that nuclei of this size ask for, if that is a larger one than a single run takes."""
    length, finest = max(shape), max(nuclear_detection_shape((shape[0], shape[1])))
    side = length * min(LARGEST_ENLARGEMENT, ENLARGED_DIAMETER_PX / diameter_px)
    return None if diameter_px * finest / length >= SMALL_DIAMETER_PX or side < MINIMUM_DETECTION_SIDE else side


def _told(look: _Look, share: float) -> dict[str, Any]:
    """A detection as the record holds it."""
    return {"reason": look.reason, "looked_for_diameter_px": look.expected, "detection_max_side_px": look.side,
            "detection_long_side_px": look.copy, "nuclei": look.nuclei + look.outsized + look.noise,
            "typical_diameter_px": look.diameter or None, "explained_share": round(share, 4),
            **({"outsized": look.outsized} if look.outsized else {}), **({"noise": look.noise} if look.noise else {})}


def detect_sized_nuclei(image: np.ndarray, detect: Callable[[int | None, int], tuple[np.ndarray, dict]], *,
                        diameter_px: float | None = None, protocol: str = PROTOCOL) -> tuple[np.ndarray, dict, dict[str, Any]]:
    """The labels that are kept, the engine's record of them, and how their size was found.

    ``detect(side, number)`` runs the detector on a copy whose long side is at most ``side`` (None: the finest copy that
    one run takes; a larger one than that is meant to be made in tiles) and returns labels in original coordinates;
    ``number`` counts from 0. ``diameter_px`` is the diameter of a nucleus when it is given: the image is then not asked,
    and the detection nearest to that size is kept.
    """
    if protocol not in (PROTOCOL_1_2, PROTOCOL):
        raise ValueError("nuclear_scale_protocol_invalid")
    record: dict[str, Any] = {"protocol": protocol, "diameter_source": "image" if diameter_px is None else "given"}
    if diameter_px is None:
        record.update(estimate_nuclear_size(image))
    elif math.isfinite(diameter_px) and diameter_px > 0:
        record["diameters_px"] = [float(diameter_px)]
    else:
        raise ValueError("nuclear_scale_diameter_invalid")
    length, finest = max(image.shape), max(nuclear_detection_shape(image.shape))
    coarsest = min(finest, _coarsest(image.shape))
    structure = _Structure(image)
    grain = cache(lambda: noise_of(image))  # needed only for an enlarged copy
    looks: list[_Look] = []

    allowed = MAXIMUM_LOOKS

    def look(size: float, expected: float | None = None, *, reason: str, enlarged: bool = False, more: bool = False) -> bool:
        """One more detection; False if there were enough, or one at about this size already. ``more``: beyond the three."""
        nonlocal allowed
        size = round(size) if enlarged else min(finest, max(coarsest, round(size)))
        if (len(looks) == allowed + (enlarged or more)
                or any(max(size, old.copy) <= SAME_SIZE * min(size, old.copy) for old in looks)):
            return False
        allowed += enlarged or more
        side = None if size == finest else int(size)
        labels, engine = detect(side, len(looks))
        copy = max(nuclear_detection_shape(image.shape, detection_max_side=side, in_tiles=enlarged))
        judged, outsized, usual = (labels, 0, 0.0) if protocol == PROTOCOL_1_2 else _without_outsized(labels)
        diameter, nuclei = _typical_diameter(judged)
        if outsized:  # clumps of any size may lie between: their area does not tell the size of the nuclei
            diameter = usual
        noise = 0
        if protocol != PROTOCOL_1_2 and nuclei and (
                not stands_out(image, judged, grain()) if reason == "enlarged" else only_blocks(image, np.bincount(judged.ravel())[1:])):
            judged, noise, nuclei, outsized, diameter = np.zeros_like(judged), nuclei + outsized, 0, 0, 0.0
        looks.append(_Look(expected, side, copy, labels, engine, nuclei, diameter, reason, structure, judged, outsized, noise))
        return True

    def in_pieces(found: _Look) -> bool:
        return found.expected is not None and found.diameter < SMALLER_THAN_EXPECTED * found.expected

    def look_enlarged(best: _Look, *, certain: bool, last: bool = False) -> None:
        """Small nuclei: the detector found them, or it explains little and the image suggests them. ``certain``: they are
        not the pieces of larger ones, which a coarser copy shows whole."""
        if protocol == PROTOCOL_1_2 or any(old.copy > finest or old.noise for old in looks):
            return
        small = [size for size in record["diameters_px"] if _enlarged_side(image.shape, size)]
        if best.nuclei and not _is_nothing(best, looks) and _enlarged_side(image.shape, best.diameter):
            small = [best.diameter] if certain or small else []
        elif best.explained >= EXPLAINED_WELL:
            small = []
        elif last:  # small nuclei beside something wide, which sets the estimates and what a coarse copy shows
            small += [old.diameter for old in looks if old.outsized and _enlarged_side(image.shape, old.diameter)]
        if small and (side := _enlarged_side(image.shape, min(small))):
            look(side, min(small), reason="enlarged", enlarged=True)

    for size in record["diameters_px"]:
        origin = ("given" if diameter_px is not None else
                  "components" if size == record["component_diameter_px"] else "parts")
        given = _enlarged_side(image.shape, size) if diameter_px is not None and protocol != PROTOCOL_1_2 else None
        look(given or length * TARGET_DIAMETER_PX / size, size, reason=origin, enlarged=given is not None)
    if diameter_px is not None:
        if in_pieces(looks[0]):
            look(looks[0].copy / COARSER, reason="coarser")
        kept = min((old for old in looks if not _is_nothing(old, looks)), default=looks[0],
                   key=lambda old: abs(math.log(old.diameter / diameter_px)))
    else:
        if not looks:
            look(finest, reason="finest")
        best = _choose(looks, protocol)
        look_enlarged(best, certain=not in_pieces(best))
        best = _choose(looks, protocol)
        if best.explained < EXPLAINED_WELL or best.diameter > WIDE * length:
            look(finest, reason="finest")
            best = _choose(looks, protocol)
            if best.explained < EXPLAINED_WELL:
                look(min(old.copy for old in looks) / COARSER, reason="coarser")
        elif in_pieces(best):
            look(best.copy / COARSER, reason="coarser")
            best = _choose(looks, protocol)
            if protocol != PROTOCOL_1_2 and best.nuclei and best.on_the_copy < SMALL_DIAMETER_PX:
                look(finest, reason="finest", more=True)  # not pieces, but nuclei on a copy made for something wide
        look_enlarged(_choose(looks, protocol), certain=True, last=True)
        kept = _choose(looks, protocol)
    # Where single blocks of a JPEG are all that the finest copy shows, a coarser one shows several of them as one.
    blocks = any(old.noise and old.reason != "enlarged" for old in looks)
    nothing = blocks or _is_nothing(kept, looks)
    if not blocks and (refused := [old for old in looks if old.noise]):
        # Where it is in doubt whether an enlarged copy shows nuclei, the result is that of 1.2.0, from the detections that are there.
        there = {old.side: (old.labels, old.engine) for old in looks}
        labels, engine, before = detect_sized_nuclei(image, lambda side, number: there[side] if side in there else detect(side, len(looks) + number), protocol=PROTOCOL_1_2)
        before["looks"] += [_told(old, 0.0) for old in refused]
        return labels, engine, {**before, "protocol": protocol}
    if nothing:  # one that found none, if there is one: objects that explain nothing are not nuclei
        kept = max(looks, key=lambda old: (-old.nuclei, old.copy))
    shares = _shares(looks)
    share = shares[looks.index(kept)]
    because = ("nothing_explained" if nothing else "nearest_to_the_given" if diameter_px is not None and len(looks) > 1
               else "only_detection" if len(looks) == 1 else "explains_most" if share == max(shares) else "explains_as_much")
    record.update(
        diameter_px=None if nothing else kept.expected or kept.diameter,
        detection_max_side_px=kept.side, kept=looks.index(kept), kept_because=because,
        looks=[_told(old, share) for old, share in zip(looks, shares, strict=True)])
    return np.zeros_like(kept.labels) if nothing else kept.labels, kept.engine, record


def windows_with_structure(image: np.ndarray) -> list[tuple[slice, slice]]:
    """The parts of a large field that say most about its nuclei: where the pixels differ most from their neighbours."""
    block = [min(BLOCK_PX, length) for length in image.shape]  # in a strip as high or as wide as that is
    height, width = (length // side for length, side in zip(image.shape, block, strict=True))
    contrast = []
    for rows in band_rows((height * block[0], image.shape[1]), multiple=block[0]):
        blocks = image[rows, :width * block[1]].reshape(-1, block[0], width, block[1])
        contrast.append(blocks.std(axis=(1, 3), dtype=np.float64))
        let_go(image)
    grid = np.concatenate(contrast)
    grid = np.minimum(grid, np.percentile(grid, 99))  # a few bright specks do not make a window
    size = [min(WINDOW_PX // side, length) for side, length in zip(block, grid.shape, strict=True)]
    summed = np.pad(grid, ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)
    places = [range(0, length - part + 1, max(1, part // 4)) for length, part in zip(grid.shape, size, strict=True)]
    found = {(y, x): float(summed[y + size[0], x + size[1]] - summed[y, x + size[1]] - summed[y + size[0], x] + summed[y, x])
             for y in places[0] for x in places[1]}
    chosen: list[tuple[int, int]] = []
    for place, total in sorted(found.items(), key=lambda item: (-item[1], item[0])):
        if len(chosen) == WINDOWS or chosen and total < EMPTY_WINDOW * found[chosen[0]]:
            break
        if all(abs(place[0] - y) >= size[0] or abs(place[1] - x) >= size[1] for y, x in chosen):
            chosen.append(place)
    return [(slice(y * block[0], min(image.shape[0], y * block[0] + WINDOW_PX)),
             slice(x * block[1], min(image.shape[1], x * block[1] + WINDOW_PX))) for y, x in chosen]


def detect_sized_field(image: np.ndarray, detect: Callable[[np.ndarray, int | None, int], tuple[np.ndarray, dict]], *,
                       diameter_px: float | None = None, protocol: str = PROTOCOL) -> tuple[np.ndarray, dict, dict[str, Any]]:
    """``detect_sized_nuclei`` for a field that is too large to be looked at several times as a whole.

    The size is looked for in up to three windows of it, each as a field of its own; the middle one of the sizes is used
    for every tile of the whole. ``detect(part, side, number)`` detects in the field or in a window of it.
    """
    record: dict[str, Any] = {"protocol": protocol, "diameter_source": "image" if diameter_px is None else "given"}
    count, chosen = 0, None
    if diameter_px is None:
        windows = []
        for window in windows_with_structure(image):
            part = np.array(image[window])
            before = count

            def one(side: int | None, number: int, part: np.ndarray = part, before: int = before) -> tuple[np.ndarray, dict]:
                return detect(part, side, before + number)

            _, _, found = detect_sized_nuclei(part, one, protocol=protocol)
            count += len(found["looks"])
            kept = found["looks"][found["kept"]]
            windows.append({"window_yx": [[side.start, side.stop] for side in window],
                            "scale": kept["detection_long_side_px"] / max(part.shape), **found})
        record["windows"] = windows
        with_nuclei = sorted((one for one in windows if one["diameter_px"]), key=lambda one: one["diameter_px"])
        chosen = with_nuclei[(len(with_nuclei) - 1) // 2] if with_nuclei else None
        record["diameters_px"] = [one["diameter_px"] for one in with_nuclei]
        scale = chosen["scale"] if chosen else 1.0
    elif math.isfinite(diameter_px) and diameter_px > 0:
        record["diameters_px"] = [float(diameter_px)]
        # The same copy as for a window of one run: at its finest, unless the nuclei are small or large.
        part_shape = (min(image.shape[0], WINDOW_PX), min(image.shape[1], WINDOW_PX))
        enlarged = _enlarged_side(part_shape, diameter_px) if protocol != PROTOCOL_1_2 else None
        scale = (enlarged / max(part_shape) if enlarged else
                 min(max(nuclear_detection_shape(part_shape)) / max(part_shape), TARGET_DIAMETER_PX / diameter_px))
    else:
        raise ValueError("nuclear_scale_diameter_invalid")
    length = max(image.shape)
    side = max(_coarsest(image.shape), round(length * scale))
    labels, engine = detect(image, side, count)
    areas = np.sort(np.fromiter(label_areas(labels).values(), np.int64))
    typical = (2.0 * math.sqrt(float(areas[np.searchsorted(np.cumsum(areas), areas.sum() / 2.0)]) / math.pi)
               if areas.size else None)
    looked_for = diameter_px if chosen is None else chosen["diameter_px"]
    record.update(
        diameter_px=looked_for if looked_for and areas.size else typical, detection_max_side_px=side, kept=0,
        kept_because="only_detection" if areas.size else "nothing_explained",
        looks=[{"reason": "given" if diameter_px is not None else "windows", "looked_for_diameter_px": looked_for, "detection_max_side_px": side,
                "detection_long_side_px": max(nuclear_detection_shape(image.shape, detection_max_side=side)),
                "nuclei": int(areas.size), "typical_diameter_px": typical, "explained_share": None}])
    return labels, engine, record
