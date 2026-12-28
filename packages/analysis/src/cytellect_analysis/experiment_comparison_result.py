"""Region comparison 3.0.0 over saved measurements: from the cells of every image to the test and the lines beside it.

The groups and the independent experiments (or animals) are those the saved experiment gives the images
(``condition``, ``experimental_unit``; ``pair`` names an experiment or animal that holds several groups). What was done
with every cell and image stays in the ledgers of the result; nothing is refused for its values, its settings or its
number of experiments. What is compared with what is decided in experiment_comparison.py, by what the files record about the
images (experiment_comparison_images.py); n, means, differences and notes are read from there. Definitions: docs/methods.md.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from typing import Any

from .acquisition_record import (
    BRIGHTNESS,
    acquisition_dates,
    compare_settings,
    imaged_area_way,
    own_type,
    pixel_size_ways,
    pixel_sizes,
    record_of,
    records_setting,
    scales_may_differ,
)
from .common_statistics_contracts import ComparisonRecord, RegionComparisonRequestV3, RegionComparisonResultV3
from .compartment_observations import LOG2
from .compartment_observations import UNITS as COMPARTMENT_METRICS
from .compartment_review import compartment_missing_summary
from .descriptive import _finite
from .descriptive_contracts import NUCLEAR_SHAPE_METRICS, CompartmentMissingSummary
from .experiment_comparison import (
    AGGREGATION,
    FAMILY,
    NO_VARIATION,
    TOO_FEW,
    VERSION,
    Difference,
    Unit,
    compare_units,
    kept,
    mean,
    near_zero,
    unit_value,
)
from .experiment_comparison_images import DAYS, DYE, PIXELS, SETTINGS, STORAGE, THRESHOLD, Taken
from .experiment_layout import UNGROUPED
from .gfp_selection import gate_record_key, gate_warnings, threshold_types
from .group_comparison_contracts import metric_scale
from .nuclear_features import reads_no_stain, samples_space
from .older_results import means_of_one_scale, types_of_images
from .one_colour import (
    colour_read,
    measured_ids,
    nuclei_in,
    of_all,
    stains_of_the_nuclei,
    under_one_id,
)
from .region_source import source_fingerprint
from .saturation import by_condition, saturated

# A cell cut by the edge of the image is too small: its size, its shape, its total brightness and what is added up in it
# are wrong. Its mean brightness is not, and it still counts as a cell.
CUT_BY_EDGE = frozenset({"area_px", "area_um2", "integrated", "integrated_corrected", *NUCLEAR_SHAPE_METRICS, "nucleolar_count",
                         "nucleolar_area_px", "nucleolar_area_um2"})
# Values that depend on the size of a pixel, beside those of ``samples_space``: everything read from the outlines of nucleoli
# but an area in µm². And counts of a whole image, which depend on how much of the sample the image shows.
IN_PIXELS = frozenset(COMPARTMENT_METRICS) - {LOG2, "nucleolar_area_um2"}
PER_IMAGE = frozenset({"nucleus_count", "positive_count"})
COUNTED = PER_IMAGE | {"nucleus_density_per_mm2", "positive_fraction"}
UNIT_WORDS = {"run": "independent experiment", "animal": "animal"}
# The one experiment of a group that nothing divides, beside groups whose experiments are named.
UNNAMED = "not named"
# Ratios of two brightnesses of one image, in which the exposure time cancels out.
WITHOUT_EXPOSURE = frozenset({LOG2, "cv_corrected"})
# The scale on which the values of a measure spread alike at every level, by what kind of number it is.
SCALE = {"ratio": "log", "difference": "log", "fraction": "arcsine", "log2": "plain"}
# How a difference that was not tested because of how its images were taken stands in the acquisition record.
WITHHELD = {THRESHOLD: "acquisition_value_types_differ", STORAGE: "acquisition_storage_differs", DYE: "acquisition_nuclear_stains_differ", SETTINGS: "acquisition_settings_differ", PIXELS: "acquisition_pixel_sizes_differ"}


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
    places = {fid: field.get("metadata") or {} for fid, field in snapshot.items()}
    named = {own.get("condition") for own in places.values() if own.get("pair") or own.get("experimental_unit")}
    # The experiments that the images of a culture name: it is one value also when only some of them do.
    pairs: dict[tuple[Any, Any], set[str]] = defaultdict(set)
    for own in places.values():
        if own.get("pair") and own.get("experimental_unit"):
            pairs[own.get("condition"), own["experimental_unit"]].add(own["pair"])
    units: dict[tuple[str, str], dict[str, Any]] = {}
    for fid, own in sorted(places.items()):
        group = own.get("condition")
        # Images that share an experiment or an animal are one unit of their group. Images that nothing divides into
        # experiments are one experiment; one that nobody assigned beside others that are would only be guessed to be a
        # further one, so it is not used. The same holds for one whose culture is said to be from several experiments.
        said = pairs.get((group, own.get("experimental_unit")), ())
        pair = own.get("pair") or (next(iter(said)) if len(said) == 1 else None)
        unit = pair or (None if said else own.get("experimental_unit") or (None if group in named else UNNAMED if named else "1"))
        image = {"field_id": fid, "condition": group, "sample": own.get("sample"), "experimental_unit": unit, "pair": pair,
                 "acquisition_date": own.get("acquisition_date"), "in_scope": group in request.conditions,
                 "explicitly_excluded": fid in excluded, "exclusion_reason": excluded.get(fid)}
        if control_fields is not None:
            image[f"{gate_kind}_negative_control"] = fid in controls
        images[fid] = image
        if not image["in_scope"] or fid in controls or unit is None:
            continue
        record = units.setdefault((str(group), unit), {"condition": group, "experimental_unit": unit, "pair": pair,
                                                  "field_ids": [], "excluded_fields": [], "selected_observations": 0})
        # The experiment can hold several groups when any of its images says so, whatever their order.
        record["pair"] = record["pair"] or pair
        record["field_ids"].append(fid)
        if fid in excluded:
            record["excluded_fields"].append(fid)
    selected, missing, ledger = [], [], []
    counts: Counter[str] = Counter()
    by_image: dict[str, Counter[str]] = defaultdict(Counter)
    for row in observations:
        fid, value, image = row["field_id"], _finite(row["value"]), images[row["field_id"]]
        summary = summaries.get(fid)
        if value is None and metric == "positive_count" and summary is not None and summary["nucleus_count"] == 0:
            value = 0.0  # An image without any nucleus holds no positive one; it counts as an image like in the number of nuclei.
        if fid in controls:
            state = f"{gate_kind}_negative_control"
        elif not image["in_scope"]:
            state = "out_of_scope"
        elif image["experimental_unit"] is None:
            state = "experiment_unknown"
        elif row["excluded"]:
            state = "excluded"
        elif control_fields is not None and row["gate_selected"] is not True:
            state = f"{gate_kind}_gate_unselected"
        elif (fid, row["region_id"]) in cut:
            state = "cut_by_image_edge"
        else:
            state = "missing" if value is None else "selected"
        entry = {**row, "experimental_unit": image["experimental_unit"], "pair": image["pair"], "value": value, "selection_status": state}
        ledger.append(entry)
        counts[state] += 1
        by_image[fid][state] += 1
        if state == "selected":
            part, whole = _parts(entry, metric, summary)
            unit_record = units[image["condition"], image["experimental_unit"]]
            selected.append({**entry, "pair": unit_record["pair"], "part": part, "whole": whole})
            unit_record["selected_observations"] += 1
        elif state == "missing":
            missing.append({"observation_id": row["observation_id"], "field_id": fid, "reason": row.get("missing_reason") or "metric_unavailable"})
    if not selected:
        raise ValueError("no_valid_selected_measurements")
    for fid, image in images.items():
        own = by_image[fid]
        image.update(input_observations=sum(own.values()), selected_observations=own["selected"], excluded_observations=own["excluded"],
                     missing_observations=own["missing"], cut_observations=own["cut_by_image_edge"],
                     status=("negative_control" if fid in controls else "out_of_scope" if not image["in_scope"] else "experiment_unknown"
                             if image["experimental_unit"] is None else "excluded" if image["explicitly_excluded"] else "no_regions" if not own
                             else "selected" if own["selected"] else "no_selected_values"))
    for record in units.values():
        record["status"] = ("selected" if record["selected_observations"] else "excluded"
                            if set(record["field_ids"]) == set(record["excluded_fields"]) else "no_values")
    return list(images.values()), list(units.values()), selected, ledger, missing, dict(counts)


def _taken(sources, snapshot, selected, request, gate, report) -> tuple[dict[str, Any], Taken]:
    """What the files record about the images shown: for the result, and for the decision what is compared with what."""
    metric, selection = request.selection.metric, request.selection
    positivity = getattr(selection, "positivity", None)
    channel = (getattr(positivity, "channel_id", None) or getattr(positivity, "gfp_channel_id", None) if positivity is not None
               else getattr(selection, "channel_id", None))
    images: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in selected:
        images[row["condition"], row["experimental_unit"]].add(row["field_id"])
    shown = sorted({fid for own in images.values() for fid in own})
    infos, dates = {fid: snapshot[fid].get("image_info") or {} for fid in shown}, acquisition_dates({fid: snapshot[fid] for fid in shown})
    record: dict[str, Any] = {
        "review": {"basis": "file-records", "version": "acquisition-record/1.0.0"}, "field_batches": dates,
        "machine_verified_acquisition_equivalence": False, "units_with_other_settings": [], "test_withheld": [], "settings": None,
        "pixel_sizes": pixel_sizes(infos), "differences": [], "note": "Settings read from the image files; no intensity normalization or batch adjustment."}
    ways: dict[str, list[Mapping[str, Any]]] = {}
    recorded: dict[str, set[str]] = {}
    exposures: dict[str, float] = {}
    if channel is not None and (positivity is not None or not reads_no_stain(metric)):
        ways[STORAGE] = [{field["field_id"]: own_type(field, channel) or "" for field in sources if field["field_id"] in infos}]
        ways[DYE] = [stains_of_the_nuclei(field for field in sources if field["field_id"] in infos)]
        infos = under_one_id(infos, sources, channel)
        if metric in BRIGHTNESS and scales_may_differ(infos.values(), channel):
            record["scales_may_differ"] = True
        record["settings"] = compare_settings(infos, [channel])
        ways[SETTINGS] = [{fid: index for index, value in enumerate(item["values"]) for fid in value["field_ids"]} for item in record["settings"]["differences"] if item["item"] != "exposure_ms"]
        if metric not in WITHOUT_EXPOSURE:
            exposures = {fid: value for fid, info in infos.items() if (value := ((record_of(info).get("channels") or {}).get(channel) or {}).get("exposure_ms"))}
        ways[DAYS] = [{fid: date for fid, date in dates.items() if date}]
        recorded[SETTINGS] = {fid for fid, info in infos.items() if records_setting(info, channel)}
    if metric in PER_IMAGE:
        ways[PIXELS] = [imaged_area_way(infos)]
    elif samples_space(metric) or metric in IN_PIXELS:
        ways[PIXELS] = [*pixel_size_ways(infos)]
        recorded[PIXELS] = set(record["pixel_sizes"]["known_field_ids"])
    by_hand = None if gate is None else threshold_types(gate, sources, report)
    return record, Taken(images, ways, recorded, raw=metric in BRIGHTNESS, exposures=exposures, threshold_types=by_hand,
                         one_threshold=by_hand is not None or not (gate or {}).get("value_types_differ"))


def _how_taken(record, found, taken) -> list[dict[str, Any]]:
    """Completes the record with what was compared and what was not, and returns the lines that this gives."""
    record["differences"], record["shifts"] = found["taken"], found["shifts"]
    record["units_with_other_settings"] = sorted({name for item in found["taken"] if item["code"] == SETTINGS + "_in_units" for name in item["units"]})
    record["test_withheld"] = [WITHHELD[code] for code in WITHHELD if code in {own.state for own in found["differences"].values()} | {found["omnibus_state"]}]
    pairs = [[*own.own.first, *own.own.second] for own in found["differences"].values() if own.own.why is None]
    if not types_of_images():
        if not all(taken.on_one_scale(pair, [STORAGE]) for pair in pairs):
            record["types_differ_between_units"] = True
    # A mean of values on different scales says nothing: these groups are drawn without one.
    elif apart := [group for group, own in found["shown"].items() if not taken.on_one_scale(own)]:
        record["without_mean"] = apart
        together = [*pairs, *([[unit for unit in found["tested"]]] if found["omnibus"] else [])]
        for code, name in ((STORAGE, "types_differ_between_units"), (DYE, "nuclear_stains_differ_between_units")):
            if any(not taken.on_one_scale(own, [code]) for own in found["shown"].values()):
                record[name] = found["kind"] == "paired" and any(not taken.on_one_scale(own, [code]) for own in together)
    notes: dict[str, dict[str, Any]] = {}
    for item in record["differences"]:
        note = notes.setdefault(item["code"], {"code": item["code"], "conditions": [], "units": []})
        note["conditions"] = [group for group in found["shown"] if group in note["conditions"] or group in item["conditions"]]
        note["units"] = sorted({*note["units"], *item["units"]})
    return list(notes.values())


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


def _wanted(request) -> list[tuple[str, str]]:
    """The differences [a, b] that the figure is about, whether or not they can be tested."""
    if request.contrasts is not None:
        return [(a, b) for a, b in request.contrasts]
    if request.control is not None:
        return [(group, request.control) for group in request.conditions if group != request.control]
    return [(request.conditions[1], request.conditions[0])] if len(request.conditions) == 2 else []


def _change(own: Difference, metric: str) -> dict[str, Any] | None:
    """The size of a difference as it is read: what the scale of the comparison says, carried back. Its interval leaves out "no
    change" exactly when P < 0.05 before the adjustment."""
    if own.estimate is None:
        return None
    values = [own.estimate, *(own.row[key] for key in ("ci_low", "ci_high") if own.row and own.row[key] is not None)]
    first, second = ([unit.value for unit in side] for side in (own.own.first, own.own.second))
    kind, base = "plain", mean(second)
    if own.own.scale == "log" or metric_scale(metric) == "log2":
        values = [math.exp(value * (1 if own.own.scale == "log" else math.log(2))) for value in values]
        kind, values = ("times", values) if values[0] >= 2 else ("percent", [100 * (value - 1) for value in values])
    elif own.own.scale == "arcsine":
        angle = math.asin(math.sqrt(base))
        kind, values = "points", [100 * (math.sin(min(max(angle + value, 0), math.pi / 2)) ** 2 - base) for value in values]
    elif metric_scale(metric) != "log2" and not near_zero(second):
        # A group near zero beside one that is not: a part of the other group.
        kind, values = "percent", [100 * value / base for value in values]
    return {"kind": kind, "low": None, "high": None, **dict(zip(("value", "low", "high"), map(kept, values), strict=False))}


