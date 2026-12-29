"""New opt-in contracts; historical generic comparison v1 remains unchanged."""
from typing import Annotated, Any, Literal

from pydantic import (
    Discriminator,
    Field,
    FiniteFloat,
    StrictBool,
    Tag,
    TypeAdapter,
    field_validator,
    model_serializer,
    model_validator,
)

from .brightness import BrightnessDecision
from .contracts import PlotSpec
from .descriptive_contracts import (
    CompartmentMissingSummary,
    OtherStain,
    RegionSelection,
    _omit_default,
    comparison_3_only,
    positive_nuclei_of,
)
from .experiment_strata import StratumRecord
from .group_comparison_contracts import ComparisonEstimates, ComparisonSelection
from .positive_nuclei_contracts import PositiveDecision, PositiveDecisionAlike
from .region_comparison_contracts import (
    AcquisitionRecords,
    AcquisitionReview,
    ComparisonFamily,
    Condition,
    RecordedDesign,
    RegionComparisonRequest,
    RegionComparisonResult,
    Text,
    recorded_request,
)
from .regions import RegionModel
from .stain_place_contracts import PlaceDecision


class FigurePresentation(RegionModel):
    """Presentation of a publication figure (common-statistics figure 2.0.0). Never changes a value.

    An omitted field is chosen from the saved result (docs/drafts/publication-figures/plan.md §4.3).
    """
    version: Literal["1.0.0"]
    # The observation layer under the runs: every point, a density outline or a box behind the points.
    observations: Literal["points", "violin", "box", "none"] | None = None
    color_by: Literal["run", "group"] | None = None
    # Effect and P value as numbers, P value as asterisks, or no annotation (the legend keeps it).
    annotation: Literal["value", "stars", "none"] = "value"
    size: Literal["panel", "single-column", "double-column", "custom"] = "panel"
    # Representative images beside the quantification (panel a), one field per condition.
    composition: Literal["quantification", "images-quantification"] = "quantification"
    # The researcher's field for a condition; an omitted condition uses the rule (closest to the mean of runs).
    image_fields: dict[Annotated[str, Field(min_length=1, max_length=200)],
                       Annotated[str, Field(min_length=1, max_length=100)]] = Field(default_factory=dict, max_length=30)
    outlines: bool = True


def _omit_none(value):
    return value is None


class CommonComparisonPlot(PlotSpec):
    # Opt-in protocol expands this enum without changing the historical PlotSpec schema.
    # "superplot" and "unit-mean-bar" draw the experiment hierarchy (requirements F-01, F-02).
    kind: Literal["distribution", "paired", "histogram", "box", "violin", "superplot",
                  "unit-mean-bar"] = "distribution"  # type: ignore[assignment]
    histogram_bins: Annotated[int, Field(strict=True, ge=3, le=50)] = 10
    presentation: FigurePresentation | None = Field(default=None, exclude_if=_omit_none)


RecordedReview = Annotated[AcquisitionReview | AcquisitionRecords, Field(discriminator="basis")]


