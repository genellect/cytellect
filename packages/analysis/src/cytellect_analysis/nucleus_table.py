"""Nucleus table 1.1.0: one row per nucleus, every channel and the nucleus's nucleoli.

The table joins values the shared implementation has already measured; it never
re-reads pixels for intensity. Nucleus area, raw/corrected intensities and
saturation come from the nuclear revision's saved measurement rows. Nucleolar
count, union area, area fraction, largest-object fraction, eccentricity and circularity come
from the nucleolar revision's original-coordinate label images (definitions in
docs/methods.md, "Nucleus table 1.1.0").

A nucleus's nucleoli are measured when it has at least one nucleolus left after
exclusions: the same rule as comparisons and descriptions (`adopted_nucleolar_states`), so
a nucleolus the researcher added, kept or edited counts. They are confirmed when the
nucleolar revision is also the adopted one; until then the same values are candidates
(`nucleolar_source.adopted` is false, 1.1.0). Every other case is missing with its reason,
never zero.
Excluded nuclei stay in the table with their reason. Rows are bound by nucleus label,
never by order or position.
"""
from __future__ import annotations

import io
import json
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from types import SimpleNamespace
from typing import Annotated, Final, Literal

import numpy as np
from pydantic import Field, FiniteFloat

from .compartment_engine import adopted_nucleolar_states
from .exports_csv import write_csv_stream
from .field_bands import label_areas
from .masks import label_pairs, validate_label_array, validate_labels, without_labels
from .nucleolar_shape import nucleolar_eccentricity, nucleolar_objects
from .regions import FIELD_EXCLUSION_REASON_MAX, LIMIT_UNKNOWN, Calibration2D, Id, Label, RegionModel

PROTOCOL: Final = "nucleus-table/1.1.0"
Digest64 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Fraction01 = Annotated[FiniteFloat, Field(ge=0, le=1)]
RegionId = Annotated[int, Field(ge=1, le=4294967295)]
Reason = Annotated[str, Field(pattern=r"^[a-z0-9_]+$", max_length=80)]
Count = Annotated[int, Field(ge=0)]


class NucleusChannelValues(RegionModel):
    channel_id: Id
    role: Literal["nuclear_stain", "measure"]
    mean: FiniteFloat | None
    integrated: FiniteFloat | None
    mean_corrected: FiniteFloat | None
    integrated_corrected: FiniteFloat | None
    intensity_missing_reason: Reason | None
    correction_missing_reason: Reason | None
    storage_limit_fraction: Fraction01 | None
    storage_limit_missing_reason: Reason | None = Field(default=None, exclude_if=lambda value: value is None)
    acquisition_saturation_fraction: Fraction01 | None
    acquisition_saturation_missing_reason: Reason | None


class NucleolarMorphology(RegionModel):
    status: Literal["measured", "missing", "not_measured"]
    reason: Reason | None
    count: Annotated[int, Field(ge=1)] | None
    union_area_px: Annotated[int, Field(ge=1)] | None
    union_area_um2: Annotated[FiniteFloat, Field(gt=0)] | None
    # Why µm² is absent while the nucleoli are confirmed: no calibration, or the nucleolar
    # revision's calibration differs from the nuclear one.
    union_area_um2_missing_reason: Literal["calibration_unknown", "calibration_mismatch"] | None
    area_fraction: Fraction01 | None
    largest_object_area_px: Annotated[int, Field(ge=1)] | None
    largest_object_fraction: Fraction01 | None
    eccentricity: Fraction01 | None
    eccentricity_missing_reason: Reason | None
    excluded_objects: Count
    # Areas (px) of the confirmed nucleoli, smallest first, for the size breakdown (owner decision 20, 2026-11-21).
    # Absent in tables saved before it; never a substitute for a missing nucleolus.
    object_areas_px: list[Annotated[int, Field(ge=1)]] | None = None
    # Area-weighted mean circularity (4πA/P², smoothed outline) of the nucleus's nucleoli of 64 px or more, and why it
    # is absent while the nucleoli are confirmed (added 2026-12-21; absent in tables saved before it).
    circularity: Fraction01 | None = None
    circularity_missing_reason: Reason | None = None


