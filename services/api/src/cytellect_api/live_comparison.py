"""The comparison of the images as they are now, answered at once (docs/drafts/researcher-flow/plan.md §3).

The figure follows every correction, so it cannot wait for a job of the worker. This route takes the experiment as the
screen has it, also before it is saved, reads the saved measurements of the results it is given, and lets the shared
implementation calculate (region comparison 3.0.0): the values and the tests are the ones a saved comparison has. No result
is stored or changed; a figure that is kept is made by the statistics job, from an immutable set of results, and names the
design that it was shown with (``experiment_sha256``).
"""
import hashlib
import json
import threading
import time
from collections import Counter, OrderedDict
from collections.abc import Callable
from functools import cache
from typing import Annotated, Any, Literal

from cytellect_analysis.common_statistics_contracts import (
    ChangeSize,
    ComparisonNote,
    ComparisonSelection,
    MeanMissing,
    PValueState,
    RegionComparisonRequestV3,
    WithoutOtherSettings,
)
from cytellect_analysis.compartment_review import comparable_region_recipe, recipe_of_field
from cytellect_analysis.descriptive import ReportOfSeveral
from cytellect_analysis.descriptive_contracts import OtherStain, positive_nuclei_of
from cytellect_analysis.experiment_layout import (
    ComparedGroup,
    Contrasts,
    ExperimentLayout,
    comparison_of,
    field_metadata,
)
from cytellect_analysis.experiment_strata import design_sha256
from cytellect_analysis.gfp_selection import gate_of
from cytellect_analysis.nuclear_features import is_feature
from cytellect_analysis.one_colour import common_nuclear
from cytellect_analysis.positive_nuclei_contracts import BrightnessAxis, Source
from cytellect_analysis.region_metadata import current_annotations
from cytellect_analysis.regions import Id, RegionModel
from fastapi import Depends, HTTPException
from pydantic import Field, model_validator

from .acquisition import read_missing_records
from .db import fields, revisions, rows_by_id
from .files import STORAGE_FAULTS
from .live_tables import LiveTables
from .region_cohorts import how_shown, images_of, nuclei_shown
from .regions import is_region
from .request_body import Checked
from .storage import read_json

LIVE = "live"
UNSUPPORTED = "live_comparison_unsupported"
# Nucleoli and nucleoplasm: a nucleus in which none was found has no value, and the researcher has to see which these are.
INSIDE_NUCLEI = "fiji_nuclear_compartment"


class LiveImage(RegionModel):
    """An image with the result to read."""
    field_id: Id
    revision_id: Id


class LiveMeasure(RegionModel):
    """What is measured, and the choices a researcher can make about its test (RegionComparisonRequestV3)."""
    selection: ComparisonSelection
    method: Literal["automatic", "rank"] = "automatic"
    p_from: Literal[2, 3] = 3


class LiveComparisonRequest(RegionModel):
    experiment: ExperimentLayout
    images: Annotated[list[LiveImage], Field(min_length=1)]
    # The images that the researcher left out, which the legend names. Absent: not known.
    left_out: list[Id] | None = None
    # The measure of the figure, and those of the small figures beside it.
    measures: Annotated[list[LiveMeasure], Field(min_length=1, max_length=16)]
    # Differences a − b as [a, b] in the place of those of the experiment.
    contrasts: Contrasts | None = None

    @model_validator(mode="after")
    def one_result_per_image(self):
        if len({image.field_id for image in self.images}) != len(self.images):
            raise ValueError("live_comparison_duplicate_image")
        if {image.field_id for image in self.images} & {*(self.left_out or ())}:
            raise ValueError("live_comparison_left_out_image")
        return self


class LivePoints(RegionModel):
    """Every value shown, column by column: the unit and the image by their place in ``units`` and ``images``."""
    unit: list[int]
    image: list[int]
    region: list[int | None]
    value: list[float]


class LiveGroup(ComparedGroup):
    """A group of the figure with the name it has there."""
    condition: str