class RegionComparisonRequestV2(RegionComparisonRequest):
    # Pydantic overrides are intentional version discriminators, not substitutable v1 inputs.
    # 2.1.0 (genellect/cytellect#337) compares the files' acquisition records and says how the runs were prepared; it
    # attests nothing. 2.0.0 keeps the researcher's statements, as saved results and the recorded demo sent them.
    version: Literal["2.0.0", "2.1.0"]  # type: ignore[assignment]
    design: RecordedDesign  # type: ignore[assignment]
    acquisition_review: RecordedReview  # type: ignore[assignment]
    missingness_confirmed: Literal[True] | None = Field(default=None, exclude_if=_omit_none)  # type: ignore[assignment]
    # Additive, separately versioned observation source; region selections are unchanged.
    selection: ComparisonSelection  # type: ignore[assignment]
    # "none": a descriptive comparison (unit values, per-run differences) without any test,
    # p-value or interval, for designs whose run independence is not confirmed (requirements E-05).
    test: Literal["welch-t", "paired-t", "mann-whitney-u", "wilcoxon", "none"]
    omnibus: Literal["welch-anova", "kruskal-wallis"] | None = None
    plot: CommonComparisonPlot = Field(default_factory=CommonComparisonPlot)  # type: ignore[assignment]
    # Opt-in treatment − control estimates (comparison-estimates/1.0.0) for one declared
    # contrast [treatment, control]. Absent from historical requests and their saved bytes.
    estimates: Literal["comparison-estimates/1.0.0"] | None = Field(default=None, json_schema_extra=_omit_default)

    @model_serializer(mode="wrap")
    def omit_absent_estimates(self, handler):
        value = handler(self)
        if isinstance(value, dict) and self.estimates is None:
            value.pop("estimates", None)
        return value

    @model_validator(mode="after")
    def method_matches_design(self):
        if (self.version == "2.1.0") != (self.acquisition_review.basis == "file-records"):
            raise ValueError("explicit_confirmation_required")
        recorded_request(self, self.test != "none")
        comparison_3_only(self.selection)
        if self.estimates is not None and (len(self.conditions) != 2 or len(self.comparison_family.contrasts) != 1):
            raise ValueError("comparison_estimates_single_contrast_required")
        if self.test == "none":
            if self.omnibus is not None:
                raise ValueError("common_statistics_omnibus_design_mismatch")
            return self
        if (self.test in ("paired-t", "wilcoxon")) != (self.design.kind == "paired"):
            raise ValueError("common_statistics_test_design_mismatch")
        if self.omnibus is not None and (self.design.kind != "independent" or len(self.conditions) < 3):
            raise ValueError("common_statistics_omnibus_design_mismatch")
        if len(self.conditions) >= 3 and self.design.kind == "independent" and self.omnibus is None:
            raise ValueError("common_statistics_omnibus_required")
        if self.omnibus == "welch-anova" and self.test != "welch-t":
            raise ValueError("common_statistics_omnibus_contrast_mismatch")
        if self.omnibus == "kruskal-wallis" and self.test != "mann-whitney-u":
            raise ValueError("common_statistics_omnibus_contrast_mismatch")
        return self


class RegionComparisonResultV2(RegionComparisonResult):
    # Preserve the historical result schema; this explicit discriminator selects v2.
    region_comparison_version: Literal["2.0.0"] = "2.0.0"  # type: ignore[assignment]
    spec: RegionComparisonRequestV2
    omnibus: dict[str, Any] | None
    method_settings: dict[str, Any]
    estimates: ComparisonEstimates | None = Field(default=None, json_schema_extra=_omit_default)
    # Present only for a revision reviewed under the unresolved-nucleoli policy (Q-05).
    compartment_missing: CompartmentMissingSummary | None = Field(default=None, json_schema_extra=_omit_default)
    # Present only for a cohort of one declared stratum (experiment design 1.1.0).
    stratum: StratumRecord | None = Field(default=None, json_schema_extra=_omit_default)

    @model_serializer(mode="wrap")
    def omit_absent_estimates(self, handler):
        value = handler(self)
        if isinstance(value, dict) and self.stratum is None:
            value.pop("stratum", None)
        if isinstance(value, dict) and self.estimates is None:
            value.pop("estimates", None)
        if isinstance(value, dict) and self.compartment_missing is None:
            value.pop("compartment_missing", None)
        return value


class ComparedDesign(RegionModel):
    """How the units of a request 3.0.0 stand to each other, as the calculation found it in the saved experiment."""
    # "paired": the experiments (or animals) hold several of the groups; the figure joins their values.
    kind: Literal["independent", "paired"]
    units: Literal["run", "animal"]
    unit_definition: Text
    pairing_basis: Text | None = None
    # The units are the independent experiments or animals themselves.
    runs: Literal["separate"] = "separate"


ComparedTest = Literal["welch-t", "paired-t", "joined-welch-t", "mann-whitney-u", "wilcoxon", "none"]


