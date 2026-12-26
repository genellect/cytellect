"""Nuclei at the size at which they explain the image (protocols nuclear-size/1.2.0 and 1.3.0).

Until 1.1.0 (nuclear_scale.py) one estimate of the nucleus size decided the detection copy, and whatever the detector
found there was the result. Where nuclei touch (tissue, embryos, confluent cultures) the estimate is the size of the
clump, and in an empty field that of the noise: a whole embryo, or the field, became one nucleus. This protocol

1. cuts the foreground at its necks and takes the size of the parts. The estimate of 1.1.0 is kept where the two agree,
   so that a field it sized well gets the detection copy it had before (``estimate_nuclear_size``). Where they part, either
   can be right (nuclei that touch, or the texture within a nucleus), and both sizes are looked at;
2. looks at what the detector found (``detect_sized_nuclei``): how much of the image the nuclei explain, whether they
   have the size that was looked for, and whether they span the field. Most fields need no more than one detection. For
   the others the detector is asked again, up to three times in all: on the finest copy, and on one three times coarser,
   where the texture of a nucleus is gone. The result that explains the image best is kept. No nuclei is a result, too.

Under 1.3.0 the copy no longer ends at what one run of the detector holds: where nuclei are narrower than 15 px in the
finest copy of 1.2.0, the detector also looks at an enlarged one, in tiles if need be (field_tiles.py), and a field
beyond 4,096 px is searched in windows of it and then detected as a whole at the size found there
(``detect_sized_field``). For every other image the two protocols are the same.

Nothing here looks at where an image comes from, and measurements use the original pixels as before. The methods that
were compared, the images and the results, failures included: docs/public-nuclear-size-validation.md.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import ndimage as ndi
from skimage.feature import peak_local_max
from skimage.filters import threshold_otsu
from skimage.segmentation import watershed
from skimage.transform import resize

from .engine import nuclear_detection_shape
from .field_bands import band_rows, label_areas, let_go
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

# Set on the development images of the validation page, where the result hardly depends on them: each was changed by a
# quarter to a half without a change that matters.
GRID_SIDE = 1024  # nuclei of 10 px in a field of 2,048 px are still 5 px wide
SURROUNDINGS = 0.10  # the foreground is brighter than its surroundings, too: side of the window / long side of the field
MINIMUM_PART_AREA = 9  # grid pixels
AGREEMENT = 1.6  # up to this ratio of the two estimates, the one of 1.1.0 is used
COARSER = 3  # on a copy so much coarser, the texture of a nucleus of 40 px is gone, and StarDist still finds the nucleus
EXPLAINED_WELL = 0.5  # share of the image's structure that the nuclei found explain
EXPLAINED_EQUALLY = 0.95  # two results that explain the image equally well: at least this part of the better one
NOTHING_EXPLAINED = 0.02  # what the detector finds in fields without nuclei explained at most 0.011
SMALLER_THAN_EXPECTED = 0.6  # diameter found / looked for: nuclei in pieces, or touching ones in the estimate
WIDE = 0.25  # a typical object wider than this part of the field's long side is hardly a nucleus ...
WIDE_SHARE = 0.8  # ... if smaller objects explain at least this part of what it explains
SAME_SIZE = 1.35  # a copy within this ratio of one already looked at is not looked at again
SAME_NUMBER = 1.5  # up to this ratio, two results count the same nuclei

# 1.3.0, set on crops of development images, some of them binned: nuclei of 4.5 to 33 px, copies enlarged up to four times.
# Below 22 px this rule raised F1 at IoU 0.5 from 0.61 to 0.80 (docs/public-nuclear-size-validation.md).
SMALL_DIAMETER_PX = 15  # nuclei narrower than this in the finest copy of one run ask for a larger one ...
ENLARGED_DIAMETER_PX = 20  # ... in which they have the least width that StarDist finds well ...
LARGEST_ENLARGEMENT = 3  # ... at nine times the work at most: four times found hardly more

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


def _separated_diameter(image: np.ndarray) -> float | None:
    """Typical diameter (original pixels) of the foreground's parts, touching nuclei cut at their necks."""
    grid, factor = _grid(image, 1.0)
    side = background_opening_side(grid.shape)
    flat = grid - ndi.grey_opening(grid, size=(side, side), mode="nearest")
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
    sizes = [size for size in (parts, whole) if size]
    apart = max(sizes) / min(sizes) if sizes else 1.0
    if apart <= AGREEMENT:
        sizes = sizes[-1:]  # that of 1.1.0, if it has one
    elif apart > COARSER:
        sizes = sizes[:1]  # the other one is a clump, or the field
    return {"component_diameter_px": whole, "separated_diameter_px": parts, "diameters_px": sizes}