class NucleusRow(RegionModel):
    nucleus_id: RegionId
    excluded: bool
    exclusion_scope: Literal["field", "nucleus"] | None
    # A nucleus's own reason (at most 200 characters) or the reason of its excluded field, which the
    # workspace's selection screen saves at up to FIELD_EXCLUSION_REASON_MAX characters.
    exclusion_reason: Annotated[str, Field(min_length=1, max_length=FIELD_EXCLUSION_REASON_MAX)] | None
    touches_border: bool
    nucleus_area_px: Annotated[int, Field(gt=0)]
    nucleus_area_um2: Annotated[FiniteFloat, Field(gt=0)] | None
    area_missing_reason: Literal["calibration_unknown"] | None
    channels: tuple[NucleusChannelValues, ...]
    nucleoli: NucleolarMorphology


class TableChannel(RegionModel):
    """The recorded identity of one channel, so a saved table names the stain of every column."""
    channel_id: Id
    label: Label
    stain: Label | None
    role: Literal["nuclear_stain", "measure"]


class NucleolarSource(RegionModel):
    revision_id: Id
    mask_revision_id: Id
    mask_sha256: Digest64
    adopted: bool
    field_excluded: bool


class ChannelBackground(RegionModel):
    """Where a channel's corrected values come from: a confirmed ROI, an unconfirmed automatic
    candidate (protocol 4.0.0), or no background (raw or area-only protocols)."""
    channel_id: Id
    source: Literal["confirmed_roi", "automatic_candidate", "not_established"]
    confirmed_by_researcher: bool
    median: FiniteFloat | None


def _channel_background(provenance) -> ChannelBackground:
    channel_id = provenance.channel.channel_id
    record = getattr(provenance, "background", None)
    if record is None and getattr(provenance, "background_median", None) is not None:
        # Corrected protocol 1.0.0: a confirmed background ROI of a saved background revision.
        return ChannelBackground(channel_id=channel_id, source="confirmed_roi", confirmed_by_researcher=True,
                                 median=provenance.background_median)
    if record is not None and getattr(record, "background_source", None) == "automatic_candidate":
        return ChannelBackground(channel_id=channel_id, source="automatic_candidate", confirmed_by_researcher=False,
                                 median=record.background_median)
    return ChannelBackground(channel_id=channel_id, source="not_established", confirmed_by_researcher=False, median=None)


# Size breakdown of the confirmed nucleoli (owner decisions 20, 22, 2026-11-21): small adopted nucleoli stay in every
# value, so their number is shown. 1 um2 with the nucleoli's calibration; 8 px2 (about 0.2 um2 at 0.1625 um/px) without.
SMALL_NUCLEOLUS_UM2 = 1.0
SMALL_NUCLEOLUS_PX = 8


class NucleolarSizes(RegionModel):
    unit: Literal["um2", "px2"]
    small_limit: Annotated[FiniteFloat, Field(gt=0)]
    # um2: area < small_limit; px2: area <= small_limit.
    small: Count
    other: Count


def nucleolar_sizes(rows, pixel_area_um2: float | None) -> NucleolarSizes | None:
    """Confirmed nucleoli of the kept nuclei by size; None when no nucleus has recorded object areas."""
    areas = [area for row in rows if not row.excluded and row.nucleoli.status == "measured"
             for area in (row.nucleoli.object_areas_px or ())]
    if not any(not row.excluded and row.nucleoli.object_areas_px for row in rows):
        return None
    if pixel_area_um2 is not None:
        small = sum(1 for area in areas if area * pixel_area_um2 < SMALL_NUCLEOLUS_UM2)
        return NucleolarSizes(unit="um2", small_limit=SMALL_NUCLEOLUS_UM2, small=small, other=len(areas) - small)
    small = sum(1 for area in areas if area <= SMALL_NUCLEOLUS_PX)
    return NucleolarSizes(unit="px2", small_limit=SMALL_NUCLEOLUS_PX, small=small, other=len(areas) - small)