class RegionComparisonRequestV3(RegionModel):
    """What is compared; how follows from the experiment (docs/drafts/researcher-flow/plan.md §4.2).

    Nothing is attested and no test is chosen: the groups and the independent experiments or animals come from the saved
    experiment, and the test from their shape (experiment_comparison.py). The fields after ``plot`` are filled in by the
    calculation and are what the result records; a request that holds them is calculated anew."""
    mode: Literal["region-experimental-unit"]
    version: Literal["3.0.0"]
    selection: ComparisonSelection
    # The groups in the order of the figure; a 96-well plate can have one for every well.
    conditions: Annotated[list[Condition], Field(min_length=1, max_length=100)]
    control: Condition | None = None
    # The differences a − b wanted as [a, b]; absent: every group against the control.
    contrasts: Annotated[list[Annotated[list[Condition], Field(min_length=2, max_length=2)]], Field(max_length=100)] | None = None
    unit: Literal["run", "animal"] = "run"
    # "automatic": t tests, each with the spread of the values that it compares; "rank": tests of ranks.
    method: Literal["automatic", "rank"] = "automatic"
    # The fewest experiments or animals a tested group has; 2 when the researcher asked for the p value from two.
    p_from: Literal[2, 3] = 3
    plot: CommonComparisonPlot = Field(default_factory=CommonComparisonPlot)
    design: ComparedDesign | None = None
    comparison_family: ComparisonFamily | None = None
    test: ComparedTest | None = None
    omnibus: Literal["brown-forsythe", "block-anova", "kruskal-wallis", "friedman"] | None = None
    aggregation: Literal["unit-mean-of-observations-v1"] = "unit-mean-of-observations-v1"

    @model_validator(mode="after")
    def known_groups(self):
        groups = set(self.conditions)
        if (judged := positive_nuclei_of(self.selection)) is not None and judged.negative_control in groups:
            raise ValueError("region_comparison_condition_scope_mismatch")  # it is no group of the comparison
        named = [*([self.control] if self.control is not None else []), *(group for pair in self.contrasts or [] for group in pair)]
        if (len(groups) != len(self.conditions) or not groups.issuperset(named)
                or any(a == b for a, b in self.contrasts or [])
                or len({frozenset(pair) for pair in self.contrasts or []}) != len(self.contrasts or [])):
            raise ValueError("region_comparison_condition_scope_mismatch")
        if any(not value.strip() or any(ord(char) < 32 for char in value) for value in self.conditions):
            raise ValueError("region_comparison_invalid_text")
        if self.plot.group_order and (set(self.plot.group_order) != groups or len(self.plot.group_order) != len(groups)):
            raise ValueError("group_order_must_match_groups")
        return self


class PValueState(RegionModel):
    """Whether the comparison has a p value, and if not why."""
    shown: bool
    reason: Literal["one_group", "one_unit", "units_needed", "none_chosen", "no_variation", "settings_differ", "storage_differs", "nuclear_stains_differ",
                    "threshold_types_differ", "pixel_sizes_differ"] | None = None
    # Two experiments per group would give a p value that is not shown now; the researcher can ask for it.
    from_two: bool = False


