"""Region comparison 3.0.0 over saved measurements: from the cells of every image to the test and the lines beside it.

The groups and the independent experiments (or animals) are those the saved experiment gives the images
(``condition``, ``experimental_unit``; ``pair`` names an experiment or animal that holds several groups). What was done
with every cell and image stays in the ledgers of the result; nothing is refused for its values, its settings or its
number of experiments. The arithmetic is in experiment_comparison.py; the definitions are in docs/methods.md.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from .acquisition_record import acquisition_dates, compare_settings, pixel_sizes
from .common_statistics_contracts import RegionComparisonRequestV3, RegionComparisonResultV3
from .comparison_estimates import comparison_estimates
from .compartment_review import compartment_missing_summary
from .descriptive import _finite
from .descriptive_contracts import NUCLEAR_SHAPE_METRICS, CompartmentMissingSummary
from .experiment_comparison import AGGREGATION, FAMILY, VERSION, Unit, compare_units, full_blocks, unit_value
from .gfp_selection import gate_record_key, gate_warnings
from .group_comparison_contracts import metric_scale
from .nuclear_features import reads_no_stain, samples_space
from .region_source import source_fingerprint

# A cell cut by the edge of the image is too small: its size, its shape, its total brightness and what is added up in it
# are wrong. Its mean brightness is not, and it still counts as a cell.
CUT_BY_EDGE = frozenset({"area_px", "area_um2", "integrated", "integrated_corrected", *NUCLEAR_SHAPE_METRICS, "nucleolar_count",
                         "nucleolar_area_px", "nucleolar_area_um2"})
UNIT_WORDS = {"run": "independent experiment", "animal": "animal"}
SETTINGS, PIXELS = "acquisition_settings_differ", "acquisition_pixel_sizes_differ"


def _parts(row: Mapping[str, Any], metric: str, summary: Mapping[str, Any] | None) -> tuple[float, float]:
    """What an observation adds to the sum of its experiment, and to what the sum is divided by."""
    if summary is None:
        return float(row["value"]), 1.0
    if metric == "nucleus_count":
        return float(summary["nucleus_count"]), 1.0
    if metric == "nucleus_density_per_mm2":
        return float(summary["nucleus_count"]), float(summary["field_area_mm2"])
    return float(summary["positive_count"]), 1.0 if metric == "positive_count" else float(summary["evaluable_count"])


def _ledgers(snapshot, observations, report, request, sources, control_fields, gate_kind):
    """Every image and every observation with what became of it, and the units they make."""
    metric = request.selection.metric
    excluded = {row["field_id"]: row["reason"] for row in report.get("exclusions", []) if row.get("region_id") is None}
    excluded.update({row["field_id"]: row["reason"] for row in report.get("excluded_failed_fields", [])})
    cut = {(fid, row["region_id"]) for fid, table in report.get("field_tables", {}).items() for row in table["rows"]
           if row.get("touches_border")} if metric in CUT_BY_EDGE else set()
    summaries = {source["field_id"]: source["field_summary"] for source in sources if "field_summary" in source}
    controls, images = set(control_fields or ()), {}
    named = {own.get("condition") for field in snapshot.values() if (own := field.get("metadata") or {}).get("experimental_unit")}
    units: dict[tuple[str, str], dict[str, Any]] = {}
    for fid, field in sorted(snapshot.items()):
        own = field.get("metadata") or {}
        group = own.get("condition")
        # Images that nothing divides into experiments are one experiment. One that is not known beside others that are
        # would only be guessed to be a further experiment: its image is not used.
        unit: str = own.get("experimental_unit") or ("" if group in named else "1")
        image = {"field_id": fid, "condition": group, "sample": own.get("sample"), "experimental_unit": unit, "pair": own.get("pair"),
                 "acquisition_date": own.get("acquisition_date"), "in_scope": group in request.conditions,
                 "explicitly_excluded": fid in excluded, "exclusion_reason": excluded.get(fid)}
        if control_fields is not None:
            image[f"{gate_kind}_negative_control"] = fid in controls
        images[fid] = image
        if not image["in_scope"] or fid in controls or not unit:
            continue
        record = units.setdefault((str(group), unit), {"condition": group, "experimental_unit": unit, "pair": own.get("pair"),
                                                  "field_ids": [], "excluded_fields": [], "selected_observations": 0})
        if record["pair"] != own.get("pair"):
            raise ValueError("inconsistent_pair_identity_for_shared_unit")
        record["field_ids"].append(fid)
        if fid in excluded:
            record["excluded_fields"].append(fid)
    selected, missing, ledger = [], [], []
    counts: Counter[str] = Counter()
    by_image: dict[str, Counter[str]] = defaultdict(Counter)
    for row in observations:
        fid, value, image = row["field_id"], _finite(row["value"]), images[row["field_id"]]
        if fid in controls:
            state = f"{gate_kind}_negative_control"
        elif not image["in_scope"]:
            state = "out_of_scope"
        elif not image["experimental_unit"]:
            state = "experiment_unknown"
        elif row["excluded"]:
            state = "excluded"
        elif control_fields is not None and row["gate_selected"] is not True:
            state = f"{gate_kind}_gate_unselected"
        elif (fid, row["region_id"]) in cut:
            state = "cut_by_image_edge"
        else:
            state = "missing" if value is None else "selected"
        entry = {**row, "experimental_unit": image["experimental_unit"], "value": value, "selection_status": state}
        ledger.append(entry)
        counts[state] += 1
        by_image[fid][state] += 1
        if state == "selected":
            part, whole = _parts(row, metric, summaries.get(fid))
            selected.append({**entry, "part": part, "whole": whole})
            units[image["condition"], image["experimental_unit"]]["selected_observations"] += 1
        elif state == "missing":
            missing.append({"observation_id": row["observation_id"], "field_id": fid, "reason": row.get("missing_reason") or "metric_unavailable"})
    if not selected:
        raise ValueError("no_valid_selected_measurements")
    for fid, image in images.items():
        own = by_image[fid]
        image.update(input_observations=sum(own.values()), selected_observations=own["selected"], excluded_observations=own["excluded"],
                     missing_observations=own["missing"], cut_observations=own["cut_by_image_edge"],
                     status=("negative_control" if fid in controls else "out_of_scope" if not image["in_scope"] else "experiment_unknown"
                             if not image["experimental_unit"] else "excluded" if image["explicitly_excluded"] else "no_regions" if not own else "selected" if own["selected"] else "no_selected_values"))
    for record in units.values():
        record["status"] = ("selected" if record["selected_observations"] else "excluded"
                            if set(record["field_ids"]) == set(record["excluded_fields"]) else "no_values")
    return list(images.values()), list(units.values()), selected, ledger, missing, dict(counts)


def _apart(classes: Mapping[str, int], images: Mapping[str, set[str]]) -> str:
    """Whether groups were taken alike, by the class (the recorded value) of each image: ``same`` classes in every group,
    ``mixed`` when some are shared, ``different`` when two groups share none. Images without a record say nothing."""
    held = [{classes[fid] for fid in own if fid in classes} for own in images.values()]
    held = [own for own in held if own]
    if any(not first & second for first in held for second in held):
        return "different"
    return "mixed" if len({frozenset(own) for own in held}) > 1 else "same"


def _settings_apart(infos, channel: str, storage, images: Mapping[str, set[str]]) -> str:
    """The same over every recorded setting of the stain and over how the values are stored."""
    used = {fid for own in images.values() for fid in own}
    found = [_apart({fid: index for index, dtype in enumerate(sorted(set(storage.values()))) for fid in used if storage.get(fid) == dtype}, images)]
    for item in compare_settings({fid: infos[fid] for fid in sorted(used)}, [channel])["differences"]:
        found.append(_apart({fid: index for index, value in enumerate(item["values"]) for fid in value["field_ids"]}, images))
    return "different" if "different" in found else "mixed" if "mixed" in found else "same"


def _by_group(rows: Iterable[Mapping[str, Any]]) -> dict[str, set[str]]:
    images: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        images[row["condition"]].add(row["field_id"])
    return images


def _acquisition(sources, snapshot, selected, request, units: list[Unit]):
    """What the files record about the images used, the experiments in which the groups were taken differently, and
    whether that leaves a difference in brightness any meaning."""
    metric, selection = request.selection.metric, request.selection
    positivity = getattr(selection, "positivity", None)
    channel = (getattr(positivity, "channel_id", None) or getattr(positivity, "gfp_channel_id", None) if positivity is not None
               else getattr(selection, "channel_id", None))
    brightness = positivity is not None or not reads_no_stain(metric)
    used = sorted({row["field_id"] for row in selected})
    infos = {fid: snapshot[fid].get("image_info") or {} for fid in used}
    sizes, settings, blocker, notes = pixel_sizes(infos), None, None, []
    acquisition: dict[str, Any] = {
        "review": {"basis": "file-records", "version": "acquisition-record/1.0.0"}, "field_batches": acquisition_dates({fid: snapshot[fid] for fid in used}),
        "machine_verified_acquisition_equivalence": False, "units_with_other_settings": [], "test_withheld": [],
        "note": "Settings read from the image files; no intensity normalization or batch adjustment."}
    if channel is not None and brightness:
        settings = compare_settings(infos, [channel])
        storage = {field["field_id"]: next((item["dtype"] for item in field["channel_provenance"] if item["channel"]["channel_id"] == channel), "")
                   for field in sources if field["field_id"] in infos}
        groups = [group for group in request.conditions if any(unit.group == group for unit in units)]
        blocks = full_blocks(units, groups) if len(groups) > 1 else []
        if blocks:
            other = [block for block in blocks if _settings_apart(infos, channel, storage, _by_group(row for row in selected if row["pair"] == block)) != "same"]
            acquisition["units_with_other_settings"] = other
            if len(other) == len(blocks):
                blocker = "settings_differ"
            elif other:
                notes.append({"code": "settings_differ_in_units", "units": other})
        elif len(groups) > 1:
            state = _settings_apart(infos, channel, storage, _by_group(selected))
            if state == "different":
                blocker = "settings_differ"
            elif state == "mixed":
                notes.append({"code": "settings_differ"})
        if blocker:
            notes.append({"code": "settings_differ"})
            acquisition["test_withheld"].append(SETTINGS)
    if samples_space(metric) and sizes["state"] == "different":
        blocker = blocker or "pixel_sizes_differ"
        notes.append({"code": "pixel_sizes_differ"})
        acquisition["test_withheld"].append(PIXELS)
    return {**acquisition, "settings": settings, "pixel_sizes": sizes}, notes, blocker


def _values(selected):
    """One value for every image and for every experiment (or animal), each from the sums over its cells."""
    images: dict[tuple, list] = defaultdict(list)
    units: dict[tuple, list] = defaultdict(list)
    for row in selected:
        images[row["condition"], row["experimental_unit"], row.get("sample"), row["field_id"]].append(row)
        units[row["condition"], row["experimental_unit"]].append(row)
    fields = [{"condition": key[0], "experimental_unit": key[1], "sample": key[2], "field_id": key[3], "value": value}
              for key, rows in sorted(images.items(), key=lambda item: tuple(map(str, item[0]))) if (value := unit_value(rows)) is not None]
    summary = [{"condition": key[0], "experimental_unit": key[1], "pair": rows[0].get("pair"), "value": value, "observations": len(rows),
                "images": len({row["field_id"] for row in rows})}
               for key, rows in sorted(units.items()) if (value := unit_value(rows)) is not None]
    return fields, summary


def _p_value(found, request, counts, blocker) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Whether a p value is shown, and the lines that say what is missing."""
    lacking = [item for item in found["left_out"]]
    if blocker:
        return {"shown": False, "reason": blocker}, []
    if found["comparisons"] or found["omnibus"]:
        return {"shown": True}, [{"code": "groups_not_tested", "conditions": [item["condition"] for item in lacking]}] if lacking else []
    if found["reason"] == "no_variation":
        return {"shown": False, "reason": "no_variation"}, [{"code": "no_variation"}]
    if found["reason"] == "one_group":
        return {"shown": False, "reason": "one_group"}, []
    if max(counts.values(), default=0) < 2:
        return {"shown": False, "reason": "one_unit"}, [{"code": "one_unit"}]
    note = {"code": "units_needed", "conditions": [item["condition"] for item in lacking], "needed": max((item["needed"] for item in lacking), default=1)}
    return {"shown": False, "reason": "units_needed", "from_two": request.p_from > 2 and sum(count > 1 for count in counts.values()) > 1}, [note]


