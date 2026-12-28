"""Acquisition records read from the image files, and their comparison (acquisition-record/1.0.0).

The settings a microscope wrote into an OME file (exposure, gain and binning per channel, the objective, the detector
and the acquisition date) are read as they are written. Reading a record is not an inference: a value the file does not
hold stays missing and is never filled in, and dates never decide whether runs are independent (E-05).

The comparison answers one question for the fields a result uses: do their files record the same settings? It never says
the images are comparable. See docs/methods.md, "Acquisition records 1.0.0".
"""
from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Collection, Hashable, Iterable, Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import Field, FiniteFloat

from .import_words import summed
from .older_results import said_now, types_of_images
from .one_colour import provenance_of
from .regions import Id, RegionModel

VERSION: Literal["acquisition-record/1.0.0"] = "acquisition-record/1.0.0"
# Settings written by a camera vary in their last digits (999.99 ms for 1 s): values within 1 % are the same setting.
SETTING_TOLERANCE = 0.01
PIXEL_SIZE_TOLERANCE = 0.001
IMAGED_AREA_TOLERANCE = 0.05

Text = Annotated[str, Field(min_length=1, max_length=80)]
IsoDate = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
State = Literal["same", "different", "partial", "absent"]


class ChannelAcquisition(RegionModel):
    exposure_ms: Annotated[FiniteFloat, Field(gt=0)] | None = None
    gain: FiniteFloat | None = None
    binning: Text | None = None
    detector: Text | None = None


class AcquisitionRecord(RegionModel):
    """What one file records. Every value may be missing; a file without a record has all of them missing."""
    version: Literal["acquisition-record/1.0.0"] = VERSION
    # The date as the file writes it, without a time zone conversion.
    acquired_on: IsoDate | None = None
    objective_na: Annotated[FiniteFloat, Field(gt=0)] | None = None
    objective_magnification: Annotated[FiniteFloat, Field(gt=0)] | None = None
    channels: dict[Id, ChannelAcquisition] = Field(default_factory=dict)


CHANNEL_ITEMS = ("exposure_ms", "gain", "binning", "detector")
FIELD_ITEMS = ("objective_na", "objective_magnification")
_MS = {"s": 1e3, "ms": 1.0, "µs": 1e-3, "\u03bcs": 1e-3, "us": 1e-3, "ns": 1e-6, "min": 6e4}


def _name(node) -> str:
    return node.tag.rsplit("}", 1)[-1]


def _number(value: str | None) -> float | None:
    try:
        number = float(value) if value is not None else math.nan
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _positive(value: float | None) -> float | None:
    return value if value is not None and value > 0 else None


def _text(value: str | None) -> str | None:
    text = " ".join(value.split()) if value else ""
    return text[:80] or None