class NucleusTable(RegionModel):
    protocol: Literal["nucleus-table/1.1.0"] = PROTOCOL
    field_id: Id
    nuclear_revision_id: Id
    nuclear_mask_revision_id: Id
    nuclear_mask_sha256: Digest64
    nuclear_adopted: bool
    measurement_protocol_version: Literal["1.0.0", "2.0.0", "3.0.0", "4.0.0"]
    nuclear_channel_id: Id | None
    nucleolar_source: NucleolarSource | None
    calibration: Calibration2D | None
    field_excluded: bool
    channels: tuple[TableChannel, ...]
    backgrounds: tuple[ChannelBackground, ...]
    rows: tuple[NucleusRow, ...]
    nucleolar_sizes: NucleolarSizes | None = None


def _channel_values(row, role: Literal["nuclear_stain", "measure"]) -> NucleusChannelValues:
    def value(name):
        return getattr(row, name, None)
    return NucleusChannelValues(
        channel_id=row.channel_id, role=role, mean=value("mean"), integrated=value("integrated"),
        mean_corrected=value("mean_corrected"), integrated_corrected=value("integrated_corrected"),
        intensity_missing_reason=value("intensity_missing_reason"),
        correction_missing_reason=value("correction_missing_reason"),
        storage_limit_fraction=value("storage_limit_fraction"),
        # Of areas alone the fraction above says "not measured" by being absent, as it always did.
        storage_limit_missing_reason=LIMIT_UNKNOWN if value("storage_limit_missing_reason") == LIMIT_UNKNOWN else None,
        acquisition_saturation_fraction=value("acquisition_saturation_fraction"),
        acquisition_saturation_missing_reason=value("acquisition_saturation_missing_reason"))


def _unconfirmed(status: Literal["missing", "not_measured"], reason: str, excluded_objects: int = 0) -> NucleolarMorphology:
    return NucleolarMorphology(status=status, reason=reason, count=None, union_area_px=None, union_area_um2=None,
                               union_area_um2_missing_reason=None, area_fraction=None, largest_object_area_px=None, largest_object_fraction=None,
                               eccentricity=None, eccentricity_missing_reason=None, excluded_objects=excluded_objects)


def nucleolar_morphology(nuclei: np.ndarray, nucleoli: np.ndarray, states: Mapping[int, str],
                         pixel_area_um2: float | None,
                         excluded_objects: Mapping[int, int] | None = None,
                         area_missing_reason: Literal["calibration_unknown", "calibration_mismatch"] = "calibration_unknown",
                         ) -> dict[int, NucleolarMorphology]:
    """Per parent nucleus label: its confirmed nucleoli, from labels and the recorded detector state.

    `nucleoli` must already have excluded objects set to 0; `excluded_objects` counts
    them per parent. `states` is the state this function is to trust for each parent:
    a parent whose state is `candidate` and that has at least one remaining object is
    measured; any other state, or none, is missing with that reason. The table passes
    `adopted_nucleolar_states`, where a parent with an adopted nucleolus (also one
    awaiting review that the researcher kept, added or edited) is `candidate`. The
    largest-object fraction is the largest object's area over the union area of the
    nucleus's nucleoli. Without `pixel_area_um2` the µm² area is missing with
    `area_missing_reason`.
    """
    validate_labels(nuclei, nucleoli)
    excluded_objects = excluded_objects or {}
    nuclear_area, child_area = label_areas(nuclei), label_areas(nucleoli)
    objects = {parent: [child_area[child] for child in children]
               for parent, children in nucleolar_objects(nuclei, nucleoli).items()}
    shapes = nucleolar_eccentricity(nuclei, nucleoli)
    result = {}
    for parent in nuclear_area:
        areas, state, dropped = objects.get(parent), states.get(parent), excluded_objects.get(parent, 0)
        if state is None:
            result[parent] = _unconfirmed("missing", "nucleolar_state_unknown", dropped)
        elif state != "candidate":
            result[parent] = _unconfirmed("missing", state, dropped)
        elif not areas:
            result[parent] = _unconfirmed("missing", "no_adopted_nucleolus", dropped)
        else:
            union, largest = sum(areas), max(areas)
            shape = shapes[parent]
            result[parent] = NucleolarMorphology(
                status="measured", reason=None, count=len(areas), union_area_px=union,
                union_area_um2=None if pixel_area_um2 is None else union * pixel_area_um2,
                union_area_um2_missing_reason=area_missing_reason if pixel_area_um2 is None else None,
                area_fraction=union / nuclear_area[parent], largest_object_area_px=largest,
                largest_object_fraction=largest / union, eccentricity=shape["nucleolar_eccentricity"],
                eccentricity_missing_reason=shape["missing_reason"], excluded_objects=dropped,
                object_areas_px=sorted(areas), circularity=shape["nucleolar_circularity"],
                circularity_missing_reason=shape["circularity_missing_reason"])
    return result