def analyze_experiment_comparison(report, config, request, observed):
    """``observed``: the observations of the selection with their sources (common_statistics.py), before any aggregation."""
    request = RegionComparisonRequestV3.model_validate(request)
    snapshot, observations, sources, unit_name, failed, gate = observed
    kind = "channel" if gate is not None and gate_record_key(gate) == "channel_gate" else "gfp"
    images, unit_ledger, selected, ledger, missing, selection_counts = _ledgers(
        snapshot, observations, report, request, sources, None if gate is None else gate["control_field_ids"], kind)
    fields, summary = _values(selected)
    # Proportions and numbers of cells are known only as well as so many cells let them be.
    counts: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])
    for row in selected if request.selection.metric in COUNTED else ():
        for place, part in enumerate(("part", "whole")):
            counts[row["condition"], row["experimental_unit"]][place] += row[part]
    units = [Unit(row["condition"], row["experimental_unit"], row["value"], row["pair"], (own[0], own[1]) if (own := counts.get((row["condition"], row["experimental_unit"]))) else None)
             for row in summary]
    groups, wanted = request.conditions, _wanted(request)
    acquisition, taken = _taken(sources, snapshot, selected, request, gate, report)
    # What is compared with what is decided here, once; everything below reads it.
    metric, words = request.selection.metric, UNIT_WORDS[request.unit]
    found = compare_units(units, groups, contrasts=wanted, method=request.method, least=request.p_from, taken=taken, scale=SCALE[metric_scale(metric)])
    shown, notes, paired = found["shown"], _how_taken(acquisition, found, taken), found["kind"] == "paired"
    compared, tested = ({(unit.group, unit.unit) for unit in own} for own in ([unit for own in shown.values() for unit in own], found["tested"]))
    p_value = {"shown": bool(tested), "reason": found["reason"], "from_two": found["from_two"]}
    lines = _lines(found, p_value, request, units, compared, images, unit_ledger)
    if any(row["reason"] == "calibration_unknown" for row in missing):
        notes.append({"code": "without_pixel_size", "fields": len({row["field_id"] for row in missing if row["reason"] == "calibration_unknown"})})
    changes = {(a, b): {"group_a": a, "group_b": b, **_means(taken, mean_a=own.own.first, mean_b=own.own.second),
                        "change": _change(own, metric), "through": [own.own.through] if own.own.through else []} for (a, b), own in found["differences"].items()}
    comparisons = [{**own.row, **changes[pair]} for pair, own in found["differences"].items() if own.row]
    untested = {pair: own for pair, own in found["differences"].items() if own.state and own.state not in WITHHELD}
    lacking = {item["condition"] for item in found["left_out"]}
    contrasts = [[row["group_a"], row["group_b"]] for row in comparisons]
    test = comparisons[0]["test"] if comparisons else "none"
    spec = RegionComparisonRequestV3.model_validate({
        **request.model_dump(mode="json"),
        "design": {"kind": found["kind"], "units": request.unit, "unit_definition": words,
                   "pairing_basis": f"the same {words} holds the groups" if paired else None},
        "comparison_family": {"family_id": FAMILY, "kind": "planned", "contrasts": contrasts} if contrasts else None,
        "test": test, "omnibus": found["omnibus_test"]})
    read = getattr(request.selection, "channel_id", None) or (gate or {}).get("channel_id")
    channel = colour_read(sources, read)
    selection = {"input_rows": len(observations), **selection_counts, **_saturated(report, request, selected)}
    if gate is not None:
        selection[gate_record_key(gate)] = gate
    states = {(row["condition"], row["experimental_unit"]): row["status"] for row in unit_ledger}
    # The experiments that join their values in the figure, with the groups that they hold.
    blocks: dict[str, dict[str, str]] = defaultdict(dict)
    for unit in units:
        if unit.block is not None and unit.group in found["joined"]:
            blocks[unit.block][unit.group] = unit.unit
    unresolved = compartment_missing_summary(config, request.conditions)
    return RegionComparisonResultV3.model_validate({
        "inference_version": VERSION, "revision_id": report["revision_id"], "source_fingerprint": source_fingerprint(report, config),
        "spec": spec.model_dump(mode="json"), "metric": metric, "unit": unit_name, "region": sources[0]["region_set"], "channel": channel,
        "source_fields": sources, "source_field_ledger": images, "observation_ledger": ledger, "plot_data": selected,
        "field_summary": fields, "sample_summary": [],
        "unit_summary": [{**row, "tested": key in tested, "compared": key in compared} for row in summary for key in [(row["condition"], row["experimental_unit"])]],
        "unit_ledger": unit_ledger,
        "pair_ledger": [{"pair": block, "status": "selected", "units": own} for block, own in sorted(blocks.items()) if len(own) > 1],
        "counts": [{"condition": group, "observations": sum(row["condition"] == group for row in selected),
                    "input_fields": sum(row["condition"] == group for row in images),
                    "selected_fields": len({row["field_id"] for row in selected if row["condition"] == group}),
                    "samples": len({row["sample"] for row in selected if row["condition"] == group and row.get("sample")}) or None,
                    "input_units": sum(own == group for own, _ in states), "experimental_units": len(shown.get(group, ())),
                    "explicitly_excluded_units": sum(own == group and state == "excluded" for (own, _), state in states.items()),
                    "cut_observations": sum(row["cut_observations"] for row in images if row["condition"] == group),
                    "complete_pairs": sum(set(own).issuperset({name for name, _ in tested or compared}) for own in blocks.values()) if paired else None}
                   for group in groups],
        "selection": selection, "missingness": missing, "excluded_failed_fields": failed, "acquisition": acquisition,
        "changes": list(changes.values()), "comparisons": comparisons, "omnibus": found["omnibus"],
        "means": [{"condition": group, **_means(taken, mean=own), "n": len(own), "ci_low": None, "ci_high": None,
                   "interval": "not requested"} for group, own in shown.items()],
        "method_settings": {"test": test, "omnibus": found["omnibus_test"], "correction": "Holm", "family_id": FAMILY,
                            "family_size": len(contrasts), "aggregation": AGGREGATION, "method": request.method, "p_from": request.p_from,
                            "left_out": found["left_out"], "omnibus_untested": found["omnibus_state"],
                            "untested": [{"group_a": a, "group_b": b, "reason": own.state, **({"needed": own.needed} if own.needed else {})}
                                         for (a, b), own in untested.items() if own.state != TOO_FEW or not lacking & {a, b}],
                            "withheld": [{"group_a": a, "group_b": b, "reason": own.state} for (a, b), own in found["differences"].items() if own.state in WITHHELD]},
        "estimates": None,
        "compartment_missing": None if unresolved is None else CompartmentMissingSummary.model_validate(unresolved).model_dump(mode="json"),
        "stratum": config.get("stratum"), "warnings": gate_warnings(gate) if gate is not None else [],
        "p_value": p_value, "notes": [*lines, *notes]}).model_dump(mode="json")


