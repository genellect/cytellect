"""Detection on a copy of the field that one run of the detector cannot hold: overlapping tiles, joined at their borders.

The copy is divided into cores that share no pixel. The detector sees each core with a margin of its surroundings, wide
enough for a nucleus whose centre lies in the core to be there as a whole, and for what surrounds it: the detector finds
it as it would in the copy as a whole. A nucleus belongs to the tile whose core holds its centre. ``JoinedNuclei`` settles
what is left at the borders, where two tiles can see the same nucleus a little differently.

Nothing here holds the whole field in memory: the copy is made where a tile needs it, and the joined labels may lie on disk.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass

import numpy as np

from .field_bands import BAND_PIXELS, band_rows, let_go

Window = tuple[slice, slice]

CORE_PX = 1152  # with its margins 1,408 px a side: the JVM then takes 2.0 GB, against 2.7 GB for the largest single run
# A nucleus is about 40 px wide in the copy, and what a prediction depends on ends within 64 px (the overlap that CSBDeep
# itself uses): up to a width of 128 px a nucleus with its centre in the core is seen whole, and as in the whole copy.
MARGIN_PX = 128
STEP_PX = 64  # CSBDeep's blocks start at multiples of it; a tile that does, too, is cut into blocks as the whole copy is
BESIDE_PX = 16  # how far beyond its core a tile still offers a nucleus, for the case that no other tile takes it


@dataclass(frozen=True)
class Tile:
    core: Window
    window: Window  # the core and its margin, as far as the copy reaches


def _parts(length: int, core: int, margin: int) -> list[tuple[slice, slice]]:
    count = math.ceil(length / core)
    edges = [round(length * index / count / STEP_PX) * STEP_PX for index in range(count)] + [length]
    return [(slice(start, stop), slice(max(0, start - margin), min(length, stop + margin)))
            for start, stop in zip(edges[:-1], edges[1:], strict=True)]


def tiles(shape: tuple[int, int], *, core: int = CORE_PX, margin: int = MARGIN_PX) -> list[Tile]:
    """The tiles of a copy, row by row."""
    if core % STEP_PX or margin % STEP_PX or core < STEP_PX or margin < 0:
        raise ValueError("tile_size_invalid")
    rows, columns = (_parts(length, core, margin) for length in shape)
    return [Tile((row[0], column[0]), (row[1], column[1])) for row in rows for column in columns]


def copy_window(image: np.ndarray, shape: tuple[int, int], window: Window) -> np.ndarray:
    """A window of the copy of ``shape`` that the detector sees: the same pixels as in ``skimage.transform.resize`` of the
    whole image (bilinear, blurred against aliasing where it gets smaller) rounded to the type of the image. Only a value
    halfway between two steps can be rounded the other way."""
    if shape == image.shape:
        return np.asarray(image[window])
    rows, columns = window
    # What a part of the copy is made from can be much larger than that part.
    behind = (image.shape[0] / shape[0]) * (image.shape[1] / shape[1])
    parts = []
    for part in band_rows((rows.stop - rows.start, columns.stop - columns.start), max(1, int(BAND_PIXELS / max(1.0, behind)))):
        parts.append(_copied(image, shape, (slice(rows.start + part.start, rows.start + part.stop), columns)))
        let_go(image)
    return np.concatenate(parts)


def _copied(image: np.ndarray, shape: tuple[int, int], window: Window) -> np.ndarray:
    from scipy import ndimage as ndi

    sources, scales, offsets, blurs = [], [], [], []
    for length, copied, part in zip(image.shape, shape, window, strict=True):
        scale = length / copied
        blur = max(0.0, (scale - 1) / 2)
        reach = int(4 * blur + 0.5) + 1  # SciPy's Gaussian ends at 4 sigma
        first, last = (part.start + 0.5) * scale - 0.5, (part.stop - 0.5) * scale - 0.5
        start, stop = max(0, math.floor(first) - reach), min(length, math.ceil(last) + reach + 1)
        sources.append(slice(start, stop))
        scales.append(scale)
        offsets.append(first - start)
        blurs.append(blur)
    pixels = ndi.gaussian_filter(np.asarray(image[sources[0], sources[1]], dtype=np.float64), blurs, mode="mirror")
    size = tuple(part.stop - part.start for part in window)
    seen = ndi.affine_transform(pixels, scales, offset=offsets, output_shape=size, order=1, mode="mirror")
    return np.rint(seen).astype(image.dtype)


def restored(labels: np.ndarray, shape: tuple[int, int], target: np.ndarray, numbers: np.ndarray) -> None:
    """The labels of a copy put into ``target``, in the coordinates of the image: the label of the copy at the centre of
    every pixel, with its new number."""
    y, x = (((2 * np.arange(length, dtype=np.int64) + 1) * copied) // (2 * length)
            for length, copied in zip(shape, labels.shape, strict=True))
    for rows in band_rows(shape):
        target[rows] = numbers[labels[np.ix_(y[rows], x)]]
        let_go(labels, target)


def detector_levels(counts: np.ndarray, percentiles: tuple[float, float]) -> tuple[float, float]:
    """The two values that StarDist (CSBDeep) takes for the percentiles of a plane, from how often each value occurs."""
    until, last = np.cumsum(counts), int(counts.sum()) - 1
    ranks = [min(last, max(0, math.floor(np.float32(last) * np.float32(percent) / np.float32(100) + np.float32(0.5))))
             for percent in percentiles]
    low, high = np.searchsorted(until, ranks, side="right")
    return float(low), float(high)


def normalized(plane: np.ndarray, low: float, high: float) -> np.ndarray:
    """A plane as StarDist (CSBDeep) normalizes it before the network: the low value 0, the high one 1, nothing below 0."""
    factor = np.float32(1) / np.float32(high - low) if high - low >= 1e-7 else np.float32(1)
    return np.maximum((plane.astype(np.float32) - np.float32(low)) * factor, np.float32(0))


@dataclass
class _Found:
    """A nucleus of one tile, in the coordinates of the copy."""
    top: int
    left: int
    mask: np.ndarray
    area: int
    cut: bool  # it reaches the end of the tile where the copy goes on: wider than the margin allows


class JoinedNuclei:
    """The nuclei of all tiles in one label image of the copy, each of them once.

    Of two nuclei that share more than ``overlap`` of the smaller one, only the larger stays: they are one nucleus that two
    tiles saw differently. It is the rule by which StarDist drops the less probable of two overlapping nuclei. Two pieces of
    an object that both tiles cut are put together. Elsewhere a pixel stays with the nucleus that was there first.
    """

    def __init__(self, labels: np.ndarray, overlap: float) -> None:
        self.labels, self.overlap = labels, overlap
        self.areas: dict[int, int] = {}  # of the nuclei in ``labels``, before any gave pixels to a neighbour
        self.last = self.dropped = self.joined = self.beside = 0
        self._cut: dict[int, Window] = {}  # nuclei that reached the end of a tile, and where they lie
        self._offered: list[_Found] = []
        self._first: list[int] = []  # the first number that each tile gave
        self._windows: list[Window] = []

    def add(self, tile: Tile, found: np.ndarray) -> None:
        """The labels that the detector found in the window of a tile."""
        from scipy import ndimage as ndi

        rows, columns = tile.window
        self._first.append(self.last + 1)
        self._windows.append(tile.window)
        count = int(found.max())
        if not count:
            return
        height, width = found.shape
        ends = [(tile.window[0].start > 0, found[0]), (tile.window[0].stop < self.labels.shape[0], found[-1]),
                (tile.window[1].start > 0, found[:, 0]), (tile.window[1].stop < self.labels.shape[1], found[:, -1])]
        cut = np.zeros(count + 1, bool)
        for goes_on, edge in ends:
            if goes_on:
                cut[edge] = True
        flat = found.ravel()
        areas = np.bincount(flat, minlength=count + 1)
        places = np.arange(flat.size)
        with np.errstate(invalid="ignore"):
            y = np.bincount(flat, places // width, count + 1) / areas + rows.start
            x = np.bincount(flat, places % width, count + 1) / areas + columns.start
        core_rows, core_columns = tile.core

        def within(beyond: float) -> np.ndarray:
            return ((y >= core_rows.start - beyond) & (y < core_rows.stop + beyond)
                    & (x >= core_columns.start - beyond) & (x < core_columns.stop + beyond))

        own, near = within(0), within(BESIDE_PX)
        own[0] = near[0] = False
        # Most nuclei touch nothing that is there already: they are put down together.
        target = self.labels[tile.window]
        met = np.unique(found[(target > 0) & own[found]])
        free = own & ~cut
        free[met] = False
        numbers = np.zeros(count + 1, self.labels.dtype)
        numbers[free] = np.arange(self.last + 1, self.last + 1 + int(free.sum()))
        self.areas.update(zip(numbers[free].tolist(), areas[free].tolist(), strict=True))
        self.last += int(free.sum())
        put = free[found]
        target[put] = numbers[found[put]]
        boxes = ndi.find_objects(found)
        for number in np.flatnonzero(near & ~free).tolist():
            box = boxes[number - 1]
            assert box is not None
            nucleus = _Found(rows.start + box[0].start, columns.start + box[1].start, found[box] == number,
                             int(areas[number]), bool(cut[number]))
            if own[number]:
                self._put(nucleus)
            else:
                self._offered.append(nucleus)

    def finish(self) -> None:
        """Nuclei on a border whose centre no tile saw in its own core."""
        for nucleus in self._offered:
            if self._put(nucleus, offered=True):
                self.beside += 1
        self._offered.clear()

    def _put(self, nucleus: _Found, *, offered: bool = False) -> bool:
        target = self.labels[nucleus.top:nucleus.top + nucleus.mask.shape[0], nucleus.left:nucleus.left + nucleus.mask.shape[1]]
        there, shared = np.unique(target[nucleus.mask], return_counts=True)
        same = [int(number) for number, pixels in zip(there, shared, strict=True)
                if number and pixels > self.overlap * min(nucleus.area, self.areas[int(number)])]
        free = nucleus.mask & (target == 0)
        piece = next((number for number in same if nucleus.cut and number in self._cut), None)
        if piece is not None:
            target[free] = piece
            self.areas[piece] += int(free.sum())
            self._cut[piece] = tuple(slice(min(one.start, other.start), max(one.stop, other.stop))  # type: ignore[assignment]
                                     for one, other in zip(self._cut[piece], self._windows[-1], strict=True))
            self.joined += 1
            return False
        if same and (offered or max(self.areas[number] for number in same) >= nucleus.area):
            self.dropped += not offered
            return False
        for number in same:
            self._remove(number)
        free = nucleus.mask & (target == 0)
        if not free.any():
            return False
        self.last += 1
        target[free] = self.last
        self.areas[self.last] = nucleus.area
        if nucleus.cut:
            self._cut[self.last] = self._windows[-1]
        return True

    def _remove(self, number: int) -> None:
        """Take a nucleus out again, in favour of a larger one."""
        rows, columns = self._cut.pop(number, self._windows[bisect_right(self._first, number) - 1])
        labels = self.labels[rows, columns]
        labels[labels == number] = 0
        del self.areas[number]
        self.dropped += 1
