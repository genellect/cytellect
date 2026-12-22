"""Strict import of measured numerical assays; no instrument-specific inference."""
import csv
import io
import math
from typing import Any

from .statistics import analyze

REQUIRED = {"condition", "experimental_unit", "sample", "field_id", "acquisition_date", "value"}
OPTIONAL = {"pair", "repeat_length", "unit", "assay"}


def parse_numeric_csv(content: bytes, *, mode: str = "experimental-unit"):
    if mode not in ("experimental-unit", "descriptive"):
        raise ValueError("numeric_csv_import_mode_invalid")
    if len(content) > 8 * 1024 * 1024:
        raise ValueError("numeric_csv_too_large")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("numeric_csv_requires_utf8") from exc
    reader = csv.DictReader(io.StringIO(text), strict=True)
    names = reader.fieldnames or []
    required = REQUIRED if mode == "experimental-unit" else {"field_id", "value"}
    if len(names) != len(set(names)) or not required.issubset(names) or set(names) - REQUIRED - OPTIONAL:
        raise ValueError("numeric_csv_columns_invalid")
    rows: list[dict[str, Any]] = []
    field_metadata: dict[str, tuple] = {}
    try:
        for raw in reader:
            if len(rows) >= 100000 or None in raw or any(value is None for value in raw.values()):
                raise ValueError("numeric_csv_rows_invalid")
            row = {key: value.strip() for key, value in raw.items()}
            for key in required - {"value"}:
                if not row[key] or len(row[key]) > 80:
                    raise ValueError("numeric_csv_metadata_invalid")
            for key in REQUIRED - required:
                if len(row.get(key, "")) > 80:
                    raise ValueError("numeric_csv_metadata_invalid")
                row[key] = row.get(key) or None
            for key in OPTIONAL & set(row):
                if len(row[key]) > 120:
                    raise ValueError("numeric_csv_metadata_invalid")
            try:
                value = float(row["value"])
                length = float(row["repeat_length"]) if row.get("repeat_length") else None
            except ValueError as exc:
                raise ValueError("numeric_csv_nonfinite_value") from exc
            if not math.isfinite(value) or (length is not None and (not math.isfinite(length) or length < 0)):
                raise ValueError("numeric_csv_nonfinite_value")
            row.update(value=value, repeat_length=length, pair=row.get("pair") or None,
                       excluded=False, gfp_positive=True)
            field_identity = tuple(row[key] for key in ("condition", "experimental_unit", "sample", "acquisition_date", "pair"))
            if row["field_id"] in field_metadata and field_metadata[row["field_id"]] != field_identity:
                raise ValueError("inconsistent_field_metadata")
            field_metadata[row["field_id"]] = field_identity
            rows.append(row)
    except csv.Error as exc:
        raise ValueError("numeric_csv_malformed") from exc
    if not rows:
        raise ValueError("numeric_csv_empty")
    units = {row.get("unit", "") for row in rows}
    assays = {row.get("assay", "") for row in rows}
    if len(units) != 1 or len(assays) != 1:
        raise ValueError("numeric_csv_single_assay_and_unit_required")
    metadata = {"unit": next(iter(units)), "assay": next(iter(assays)), "row_count": len(rows),
                "conditions": sorted({row["condition"] for row in rows if row["condition"]}),
                "kind": "measured-numerical-assay"}
    if mode == "descriptive":
        metadata["import_mode"] = mode
    return {"rows": rows, "metadata": metadata}


def comparison_columns(request) -> set[str]:
    """The columns a comparison needs. A date the table does not hold is missing, not a reason to stop (#337); requests
    saved before that needed one."""
    return REQUIRED - ({"value", "acquisition_date"} if getattr(request, "runs", None) is not None else {"value"})


def paired_runs(rows) -> bool:
    """Whether the table itself pairs the groups: one unit of every group in every pair, each unit in one pair."""
    units: dict[tuple[str, str], set[str]] = {}
    for row in rows:
        if not all(isinstance(row.get(key), str) and row[key].strip() for key in ("condition", "experimental_unit", "pair")):
            return False
        units.setdefault((row["pair"], row["condition"]), set()).add(row["experimental_unit"])
    pairs, groups = {pair for pair, _ in units}, {group for _, group in units}
    return (len(groups) > 1 and set(units) == {(pair, group) for pair in pairs for group in groups}
            and all(len(value) == 1 for value in units.values()))


def table_design(rows) -> dict[str, Any]:
    """What the table's own columns say about a comparison: its groups with their units, whether they are paired, and the
    dates. ``comparable``: every row names its group, unit and sample, so the groups can be described at once."""
    named = all(isinstance(row.get(key), str) and row[key].strip() for row in rows for key in ("condition", "experimental_unit", "sample"))
    units: dict[str, set[str]] = {}
    for row in rows if named else ():
        units.setdefault(row["condition"], set()).add(row["experimental_unit"])
    paired = named and paired_runs(rows)
    return {"comparable": named and len(units) > 1, "paired": paired,
            "units": {group: sorted(values) for group, values in sorted(units.items())},
            "runs": sorted({row["pair"] for row in rows}) if paired else [],
            "dates": sorted({row["acquisition_date"] for row in rows if row.get("acquisition_date")}),
            "undated_rows": sum(not row.get("acquisition_date") for row in rows)}


def analyze_numeric(rows, request):
    if request.mode != "experimental-unit" or request.metric != "value":
        raise ValueError("numeric_assay_requires_experimental_unit_value")
    if request.plot.kind == "scatter":
        raise ValueError("numeric_assay_has_no_gfp_scatter")
    if any(not isinstance(row.get(key), str) or not row[key].strip()
           for row in rows for key in comparison_columns(request)):
        raise ValueError("numeric_csv_metadata_invalid")
    if (getattr(request, "sensitivity_gfp_thresholds", []) or getattr(request, "sensitivity_complete_dates", False)
            or getattr(request, "sensitivity_legacy_high_regions", [])
            or getattr(request, "sensitivity_region_revision_ids", [])):
        raise ValueError("numeric_assay_image_sensitivities_not_applicable")
    result = analyze(rows, request)
    result["source_kind"] = "measured-numerical-assay"
    result["unit"] = rows[0].get("unit", "")
    result["assay"] = rows[0].get("assay", "")
    for count in result["counts"]:
        count["observations"] = count.pop("cells")
    return result