class LiveUnitName(RegionModel):
    """What a run or an animal of the experiment is called in the figure: two animals of one number are two, and are told
    apart there by their groups. So the screen joins, colours and counts the same ones as the comparison."""
    unit_id: str
    unit: str


class LiveUnit(RegionModel):
    condition: str
    unit: str
    pair: str | None
    value: float
    observations: int
    images: int
    # Whether the mean and the n of its group hold this value. One that has nothing to be compared with is drawn pale.
    compared: bool
    # Its run holds groups that were taken with other settings: drawn hollow, and offered to be left out (``without_other_settings``).
    other_settings: bool


class LiveCount(RegionModel):
    """What stands in one group of the figure."""
    condition: str
    observations: int
    selected_fields: int
    experimental_units: int
    cut_observations: int


class LiveMean(RegionModel):
    """The line of a group: the mean over the units that are ``compared``. A group whose values lie on different scales has none, and is
    drawn without a line."""
    condition: str
    mean: float | None
    mean_missing_reason: MeanMissing | None
    n: int
    # The 95% interval as the saved figure draws it: from three compared units on, where anything is tested.
    ci_low: float | None
    ci_high: float | None


class LiveTick(RegionModel):
    value: float
    text: str


class LiveAxis(RegionModel):
    """The value axis of the saved figure. ``multiplier``: what its numbers are in, such as ×10⁶; else empty."""
    bottom: float
    top: float
    ticks: list[LiveTick]
    multiplier: str


class LiveBracket(RegionModel):
    """What stands above two groups in the saved figure."""
    left: str
    right: str
    lines: list[str]


class LiveChange(RegionModel):
    """What changes from b to a, whether or not it is tested, with the means of both over the values that this difference
    compares. The lines of the figure (``means``) can be others: a group can have further units, which another difference
    compares or none, so a line can even stand below another one of which its group is higher in every experiment."""
    group_a: str
    group_b: str
    mean_a: float | None
    mean_b: float | None
    mean_missing_reason: MeanMissing | None
    # The size as it is read, with its interval where it was tested; absent where the images were taken so differently that the
    # difference may come from it.
    change: ChangeSize | None
    # The third group that joins the two, where too few experiments hold both.
    through: list[str]


class LiveDifference(LiveChange):
    """The difference a − b with its test."""
    n_a: int
    n_b: int
    p_value: float
    p_holm: float


class LiveOmnibus(RegionModel):
    method: str
    p_value: float
    # The groups that it compares: not those with too few experiments.
    conditions: list[str]


class LiveLeftOut(RegionModel):
    """A group that is drawn and not tested, and how many experiments or animals it lacks."""
    condition: str
    units: int
    needed: int


class LiveBrightness(RegionModel):
    """How the brightness was compared, in short; what is said beside the figure stands in ``notes``."""
    # Of all images alike: a background that is missing in one of them (``without_background``) is subtracted from none.
    basis: Literal["above_background", "as_recorded"]
    without_background: list[str]
    # The exposure that the values were brought to; None when it is the same in all images, or could not be made up for.
    exposure_ms: float | None


class LivePositiveUnit(RegionModel):
    """The limit of one experiment (or animal), and the histogram of all its nuclei on the common axis."""
    # As in ``LiveUnit.unit``, with the groups that it holds: animals of two groups can have the same number.
    unit: str
    conditions: list[str]
    nuclei: int
    positive: int
    limit: float
    # Where the limit stands on the axis, in bins from its left end.
    limit_at: float
    # How many nuclei lie in every bin of the axis.
    counts: list[int]
    # Whether its nuclei make two populations, and where the limit is from.
    divided: bool
    found_from: Source


class LiveNuclei(RegionModel):
    """Every nucleus that was judged, column by column: its image by its place in ``images``, its number there, and whether
    it is positive. Only the last changes with the slider."""
    image: list[int]
    region: list[int]
    positive: list[bool]


class LivePositive(RegionModel):
    shift: float
    axis: BrightnessAxis
    units: list[LivePositiveUnit]
    nuclei: LiveNuclei