class ComparisonNote(RegionModel):
    """One line beside the figure. The screen writes the words; the facts are here.

    ``groups_not_tested``: the ``conditions`` have too few experiments or animals, whatever else withholds their p value.
    ``threshold_types_differ``: images that share the threshold of a gate hold different types of numbers, so that nothing is compared.
    ``storage_differs`` (the images hold other types of numbers, such as 8 and 16 bits, or fractions), ``nuclear_stains_differ`` (the brightness of the nuclei is that of
    different stains), ``settings_differ``, ``pixel_sizes_differ``: the ``conditions`` were taken in another way than
    the control, or than other groups, and no p value compares them with these (``acquisition.differences`` has the pairs).
    ``settings_differ_in_units`` (within the ``units``), ``settings_differ_in_part`` and ``pixel_sizes_differ_in_part``: only a
    part differs, and they are compared.
    ``not_recorded``: the files of the ``conditions`` do not say how they were taken, those of other groups do.
    ``units_not_compared``: these experiments hold no value of a group that they are compared with; n and the mean are without
    them (``compared`` of their unit is false).
    ``one_population``: the nuclei of the ``units`` (without them: of every experiment) do not divide into positive and
    negative ones, and ``limit_from`` says where their limit is from ("undivided": the researcher set it).
    ``control_without_nuclei``: the group that was named as the control without the first antibody (``conditions``) holds no nucleus
    with this stain, and says nothing. ``limit_unconfirmed``: the limits between positive and negative nuclei were found in one experiment alone, or in experiments
    whose brightness cannot be compared: dark nuclei can have been divided among themselves, and the histogram shows it. ``few_positive``: only this ``share`` of the nuclei of the ``units`` (without them: of all, which
    have one limit) is positive, or none (0); they lie in these ``images``, those with the most first. ``exported_pictures``: so many ``fields`` are pictures
    made for looking at, whose brightness may have been changed. ``exposure_differs``: the ``units`` were taken with another
    exposure than the others; what the brightness does about it is in ``BrightnessDecision``."""
    code: Literal["one_unit", "units_needed", "groups_not_tested", "no_variation", "units_not_compared", "units_without_value", "images_without_unit",
                  "one_population", "control_without_nuclei", "limit_unconfirmed", "few_positive", "threshold_types_differ", "storage_differs", "nuclear_stains_differ", "settings_differ", "settings_differ_in_units", "settings_differ_in_part",
                  "exported_pictures", "exposure_differs", "pixel_sizes_differ", "pixel_sizes_differ_in_part", "days_differ", "not_recorded", "without_pixel_size"]
    conditions: list[str] = Field(default_factory=list)
    units: list[str] = Field(default_factory=list)
    needed: int | None = None
    fields: int | None = None
    limit_from: Literal["control", "undivided"] | None = Field(default=None, exclude_if=_omit_none)
    share: FiniteFloat | None = Field(default=None, exclude_if=_omit_none)
    images: list[str] = Field(default_factory=list, exclude_if=lambda images: not images)


class ChangeSize(RegionModel):
    """The size of a difference as it is read: in ``percent`` of the second group, as how many ``times`` the second group (from
    twofold on), in percentage ``points`` of a proportion, or ``plain`` in the unit of the values, where the second group is near
    zero. ``low`` to ``high`` is its 95% interval, not adjusted for the number of comparisons: it leaves out "no change" exactly
    when P < 0.05 before the adjustment. None without a P value, and for tests of ranks."""
    kind: Literal["percent", "times", "points", "plain"]
    value: FiniteFloat
    low: FiniteFloat | None = None
    high: FiniteFloat | None = None


MeanMissing = Literal["values_on_different_scales"]


class ComparedChange(RegionModel):
    """What changes from group b to group a, whether or not it is tested, over the values that are compared: ``mean_a`` and
    ``mean_b`` are their plain means. The figure can show others: a group can have further experiments."""
    group_a: str
    group_b: str
    mean_a: FiniteFloat | None
    mean_b: FiniteFloat | None
    # Why a mean is absent: the images behind its values hold different types of numbers. ``change`` compares them by ratios all the same.
    mean_missing_reason: MeanMissing | None = Field(default=None, exclude_if=_omit_none)
    # None where the images of the two were taken differently: the values cannot be compared.
    change: ChangeSize | None
    # The third group that joins the two, where too few experiments hold both; else empty.
    through: list[str] = Field(default_factory=list)


class LeftOutUnit(RegionModel):
    """An experiment (or animal) of which the researcher left images out, and how many of its images are compared. It can hold
    several groups, so its group is not named. ``unit`` None: images of a group (``condition``) whose experiment is not known;
    without either, images of which nothing is known."""
    unit: str | None
    condition: str | None = Field(default=None, exclude_if=_omit_none)
    images: int
    kept: int


class NucleusDetector(RegionModel):
    """How StarDist outlined the nuclei; ``diameter_px``: the width of a nucleus in the copies that it saw, where they were sized."""
    model: str
    versions: list[str]
    stain: str
    diameter_px: int | None


class ComparisonRecord(RegionModel):
    """What the saved analysis knows about how the compared values came about, for the legend and Methods."""
    left_out: list[LeftOutUnit]
    # Whether these are all: only a set of results is made of every image of the workspace that was not left out. Not where images
    # of groups that are not in the figure were left out too. None in results that were saved before this was told.
    left_out_complete: bool | None = Field(default=None, exclude_if=_omit_none)
    # Images whose outlines were corrected by hand, among the ``images`` compared; None where the history of one is not known.
    corrected: int | None
    images: int
    detector: NucleusDetector | None