def _means(taken: Taken, **values) -> dict[str, Any]:
    """The mean of these values under each name. There is none of brightnesses on different scales, and then the reason is with them."""
    found = {name: mean(unit.value for unit in own) if taken.on_one_scale(own) or not means_of_one_scale() else None for name, own in values.items()}
    return {**found, **({"mean_missing_reason": "values_on_different_scales"} if None in found.values() else {})}


def _lines(found, p_value, request, units, compared, images, unit_ledger) -> list[dict[str, Any]]:
    """The lines about n and the test: why there is no p value, what was not tested, and which experiments say nothing."""
    lines: list[dict[str, Any]] = []
    lacking, reason, sizes = {item["condition"]: item["needed"] for item in found["left_out"]}, p_value["reason"], Counter(unit.group for unit in units)
    pairs = found["differences"]
    if reason not in (None, "one_group") and max(sizes.values(), default=0) < 2:
        # Said also where the groups were taken differently: taken alike they would have no P value either.
        p_value["reason"] = reason if reason in WITHHELD else "one_unit"
        lines.append({"code": "one_unit"})
        lacking = {}
    elif reason == TOO_FEW:
        # A group with too few, unless more of it would not help either; or a pair that too few experiments hold together.
        withheld = {a for (a, _), own in pairs.items() if own.state in WITHHELD}
        few = {group: more for group, more in lacking.items() if group not in withheld} or {a: own.needed for (a, _), own in pairs.items() if own.state == TOO_FEW}
        lines.append({"code": "units_needed", "conditions": list(few), "needed": max(few.values(), default=1)})
        lacking = {group: more for group, more in lacking.items() if group not in few}
    if lacking and reason != "one_group":
        lines.append({"code": "groups_not_tested", "conditions": list(lacking)})
    flat = [a for (a, _), own in pairs.items() if own.state == NO_VARIATION]
    if flat or reason == NO_VARIATION:
        lines.append({"code": NO_VARIATION, "conditions": flat if reason != NO_VARIATION else [] if flat else found["flat"]})
    if aside := [unit for unit in units if (unit.group, unit.unit) not in compared]:
        lines.append({"code": "units_not_compared", "units": sorted({unit.unit for unit in aside}),
                      "conditions": sorted({unit.group for unit in aside}, key=request.conditions.index)})
    if unknown := sum(row["status"] == "experiment_unknown" for row in images):
        lines.append({"code": "images_without_unit", "fields": unknown})
    if empty := [row for row in unit_ledger if row["status"] == "no_values"]:
        lines.append({"code": "units_without_value", "units": sorted({row["experimental_unit"] for row in empty}),
                      "conditions": sorted({row["condition"] for row in empty}, key=request.conditions.index)})
    return lines


