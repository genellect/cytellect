"""Area-only 2.0.0, raw 3.0.0 and automatic-background 4.0.0; corrected protocol 1.0.0 is unchanged."""
from __future__ import annotations

import math
from collections.abc import Iterator, Mapping
from heapq import merge
from typing import TYPE_CHECKING, Annotated, Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, TypeAdapter, model_validator

from . import background_candidate, background_level
from .field_bands import label_areas, let_go
from .masks import region_boxes, validate_label_array
from .measurement import corrected_values, limit_fraction, region_values
from .options import fast
from .pixel_values import SampleType, is_plane, largest_value, numbers
from .region_policy import (
    MEASUREMENT_POLICY,
    MODE_BY_PROTOCOL,
    AutomaticBackgroundPolicy,
    MeasurementPolicy,
    RawIntensityPolicy,
    finds_background,
    has_rings,
)
from .region_policy import RegionMeasurementPolicy as RegionMeasurementPolicy
from .regions import (
    LIMIT_UNKNOWN,
    NO_NUMBERS,
    Calibration2D,
    ChannelSpecType,
    Id,
    MissingPixels,
    RegionMeasurementSpec,
    RegionMeasurementTable,
    RegionModel,
    RegionRow,
    RegionSetSpec,
    Saturation,
    _absent,
    _array_hash,
    check_acquisition_limit,
    measure_regions,
    plane_record,
)
from .saturation import Limit, limits_of_planes
from .stain_ring import RingProvenance, measure_rings, ring_size

if TYPE_CHECKING:
    from .region_corrections import Unchanged

Digest64 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
PositiveInt = Annotated[int, Field(ge=1)]
Count = Annotated[int, Field(ge=0)]
ROWS_AT_ONCE = 4096  # rows of a table after which the pages of the planes that they were read from are let go
SAFE_ERROR_CODES = frozenset({
    "region_area_only_backgrounds_forbidden", "region_measurement_protocol_mismatch",
    "region_metric_not_measured", "region_automatic_background_roi_conflict",
    "region_background_exclusion_invalid",
})


class AreaBackgroundProvenance(RegionModel):
    status: Literal["not_measured"] = "not_measured"
    reason: Literal["not_required_for_area"] = "not_required_for_area"


class RegionMeasurementSpecV2(RegionModel):
    protocol_version: Literal["2.0.0"] = "2.0.0"
    measurement: RegionMeasurementPolicy
    field_id: Id
    analysis_revision_id: Id
    region_set: RegionSetSpec
    channels: Annotated[tuple[ChannelSpecType, ...], Field(min_length=1)]
    calibration: Calibration2D | None = None

    @model_validator(mode="after")
    def consistent_channel_ids(self):
        if self.measurement.mode != MODE_BY_PROTOCOL[self.protocol_version]:
            raise ValueError("region_measurement_protocol_mismatch")
        ids = [channel.channel_id for channel in self.channels]
        if len(ids) != len({cid.casefold() for cid in ids}):
            raise ValueError("duplicate_region_channel_ids")
        if self.region_set.defining_channel_id is not None and self.region_set.defining_channel_id not in ids:
            raise ValueError("unknown_defining_channel")
        return self


class ChannelProvenanceV2(RegionModel):
    channel: ChannelSpecType
    dtype: SampleType
    pixel_sha256: Digest64
    storage_maximum: int | FiniteFloat
    saturation: Saturation = None
    missing_pixels: MissingPixels = None
    background: AreaBackgroundProvenance

    @model_validator(mode="after")
    def consistent_storage_limit(self):
        maximum = largest_value(np.dtype(self.dtype))
        if self.storage_maximum != maximum:
            raise ValueError("region_channel_provenance_inconsistent")
        limit = self.channel.acquisition_saturation_value
        if limit is not None and limit > maximum:
            raise ValueError("acquisition_limit_inconsistent_with_source")
        return self


class RegionMeasurementRowV2(RegionRow):
    field_id: Id
    analysis_revision_id: Id
    region_set_id: Id
    mask_revision_id: Id
    region_id: Annotated[int, Field(ge=1, le=4294967295)]
    channel_id: Id
    area_px: Annotated[int, Field(gt=0)]
    area_um2: Annotated[FiniteFloat, Field(gt=0)] | None
    area_missing_reason: Literal["calibration_unknown"] | None
    mean: None
    median: None
    integrated: None
    mean_corrected: None
    median_corrected: None
    integrated_corrected: None
    intensity_missing_reason: Literal["not_requested"]
    storage_limit_fraction: None
    storage_limit_missing_reason: Literal["not_requested"]
    acquisition_saturation_fraction: None
    acquisition_saturation_missing_reason: Literal["not_requested"]
    touches_border: bool


