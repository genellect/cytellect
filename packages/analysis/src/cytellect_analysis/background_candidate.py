"""Automatic background candidate, algorithm protocol 1.0.0.

The candidate is automatic and is never a human-confirmed background ROI. It
only selects pixels; the measurement layer computes ``b = median(I[B])`` from
original pixel values. Failure returns no mask and a fixed reason; it is never
a zero background.

Per field and channel:

1. Exclude every labelled pixel of the supplied region set (plus any additional
   exclusion supplied by the caller), dilated by a Euclidean margin of
   ``PERINUCLEAR_MARGIN_PX``.
2. Exclude bright pixels of this channel: values strictly above
   ``median + BRIGHT_K * MAD_SCALE * max(MAD, BRIGHT_MAD_FLOOR)`` of the pixels
   left after step 1. The floor is one storage unit, so a quantized background
   whose MAD is zero does not exclude every pixel above its median. The unit of
   fractional values is one step of their 16-bit copy (pixel_values.py), and is
   recorded (``value_step``). A pixel without a number is excluded, too. A robust
   rule is used instead of Otsu because Otsu always splits even a unimodal noise
   distribution and would discard about half of a clean background.
3. Tile the plane into ``TILE_SIZE_PX`` square tiles from the origin; partial
   edge tiles are dropped. A tile is eligible when at least 90 % of its pixels
   are unexcluded.
4. For eligible tiles, compute the median and MAD of their unexcluded original
   pixels. In one non-iterative pass, reject a tile when
   ``|median - M| > TILE_MEDIAN_K * MAD_SCALE * MAD(medians)`` (M is the median of
   tile medians) or when ``tile MAD > D + TILE_DISPERSION_K * MAD_SCALE *
   MAD(tile MADs)`` (D is the median of tile MADs).
5. Require at least ``MIN_TILES`` retained tiles whose centres fall in at least
   ``MIN_QUADRANTS`` image quadrants. The background mask is the unexcluded
   pixels of the retained tiles.

A large field is read in bands of rows, and its medians are found without
sorting its pixels; the result is that of the field in one piece.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import numpy as np

from .field_bands import band_rows, let_go
from .options import fast
from .pixel_values import detector_line, is_plane, median
from .regions import _array_digest

ALGORITHM = "cytellect-automatic-background"
PROTOCOL_VERSION = "1.0.0"
TILE_SIZE_PX = 32
PERINUCLEAR_MARGIN_PX = 8
MIN_UNEXCLUDED_NUMERATOR, MIN_UNEXCLUDED_DENOMINATOR = 9, 10
MAD_SCALE = 1.4826
BRIGHT_K = 3.0
BRIGHT_MAD_FLOOR = 1.0
TILE_MEDIAN_K = 3.0
TILE_DISPERSION_K = 3.0
MIN_TILES = 4
MIN_QUADRANTS = 3

CONSTANTS = {
    "tile_size_px": TILE_SIZE_PX,
    "perinuclear_margin_px": PERINUCLEAR_MARGIN_PX,
    "margin_metric": "euclidean",
    "min_unexcluded_fraction": MIN_UNEXCLUDED_NUMERATOR / MIN_UNEXCLUDED_DENOMINATOR,
    "bright_rule": "above_median_plus_k_scaled_mad_of_unexcluded_pixels",
    "bright_k": BRIGHT_K,
    "bright_mad_floor": BRIGHT_MAD_FLOOR,
    "mad_scale": MAD_SCALE,
    "tile_median_k": TILE_MEDIAN_K,
    "tile_dispersion_k": TILE_DISPERSION_K,
    "rejection_passes": 1,
    "min_tiles": MIN_TILES,
    "min_quadrants": MIN_QUADRANTS,
    "quadrant_rule": "tile_centre_at_or_after_half_extent",
}
INSUFFICIENT_TILES = "automatic_background_insufficient_tiles"
INSUFFICIENT_COVERAGE = "automatic_background_insufficient_coverage"
FAILURE_REASONS = (INSUFFICIENT_TILES, INSUFFICIENT_COVERAGE)


def _mad(values: np.ndarray, centre: float) -> float:
    return float(np.median(np.abs(values - centre)))


# Three steps are calculated in one of two ways (options.py): the earlier function comes first, the new one second. The
# new ones compare, count and sort whole numbers. The median of 8- or 16-bit pixels is a number of halves and the median
# distance from it a number of quarters, so nothing is rounded and both ways give the same values.

def _perinuclear_by_distance(regions: np.ndarray) -> np.ndarray:
    from scipy import ndimage

    occupied = regions != 0
    if not occupied.any():
        return np.zeros(regions.shape, dtype=bool)
    return ndimage.distance_transform_edt(~occupied) <= PERINUCLEAR_MARGIN_PX


def perinuclear(regions: np.ndarray) -> np.ndarray:
    """Every pixel within ``PERINUCLEAR_MARGIN_PX`` of a region, the regions included; the same for every channel.

    ``down`` rows from a region pixel, the Euclidean margin reaches ``isqrt(margin**2 - down**2)`` columns to each side.
    """
    occupied = regions != 0
    near, reached, across = np.zeros_like(occupied), occupied.copy(), 0
    for down in range(PERINUCLEAR_MARGIN_PX, -1, -1):
        while across < math.isqrt(PERINUCLEAR_MARGIN_PX ** 2 - down ** 2):
            across += 1
            reached[:, across:] |= occupied[:, :-across]
            reached[:, :-across] |= occupied[:, across:]
        rows = max(len(near) - down, 0)
        near[down:] |= reached[:rows]
        near[:rows] |= reached[down:]
    return near


def _level(pixels: np.ndarray) -> tuple[float, float]:
    """Median and MAD of the pixels."""
    values = pixels.astype(np.float64)
    centre = float(np.median(values))
    return centre, _mad(values, centre)


def _counted_level(pixels: np.ndarray) -> tuple[float, float]:
    return _level_of_counts(np.bincount(pixels))


def _level_of_counts(counts: np.ndarray) -> tuple[float, float]:
    twice = _twice_median(counts)
    away = np.abs(2 * np.arange(counts.size) - twice)  # of every value from the median, doubled
    return twice / 2, _twice_median(np.bincount(away, counts)) / 4


def _twice_median(counts: np.ndarray) -> int:
    """The two middle numbers added, from how many there are of 0, 1, 2 and so on."""
    upto = np.cumsum(counts)
    return int(np.searchsorted(upto, [(upto[-1] - 1) // 2, upto[-1] // 2], side="right").sum())


def _tile_levels(values: np.ndarray, kept: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Median and MAD of the kept pixels of every tile (row)."""
    values = np.where(kept, values.astype(np.float64), np.nan)
    medians = np.nanmedian(values, axis=1)
    return medians, np.nanmedian(np.abs(values - medians[:, None]), axis=1)


