"""Whether what a detector found stands out from the noise of its own image (nuclear-size/1.3.0).

StarDist stretches every image to its own darkest and brightest pixels, so it sees an empty field as clearly as a full one, and
outlines the noise. How bright the objects are does not tell: a dim nucleus can hold fewer counts than the noise of another
camera. What tells is how far an object stands above its surroundings, against what a mean over so many pixels varies by itself.
A pixel is uncertain by the noise of the image and by one step of its numbers: where neighbours were rounded together, a plane that
holds 0, 1 and 2 shows bars and clouds that are one step high and nothing else, and a mean over many pixels is no better than one
of them. Where every pixel varies by itself it is: single photons are exact counts, and a noise of a third of a step or more rounds
one pixel up and the next one down (dithering). There the spread that the pixels show holds all that they are uncertain by, and
nuclei of a third of a photon to the pixel stand out clearly, as they do for the eye.

In an image that was once a JPEG the unit is not the pixel but the block of 8 x 8 that was packed together: blocks that differ by a
rounding look like bars and squares. In one that was enlarged by repeating its pixels it is the pixel that was repeated.

Nothing here depends on the type of the numbers, on their scale or on an offset. The images that it was set on, and what it
cannot tell (dirt, cells without a nucleus): docs/public-nuclear-size-validation.md.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage as ndi

STANDS_OUT = 10  # standard errors by which the usual object has to stand out; empty fields reach 9.8, dim nuclei begin at 12.6
BLOCK = 8  # the side of a block of a JPEG
LEAST_SIDE = 4 * BLOCK  # px of an image that tells its noise
BLOCKS_SHOW = 1.5  # neighbours differ so many times more across the blocks than within: in files of nuclei up to 2.0
OUT_OF_BLOCKS = 3  # the same for an image in which the blocks show, with a block for a pixel
CLEARLY = 5  # so many times what is asked of the usual object
MOST_LOOKED_AT = 1000  # objects, spread evenly: the usual one does not need them all
AROUND = 0.5  # the surroundings of an object, as a part of its width
EACH_STANDS_OUT = 8  # the same where every pixel varies by itself: noise reaches 6.7, nuclei of a short exposure begin at 10.1
PHOTONS_STAND_OUT = 5.5  # the same where each photon was counted: noise reaches 4.5, nuclei begin at 7.0
# Whether every pixel varies by itself. Single photons have 0.00 to 0.03 between neighbours, planes that were rounded together 0.19 or more.
ALIKE = 0.1  # correlation of neighbours
DITHERED = 0.35  # steps of noise that spread the rounding evenly: it moves a mean by 0.03 steps or less
ONE_PHOTON = 1.25  # so many times apart can the variance and the mean of counts be, which are the same for single photons
NEAR = 9  # px: the pixels around that tell the level of one


@dataclass(frozen=True)
class Noise:
    """What one pixel is uncertain by, and by how much the blocks of a JPEG differ: 0 where none show."""
    pixel: float
    block: float
    step: float = 0.0  # the part of ``pixel`` that is one step of the numbers
    unit: int = 1  # the side of the square in which one pixel was repeated


def _step(image: np.ndarray) -> float:
    """The smallest difference between two values that occur: 1 for whole numbers, 16 for 12 bits that were moved up to 16."""
    values = np.unique(image[np.isfinite(image)] if image.dtype.kind == "f" else image)
    return float(np.diff(values.astype(np.float64)).min()) if values.size > 1 else 0.0


def _repeated(image: np.ndarray) -> int:
    """How many times every pixel of an image was repeated along both sides to enlarge it: rows and columns change nowhere else."""
    changes = (np.flatnonzero((np.diff(image, axis=axis) != 0).any(axis=1 - axis)) + 1 for axis in (0, 1))
    unit = math.gcd(*(int(np.gcd.reduce(places)) for places in changes))
    return unit if unit and min(image.shape) >= unit * LEAST_SIDE else 1


def _blocks(plane: np.ndarray) -> float:
    """How much neighbours usually differ across the edges of a JPEG's blocks, where they do so much more than elsewhere in both
    directions. A crop can begin anywhere in a block."""
    found = []
    for differences in (np.abs(np.diff(plane, axis=0)), np.abs(np.diff(plane, axis=1)).T):
        lines = differences.mean(axis=1)
        lines = lines[:lines.size // BLOCK * BLOCK].reshape(-1, BLOCK).mean(axis=0)
        edge = int(lines.argmax())
        across = differences[edge::BLOCK]
        if not lines[edge] > BLOCKS_SHOW * float(np.median(np.delete(lines, edge))):
            return 0.0
        found.append(float(np.median(across[across > 0])))
    return max(found)


def noise_of(image: np.ndarray) -> Noise:
    """The noise of an image, from the image alone: how far a pixel lies from the plane through its neighbours (Immerkaer 1996). One of
    a few hundred pixels does not tell it, and nothing in it is taken for noise."""
    if min(image.shape) < LEAST_SIDE:
        return Noise(0.0, 0.0)
    unit = _repeated(image)
    image = image[::unit, ::unit]
    plane = np.nan_to_num(image.astype(np.float64))
    corners = plane[:-2, :-2] + plane[2:, 2:] + plane[:-2, 2:] + plane[2:, :-2]
    sides = plane[:-2, 1:-1] + plane[2:, 1:-1] + plane[1:-1, :-2] + plane[1:-1, 2:]
    apart = float(np.abs(4 * plane[1:-1, 1:-1] - 2 * sides + corners).mean()) / 6
    step = _step(image)
    return Noise(math.hypot(math.sqrt(math.pi / 2) * apart, step), _blocks(plane), step, unit)


def contrasts(image: np.ndarray, labels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """How far the objects stand above what lies around them, by the means, and how many pixels each has."""
    boxes = [(number, box) for number, box in enumerate(ndi.find_objects(labels), 1) if box is not None]
    above, areas = list[float](), list[int]()
    for number, box in boxes[::math.ceil(len(boxes) / MOST_LOOKED_AT)] if boxes else ():
        margin = max(2, round(AROUND * max(side.stop - side.start for side in box)))
        window = tuple(slice(max(0, side.start - margin), side.stop + margin) for side in box)
        seen, values = labels[window], image[window].astype(np.float64)
        own, free = seen == number, seen == 0
        if free.any():
            above.append(float(np.nanmean(values[own]) - np.nanmean(values[free])))
            areas.append(int(own.sum()))
    return np.array(above), np.array(areas, np.int64)


def _each_by_itself(image: np.ndarray, free: np.ndarray, noise: Noise) -> tuple[float, float, bool] | None:
    """The mean and the spread of the pixels beside all objects (``free``), in steps of the numbers, and whether they are counts of single
    photons; None where the pixels do not vary each by itself, and then a mean over many is no better than one of them."""
    if not noise.step or noise.block or not free.any():
        return None
    plane, weight = np.nan_to_num(image.astype(np.float64)) / noise.step, free.astype(np.float64)
    level = ndi.uniform_filter(plane * weight, NEAR) / np.maximum(ndi.uniform_filter(weight, NEAR), 1e-9)
    apart = (plane - level) * weight
    variance = float((apart ** 2).sum() / weight.sum())
    for one, other in (((slice(1, None),), (slice(None, -1),)), ((slice(None), slice(1, None)), (slice(None), slice(None, -1)))):
        beside = float((weight[one] * weight[other]).sum())
        if not variance or not beside or abs(float((apart[one] * apart[other]).sum()) / beside) > ALIKE * variance:
            return None
    counts = float((plane * weight).sum() / weight.sum() - plane.min())
    photons = counts > 0 and 1 / ONE_PHOTON <= variance / counts <= ONE_PHOTON
    dithered = math.sqrt(max(noise.pixel ** 2 - noise.step ** 2, 0.0)) >= DITHERED * noise.step
    return (counts, math.sqrt(variance), photons) if photons or dithered else None


def is_noise(image: np.ndarray, labels: np.ndarray, noise: Noise, window: tuple[slice, ...] | None = None) -> bool:
    """Whether the objects of a detection are no more than what the noise of the image gives: the usual one does not stand out from it,
    and nothing that does so clearly covers most of what was found. A nucleus is not lost for a few specks beside it.
    ``window``: the part of a large field that told its noise."""
    image, labels = image[::noise.unit, ::noise.unit], labels[::noise.unit, ::noise.unit]
    above, areas = contrasts(image, labels)
    if not areas.size:
        return False

    def lost(stands_out: np.ndarray) -> bool:
        return float(np.median(stands_out)) < 1 and 2 * int(areas[stands_out >= CLEARLY].sum()) < int(areas.sum())
    least = max(STANDS_OUT * noise.pixel, OUT_OF_BLOCKS * BLOCK * noise.block)
    if not least or not lost(above * np.sqrt(areas) / least):
        return False
    seen = tuple(slice(side.start // noise.unit, side.stop // noise.unit) for side in window) if window else (slice(None), slice(None))
    alone = _each_by_itself(image[seen], labels[seen] == 0, noise)
    if alone is None:
        return True
    counts, spread, photons = alone
    above = above / noise.step
    if not photons:
        return lost(above * np.sqrt(areas) / (EACH_STANDS_OUT * spread))
    # The square root of a count is uncertain by one half, however few there are (Anscombe 1948): one bright pixel is no object.
    here, beside = (np.sqrt(np.maximum(level * areas, 0.0) + 3 / 8) for level in (counts + above, np.full(areas.shape, counts)))
    return lost(2 * (here - beside) / PHOTONS_STAND_OUT)
