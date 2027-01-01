"""Which pixels of an image are saturated: cut off at the upper end, because the detector or the file could not go higher.

It is decided here, once for every image and colour, and a result that speaks of saturated pixels means this decision. A pixel is
saturated when it holds the largest value that the image can hold. In this order, that is

1. the end of the detector's numbers, where the file records how many bits it has (12 bits: 4,095), or else the end of a type of 8 or
   16 bits (255, 65,535);
2. a limit that shows in the values (``limit_in``): far more pixels hold the largest of them than the values just below would let
   expect. That finds 12-bit cameras whose files say nothing, and 16-bit images that were saved as fractions.

No detector gives fractions or numbers of 32 bits: they were calculated from what it gave, by scaling, averaging, adding ("Sum
Slices" of ImageJ), deconvolving. That can hide its limit, also where the results are whole numbers. Where none shows in such values,
it is unknown whether a pixel is saturated, and never 0 %. Where one shows, it is where all that went into a pixel was cut off: of a
region without such a pixel it is unknown, too, unless the values are still those of the detector (whole, and ending at 255, 1,023 ...
65,535). A sum of planes along Z that Cytellect makes has no limit of its own: a pixel of it is saturated where it is in any of the
planes, which their largest values show.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import median
from typing import TYPE_CHECKING, Any

import numpy as np

from .field_bands import band_rows, let_go
from .import_words import summed
from .measurement import limit_fraction
from .older_results import said_now
from .pixel_values import extremes, is_plane, largest_value, numbers, reaches, whole
from .regions import ChannelSpecType, SaturationRecord

if TYPE_CHECKING:
    from .region_contracts import RegionImageInfo
    from .region_measurement_v2 import RegionMeasurementSpecType

# A limit in the values: at least LEAST pixels hold the largest one, and TIMES as many as the median of the NEAR values below it.
# At the end of a detector of 10 to 16 bits FEW are enough: by chance an image ends at exactly 4,095 once in thousands.
NEAR, LEAST, TIMES, FEW = 8, 10, 3, 2
ENDS = frozenset(2**bits - 1 for bits in range(10, 17))

Number = int | float


def _largest(values: np.ndarray) -> dict[Number, int]:
    """The NEAR + 1 largest numbers among these or a few more, and how many times each occurs."""
    if values.dtype.kind in "iu" and values.dtype.itemsize <= 2:
        low = int(np.iinfo(values.dtype).min)
        counts = np.bincount(values.astype(np.int64) - low if low else values)
        found = np.flatnonzero(counts)[-NEAR - 1:]
        return dict(zip((found + low).tolist(), counts[found].tolist(), strict=True))
    held: dict[Number, int] = {}
    while values.size and len(held) <= NEAR:
        some = min(4096, values.size)
        near = values >= np.partition(values, values.size - some)[values.size - some]
        held.update(zip(*(part.tolist() for part in np.unique(values[near], return_counts=True)), strict=True))
        values = values[~near]
    return held


def largest_values(plane: np.ndarray) -> dict[Number, int]:
    """The NEAR + 1 largest numbers of a plane, the largest first, and how many pixels hold each."""
    held: dict[Number, int] = {}
    for rows in band_rows(plane.shape):
        for value, count in _largest(numbers(np.asarray(plane[rows]).ravel())).items():
            held[value] = held.get(value, 0) + count
        let_go(plane)
    return {value: held[value] for value in sorted(held, reverse=True)[:NEAR + 1]}


def limit_in(held: Mapping[Number, int]) -> Number | None:
    """The limit that shows in the largest values of an image, or None. An image of only a few different values, a dark one or a
    mask, has too little below its largest one to tell."""
    if len(held) <= NEAR:
        return None
    (top, pixels), *below = held.items()
    if top in ENDS:
        return top if pixels >= FEW else None
    return top if pixels >= LEAST and pixels >= TIMES * median(count for _, count in below[:NEAR]) else None


def record_of(plane: np.ndarray, bits: int | None = None, *, of_added_planes: bool = False) -> SaturationRecord:
    """Where the values of an image end, and how that was found. ``bits``: of the detector, as the file records them."""
    held = largest_values(plane)
    top = next(iter(held), None)
    given = plane.dtype.kind in "iu" and plane.dtype.itemsize <= 2  # by a detector, as far as the type says; else calculated
    end: Number | None = largest_value(plane.dtype) if given else None
    found_by = "type" if given else None
    if bits is not None and top is not None and top < 2**bits and (2**bits <= end if end is not None else _counts(plane)):
        end, found_by = 2**bits - 1, "recorded_bits"  # otherwise the record is not of these values
    if top != end and (limit := limit_in(held)) is not None:
        end, found_by = limit, "values"
    hidden = found_by == "values" and not given and not (end in ENDS | {255} and _counts(plane))
    return SaturationRecord(limit=end, found_by=found_by, of_added_planes=of_added_planes, elsewhere_unknown=hidden)  # type: ignore[arg-type]


def _counts(plane: np.ndarray) -> bool:
    """Whether a plane holds numbers as a detector gives them: whole, and none below zero."""
    return (ends := extremes(plane)) is not None and ends[0] >= 0 and whole(plane)


@dataclass(frozen=True)
class Limit:
    """What tells the saturated pixels of one colour of a field."""
    record: SaturationRecord | None  # None: the end of the type of 8 or 16 bits, as before 2026-12-25
    value: Number | None
    added: np.ndarray | None = None  # of a sum along Z: the plane in which its saturated pixels hold ``value``

    def share(self, pixels: np.ndarray, box: tuple[slice, slice], inside: np.ndarray) -> float | None:
        """The saturated part of a region: of its pixels, which lie ``inside`` this box. None where nobody can know."""
        if self.value is None:
            return None
        if self.added is None:
            share = limit_fraction(pixels, self.value)
        else:
            held = np.isfinite(pixels)
            share = float(np.mean(reaches(np.asarray(self.added[box])[inside], self.value)[held])) if held.any() else 0.0
        return None if share == 0 and self.record is not None and self.record.elsewhere_unknown else share


def end_of_type(channels: Mapping[str, np.ndarray]) -> dict[str, Limit]:
    """As it was decided before 2026-12-25; results from then are calculated again in this way."""
    return {cid: Limit(None, largest_value(plane.dtype)) for cid, plane in channels.items()}


def limit_of(plane: np.ndarray, channel: ChannelSpecType, bits: int | None = None) -> Limit:
    """The limit of one colour of a field, from its own plane."""
    if channel.acquisition_saturation_value is not None:  # the researcher has said it: acquisition_saturation_fraction
        return Limit(None, largest_value(plane.dtype))
    record = record_of(plane, bits)
    as_ever = record.found_by == "type" and record.limit == largest_value(plane.dtype)
    return Limit(None if as_ever else record, record.limit)


def limits_of_planes(channels: Mapping[str, np.ndarray], specification: RegionMeasurementSpecType) -> dict[str, Limit]:
    """Where nothing is known of the images but their values. A plane that cannot be measured is refused by the measurement."""
    return {channel.channel_id: limit_of(channels[channel.channel_id], channel) for channel in specification.channels
            if is_plane(channels.get(channel.channel_id))}


def limits_of(info: RegionImageInfo, channels: Mapping[str, np.ndarray], outlines: Mapping[str, np.ndarray]) -> dict[str, Limit]:
    """The limits of the colours of a field. ``outlines``: for a sum along Z, the largest value of its planes at every pixel."""
    limits = {}
    added = summed(info.model_dump(include={"reading"}))
    for channel in info.channels:
        cid = channel.channel_id
        plane, bits = channels[cid], info.recorded_bits.get(cid)
        if added:
            largest = outlines.get(cid)
            record = (SaturationRecord(limit=None, found_by=None, of_added_planes=True) if largest is None or largest is plane
                      else record_of(largest, bits, of_added_planes=True))
            limits[cid] = Limit(record, record.limit, largest)
        else:
            limits[cid] = limit_of(plane, channel, bits)
    return limits


def saved_limits(table: Mapping[str, Any], info: RegionImageInfo, channels: Mapping[str, np.ndarray],
                 saturated: Mapping[str, np.ndarray]) -> dict[str, Limit]:
    """The limits for calculating a saved table again. ``saturated``: of sums along Z, whose planes are no longer there, which pixels
    are saturated; none of a colour that is missing here."""
    records = {item["channel"]["channel_id"]: item.get("saturation") for item in table["channel_provenance"]}
    if not any(records.values()):
        return end_of_type(channels)
    limits = {} if summed(info.model_dump(include={"reading"})) else limits_of(info, channels, {})
    for cid, saved in records.items():
        if saved and saved.get("of_added_planes"):
            record = SaturationRecord.model_validate(saved)
            where = saturated.get(cid)
            limits[cid] = Limit(record, None if record.limit is None else 1, np.zeros(channels[cid].shape, bool) if where is None else where)
    return limits


def saturated_pixels(limit: Limit) -> np.ndarray | None:
    """Of a sum along Z: which of its pixels are saturated. None when there are none, or when it is unknown."""
    if limit.added is None or limit.value is None:
        return None
    where = np.zeros(limit.added.shape, bool)
    for rows in band_rows(where.shape):
        where[rows] = reaches(np.asarray(limit.added[rows]), limit.value)
        let_go(limit.added)
    return where if where.any() else None


# --- In results -----------------------------------------------------------------------------------------------------------

SATURATED = "selected_regions_have_saturated_pixels"
UNKNOWN = "saturation_of_selected_regions_unknown"


def saturated(row: Any) -> bool | None:
    """Whether a region has saturated pixels in a colour, from its row in a table. None where nobody can know."""
    said = [row.get(name) if isinstance(row, Mapping) else getattr(row, name, None)
            for name in ("storage_limit_fraction", "acquisition_saturation_fraction")]
    return True if any(said) else None if said == [None, None] else False


def unknown_among(rows: Iterable[Mapping[str, Any]], key: str) -> dict[str, int]:
    """For the record of a gate: of how many nuclei nobody can know it; nothing when there are none."""
    count = sum(row.get(key) is None for row in rows)
    return {"saturation_unknown_nuclei": count} if count else {}


def by_condition(selected: Iterable[Mapping[str, Any]], tables: Mapping[str, Mapping[str, Any]], channels: Mapping[str, str]) -> list[dict[str, Any]]:
    """How many of the regions of a result have saturated pixels in this colour (``channels``: its ID in every field), for each condition. Empty when none has. A nucleus
    without nucleoplasm is in no table and has none."""
    return counted_by_condition(selected, saturated_regions(tables, channels))


def saturated_regions(tables: Mapping[str, Mapping[str, Any]], channels: Mapping[str, str]) -> dict[tuple[str, int], bool | None]:
    """The regions that have saturated pixels in this colour (True), and those of which nobody can know it (None)."""
    return {(fid, row["region_id"]): state for fid, table in tables.items() for row in table["rows"]
            if row["channel_id"] == channels.get(fid) and (state := saturated(row)) is not False}


def counted_by_condition(selected: Iterable[Mapping[str, Any]], said: Mapping[tuple[str, int], bool | None]) -> list[dict[str, Any]]:
    """``by_condition`` from the ``saturated_regions`` of the tables."""
    if not said_now():
        return []
    counts: dict[Any, dict[str, Any]] = {}
    for one in selected:
        count = counts.setdefault(one.get("condition"), {"condition": one.get("condition"), "regions": 0, "saturated": 0, "unknown": 0})
        state = said.get((one["field_id"], one["region_id"]), False)
        count["regions"] += 1
        count["saturated"] += state is True
        count["unknown"] += state is None
    return list(counts.values()) if any(count["saturated"] or count["unknown"] for count in counts.values()) else []


def warnings_of(counts: Collection[Mapping[str, Any]]) -> list[str]:
    return [code for code, key in ((SATURATED, "saturated"), (UNKNOWN, "unknown")) if any(count[key] for count in counts)]


def methods_lines(selection: Mapping[str, Any] | None, order: Sequence[str] = (), nouns: str = "regions") -> list[str]:
    """What a figure's Methods and legend say about the saturated regions of a saved result; nothing where it has none. ``order``: the
    groups as they stand in a figure from 2.2.0 on, which names only those that have some; ``nouns``: what its points are."""
    place = {group: index for index, group in enumerate(order)}
    counts = sorted((selection or {}).get("saturation") or [], key=lambda count: place.get(count["condition"], len(place)))

    def said(key: str) -> str:
        return ", ".join(f"{count[key]:,} of {count['regions']:,} {nouns} ({count[key] / count['regions']:.1%})"
                         + (f" of {count['condition']}" if count["condition"] else "") for count in counts if count["regions"] and (count[key] or not order))

    lines = []
    if any(count["saturated"] for count in counts):
        lines.append(f"Saturated pixels, which hold the largest value that the detector or the file could give, lie in {said('saturated')}. "
                     f"These {nouns} are included; their intensities are too low by an unknown amount.")
    if any(count["unknown"] for count in counts):
        lines.append(f"Whether pixels are saturated is unknown for {said('unknown')}: their values were calculated after the image was "
                     "taken, which can hide the limit of the detector.")
    return lines