def _sorted_tile_levels(values: np.ndarray, kept: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    rows, count = np.arange(len(kept)), kept.sum(axis=1)

    def twice_median(numbers: np.ndarray, kind: Literal["stable"] | None = None) -> np.ndarray:
        # The pixels that are not kept become the largest number there is, which sorts them behind the kept ones.
        ordered = np.sort(np.where(kept, numbers, np.iinfo(numbers.dtype).max), axis=1, kind=kind)
        return ordered[rows, (count - 1) // 2].astype(np.int32) + ordered[rows, count // 2]

    twice = twice_median(values, "stable")  # a radix sort for 8 and 16 bits: fast on every processor
    return twice / 2, twice_median(np.abs(2 * values.astype(np.int32) - twice[:, None])) / 4


def _middle(parts: Callable[[], Iterable[np.ndarray]]) -> float:
    """The median of any number of 64-bit floats, given part by part as often as asked: digit by digit of their bits, which
    sort like the numbers once those of the negative ones are turned over. Nothing is held but the counts of a digit."""
    def keys(values: np.ndarray) -> np.ndarray:
        bits = (values + 0.0).view(np.uint64)  # one zero, not two
        return np.where(bits >> np.uint64(63), ~bits, bits | np.uint64(1 << 63))

    size = sum(part.size for part in parts())
    prefixes = {rank: (0, rank) for rank in {(size - 1) // 2, size // 2}}  # the digits found, and the place among those that share them
    for shift in (48, 32, 16, 0):
        counts = {prefix: np.zeros(65536, np.int64) for prefix, _ in prefixes.values()}
        for part in parts():
            bits = keys(part)
            leading = bits >> np.uint64(shift + 16) if shift < 48 else np.zeros(bits.shape, np.uint64)
            for prefix, count in counts.items():
                count += np.bincount(((bits[leading == prefix] >> np.uint64(shift)) & np.uint64(0xFFFF)).astype(np.int64), minlength=65536)
        for rank, (prefix, place) in prefixes.items():
            until = np.cumsum(counts[prefix])
            digit = int(np.searchsorted(until, place, side="right"))
            prefixes[rank] = ((prefix << 16) | digit, place - (int(until[digit - 1]) if digit else 0))
    middle = [prefixes[rank][0] for rank in ((size - 1) // 2, size // 2)]
    low, high = np.array([key ^ (1 << 63) if key >> 63 else ~key & (2 ** 64 - 1) for key in middle], np.uint64).view(np.float64)
    return float((low + high) / 2)


def _any_tile_levels(values: np.ndarray, kept: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """``_tile_levels`` of values of any type, sorted instead of searched."""
    rows, count = np.arange(len(kept)), kept.sum(axis=1)

    def median(of: np.ndarray) -> np.ndarray:
        ordered = np.sort(np.where(kept, of, np.inf), axis=1)
        return (ordered[rows, (count - 1) // 2] + ordered[rows, count // 2]) / 2

    values = values.astype(np.float64)
    medians = median(values)
    return medians, median(np.abs(values - medians[:, None]))


def pixel_median(pixels: np.ndarray) -> float:
    """The median of pixels."""
    if pixels.dtype in (np.uint8, np.uint16) and fast("measurement"):
        return _twice_median(np.bincount(pixels)) / 2
    return median(pixels)


def bands_of(shape: tuple[int, ...]) -> list[slice]:
    """The bands of rows in which a field is read: whole tiles, but for what is left at the lower edge."""
    return list(band_rows(shape, multiple=TILE_SIZE_PX))


class Regions(Protocol):
    """An array, or what gives its rows when they are asked for."""
    @property
    def shape(self) -> tuple[int, ...]: ...
    def __getitem__(self, rows: slice, /) -> np.ndarray: ...


@dataclass(frozen=True)
class Occupied:
    """Every pixel that one of these label arrays has: as one array for a field of one band, else by rows."""
    labels: tuple[np.ndarray, ...]

    @property
    def shape(self) -> tuple[int, ...]:
        return self.labels[0].shape

    def __getitem__(self, rows: slice, /) -> np.ndarray:
        found: np.ndarray = self.labels[0][rows] != 0
        for more in self.labels[1:]:
            found = found | (more[rows] != 0)
        return found


def perinuclear_rows(regions: Regions, rows: slice) -> np.ndarray:
    """``perinuclear`` for some rows of a field."""
    around = slice(max(0, rows.start - PERINUCLEAR_MARGIN_PX), rows.stop + PERINUCLEAR_MARGIN_PX)
    return perinuclear(regions[around])[rows.start - around.start:][:rows.stop - rows.start]


def occupied_sha256(regions: Regions) -> str:
    """The SHA-256 of the mask of every pixel that belongs to a region, as a whole mask is hashed."""
    digest = _array_digest(regions.shape, "|u1")
    for rows in bands_of(regions.shape):
        digest.update(np.ascontiguousarray(regions[rows], dtype=bool))
        let_go(*regions.labels if isinstance(regions, Occupied) else ())
    return digest.hexdigest()


class _Search:
    """The background candidate of one plane, whatever its size."""

    def __init__(self, image: np.ndarray, regions: Regions, near: np.ndarray | None) -> None:
        self.image, self.regions, self.near = image, regions, near
        self.small = image.dtype in (np.uint8, np.uint16)
        self.quick = fast("measurement")
        self.bands = bands_of(image.shape)
        self.threshold: float | None = None
        self.selected: np.ndarray | None = None
        self._left_out: tuple[slice, np.ndarray] | None = None

    def margin(self, rows: slice) -> np.ndarray:
        """The pixels in and around the regions."""
        if self.near is not None:
            return self.near[rows]
        if len(self.bands) == 1:
            self.near = (perinuclear if self.quick else _perinuclear_by_distance)(self.regions[rows])
            return self.near
        return perinuclear_rows(self.regions, rows)

    def excluded(self, rows: slice) -> np.ndarray:
        if self._left_out is not None and self._left_out[0] == rows:
            return self._left_out[1]
        found, pixels = self.margin(rows), self.image[rows]
        if pixels.dtype.kind == "f":
            found = found | ~np.isfinite(pixels)
        if self.threshold is not None:
            found = found | (pixels > self.threshold)
            self._left_out = (rows, found)
        return found

    def remaining(self) -> Iterator[np.ndarray]:
        for rows in self.bands:
            yield self.image[rows][~self.excluded(rows)]
            let_go(self.image)

    def level(self) -> tuple[float, float] | None:
        """Median and MAD of what the margin leaves."""
        if self.small and (self.quick or len(self.bands) > 1):
            counts = np.zeros(2 ** (8 * self.image.dtype.itemsize), np.int64)
            for part in self.remaining():
                counts += np.bincount(part, minlength=counts.size)
            return _level_of_counts(np.trim_zeros(counts, "b")) if counts.any() else None
        if len(self.bands) == 1:
            pixels = next(self.remaining())
            return _level(pixels) if pixels.size else None
        if not any(part.size for part in self.remaining()):
            return None  # nothing left, or no pixel at all
        centre = _middle(lambda: (part.astype(np.float64) for part in self.remaining()))
        return centre, _middle(lambda: (np.abs(part.astype(np.float64) - centre) for part in self.remaining()))

    def tiles(self, array: np.ndarray) -> np.ndarray:
        """The whole tiles of a band, one in a row."""
        rows, columns = len(array) // TILE_SIZE_PX, array.shape[1] // TILE_SIZE_PX
        cropped = array[:rows * TILE_SIZE_PX, :columns * TILE_SIZE_PX]
        return (cropped.reshape(rows, TILE_SIZE_PX, columns, TILE_SIZE_PX)
                .transpose(0, 2, 1, 3).reshape(rows * columns, TILE_SIZE_PX * TILE_SIZE_PX))

    def eligible(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The tiles with enough pixels left, by their place in the field, and the median and MAD of each."""
        levels = (_any_tile_levels if not self.small else _sorted_tile_levels if self.quick or len(self.bands) > 1
                  else _tile_levels)
        found: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
        columns = self.image.shape[1] // TILE_SIZE_PX
        for rows in self.bands:
            kept = ~self.tiles(self.excluded(rows))
            index = np.flatnonzero(MIN_UNEXCLUDED_DENOMINATOR * kept.sum(axis=1)
                                   >= MIN_UNEXCLUDED_NUMERATOR * TILE_SIZE_PX * TILE_SIZE_PX)
            if index.size:
                medians, dispersions = levels(self.tiles(self.image[rows])[index], kept[index])
                found.append((index + rows.start // TILE_SIZE_PX * columns, medians, dispersions))
            let_go(self.image)
        if not found:
            return np.zeros(0, np.int64), np.zeros(0), np.zeros(0)
        index, medians, dispersions = (np.concatenate(part) for part in zip(*found, strict=True))
        return index, medians, dispersions

    def mask(self, rows: slice) -> np.ndarray:
        """The background pixels of a band."""
        assert self.selected is not None
        columns = self.selected.shape[1]
        here = self.selected[rows.start // TILE_SIZE_PX:][:(rows.stop - rows.start) // TILE_SIZE_PX]
        found = np.zeros((rows.stop - rows.start, self.image.shape[1]), dtype=bool)
        found[:len(here) * TILE_SIZE_PX, :columns * TILE_SIZE_PX] = np.repeat(
            np.repeat(here, TILE_SIZE_PX, axis=0), TILE_SIZE_PX, axis=1)
        return found & ~self.excluded(rows)

    def pixels(self) -> Iterator[np.ndarray]:
        """The background pixels, band by band."""
        for rows in self.bands:
            yield self.image[rows][self.mask(rows)]
            let_go(self.image)

    def median(self) -> float:
        """The median of the background pixels."""
        if len(self.bands) == 1:
            return pixel_median(next(self.pixels()))
        if self.small:
            counts = np.zeros(2 ** (8 * self.image.dtype.itemsize), np.int64)
            for part in self.pixels():
                counts += np.bincount(part, minlength=counts.size)
            return _twice_median(counts) / 2
        return _middle(lambda: (part.astype(np.float64) for part in self.pixels()))

    def spread(self, centre: float) -> float:
        """The median distance of the background pixels from ``centre``."""
        if len(self.bands) == 1:
            return float(np.median(np.abs(next(self.pixels()).astype(np.float64) - centre)))
        return _middle(lambda: (np.abs(part.astype(np.float64) - centre) for part in self.pixels()))

    def identity(self) -> tuple[str, int]:
        """The SHA-256 of the background mask, as a whole one is hashed, and its number of pixels."""
        digest, count = _array_digest(self.image.shape, "|u1"), 0
        for rows in self.bands:
            mask = self.mask(rows)
            if np.any(mask & self.regions[rows].astype(bool)):
                raise ValueError("automatic_background_provenance_inconsistent")
            digest.update(mask)
            count += int(mask.sum())
        return digest.hexdigest(), count


def search_background(image: np.ndarray, regions: Regions, *, near: np.ndarray | None = None,
                      protocol: str = PROTOCOL_VERSION) -> tuple[_Search, dict]:
    """The background candidate of a plane, to be read in bands, and its record. Without a candidate ``selected`` is None."""
    if protocol != PROTOCOL_VERSION:
        raise ValueError("automatic_background_protocol_unknown")
    if not is_plane(image):
        raise ValueError("region_source_shape_or_dtype_invalid")
    if not isinstance(regions, (np.ndarray, Occupied)) or regions.shape != image.shape:
        raise ValueError("region_background_exclusion_invalid")
    height, width = image.shape
    search = _Search(image, regions, near)
    record: dict[str, Any] = {
        "algorithm": ALGORITHM, "algorithm_version": protocol, "constants": dict(CONSTANTS),
        "bright_threshold": None, "excluded_pixel_count": 0, "eligible_tile_count": 0,
        "median_rejected_tile_count": 0, "dispersion_rejected_tile_count": 0, "retained_tile_count": 0,
        "quadrants": [], "retained_tile_median_min": None, "retained_tile_median_max": None,
        "reason": INSUFFICIENT_TILES,
    }
    line = detector_line(image)
    step = 1.0 if line is None else 1.0 / line["steps_per_unit"]
    if step != 1.0:
        record["value_step"] = step
    level = search.level()
    if level is not None:
        search.threshold = level[0] + BRIGHT_K * MAD_SCALE * max(level[1], BRIGHT_MAD_FLOOR * step)
        record["bright_threshold"] = search.threshold
    record["excluded_pixel_count"] = sum(int(search.excluded(rows).sum()) for rows in search.bands)
    rows, columns = height // TILE_SIZE_PX, width // TILE_SIZE_PX
    if level is None or rows * columns == 0:
        return search, record
    eligible, medians, dispersions = search.eligible()
    record["eligible_tile_count"] = int(eligible.size)
    if eligible.size < MIN_TILES:
        return search, record
    centre = float(np.median(medians))
    median_rejected = np.abs(medians - centre) > TILE_MEDIAN_K * MAD_SCALE * _mad(medians, centre)
    spread = float(np.median(dispersions))
    dispersion_rejected = dispersions > spread + TILE_DISPERSION_K * MAD_SCALE * _mad(dispersions, spread)
    retained = eligible[~(median_rejected | dispersion_rejected)]
    record.update(median_rejected_tile_count=int(median_rejected.sum()),
                  dispersion_rejected_tile_count=int(dispersion_rejected.sum()),
                  retained_tile_count=int(retained.size))
    quadrants = sorted({2 * int(2 * (index // columns * TILE_SIZE_PX + TILE_SIZE_PX // 2) >= height)
                        + int(2 * (index % columns * TILE_SIZE_PX + TILE_SIZE_PX // 2) >= width)
                        for index in retained.tolist()})
    record["quadrants"] = quadrants
    if retained.size:
        kept_medians = medians[~(median_rejected | dispersion_rejected)]
        record.update(retained_tile_median_min=float(kept_medians.min()),
                      retained_tile_median_max=float(kept_medians.max()))
    if retained.size < MIN_TILES:
        return search, record
    if len(quadrants) < MIN_QUADRANTS:
        record["reason"] = INSUFFICIENT_COVERAGE
        return search, record
    selected = np.zeros(rows * columns, dtype=bool)
    selected[retained] = True
    search.selected = selected.reshape(rows, columns)
    record["reason"] = None
    return search, record


def automatic_background(image: np.ndarray, regions: np.ndarray, *, near: np.ndarray | None = None,
                         protocol: str = PROTOCOL_VERSION) -> tuple[np.ndarray | None, dict]:
    """Return a boolean background candidate mask, or None with a reason.

    ``regions`` is a label array or boolean mask in original image coordinates;
    every nonzero pixel is excluded. ``near`` is ``perinuclear(regions)``, for a
    caller that computes it once for all its channels. No input is modified.
    """
    search, record = search_background(image, regions, near=near, protocol=protocol)
    if search.selected is None:
        return None, record
    return np.concatenate([search.mask(rows) for rows in search.bands]), record