def _saturated(report, request, selected) -> dict[str, Any]:
    """Cells and images whose brightest pixels were cut off by the camera or the file, and for how many cells of each group this is so or
    cannot be known; they stay in the comparison."""
    channel = getattr(request.selection, "channel_id", None)
    ids = {} if channel is None else measured_ids(report, channel)
    if channel is None or reads_no_stain(request.selection.metric):
        return {}
    used = {(row["field_id"], row["region_id"]) for row in selected}
    hit = {(fid, row["region_id"]) for fid, table in report["field_tables"].items() for row in table["rows"]
           if row["channel_id"] == ids[fid] and (fid, row["region_id"]) in used and saturated(row)}
    counts = by_condition(selected, report["field_tables"], ids)
    return {"saturated_observations": len(hit), "saturated_fields": len({fid for fid, _ in hit}), **({"saturation": counts} if counts else {})}


def _left_out(result, config) -> dict[str, Any]:
    """The images that the researcher left out, by their experiment, else by their group, and whether these are all. Some are
    in the results and excluded there. Those that a set of results does not hold stand in ``config["left_out"]`` with their
    places, or only in the selection that the set was made of. A set of results is made of every image of the workspace that is
    not left out; any other analysis can have been made of a part of them, for a reason that it does not know."""
    rows = {row["field_id"]: row for row in result["source_field_ledger"]}
    named = {fid for fid, field in config["field_snapshot"].items() if (own := field.get("metadata") or {}).get("pair") or own.get("experimental_unit")}
    scope = (config.get("stratum") or {}).get("field_ids")
    absent = {entry["field_id"]: {"condition": None} for entry in (config.get("workspace_selection") or {}).get("entries", [])
              if entry["exclusion_reason"] and entry["field_id"] and (scope is None or entry["field_id"] in scope)}
    absent.update({row["field_id"]: row for row in config.get("left_out") or []})
    places = [(row["condition"], row["experimental_unit"] if fid in named else None, row["explicitly_excluded"]) for fid, row in rows.items()]
    places += [(row["condition"], row.get("pair") or row.get("experimental_unit"), True) for fid, row in absent.items() if fid not in rows]
    conditions, found, elsewhere = result["spec"]["conditions"], defaultdict[tuple[str | None, str | None], Counter[str]](Counter), 0
    for condition, unit, excluded in places:
        if condition is not None and condition not in conditions:
            elsewhere += excluded
            continue
        group = None if conditions == [UNGROUPED] else condition  # one name for all images says nothing
        found[(unit, None) if unit and condition is not None else (None, group)]["images" if excluded else "kept"] += 1
    order = {None: len(conditions), **{name: index for index, name in enumerate(conditions)}}
    listed = sorted(((unit, group, own) for (unit, group), own in found.items() if own["images"]), key=lambda item: (item[0] is None, item[0] or "", order[item[1]]))
    return {"left_out": [{"unit": unit, "condition": group, "images": own["images"], "kept": own["kept"]} for unit, group, own in listed],
            "left_out_complete": not elsewhere and ("cohort_sources" in config or config.get("left_out") is not None)}