class LiveComparison(RegionModel):
    # As the calculation filled it in: the design it found and the test it used. Sent to the statistics job, it keeps this figure.
    spec: RegionComparisonRequestV3
    # a.u., px² or µm², or what a count or a proportion is of.
    measured_in: str
    images: list[str]
    units: list[LiveUnit]
    points: LivePoints
    means: list[LiveMean]
    counts: list[LiveCount]
    changes: list[LiveChange]
    comparisons: list[LiveDifference]
    omnibus: LiveOmnibus | None
    left_out: list[LiveLeftOut]
    saturated_observations: int
    saturated_fields: int
    p_value: PValueState
    # What the screen says beside the figure, in its own words.
    notes: list[ComparisonNote]
    # What the saved figure draws, so that the screen draws the same. ``runs``: those that have a colour, in its order; none where the
    # groups have the colours.
    axis: LiveAxis
    runs: list[str]
    brackets: list[LiveBracket]
    # The images that it does not hold, because the stain that it is about is another one there, or missing.
    other_stains: list[OtherStain]
    # The legend for a paper, sentence by sentence: what the figure shows, n, the differences and tests, then how the images were taken, what
    # the researcher left out and corrected, and saturated cells. As a saved figure has it.
    legend: list[str]
    # What the differences would be without the runs that are drawn hollow; None when there are none.
    without_other_settings: WithoutOtherSettings | None
    # None for a measure that reads no stain.
    brightness: LiveBrightness | None
    # The positive nuclei with their limits (positive-nuclei/1.0.0); None for another measure.
    positive: LivePositive | None


class LiveComparisonAnswer(RegionModel):
    # The design that this answers. A kept figure names it, so that it cannot be made of a design that changed meanwhile.
    experiment_sha256: str
    # In the order of the figure; one without a group while no image has one.
    groups: list[LiveGroup]
    # In the order of the experiment; those that hold an image of a group.
    units: list[LiveUnitName]
    # One for each measure asked for; an error code where it has no value in these results.
    comparisons: list[LiveComparison | str]
    # Images without values: the detection failed, or its files are gone.
    without_result: list[str]
    # Images that were detected with other settings, or measured in another way, than most: they are not in the figure.
    measured_otherwise: list[str]


def _part(model: type[RegionModel], row: dict[str, Any]) -> dict[str, Any]:
    """What the screen shows of a row of the result."""
    return {name: row.get(name) for name in model.model_fields}


def _positive(judged, nuclei, place: dict[str, int]) -> dict[str, Any]:
    """The limits and their histograms, and every nucleus. ``place``: that of every image in the answer."""
    images = [place[fid] for fid in nuclei.images]
    decision = judged.decision.model_dump(mode="json")
    return {"shift": decision["shift"], "axis": decision["axis"], "units": [_part(LivePositiveUnit, row) for row in decision["units"]],
            "nuclei": {"image": [images[index] for index in nuclei.image.tolist()], "region": nuclei.region.tolist(), "positive": judged.positive.tolist()}}