class RegionMeasurementTableV2(RegionModel):
    protocol_version: Literal["2.0.0"] = "2.0.0"
    measurement: RegionMeasurementPolicy
    status: Literal["measured", "no_regions"]
    field_id: Id
    analysis_revision_id: Id
    region_set: RegionSetSpec
    shape_yx: tuple[PositiveInt, PositiveInt]
    mask_sha256: Digest64
    hash_format: Literal["cytellect-array-v1"] = "cytellect-array-v1"
    calibration: Calibration2D | None
    channel_provenance: Annotated[tuple[ChannelProvenanceV2, ...], Field(min_length=1)]
    rows: tuple[RegionMeasurementRowV2, ...]

    @model_validator(mode="after")
    def complete_measurement_table(self):
        if self.measurement.mode != MODE_BY_PROTOCOL[self.protocol_version]:
            raise ValueError("region_measurement_protocol_mismatch")
        channels = [item.channel.channel_id for item in self.channel_provenance]
        if len(channels) != len({cid.casefold() for cid in channels}):
            raise ValueError("duplicate_region_channel_ids")
        if (self.region_set.defining_channel_id is not None
                and self.region_set.defining_channel_id not in channels):
            raise ValueError("unknown_defining_channel")
        if bool(self.rows) != (self.status == "measured"):
            raise ValueError("region_measurement_table_inconsistent")
        regions: dict[int, dict[str, RegionMeasurementRowV2]] = {}
        maximum_area = self.shape_yx[0] * self.shape_yx[1]
        for row in self.rows:
            if (row.field_id != self.field_id or row.analysis_revision_id != self.analysis_revision_id
                    or row.region_set_id != self.region_set.region_set_id
                    or row.mask_revision_id != self.region_set.mask_revision_id
                    or row.channel_id not in channels or row.area_px > maximum_area):
                raise ValueError("region_measurement_table_inconsistent")
            if row.channel_id in regions.setdefault(row.region_id, {}):
                raise ValueError("region_measurement_table_inconsistent")
            regions[row.region_id][row.channel_id] = row
        total_area = 0
        for group in regions.values():
            if set(group) != set(channels):
                raise ValueError("region_measurement_table_inconsistent")
            areas = {(row.area_px, row.area_um2, row.area_missing_reason, row.touches_border)
                     for row in group.values()}
            if len(areas) != 1:
                raise ValueError("region_measurement_table_inconsistent")
            area_px, area_um2, reason, _ = next(iter(areas))
            total_area += area_px
            expected_area = (area_px * (self.calibration.pixel_size_x_um * self.calibration.pixel_size_y_um)
                             if self.calibration is not None else None)
            if expected_area is not None and (not math.isfinite(expected_area) or expected_area <= 0):
                raise ValueError("calibrated_region_area_unrepresentable")
            if (area_um2 != expected_area or
                    reason != ("calibration_unknown" if self.calibration is None else None)):
                raise ValueError("region_area_calibration_mismatch")
        if total_area > maximum_area:
            raise ValueError("region_measurement_table_inconsistent")
        return self


class RegionMeasurementSpecV3(RegionMeasurementSpecV2):
    measurement: RawIntensityPolicy  # type: ignore[assignment]
    protocol_version: Literal["3.0.0"] = "3.0.0"  # type: ignore[assignment]


class RawBackgroundProvenance(RegionModel):
    status: Literal["not_established"] = "not_established"  # type: ignore[assignment]
    reason: Literal["raw_measurement_only"] = "raw_measurement_only"  # type: ignore[assignment]


class _AutomaticRecord(BaseModel):
    # Deliberately not RegionModel: RegionModel only admits confirmed=True,
    # and this record must state that no person confirmed the background.
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, revalidate_instances="always")


class BackgroundLevelConstants(_AutomaticRecord):
    block_px: int
    perinuclear_margin_px: int
    margin_metric: str
    min_free_fraction: float
    level_of_block: str
    quantile_of_levels: float
    quantile_method: str

    @model_validator(mode="after")
    def recorded_protocol_constants(self):
        if self.model_dump() != background_level.CONSTANTS:
            raise ValueError("background_level_constants_mismatch")
        return self