def record_from_ome(root, channel_ids: list[str]) -> AcquisitionRecord:
    """The record of a one-image OME document (already parsed); ``channel_ids`` in the file's channel order."""
    images = [node for node in root if _name(node) == "Image"]
    if len(images) != 1:
        return AcquisitionRecord()
    image = images[0]
    detectors: dict[str, str | None] = {}
    objectives: dict[str, Any] = {}
    for instrument in (node for node in root if _name(node) == "Instrument"):
        for part in instrument:
            if _name(part) == "Detector" and part.get("ID"):
                detectors[part.get("ID")] = _text(part.get("Model"))
            elif _name(part) == "Objective" and part.get("ID"):
                objectives[part.get("ID")] = part
    acquired, objective, pixels = None, None, None
    for node in image:
        if _name(node) in ("AcquisitionDate", "AcquiredDate"):
            # The calendar date the file writes; an incomplete or impossible one is not a date.
            found = re.match(r"^(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?:$|T)", (node.text or "").strip())
            acquired = "-".join(found.groups()) if found else None
        elif _name(node) in ("ObjectiveSettings", "ObjectiveRef"):
            objective = objectives.get(node.get("ID"))
        elif _name(node) == "Pixels":
            pixels = node
    channels: dict[str, dict[str, Any]] = {cid: {} for cid in channel_ids}
    if pixels is not None:
        described = [n for n in pixels if _name(n) == "Channel"]
        # Settings that are not described for each channel could be another channel's.
        for cid, node in zip(channel_ids, described, strict=True) if len(described) == len(channel_ids) else ():
            for setting in (n for n in node if _name(n) in ("DetectorSettings", "DetectorRef")):
                channels[cid].update(gain=_number(setting.get("Gain")), binning=_text(setting.get("Binning")),
                                     detector=detectors.get(setting.get("ID") or ""))
        exposures: dict[int, set[float]] = {}
        for plane in (n for n in pixels if _name(n) == "Plane"):
            index, exposure = _number(plane.get("TheC")), _positive(_number(plane.get("ExposureTime")))
            unit = _MS.get(plane.get("ExposureTimeUnit") or "s")
            if index is not None and exposure is not None and unit is not None:
                exposures.setdefault(int(index), set()).add(exposure * unit)
        for index, values in exposures.items():
            # One plane per channel is registered; differing exposures of one channel name no single setting.
            if 0 <= index < len(channel_ids) and len(values) == 1:
                channels[channel_ids[index]]["exposure_ms"] = next(iter(values))
    return AcquisitionRecord(
        acquired_on=acquired,
        objective_na=_positive(_number(objective.get("LensNA"))) if objective is not None else None,
        objective_magnification=_positive(_number(objective.get("NominalMagnification"))) if objective is not None else None,
        channels={cid: ChannelAcquisition.model_validate(value) for cid, value in channels.items()})


def record_of(image_info: Mapping[str, Any]) -> dict[str, Any]:
    value = image_info.get("acquisition")
    return dict(value) if isinstance(value, Mapping) else {}


def _groups(values: Mapping[str, Any], tolerance: float) -> list[tuple[Any, list[str]]]:
    """Field IDs by equal value; numbers within the tolerance of a group's first (smallest) value are equal."""
    groups: list[tuple[Any, list[str]]] = []
    numeric = all(isinstance(value, (int, float)) for value in values.values())
    for fid, value in sorted(values.items(), key=lambda item: (item[1] if numeric else str(item[1]), item[0])):
        for known, members in groups:
            if known == value or numeric and abs(value - known) <= tolerance * max(abs(value), abs(known)):
                members.append(fid)
                break
        else:
            groups.append((value, [fid]))
    return groups


def compare_settings(infos: Mapping[str, Mapping[str, Any]], channel_ids: Iterable[str]) -> dict[str, Any]:
    """Compare the recorded settings of the fields for these channels.

    ``different``: at least one recorded setting differs, also when other fields record none.
    ``absent``: no field records a setting. ``same``: every field records the exposure of every channel, and no
    recorded setting differs. ``partial``: anything between. ``recorded_field_ids`` record every exposure asked for.
    """
    records = {fid: record_of(info) for fid, info in infos.items()}
    channels = sorted(set(channel_ids))
    items: list[tuple[str, str | None, dict[str, Any]]] = []
    for name in FIELD_ITEMS:
        items.append((name, None, {fid: record.get(name) for fid, record in records.items()}))
    for cid in channels:
        for name in CHANNEL_ITEMS:
            items.append((name, cid, {fid: ((record.get("channels") or {}).get(cid) or {}).get(name)
                                      for fid, record in records.items()}))
    differences, complete, anything = [], set(records), False
    for name, channel, values in items:
        known = {fid: value for fid, value in values.items() if value is not None}
        anything = anything or bool(known)
        if name == "exposure_ms":
            complete &= set(known)
        groups = _groups(known, SETTING_TOLERANCE)
        if len(groups) > 1:
            differences.append({"item": name, "channel_id": channel,
                                "values": [{"value": value, "field_ids": sorted(members)} for value, members in groups]})
    state: State = ("different" if differences else "absent" if not anything or not records
                    else "same" if channels and complete == set(records) else "partial")
    return {"version": VERSION, "state": state, "channel_ids": channels, "field_count": len(records),
            "recorded_field_ids": sorted(complete) if channels else [], "differences": differences}