def analyze_experiment_comparison(report, config, request, observed):
    """``observed``: the observations of the selection with their sources (common_statistics.py), before any aggregation."""
    request = RegionComparisonRequestV3.model_validate(request)
    snapshot, observations, sources, unit_name, failed, gate = observed
    kind = "channel" if gate is not None and gate_record_key(gate) == "channel_gate" else "gfp"
    images, unit_ledger, selected, ledger, missing, selection_counts = _ledgers(
        snapshot, observations, report, request, sources, None if gate is None else gate["control_field_ids"], kind)
    fields, summary = _values(selected)
    units = [Unit(row["condition"], row["experimental_unit"], row["value"], row["pair"]) for row in summary]
    acquisition, notes, blocker = _acquisition(sources, snapshot, selected, request, units)
    found = compare_units(units, request.conditions, control=request.control, contrasts=request.contrasts, method=request.method, least=request.p_from)
    if blocker:
        found = {**found, "test": "none", "omnibus_test": None, "comparisons": [], "omnibus": None}
    counts = {group: sum(unit.group == group for unit in units) for group in request.conditions}
    p_value, lines = _p_value(found, request, counts, blocker)
    if any(row["reason"] == "calibration_unknown" for row in missing):
        notes.append({"code": "without_pixel_size", "fields": len({row["field_id"] for row in missing if row["reason"] == "calibration_unknown"})})
    if unknown := sum(row["status"] == "experiment_unknown" for row in images):
        notes.append({"code": "images_without_unit", "fields": unknown})
    metric, paired, words = request.selection.metric, found["kind"] == "paired", UNIT_WORDS[request.unit]
    amount = metric_scale(metric) == "ratio" or metric.endswith("_corrected")
    comparisons = [{**row, "percent_change": _percent_change(row["mean_a"], row["mean_b"], amount)} for row in found["comparisons"]]
    means = {group: unit_mean(units, group) for group in request.conditions if counts[group]}
    estimates = None
    if len(request.conditions) == 2 and all(counts.values()):
        control = request.control or request.conditions[0]
        other = next(group for group in request.conditions if group != control)
        of = {(str(unit.block) if paired else unit.unit, unit.group): unit.value for unit in units}
        names = [sorted(name for name, group in of if group == own) for own in (control, other)]
        # Every value of the figure stands in the estimates, or there are none (an experiment that lacks a group).
        if not paired or names[0] == names[1]:
            estimates = comparison_estimates([of[name, control] for name in names[0]], [of[name, other] for name in names[1]],
                                             control_label=control, treatment_label=other, design=found["kind"], test=found["test"],
                                             metric=metric, pairs=names[0] if paired else None)
    pairs = [[row["group_a"], row["group_b"]] for row in comparisons]
    spec = RegionComparisonRequestV3.model_validate({
        **request.model_dump(mode="json"),
        "design": {"kind": found["kind"], "units": request.unit, "unit_definition": words,
                   "pairing_basis": f"the same {words} holds the groups" if paired else None},
        "comparison_family": {"family_id": FAMILY, "kind": "planned", "contrasts": pairs} if pairs else None,
        "test": found["test"], "omnibus": found["omnibus_test"] if found["omnibus"] else None,
        "estimates": "comparison-estimates/1.0.0" if estimates is not None else None})
    channel = next((item["channel"] for item in sources[0]["channel_provenance"]
                    if item["channel"]["channel_id"] == (getattr(request.selection, "channel_id", None) or (gate or {}).get("channel_id"))), None)
    saturated = _saturated(report, request, selected)
    selection = {"input_rows": len(observations), **selection_counts, **saturated}
    if gate is not None:
        selection[gate_record_key(gate)] = gate
    states = {(row["condition"], row["experimental_unit"]): row["status"] for row in unit_ledger}
    blocks = sorted({unit.block for unit in units if unit.block is not None}) if paired else []
    unresolved = compartment_missing_summary(config, request.conditions)
    return RegionComparisonResultV3.model_validate({
        "inference_version": VERSION, "revision_id": report["revision_id"], "source_fingerprint": source_fingerprint(report, config),
        "spec": spec.model_dump(mode="json"), "metric": metric, "unit": unit_name, "region": sources[0]["region_set"], "channel": channel,
        "source_fields": sources, "source_field_ledger": images, "observation_ledger": ledger, "plot_data": selected,
        "field_summary": fields, "sample_summary": [], "unit_summary": summary, "unit_ledger": unit_ledger,
        "pair_ledger": [{"pair": block, "status": "selected", "units": {unit.group: unit.unit for unit in units if unit.block == block}} for block in blocks],
        "counts": [{"condition": group, "observations": sum(row["condition"] == group for row in selected),
                    "input_fields": sum(row["condition"] == group for row in images),
                    "selected_fields": len({row["field_id"] for row in selected if row["condition"] == group}),
                    "samples": len({row["sample"] for row in selected if row["condition"] == group and row.get("sample")}) or None,
                    "input_units": sum(own == group for own, _ in states), "experimental_units": counts[group],
                    "explicitly_excluded_units": sum(own == group and state == "excluded" for (own, _), state in states.items()),
                    "cut_observations": sum(row["cut_observations"] for row in images if row["condition"] == group),
                    "complete_pairs": len(found["full_blocks"]) if paired else None} for group in request.conditions],
        "selection": selection, "missingness": missing, "excluded_failed_fields": failed, "acquisition": acquisition,
        "changes": [{"group_a": a, "group_b": b, "mean_a": means[a], "mean_b": means[b], "percent_change": _percent_change(means[a], means[b], amount)}
                    for a, b in _wanted(request) if a in means and b in means],
        "comparisons": comparisons, "omnibus": {**found["omnibus"], "conditions": found["groups"]} if found["omnibus"] else None,
        "means": [{"condition": group, "mean": mean, "ci_low": None, "ci_high": None, "interval": "not requested"} for group, mean in means.items()],
        "method_settings": {"test": found["test"], "omnibus": found["omnibus_test"], "correction": "Holm", "family_id": FAMILY,
                            "family_size": len(pairs), "aggregation": AGGREGATION, "method": request.method, "p_from": request.p_from,
                            "left_out": found["left_out"]},
        "estimates": None if estimates is None else estimates.model_dump(mode="json"),
        "compartment_missing": None if unresolved is None else CompartmentMissingSummary.model_validate(unresolved).model_dump(mode="json"),
        "stratum": config.get("stratum"), "warnings": gate_warnings(gate) if gate is not None else [],
        "p_value": p_value, "notes": [*lines, *notes]}).model_dump(mode="json")