class BackgroundLevelProvenance(_AutomaticRecord):
    """The level of the background of one colour (background_level.py), found in ``blocks_used`` of the blocks of the image."""
    status: Literal["established", "not_established"]
    background_source: Literal["automatic_level"] = "automatic_level"
    confirmed: Literal[False] = False
    algorithm: Literal["cytellect-background-level"] = "cytellect-background-level"
    algorithm_version: Literal["2.0.0"] = "2.0.0"
    constants: BackgroundLevelConstants
    exclusion_mask_sha256: Digest64
    additional_exclusion: bool
    block_count: Count
    blocks_used: Count
    uniform_block_count: Count
    level: FiniteFloat | None
    reason: Literal["background_level_no_free_block", "background_level_saturated"] | None

    @model_validator(mode="after")
    def consistent_outcome(self):
        established = self.status == "established"
        if (established != (self.reason is None) or established != (self.level is not None) or established != (self.blocks_used > 0)
                or self.blocks_used + self.uniform_block_count > self.block_count):
            raise ValueError("background_level_provenance_inconsistent")
        return self


class ChannelProvenanceV3(ChannelProvenanceV2):
    background: RawBackgroundProvenance | BackgroundLevelProvenance  # type: ignore[assignment]


class RegionMeasurementRowV3(RegionMeasurementRowV2):
    mean: FiniteFloat | None  # type: ignore[assignment]
    median: FiniteFloat | None  # type: ignore[assignment]
    integrated: FiniteFloat | None  # type: ignore[assignment]
    missing_pixels: MissingPixels = None
    intensity_missing_reason: Literal["no_pixel_with_a_number"] | None = None  # type: ignore[assignment]
    correction_missing_reason: Literal["background_not_established"] = "background_not_established"  # type: ignore[assignment]
    storage_limit_fraction: Annotated[FiniteFloat, Field(ge=0, le=1)] | None  # type: ignore[assignment]
    storage_limit_missing_reason: Literal["storage_limit_unknown"] | None = None  # type: ignore[assignment]
    acquisition_saturation_fraction: Annotated[FiniteFloat, Field(ge=0, le=1)] | None  # type: ignore[assignment]
    acquisition_saturation_missing_reason: Literal["acquisition_limit_unknown"] | None  # type: ignore[assignment]
    # The ring around a nucleus (stain_ring.py), since policy 1.4.0: how many of its pixels hold a number, and their mean, which
    # is absent where there is none. A row without rings keeps its bytes.
    ring_px: Count | None = Field(default=None, exclude_if=_absent)
    ring_mean: FiniteFloat | None = Field(default=None, exclude_if=_absent)

    @model_validator(mode="after")
    def consistent_ring(self):
        if (self.ring_mean is not None) != bool(self.ring_px):
            raise ValueError("region_ring_inconsistent")
        return self

    @model_validator(mode="after")
    def consistent_raw_values(self):
        values = (self.mean, self.median, self.integrated)
        if any((value is None) != (self.intensity_missing_reason is not None) for value in values):
            raise ValueError("region_raw_intensity_inconsistent")
        measured = self.area_px - (self.missing_pixels or 0)
        if measured < 0 or (measured == 0) != (self.mean is None):
            raise ValueError("region_raw_intensity_inconsistent")
        if (self.mean is not None and self.integrated is not None
                and not math.isclose(self.integrated, self.mean * measured, rel_tol=1e-12, abs_tol=1e-9)):
            raise ValueError("region_raw_intensity_inconsistent")
        if ((self.acquisition_saturation_fraction is None) != (self.acquisition_saturation_missing_reason is not None)
                or (self.storage_limit_fraction is None) != (self.storage_limit_missing_reason is not None)):
            raise ValueError("region_raw_intensity_inconsistent")
        return self