def _excluded(exclusions: Sequence[Mapping]) -> tuple[str | None, dict[int, str]]:
    """The whole-field exclusion reason (None when the field is kept) and the per-region reasons."""
    field = next((item["reason"] for item in exclusions if item.get("region_id") is None), None)
    return field, {int(item["region_id"]): item["reason"] for item in exclusions if item.get("region_id") is not None}


def nucleus_table(*, field_id: str, nuclear_revision_id: str, nuclear_mask: Mapping, nuclear_table,
                  nuclear_labels: np.ndarray, exclusions: Sequence[Mapping], nuclear_channel_id: str | None,
                  nuclear_adopted: bool, nucleoli: np.ndarray | None = None, nucleolar_states: Mapping | None = None,
                  nucleolar_exclusions: Sequence[Mapping] = (), nucleolar_source: Mapping | None = None,
                  nucleolar_calibration_matches: bool = True,
                  nucleolar_missing_reason: str = "nucleolar_revision_not_selected",
                  parts: Iterable | None = None, take: Callable[[list[NucleusRow]], None] | None = None) -> NucleusTable:
    """Join the nuclear revision's saved rows with the nucleolar revision of one field.

    `nuclear_table` is the field's saved measurement table (any region protocol);
    `nuclear_labels` the saved nuclear labels whose hash matches `nuclear_mask`;
    `exclusions` the nuclear revision's exclusions for this field. `nucleoli` are the
    nucleolar revision's saved labels before its `nucleolar_exclusions` are applied;
    `nucleolar_source` records its identity and whether it is the adopted one. Nucleolar µm²
    needs the nucleolar revision's calibration to equal the nuclear one; without a nucleolar
    revision, `nucleolar_missing_reason` says why (not selected, or unavailable for this field).

    The rows of a large field take a gigabyte of memory. `parts` are the table as several ones, each with all rows of some of the
    nuclei, in their order (`saved_report.table_parts`); `take` gets the rows of each part, and the answer then has none.
    """
    validate_label_array(nuclear_labels)
    if tuple(nuclear_labels.shape) != tuple(nuclear_table.shape_yx):
        raise ValueError("nucleus_table_shape_mismatch")
    if nuclear_mask["mask_sha256"] != nuclear_table.mask_sha256:
        raise ValueError("nucleus_table_mask_mismatch")
    if (nucleoli is None) != (nucleolar_source is None):
        raise ValueError("nucleus_table_nucleolar_source_invalid")
    field_reason, excluded = _excluded(exclusions)
    field_excluded = field_reason is not None
    calibration = nuclear_table.calibration
    pixel_area = (calibration.pixel_size_x_um * calibration.pixel_size_y_um) if calibration is not None else None
    morphology: dict[int, NucleolarMorphology] = {}
    nucleolar_field_excluded = False
    if nucleoli is not None:
        assert nucleolar_source is not None
        validate_labels(nuclear_labels, nucleoli)
        nucleolar_field_reason, dropped_ids = _excluded(nucleolar_exclusions)
        nucleolar_field_excluded = nucleolar_field_reason is not None
        dropped_by_parent: dict[int, int] = {}
        for child, under in label_pairs(nucleoli, nuclear_labels).items() if dropped_ids else ():
            if child in dropped_ids:
                parent = next(iter(under))
                dropped_by_parent[parent] = dropped_by_parent.get(parent, 0) + 1
        # The same rule as comparisons and descriptions: a nucleus with an adopted nucleolus (added,
        # kept or edited by the researcher) is confirmed; one whose nucleoli were all excluded keeps
        # that state, so its reason stays "no adopted nucleolus" with the excluded count.
        states = adopted_nucleolar_states(nuclear_labels, nucleoli, nucleolar_states)
        morphology = nucleolar_morphology(nuclear_labels, without_labels(nucleoli, dropped_ids) if dropped_ids else nucleoli,
                                          states, pixel_area if nucleolar_calibration_matches else None,
                                          dropped_by_parent,
                                          "calibration_unknown" if pixel_area is None else "calibration_mismatch")
    present = set(label_areas(nuclear_labels))
    order = [item.channel.channel_id for item in nuclear_table.channel_provenance]

    def joined(part) -> Iterator[NucleusRow]:
        grouped: dict[int, list] = {}
        for row in part.rows:
            grouped.setdefault(row.region_id, []).append(row)
        if not present.issuperset(grouped):
            raise ValueError("nucleus_table_region_mismatch")
        present.difference_update(grouped)
        for nucleus_id in sorted(grouped):
            by_channel = {row.channel_id: row for row in grouped[nucleus_id]}
            if not order or set(by_channel) != set(order):
                raise ValueError("nucleus_table_region_mismatch")  # every nucleus needs one row per channel
            first = by_channel[order[0]]
            # An exclusion (of this nucleus or of the whole field) comes before every nucleolar reason.
            scope: Literal["field", "nucleus"] | None = (
                "nucleus" if nucleus_id in excluded else "field" if field_excluded else None)
            nucleus_excluded = scope is not None
            if nucleus_excluded:
                nucleolar = _unconfirmed("not_measured", "nucleus_excluded")
            elif nucleoli is None:
                nucleolar = _unconfirmed("not_measured", nucleolar_missing_reason)
            elif nucleolar_field_excluded:
                nucleolar = _unconfirmed("missing", "nucleolar_field_excluded")
            else:  # of an adopted revision or of candidates: nucleolar_source says which
                nucleolar = morphology[nucleus_id]
            yield NucleusRow(
                nucleus_id=nucleus_id, excluded=nucleus_excluded, exclusion_scope=scope,
                exclusion_reason=excluded.get(nucleus_id, field_reason),
                touches_border=first.touches_border, nucleus_area_px=first.area_px, nucleus_area_um2=first.area_um2,
                area_missing_reason=first.area_missing_reason,
                channels=tuple(_channel_values(by_channel[cid], "nuclear_stain" if cid == nuclear_channel_id else "measure")
                               for cid in order),
                nucleoli=nucleolar)

    rows: list[NucleusRow] = []
    sized: list[SimpleNamespace] = []
    for part in [nuclear_table] if parts is None else parts:
        made = list(joined(part))
        sized += [SimpleNamespace(excluded=row.excluded, nucleoli=row.nucleoli) for row in made if nucleoli is not None]
        if take is None:
            rows += made
        else:
            take(made)
    if present:
        raise ValueError("nucleus_table_region_mismatch")
    return NucleusTable(
        field_id=field_id, nuclear_revision_id=nuclear_revision_id,
        nuclear_mask_revision_id=nuclear_mask["mask_revision_id"], nuclear_mask_sha256=nuclear_mask["mask_sha256"],
        nuclear_adopted=nuclear_adopted, measurement_protocol_version=nuclear_table.protocol_version,
        nuclear_channel_id=nuclear_channel_id if nuclear_channel_id in order else None,
        nucleolar_source=None if nucleolar_source is None else NucleolarSource(
            **nucleolar_source, field_excluded=nucleolar_field_excluded),
        calibration=calibration, field_excluded=field_excluded,
        channels=tuple(TableChannel(channel_id=item.channel.channel_id, label=item.channel.label,
                                    stain=item.channel.stain,
                                    role="nuclear_stain" if item.channel.channel_id == nuclear_channel_id else "measure")
                       for item in nuclear_table.channel_provenance),
        backgrounds=tuple(_channel_background(item) for item in nuclear_table.channel_provenance),
        rows=tuple(rows),
        nucleolar_sizes=nucleolar_sizes(sized, pixel_area if nucleoli is not None and nucleolar_calibration_matches
                                        else None) if nucleoli is not None else None)


