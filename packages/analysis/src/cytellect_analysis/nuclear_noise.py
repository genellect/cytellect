"""Whether what a detector found stands out from the noise of its own image (nuclear-size/1.3.0).

StarDist stretches every image to its own darkest and brightest pixels, so it sees an empty field as clearly as a full one, and
outlines the noise. How bright the objects are does not tell: a dim nucleus can hold fewer counts than the noise of another
camera. What tells is how far an object stands above its surroundings, against what a mean over so many pixels varies by itself.
A pixel is uncertain by the noise of the image and by one step of its numbers: a file that holds 0, 1 and 2 says no more than
that. In an image that was once a JPEG the unit is not the pixel but the block of 8 x 8 that was packed together: blocks that
differ by a rounding look like bars and squares.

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


@dataclass(frozen=True)
class Noise:
    """What one pixel is uncertain by, and by how much the blocks of a JPEG differ: 0 where none show."""
    pixel: float
    block: float


def _step(image: np.ndarray) -> float:
    """The smallest difference between two values that occur: 1 for whole numbers, 16 for 12 bits that were moved up to 16."""
    values = np.unique(image[np.isfinite(image)] if image.dtype.kind == "f" else image)
    return float(np.diff(values.astype(np.float64)).min()) if values.size > 1 else 0.0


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
    plane = np.nan_to_num(image.astype(np.float64))
    corners = plane[:-2, :-2] + plane[2:, 2:] + plane[:-2, 2:] + plane[2:, :-2]
    sides = plane[:-2, 1:-1] + plane[2:, 1:-1] + plane[1:-1, :-2] + plane[1:-1, 2:]
    apart = float(np.abs(4 * plane[1:-1, 1:-1] - 2 * sides + corners).mean()) / 6
    return Noise(math.hypot(math.sqrt(math.pi / 2) * apart, _step(image)), _blocks(plane))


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


def is_noise(image: np.ndarray, labels: np.ndarray, noise: Noise) -> bool:
    """Whether the objects of a detection are no more than what the noise of the image gives: the usual one does not stand out from it,
    and nothing that does so clearly covers most of what was found. A nucleus is not lost for a few specks beside it."""
    above, areas = contrasts(image, labels)
    least = max(STANDS_OUT * noise.pixel, OUT_OF_BLOCKS * BLOCK * noise.block)
    if not areas.size or not least:
        return False
    stands_out = above * np.sqrt(areas) / least
    return float(np.median(stands_out)) < 1 and 2 * int(areas[stands_out >= CLEARLY].sum()) < int(areas.sum())