class RegionMeasurementTableV3(RegionMeasurementTableV2):
    measurement: RawIntensityPolicy  # type: ignore[assignment]
    protocol_version: Literal["3.0.0"] = "3.0.0"  # type: ignore[assignment]
    channel_provenance: Annotated[tuple[ChannelProvenanceV3, ...], Field(min_length=1)]  # type: ignore[assignment]
    rows: tuple[RegionMeasurementRowV3, ...]  # type: ignore[assignment]
    ring: RingProvenance | None = Field(default=None, exclude_if=_absent)

    @model_validator(mode="after")
    def rings_as_the_policy_says(self):
        rings = has_rings(self.measurement, self.region_set.region_set_id)
        if (self.ring is not None) != rings or any((row.ring_px is not None) != rings for row in self.rows):
            raise ValueError("region_measurement_protocol_mismatch")
        return self

    @model_validator(mode="after")
    def background_as_the_policy_says(self):
        for item in self.channel_provenance:
            if self.measurement.mode == "raw_intensity" and isinstance(item.background, BackgroundLevelProvenance) != finds_background(self.measurement):
                raise ValueError("region_measurement_protocol_mismatch")
        return self

    @model_validator(mode="after")
    def values_the_type_can_hold(self):
        types = {item.channel.channel_id: np.dtype(item.dtype) for item in self.channel_provenance}
        ends = {cid: (0.0 if kind.kind == "u" else -float(largest_value(kind)) - 1, float(largest_value(kind)))
                for cid, kind in types.items()}
        for row in self.rows:
            low, high = ends[row.channel_id]
            if any(value is not None and not low <= value <= high for value in (row.mean, row.median, row.ring_mean)):
                raise ValueError("region_raw_intensity_inconsistent")
        return self


class RegionMeasurementSpecV4(RegionMeasurementSpecV2):
    measurement: AutomaticBackgroundPolicy  # type: ignore[assignment]
    protocol_version: Literal["4.0.0"] = "4.0.0"  # type: ignore[assignment]


class AutomaticBackgroundConstants(_AutomaticRecord):
    tile_size_px: int
    perinuclear_margin_px: int
    margin_metric: str
    min_unexcluded_fraction: float
    bright_rule: str
    bright_k: float
    bright_mad_floor: float
    mad_scale: float
    tile_median_k: float
    tile_dispersion_k: float
    rejection_passes: int
    min_tiles: int
    min_quadrants: int
    quadrant_rule: str

    @model_validator(mode="after")
    def recorded_protocol_constants(self):
        if self.model_dump() != background_candidate.CONSTANTS:
            raise ValueError("automatic_background_constants_mismatch")
        return self


AutomaticBackgroundFailure = Literal["automatic_background_insufficient_tiles",
                                     "automatic_background_insufficient_coverage"]


class AutomaticBackgroundProvenance(_AutomaticRecord):
    status: Literal["established", "not_established"]
    background_source: Literal["automatic_candidate"] = "automatic_candidate"
    confirmed: Literal[False] = False
    algorithm: Literal["cytellect-automatic-background"]
    algorithm_version: Literal["1.0.0"]
    constants: AutomaticBackgroundConstants
    exclusion_mask_sha256: Digest64
    additional_exclusion: bool
    bright_threshold: FiniteFloat | None
    # What takes the place of one storage unit (bright_mad_floor) where the values are fractions; absent for whole numbers.
    value_step: Annotated[FiniteFloat, Field(gt=0)] | None = Field(default=None, exclude_if=_absent)
    excluded_pixel_count: Count
    eligible_tile_count: Count
    median_rejected_tile_count: Count
    dispersion_rejected_tile_count: Count
    retained_tile_count: Count
    quadrants: tuple[Annotated[int, Field(ge=0, le=3)], ...]
    retained_tile_median_min: FiniteFloat | None
    retained_tile_median_max: FiniteFloat | None
    background_mask_sha256: Digest64 | None
    background_pixel_count: Annotated[int, Field(gt=0)] | None
    background_median: FiniteFloat | None
    reason: AutomaticBackgroundFailure | None

    @model_validator(mode="after")
    def consistent_outcome(self):
        established = self.status == "established"
        values = (self.background_mask_sha256, self.background_pixel_count, self.background_median)
        if (established != (self.reason is None)
                or any((value is not None) != established for value in values)
                or list(self.quadrants) != sorted(set(self.quadrants))
                or (established and (self.retained_tile_count < self.constants.min_tiles
                                     or len(self.quadrants) < self.constants.min_quadrants))):
            raise ValueError("automatic_background_provenance_inconsistent")
        return self


class ChannelProvenanceV4(ChannelProvenanceV2):
    background: AutomaticBackgroundProvenance  # type: ignore[assignment]


class RegionMeasurementRowV4(RegionMeasurementRowV3):
    mean_corrected: FiniteFloat | None  # type: ignore[assignment]
    median_corrected: FiniteFloat | None  # type: ignore[assignment]
    integrated_corrected: FiniteFloat | None  # type: ignore[assignment]
    correction_missing_reason: AutomaticBackgroundFailure | Literal["no_pixel_with_a_number"] | None  # type: ignore[assignment]

    @model_validator(mode="after")
    def consistent_correction(self):
        corrected = (self.mean_corrected, self.median_corrected, self.integrated_corrected)
        if any((value is None) != (self.correction_missing_reason is not None) for value in corrected):
            raise ValueError("region_corrected_intensity_inconsistent")
        return self


