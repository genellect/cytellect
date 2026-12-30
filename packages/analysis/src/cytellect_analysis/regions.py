"""Generic, original-pixel region measurements; not connected to the Web API yet.

Scientific protocol 1.0.0. Existing NCL/GFP recipes keep their own contracts and
outputs. A channel label is explicit acquisition metadata, never inferred from
its colour, filename or internal role in another recipe.
"""
from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from heapq import merge
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, TypeAdapter, field_validator, model_validator

from .field_bands import band_rows, let_go
from .masks import region_boxes, validate_label_array
from .measurement import corrected_values, limit_fraction, region_values
from .pixel_values import (
    SampleType,
    extremes,
    is_plane,
    largest_value,
    median,
    missing_pixels,
    numbers,
    sample_code,
)

if TYPE_CHECKING:
    from .region_corrections import Unchanged
    from .saturation import Limit

Id = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")]
Label = Annotated[str, Field(min_length=1, max_length=120)]
# The longest reason a researcher can save when excluding a field on the workspace's selection screen.
# Every table that repeats that reason accepts the same length.
FIELD_EXCLUSION_REASON_MAX: Final = 300
Positive = Annotated[FiniteFloat, Field(gt=0)]
# The value at which the detector is full: that of a 12-bit camera in a 16-bit file, or of a sum of frames in 32 bits.
SaturationValue = Annotated[int | FiniteFloat, Field(gt=0)]
PROTOCOL_VERSION: Literal["1.0.0"] = "1.0.0"


class RegionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, revalidate_instances="always")

    @field_validator("identity_confirmed", "confirmed", mode="before", check_fields=False)
    @classmethod
    def explicit_confirmation(cls, value):
        if type(value) is not bool or value is not True:
            raise ValueError("explicit_confirmation_required")
        return value


# The stain in the name of a file with several colours. Nobody knows which of them it is, so it is the name of none; it tells them from
# those of a file whose name has another stain (colour_identity.py, one_colour.py).
OfFile = Annotated[Label | None, Field(exclude_if=lambda value: value is None)]


class ChannelDefinition(RegionModel):
    channel_id: Id
    label: Label
    stain: Label | None = None
    acquisition_saturation_value: SaturationValue | None = None
    acquisition_saturation_confirmed: bool = False
    of_file: OfFile = None

    @field_validator("label", "stain")
    @classmethod
    def descriptive_text(cls, value: str | None) -> str | None:
        if value is not None and (not value.strip() or any(ord(char) < 32 for char in value)):
            raise ValueError("channel_label_invalid")
        return value

    @model_validator(mode="after")
    def known_acquisition_limit(self):
        if (self.acquisition_saturation_value is not None) != self.acquisition_saturation_confirmed:
            raise ValueError("acquisition_saturation_requires_confirmed_value")
        return self


class ChannelSpec(RegionModel):
    channel_id: Id
    label: Label
    stain: Label | None = None
    identity_confirmed: Literal[True]
    acquisition_saturation_value: SaturationValue | None = None
    acquisition_saturation_confirmed: bool = False
    of_file: OfFile = None

    @field_validator("label", "stain")
    @classmethod
    def descriptive_text(cls, value: str | None) -> str | None:
        if value is not None and (not value.strip() or any(ord(char) < 32 for char in value)):
            raise ValueError("channel_label_invalid")
        return value

    @model_validator(mode="after")
    def known_acquisition_limit(self):
        if (self.acquisition_saturation_value is not None) != self.acquisition_saturation_confirmed:
            raise ValueError("acquisition_saturation_requires_confirmed_value")
        return self


class ObservedChannelSpec(ChannelDefinition):
    """Recorded import evidence is not a human acquisition confirmation."""
    identity_source: Literal["filename", "ome_metadata", "user_entered", "unresolved"]

    @model_validator(mode="after")
    def unresolved_stain(self):
        if self.identity_source == "unresolved" and self.stain is not None:
            raise ValueError("unresolved_channel_cannot_establish_stain")
        return self


ChannelSpecType = ChannelSpec | ObservedChannelSpec
CHANNEL_SPEC: TypeAdapter[ChannelSpecType] = TypeAdapter(ChannelSpecType)


class CalibrationProposal(RegionModel):
    """The pixel size the file records (pixel_size.py). It is the field's Calibration2D (source ``file``) unless
    the researcher enters another; it is kept so that the file's own value stays known."""
    pixel_size_x_um: Positive
    pixel_size_y_um: Positive
    source: Literal["ome_metadata", "imagej_metadata", "metamorph_metadata"] = "ome_metadata"


def _absent(value) -> bool:
    return value is None