def _surroundings(values: np.ndarray, counted: np.ndarray, sigma: float) -> np.ndarray:
    """Mean of the counted pixels around every pixel (Gaussian weights), on a grid of a quarter of sigma."""
    factor = max(1, min(int(sigma / 4), *values.shape))
    weight, total = _block_mean(counted, factor), _block_mean(np.where(counted, values, 0.0), factor)
    everywhere = total.sum() / max(weight.sum(), 1e-9)
    weight, total = (ndi.gaussian_filter(part, sigma / factor, mode="nearest") for part in (weight, total))
    mean = (total + 1e-3 * everywhere) / (weight + 1e-3)
    return mean if factor == 1 else resize(mean, values.shape, order=1, mode="edge", anti_aliasing=False)


def explained_share(image: np.ndarray, labels: np.ndarray, diameter_px: float) -> float:
    """How much of the image's structure the nuclei found explain: 1 all of it, 0 no more than an empty field would.

    Every nucleus is given its own mean, and the rest the mean of its surroundings. The share is that of the squared
    differences from a background without nuclei which this takes away. The background follows the size of the nuclei
    (Gaussian, twice their diameter), so that a glow wider than they are counts neither for them nor against them.
    """
    if not labels.any():
        return 0.0
    grid, factor = _grid(image, 0.7)
    found = labels[np.ix_(*(np.arange(length) * factor + factor // 2 for length in grid.shape))]
    sigma = min(max(2.0, 2.0 * diameter_px / factor), max(grid.shape) / 8)
    size, total = np.bincount(found.ravel()), np.bincount(found.ravel(), grid.ravel())
    outside = found == 0
    model = np.where(outside, _surroundings(grid, outside, sigma), (total / np.maximum(size, 1))[found])
    empty = _surroundings(grid, np.ones(grid.shape, bool), sigma)
    return 1.0 - float(((grid - model) ** 2).sum()) / (float(((grid - empty) ** 2).sum()) + 1e-12)


@dataclass(frozen=True)
class _Look:
    """One detection, and what can be said of it without knowing the truth."""
    expected: float | None  # the diameter that the copy was made for, in original pixels
    side: int | None  # the longest side asked for; None: the finest copy the engine takes
    copy: int  # long side of the detection copy
    labels: np.ndarray
    engine: dict
    nuclei: int
    diameter: float  # typical diameter in original pixels, 0 without nuclei
    explained: float


def _choose(looks: list[_Look], length: int) -> _Look:
    """The detection that explains the image best; among equal ones the one with whole nuclei, not with their pieces."""
    small = [look for look in looks if 0 < look.diameter <= WIDE * length]
    looks = [look for look in looks if look.diameter <= WIDE * length
             or not any(other.explained >= WIDE_SHARE * look.explained for other in small)]
    best = max(look.explained for look in looks)
    if best < NOTHING_EXPLAINED:
        return min(looks, key=lambda look: (look.nuclei, -look.copy))
    equal = [look for look in looks if look.nuclei and look.explained >= EXPLAINED_EQUALLY * best]
    fewest = min(look.nuclei for look in equal)
    return min((look for look in equal if look.nuclei <= SAME_NUMBER * fewest),
               key=lambda look: abs(math.log(look.diameter * look.copy / length / TARGET_DIAMETER_PX)))


def _enlarged_side(shape: tuple[int, ...], diameter_px: float) -> float | None:
    """The long side of the copy that nuclei of this size ask for, if that is a larger one than a single run takes."""
    length, finest = max(shape), max(nuclear_detection_shape((shape[0], shape[1])))
    side = length * min(LARGEST_ENLARGEMENT, ENLARGED_DIAMETER_PX / diameter_px)
    return None if diameter_px * finest / length >= SMALL_DIAMETER_PX or side < MINIMUM_DETECTION_SIDE else side


def detect_sized_nuclei(image: np.ndarray, detect: Callable[[int | None, int], tuple[np.ndarray, dict]], *,
                        diameter_px: float | None = None, protocol: str = PROTOCOL) -> tuple[np.ndarray, dict, dict[str, Any]]:
    """The labels that are kept, the engine's record of them, and how their size was found.

    ``detect(side, number)`` runs the detector on a copy whose long side is at most ``side`` (None: the finest copy that
    one run takes; a larger one than that is meant to be made in tiles) and returns labels in original coordinates;
    ``number`` counts from 0. ``diameter_px`` is the diameter of a nucleus when it is given: the image is then not
    asked, and the detection nearest to that size is kept.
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
    looks: list[_Look] = []

    def look(size: float, expected: float | None = None, *, enlarged: bool = False) -> bool:
        """One more detection; False if there were enough, or one at about this size already."""
        size = round(size) if enlarged else min(finest, max(MINIMUM_DETECTION_SIDE, round(size)))
        enough = MAXIMUM_LOOKS + (enlarged or any(old.copy > finest for old in looks))
        if len(looks) == enough or any(max(size, old.copy) <= SAME_SIZE * min(size, old.copy) for old in looks):
            return False
        side = None if size == finest else int(size)
        copy = max(nuclear_detection_shape(image.shape, detection_max_side=side, in_tiles=enlarged))
        labels, engine = detect(side, len(looks))
        diameter, nuclei = _typical_diameter(labels)
        looks.append(_Look(expected, side, copy, labels, engine, nuclei, diameter, explained_share(image, labels, diameter)))
        return True

    def in_pieces(found: _Look) -> bool:
        return found.expected is not None and found.diameter < SMALLER_THAN_EXPECTED * found.expected

    def look_enlarged(best: _Look, *, certain: bool) -> None:
        """Small nuclei: the detector found them, or it explains little and the image suggests them. ``certain``: they are
        not the pieces of larger ones, which a coarser copy shows whole."""
        if protocol == PROTOCOL_1_2 or any(old.copy > finest for old in looks):
            return
        small = [size for size in record["diameters_px"] if _enlarged_side(image.shape, size)]
        if best.nuclei and best.explained >= NOTHING_EXPLAINED and _enlarged_side(image.shape, best.diameter):
            small = [best.diameter] if certain or small else []
        elif best.explained >= EXPLAINED_WELL:
            small = []
        if small and (side := _enlarged_side(image.shape, min(small))):
            look(side, min(small), enlarged=True)

    for size in record["diameters_px"]:
        given = _enlarged_side(image.shape, size) if diameter_px is not None and protocol != PROTOCOL_1_2 else None
        look(given or length * TARGET_DIAMETER_PX / size, size, enlarged=given is not None)
    if diameter_px is not None:
        if in_pieces(looks[0]):
            look(looks[0].copy / COARSER)
        kept = min(looks, key=lambda old: abs(math.log(max(old.diameter, 1e-3) / diameter_px)))
    else:
        if not looks:
            look(finest)
        best = _choose(looks, length)
        look_enlarged(best, certain=not in_pieces(best))
        best = _choose(looks, length)
        if best.explained < EXPLAINED_WELL or best.diameter > WIDE * length:
            look(finest)
            best = _choose(looks, length)
            if best.explained < EXPLAINED_WELL and not look(best.copy / COARSER):
                look(min(old.copy for old in looks) / COARSER)
        elif in_pieces(best):
            look(best.copy / COARSER)
        look_enlarged(_choose(looks, length), certain=True)
        kept = _choose(looks, length)
    record.update(
        diameter_px=(kept.expected or kept.diameter) if kept.nuclei else None,
        detection_max_side_px=kept.side, kept=looks.index(kept),
        looks=[{"looked_for_diameter_px": old.expected, "detection_max_side_px": old.side,
                "detection_long_side_px": old.copy, "nuclei": old.nuclei, "typical_diameter_px": old.diameter or None,
                "explained_share": round(old.explained, 4)} for old in looks])
    return kept.labels, kept.engine, record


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
    side = max(MINIMUM_DETECTION_SIDE, round(length * scale))
    labels, engine = detect(image, side, count)
    areas = np.sort(np.fromiter(label_areas(labels).values(), np.int64))
    typical = (2.0 * math.sqrt(float(areas[np.searchsorted(np.cumsum(areas), areas.sum() / 2.0)]) / math.pi)
               if areas.size else None)
    looked_for = diameter_px if chosen is None else chosen["diameter_px"]
    record.update(
        diameter_px=looked_for if looked_for and areas.size else typical, detection_max_side_px=side, kept=0,
        looks=[{"looked_for_diameter_px": looked_for, "detection_max_side_px": side,
                "detection_long_side_px": max(nuclear_detection_shape(image.shape, detection_max_side=side)),
                "nuclei": int(areas.size), "typical_diameter_px": typical, "explained_share": None}])
    return labels, engine, record