class RegionMeasurementTableV4(RegionMeasurementTableV3):
    measurement: AutomaticBackgroundPolicy  # type: ignore[assignment]
    protocol_version: Literal["4.0.0"] = "4.0.0"  # type: ignore[assignment]
    channel_provenance: Annotated[tuple[ChannelProvenanceV4, ...], Field(min_length=1)]  # type: ignore[assignment]
    rows: tuple[RegionMeasurementRowV4, ...]  # type: ignore[assignment]

    @model_validator(mode="after")
    def corrections_follow_channel_background(self):
        backgrounds = {item.channel.channel_id: item.background for item in self.channel_provenance}
        for row in self.rows:
            background = backgrounds[row.channel_id]
            reason = NO_NUMBERS if row.mean is None else background.reason
            if background.background_median is None or row.mean is None:
                if row.mean_corrected is not None or row.correction_missing_reason != reason:
                    raise ValueError("region_corrected_intensity_inconsistent")
                continue
            b, measured = background.background_median, row.area_px - (row.missing_pixels or 0)
            assert row.mean_corrected is not None and row.integrated_corrected is not None
            assert row.median_corrected is not None and row.median is not None and row.integrated is not None
            scale = max(1.0, abs(row.integrated), measured * abs(b))
            size = 1e-9 * max(1.0, abs(row.mean), abs(b))
            if (not math.isclose(row.mean_corrected, row.mean - b, rel_tol=1e-9, abs_tol=size)
                    or not math.isclose(row.median_corrected, row.median - b, rel_tol=1e-9, abs_tol=size)
                    or not math.isclose(row.integrated_corrected, row.integrated - measured * b,
                                        rel_tol=0, abs_tol=1e-9 * scale)):
                raise ValueError("region_corrected_intensity_inconsistent")
        return self


_SpecUnion = RegionMeasurementSpec | RegionMeasurementSpecV2 | RegionMeasurementSpecV3 | RegionMeasurementSpecV4
_TableUnion = RegionMeasurementTable | RegionMeasurementTableV2 | RegionMeasurementTableV3 | RegionMeasurementTableV4
RegionMeasurementSpecType = Annotated[_SpecUnion, Field(discriminator="protocol_version")]
RegionMeasurementTableType = Annotated[_TableUnion, Field(discriminator="protocol_version")]
_SPEC: TypeAdapter[_SpecUnion] = TypeAdapter(RegionMeasurementSpecType)
_TABLE: TypeAdapter[_TableUnion] = TypeAdapter(RegionMeasurementTableType)


def validate_area_backgrounds(measurement: MeasurementPolicy | None, backgrounds: Mapping) -> None:
    """Versioned policies never accept ROI backgrounds; None keeps confirmed protocol 1.0.0."""
    if measurement is None:
        return
    measurement = MEASUREMENT_POLICY.validate_python(measurement)
    if not isinstance(backgrounds, Mapping) or backgrounds:
        # A confirmed ROI and an automatic candidate are never mixed in one request.
        raise ValueError("region_automatic_background_roi_conflict" if measurement.mode == "automatic_background"
                         else "region_area_only_backgrounds_forbidden")


def require_region_metric(measurement: MeasurementPolicy | None, metric: str) -> None:
    # Nuclear shape (nuclear-features/1.0.0) reads labels only. The nuclear pixel CV and positive-area fraction did
    # not pass the public check and are not statistics metrics (docs/public-nuclear-signal-validation.md).
    shape, signal = ("solidity", "axis_ratio", "eccentricity", "circularity"), ("cv_corrected", "positive_area_fraction")
    if metric in signal:
        raise ValueError("region_metric_not_measured")
    if measurement is None:
        return
    measurement = MEASUREMENT_POLICY.validate_python(measurement)
    allowed = {
        "area_only": ("area_px", "area_um2", *shape),
        "raw_intensity": ("area_px", "area_um2", "mean", "median", "integrated", *shape),
        "automatic_background": ("area_px", "area_um2", "mean", "median", "integrated",
                                 "mean_corrected", "median_corrected", "integrated_corrected", *shape),
    }[measurement.mode]
    if metric not in allowed:
        raise ValueError("region_metric_not_measured")


def region_table_from_json(value: str | bytes) -> RegionMeasurementTableType:
    return _TABLE.validate_json(value, strict=True)