def _answer(value: dict[str, Any], judged=None, nuclei=None) -> LiveComparison:
    from cytellect_analysis.figure_legend import screen_legend
    from cytellect_analysis.publication_figure import screen_figure

    images, figure = sorted({row["field_id"] for row in value["plot_data"]}), screen_figure(value)
    place = {fid: index for index, fid in enumerate(images)}
    unit = {(row["condition"], row["experimental_unit"]): index for index, row in enumerate(value["unit_summary"])}
    rows = [row for row in value["plot_data"] if (row["condition"], row["experimental_unit"]) in unit]
    return LiveComparison.model_validate({
        "spec": value["spec"], "measured_in": value["unit"], "images": images,
        "units": [{**_part(LiveUnit, row), "unit": row["experimental_unit"]} for row in value["unit_summary"]],
        "points": {"unit": [unit[row["condition"], row["experimental_unit"]] for row in rows], "image": [place[row["field_id"]] for row in rows],
                   "region": [row["region_id"] for row in rows], "value": [row["value"] for row in rows]},
        "means": [{**_part(LiveMean, row), **dict(zip(("ci_low", "ci_high"), figure["intervals"][row["condition"]] or (None, None), strict=True))} for row in value["means"]],
        **{name: figure[name] for name in ("axis", "runs", "brackets")}, "counts": [_part(LiveCount, row) for row in value["counts"]],
        "changes": [_part(LiveChange, row) for row in value["changes"]],
        "comparisons": [_part(LiveDifference, row) for row in value["comparisons"]],
        "omnibus": _part(LiveOmnibus, value["omnibus"]) if value["omnibus"] else None,
        "left_out": [_part(LiveLeftOut, row) for row in value["method_settings"]["left_out"]],
        **{name: value["selection"].get(name, 0) for name in ("saturated_observations", "saturated_fields")},
        "p_value": value["p_value"], "other_stains": value.get("other_stains", []), "notes": value["notes"], "legend": screen_legend(value),
        "without_other_settings": value["without_other_settings"], "brightness": _part(LiveBrightness, value["brightness"]) if value["brightness"] else None,
        "positive": None if judged is None else _positive(judged, nuclei, place)})


def way_of(result: dict[str, Any], report: dict[str, Any], fid: str) -> str:
    """How the outlines and the values of an image came about: the settings of the detection, what was subtracted, and whether
    its pixels are those of a picture made for a screen. What its colours are is asked where one is read (one_colour.py). A saved set of results (region_cohorts.py) holds images of one way only, so a figure of
    several could not be kept."""
    config = result["config"]
    return json.dumps([report.get("protocol_version", "1.0.0"), config.get("measurement"), comparable_region_recipe(config["recipe"]),
                       config["field_snapshot"][fid]["image_info"].get("input_mode", "native")], sort_keys=True)


def supported(selection) -> bool:
    """The measures that the saved tables hold. The others need the outlines as well and are left to the statistics job.
    Whether a background is subtracted is not asked for: it follows from the images (brightness.py)."""
    if selection.source == "field-summary":
        return selection.positivity is None or positive_nuclei_of(selection) is not None
    return (selection.source == "region" and gate_of(selection) is None and not is_feature(selection.metric)
            and not selection.metric.endswith("_corrected"))


class Kept:
    """The last sources whose nuclei were judged. While somebody moves the limit between positive and negative nuclei the same
    tables are asked for again and again, and reading them takes a hundred times as long as judging their nuclei."""
    MOST = 4

    def __init__(self) -> None:
        self._sources: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str, read: Callable[[], Any]) -> Any:
        with self._lock:
            if key in self._sources:
                self._sources.move_to_end(key)
                return self._sources[key]
        source = read()
        with self._lock:
            self._sources[key] = source
            while len(self._sources) > self.MOST:
                self._sources.popitem(last=False)
        return source