def completed_records(images: Iterable[str], ways: Sequence[Mapping[str, Hashable]]) -> dict[str, tuple[Hashable, ...]]:
    """The combination of settings of every image, completed by those of the images that it was taken like. ``ways``: for every setting
    its value in the images that record it. A setting that a file does not record contradicts nothing: beginning with the
    fullest and most frequent records, every image joins the first class that it does not contradict, and tells it what else it
    records. An image that records none of the settings is absent."""
    recorded = {fid: tuple(way.get(fid) for way in ways) for fid in sorted(set(images))}
    held = Counter(key for key in recorded.values() if any(value is not None for value in key))
    classes: list[tuple[Hashable, ...]] = []
    of: dict[tuple[Hashable, ...], int] = {}
    for key in sorted(held, key=lambda key: (key.count(None), -held[key], tuple(map(repr, key)))):
        place = next((place for place, own in enumerate(classes) if all(a is None or b is None or a == b for a, b in zip(key, own, strict=True))), len(classes))
        of[key] = place
        classes[place:place + 1] = [key if place == len(classes) else tuple(b if a is None else a for a, b in zip(key, classes[place], strict=True))]
    return {fid: classes[of[key]] for fid, key in recorded.items() if key in of}


def taken_alike(images: Iterable[str], ways: Sequence[Mapping[str, Hashable]]) -> dict[str, int]:
    """The images in classes that were taken with the same combination of settings, the largest class as 0. Looked at one by one,
    settings can seem half alike although no two images were taken alike. See ``completed_records``."""
    records = completed_records(images, ways)
    sizes = Counter(records.values())
    order = {key: index for index, key in enumerate(sorted(sizes, key=lambda key: (-sizes[key], tuple(map(repr, key)))))}
    return {fid: order[key] for fid, key in records.items()}


def records_setting(info: Mapping[str, Any], channel_id: str) -> bool:
    """Whether the file records any setting of the objective or of this channel."""
    record = record_of(info)
    channel = (record.get("channels") or {}).get(channel_id) or {}
    return any(value is not None for value in [*(record.get(name) for name in FIELD_ITEMS), *(channel.get(name) for name in CHANNEL_ITEMS)])