def measure_regions_area(channels: dict[str, np.ndarray], labels: np.ndarray,
                         specification: RegionMeasurementSpecV2, unchanged: Unchanged | None = None) -> RegionMeasurementTableV2:
    specification = RegionMeasurementSpecV2.model_validate(specification)
    head = _head(channels, labels, specification, {}, unchanged)
    rows = tuple(_with_saved(RegionMeasurementRowV2, _area_rows(labels, specification, unchanged), specification, unchanged))
    return RegionMeasurementTableV2(**head, measurement=specification.measurement,
                                    status="measured" if rows else "no_regions", rows=rows)


def _head(channels: dict[str, np.ndarray], labels: np.ndarray, specification: RegionMeasurementSpecV2,
          limits: Mapping[str, Limit], unchanged: Unchanged | None) -> dict[str, Any]:
    """What a table says besides its rows, after the checks that all protocols share."""
    validate_label_array(labels)
    if set(channels) != {channel.channel_id for channel in specification.channels}:
        raise ValueError("region_channel_or_background_mapping_mismatch")
    for channel in specification.channels:
        image = channels[channel.channel_id]
        if not is_plane(image) or image.shape != labels.shape:
            raise ValueError("region_source_shape_or_dtype_invalid")
        check_acquisition_limit(image, channel.acquisition_saturation_value)
    provenance = tuple(ChannelProvenanceV2(
        channel=channel, **plane_record(channels[channel.channel_id], None if unchanged is None else unchanged.planes[channel.channel_id]),
        saturation=limits[channel.channel_id].record if channel.channel_id in limits else None,
        background=AreaBackgroundProvenance(),
    ) for channel in specification.channels)
    return {"field_id": specification.field_id, "analysis_revision_id": specification.analysis_revision_id,
            "region_set": specification.region_set, "shape_yx": tuple(labels.shape), "mask_sha256": _array_hash(labels, "<u4"),
            "calibration": specification.calibration, "channel_provenance": provenance}


# The rows of a protocol are made one by one from those of the protocol before it: a field can have a million of them, and
# only the rows of the table that was asked for are kept.
def _area_rows(labels: np.ndarray, specification: RegionMeasurementSpecV2,
               unchanged: Unchanged | None) -> Iterator[RegionMeasurementRowV2]:
    """Of every region, or of those that the ``unchanged`` table does not have as they are."""
    border_ids = set(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1])).tolist())
    areas = label_areas(labels) if unchanged is None else {
        touched: int(np.count_nonzero(labels[box] == touched)) for touched, box in unchanged.boxes.items()}
    for object_id, area_px in areas.items():
        calibration = specification.calibration
        area_um2 = (area_px * (calibration.pixel_size_x_um * calibration.pixel_size_y_um)
                    if calibration is not None else None)
        if area_um2 is not None and (not math.isfinite(area_um2) or area_um2 <= 0):
            raise ValueError("calibrated_region_area_unrepresentable")
        for channel in specification.channels:
            yield RegionMeasurementRowV2(
                field_id=specification.field_id, analysis_revision_id=specification.analysis_revision_id,
                region_set_id=specification.region_set.region_set_id,
                mask_revision_id=specification.region_set.mask_revision_id,
                region_id=object_id, channel_id=channel.channel_id,
                area_px=area_px, area_um2=area_um2,
                area_missing_reason="calibration_unknown" if calibration is None else None,
                mean=None, median=None, integrated=None, mean_corrected=None, median_corrected=None,
                integrated_corrected=None, intensity_missing_reason="not_requested",
                storage_limit_fraction=None, storage_limit_missing_reason="not_requested",
                acquisition_saturation_fraction=None, acquisition_saturation_missing_reason="not_requested",
                touches_border=object_id in border_ids,
            )


def _with_saved[Row: RegionMeasurementRowV2](kind: type[Row], measured: Iterator[Row], specification: RegionMeasurementSpecV2,
                                             unchanged: Unchanged | None, **changes: Any) -> Iterator[Row]:
    """The measured rows and those of the saved table, in the order of a measurement of all regions."""
    if unchanged is None:
        return measured
    saved = (kind(**{**row, **changes}) for row in unchanged.rows(specification))
    return merge(saved, measured, key=lambda row: row.region_id)


