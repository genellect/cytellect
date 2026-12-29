"""The brightness of a stain in a comparison 3.0.0: from the values that were measured to those that are compared.

How (above the background or as recorded, divided by the exposure, along Z) is decided for all compared images together in
brightness.py. Here the saved tables and image records give it what it needs, and its answer is applied to the values.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any, get_args

import numpy as np

from .acquisition_record import image_type, number_type
from .brightness import (
    BrightnessDecision,
    BrightnessImage,
    ImageSettings,
    backgrounds_of,
    brightness,
    decide_brightness,
    settings_of,
)
from .experiment_comparison_images import NAMED_EXPOSURE
from .import_planes import type_of_sum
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


def _settings(image_info: Mapping[str, Any], channel_id: str, kind: str) -> ImageSettings:
    """``kind``: the type of the measured values. That of a sum is wider than the one in which the file holds its planes. Fractions are
    one type, and a colour of 8 bits is one of 8 bits also where the file keeps it with more (acquisition_record.number_type)."""
    own = settings_of(image_info, channel_id, kind)
    if own.planes == 1:
        return own.model_copy(update={"storage": image_type(kind, image_info, channel_id)})
    plane = next((name for name in get_args(SampleType) if type_of_sum(np.dtype(name), own.planes) == kind), kind)
    return own.model_copy(update={"storage": number_type(plane)})


def _read(field: Mapping[str, Any], channel_id: str) -> tuple[Mapping[str, Any], ImageSettings]:
    """What is recorded about a colour in one image, whatever its ID is there (one_colour.py)."""
    own = provenance_of(field, channel_id)
    assert own is not None  # the images that do not have it were left aside before
    return own, _settings(field.get("image_info") or {}, own["channel"]["channel_id"], own["dtype"])


def stored_as(field: Mapping[str, Any], channel_id: str) -> str:
    """The type of the numbers in which the file of a measured image holds one colour."""
    return _read(field, channel_id)[1].storage or ""


def _images(sources: Iterable[Mapping[str, Any]], channel_id: str, places: Mapping[str, str]) -> list[BrightnessImage]:
    images = []
    for field in sources:
        if field["field_id"] in places:
            own, settings = _read(field, channel_id)
            images.append(BrightnessImage(field_id=field["field_id"], unit=places[field["field_id"]], background=recorded_background(own), free=free_share(own),
                                          settings=settings))
    return images


def decide(sources: Iterable[Mapping[str, Any]], channel_id: str, places: Mapping[str, str]) -> BrightnessDecision:
    """``sources``: the measured images. ``places``: the compared ones among them, each with its experiment or animal."""
    return decide_brightness(_images(sources, channel_id, places))


def backgrounds(sources: Iterable[Mapping[str, Any]], channel_id: str, places: Mapping[str, str]) -> dict[str, float | None]:
    """The background of every compared image, for ratios inside each of them: one image without any takes it from no other."""
    return {fid: None if found is None else found[0] for fid, found in backgrounds_of(_images(sources, channel_id, places))[0].items()}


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