# --- CSV export: the same table, one row per nucleus, with units and definitions ---

_NUCLEOLAR_COLUMNS = (
    ("nucleolar_status", "", "measured: values of the nucleoli (confirmed when nucleolar_adopted is true, candidates before adoption when false); missing: no nucleolus to measure (reason given); not_measured: not analysed or nucleus excluded"),
    ("nucleolar_reason", "", "Why nucleolar values are absent: the detector state for this nucleus or the table rule"),
    ("nucleolar_count", "objects", "Number of nucleolar objects in the nucleus"),
    ("nucleolar_area_px", "px²", "Union area of the nucleus's nucleoli"),
    ("nucleolar_area_um2", "µm²", "Union area in µm² with a confirmed calibration"),
    ("nucleolar_area_um2_missing_reason", "", "Why µm² is absent while the nucleoli are confirmed: calibration_unknown, or calibration_mismatch (the nucleolar and nuclear revisions record different pixel sizes)"),
    ("nucleolar_area_fraction", "ratio", "Nucleolar union area / nucleus area"),
    ("largest_nucleolus_area_px", "px²", "Area of the largest nucleolus"),
    ("largest_nucleolus_fraction", "ratio", "Largest nucleolus area / nucleolar union area"),
    ("nucleolar_eccentricity", "0–1", "Area-weighted mean eccentricity of the nucleolar objects (compartment-summary 1.1.0)"),
    ("nucleolar_eccentricity_missing_reason", "", "Why eccentricity is absent while the nucleoli are confirmed"),
    ("nucleolar_circularity", "0–1", "Area-weighted mean circularity (4πA/P², smoothed outline; 1 = circle) of the nucleoli of 64 px or more"),
    ("nucleolar_circularity_missing_reason", "", "Why circularity is absent while the nucleoli are confirmed (nucleoli_below_minimum_area: every nucleolus is below 64 px)"),
    ("excluded_nucleoli", "objects", "Nucleolar objects of this nucleus excluded by the researcher (not counted above)"),
)


