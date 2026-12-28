"""What the detector outlines although it is no nucleus, where the image itself proves it (nuclear-size/1.3.0).

StarDist stretches every image to its own darkest and brightest pixels, so it sees an empty field as clearly as a full one, and
outlines its noise. To lose nuclei that can be seen is worse than to count some noise, and how dim, smoothed, averaged or enlarged an image
is does not tell the two apart. So objects are taken away in two cases only, and in every other the result stays that of the
copies that 1.2.0 looks at:

- on an enlarged copy, which 1.3.0 adds for small nuclei and in which one pixel is as wide as a nucleus: there the objects have to
  stand out from the noise of the image, or the copy is not used (``stands_out``);
- in a JPEG that was packed until its blocks of 8 x 8 px are flat: nothing in it is smaller than a block, and objects no larger than
  that are the blocks (``only_blocks``).

The images on which this was set, and what it cannot tell: docs/public-nuclear-size-validation.md.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import ndimage as ndi

from .field_bands import band_rows

STANDS_OUT = 10  # standard errors by which the usual object of an enlarged copy has to stand out from the noise
BLOCK = 8  # the side of a block of a JPEG
LEAST_SIDE = 4 * BLOCK  # px of an image that tells its noise and its blocks
BLOCKS_SHOW = 1.5  # neighbours differ so many times more across the blocks than within: in files of nuclei up to 2.0
OUT_OF_BLOCKS = 3  # the same as STANDS_OUT for an image in which the blocks show, with a block for a pixel
FLAT = 1 / 400  # part of the neighbours inside the blocks that differ, in an image whose blocks are flat
LARGER_THAN_A_BLOCK = 1.5  # blocks: up to here an object is one of them
MOST_LOOKED_AT = 1000  # objects, spread evenly: the usual one does not need them all
AROUND = 0.5  # the surroundings of an object, as a part of its width


def _step(image: np.ndarray) -> float:
    """The smallest difference between two values that occur: 1 for whole numbers, 16 for 12 bits that were moved up to 16."""
    if image.dtype in (np.uint8, np.uint16):
        values = np.flatnonzero(np.bincount(image.ravel()))
    else:
        values = np.unique(image[np.isfinite(image)])
    return float(np.diff(values.astype(np.float64)).min()) if values.size > 1 else 0.0


def _by_place(differences: np.ndarray) -> tuple[int, np.ndarray]:
    """The mean difference of neighbouring lines by their place in a block, and the place where a block ends: a crop can begin
    anywhere in one."""
    lines = differences.mean(axis=1, dtype=np.float64)
    lines = lines[:lines.size // BLOCK * BLOCK].reshape(-1, BLOCK).mean(axis=0)
    return int(lines.argmax()), lines


def _across_blocks(image: np.ndarray) -> float:
    """How much neighbours usually differ across the edges of a JPEG's blocks, where they do so much more than elsewhere in both
    directions."""
    found = []
    for plane in (image, image.T):
        differences = np.abs(np.diff(plane.astype(np.float32), axis=0))
        edge, lines = _by_place(differences)
        if not lines[edge] > BLOCKS_SHOW * float(np.median(np.delete(lines, edge))):
            return 0.0
        across = differences[edge::BLOCK]
        found.append(float(np.median(across[across > 0])))
    return max(found)


def noise_of(image: np.ndarray) -> float:
    """What an object of one pixel has to stand out by: the noise of the image, from the image alone, as how far a pixel lies from the plane
    through its neighbours (Immerkaer 1996), with one step of its numbers, or more where the blocks of a JPEG show. 0 where a
    few hundred pixels do not tell it."""
    if min(image.shape) < LEAST_SIDE:
        return 0.0
    apart, height = 0.0, image.shape[0] - 2
    for rows in band_rows((height, image.shape[1])):
        plane = np.nan_to_num(image[rows.start:rows.stop + 2].astype(np.float32))
        corners = plane[:-2, :-2] + plane[2:, 2:] + plane[:-2, 2:] + plane[2:, :-2]
        sides = plane[:-2, 1:-1] + plane[2:, 1:-1] + plane[1:-1, :-2] + plane[1:-1, 2:]
        apart += float(np.abs(4 * plane[1:-1, 1:-1] - 2 * sides + corners).sum(dtype=np.float64)) / 6
    pixel = math.hypot(math.sqrt(math.pi / 2) * apart / (height * (image.shape[1] - 2)), _step(image))
    return max(STANDS_OUT * pixel, OUT_OF_BLOCKS * BLOCK * _across_blocks(image))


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


def stands_out(image: np.ndarray, labels: np.ndarray, noise: float) -> bool:
    """Whether the usual object (the median) stands out from the noise of the image: its contrast against what a mean over so many
    pixels varies by. ``noise``: ``noise_of`` the image."""
    above, areas = contrasts(image, labels)
    return not areas.size or float(np.median(above * np.sqrt(areas))) >= noise


def only_blocks(image: np.ndarray, areas: np.ndarray) -> bool:
    """Whether objects of these sizes (px) are blocks of a JPEG that hold a single value each."""
    if not areas.size or float(np.median(areas)) > LARGER_THAN_A_BLOCK * BLOCK ** 2 or min(image.shape) < LEAST_SIDE:
        return False
    for plane in (image, image.T):
        edge, lines = _by_place(plane[1:] != plane[:-1])
        within = float(np.delete(lines, edge).mean())
        if not lines[edge] > BLOCKS_SHOW * within or within > FLAT:
            return False
    return True
