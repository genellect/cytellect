"""The brightness of a stain in a comparison 3.0.0: from the values that were measured to those that are compared.

How (above the background or as recorded, divided by the exposure, along Z) is decided for all compared images together in
brightness.py. Here the saved tables and image records give it what it needs, and its answer is applied to the values.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, get_args

import numpy as np

from .acquisition_record import image_type
from .brightness import (
    BrightnessDecision,
    BrightnessImage,
    ImageSettings,
    brightness,
    decide_brightness,
    settings_of,
)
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


def _settings(image_info: Mapping[str, Any], channel_id: str, kind: str) -> ImageSettings:
    """``kind``: the type of the measured values. That of a sum is wider than the one in which the file holds its planes."""
    own = settings_of(image_info, channel_id, kind)
    held = kind if own.planes == 1 else next((name for name in get_args(SampleType) if type_of_sum(np.dtype(name), own.planes) == kind), kind)
    return own.model_copy(update={"storage": image_type(held, image_info, channel_id)})


def decide(sources: Iterable[Mapping[str, Any]], channel_id: str, places: Mapping[str, str]) -> BrightnessDecision:
    """``sources``: the measured images. ``places``: the compared ones among them, each with its experiment or animal."""
    images = []
    for field in sources:
        if field["field_id"] in places:
            own = provenance_of(field, channel_id)
            assert own is not None
            images.append(BrightnessImage(field_id=field["field_id"], unit=places[field["field_id"]], background=recorded_background(own),
                                          settings=_settings(field.get("image_info") or {}, own["channel"]["channel_id"], own["dtype"])))
    return decide_brightness(images)


def measured_pixels(tables: Mapping[str, Mapping[str, Any]], channels: Mapping[str, str]) -> dict[tuple[str, int], int]:
    """How many pixels of every region a sum of a colour adds up: those that hold a number. ``channels``: its ID in every image."""
    return {(fid, row["region_id"]): row["area_px"] - (row.get("missing_pixels") or 0)
            for fid, table in tables.items() for row in table["rows"] if row["channel_id"] == channels.get(fid)}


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
    """The images that were taken with another exposure than the one that all are brought to, or else than most."""
    if not decision.exposures:
        return set()
    usual = max(decision.exposures, key=lambda own: (own.exposure_ms == decision.exposure_ms, len(own.field_ids), -own.exposure_ms))
    return {fid for own in decision.exposures if own is not usual for fid in own.field_ids}