class WithoutOtherSettings(RegionModel):
    """What the wanted differences would be without the ``units`` whose groups were taken with other settings, or that were
    themselves taken in another way than most (``other_settings`` of a unit: drawn hollow). A difference that they leave no
    value for is absent."""
    units: list[str]
    changes: list[ComparedChange]


class RegionComparisonResultV3(RegionComparisonResultV2):
    region_comparison_version: Literal["3.0.0"] = "3.0.0"  # type: ignore[assignment]
    spec: RegionComparisonRequestV3  # type: ignore[assignment]
    # How the brightness was compared; None for a measure that reads no stain. The ledger of the observations keeps the
    # measured value (``measured``) beside the compared one (``value``).
    brightness: BrightnessDecision | None = None
    # The limits of the positive nuclei, when these follow from the brightness of all nuclei (positive-nuclei/1.0.0), and every
    # nucleus with its measured and its compared brightness and on which side of its limit it lies.
    positive: Annotated[PositiveDecision | PositiveDecisionAlike, Field(discriminator="version")] | None = None
    # Where the stain was measured, for a request that asks for it (stain-place/1.0.0).
    place: PlaceDecision | None = Field(default=None, exclude_if=_omit_none)
    nucleus_ledger: list[dict[str, Any]] = Field(default_factory=list, exclude_if=lambda rows: not rows)
    changes: list[ComparedChange]
    without_other_settings: WithoutOtherSettings | None = None
    record: ComparisonRecord | None = None
    p_value: PValueState
    # In the order in which they matter; the screen shows the first two.
    notes: list[ComparisonNote]


# The comparisons drawn, exported and drawn again by the common-statistics code.
COMMON_COMPARISONS = ("2.0.0", "3.0.0")
COMMON_COMPARISON_REQUESTS = ("2.0.0", "2.1.0", "3.0.0")


class AssociationPlot(PlotSpec):
    kind: Literal["scatter"] = "scatter"
    presentation: FigurePresentation | None = Field(default=None, exclude_if=_omit_none)


class RegionAssociationRequest(RegionModel):
    mode: Literal["region-association"]
    # 1.2.0: the files' records and the runs' preparation, as comparison request 2.1.0; with a filter or without one.
    version: Literal["1.0.0", "1.1.0", "1.2.0"]
    x_selection: RegionSelection
    y_selection: RegionSelection
    design: RecordedDesign
    conditions: Annotated[list[Condition], Field(min_length=1, max_length=30)]
    acquisition_review: RecordedReview
    missingness_confirmed: Literal[True] | None = Field(default=None, exclude_if=_omit_none)
    # "none": the scatter of the runs without a coefficient or a test, for runs not known to be independent.
    method: Literal["pearson", "spearman", "none"]
    scope: Literal["per-condition", "pooled"] = "per-condition"
    pooling_confirmed: StrictBool = False
    aggregation: Literal["field-median_sample-mean_unit-mean-v1"] = "field-median_sample-mean_unit-mean-v1"
    missingness_policy: Literal["require-matched-unexcluded-units-v1"] = "require-matched-unexcluded-units-v1"
    plot: AssociationPlot = Field(default_factory=AssociationPlot)

    @field_validator("missingness_confirmed", mode="before")
    @classmethod
    def genuine_confirmation(cls, value):
        if value is None:
            return None
        if type(value) is not bool or value is not True:
            raise ValueError("explicit_confirmation_required")
        return value

    @model_validator(mode="after")
    def explicit_association(self):
        if (self.version == "1.2.0") != (self.acquisition_review.basis == "file-records"):
            raise ValueError("explicit_confirmation_required")
        recorded_request(self, self.method != "none")
        for selection in (self.x_selection, self.y_selection):
            comparison_3_only(selection)
        if self.method == "none" and self.version != "1.2.0":
            raise ValueError("common_statistics_unknown_method")
        if self.version == "1.0.0" and (self.x_selection.gfp_gate is not None or self.y_selection.gfp_gate is not None):
            raise ValueError("gfp_gate_unsupported_request")
        if self.x_selection.gfp_gate != self.y_selection.gfp_gate:
            raise ValueError("common_statistics_matched_gfp_selection_required")
        if self.version == "1.0.0" and (self.x_selection.channel_gate is not None or self.y_selection.channel_gate is not None):
            raise ValueError("channel_gate_unsupported_request")
        if self.x_selection.channel_gate != self.y_selection.channel_gate:
            raise ValueError("common_statistics_matched_channel_selection_required")
        if self.version != "1.0.0" and not any(s.metric.startswith("area_") for s in (self.x_selection, self.y_selection)):
            if self.x_selection.metric.endswith("_corrected") != self.y_selection.metric.endswith("_corrected"):
                raise ValueError("common_statistics_matched_intensity_policy_required")
        if self.design.kind != "independent":
            raise ValueError("common_statistics_independent_association_required")
        if self.x_selection == self.y_selection:
            raise ValueError("common_statistics_distinct_metrics_required")
        if self.x_selection.region_set_id != self.y_selection.region_set_id:
            raise ValueError("common_statistics_matched_region_set_required")
        if self.scope == "pooled" and not self.pooling_confirmed:
            raise ValueError("common_statistics_pooling_confirmation_required")
        if len(set(self.conditions)) != len(self.conditions):
            raise ValueError("region_comparison_condition_scope_mismatch")
        if any(not value.strip() or any(ord(char) < 32 for char in value)
               for value in [*self.conditions, self.design.unit_definition,
                             *getattr(self.acquisition_review, "field_batches", {}).values()]):
            raise ValueError("region_comparison_invalid_text")
        if self.plot.group_order and (set(self.plot.group_order) != set(self.conditions)
                                     or len(self.plot.group_order) != len(self.conditions)):
            raise ValueError("group_order_must_match_groups")
        return self


