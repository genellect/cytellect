"""The brightness of a stain in a comparison 3.0.0: from the values that were measured to those that are compared.

How (above the background or as recorded, divided by the exposure, along Z) is decided for all compared images together in
brightness.py. Here the saved tables and image records give it what it needs, and its answer is applied to the values.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any, get_args

import numpy as np

from .acquisition_record import image_type, number_type, plane_type
from .brightness import (
    BrightnessDecision,
    BrightnessImage,
    ImageSettings,
    brightness,
    decide_brightness,
    settings_of,
)
from .experiment_comparison_images import NAMED_EXPOSURE
from .import_planes import type_of_sum
from .older_results import planes_recorded
from .one_colour import provenance_of
from .pixel_values import SampleType

# The measures that say how bright a stain is. A ratio of two places of one nucleus is not one of them.
METRICS = frozenset({"mean", "median", "integrated"})


def is_brightness(metric: str) -> bool:
    return metric in METRICS


def recorded_background(provenance: Mapping[str, Any]) -> float | None:
    """The background of one colour of an image as its table records it: the median of the place that the researcher outlined,
    or what the measurement found by itself. None where it looked for none, or found none."""
    record = provenance.get("background")
    if record is None:
        return provenance.get("background_median")
    return record.get("level", record.get("background_median"))


def free_share(provenance: Mapping[str, Any]) -> float | None:
    """How much of an image is free of cells: the part of its blocks in which the background was looked for."""
    record = provenance.get("background") or {}
    return record["blocks_used"] / of if (of := record.get("block_count", 0) - record.get("uniform_block_count", 0)) > 0 else None


def _types(kind: str, info: Mapping[str, Any], channel_id: str, planes: int) -> list[str]:
    """In which types the file of an image can hold one colour (acquisition_record.number_type). ``kind``: that of the measured values,
    which for a sum of ``planes`` is wider than its own. An image that was imported before its own type was recorded says the bits of
    whole numbers up to 16 and the range of fractions, or neither. Several types have sums of one then: 32-bit planes and fractions
    both end in float64."""
    if planes == 1:
        return [image_type(kind, info, channel_id)]
    held = [name for name in get_args(SampleType) if type_of_sum(np.dtype(name), planes) == kind] or [kind]
    if not planes_recorded():
        return [number_type(held[0])]
    if own := plane_type(info, channel_id):
        return [own]
    if (info.get("value_ranges") or {}).get(channel_id):
        return ["fractions"]
    if bits := (info.get("recorded_bits") or {}).get(channel_id):
        return [{7: "int8", 15: "int16"}.get(bits, "uint8" if bits <= 8 else "uint16")]
    return list(dict.fromkeys(map(number_type, held)))


def _read(field: Mapping[str, Any], channel_id: str) -> tuple[Mapping[str, Any], ImageSettings, list[str]]:
    """What is recorded about a colour in one image, whatever its ID is there (one_colour.py), and in which types its file can hold it."""
    own, info = provenance_of(field, channel_id), field.get("image_info") or {}
    assert own is not None  # the images that do not have it were left aside before
    settings = settings_of(info, own["channel"]["channel_id"])
    return own, settings, _types(own["dtype"], info, own["channel"]["channel_id"], settings.planes)


def stored_as(fields: Iterable[Mapping[str, Any]], channel_id: str) -> dict[str, str]:
    """The type of the numbers in which the files of the measured images hold one colour. Where the record of an image leaves several
    open, it is the one that the other images have. An image that could be like either of two others is left out: it differs from none."""
    types = {field["field_id"]: _read(field, channel_id)[2] for field in fields}
    known = {own[0] for own in types.values() if len(own) == 1}
    fitting = {fid: [name for name in own if name in known] or own[:1] for fid, own in types.items()}
    return {fid: own[0] for fid, own in fitting.items() if len(own) == 1}


def decide(sources: Iterable[Mapping[str, Any]], channel_id: str, places: Mapping[str, str]) -> BrightnessDecision:
    """``sources``: the measured images. ``places``: the compared ones among them, each with its experiment or animal."""
    compared = [field for field in sources if field["field_id"] in places]
    types, images = stored_as(compared, channel_id), []
    for field in compared:
        own, settings, _ = _read(field, channel_id)
        images.append(BrightnessImage(field_id=field["field_id"], unit=places[field["field_id"]], background=recorded_background(own), free=free_share(own),
                                      settings=settings.model_copy(update={"storage": types.get(field["field_id"])})))
    return decide_brightness(images)


def measured_pixels(tables: Mapping[str, Mapping[str, Any]], ids: Mapping[str, str]) -> dict[tuple[str, int], int]:
    """How many pixels of every region a sum of a colour adds up: those that hold a number. ``ids``: that of the colour in every image."""
    return {(fid, row["region_id"]): row["area_px"] - (row.get("missing_pixels") or 0)
            for fid, table in tables.items() for row in table["rows"] if row["channel_id"] == ids[fid]}


def compare_as(decision: BrightnessDecision, rows: Iterable[dict[str, Any]], pixels: Mapping[tuple[str, int], int] | None = None) -> None:
    """Gives every row the brightness that is compared as its ``value``, and keeps the measured one beside it (``measured``).
    A value of an image that is not compared has none. ``pixels``: for a sum over the pixels of a region."""
    for row in rows:
        measured, of = row["value"], decision.images.get(row["field_id"])
        row["measured"] = measured
        row["value"] = None if measured is None or of is None else brightness(
            measured, of, 1.0 if pixels is None else pixels[row["field_id"], row["region_id"]])


def measured_in(unit: str, decision: BrightnessDecision) -> str:
    """The unit of the compared values: the sum over the planes of a stack is multiplied by their distance."""
    return f"{unit} × µm" if decision.stacks is not None and decision.stacks.per_um else unit


def other_exposure(decision: BrightnessDecision) -> set[str]:
    """The images that were taken with an exposure so far from the one that all are brought to, or else from that of most, that an
    experiment is named for it: an automatic exposure is hardly ever the same twice."""
    if not decision.exposures:
        return set()
    usual = max(decision.exposures, key=lambda own: (own.exposure_ms == decision.exposure_ms, len(own.field_ids), -own.exposure_ms))
    return {fid for own in decision.exposures if abs(math.log(own.exposure_ms / usual.exposure_ms)) > math.log1p(NAMED_EXPOSURE) for fid in own.field_ids}