def register_live_comparison_routes(api, store, owner, workspace):
    Owner = Annotated[str, Depends(owner)]
    kept, held = Kept(), LiveTables()
    api.state.live_tables = held

    def histories(result: dict[str, Any]) -> dict[str, Any]:
        """How the outlines of every image of a result came about; empty where nothing tells it."""
        try:
            return read_json(store.files.get(result["result_dir"], "provenance.json"))["fields"]
        except STORAGE_FAULTS:
            raise
        except (KeyError, OSError, TypeError, ValueError):
            return {}

    def saved(wid: str, images: list[LiveImage], away: list[str] | None) -> tuple[dict[str, dict], dict[str, dict]]:
        """The results that the images are shown with, and the images as they are registered now, also those that the researcher
        left out (``away``)."""
        with store.read() as conn:
            results = rows_by_id(conn, revisions, [image.revision_id for image in images])
            registered = {fid: row for fid, row in rows_by_id(conn, fields, [*(image.field_id for image in images), *(away or ())]).items() if row["workspace_id"] == wid}
        if any((result := results.get(image.revision_id)) is None or result["workspace_id"] != wid for image in images):
            raise HTTPException(404, "revision_not_found")
        if any(fid not in registered for fid in away or ()):
            raise HTTPException(404, "field_not_found")
        return results, registered

    def joined(images: list[LiveImage], places: dict[str, dict], results: dict[str, dict], registered: dict[str, dict], away: list[str] | None):
        """The measured tables of the images as one source, with their place in the experiment and their current pixel size, and
        with how their outlines came about."""
        reports: dict[str, dict] = {}
        history: dict[str, dict] = {}
        found: dict[str, tuple[LiveImage, dict, dict]] = {}
        missing, shared = [], Counter(image.revision_id for image in images)
        for image in sorted(images, key=lambda item: item.field_id):
            fid, result = image.field_id, results[image.revision_id]
            if not is_region(result) or fid not in result["config"].get("field_snapshot", {}) or fid not in registered:
                raise HTTPException(404, "field_not_found")
            if result["state"] != "succeeded" or not result["result_dir"]:
                missing.append(fid)
                continue
            def saved_report(result=result):
                if result["id"] in reports:
                    return reports[result["id"]]
                try:
                    report = read_json(store.files.get(result["result_dir"], "measurements.json"))
                except STORAGE_FAULTS:
                    raise
                except (OSError, ValueError):
                    report = {"field_tables": {}}  # its file is gone or broken: an image without a result
                if shared[result["id"]] > 1:  # else nobody asks for it again, and a thousand of them fill the memory
                    reports[result["id"]] = report
                return report

            def saved_history(result=result):
                if result["id"] not in history:
                    history[result["id"]] = histories(result)
                return history[result["id"]]
            report = held.report(result, fid, registered[fid]["image_info"].get("calibration"), LIVE, saved_report, saved_history)
            if fid in report["field_tables"]:
                found[fid] = image, result, report
            else:
                missing.append(fid)
        if not found:
            raise HTTPException(409, "analysis_not_ready")
        # Only values that came about in one way are compared, as in a saved set of results.
        ways = {fid: way_of(result, report, fid) for fid, (_, result, report) in found.items()}
        usual = max(sorted(set(ways.values())), key=list(ways.values()).count)
        otherwise = [fid for fid, way in ways.items() if way != usual]
        _, first, report = found[next(fid for fid, way in ways.items() if way == usual)]
        recipe, protocol, policy = first["config"]["recipe"], report.get("protocol_version", "1.0.0"), report.get("measurement")
        tables, masks, snapshot, exclusions = {}, {}, {}, []
        for fid, (image, result, report) in found.items():
            if ways[fid] != usual:
                continue
            table, current, original = report["field_tables"][fid], registered[fid]["image_info"], result["config"]["field_snapshot"][fid]
            tables[fid] = table
            masks[fid] = report["field_masks"][fid]
            snapshot[fid] = {**original, "image_info": current_annotations(original["image_info"], current),
                             "metadata": places.get(fid, {})}
            exclusions += [item for item in result["config"].get("exclusions", []) if item["field_id"] == fid]
        # Each image shows its nuclei with a colour of its own, whatever ID that has there, as in a saved set of results.
        order = sorted(tables, key=lambda fid: (registered[fid]["position"] is None, registered[fid]["position"], fid))
        nuclei = {fid: nuclei_shown(found[fid][1]["config"], fid) for fid in order}
        most = common_nuclear(images_of(order, snapshot, nuclei))
        recipe = recipe if most is None else recipe_of_field(recipe, most)
        shown = how_shown(order, nuclei, recipe)
        joint = ReportOfSeveral({**shown, "analysis_kind": "region-2d", "protocol_version": protocol, "revision_id": LIVE, "recipe": recipe, "field_tables": tables, "field_masks": masks, "field_failures": [],
                 "excluded_failed_fields": [], "exclusions": exclusions, **({"measurement": policy} if policy is not None else {})})
        # Saved results never change: their names say what the figure is made of, and not every number has to be read for that.
        joint.checked["fingerprint"] = hashlib.sha256(json.dumps([[fid, found[fid][1]["id"], snapshot[fid]] for fid in order], sort_keys=True).encode()).hexdigest()
        # The shared code reads reviewed results only; here the researcher is looking at them.
        config = {**shown, "recipe": recipe, "field_ids": sorted(tables), "field_snapshot": snapshot, "exclusions": exclusions, "backgrounds": {},
                  "review_record": {"confirmed_at": time.time()}, **({"measurement": policy} if policy is not None else {})}
        if away is not None:
            config["left_out"] = [{"field_id": fid, **{name: places[fid][name] for name in ("condition", "experimental_unit", "pair")}} for fid in sorted(away)]
        provenance = {"revision_id": LIVE, "fields": {fid: found[fid][2]["history"] for fid in tables}}
        return joint, config, provenance, sorted(missing), sorted(otherwise)

    @api.post("/v1/workspaces/{wid}/live-comparison", response_model=LiveComparisonAnswer)
    def compare(wid: str, body: Checked[LiveComparisonRequest], who: Owner):
        from cytellect_analysis.common_statistics import SAFE_ERROR_CODES, comparison_source
        from cytellect_analysis.experiment_comparison_result import (
            compare_source,
            judge_source,
            with_record,
        )

        workspace(wid, who)
        read_missing_records(store, wid)
        places = {fid: own.model_dump(mode="json") for fid, own in field_metadata(body.experiment, [*(image.field_id for image in body.images), *(body.left_out or ())]).items()}
        request = comparison_of(body.experiment, body.contrasts)
        results, registered = saved(wid, body.images, body.left_out)
        # Nucleoli and nucleoplasm are results of their own; a figure is of one kind of outlines.
        inside = any((results[image.revision_id]["config"].get("recipe") or {}).get("source") == INSIDE_NUCLEI for image in body.images)
        tables = cache(lambda: joined(body.images, places, results, registered, body.left_out))
        answers: list[LiveComparison | str] = []
        left: tuple[list[str], list[str]] | None = None  # the images without values, and those measured in another way
        for measure in body.measures:
            if not supported(measure.selection) or inside:
                answers.append(UNSUPPORTED)  # The others have their figures all the same.
                continue
            comparison = RegionComparisonRequestV3(mode="region-experimental-unit", version="3.0.0", selection=measure.selection,
                                                   method=measure.method, p_from=measure.p_from, **request)
            def read(comparison=comparison):
                *about, without, otherwise = tables()
                return comparison_source(about[0], about[1], comparison), tuple(about), (without, otherwise)
            try:
                if positive_nuclei_of(measure.selection) is not None:
                    key = [wid, measure.selection.model_dump(mode="json", exclude={"positivity": {"shift"}}), comparison.conditions, places, body.left_out,
                           [(image.field_id, image.revision_id, results[image.revision_id]["state"], registered.get(image.field_id, {}).get("image_info"))
                            for image in body.images]]
                    source, about, left = kept.get(hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest(), read)
                    judged = judge_source(source, comparison)
                else:
                    (source, about, left), judged = read(), None
                value = with_record(compare_source(source, comparison, judged=judged, nuclei=False), *about)
                answers.append(_answer(value, judged, source.nuclei))
            except ValueError as error:
                code = str(error)
                if code not in SAFE_ERROR_CODES:
                    raise
                answers.append(code)
        groups = [LiveGroup(**own.model_dump(), condition=body.experiment.name_of(own)) for own in body.experiment.compared()]
        named = {body.experiment.fields[fid].unit_id: own["experimental_unit"] for fid, own in places.items() if own.get("experimental_unit") is not None}
        units = [LiveUnitName(unit_id=own.id, unit=named[own.id]) for own in body.experiment.units if own.id in named]
        without, otherwise = tables()[3:] if left is None else left
        return LiveComparisonAnswer(experiment_sha256=design_sha256(body.experiment), groups=groups, units=units, comparisons=answers, without_result=without,
                                    measured_otherwise=otherwise)
