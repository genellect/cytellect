"""Region comparison 3.0.0 over saved measurements: from the cells of every image to the test and the lines beside it.

The groups and the independent experiments (or animals) are those the saved experiment gives the images
(``condition``, ``experimental_unit``; ``pair`` names an experiment or animal that holds several groups). What was done
with every cell and image stays in the ledgers of the result; nothing is refused for its values, its settings or its
number of experiments. The arithmetic is in experiment_comparison.py; the definitions are in docs/methods.md.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from itertools import combinations
from typing import Any

from .acquisition_record import (
    acquisition_dates,
    compare_settings,
    imaged_area_way,
    pixel_size_ways,
    pixel_sizes,
)
from .common_statistics_contracts import RegionComparisonRequestV3, RegionComparisonResultV3
from .comparison_estimates import comparison_estimates
from .compartment_review import compartment_missing_summary
from .descriptive import _finite
from .descriptive_contracts import NUCLEAR_SHAPE_METRICS, CompartmentMissingSummary
from .experiment_comparison import AGGREGATION, FAMILY, VERSION, Unit, compare_units, mean, unit_value
from .gfp_selection import gate_record_key, gate_warnings
from .group_comparison_contracts import metric_scale
from .nuclear_features import reads_no_stain, samples_space
from .region_source import source_fingerprint

# A cell cut by the edge of the image is too small: its size, its shape, its total brightness and what is added up in it
# are wrong. Its mean brightness is not, and it still counts as a cell.
CUT_BY_EDGE = frozenset({"area_px", "area_um2", "integrated", "integrated_corrected", *NUCLEAR_SHAPE_METRICS, "nucleolar_count",
                         "nucleolar_area_px", "nucleolar_area_um2"})
# Values that depend on the size of a pixel, beside those of ``samples_space``; and counts of a whole image, which depend
# on how much of the sample the image shows.
IN_PIXELS = frozenset({"nucleolar_area_px", "nucleolar_count"})
PER_IMAGE = frozenset({"nucleus_count", "positive_count"})
UNIT_WORDS = {"run": "independent experiment", "animal": "animal"}
# The one experiment of a group that nothing divides, beside groups whose experiments are named.
UNNAMED = "not named"
# Two groups can be compared when at least half of their images were taken alike.
ALIKE = .5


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
    units: dict[tuple[str, str], dict[str, Any]] = {}
    for fid, own in sorted(places.items()):
        group = own.get("condition")
        # Images that share an experiment or an animal are one unit of their group. Images that nothing divides into
        # experiments are one experiment; one that nobody assigned beside others that are would only be guessed to be a
        # further one, so it is not used.
        unit = own.get("pair") or own.get("experimental_unit") or (None if group in named else UNNAMED if named else "1")
        image = {"field_id": fid, "condition": group, "sample": own.get("sample"), "experimental_unit": unit, "pair": own.get("pair"),
                 "acquisition_date": own.get("acquisition_date"), "in_scope": group in request.conditions,
                 "explicitly_excluded": fid in excluded, "exclusion_reason": excluded.get(fid)}
        if control_fields is not None:
            image[f"{gate_kind}_negative_control"] = fid in controls
        images[fid] = image
        if not image["in_scope"] or fid in controls or unit is None:
            continue
        record = units.setdefault((str(group), unit), {"condition": group, "experimental_unit": unit, "pair": own.get("pair"),
                                                  "field_ids": [], "excluded_fields": [], "selected_observations": 0})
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
                             if image["experimental_unit"] is None else "excluded" if image["explicitly_excluded"] else "no_regions" if not own
                             else "selected" if own["selected"] else "no_selected_values"))
    for record in units.values():
        record["status"] = ("selected" if record["selected_observations"] else "excluded"
                            if set(record["field_ids"]) == set(record["excluded_fields"]) else "no_values")
    return list(images.values()), list(units.values()), selected, ledger, missing, dict(counts)


# A way in which images can differ: the value that each image has there; one without a record is absent.
Way = Mapping[str, Any]
Pair = tuple[str, str]


def _shares(way: Way, units: Iterable[Iterable[str]]) -> dict[Any, float]:
    """What part of a group was taken in each way. Every experiment counts alike, whatever its number of images."""
    known = [own for images in units if (own := [way[fid] for fid in images if fid in way])]
    shares: dict[Any, float] = defaultdict(float)
    for own in known:
        for value in own:
            shares[value] += 1 / len(own) / len(known)
    return shares


def _common(ways: Iterable[Way], first: Iterable[Iterable[str]], second: Iterable[Iterable[str]]) -> float:
    """The part of two groups that was taken alike, in the respect in which it is smallest: 1 for all of it, 0 for none."""
    least, first, second = 1.0, list(first), list(second)
    for way in ways:
        a, b = _shares(way, first), _shares(way, second)
        if a and b:
            least = min(least, math.fsum(min(share, b.get(value, 0)) for value, share in a.items()))
    return least


def _taken(ways: Sequence[Way], pairs: Sequence[Pair], images: Mapping[str, Mapping[str, set[str]]], matched: bool) -> dict[Pair, dict[str, float]]:
    """How much of two groups was taken alike: within each experiment that holds both where the groups are matched, else
    over all of both (under the name ""). ``images``: those of the compared values, by group and experiment."""
    ways = [way for way in ways if len(set(way.values())) > 1]
    if not ways:
        return {pair: {} for pair in pairs}
    if not matched:
        return {(a, b): {"": _common(ways, images[a].values(), images[b].values())} for a, b in pairs}
    return {(a, b): {block: _common(ways, [images[a][block]], [images[b][block]]) for block in sorted(images[a].keys() & images[b].keys())} for a, b in pairs}


def _acquisition(sources, snapshot, selected, request, design, pairs: Sequence[Pair]):
    """What the files record about the images of the compared values, the lines that this gives, and the differences that
    may come from how the images were taken alone: they have no test."""
    metric, selection, matched = request.selection.metric, request.selection, design["kind"] == "paired"
    positivity = getattr(selection, "positivity", None)
    channel = (getattr(positivity, "channel_id", None) or getattr(positivity, "gfp_channel_id", None) if positivity is not None
               else getattr(selection, "channel_id", None))
    names = {(unit.group, unit.unit): unit.block if matched and unit.block is not None else unit.unit for unit in design["units"]}
    images: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for row in selected:
        if (key := (row["condition"], row["experimental_unit"])) in names:
            images[row["condition"]][names[key]].add(row["field_id"])
    used = sorted({fid for own in images.values() for part in own.values() for fid in part})
    infos, dates = {fid: snapshot[fid].get("image_info") or {} for fid in used}, acquisition_dates({fid: snapshot[fid] for fid in used})
    record: dict[str, Any] = {
        "review": {"basis": "file-records", "version": "acquisition-record/1.0.0"}, "field_batches": dates,
        "machine_verified_acquisition_equivalence": False, "units_with_other_settings": [], "test_withheld": [], "settings": None,
        "pixel_sizes": pixel_sizes(infos), "note": "Settings read from the image files; no intensity normalization or batch adjustment."}
    notes: list[dict[str, Any]] = []
    withheld: dict[Pair, str] = {}

    def judge(ways: Sequence[Way], code: str, code_in_units: str, reason: str) -> list[str]:
        """Withholds the differences whose groups were mostly taken differently, and says what was taken differently."""
        found = _taken(ways, pairs, images, matched)
        nothing = {pair for pair, common in found.items() if common and max(common.values()) < ALIKE}
        other = {pair: {name for name, share in common.items() if share < 1 - 1e-9} for pair, common in found.items()}
        withheld.update({pair: withheld.get(pair, code) for pair in nothing})
        if nothing:
            record["test_withheld"].append(reason)
            notes.append({"code": code, "conditions": sorted({a for a, _ in nothing}, key=request.conditions.index)})
        if partly := set[str]().union(*(names for pair, names in other.items() if pair not in nothing)):
            notes.append({"code": code_in_units, "units": sorted(partly)} if matched else {"code": code})
        return sorted(set[str]().union(*other.values())) if matched else []

    if channel is not None and (positivity is not None or not reads_no_stain(metric)):
        storage = {field["field_id"]: next((item["dtype"] for item in field["channel_provenance"] if item["channel"]["channel_id"] == channel), "")
                   for field in sources if field["field_id"] in infos}
        if len(set(storage.values())) > 1:
            # The numbers of an 8-bit and a 16-bit file mean different things: experiments cannot be averaged over both.
            withheld.update(dict.fromkeys(pairs, "storage_differs"))
            record["test_withheld"].append("acquisition_storage_differs")
            notes.append({"code": "storage_differs"})
        record["settings"] = compare_settings(infos, [channel])
        ways = [{fid: index for index, value in enumerate(item["values"]) for fid in value["field_ids"]} for item in record["settings"]["differences"]]
        record["units_with_other_settings"] = judge(ways, "settings_differ", "settings_differ_in_units", "acquisition_settings_differ")
        apart = _taken([{fid: date for fid, date in dates.items() if date}], pairs, images, matched)
        if days := {a for (a, _), common in apart.items() if common and max(common.values()) == 0}:
            notes.append({"code": "days_differ", "conditions": sorted(days, key=request.conditions.index)})
    if samples_space(metric) or metric in IN_PIXELS | PER_IMAGE:
        judge([imaged_area_way(infos)] if metric in PER_IMAGE else pixel_size_ways(infos), "pixel_sizes_differ", "pixel_sizes_differ", "acquisition_pixel_sizes_differ")
    return record, notes, withheld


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


def _wanted(request) -> list[Pair]:
    """The differences [a, b] that the figure is about, whether or not they can be tested."""
    if request.contrasts is not None:
        return [(a, b) for a, b in request.contrasts]
    if request.control is not None:
        return [(group, request.control) for group in request.conditions if group != request.control]
    return [(request.conditions[1], request.conditions[0])] if len(request.conditions) == 2 else []


def _percent_change(change: float, base: float, first: Iterable[float], second: Iterable[float], amount: bool) -> float | None:
    """A change in percent of the mean it is compared with. A brightness above the background can lie around zero, where a
    percentage says nothing: it is given only when every value is above zero and the mean larger than its spread."""
    own, other = list(first), list(second)
    spread = math.sqrt(math.fsum((value - mean(other)) ** 2 for value in other) / (len(other) - 1)) if len(other) > 1 else 0.0
    return 100 * change / base if amount and base > spread and min([*own, *other]) > 0 else None


def analyze_experiment_comparison(report, config, request, observed):
    """``observed``: the observations of the selection with their sources (common_statistics.py), before any aggregation."""
    request = RegionComparisonRequestV3.model_validate(request)
    snapshot, observations, sources, unit_name, failed, gate = observed
    kind = "channel" if gate is not None and gate_record_key(gate) == "channel_gate" else "gfp"
    images, unit_ledger, selected, ledger, missing, selection_counts = _ledgers(
        snapshot, observations, report, request, sources, None if gate is None else gate["control_field_ids"], kind)
    fields, summary = _values(selected)
    units = [Unit(row["condition"], row["experimental_unit"], row["value"], row["pair"]) for row in summary]
    groups, wanted = request.conditions, _wanted(request)

    def compare(contrasts, *, least: int = request.p_from, omnibus: bool = True):
        return compare_units(units, groups, contrasts=contrasts, method=request.method, least=least, omnibus=omnibus)

    before = found = compare(wanted)
    present = [group for group in groups if any(unit.group == group for unit in units)]
    pairs = [(a, b) for a, b in wanted if a in present and b in present] or list(combinations(present, 2))
    acquisition, notes, withheld = _acquisition(sources, snapshot, selected, request, found, pairs)
    if withheld:
        found = compare([pair for pair in wanted if pair not in withheld], omnibus=False)
    more = compare([pair for pair in wanted if pair not in withheld], least=2, omnibus=not withheld)
    shown = bool(found["comparisons"] or found["omnibus"])
    tested = {(unit.group, unit.unit) for unit in found["units"]}
    counts = {group: sum(unit.group == group for unit in (found["units"] if group in found["groups"] else units)) for group in groups}
    p_value = {"shown": shown, "reason": None if shown else before["reason"] or next(iter(withheld.values()), found["reason"]),
               "from_two": request.p_from > 2 and len(more["comparisons"]) + bool(more["omnibus"]) > len(found["comparisons"]) + bool(found["omnibus"])}
    lines = _lines(found, p_value, counts, request, units, tested, images, unit_ledger)
    if any(row["reason"] == "calibration_unknown" for row in missing):
        notes.append({"code": "without_pixel_size", "fields": len({row["field_id"] for row in missing if row["reason"] == "calibration_unknown"})})
    metric, paired, words = request.selection.metric, found["kind"] == "paired", UNIT_WORDS[request.unit]
    amount = metric_scale(metric) == "ratio" or metric.endswith("_corrected")
    values = {group: [unit.value for unit in units if unit.group == group and (not shown or group not in found["groups"] or (group, unit.unit) in tested)]
              for group in groups}
    means = {group: mean(own) for group, own in values.items() if own} | (found["adjusted"] or {})
    comparisons = [{**row, "percent_change": _percent_change(row["mean_a"] - row["mean_b"], row["mean_b"], values[row["group_a"]], values[row["group_b"]], amount)}
                   for row in found["comparisons"]]
    changes = [{"group_a": a, "group_b": b, "mean_a": means[a], "mean_b": means[b],
                "percent_change": _percent_change(means[a] - means[b], means[b], values[a], values[b], amount)} for a, b in wanted if a in means and b in means]
    estimates = _estimates(found, wanted or [(groups[1], groups[0])], units, tested, metric) if len(groups) == 2 and len(means) == 2 else None
    contrasts = [[row["group_a"], row["group_b"]] for row in comparisons]
    spec = RegionComparisonRequestV3.model_validate({
        **request.model_dump(mode="json"),
        "design": {"kind": found["kind"], "units": request.unit, "unit_definition": words,
                   "pairing_basis": f"the same {words} holds the groups" if paired else None},
        "comparison_family": {"family_id": FAMILY, "kind": "planned", "contrasts": contrasts} if contrasts else None,
        "test": found["test"], "omnibus": found["omnibus_test"],
        "estimates": "comparison-estimates/1.0.0" if estimates is not None else None})
    channel = next((item["channel"] for item in sources[0]["channel_provenance"]
                    if item["channel"]["channel_id"] == (getattr(request.selection, "channel_id", None) or (gate or {}).get("channel_id"))), None)
    selection = {"input_rows": len(observations), **selection_counts, **_saturated(report, request, selected)}
    if gate is not None:
        selection[gate_record_key(gate)] = gate
    states = {(row["condition"], row["experimental_unit"]): row["status"] for row in unit_ledger}
    blocks: dict[str, dict[str, str]] = defaultdict(dict)
    for unit in units:
        if unit.block is not None:
            blocks[unit.block][unit.group] = unit.unit
    unresolved = compartment_missing_summary(config, request.conditions)
    return RegionComparisonResultV3.model_validate({
        "inference_version": VERSION, "revision_id": report["revision_id"], "source_fingerprint": source_fingerprint(report, config),
        "spec": spec.model_dump(mode="json"), "metric": metric, "unit": unit_name, "region": sources[0]["region_set"], "channel": channel,
        "source_fields": sources, "source_field_ledger": images, "observation_ledger": ledger, "plot_data": selected,
        "field_summary": fields, "sample_summary": [],
        "unit_summary": [{**row, "tested": shown and (row["condition"], row["experimental_unit"]) in tested} for row in summary], "unit_ledger": unit_ledger,
        "pair_ledger": [{"pair": block, "status": "selected", "units": own} for block, own in sorted(blocks.items()) if paired and len(own) > 1],
        "counts": [{"condition": group, "observations": sum(row["condition"] == group for row in selected),
                    "input_fields": sum(row["condition"] == group for row in images),
                    "selected_fields": len({row["field_id"] for row in selected if row["condition"] == group}),
                    "samples": len({row["sample"] for row in selected if row["condition"] == group and row.get("sample")}) or None,
                    "input_units": sum(own == group for own, _ in states), "experimental_units": counts[group],
                    "explicitly_excluded_units": sum(own == group and state == "excluded" for (own, _), state in states.items()),
                    "cut_observations": sum(row["cut_observations"] for row in images if row["condition"] == group),
                    "complete_pairs": sum(set(own).issuperset(found["groups"] or present) for own in blocks.values()) if paired else None}
                   for group in groups],
        "selection": selection, "missingness": missing, "excluded_failed_fields": failed, "acquisition": acquisition,
        "changes": changes, "comparisons": comparisons, "omnibus": {**found["omnibus"], "conditions": found["groups"]} if found["omnibus"] else None,
        "means": [{"condition": group, "mean": own, "ci_low": None, "ci_high": None, "interval": "not requested"} for group, own in means.items()],
        "method_settings": {"test": found["test"], "omnibus": found["omnibus_test"], "correction": "Holm", "family_id": FAMILY,
                            "family_size": len(contrasts), "aggregation": AGGREGATION, "method": request.method, "p_from": request.p_from,
                            "left_out": found["left_out"], "untested": found["untested"], "adjusted_means": found["adjusted"] is not None,
                            "withheld": [{"group_a": a, "group_b": b, "reason": reason} for (a, b), reason in withheld.items()]},
        "estimates": estimates,
        "compartment_missing": None if unresolved is None else CompartmentMissingSummary.model_validate(unresolved).model_dump(mode="json"),
        "stratum": config.get("stratum"), "warnings": gate_warnings(gate) if gate is not None else [],
        "p_value": p_value, "notes": [*lines, *notes]}).model_dump(mode="json")


def _lines(found, p_value, counts, request, units, tested, images, unit_ledger) -> list[dict[str, Any]]:
    """The lines about n and the test: why there is no p value, what was not tested, and which experiments say nothing."""
    lines: list[dict[str, Any]] = []
    lacking, reason = found["left_out"], p_value["reason"]
    if p_value["shown"] and lacking:
        lines.append({"code": "groups_not_tested", "conditions": [item["condition"] for item in lacking]})
    elif reason == "units_needed":
        if max(counts.values(), default=0) < 2:
            p_value["reason"] = "one_unit"
            lines.append({"code": "one_unit"})
        else:
            # Pairs can lack experiments that hold both groups although every group has enough of its own.
            lines.append({"code": "units_needed", "conditions": [item["condition"] for item in lacking] or [row["group_a"] for row in found["untested"]],
                          "needed": max((item["needed"] for item in lacking), default=1)})
    if reason == "no_variation":
        lines.append({"code": "no_variation"})
    elif flat := [row["group_a"] for row in found["untested"] if row["reason"] == "no_variation"]:
        lines.append({"code": "no_variation", "conditions": flat})
    if p_value["shown"] and (aside := [unit for unit in units if unit.group in found["groups"] and (unit.group, unit.unit) not in tested]):
        lines.append({"code": "units_not_compared", "units": sorted({unit.unit for unit in aside}),
                      "conditions": sorted({unit.group for unit in aside}, key=request.conditions.index)})
    if unknown := sum(row["status"] == "experiment_unknown" for row in images):
        lines.append({"code": "images_without_unit", "fields": unknown})
    if empty := [row for row in unit_ledger if row["status"] == "no_values"]:
        lines.append({"code": "units_without_value", "units": sorted({row["experimental_unit"] for row in empty}),
                      "conditions": sorted({row["condition"] for row in empty}, key=request.conditions.index)})
    return lines


def _estimates(found, wanted, units, tested, metric) -> dict[str, Any] | None:
    """The estimates of a comparison of two groups (comparison-estimates/1.0.0), over the experiments that were compared."""
    treatment, control = wanted[0]
    own = [unit for unit in units if (unit.group, unit.unit) in tested]
    paired = found["kind"] == "paired"
    of = {(unit.block if paired else unit.unit, unit.group): unit.value for unit in own}
    names = [sorted(str(name) for name, group in of if group == side) for side in (control, treatment)]
    if paired:
        # Without a test an experiment that lacks a group can still be among them.
        names = [sorted(set(names[0]) & set(names[1]))] * 2
    if not names[0] or not names[1]:
        return None
    return comparison_estimates([of[name, control] for name in names[0]], [of[name, treatment] for name in names[1]], control_label=control,
                                treatment_label=treatment, design=found["kind"], test=found["test"], metric=metric,
                                pairs=names[0] if paired else None).model_dump(mode="json")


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
