"""GFP-gated nucleus selection (filter 1.0.0) for common statistics 2.0.0 and descriptions.

Applies the negative-control gate (``gfp-gate/2.0.0``) to the observation records
that the region and compartment-summary selections already produce, so the
unchanged aggregation (field median -> sample mean -> unit mean), tests and
per-field descriptions consume only the nuclei the researcher chose to keep.

- GFP values are the raw per-nucleus GFP means of the adopted nuclear
  (``stardist_nuclear``) revision rows of the same fields. A nuclear revision is
  its own source; a nucleoplasm revision is bound to the nuclear revision recorded
  per field in its provenance by mask revision and canonical mask hash. Measured
  observations join nuclei by exact region / parent-nucleus identity; nothing is
  matched by order or position. Any other region source is refused.
- Thresholds are computed per acquisition date from the nuclei of the
  researcher-designated control fields (minimum 20 control nuclei per date).
- Control fields are never compared observations. Unselected nuclei remain in the
  ledgers with their gate reason; a missing GFP value or threshold is never
  treated as positive and never as zero.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any

from .acquisition_record import acquisition_dates, image_type, types_differ
from .descriptive_contracts import GFP_FILTER, ExploratoryGfpGateFilter, positive_nuclei_of
from .gfp_gate import (
    MINIMUM_CONTROL_NUCLEI,
    PROTOCOL,
    apply_control_gate,
    apply_exploratory_gate,
    control_thresholds,
    exploratory_thresholds,
)
from .older_results import types_of_images
from .one_colour import GATED, ids_of
from .region_measurement_v2 import require_region_metric
from .region_metadata import image_content
from .saturation import saturated, unknown_among
from .saved_report import table_parts

FILTER_VERSION = "1.0.0"
GATE_KEYS = ("gfp_mean", "gfp_gate_threshold", "gfp_gate_reason", "gfp_positive", "gfp_control_field")
SAFE_ERROR_CODES = frozenset({
    "gfp_gate_nuclear_source_unbound", "gfp_gate_nuclear_source_invalid", "gfp_gate_nuclear_identity_mismatch",
    "gfp_gate_channel_unknown", "gfp_gate_unknown_control_field", "gfp_gate_control_field_excluded",
    "gfp_gate_acquisition_date_required", "gfp_gate_intensity_not_measured",
    "gfp_gate_condition_only_control_fields", "gfp_gate_unit_without_selected_nuclei", "gfp_gate_value_types_differ",
    "gfp_gate_unsupported_request", "gfp_gate_duplicate_control_field", "gfp_gate_preview_unsupported",
    "region_export_gfp_gate_unsupported",
})
NUCLEAR_SOURCES = ("stardist_nuclear",)


def gate_of(selection):
    """The recorded gate that chooses or judges nuclei. Limits that a comparison finds by itself are none (``positive_nuclei_of``)."""
    gate = getattr(selection, "gfp_gate", None) or getattr(selection, "channel_gate", None) or getattr(selection, "positivity", None)
    return None if positive_nuclei_of(selection) is not None else gate


def gate_record_key(record):
    return "channel_gate" if record.get("gate_protocol") == "channel-gate/1.0.0" else "gfp_gate"


def gate_record_keys(record):
    if gate_record_key(record) == "channel_gate":
        from .channel_selection import GATE_KEYS as CHANNEL_KEYS
        return CHANNEL_KEYS
    return GATE_KEYS


def uses_gfp_gate(spec) -> bool:
    """Saved job payload or result spec carries a GFP nucleus filter."""
    if not isinstance(spec, dict):
        return False
    selections = [spec.get("selection"), spec.get("x_selection"), spec.get("y_selection")]
    return any(isinstance(item, dict) and item.get("gfp_gate") is not None for item in selections)


def outlines_cells(recipe) -> bool:
    """Whether a revision holds cells: drawn by hand or found by Cellpose. One rule for the API, the worker and the gates."""
    recipe = recipe if isinstance(recipe, dict) else {}
    return recipe.get("source") in ("manual", "cellpose_cell") and recipe.get("region_set_id") == "cell"


def binding_kind(recipe, *, error_prefix="gfp_gate") -> str:
    """How measured observations map to nuclei for this revision recipe, or refuse."""
    recipe = recipe if isinstance(recipe, dict) else {}
    if recipe.get("source") in NUCLEAR_SOURCES:
        return "same_revision"
    if outlines_cells(recipe):
        return "same_revision"
    if recipe.get("source") == "fiji_nuclear_compartment" and recipe.get("compartment") == "nucleoplasm":
        # Nucleoplasm labels keep the parent nucleus ID (compartment engine
        # ``nucleoplasm_label_identity = parent_nucleus_id``).
        return "parent_nucleus"
    raise ValueError(f"{error_prefix}_nuclear_source_unbound")


def same_revision_nuclear_source(report, snapshot, *, error_prefix="gfp_gate"):
    """The measured revision itself holds the adopted nuclear masks and GFP rows."""
    if binding_kind(report.get("recipe"), error_prefix=error_prefix) != "same_revision":
        raise ValueError(f"{error_prefix}_nuclear_source_unbound")
    fields = {}
    for fid, table in report.get("field_tables", {}).items():
        try:
            region_set, digest = table["region_set"], table["mask_sha256"]
            image_info = snapshot[fid]["image_info"]
        except (KeyError, TypeError):
            raise ValueError(f"{error_prefix}_nuclear_source_invalid") from None
        fields[fid] = {"revision_id": report.get("revision_id"), "table": table,
                       "mask_revision_id": region_set.get("mask_revision_id"), "mask_sha256": digest,
                       "exclusions": [item for item in report.get("exclusions", []) if item.get("field_id") == fid],
                       "image_info": image_info}
    return {"binding": "same_revision", "fields": fields}


def _channel(image_info, channel_id):
    return next((item for item in (image_info or {}).get("channels", []) if item.get("channel_id") == channel_id), None)


def _nuclear_tables(sources, measured_fields, error_prefix):
    """The table of the nuclei of every field, a part of its regions at a time."""
    for fid in sorted(measured_fields):
        entry = sources.get(fid)
        if not isinstance(entry, dict):
            raise ValueError(f"{error_prefix}_nuclear_source_unbound")
        try:
            for part in table_parts(entry["table"]):
                yield fid, entry, part
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{error_prefix}_nuclear_source_invalid") from None


def _nuclear_rows(nuclear, snapshot, gate, measured_fields, *, ids,
                  value_key="gfp_mean", saturation_key="gfp_saturated", error_prefix="gfp_gate",
                  include_excluded=False):
    """Validated raw GFP means per (field, nucleus) from the bound nuclear tables."""
    if not isinstance(nuclear, dict) or nuclear.get("binding") not in ("same_revision", "parent_nucleus"):
        raise ValueError(f"{error_prefix}_nuclear_source_unbound")
    sources = nuclear.get("fields") or {}
    rows: dict[tuple[str, int], dict[str, Any]] = {}
    excluded_fields: set[str] = set()
    records: dict[str, dict[str, Any]] = {}
    for fid, entry, table in _nuclear_tables(sources, measured_fields, error_prefix):
        if (table.field_id != fid or table.region_set.mask_revision_id != entry.get("mask_revision_id")
                or table.mask_sha256 != entry.get("mask_sha256")
                or image_content(entry.get("image_info") or {}) != image_content(snapshot[fid].get("image_info") or {})
                or (table.region_set.source not in ("manual", "cellpose_cell") or table.region_set.region_set_id != "cell"
                    if getattr(gate, "unit", "nucleus") == "cell_roi" else table.region_set.source != "stardist_nuclear")):
            raise ValueError(f"{error_prefix}_nuclear_identity_mismatch")
        try:
            require_region_metric(getattr(table, "measurement", None),
                                  "mean_corrected" if getattr(gate, "values", "raw") == "corrected" else "mean")
        except ValueError:
            raise ValueError(f"{error_prefix}_intensity_not_measured") from None
        channel_id = ids[fid]
        declared = _channel(snapshot[fid].get("image_info"), channel_id)
        provenance = next((item for item in table.channel_provenance if item.channel.channel_id == channel_id), None)
        if declared is None or provenance is None or provenance.channel.model_dump(mode="json") != declared:
            raise ValueError(f"{error_prefix}_channel_unknown")
        exclusions = entry.get("exclusions") or []
        if any(item.get("field_id") != fid for item in exclusions):
            raise ValueError(f"{error_prefix}_nuclear_source_invalid")
        if any(item.get("region_id") is None for item in exclusions):
            excluded_fields.add(fid)
        excluded = {item.get("region_id") for item in exclusions}
        for row in table.rows:
            if row.channel_id != channel_id:
                continue
            if (row.field_id != fid or row.mask_revision_id != table.region_set.mask_revision_id
                    or row.region_id <= 0 or (fid, row.region_id) in rows):
                raise ValueError(f"{error_prefix}_nuclear_identity_mismatch")
            if row.region_id in excluded and not include_excluded:
                continue
            value = row.mean_corrected if getattr(gate, "values", "raw") == "corrected" else row.mean
            rows[fid, row.region_id] = {"field_id": fid, "region_id": row.region_id, "area_px": row.area_px,
                                        value_key: None if value is None or not math.isfinite(value) else float(value),
                                        saturation_key: saturated(row)}
            if include_excluded:
                reason = next((item["reason"] for item in exclusions if item.get("region_id") is None), None)
                reason = reason or next((item["reason"] for item in exclusions if item.get("region_id") == row.region_id), None)
                rows[fid, row.region_id].update(
                    channel_excluded=reason is not None, exclusion_reason=reason,
                    channel_missing_reason=getattr(row, "correction_missing_reason" if gate.values == "corrected"
                                                   else "intensity_missing_reason", None))
        records[fid] = {"revision_id": entry.get("revision_id"), "mask_revision_id": entry.get("mask_revision_id"),
                        "mask_sha256": entry.get("mask_sha256"),
                        "excluded_nuclei": sorted(i for i in excluded if i is not None)}
        if entry.get("report_sha256") is not None:
            records[fid]["report_sha256"] = entry["report_sha256"]
    return rows, excluded_fields, records


def mixed_value_types(nuclear, ids, groups):
    """What a record says when fields that share a threshold hold different types of numbers, such as controls of 16 bits and
    fractions: their values can lie on different scales, and the threshold then means something else in each of them."""
    types: dict[str | None, set[str]] = defaultdict(set)
    for fid, group in groups.items():
        types[group].update(image_type(item["dtype"], nuclear["fields"][fid].get("image_info"), ids[fid])
                            for item in nuclear["fields"][fid]["table"]["channel_provenance"]
                            if item["channel"]["channel_id"] == ids[fid])
    return {"value_types_differ": True} if any(map(types_differ, types.values())) else {}


def threshold_types(record, sources, report, snapshot):
    """The type of numbers of every image in the colour of a threshold that was given by hand: it is one number, and has one meaning
    where the images that are compared have one type. None for a threshold that was calculated from the images: it depends on
    all that share it, whether they are compared or not."""
    gate = record["filter"]
    if gate.get("method") != "manual" or not types_of_images():
        return None
    ids = ids_of(report, gate.get("channel_id") or gate.get("gfp_channel_id"), snapshot)
    return {field["field_id"]: image_type(item["dtype"], field.get("image_info"), item["channel"]["channel_id"]) for field in sources
            for item in field["channel_provenance"] if item["channel"]["channel_id"] == ids.get(field["field_id"])}


def apply_gfp_gate(observations, snapshot, gate, nuclear, *, failed_fields=(), field_exclusions=(),
                   exact_nuclear_area=None, smaller_than_nucleus=None, ids=None):
    """Mark each observation with its gate outcome; return ``(observations, record)``.

    ``exact_nuclear_area`` maps (field, nucleus) to the nucleus area recorded by the
    measured source (compartment summary); ``smaller_than_nucleus`` maps (field,
    nucleus) to a nucleoplasm region area that must be strictly inside its parent.
    ``ids``: what the channel of the gate is called in every image, where they do not all call it the same.
    """
    gate = GFP_FILTER.validate_python(gate)
    exploratory = isinstance(gate, ExploratoryGfpGateFilter)
    controls = set(gate.control_field_ids)
    if controls - set(snapshot):
        raise ValueError("gfp_gate_unknown_control_field")
    failed, field_excluded = set(failed_fields), set(field_exclusions)
    if controls & (failed | field_excluded):
        raise ValueError("gfp_gate_control_field_excluded")
    measured = set(snapshot) - failed
    ids = {fid: (ids or {}).get(fid) or gate.gfp_channel_id for fid in snapshot}
    rows, nuclear_excluded_fields, source_records = _nuclear_rows(nuclear, snapshot, gate, measured, ids=ids)
    if controls & nuclear_excluded_fields:
        raise ValueError("gfp_gate_control_field_excluded")
    dates = {}
    for fid in measured:
        date = acquisition_dates({fid: snapshot[fid]})[fid]
        if (not isinstance(date, str) or not date.strip()) and not (exploratory and gate.method == "manual"):
            raise ValueError("gfp_gate_acquisition_date_required")
        dates[fid] = date
    eligible = measured - field_excluded - nuclear_excluded_fields
    gate_rows = [{**row, "acquisition_date": dates[row["field_id"]], "control": row["field_id"] in controls}
                 for _, row in sorted(rows.items()) if row["field_id"] in eligible]
    thresholds = exploratory_thresholds(gate_rows, gate.method, gate.threshold) if exploratory else control_thresholds(gate_rows, gate.percentile)
    classified = apply_exploratory_gate(gate_rows, thresholds) if exploratory else apply_control_gate(gate_rows, thresholds)
    gated = {(row["field_id"], row["region_id"]): row for row in classified}
    marked = []
    for item in observations:
        fid = item["field_id"]
        nid = item.get("nucleus_id", item.get("region_id"))
        if type(nid) is not int:
            raise ValueError("gfp_gate_nuclear_identity_mismatch")
        row = gated.get((fid, nid))
        if row is None and not item["excluded"]:
            # Every unexcluded measured nucleus must exist in the bound nuclear table.
            raise ValueError("gfp_gate_nuclear_identity_mismatch")
        if row is not None:
            area = (exact_nuclear_area or {}).get((fid, nid))
            if area is not None and area != row["area_px"]:
                raise ValueError("gfp_gate_nuclear_identity_mismatch")
            inner = (smaller_than_nucleus or {}).get((fid, nid))
            if inner is not None and not 0 < inner < row["area_px"]:
                raise ValueError("gfp_gate_nuclear_identity_mismatch")
        control = fid in controls
        if row is None:
            values = {"gfp_mean": None, "gfp_gate_threshold": None,
                      "gfp_gate_reason": "negative_control" if control else "nucleus_excluded", "gfp_positive": False}
        else:
            values = {key: row[key] for key in ("gfp_mean", "gfp_gate_threshold", "gfp_gate_reason", "gfp_positive")}
        keep = (values["gfp_positive"] if gate.keep == "positive"
                else values["gfp_gate_reason"] in ("within_control_range", "at_or_below_exploratory_threshold"))
        marked.append({**item, **values, "gfp_control_field": control,
                       "gate_selected": bool(keep) and not control and row is not None})
    manual = exploratory and gate.method == "manual"
    return marked, {**_record(gate, thresholds, gate_rows, gated, marked, dates, controls, nuclear["binding"], source_records, snapshot, ids),
                    **mixed_value_types(nuclear, ids, {fid: None if manual else dates[fid] for fid in eligible})}


def _record(gate, thresholds, gate_rows, gated, marked, dates, controls, binding, sources, snapshot, ids):
    if isinstance(gate, ExploratoryGfpGateFilter):
        return {"filter_version": gate.version, "gate_protocol": gate.gate_protocol,
                "filter": gate.model_dump(mode="json"), "values": gate.values,
                "object_unit": gate.unit,
                "statistic": f"arithmetic mean of {gate.values} GFP intensity within each adopted {'cell ROI' if gate.unit == 'cell_roi' else 'nucleus'}",
                "threshold_rule": "nuclear mean strictly greater than recorded threshold; equality is negative",
                "thresholds": thresholds, "nuclear_binding": binding, "nuclear_sources": sources,
                "control_field_ids": [], "dates": thresholds["dates"],
                "saturated_gfp_nuclei": sum(bool(row.get("gfp_saturated")) for row in gate_rows), **unknown_among(gate_rows, "gfp_saturated"),
                "nuclei": dict(sorted(Counter(row["gfp_gate_reason"] for row in gated.values()).items())),
                "observations": len(marked), "kept_observations": sum(row["gate_selected"] for row in marked),
                "by_field": [{"field_id": fid, "acquisition_date": dates[fid], "role": "measured",
                              "kept_observations": sum(row["gate_selected"] for row in marked if row["field_id"] == fid)}
                             for fid in sorted(dates)]}
    control_fields = defaultdict(list)
    for fid in sorted(controls):
        control_fields[dates[fid]].append(fid)
    reasons = Counter(row["gfp_gate_reason"] for row in gated.values())
    by_field = []
    for fid in sorted(dates):
        rows = [row for row in gated.values() if row["field_id"] == fid]
        observed = [row for row in marked if row["field_id"] == fid]
        by_field.append({"field_id": fid, "role": "negative_control" if fid in controls else "measured",
                         "acquisition_date": dates[fid], "threshold": thresholds["dates"].get(dates[fid], {}).get("threshold"),
                         "nuclei": len(rows), "reasons": dict(sorted(Counter(r["gfp_gate_reason"] for r in rows).items())),
                         "observations": len(observed), "kept_observations": sum(r["gate_selected"] for r in observed)})
    channel = _channel(snapshot[sorted(dates)[0]].get("image_info"), ids[sorted(dates)[0]]) if dates else None
    return {
        "filter_version": FILTER_VERSION, "gate_protocol": PROTOCOL, "filter": gate.model_dump(mode="json"),
        "gfp_channel": channel, "values": "raw",
        "statistic": "arithmetic mean of raw original GFP pixels within each adopted nucleus",
        "threshold_rule": (f"{gate.percentile:g}th percentile (linear interpolation) of control-nucleus GFP means "
                           "per acquisition date; a nucleus is positive when its mean is strictly greater"),
        "minimum_control_nuclei": MINIMUM_CONTROL_NUCLEI, "nuclear_binding": binding, "nuclear_sources": sources,
        "control_field_ids": sorted(controls),
        "dates": {date: {**value, "control_field_ids": control_fields.get(date, [])}
                  for date, value in thresholds["dates"].items()},
        "nuclei": dict(sorted(reasons.items())),
        "saturated_gfp_nuclei": sum(bool(row.get("gfp_saturated")) for row in gate_rows), **unknown_among(gate_rows, "gfp_saturated"),
        "observations": len(marked), "kept_observations": sum(row["gate_selected"] for row in marked),
        "by_field": by_field,
    }


def gate_source_observations(report, recipe, snapshot, selection, observations, failed, summaries=None, nuclear=None):
    """Bind the measured selection to nuclei and apply its GFP filter."""
    if getattr(gate_of(selection), "gate_protocol", None) == "channel-gate/1.0.0":
        from .channel_selection import gate_source_observations as channel_source
        return channel_source(report, recipe, snapshot, selection, observations, failed, summaries, nuclear)
    binding = binding_kind(recipe)
    if outlines_cells(recipe) != (getattr(gate_of(selection), "unit", "nucleus") == "cell_roi"):
        raise ValueError("gfp_gate_nuclear_source_invalid")
    if report.get("recipe") != recipe:
        raise ValueError("gfp_gate_nuclear_source_unbound")
    if nuclear is None:
        if binding != "same_revision":
            raise ValueError("gfp_gate_nuclear_source_unbound")
        nuclear = same_revision_nuclear_source(report, snapshot)
    if not isinstance(nuclear, dict) or nuclear.get("binding") != binding:
        raise ValueError("gfp_gate_nuclear_source_unbound")
    exclusions = report.get("exclusions", [])
    if scope := report.get(GATED):
        # Who counts is decided in all images with the colour of the gate, also those without the colour that is measured.
        if binding == "same_revision":
            nuclear = same_revision_nuclear_source(scope[0], scope[1]["field_snapshot"])
        exclusions, snapshot, failed = scope[0].get("exclusions", []), scope[1]["field_snapshot"], scope[0].get("excluded_failed_fields", [])
    exact, inner = {}, {}
    if selection.source == "compartment-summary":
        for fid, document in (summaries or {}).items():
            table = next(iter(document["channels"].values()))
            exact.update({(fid, row["nucleus_id"]): row["nucleus_area_px"] for row in table["rows"]})
    elif binding == "parent_nucleus":
        for fid, table in report["field_tables"].items():
            inner.update({(fid, row["region_id"]): row["area_px"] for row in table["rows"]})
    field_exclusions = {row["field_id"] for row in exclusions if row.get("region_id") is None}
    gate = gate_of(selection)
    return apply_gfp_gate(observations, snapshot, gate, nuclear, ids=ids_of(report, gate.gfp_channel_id, snapshot),
                          failed_fields=[row["field_id"] for row in failed], field_exclusions=field_exclusions,
                          exact_nuclear_area=exact, smaller_than_nucleus=inner)


def finish_gated_description(result, record):
    """Record the gate in a per-field description; control fields are labelled, not compared."""
    if gate_record_key(record) == "channel_gate":
        from .channel_selection import finish_gated_description as channel_finish
        return channel_finish(result, record)
    controls = set(record["control_field_ids"])
    result["selection"]["gfp_gate"] = record
    for rows in (result["field_summary"], result["selection"]["by_field"]):
        for row in rows:
            if row["field_id"] in controls:
                row["status"] = "gfp_negative_control"
    result["warnings"].extend(gate_warnings(record))
    return result


def gate_warnings(record):
    if gate_record_key(record) == "channel_gate":
        from .channel_selection import gate_warnings as channel_warnings
        return channel_warnings(record)
    warnings = ["gfp_gated_subset_selected_by_expression_level_not_randomized"]
    if record["filter_version"] == "1.1.0":
        warnings.append("gfp_exploratory_threshold_without_negative_control")
        if any(item.get("threshold") is None for item in record["dates"].values()):
            warnings.append("gfp_gate_unclassified_nuclei_not_selected")
        return warnings + _value_warnings(record)
    compared = {row["acquisition_date"] for row in record["by_field"] if row["role"] == "measured"}
    if any(record["dates"].get(date, {}).get("threshold") is None for date in compared):
        warnings.append("gfp_gate_dates_without_control_threshold_unselected")
    return warnings + _value_warnings(record)


def _value_warnings(record):
    return [*(["gfp_gate_saturated_gfp_nuclei_present"] if record["saturated_gfp_nuclei"] else []),
            *(["gfp_gate_saturation_unknown"] if record.get("saturation_unknown_nuclei") else []),
            *(["gfp_gate_value_types_differ"] if record.get("value_types_differ") else [])]


def recorded_gate_lines(selection, *, types=True):
    """Methods/caption lines for a saved result ``selection``; empty when ungated. ``types``: also that fields which share a threshold hold
    different types of numbers, where nothing else says so."""
    from .channel_selection import methods_sentences as channel_methods
    channel, gfp = (selection or {}).get("channel_gate"), (selection or {}).get("gfp_gate")
    lines = channel_methods(channel) if channel is not None else [] if gfp is None else methods_sentences(gfp)
    if types and (channel or gfp or {}).get("value_types_differ"):
        lines = [*lines, "Fields that share a threshold hold different types of numbers, whose scales can differ: above and below "
                 "the threshold can mean something else in each of them."]
    return lines


def methods_sentences(record):
    """English Methods / caption text recorded from the saved gate."""
    gate = record["filter"]
    if record.get("purpose") == "field_positivity":
        method = gate.get("method", "negative_control")
        thresholds = "; ".join(f"{date or 'unknown date'}: {value['threshold'] if value['threshold'] is not None else value.get('missing_reason')}"
                               for date, value in sorted(record["dates"].items()))
        return [f"Field positivity used the recorded GFP gate {record['gate_protocol']}, filter {record['filter_version']}, "
                f"channel {gate['gfp_channel_id']} ({gate.get('values', 'raw')} nuclear means), method {method}. Thresholds: {thresholds}.",
                "Positive means were strictly greater than the threshold; equality was negative. The denominator was all evaluable positive and negative nuclei before subset selection. Unclassified, excluded and control nuclei were outside the denominator.",
                "Control fields supplied thresholds only and were not compared. Corrected means never fell back to raw values."]
    if record["filter_version"] == "1.1.0":
        objects = "adopted cell ROIs" if gate.get("unit") == "cell_roi" else "nuclei"
        intensity_unit = "per-cell-ROI" if gate.get("unit") == "cell_roi" else "per-nucleus"
        method = "a researcher-specified threshold" if gate["method"] == "manual" else "Otsu thresholding of object means per acquisition date (256 histogram bins)"
        thresholds = "; ".join(f"{date or 'unknown date'}: {value['threshold'] if value['threshold'] is not None else value.get('missing_reason')}"
                               for date, value in sorted(record["dates"].items()))
        return [f"GFP gate filter 1.1.0 with protocol {record['gate_protocol']}; only GFP-{gate['keep']} {objects} were analysed.",
                f"GFP was the {intensity_unit} arithmetic mean of {gate['values']} channel {gate['gfp_channel_id']} intensities within adopted masks, bound by exact object identity.",
                f"This exploratory selection used {method}, without a negative-control reference. Thresholds: {thresholds}.",
                "An object was positive only when its mean was strictly greater than the threshold; equality was negative. Missing intensities or thresholds remained unclassified and were not selected. Corrected intensities never fell back to raw values.",
                f"Of {record['observations']} observations, {record['kept_observations']} were kept. GFP was a selection variable, not a denominator."]
    channel = record.get("gfp_channel") or {}
    kept = "GFP-positive" if gate["keep"] == "positive" else "GFP-negative (within the control range)"
    dates = "; ".join(
        f"{date}: threshold {('%.8g' % value['threshold']) if value['threshold'] is not None else 'not defined'} "
        f"from {value['control_nuclei']} control nuclei"
        + (f" ({value['missing_reason']})" if value.get("missing_reason") else "")
        for date, value in sorted(record["dates"].items()))
    return [
        f"Nucleus filter: GFP gate filter {record['filter_version']} with protocol {record['gate_protocol']}. "
        f"Only {kept} nuclei were analysed.",
        f"GFP was the per-nucleus arithmetic mean of raw original pixels of channel {gate['gfp_channel_id']} "
        f"(label {channel.get('label') or 'not recorded'}; declared stain {channel.get('stain') or 'not recorded'}) "
        f"within the adopted nuclear masks ({record['nuclear_binding'].replace('_', ' ')} binding by exact nucleus identity).",
        f"For each acquisition date, the threshold was the {gate['percentile']:g}th percentile (linear interpolation) of the "
        "GFP means of nuclei in the researcher-designated negative-control fields "
        f"({', '.join(record['control_field_ids'])}); a nucleus was positive when its mean was strictly greater. "
        f"Dates with fewer than {record['minimum_control_nuclei']} control nuclei had no threshold and their nuclei were not selected.",
        f"Thresholds: {dates}.",
        f"Control fields supplied thresholds only and were not compared. Of {record['observations']} measured observations, "
        f"{record['kept_observations']} were kept; the rest remain in the ledgers with their gate reason. "
        "The percentile was the researcher's recorded choice and was not tuned to the outcome. GFP was a selection, not a denominator.",
    ]