def _columns(table: NucleusTable) -> list[tuple[str, str, str]]:
    channels = table.channels
    columns = [
        ("protocol", "", "Nucleus table version"),
        ("field_id", "", "Field"),
        ("nuclear_revision_id", "", "Analysis revision of the nuclei"),
        ("nuclear_mask_revision_id", "", "Revision that last changed the nuclear mask"),
        ("nuclear_mask_sha256", "", "Hash of the nuclear label image (cytellect-array-v1)"),
        ("nuclear_adopted", "", "Whether these nuclei are the field's adopted nuclei"),
        ("measurement_protocol_version", "", "Region measurement protocol of the saved values"),
        ("nucleolar_revision_id", "", "Analysis revision of the nucleoli (empty: not selected)"),
        ("nucleolar_mask_revision_id", "", "Revision that last changed the nucleolar mask"),
        ("nucleolar_mask_sha256", "", "Hash of the nucleolar label image"),
        ("nucleolar_adopted", "", "Whether these nucleoli are the field's adopted nucleoli; false: every nucleolar value of the row is a candidate, not used in statistics"),
        ("pixel_size_x_um", "µm", "Confirmed pixel width (empty: uncalibrated)"),
        ("pixel_size_y_um", "µm", "Confirmed pixel height (empty: uncalibrated)"),
        ("nucleus_id", "", "Nucleus label in the nuclear mask"),
        ("excluded", "", "Excluded by the researcher (the whole field or this nucleus)"),
        ("exclusion_scope", "", "field: the whole field was excluded; nucleus: this nucleus was excluded"),
        ("exclusion_reason", "", "Researcher's reason (this nucleus's own reason, else the field's)"),
        ("touches_border", "", "The nucleus touches the image border"),
        ("nucleus_area_px", "px²", "Nucleus area"),
        ("nucleus_area_um2", "µm²", "Nucleus area with a confirmed calibration"),
        ("area_missing_reason", "", "Why µm² is absent"),
    ]
    for item in channels:
        cid = item.channel_id
        stain = "the nuclear stain (relative DNA signal; not a DNA amount)" if item.role == "nuclear_stain" else "this stain"
        columns += [
            (f"{cid}__label", "", "Recorded name of this channel"),
            (f"{cid}__stain", "", "Recorded stain of this channel (empty: not recorded)"),
            (f"{cid}__role", "", "nuclear_stain: the channel that defined the nuclei; measure: other stains"),
            (f"{cid}__mean", "intensity", f"Mean pixel value of {stain} in the nucleus, unscaled (of a stack: the sum of its planes)"),
            (f"{cid}__integrated", "intensity × px", f"Sum of the pixel values of {stain} in the nucleus, unscaled (of a stack: the sum of its planes)"),
            (f"{cid}__background_source", "", "confirmed_roi: a researcher-confirmed background ROI; automatic_candidate: an unconfirmed automatic estimate; not_established: no background"),
            (f"{cid}__background_confirmed", "", "Whether a person confirmed the background used for the corrected values"),
            (f"{cid}__background_median", "intensity", "Background value subtracted for the corrected values"),
            (f"{cid}__mean_corrected", "intensity", "Mean minus the channel background (see background_source)"),
            (f"{cid}__integrated_corrected", "intensity × px", "Sum minus area × background"),
            (f"{cid}__intensity_missing_reason", "", "Why raw intensities are absent"),
            (f"{cid}__correction_missing_reason", "", "Why corrected intensities are absent"),
            (f"{cid}__storage_limit_fraction", "ratio", "Fraction of nucleus pixels at the largest value that the file or the detector "
             "can hold (empty: not measured, or unknown because the values were calculated and show no limit)"),
            (f"{cid}__acquisition_saturation_fraction", "ratio", "Fraction of nucleus pixels at or above the detector's saturation value"),
            (f"{cid}__acquisition_saturation_missing_reason", "", "Why the saturation fraction is absent"),
        ]
    return columns + list(_NUCLEOLAR_COLUMNS)


