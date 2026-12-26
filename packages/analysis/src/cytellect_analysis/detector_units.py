"""The brightnesses in the settings and the records of the detectors: values of the image, always.

Most detectors take 8 or 16 bits and see any other plane as a copy (pixel_values.py). A setting that is a brightness says so in
its type (``Annotated[FiniteFloat, Brightness.LEVEL]``), and here is the only place where such numbers become steps of the copy
and back. A detector that takes the values as they are needs none of it (``sees_the_image``).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypeVar

import numpy as np
from pydantic import BaseModel

from .cellpose_engine import CellposeParameters
from .ncl_objects import NclObjectDetector
from .nucleolar_detector_v2 import NucleolarDetectorV20
from .pixel_values import STEPS, Brightness, on_the_line

Settings = TypeVar("Settings", bound=BaseModel)
LEVEL, DIFFERENCE = Brightness.LEVEL, Brightness.DIFFERENCE


def sees_the_image(settings: BaseModel) -> bool:
    return isinstance(settings, NclObjectDetector)


def brightnesses(settings: BaseModel) -> dict[str, tuple[float, Brightness]]:
    """The settings of a detector that are values of the image, by name."""
    return {name: (float(value), kind) for name, field in type(settings).model_fields.items() for kind in field.metadata
            if isinstance(kind, Brightness) and (value := getattr(settings, name)) is not None}


def levels(settings: BaseModel) -> list[float]:
    """The brightnesses that a detector compares the image with: they have to lie on the line of its copy."""
    return [value for value, kind in brightnesses(settings).values() if kind is LEVEL]


def for_the_copy(settings: Settings, line: dict[str, Any] | None) -> Settings:
    """The settings of a detector in steps of the copy that it is given."""
    if line is None:
        return settings
    placed = {level["value"]: level["step"] for level in line.get("levels", ())}
    steps = {name: placed.get(value, on_the_line(value, line)) if kind is LEVEL else value * line["steps_per_unit"]
             for name, (value, kind) in brightnesses(settings).items()}
    return settings.model_copy(update={name: float(np.clip(value, 0, STEPS)) for name, value in steps.items()})


def recorded(settings: BaseModel) -> dict[str, Brightness]:
    """The brightnesses that a run of this detector records of the plane it was given, by name."""
    if isinstance(settings, NucleolarDetectorV20) and settings.source == "marker":  # above its background, which was taken off
        return dict.fromkeys(("minimum", "maximum", "threshold", "marker_signal", "marker_noise", "noise"), DIFFERENCE)
    if isinstance(settings, CellposeParameters):
        return {**dict.fromkeys(("background", "original_low", "original_high", "normalization_low", "normalization_high", "upper_threshold"), LEVEL),
                **dict.fromkeys(("noise", "detection_low", "detection_high"), DIFFERENCE)}
    return dict.fromkeys(("threshold", "detection_minimum", "detection_maximum", "source_bin_boundary", "reference_median",
                          "normalization_low", "normalization_high"), LEVEL)


def of_the_image(record: Any, kinds: Mapping[str, Brightness], line: dict[str, Any] | None) -> Any:
    """What a detector recorded of its copy, with the brightnesses among it (``kinds``, by name) in values of the image."""
    if line is None or not isinstance(record, (dict, list)):
        return record
    placed = {level["step"]: level["value"] for level in line.get("levels", ())}
    if isinstance(record, list):
        return [of_the_image(item, kinds, line) for item in record]

    def value(name: str, item: Any) -> Any:
        if name not in kinds or isinstance(item, bool) or not isinstance(item, (int, float)):
            return of_the_image(item, kinds, line)
        if kinds[name] is DIFFERENCE:
            return item / line["steps_per_unit"]
        return placed.get(item, item / line["steps_per_unit"] + line["value_of_step_0"])

    return {name: value(name, item) for name, item in record.items()}