def _wanted(request) -> list[tuple[str, str]]:
    """The differences [a, b] that the figure is about, whether or not there are enough experiments to test them."""
    if request.contrasts is not None:
        return [(a, b) for a, b in request.contrasts]
    if request.control is not None:
        return [(group, request.control) for group in request.conditions if group != request.control]
    return [(request.conditions[1], request.conditions[0])] if len(request.conditions) == 2 else []


def _percent_change(a: float, b: float, amount: bool) -> float | None:
    return 100 * a / b - 100 if amount and a > 0 and b > 0 else None


def unit_mean(units: list[Unit], group: str) -> float:
    values = [unit.value for unit in units if unit.group == group]
    return sum(values) / len(values)


def _saturated(report, request, selected) -> dict[str, int]:
    """Cells and images whose brightest pixels were cut off by the camera or the file; they stay in the comparison."""
    channel = getattr(request.selection, "channel_id", None)
    if channel is None or reads_no_stain(request.selection.metric):
        return {}
    used = {(row["field_id"], row["region_id"]) for row in selected}
    hit = {(fid, row["region_id"]) for fid, table in report["field_tables"].items() for row in table["rows"]
           if row["channel_id"] == channel and (fid, row["region_id"]) in used
           and (row["storage_limit_fraction"] > 0 or (row["acquisition_saturation_fraction"] or 0) > 0)}
    return {"saturated_observations": len(hit), "saturated_fields": len({fid for fid, _ in hit})}