def _raw_rows(channels: dict[str, np.ndarray], labels: np.ndarray, specification: RegionMeasurementSpecV2,
              limits: Mapping[str, Limit], unchanged: Unchanged | None) -> Iterator[RegionMeasurementRowV3]:
    """Each region is read inside its bounding box: the same pixels in the same order, so the same values."""
    boxes = region_boxes(labels) if unchanged is None else unchanged.boxes
    entered = {channel.channel_id: channel.acquisition_saturation_value for channel in specification.channels}
    for number, row in enumerate(_area_rows(labels, specification, unchanged)):
        box, plane, limit = boxes[row.region_id], channels[row.channel_id], entered[row.channel_id]
        mask = labels[box] == row.region_id
        pixels = np.asarray(plane[box])[mask]
        saturated = limits[row.channel_id].share(pixels, box, mask)
        missing = row.area_px - len(numbers(pixels))
        values = region_values(plane[box], mask, 0)
        yield RegionMeasurementRowV3(**{**row.model_dump(),
            **{key: values[key] for key in ("mean", "median", "integrated")}, "missing_pixels": missing or None,
            "intensity_missing_reason": NO_NUMBERS if missing == row.area_px else None,
            "storage_limit_fraction": saturated,
            "storage_limit_missing_reason": LIMIT_UNKNOWN if saturated is None else None,
            "acquisition_saturation_fraction": None if limit is None else limit_fraction(pixels, limit),
            "acquisition_saturation_missing_reason": "acquisition_limit_unknown" if limit is None else None})
        if number % ROWS_AT_ONCE == 0:
            let_go(labels, *channels.values(), *(limit.added for limit in limits.values() if limit.added is not None))


def measure_regions_versioned(channels: dict[str, np.ndarray], labels: np.ndarray,
                              background_masks: dict[str, np.ndarray],
                              specification: RegionMeasurementSpecType, *,
                              background_exclusion: np.ndarray | None = None,
                              limits: Mapping[str, Limit] | None = None,
                              unchanged: Unchanged | None = None) -> RegionMeasurementTableType:
    """``background_exclusion`` adds nonzero pixels (e.g. source nuclei) to what is left out of a background that is looked
    for here (``finds_background``); the other policies refuse it. ``limits`` tells the saturated pixels
    (saturation.py); without it the values of the planes alone decide. ``unchanged`` is a saved table, from which the regions that were
    not touched are taken (region_corrections.py); the result is the same."""
    specification = _SPEC.validate_python(specification, strict=True)
    if background_exclusion is not None and (not finds_background(getattr(specification, "measurement", None))
            or not isinstance(background_exclusion, np.ndarray) or background_exclusion.shape != labels.shape):
        raise ValueError("region_background_exclusion_invalid")
    if isinstance(specification, RegionMeasurementSpecV4):
        return _measure_automatic_background(channels, labels, background_masks, specification, background_exclusion,
                                             limits or limits_of_planes(channels, specification), unchanged)
    if isinstance(specification, RegionMeasurementSpecV3):
        validate_area_backgrounds(specification.measurement, background_masks)
        limits = limits or limits_of_planes(channels, specification)
        head = _head(channels, labels, specification, limits, unchanged)
        found = _background_levels(channels, labels, background_exclusion) if finds_background(specification.measurement) else {}
        rows = tuple(_with_saved(RegionMeasurementRowV3, _raw_rows(channels, labels, specification, limits, unchanged),
                                 specification, unchanged))
        size = ring_size(labels, specification.calibration) if has_rings(specification.measurement, specification.region_set.region_set_id) else None
        if size is not None:
            # Of all nuclei, also where the others are taken from a saved table: a corrected outline takes from the rings beside it.
            rings = measure_rings(channels, labels, region_boxes(labels), size)
            rows = tuple(row.model_copy(update={"ring_px": rings[row.region_id].pixels[row.channel_id], "ring_mean": rings[row.region_id].mean[row.channel_id]}) for row in rows)
        provenance = tuple(ChannelProvenanceV3(**{**p.model_dump(), "background": found.get(p.channel.channel_id, RawBackgroundProvenance())})
                           for p in head["channel_provenance"])
        return RegionMeasurementTableV3(**{**head, "channel_provenance": provenance}, measurement=specification.measurement, ring=size,
                                        status="measured" if rows else "no_regions", rows=rows)
    if isinstance(specification, RegionMeasurementSpecV2):
        validate_area_backgrounds(specification.measurement, background_masks)
        return measure_regions_area(channels, labels, specification, unchanged)
    return measure_regions(channels, labels, background_masks, specification, limits, unchanged)