class RegionAssociationResult(RegionModel):
    analysis_kind: Literal["region-association"] = "region-association"
    source_kind: Literal["region-2d"] = "region-2d"
    region_association_version: Literal["1.0.0", "1.1.0", "1.2.0"] = "1.0.0"
    inference_version: str
    revision_id: str
    source_fingerprint: str
    spec: RegionAssociationRequest
    x_source: dict[str, Any]
    y_source: dict[str, Any]
    unit_summary: list[dict[str, Any]]
    unit_ledger: list[dict[str, Any]]
    associations: list[dict[str, Any]]
    counts: list[dict[str, Any]]
    missingness: list[dict[str, Any]]
    warnings: list[str]
    # Images that hold another stain under the ID of a colour that was read, or no such colour; the result is that of the others.
    other_stains: list[OtherStain] = Field(default_factory=list, exclude_if=lambda value: not value)
    # Present only for a cohort of one declared stratum (experiment design 1.1.0).
    stratum: StratumRecord | None = Field(default=None, json_schema_extra=_omit_default)

    @model_serializer(mode="wrap")
    def omit_absent_stratum(self, handler):
        value = handler(self)
        if isinstance(value, dict) and self.stratum is None:
            value.pop("stratum", None)
        return value


def _part(value, name):
    return value.get(name) if isinstance(value, dict) else getattr(value, name, None)


def request_tag(value) -> str:
    if _part(value, "mode") == "region-association":
        return "association"
    return "comparison-3" if _part(value, "version") == "3.0.0" else "comparison"


def result_tag(value) -> str:
    if _part(value, "analysis_kind") == "region-association":
        return "association"
    return "comparison-3" if _part(value, "region_comparison_version") == "3.0.0" else "comparison"


CommonStatisticsRequest = Annotated[
    Annotated[RegionComparisonRequestV2, Tag("comparison")] | Annotated[RegionComparisonRequestV3, Tag("comparison-3")]
    | Annotated[RegionAssociationRequest, Tag("association")], Discriminator(request_tag)]
CommonStatisticsResult = Annotated[
    Annotated[RegionComparisonResultV2, Tag("comparison")] | Annotated[RegionComparisonResultV3, Tag("comparison-3")]
    | Annotated[RegionAssociationResult, Tag("association")], Discriminator(result_tag)]


def parse_common_statistics_request(value):
    return TypeAdapter(CommonStatisticsRequest).validate_python(value)