# Pixels that hold no number in a channel (NaN, infinite). They are left out of its values; the record names them only
# where there are any.
MissingPixels = Annotated[int | None, Field(ge=1, exclude_if=_absent)]
NO_NUMBERS: Final = "no_pixel_with_a_number"
LIMIT_UNKNOWN: Final = "storage_limit_unknown"
SATURATION_RULE: Literal["saturation/1.0.0"] = "saturation/1.0.0"


class SaturationRecord(RegionModel):
    """How it was found which pixels of a channel are saturated: those that ``storage_limit_fraction`` counts (saturation.py).
    A result names it only where they are not simply those at the end of the channel's type of 8 or 16 bits."""
    rule: Literal["saturation/1.0.0"] = SATURATION_RULE
    limit: int | FiniteFloat | None  # a pixel that holds this value is saturated; None: nobody can know
    found_by: Literal["type", "recorded_bits", "values"] | None
    # The channel is a sum along Z: the limit is that of the planes that were added, and a pixel is saturated where any of them is.
    of_added_planes: bool = Field(default=False, exclude_if=lambda value: not value)
    # The values were calculated: a pixel at the limit is saturated, but of a region without one nobody can know it.
    elsewhere_unknown: bool = Field(default=False, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def known_or_not(self):
        if (self.limit is None) != (self.found_by is None) or self.elsewhere_unknown and self.found_by != "values":
            raise ValueError("saturation_record_inconsistent")
        return self


Saturation = Annotated[SaturationRecord | None, Field(exclude_if=_absent)]


class Calibration2D(RegionModel):
    """The pixel size areas in µm² use. ``source`` says where it came from: the image file, or the researcher's entry.
    A size saved before the source was recorded (2026-12) carries ``confirmed`` instead and keeps its bytes."""
    pixel_size_x_um: Positive
    pixel_size_y_um: Positive
    confirmed: Literal[True] | None = Field(default=None, exclude_if=_absent)
    source: Literal["file", "entered"] | None = Field(default=None, exclude_if=_absent)

    @field_validator("confirmed", mode="before")
    @classmethod
    def explicit_confirmation(cls, value):
        # Absent, or the true an earlier version recorded; never false or a word.
        if value is not None and value is not True:
            raise ValueError("explicit_confirmation_required")
        return value

    @model_validator(mode="after")
    def finite_pixel_area(self):
        if (self.confirmed is None) == (self.source is None):
            raise ValueError("calibration_source_required")
        area = self.pixel_size_x_um * self.pixel_size_y_um
        if not math.isfinite(area) or area <= 0:
            raise ValueError("calibration_pixel_area_unrepresentable")
        return self


class RegionSetSpec(RegionModel):
    region_set_id: Id
    label: Label
    mask_revision_id: Id
    source: Literal["manual", "imported", "stardist_nuclear", "fiji_positive_regions", "fiji_nuclear_compartment", "cellpose_cell"]
    defining_channel_id: Id | None = None

    @field_validator("label")
    @classmethod
    def descriptive_text(cls, value: str) -> str:
        if not value.strip() or any(ord(char) < 32 for char in value):
            raise ValueError("region_label_invalid")
        return value

    @model_validator(mode="after")
    def detector_requires_channel(self):
        if self.source in ("stardist_nuclear", "fiji_positive_regions", "fiji_nuclear_compartment", "cellpose_cell") and self.defining_channel_id is None:
            raise ValueError("nuclear_detection_requires_defining_channel")
        return self


class BackgroundSpec(RegionModel):
    channel_id: Id
    roi_revision_id: Id
    confirmed: Literal[True]


class RegionMeasurementSpec(RegionModel):
    protocol_version: Literal["1.0.0"] = PROTOCOL_VERSION
    field_id: Id
    analysis_revision_id: Id
    region_set: RegionSetSpec
    channels: Annotated[tuple[ChannelSpec, ...], Field(min_length=1)]
    backgrounds: Annotated[tuple[BackgroundSpec, ...], Field(min_length=1)]
    calibration: Calibration2D | None = None

    @model_validator(mode="after")
    def consistent_channel_ids(self):
        ids = [channel.channel_id for channel in self.channels]
        background_ids = [background.channel_id for background in self.backgrounds]
        if len(ids) != len(set(ids)) or len(background_ids) != len(set(background_ids)):
            raise ValueError("duplicate_channel_or_background_id")
        if set(ids) != set(background_ids):
            raise ValueError("every_channel_requires_background_spec")
        defining = self.region_set.defining_channel_id
        if defining is not None and defining not in ids:
            raise ValueError("unknown_defining_channel")
        return self


class ChannelProvenance(RegionModel):
    channel: ChannelSpec
    dtype: SampleType
    pixel_sha256: str
    background_mask_sha256: str
    background_revision_id: Id
    background_pixel_count: int
    background_median: float
    storage_maximum: int | float
    saturation: Saturation = None
    missing_pixels: MissingPixels = None


_FIELD_NAMES: dict[frozenset[str], set[str]] = {}


class RegionRow(RegionModel):
    """A row of a table. Pydantic notes for every instance which fields it was given, 2 kB each; a large field has several
    hundred thousand rows that were given the same ones: they share one set of names."""

    @model_validator(mode="after")
    def shared_names(self):
        names = self.__pydantic_fields_set__
        object.__setattr__(self, "__pydantic_fields_set__", _FIELD_NAMES.setdefault(frozenset(names), names))
        return self


class RegionMeasurementRow(RegionRow):
    field_id: Id
    analysis_revision_id: Id
    region_set_id: Id
    mask_revision_id: Id
    region_id: int
    channel_id: Id
    area_px: int
    area_um2: float | None
    area_missing_reason: Literal["calibration_unknown"] | None
    mean: float | None
    median: float | None
    integrated: float | None
    mean_corrected: float | None
    median_corrected: float | None
    integrated_corrected: float | None
    intensity_missing_reason: Literal["no_pixel_with_a_number"] | None = Field(default=None, exclude_if=_absent)
    missing_pixels: MissingPixels = None
    storage_limit_fraction: float | None
    storage_limit_missing_reason: Literal["storage_limit_unknown"] | None = Field(default=None, exclude_if=_absent)
    acquisition_saturation_fraction: float | None
    acquisition_saturation_missing_reason: Literal["acquisition_limit_unknown"] | None
    touches_border: bool


class RegionMeasurementTable(RegionModel):
    protocol_version: Literal["1.0.0"] = PROTOCOL_VERSION
    status: Literal["measured", "no_regions"]
    field_id: Id
    analysis_revision_id: Id
    region_set: RegionSetSpec
    shape_yx: tuple[int, int]
    mask_sha256: str
    hash_format: Literal["cytellect-array-v1"] = "cytellect-array-v1"
    calibration: Calibration2D | None
    channel_provenance: tuple[ChannelProvenance, ...]
    rows: tuple[RegionMeasurementRow, ...]


def _array_digest(shape: tuple[int, ...], dtype: str) -> hashlib._Hash:
    """The hash of an array of this shape, before its samples: they follow in row order, little-endian."""
    return hashlib.sha256(f"cytellect-array-v1|{dtype}|{shape[0]},{shape[1]}|".encode("ascii"))


def _array_hash(array: np.ndarray, dtype: str) -> str:
    """Hash explicit original shape plus canonical little-endian samples."""
    digest = _array_digest(array.shape, dtype)
    for rows in band_rows(array.shape):
        digest.update(np.ascontiguousarray(array[rows], dtype=np.dtype(dtype)))
        let_go(array)
    return digest.hexdigest()


def plane_hash(plane: np.ndarray) -> str:
    """The hash of an image plane in its own type."""
    return _array_hash(plane, sample_code(plane.dtype))


def plane_record(plane: np.ndarray, saved: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What a table says of a plane. ``saved``: what one says of the same plane already (region_corrections.py)."""
    known = {"pixel_sha256": plane_hash(plane), "missing_pixels": missing_pixels(plane) or None} if saved is None else {
        "pixel_sha256": saved["pixel_sha256"], "missing_pixels": saved.get("missing_pixels")}
    return {"dtype": plane.dtype.name, "storage_maximum": largest_value(plane.dtype), **known}


def check_acquisition_limit(plane: np.ndarray, limit: int | float | None) -> None:
    """A detector that is full at ``limit`` cannot have recorded more, nor can the type have held it."""
    if limit is None:
        return
    ends = extremes(plane)
    if limit > largest_value(plane.dtype) or ends is not None and ends[1] > float(plane.dtype.type(limit)):
        raise ValueError("acquisition_limit_inconsistent_with_source")


def measure_regions(
    channels: dict[str, np.ndarray], labels: np.ndarray, background_masks: dict[str, np.ndarray],
    specification: RegionMeasurementSpec, limits: Mapping[str, Limit] | None = None, unchanged: Unchanged | None = None,
) -> RegionMeasurementTable:
    """Measure all nonzero regions in every explicitly identified channel.

    IDs may be sparse or describe disconnected pixel unions. Neither property
    implies multiple biological cells. All backgrounds must be confirmed and
    outside the union of this region set. No unconfirmed offset is assumed zero.
    ``limits`` tells the saturated pixels (saturation.py); without it the values of the planes alone decide.
    ``unchanged``: a saved table, from which the regions that were not touched are taken (region_corrections.py).
    """
    specification = RegionMeasurementSpec.model_validate(specification)
    validate_label_array(labels)
    ids = {channel.channel_id for channel in specification.channels}
    if set(channels) != ids or set(background_masks) != ids:
        raise ValueError("region_channel_or_background_mapping_mismatch")
    for channel in specification.channels:
        image, background = channels[channel.channel_id], background_masks[channel.channel_id]
        if not is_plane(image) or image.shape != labels.shape:
            raise ValueError("region_source_shape_or_dtype_invalid")
        if (not isinstance(background, np.ndarray) or background.dtype != np.bool_
                or background.shape != labels.shape or not background.any()):
            raise ValueError("region_background_nonempty_boolean_shape_required")
        if np.any(background & (labels > 0)):
            raise ValueError("region_background_overlaps_measured_regions")
        if not len(numbers(image[background])):
            raise ValueError("region_background_nonempty_boolean_shape_required")
        check_acquisition_limit(image, channel.acquisition_saturation_value)

    if limits is None:
        from .saturation import limits_of_planes  # it is built on the contracts of this module

        limits = limits_of_planes(channels, specification)
    backgrounds = {entry.channel_id: entry for entry in specification.backgrounds}
    provenance = tuple(ChannelProvenance(
        channel=channel, **plane_record(channels[channel.channel_id], None if unchanged is None else unchanged.planes[channel.channel_id]),
        background_mask_sha256=_array_hash(background_masks[channel.channel_id], "|u1"),
        background_revision_id=backgrounds[channel.channel_id].roi_revision_id,
        background_pixel_count=int(background_masks[channel.channel_id].sum()),
        background_median=median(numbers(channels[channel.channel_id][background_masks[channel.channel_id]])),
        saturation=limits[channel.channel_id].record,
    ) for channel in specification.channels)
    by_channel = {record.channel.channel_id: record for record in provenance}
    rows = []
    height, width = labels.shape
    # Each region is read inside its bounding box: the same pixels in the same order, so the same values.
    for object_id, box in (region_boxes(labels) if unchanged is None else unchanged.boxes).items():
        mask = labels[box] == object_id
        area_px = int(mask.sum())
        calibration = specification.calibration
        area_um2 = (area_px * (calibration.pixel_size_x_um * calibration.pixel_size_y_um)
                    if calibration is not None else None)
        if area_um2 is not None and (not math.isfinite(area_um2) or area_um2 <= 0):
            raise ValueError("calibrated_region_area_unrepresentable")
        border = box[0].start == 0 or box[1].start == 0 or box[0].stop == height or box[1].stop == width
        for channel in specification.channels:
            pixels = channels[channel.channel_id][box][mask]
            origin = by_channel[channel.channel_id]
            saturation = channel.acquisition_saturation_value
            missing = area_px - len(numbers(pixels))
            saturated = limits[channel.channel_id].share(pixels, box, mask)
            rows.append(RegionMeasurementRow(
                field_id=specification.field_id, analysis_revision_id=specification.analysis_revision_id,
                region_set_id=specification.region_set.region_set_id,
                mask_revision_id=specification.region_set.mask_revision_id,
                region_id=int(object_id), channel_id=channel.channel_id,
                area_px=area_px, area_um2=area_um2,
                area_missing_reason="calibration_unknown" if calibration is None else None,
                **region_values(channels[channel.channel_id][box], mask, origin.background_median),
                intensity_missing_reason=NO_NUMBERS if missing == area_px else None, missing_pixels=missing or None,
                storage_limit_fraction=saturated, storage_limit_missing_reason=LIMIT_UNKNOWN if saturated is None else None,
                acquisition_saturation_fraction=limit_fraction(pixels, saturation) if saturation is not None else None,
                acquisition_saturation_missing_reason="acquisition_limit_unknown" if saturation is None else None,
                touches_border=border,
            ))
    if unchanged is not None:
        saved = (RegionMeasurementRow(**{**row, **corrected_values(
            row["mean"], row["median"], row["integrated"], row["area_px"] - row.get("missing_pixels", 0),
            by_channel[row["channel_id"]].background_median, channels[row["channel_id"]].dtype)}) for row in unchanged.rows(specification))
        rows = list(merge(saved, rows, key=lambda row: row.region_id))
    return RegionMeasurementTable(
        status="measured" if rows else "no_regions", field_id=specification.field_id,
        analysis_revision_id=specification.analysis_revision_id, region_set=specification.region_set,
        shape_yx=tuple(labels.shape), mask_sha256=_array_hash(labels, "<u4"),
        calibration=specification.calibration, channel_provenance=provenance, rows=tuple(rows),
    )
