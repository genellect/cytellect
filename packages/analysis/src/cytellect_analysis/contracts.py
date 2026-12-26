"""Versioned, validated scientific inputs shared by API and workers."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from .plan_adoption import PlanResolution

Point = tuple[FiniteFloat, FiniteFloat]
NonNegative = Annotated[FiniteFloat, Field(ge=0)]

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

class FieldMetadata(StrictModel):
    condition: str = Field(min_length=1, max_length=80)
    experimental_unit: str = Field(min_length=1, max_length=80)
    sample: str = Field(min_length=1, max_length=80)
    acquisition_date: str = Field(min_length=1, max_length=40)
    pair: str | None = Field(default=None, max_length=80)
    repeat_length: NonNegative | None = None
    pixel_size_um: Annotated[FiniteFloat, Field(gt=0)] | None = None

class Background(StrictModel):
    polygon: list[Point] = Field(min_length=3, max_length=1000)
    confirmed: bool = False

class LegacyParameters(StrictModel):
    version: Literal["1.0.0"] = "1.0.0"
    target_long_dimension_px: int = Field(default=320, ge=32, le=4096)
    nucleus_area_min_scaled_px: int = Field(default=300, ge=1, le=1000000)
    nucleus_area_max_scaled_px: int = Field(default=6000, ge=1, le=1000000)
    dapi_snr_min: NonNegative = 2.0
    saturation_fraction_max: Annotated[FiniteFloat, Field(ge=0, le=1)] = 0.25
    apply_quality_exclusions: bool = True
    gfp_mode: Literal["otsu-qc-batch", "recipe"] = "otsu-qc-batch"

    @model_validator(mode="after")
    def valid(self):
        if self.nucleus_area_max_scaled_px < self.nucleus_area_min_scaled_px:
            raise ValueError("legacy_area_range_invalid")
        return self


class Recipe(StrictModel):
    id: Literal["ncl-native-2d", "ncl-legacy-rgb", "gfp-nuclear-2d"] = "ncl-native-2d"
    version: Literal["1.0.0"] = "1.0.0"
    probability: Annotated[FiniteFloat, Field(gt=0, lt=1)] = 0.5
    nms: Annotated[FiniteFloat, Field(gt=0, lt=1)] = 0.3
    percentile_low: Annotated[FiniteFloat, Field(ge=0, lt=100)] = 1
    percentile_high: Annotated[FiniteFloat, Field(gt=0, le=100)] = 99.8
    nucleolar_method: Literal["ncl-otsu", "dapi-low"] = "ncl-otsu"
    smoothing_sigma_px: Annotated[FiniteFloat, Field(ge=0, le=10)] = 0
    minimum_area_px: int = Field(default=1, ge=1, le=100000)
    split_touching: bool = False
    dapi_low_percentile: Annotated[FiniteFloat, Field(gt=0, lt=50)] = 10
    gfp_gate: Literal["none", "manual", "otsu-batch", "negative-control"] = "none"
    gfp_threshold: FiniteFloat | None = None
    gfp_negative_control_fields: list[str] = Field(default_factory=list, max_length=100)
    gfp_negative_control_confirmed: bool = False
    gfp_maximum: FiniteFloat | None = None
    native_signal_qc_minimum_ratio: NonNegative | None = None
    seed: int = Field(default=0, ge=0)
    legacy: LegacyParameters = Field(default_factory=LegacyParameters)

    @model_validator(mode="after")
    def valid(self):
        if self.percentile_low >= self.percentile_high:
            raise ValueError("Invalid normalization interval")
        if self.gfp_gate in ("manual", "negative-control") and self.gfp_threshold is None:
            raise ValueError("Manual GFP gate requires a threshold")
        if self.gfp_gate == "negative-control" and (not self.gfp_negative_control_fields or not self.gfp_negative_control_confirmed):
            raise ValueError("Negative-control gate requires explicitly confirmed control fields")
        if len(self.gfp_negative_control_fields) != len(set(self.gfp_negative_control_fields)):
            raise ValueError("Duplicate negative-control field IDs")
        if self.gfp_maximum is not None and self.gfp_threshold is not None and self.gfp_maximum < self.gfp_threshold:
            raise ValueError("GFP maximum is below threshold")
        if self.id == "ncl-legacy-rgb" and self.native_signal_qc_minimum_ratio is not None:
            raise ValueError("native_signal_qc_unavailable_in_legacy")
        return self

class Exclusion(StrictModel):
    field_id: str
    nucleus_id: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=1, max_length=200)

class AnalysisRequest(StrictModel):
    field_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    reuse_revision: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")] | None = None
    recipe: Recipe = Field(default_factory=Recipe)
    backgrounds: dict[str, Background] = Field(default_factory=dict)
    exclusions: list[Exclusion] = Field(default_factory=list, max_length=10000)
    plan_resolution: PlanResolution | None = None

class MaskEdit(StrictModel):
    field_id: str
    layer: Literal["nuclei", "nucleoli", "manual"]
    operation: Literal["add", "replace", "delete", "merge", "split"]
    ids: list[int] = Field(default_factory=list, max_length=1000)
    polygon: list[Point] = Field(default_factory=list, max_length=10000)
    parent_id: int | None = Field(default=None, ge=1)

class FigureStyle(StrictModel):
    """Presentation-only extension; omitted style retains historical rendering."""
    version: Literal["1.0.0"]
    series_colors: dict[Annotated[str, Field(min_length=1, max_length=200)], Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]] = Field(default_factory=dict, max_length=100)
    show_legend: bool = True


class FigureAxes(StrictModel):
    """Versioned display scales and scatter X bounds; never transform source values."""
    version: Literal["1.0.0"]
    x_scale: Literal["linear", "log10", "log2"] = "linear"
    y_scale: Literal["linear", "log10", "log2"] = "linear"
    x_min: Annotated[FiniteFloat, Field(ge=-1e15, le=1e15)] | None = None
    x_max: Annotated[FiniteFloat, Field(ge=-1e15, le=1e15)] | None = None
    x_tick_step: Annotated[FiniteFloat, Field(gt=0, le=1e15)] | None = None


class PlotSpec(StrictModel):
    style: FigureStyle | None = Field(default=None, exclude_if=lambda value: value is None)
    axes: FigureAxes | None = Field(default=None, exclude_if=lambda value: value is None)
    preset: Literal["custom", "nature-single", "nature-double"] = "nature-single"
    kind: Literal["distribution", "scatter", "paired"] = "distribution"
    language: Literal["en", "ja"] = "en"
    # 30 mm: a two-group panel at its printed size (publication figures FS-04).
    width_inches: Annotated[FiniteFloat, Field(ge=30 / 25.4, le=16)] = 7
    height_inches: Annotated[FiniteFloat, Field(ge=1, le=16)] = 3.0
    font_size: Annotated[FiniteFloat, Field(ge=5, le=24)] = 7
    x_label: str = Field(default="", max_length=120)
    y_label: str = Field(default="", max_length=120)
    group_order: list[str] = Field(default_factory=list, max_length=30)
    y_min: Annotated[FiniteFloat, Field(ge=-1e15, le=1e15)] | None = Field(default=None, exclude_if=lambda value: value is None)
    y_max: Annotated[FiniteFloat, Field(ge=-1e15, le=1e15)] | None = Field(default=None, exclude_if=lambda value: value is None)
    y_tick_step: Annotated[FiniteFloat, Field(gt=0, le=1e15)] | None = Field(default=None, exclude_if=lambda value: value is None)
    point_size: Annotated[FiniteFloat, Field(gt=0, le=400)] | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def valid_axis_controls(self):
        if self.axes:
            a = self.axes
            if self.kind != "scatter" and (a.x_scale != "linear" or any(v is not None for v in (a.x_min, a.x_max, a.x_tick_step))):
                raise ValueError("figure_numeric_x_requires_scatter")
            if a.x_min is not None and a.x_max is not None:
                if a.x_min >= a.x_max:
                    raise ValueError("figure_x_range_invalid")
                if a.x_tick_step is not None and (a.x_max - a.x_min) / a.x_tick_step > 99:
                    raise ValueError("figure_tick_count_exceeded")
            for scale, bounds in ((a.x_scale, (a.x_min, a.x_max)), (a.y_scale, (self.y_min, self.y_max))):
                if scale != "linear" and any(value is not None and value <= 0 for value in bounds):
                    raise ValueError("figure_log_requires_positive_values")
        if self.y_min is not None and self.y_max is not None:
            if self.y_min >= self.y_max:
                raise ValueError("figure_y_range_invalid")
            if self.y_tick_step is not None and (self.y_max - self.y_min) / self.y_tick_step > 99:
                raise ValueError("figure_tick_count_exceeded")
        return self

class StatisticsRequest(StrictModel):
    metric: Literal[
        "ncl_nucleus_mean", "ncl_nucleus_median", "ncl_nucleus_integrated",
        "ncl_nucleus_mean_corrected", "ncl_nucleus_median_corrected", "ncl_nucleus_integrated_corrected",
        "ncl_nucleoli_mean", "ncl_nucleoli_median", "ncl_nucleoli_integrated",
        "ncl_nucleoli_mean_corrected", "ncl_nucleoli_median_corrected", "ncl_nucleoli_integrated_corrected",
        "ncl_nucleoplasm_mean", "ncl_nucleoplasm_median", "ncl_nucleoplasm_integrated",
        "ncl_nucleoplasm_mean_corrected", "ncl_nucleoplasm_median_corrected", "ncl_nucleoplasm_integrated_corrected",
        "gfp_mean", "gfp_median", "gfp_integrated",
        "gfp_mean_corrected", "gfp_median_corrected", "gfp_integrated_corrected",
        "nucleus_area_px", "nucleus_area_um2", "nucleolar_area_px", "nucleolar_area_um2",
        "nucleoplasm_area_px", "nucleoplasm_area_um2",
        "nucleolar_count", "nucleolar_area_fraction", "ncl_nucleoplasm_over_nucleoli",
        "ncl_log2_nucleoplasm_over_nucleoli", "ncl_legacy_release", "value",
    ] = "ncl_log2_nucleoplasm_over_nucleoli"
    mode: Literal["experimental-unit", "exploratory"] = "experimental-unit"
    baseline: str = Field(min_length=1, max_length=80)
    comparisons: list[tuple[str, str]] = Field(min_length=1, max_length=100)
    paired: bool = False
    independent_units_confirmed: bool = False
    # How the runs were prepared, as the researcher chose it (genellect/cytellect#337). Only "separate" is tested; the
    # other answers describe the groups. Absent from requests saved before it, which state the confirmation above.
    runs: Literal["separate", "shared", "unknown", "not_stated"] | None = Field(default=None, exclude_if=lambda value: value is None)
    plot: PlotSpec = Field(default_factory=PlotSpec)
    comparison_family: Literal["baseline", "repeat", "all"] = "all"
    gfp_transform: Literal["positive-log2", "legacy-log2p1"] = "positive-log2"
    sensitivity_gfp_thresholds: list[FiniteFloat] = Field(default_factory=list, max_length=10)
    sensitivity_complete_dates: bool = False
    sensitivity_legacy_high_regions: list[Literal[5, 10, 20]] = Field(default_factory=list, max_length=3)
    sensitivity_region_revision_ids: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")]] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def unique_region_sensitivities(self):
        if len(self.sensitivity_region_revision_ids) != len(set(self.sensitivity_region_revision_ids)):
            raise ValueError("duplicate_region_sensitivity_revisions")
        return self

class CompartmentMissingConfirmation(StrictModel):
    """The researcher's confirmation of the unresolved-nucleoli list (policy 1.0.0, requirements Q-05):
    per field, the number of nuclei kept as missing by reason, exactly as the revision records them."""
    policy: Literal["unresolved-as-missing/1.0.0"]
    confirmed: dict[str, dict[str, Annotated[int, Field(strict=True, ge=1)]]] = Field(max_length=100)


class ReviewInput(StrictModel):
    accept_invalidated_fields: list[str] = Field(default_factory=list, max_length=100)
    compartment_missing: CompartmentMissingConfirmation | None = None

class ResegmentInput(StrictModel):
    recipe: Recipe | None = None
    field_ids: list[str] = Field(min_length=1, max_length=100)
    backgrounds: dict[str, Background] | None = None
    exclusions: list[Exclusion] | None = Field(default=None, max_length=10000)
    plan_resolution: PlanResolution | None = None



def required_channel_roles(recipe: Recipe) -> set[str]:
    """Actual acquired channels, never zero-filled substitutes."""
    if recipe.id == "ncl-legacy-rgb":
        return {"dapi", "ncl", "gfp"}
    if recipe.id == "gfp-nuclear-2d":
        return {"dapi", "gfp"}
    return {"dapi", "ncl"} | ({"gfp"} if recipe.gfp_gate != "none" or recipe.gfp_maximum is not None else set())
