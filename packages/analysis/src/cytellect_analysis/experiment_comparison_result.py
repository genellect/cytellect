"""Region comparison 3.0.0 over saved measurements: from the cells of every image to the test and the lines beside it.

The groups and the independent experiments (or animals) are those the saved experiment gives the images
(``condition``, ``experimental_unit``; ``pair`` names an experiment or animal that holds several groups). What was done
with every cell and image stays in the ledgers of the result; nothing is refused for its values, its settings or its
number of experiments. What is compared with what is decided in experiment_comparison.py, and by how the images were taken
in experiment_comparison_images.py; n, means, differences and notes are read from there. How a brightness is made comparable
is in experiment_comparison_brightness.py, which nuclei are positive in experiment_comparison_positive.py. Definitions:
docs/methods.md.

``read_source`` reads and checks the saved tables, which is most of the work; ``compare_source`` compares what it returns, as
often as somebody moves a limit or asks for another test.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from . import experiment_comparison_brightness as brightnesses
from . import experiment_comparison_positive as positives
from .acquisition_record import (
    acquisition_dates,
    compare_settings,
    imaged_area_way,
    pixel_size_ways,
    pixel_sizes,
    records_setting,
)
from .brightness import BrightnessDecision
from .common_statistics_contracts import RegionComparisonRequestV3, RegionComparisonResultV3
from .comparison_estimates import comparison_estimates
from .compartment_observations import LOG2
from .compartment_observations import UNITS as COMPARTMENT_METRICS
from .compartment_review import compartment_missing_summary
from .descriptive import _finite
from .descriptive_contracts import (
    NUCLEAR_SHAPE_METRICS,
    CompartmentMissingSummary,
    FieldSummarySelection,
    positive_nuclei_of,
)
from .experiment_comparison import AGGREGATION, FAMILY, VERSION, Unit, compare_units, mean, unit_value
from .experiment_comparison_images import (
    DAYS,
    PIXELS,
    SETTINGS,
    STORAGE,
    Taken,
    differences,
    with_other_settings,
)
from .field_summary_source import UNITS as FIELD_UNITS
from .field_summary_source import field_inputs
from .gfp_selection import gate_record_key, gate_warnings
from .group_comparison_contracts import metric_scale
from .nuclear_features import reads_no_stain, samples_space
from .region_source import source_fingerprint

# A cell cut by the edge of the image is too small: its size, its shape, its total brightness and what is added up in it
# are wrong. Its mean brightness is not, and it still counts as a cell.
CUT_BY_EDGE = frozenset({"area_px", "area_um2", "integrated", *NUCLEAR_SHAPE_METRICS, "nucleolar_count", "nucleolar_area_px", "nucleolar_area_um2"})
# Values that depend on the size of a pixel, beside those of ``samples_space``: everything read from the outlines of nucleoli
# but an area in µm². And counts of a whole image, which depend on how much of the sample the image shows.
IN_PIXELS = frozenset(COMPARTMENT_METRICS) - {LOG2, "nucleolar_area_um2"}
PER_IMAGE = frozenset({"nucleus_count", "positive_count"})
UNIT_WORDS = {"run": "independent experiment", "animal": "animal"}
# The one experiment of a group that nothing divides, beside groups whose experiments are named.
UNNAMED = "not named"
# How a difference that was not tested because of how its images were taken stands in the acquisition record.
WITHHELD = {STORAGE: "acquisition_storage_differs", SETTINGS: "acquisition_settings_differ", PIXELS: "acquisition_pixel_sizes_differ"}


@dataclass(frozen=True)
class Source:
    """What a comparison takes from a saved analysis for one measure. Nothing in it depends on the test that is wanted, nor on
    where the limit between positive and negative nuclei stands."""
    revision_id: str
    fingerprint: str
    config: dict[str, Any]
    snapshot: Mapping[str, Any]
    observations: list[dict[str, Any]]
    fields: list[dict[str, Any]]  # the measured images
    unit: str
    failed: list[dict[str, Any]]
    gate: dict[str, Any] | None
    excluded: Mapping[str, str]  # images that are left out as a whole, with the reason
    cut: Collection[tuple[str, int]]  # regions at the edge of their image, for a measure that they would make too small
    saturated: Collection[tuple[str, int]] | None  # regions with pixels that the camera or the file cut off, for a stain that is measured
    pixels: Mapping[tuple[str, int], int] | None  # of every region, for a sum over them
    nuclei: positives.Nuclei | None = None  # where the comparison itself says which are positive


def read_source(report, config, request: RegionComparisonRequestV3, observed) -> Source:
    """``observed``: the observations of the selection with their sources (common_statistics.py), before any aggregation. For
    positive nuclei they are the brightness of every nucleus, and ``request`` gives the groups that are judged together."""
    snapshot, observations, sources, unit, failed, gate = observed
    selection, tables, judged = request.selection, report.get("field_tables", {}), positive_nuclei_of(request.selection)
    metric, channel = selection.metric, getattr(selection, "channel_id", None)
    excluded = {row["field_id"]: row["reason"] for row in report.get("exclusions", []) if row.get("region_id") is None}
    failures = {row["field_id"]: row["reason"] for row in report.get("excluded_failed_fields", [])}
    source = Source(
        report["revision_id"], source_fingerprint(report, config), config, snapshot, observations, sources, unit, failed, gate, {**excluded, **failures},
        {(fid, row["region_id"]) for fid, table in tables.items() for row in table["rows"] if row.get("touches_border")} if metric in CUT_BY_EDGE else set(),
        None if channel is None or reads_no_stain(metric) else {
            (fid, row["region_id"]) for fid, table in tables.items() for row in table["rows"]
            if row["channel_id"] == channel and (row["storage_limit_fraction"] > 0 or (row["acquisition_saturation_fraction"] or 0) > 0)},
        brightnesses.measured_pixels(tables, channel) if metric == "integrated" and channel is not None else None)
    if judged is None:
        return source
    images, _, selected, *_ = _ledgers(source, observations, sources, request, "mean")
    decision = brightnesses.decide(sources, judged.channel_id, _places(selected))
    brightnesses.compare_as(decision, selected)
    fields = field_inputs(report, sources, observations, source.excluded, lambda row: None)
    return replace(source, observations=[], unit=FIELD_UNITS[metric], nuclei=positives.nuclei_of(decision, selected, request.conditions, fields))


def _places(selected: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """The experiment or animal of every compared image, under a name of its own: animals of two groups can have one number."""
    keys = {row["field_id"]: (row["experimental_unit"], None if row["pair"] else row["condition"]) for row in selected}
    names = {key: str(index) for index, key in enumerate(dict.fromkeys(keys.values()))}
    return {fid: names[key] for fid, key in keys.items()}


def _parts(row: Mapping[str, Any], metric: str, summary: Mapping[str, Any] | None) -> tuple[float, float]:
    """What an observation adds to the sum of its experiment, and to what the sum is divided by."""
    if summary is None:
        return float(row["value"]), 1.0
    if metric == "nucleus_count":
        return float(summary["nucleus_count"]), 1.0
    if metric == "nucleus_density_per_mm2":
        return float(summary["nucleus_count"]), float(summary["field_area_mm2"])
    return float(summary["positive_count"]), 1.0 if metric == "positive_count" else float(summary["evaluable_count"])


def _ledgers(source: Source, observations, fields, request, metric: str):
    """Every image and every observation with what became of it, and the units they make."""
    gate_kind = "channel" if source.gate is not None and gate_record_key(source.gate) == "channel_gate" else "gfp"
    control_fields = None if source.gate is None else source.gate["control_field_ids"]
    excluded, cut = source.excluded, source.cut
    summaries = {field["field_id"]: field["field_summary"] for field in fields if "field_summary" in field}
    controls, images = set(control_fields or ()), {}
    places = {fid: field.get("metadata") or {} for fid, field in source.snapshot.items()}
    named = {own.get("condition") for own in places.values() if own.get("pair") or own.get("experimental_unit")}
    units: dict[tuple[Any, Any], dict[str, Any]] = {}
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
        # The experiment can hold several groups when any of its images says so, whatever their order.
        record["pair"] = record["pair"] or own.get("pair")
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


def _taken(sources, snapshot, selected, request, decision: BrightnessDecision | None):
    """What the files record about the images shown, and the function that says how much of the groups of some values was taken
    alike. ``decision``: how the brightness was made comparable; the settings that it leaves are those in which images differ."""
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
        "pixel_sizes": pixel_sizes(infos), "differences": [], "note": "Settings read from the image files; " + (
            "no intensity normalization or batch adjustment." if decision is None else "no batch adjustment. What was done to the brightness is recorded with it.")}
    ways: dict[str, list[Mapping[str, Any]]] = {}
    recorded: dict[str, set[str]] = {}
    storage: dict[str, Any] | None = None
    if channel is not None and (positivity is not None or not reads_no_stain(metric)):
        record["settings"] = compare_settings(infos, [channel])
        if decision is None:
            storage = {field["field_id"]: next((item["dtype"] for item in field["channel_provenance"] if item["channel"]["channel_id"] == channel), "")
                       for field in sources if field["field_id"] in infos}
            ways[SETTINGS] = [{fid: index for index, value in enumerate(item["values"]) for fid in value["field_ids"]} for item in record["settings"]["differences"]]
        else:
            # The numbers of an 8-bit and a 16-bit file mean different things in every experiment; a limit is found in each.
            apart = () if positivity is not None else ("storage",)
            left = {item.item: {fid: index for index, value in enumerate(item.values) for fid in value.field_ids} for item in decision.settings_left}
            storage = next((way for item, way in left.items() if item in apart), None)
            ways[SETTINGS] = [way for item, way in left.items() if item not in apart]
        ways[DAYS] = [{fid: date for fid, date in dates.items() if date}]
        recorded[SETTINGS] = {fid for fid, info in infos.items() if records_setting(info, channel)}
    if metric in PER_IMAGE:
        ways[PIXELS] = [imaged_area_way(infos)]
    elif samples_space(metric) or metric in IN_PIXELS:
        ways[PIXELS] = [*pixel_size_ways(infos)]
        recorded[PIXELS] = set(record["pixel_sizes"]["known_field_ids"])

    def taken(units: Iterable[Unit]) -> Taken:
        values: dict[str, list[tuple[str, str | None, set[str]]]] = {group: [] for group in request.conditions}
        for unit in units:
            values[unit.group].append((unit.unit, unit.block, images[unit.group, unit.unit]))
        return Taken(values, ways, storage, recorded)
    return record, taken


def _how_taken(record, taken: Taken, found, reference) -> list[dict[str, Any]]:
    """Completes the record with what was compared and what was not, and returns the lines that this gives."""
    groups = list(found["shown"])
    record["differences"] = differences(taken, groups, found["joined"], reference, found["refused"])
    record["units_with_other_settings"] = sorted({name for _, name in with_other_settings(record["differences"])})
    reasons = {row["reason"] for row in found["withheld"]} | ({found["omnibus_state"]} & WITHHELD.keys())
    record["test_withheld"] = [WITHHELD[code] for code in WITHHELD if code in reasons]
    notes: dict[str, dict[str, Any]] = {}
    for item in record["differences"]:
        note = notes.setdefault(item["code"], {"code": item["code"], "conditions": [], "units": []})
        note["conditions"] = [group for group in groups if group in note["conditions"] or group in item["conditions"]]
        note["units"] = sorted({*note["units"], *item["units"]})
    return list(notes.values())


def _pictures(decision: BrightnessDecision, notes: Sequence[Mapping[str, Any]], units: Sequence[Unit], selected, *, exposure: bool) -> list[dict[str, Any]]:
    """The lines about the images themselves: pictures that were made for looking at, and another exposure (``exposure``: where
    it says something about the values; every experiment has a limit of its own between positive and negative nuclei)."""
    found: list[dict[str, Any]] = [{"code": "exported_pictures", "fields": len(decision.exported)}] if decision.exported else []
    other = brightnesses.other_exposure(decision) if exposure else set()
    images = {(row["condition"], row["experimental_unit"]) for row in selected if row["field_id"] in other}
    if decision.exposure_ms is None:
        # Not made up for, it is one of the settings: what the lines about these name is not said again.
        said = [(set(note["conditions"]), set(note["units"])) for note in notes if note["code"].startswith(SETTINGS)]
        images = {(group, name) for group, name in images if not any((name in names) if names else (group in groups) for groups, names in said)}
    if images:
        own = {unit.group for unit in units if (unit.group, unit.unit) in images}
        found.append({"code": "exposure_differs", "units": sorted({name for _, name in images}),
                      "conditions": [] if own == {unit.group for unit in units} else sorted(own)})
    return found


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


def _percent_change(change: float, base: float, first: Iterable[float], second: Iterable[float], amount: bool) -> float | None:
    """A change in percent of the mean it is compared with. A brightness above the background can lie around zero, where a
    percentage says nothing: it is given only when every value is above zero and the mean larger than its spread."""
    own, other = list(first), list(second)
    spread = math.sqrt(math.fsum((value - mean(other)) ** 2 for value in other) / (len(other) - 1)) if len(other) > 1 else 0.0
    return 100 * change / base if amount and base > spread and min([*own, *other]) > 0 else None


def judge_source(source: Source, request) -> positives.Judged | None:
    """Which nuclei are positive, where the comparison itself says it."""
    judged = positive_nuclei_of(RegionComparisonRequestV3.model_validate(request).selection)
    return None if judged is None or source.nuclei is None else positives.judge(source.nuclei, judged.shift)


def compare_source(source: Source, request, *, judged: positives.Judged | None = None, nuclei: bool = True):
    """The comparison of what ``read_source`` returned for the same measure and groups. ``judged``: ``judge_source`` of the
    same request, where it was called before. ``nuclei``: whether the result lists every nucleus that was judged."""
    request = RegionComparisonRequestV3.model_validate(request)
    metric, selection_asked, gate = request.selection.metric, request.selection, source.gate
    observations, sources, unit_name, decision = source.observations, source.fields, source.unit, None
    if source.nuclei is not None:
        assert isinstance(selection_asked, FieldSummarySelection)
        judged, decision = judged or judge_source(source, request), source.nuclei.decision
        assert judged is not None
        observations, sources = positives.observations(source.nuclei, judged, source.snapshot, source.fields, selection_asked, source.excluded)
    images, unit_ledger, selected, ledger, missing, selection_counts = _ledgers(source, observations, sources, request, metric)
    stain = _stain_of(request.selection, gate)
    if brightnesses.is_brightness(metric) and stain is not None:
        decision = brightnesses.decide(sources, stain, _places(selected))
        for rows in (ledger, selected):
            brightnesses.compare_as(decision, rows, source.pixels)
        for row in selected:
            row["part"] = row["value"]
        unit_name = brightnesses.measured_in(unit_name, decision)
    fields, summary = _values(selected)
    units = [Unit(row["condition"], row["experimental_unit"], row["value"], row["pair"]) for row in summary]
    groups, wanted = request.conditions, _wanted(request)
    acquisition, taken_of = _taken(sources, source.snapshot, selected, request, decision)

    def compared_units(units: Sequence[Unit]):
        taken = taken_of(units)
        return taken, compare_units(units, groups, contrasts=wanted, method=request.method, least=request.p_from, verdict=taken.verdict)
    # What is compared with what is decided here, once; everything below reads it.
    taken, found = compared_units(units)
    shown, others = found["shown"], {b for _, b in wanted}
    notes = _how_taken(acquisition, taken, found, next(iter(others)) if len(others) == 1 else None)
    if decision is not None:
        ahead = sum(note["code"].startswith((STORAGE, SETTINGS, PIXELS)) for note in notes)
        notes[ahead:ahead] = _pictures(decision, notes, units, selected, exposure=judged is None)
    if judged is not None:
        notes = [*positives.notes(judged.decision), *notes]
    p_value = {"shown": bool(found["groups"]), "reason": found["reason"], "from_two": found["from_two"]}
    compared = {(unit.group, unit.unit) for own in shown.values() for unit in own.units}
    tested = {(unit.group, unit.unit) for own in found["tested"].values() for unit in own}
    lines = _lines(found, p_value, request, units, compared, images, unit_ledger)
    if any(row["reason"] == "calibration_unknown" for row in missing):
        notes.append({"code": "without_pixel_size", "fields": len({row["field_id"] for row in missing if row["reason"] == "calibration_unknown"})})
    paired, words = found["kind"] == "paired", UNIT_WORDS[request.unit]
    amount = metric_scale(metric) == "ratio"

    def change(a: str, b: str, estimate: float | None = None, among=shown) -> dict[str, Any]:
        first, second = ([unit.value for unit in among[group].units] for group in (a, b))
        apart = among[a].mean - among[b].mean if estimate is None else estimate
        return {"mean_a": among[a].mean, "mean_b": among[b].mean, "percent_change": _percent_change(apart, among[b].mean, first, second, amount)}

    comparisons = [{**row, **change(row["group_a"], row["group_b"], row["estimate"])} for row in found["comparisons"]]
    changed = {(row["group_a"], row["group_b"]): row for row in comparisons}
    changes = [{"group_a": a, "group_b": b, **({key: changed[a, b][key] for key in ("mean_a", "mean_b", "percent_change")} if (a, b) in changed else change(a, b))}
               for a, b in wanted if a in shown and b in shown]
    hollow, without = with_other_settings(acquisition["differences"]), None
    if hollow:
        kept = [unit for unit in units if (unit.group, unit.unit) not in hollow]
        rest = compared_units(kept)[1]["shown"] if kept else {}
        without = {"units": acquisition["units_with_other_settings"],
                   "changes": [{"group_a": a, "group_b": b, **change(a, b, among=rest)} for a, b in wanted if a in rest and b in rest]}
    estimates = _estimates(found, wanted[0] if wanted else (groups[1], groups[0]), metric) if len(groups) == 2 and len(shown) == 2 else None
    contrasts = [[row["group_a"], row["group_b"]] for row in comparisons]
    spec = RegionComparisonRequestV3.model_validate({
        **request.model_dump(mode="json"),
        "design": {"kind": found["kind"], "units": request.unit, "unit_definition": words,
                   "pairing_basis": f"the same {words} holds the groups" if paired else None},
        "comparison_family": {"family_id": FAMILY, "kind": "planned", "contrasts": contrasts} if contrasts else None,
        "test": found["test"], "omnibus": found["omnibus_test"],
        "estimates": "comparison-estimates/1.0.0" if estimates is not None else None})
    channel = next((item["channel"] for item in sources[0]["channel_provenance"]
                    if item["channel"]["channel_id"] == stain), None)
    selection = {"input_rows": len(observations), **selection_counts, **_saturated(source, selected)}
    if gate is not None:
        selection[gate_record_key(gate)] = gate
    states = {(row["condition"], row["experimental_unit"]): row["status"] for row in unit_ledger}
    # The experiments that join their values in the figure, with the groups that they hold.
    blocks: dict[str, dict[str, str]] = defaultdict(dict)
    for unit in units:
        if unit.block is not None and unit.group in found["joined"]:
            blocks[unit.block][unit.group] = unit.unit
    unresolved = compartment_missing_summary(source.config, request.conditions)
    return RegionComparisonResultV3.model_validate({
        "inference_version": VERSION, "revision_id": source.revision_id, "source_fingerprint": source.fingerprint,
        "spec": spec.model_dump(mode="json"), "metric": metric, "unit": unit_name, "region": sources[0]["region_set"], "channel": channel,
        "source_fields": sources, "source_field_ledger": images, "observation_ledger": ledger, "plot_data": selected,
        "field_summary": fields, "sample_summary": [],
        "unit_summary": [{**row, "tested": key in tested, "compared": key in compared, "other_settings": key in hollow}
                         for row in summary for key in [(row["condition"], row["experimental_unit"])]],
        "unit_ledger": unit_ledger,
        "pair_ledger": [{"pair": block, "status": "selected", "units": own} for block, own in sorted(blocks.items()) if len(own) > 1],
        "counts": [{"condition": group, "observations": sum(row["condition"] == group for row in selected),
                    "input_fields": sum(row["condition"] == group for row in images),
                    "selected_fields": len({row["field_id"] for row in selected if row["condition"] == group}),
                    "samples": len({row["sample"] for row in selected if row["condition"] == group and row.get("sample")}) or None,
                    "input_units": sum(own == group for own, _ in states), "experimental_units": len(shown[group].units) if group in shown else 0,
                    "explicitly_excluded_units": sum(own == group and state == "excluded" for (own, _), state in states.items()),
                    "cut_observations": sum(row["cut_observations"] for row in images if row["condition"] == group),
                    "complete_pairs": sum(set(own).issuperset(found["groups"] or shown) for own in blocks.values()) if paired else None}
                   for group in groups],
        "selection": selection, "missingness": missing, "excluded_failed_fields": source.failed, "acquisition": acquisition,
        "brightness": decision, "positive": None if judged is None else judged.decision,
        "nucleus_ledger": positives.ledger(source.nuclei, judged) if judged is not None and source.nuclei is not None and nuclei else [],
        "changes": changes, "without_other_settings": without, "comparisons": comparisons, "omnibus": found["omnibus"],
        "means": [{"condition": group, "mean": own.mean, "n": len(own.units), "adjusted": own.adjusted, "ci_low": None, "ci_high": None,
                   "interval": "not requested"} for group, own in shown.items()],
        "method_settings": {"test": found["test"], "omnibus": found["omnibus_test"], "correction": "Holm", "family_id": FAMILY,
                            "family_size": len(contrasts), "aggregation": AGGREGATION, "method": request.method, "p_from": request.p_from,
                            "left_out": found["left_out"], "untested": found["untested"], "withheld": found["withheld"],
                            "omnibus_untested": found["omnibus_state"], "adjusted_means": any(own.adjusted for own in shown.values())},
        "estimates": estimates,
        "compartment_missing": None if unresolved is None else CompartmentMissingSummary.model_validate(unresolved).model_dump(mode="json"),
        "stratum": source.config.get("stratum"), "warnings": gate_warnings(gate) if gate is not None else [],
        "p_value": p_value, "notes": [*lines, *notes]}).model_dump(mode="json")


def _lines(found, p_value, request, units, compared, images, unit_ledger) -> list[dict[str, Any]]:
    """The lines about n and the test: why there is no p value, what was not tested, and which experiments say nothing."""
    lines: list[dict[str, Any]] = []
    lacking, reason, sizes = found["left_out"], p_value["reason"], Counter(unit.group for unit in units)
    withheld = {row["group_a"] for row in found["withheld"]}
    if p_value["shown"] and lacking:
        lines.append({"code": "groups_not_tested", "conditions": [item["condition"] for item in lacking]})
    elif reason in ("units_needed", "none_chosen") and max(sizes.values(), default=0) < 2:
        p_value["reason"] = "one_unit"
        lines.append({"code": "one_unit"})
    elif reason == "units_needed":
        # A group with too few, unless more of it would not help either; or a pair that too few experiments hold together.
        few = [item for item in lacking if item["condition"] not in withheld]
        apart = [row for row in found["untested"] if row["reason"] == "units_needed"]
        lines.append({"code": "units_needed", "conditions": [item["condition"] for item in few] or [row["group_a"] for row in apart],
                      "needed": max((item["needed"] for item in few or apart), default=1)})
    if reason == "no_variation":
        lines.append({"code": "no_variation"})
    elif flat := [row["group_a"] for row in found["untested"] if row["reason"] == "no_variation"]:
        lines.append({"code": "no_variation", "conditions": flat})
    if aside := [unit for unit in units if (unit.group, unit.unit) not in compared]:
        lines.append({"code": "units_not_compared", "units": sorted({unit.unit for unit in aside}),
                      "conditions": sorted({unit.group for unit in aside}, key=request.conditions.index)})
    if unknown := sum(row["status"] == "experiment_unknown" for row in images):
        lines.append({"code": "images_without_unit", "fields": unknown})
    if empty := [row for row in unit_ledger if row["status"] == "no_values"]:
        lines.append({"code": "units_without_value", "units": sorted({row["experimental_unit"] for row in empty}),
                      "conditions": sorted({row["condition"] for row in empty}, key=request.conditions.index)})
    return lines


def _estimates(found, wanted, metric) -> dict[str, Any] | None:
    """The estimates of a comparison of two groups (comparison-estimates/1.0.0), over the experiments that were compared."""
    (treatment, first), (control, second) = ((group, found["shown"][group].units) for group in wanted)
    paired = found["kind"] == "paired"
    if paired:
        first, second = (sorted(own, key=lambda unit: unit.block) for own in (first, second))
    return comparison_estimates([unit.value for unit in second], [unit.value for unit in first], control_label=control, treatment_label=treatment,
                                design=found["kind"], test=found["test"], metric=metric, pairs=[unit.block for unit in first] if paired else None).model_dump(mode="json")


def _stain_of(selection, gate) -> str | None:
    """The stain that a comparison is about: the measured one, or the one by which nuclei are positive."""
    judged = positive_nuclei_of(selection)
    return getattr(selection, "channel_id", None) or (judged.channel_id if judged is not None else (gate or {}).get("channel_id"))


def _saturated(source: Source, selected) -> dict[str, int]:
    """Cells and images whose brightest pixels were cut off by the camera or the file; they stay in the comparison."""
    if source.saturated is None:
        return {}
    hit = {(row["field_id"], row["region_id"]) for row in selected} & set(source.saturated)
    return {"saturated_observations": len(hit), "saturated_fields": len({fid for fid, _ in hit})}