def pixel_sizes(infos: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """``same``, ``different``, ``partial`` (some fields have none) or ``absent``, with the sizes in µm."""
    known = {fid: (value["pixel_size_x_um"], value["pixel_size_y_um"]) for fid, info in infos.items()
             if isinstance(value := info.get("calibration"), Mapping)}
    axes = [_groups({fid: value[axis] for fid, value in known.items()}, PIXEL_SIZE_TOLERANCE) for axis in (0, 1)]
    state: State = ("absent" if not known else "different" if any(len(groups) > 1 for groups in axes)
                    else "partial" if len(known) < len(infos) else "same")
    return {"state": state, "field_count": len(infos), "known_field_ids": sorted(known)}


def pixel_size_ways(infos: Mapping[str, Mapping[str, Any]]) -> list[dict[str, int]]:
    """For each direction, the place of every image among the sizes that differ by more than the tolerance."""
    known = {fid: value for fid, info in infos.items() if isinstance(value := info.get("calibration"), Mapping)}
    return [{fid: index for index, (_, members) in enumerate(_groups({fid: value[axis] for fid, value in known.items()}, PIXEL_SIZE_TOLERANCE)) for fid in members}
            for axis in ("pixel_size_x_um", "pixel_size_y_um")]


def imaged_area_way(infos: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """The place of every image among the areas that differ by more than the tolerance: in µm², or in pixels where not
    every image has a pixel size."""
    shapes = {fid: math.prod(shape) for fid, info in infos.items() if (shape := info.get("shape"))}
    known = {fid: size["pixel_size_x_um"] * size["pixel_size_y_um"] for fid, info in infos.items() if isinstance(size := info.get("calibration"), Mapping)}
    areas = {fid: pixels * known[fid] if known.keys() >= shapes.keys() else float(pixels) for fid, pixels in shapes.items()}
    return {fid: index for index, (_, members) in enumerate(_groups(areas, IMAGED_AREA_TOLERANCE)) for fid in members}


def acquisition_dates(snapshot: Mapping[str, Mapping[str, Any]]) -> dict[str, str | None]:
    """Each field's acquisition date: the one the researcher entered, else the one its file records."""
    return {fid: (field.get("metadata") or {}).get("acquisition_date") or record_of(field.get("image_info") or {}).get("acquired_on")
            for fid, field in snapshot.items()}


# Values that are brightnesses as the image holds them, with the scale of its numbers.
BRIGHTNESS = frozenset({"mean", "median", "integrated", "mean_corrected", "median_corrected", "integrated_corrected"})
SCALES_MAY_DIFFER = ("Some of the images hold only values from 0 to 1, while the background of others lies above 1: their values may lie on "
                     "different scales.")


def number_type(dtype: str, bits: int | None = None) -> str:
    """The type of the numbers of an image, for the question whether two images have the same: fractions are one type, with however many
    digits they are kept. ``bits``: those of the file, where the plane is stored with more because another colour of the file needs them
    (``recorded_bits``). A colour of 8 bits goes to 255 then, as in a file of its own."""
    if bits is not None and bits <= 16 and dtype != "uint8":
        return "uint8" if bits <= 8 else "uint16" if dtype.startswith("float") else dtype
    return "fractions" if dtype.startswith("float") else dtype


def image_type(dtype: str, info: Mapping[str, Any] | None, channel_id: str) -> str:
    """The same for a colour of a field. The bits of a sum along Z are those of the planes that were added, not its own."""
    if not types_of_images():
        return dtype
    return number_type(dtype, None if not info or summed(info) else (info.get("recorded_bits") or {}).get(channel_id))


def own_type(field: Mapping[str, Any], channel_id: str | None) -> str | None:
    """The same for the colour that a result reads in one of its images, whatever its ID is there."""
    read = provenance_of(field, channel_id)
    return None if read is None else image_type(read["dtype"], field.get("image_info"), read["channel"]["channel_id"])


def scales_may_differ(infos: Iterable[Mapping[str, Any]], channel_id: str) -> bool:
    """Whether some of these images hold only values from 0 to 1, as one does that was divided by its largest value, and the background
    of others lies above 1. It is a sign, and no proof: ratio images of one kind can lie on both sides of 1. So it is said, and
    withholds nothing. It is not seen where the background was subtracted."""
    ranges = [own for info in infos if (own := (info.get("value_ranges") or {}).get(channel_id))]
    return any(own["smallest"] >= 0 and own["largest"] <= 1 for own in ranges) and any(own["background"] > 1 for own in ranges)


def types_differ(types: Iterable[str]) -> bool:
    """Whether images hold different types of numbers (``number_type``), such as 8 and 16 bits, or one of them fractions: their values can
    lie on different scales."""
    return said_now() and len(set(types)) > 1


def value_types(fields: Iterable[Mapping[str, Any]], used: Collection[str], channel_id: str) -> set[str]:
    """The types of the images of this channel in the measured fields that are used."""
    return {own_type(field, channel_id) or "" for field in fields if field["field_id"] in used}


def dates_disjoint(a: Iterable[str | None], b: Iterable[str | None]) -> bool:
    """Two groups with known dates share none of them: a difference between them cannot be told from the day's."""
    first, second = {value for value in a if value}, {value for value in b if value}
    return bool(first and second) and not first & second
