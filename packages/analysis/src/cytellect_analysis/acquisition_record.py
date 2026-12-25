"""Acquisition records read from the image files, and their comparison (acquisition-record/1.0.0).

The settings that a microscope wrote into its file (per channel the exposure, the gain, the binning, the detector, the light
and the pinhole, and whether a laser scanned the sample; the objective and the acquisition date) are read as they are written:
from an OME record here, from the files of the makers by open_images.py. Reading a record is not an inference: a value the file
does not hold stays missing and is never filled in, and dates never decide whether runs are independent (E-05).

The comparison answers one question for the fields a result uses: do their files record the same settings? It never says
the images are comparable. See docs/methods.md, "Acquisition records 1.0.0".
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from typing import Annotated, Any, Literal

from pydantic import Field, FiniteFloat

from .regions import Id, RegionModel

VERSION: Literal["acquisition-record/1.0.0"] = "acquisition-record/1.0.0"
# Settings written by a camera vary in their last digits (999.99 ms for 1 s): values within 1 % are the same setting.
SETTING_TOLERANCE = 0.01
# The gain of a scanned image is a voltage: the signal grows with about its seventh power, and files write it exactly.
VOLTAGE_TOLERANCE = 0.001
PIXEL_SIZE_TOLERANCE = 0.001
IMAGED_AREA_TOLERANCE = 0.05

Text = Annotated[str, Field(min_length=1, max_length=80)]
IsoDate = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
State = Literal["same", "different", "partial", "absent"]
Positive = Annotated[FiniteFloat, Field(gt=0)]


def _absent(value: Any) -> bool:
    return value is None


class ChannelAcquisition(RegionModel):
    # Of a camera. A scanning microscope has none: what some programs write there is the time that the whole image took.
    exposure_ms: Positive | None = None
    # Of a camera, or the voltage of a detector that has its gain from it.
    gain: FiniteFloat | None = None
    binning: Text | None = None
    detector: Text | None = None
    # Read since 2026-12-25. A record without them keeps its bytes.
    # What the microscope multiplied the values by after the detector.
    digital_gain: Positive | None = Field(default=None, exclude_if=_absent)
    # Of the laser line or the lamp that lit this channel, as the file gives it: mostly in percent.
    light_power: Positive | None = Field(default=None, exclude_if=_absent)
    pinhole_um: Positive | None = Field(default=None, exclude_if=_absent)
    # Whether a laser went over the sample point by point. False: a camera took the image at once.
    scanned: bool | None = Field(default=None, exclude_if=_absent)


class AcquisitionRecord(RegionModel):
    """What one file records. Every value may be missing; a file without a record has all of them missing."""
    version: Literal["acquisition-record/1.0.0"] = VERSION
    # The date as the file writes it, without a time zone conversion.
    acquired_on: IsoDate | None = None
    objective_na: Annotated[FiniteFloat, Field(gt=0)] | None = None
    objective_magnification: Annotated[FiniteFloat, Field(gt=0)] | None = None
    channels: dict[Id, ChannelAcquisition] = Field(default_factory=dict)


CHANNEL_ITEMS = ("exposure_ms", "gain", "digital_gain", "binning", "detector", "light_power", "pinhole_um", "scanned")
FIELD_ITEMS = ("objective_na", "objective_magnification")
_MS = {"s": 1e3, "ms": 1.0, "µs": 1e-3, "\u03bcs": 1e-3, "us": 1e-3, "ns": 1e-6, "min": 6e4}
_UM = {"µm": 1.0, "\u03bcm": 1.0, "um": 1.0, "nm": 1e-3, "mm": 1e3}
# The kinds of microscope in the words of OME and of the makers. Nikon names two in a row: "Widefield Fluorescence, Laser Scan
# Confocal".
_SCANNING = re.compile(r"laser ?scan|\blsm\b|(?:multi|two) ?photon|second ?harmonic|\bsted\b", re.I)
_CAMERA = re.compile(r"wide ?field|spinning ?dis[ck]|slit ?scan|swept ?field|structured ?illumination|total ?internal|\btirf\b|\bspim\b", re.I)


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


def scanned_by(kind: str | None) -> bool | None:
    """Whether a laser goes over the sample point by point in this kind of microscope. None where the words do not say it."""
    return True if _SCANNING.search(kind or "") else False if _CAMERA.search(kind or "") else None


def light_on(lines: Mapping[float, float], seen_nm: float | None = None) -> float | None:
    """How strong the light was that lit a colour, by the power of each line (its nanometres) that was on. Of several it is the
    longest one below the light that reaches the detector: a dye sends out longer waves than those that it was lit with."""
    if len(lines) == 1:
        return next(iter(lines.values()))
    below = [line for line in lines if line < (seen_nm or 0)]
    return lines[max(below)] if below else None


def channel_settings(node, detectors: Mapping[str, str | None]) -> dict[str, Any]:
    """How an OME record says that a channel was taken, but for the exposure, which stands with the planes. ``detectors``: their
    models by their IDs."""
    found: dict[str, Any] = {"scanned": scanned_by(node.get("AcquisitionMode"))}
    if (unit := _UM.get(node.get("PinholeSizeUnit") or "µm")) and (size := _positive(_number(node.get("PinholeSize")))):
        found["pinhole_um"] = size * unit
    lines = {}
    for number, light in enumerate(n for n in node if _name(n) == "LightSourceSettings"):
        kept = _number(light.get("Attenuation"))
        if kept is not None and 0 <= kept < 1:
            lines[_number(light.get("Wavelength")) or float(number)] = (1 - kept) * 100
    found["light_power"] = light_on(lines, _number(node.get("EmissionWavelength")))
    for setting in (n for n in node if _name(n) in ("DetectorSettings", "DetectorRef")):
        found.update(gain=_number(setting.get("Gain") or setting.get("Voltage")), binning=_text(setting.get("Binning")),
                     detector=detectors.get(setting.get("ID") or ""))
    return found


def channel_record(said: Any) -> ChannelAcquisition:
    """What a reader of image files found about how a colour was taken (open_images.Channel)."""
    found = {name: getattr(said, name) for name in ChannelAcquisition.model_fields}
    return ChannelAcquisition.model_validate({**found, "binning": _text(found["binning"]), "detector": _text(found["detector"])})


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
            channels[cid].update(channel_settings(node, detectors))
        exposures: dict[int, set[float]] = {}
        for plane in (n for n in pixels if _name(n) == "Plane"):
            index, exposure = _number(plane.get("TheC")), _positive(_number(plane.get("ExposureTime")))
            unit = _MS.get(plane.get("ExposureTimeUnit") or "s")
            if index is not None and exposure is not None and unit is not None:
                exposures.setdefault(int(index), set()).add(exposure * unit)
        for index, values in exposures.items():
            # One plane per channel is registered; differing exposures of one channel name no single setting.
            if 0 <= index < len(channel_ids) and len(values) == 1 and not channels[channel_ids[index]].get("scanned"):
                channels[channel_ids[index]]["exposure_ms"] = next(iter(values))
    return AcquisitionRecord(
        acquired_on=acquired,
        objective_na=_positive(_number(objective.get("LensNA"))) if objective is not None else None,
        objective_magnification=_positive(_number(objective.get("NominalMagnification"))) if objective is not None else None,
        channels={cid: ChannelAcquisition.model_validate(value) for cid, value in channels.items()})


def tolerance_of(item: str, scanned: bool) -> float:
    """How far two recorded numbers of this setting may lie apart, by their share, and still be the same setting. ``scanned``:
    whether one of their images is, which records before 2026-12-25 never say."""
    return VOLTAGE_TOLERANCE if item == "gain" and scanned else SETTING_TOLERANCE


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
    ``absent``: no field records a setting. ``same``: every field records how much light the values of every channel stand
    for, by the exposure or, of a scanned image, by the gain or the power of the laser, and no recorded setting differs.
    ``partial``: anything between. ``recorded_field_ids`` record it for every channel asked for.
    """
    records = {fid: record_of(info) for fid, info in infos.items()}
    channels = sorted(set(channel_ids))

    def told(record: Mapping[str, Any], cid: str) -> bool:
        own = (record.get("channels") or {}).get(cid) or {}
        return any(own.get(name) is not None for name in (("gain", "light_power") if own.get("scanned") else ("exposure_ms",)))
    items: list[tuple[str, str | None, dict[str, Any]]] = []
    for name in FIELD_ITEMS:
        items.append((name, None, {fid: record.get(name) for fid, record in records.items()}))
    for cid in channels:
        for name in CHANNEL_ITEMS:
            items.append((name, cid, {fid: ((record.get("channels") or {}).get(cid) or {}).get(name)
                                      for fid, record in records.items()}))
    differences, complete, anything = [], {fid for fid, record in records.items() if all(told(record, cid) for cid in channels)}, False
    for name, channel, values in items:
        known = {fid: value for fid, value in values.items() if value is not None}
        anything = anything or bool(known)
        scanned = any(((record.get("channels") or {}).get(channel) or {}).get("scanned") for record in records.values())
        groups = _groups(known, tolerance_of(name, scanned))
        if len(groups) > 1:
            differences.append({"item": name, "channel_id": channel,
                                "values": [{"value": value, "field_ids": sorted(members)} for value, members in groups]})
    state: State = ("different" if differences else "absent" if not anything or not records
                    else "same" if channels and complete == set(records) else "partial")
    return {"version": VERSION, "state": state, "channel_ids": channels, "field_count": len(records),
            "recorded_field_ids": sorted(complete) if channels else [], "differences": differences}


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


def dates_disjoint(a: Iterable[str | None], b: Iterable[str | None]) -> bool:
    """Two groups with known dates share none of them: a difference between them cannot be told from the day's."""
    first, second = {value for value in a if value}, {value for value in b if value}
    return bool(first and second) and not first & second