_UNCORRECTED = {"mean_corrected": None, "median_corrected": None, "integrated_corrected": None,
                "correction_missing_reason": "background_not_established"}


def _background_levels(channels: dict[str, np.ndarray], labels: np.ndarray,
                       background_exclusion: np.ndarray | None) -> dict[str, BackgroundLevelProvenance]:
    regions = background_candidate.Occupied((labels,) if background_exclusion is None else (labels, background_exclusion))
    sha256 = background_candidate.occupied_sha256(regions)
    return {cid: BackgroundLevelProvenance(
        status="not_established" if found.level is None else "established", constants=BackgroundLevelConstants.model_validate(background_level.CONSTANTS),
        exclusion_mask_sha256=sha256, additional_exclusion=background_exclusion is not None, block_count=found.of,
        blocks_used=found.blocks, uniform_block_count=found.uniform, level=found.level, reason=found.reason,
    ) for cid, found in background_level.background_levels(channels, regions).items()}


def _measure_automatic_background(channels: dict[str, np.ndarray], labels: np.ndarray,
                                  background_masks: Mapping, specification: RegionMeasurementSpecV4,
                                  background_exclusion: np.ndarray | None,
                                  limits: Mapping[str, Limit], unchanged: Unchanged | None) -> RegionMeasurementTableV4:
    """Raw protocol 3.0.0 values plus corrections from an automatic background candidate.

    ``b = median(I[B])`` and the corrections (``corrected_values``) are of
    original pixels: corrected mean ``mean(I[R]) - b`` and corrected integral
    ``sum(I[R]) - |R| b``, signed and unclipped. A channel without a candidate keeps
    its raw values and leaves every corrected value missing with the reason.
    """
    validate_area_backgrounds(specification.measurement, background_masks)
    head = _head(channels, labels, specification, limits, unchanged)
    exclusion: background_candidate.Regions = background_candidate.Occupied((labels,) if background_exclusion is None else (labels, background_exclusion))
    bands = background_candidate.bands_of(labels.shape)
    near = None
    if len(bands) == 1:  # one array for all channels; of a larger field every channel reads its bands
        exclusion = exclusion[bands[0]]
    excluded: dict[str, Any] = {"exclusion_mask_sha256": background_candidate.occupied_sha256(exclusion),
                "additional_exclusion": background_exclusion is not None}
    saved = {} if unchanged is None else {cid: plane["background"] for cid, plane in unchanged.planes.items()}
    backgrounds: dict[str, AutomaticBackgroundProvenance] = {}
    for channel in specification.channels:
        if (known := saved.get(channel.channel_id)) and all(known[name] == value for name, value in excluded.items()):
            # The same pixels are left of the same plane: the background is the same.
            backgrounds[channel.channel_id] = AutomaticBackgroundProvenance(**{**known, "quadrants": tuple(known["quadrants"])})
            continue
        if near is None and isinstance(exclusion, np.ndarray) and fast("measurement"):
            near = background_candidate.perinuclear(exclusion)
        search, record = background_candidate.search_background(channels[channel.channel_id], exclusion, near=near)
        mask_sha256 = count = median = None
        if search.selected is not None:
            mask_sha256, count = search.identity()
            if not count:
                raise ValueError("automatic_background_provenance_inconsistent")
            median = search.median()
        backgrounds[channel.channel_id] = AutomaticBackgroundProvenance(
            **{**record, "quadrants": tuple(record["quadrants"])}, status="not_established" if median is None else "established",
            **excluded, background_mask_sha256=mask_sha256,
            background_pixel_count=count,
            background_median=median,
        )
    rows = []
    for row in _with_saved(RegionMeasurementRowV3, _raw_rows(channels, labels, specification, limits, unchanged), specification,
                           unchanged, **_UNCORRECTED):
        background = backgrounds[row.channel_id]
        corrected = corrected_values(row.mean, row.median, row.integrated, row.area_px - (row.missing_pixels or 0),
                                     background.background_median, channels[row.channel_id].dtype)
        rows.append(RegionMeasurementRowV4(**{**row.model_dump(), **corrected, "correction_missing_reason":
                                              NO_NUMBERS if row.mean is None else background.reason}))
    provenance = tuple(ChannelProvenanceV4(**{**item.model_dump(), "background": backgrounds[item.channel.channel_id]})
                       for item in head["channel_provenance"])
    return RegionMeasurementTableV4(**{**head, "channel_provenance": provenance}, measurement=specification.measurement,
                                    status="measured" if rows else "no_regions", rows=tuple(rows))