def nucleus_table_csv_rows(table: NucleusTable) -> tuple[list[str], list[dict], list[dict]]:
    """The table as CSV rows (one per nucleus) and the column definitions; values are copied, not recomputed."""
    columns = _columns(table)
    source = table.nucleolar_source
    calibration = table.calibration
    common = {
        "protocol": table.protocol, "field_id": table.field_id, "nuclear_revision_id": table.nuclear_revision_id,
        "nuclear_mask_revision_id": table.nuclear_mask_revision_id, "nuclear_mask_sha256": table.nuclear_mask_sha256,
        "nuclear_adopted": table.nuclear_adopted, "measurement_protocol_version": table.measurement_protocol_version,
        "nucleolar_revision_id": source.revision_id if source else None,
        "nucleolar_mask_revision_id": source.mask_revision_id if source else None,
        "nucleolar_mask_sha256": source.mask_sha256 if source else None,
        "nucleolar_adopted": source.adopted if source else None,
        "pixel_size_x_um": calibration.pixel_size_x_um if calibration else None,
        "pixel_size_y_um": calibration.pixel_size_y_um if calibration else None,
    }
    rows = []
    for row in table.rows:
        record = {**common, "nucleus_id": row.nucleus_id, "excluded": row.excluded, "exclusion_scope": row.exclusion_scope,
                  "exclusion_reason": row.exclusion_reason, "touches_border": row.touches_border,
                  "nucleus_area_px": row.nucleus_area_px, "nucleus_area_um2": row.nucleus_area_um2,
                  "area_missing_reason": row.area_missing_reason}
        for channel in table.channels:
            record[f"{channel.channel_id}__label"] = channel.label
            record[f"{channel.channel_id}__stain"] = channel.stain
        for background in table.backgrounds:
            record[f"{background.channel_id}__background_source"] = background.source
            record[f"{background.channel_id}__background_confirmed"] = background.confirmed_by_researcher
            record[f"{background.channel_id}__background_median"] = background.median
        for item in row.channels:
            for key in ("role", "mean", "integrated", "mean_corrected", "integrated_corrected", "intensity_missing_reason",
                        "correction_missing_reason", "storage_limit_fraction", "acquisition_saturation_fraction",
                        "acquisition_saturation_missing_reason"):
                record[f"{item.channel_id}__{key}"] = getattr(item, key)
        m = row.nucleoli
        record.update({"nucleolar_status": m.status, "nucleolar_reason": m.reason, "nucleolar_count": m.count,
                       "nucleolar_area_px": m.union_area_px, "nucleolar_area_um2": m.union_area_um2,
                       "nucleolar_area_um2_missing_reason": m.union_area_um2_missing_reason,
                       "nucleolar_area_fraction": m.area_fraction, "largest_nucleolus_area_px": m.largest_object_area_px,
                       "largest_nucleolus_fraction": m.largest_object_fraction, "nucleolar_eccentricity": m.eccentricity,
                       "nucleolar_eccentricity_missing_reason": m.eccentricity_missing_reason,
                       "nucleolar_circularity": m.circularity,
                       "nucleolar_circularity_missing_reason": m.circularity_missing_reason,
                       "excluded_nucleoli": m.excluded_objects})
        rows.append(record)
    names = [name for name, _, _ in columns]
    # A channel column is named by its channel ID; the definitions name that channel's label and stain.
    by_id = {channel.channel_id: channel for channel in table.channels}
    definitions = []
    for name, unit, text in columns:
        named = by_id.get(name.split("__", 1)[0]) if "__" in name else None
        definitions.append({"column": name, "unit": unit, "definition": text,
                            "channel_id": named.channel_id if named else None,
                            "channel_label": named.label if named else None,
                            "stain": named.stain if named else None})
    return names, rows, definitions


def nucleus_table_files(table: NucleusTable) -> dict[str, bytes]:
    """`nucleus-table.csv`, `columns.csv` and the authoritative `nucleus-table.json`."""
    names, rows, definitions = nucleus_table_csv_rows(table)
    files = {}
    for name, (data, columns) in {"nucleus-table.csv": (rows, names),
                                  "columns.csv": (definitions, ["column", "unit", "definition", "channel_id",
                                                                "channel_label", "stain"])}.items():
        stream = io.StringIO()
        write_csv_stream(stream, data, columns=columns)
        files[name] = b"\xef\xbb\xbf" + stream.getvalue().encode("utf-8")
    files["nucleus-table.json"] = json.dumps(table.model_dump(mode="json"), ensure_ascii=False, indent=1).encode("utf-8")
    return files