def corrected_by_hand(report, provenance, shown: set[str]) -> tuple[int, bool]:
    """In how many of the images shown the researcher corrected outlines, and whether the history of all of them is known."""
    from .mask_corrections import mask_correction_summary

    rows = [row for row in mask_correction_summary(report, provenance)["fields"] if row["field_id"] in shown]
    return sum(bool(row["edit_revision_ids"]) for row in rows), all(row["status"] != "not_recorded" for row in rows)


def _left_out_earlier(result, config) -> dict[str, Any]:
    """As results that were saved before 2026-12-27 have it: images without an experiment were not counted, and nothing said so."""
    units: dict[str, Counter[str]] = defaultdict(Counter)
    for row in [*result["source_field_ledger"], *({**row, "explicitly_excluded": True} for row in config.get("left_out") or [])]:
        if row["condition"] in result["spec"]["conditions"] and (unit := row["pair"] or row["experimental_unit"]):
            units[unit]["images" if row["explicitly_excluded"] else "kept"] += 1
    return {"left_out": [{"unit": unit, "images": own["images"], "kept": own["kept"]} for unit, own in sorted(units.items()) if own["images"]]}


def with_record(result, report, config, provenance, saved: Mapping[str, Any] | None = None):
    """Adds what the saved analysis knows about how the values came about: what the researcher left out and corrected by hand,
    and how the nuclei were found. ``saved``: the record of a saved result that is calculated again, whose form it gets."""
    from .nuclear_scale import TARGET_DIAMETER_PX

    shown = {row["field_id"] for row in result["source_field_ledger"] if row["status"] == "selected"}
    recipe, engines = config.get("recipe") or {}, [((provenance.get("fields", {}).get(fid) or {}).get("detector") or {}).get("engine") or {} for fid in sorted(shown)]
    versions = {found[1] for engine in engines for part in engine.get("artifacts", []) if (found := re.search(r"StarDist_-(.+)\.jar$", part["path"]))}
    nuclear = [item for fid in sorted(shown) for item in config["field_snapshot"][fid]["image_info"]["channels"]
               if item["channel_id"] == nuclei_in(config, fid)]
    named = of_all(nuclear) if nuclear else {}
    stain = named.get("stain") or named.get("label")
    earlier, (corrected, known) = saved is not None and "left_out_complete" not in saved, corrected_by_hand(report, provenance, shown)
    result["record"] = ComparisonRecord.model_validate({
        **(_left_out_earlier if earlier else _left_out)(result, config), "corrected": corrected if known or earlier else None, "images": len(shown),
        "detector": {"model": recipe["detector"]["model"], "versions": sorted(versions), "stain": stain,
                     "diameter_px": TARGET_DIAMETER_PX if recipe.get("detection_scale") else None}
        if recipe.get("source") == "stardist_nuclear" and stain else None}).model_dump(mode="json")
    return result
