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
from collections import OrderedDict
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
from cytellect_analysis.descriptive_contracts import RING_RATIO, OtherStain, positive_nuclei_of
from cytellect_analysis.experiment_layout import (
    ComparedGroup,
    ExperimentLayout,
    comparison_of,
    field_metadata,
)
from cytellect_analysis.experiment_strata import design_sha256
from cytellect_analysis.gfp_selection import gate_of
from cytellect_analysis.nuclear_features import is_feature
from cytellect_analysis.one_colour import common_nuclear
from cytellect_analysis.positive_nuclei_contracts import BrightnessAxis, Source
from cytellect_analysis.recalibration import recalibrated_report
from cytellect_analysis.region_metadata import current_annotations
from cytellect_analysis.regions import Id, RegionModel
from cytellect_analysis.stain_place_contracts import PlaceDecision
from fastapi import Depends, HTTPException
from pydantic import Field, model_validator

from .acquisition import read_missing_records
from .db import fields, revisions, rows_by_id
from .files import STORAGE_FAULTS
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
    # The differences a − b that the researcher chose as [a, b]; absent: every group against the control.
    contrasts: Annotated[list[Annotated[list[ComparedGroup], Field(min_length=2, max_length=2)]], Field(max_length=100)] | None = None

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


class LiveUnit(RegionModel):
    condition: str
    unit: str
    pair: str | None
    value: float
    observations: int
    images: int
    # Whether the mean and the n of its group hold this value. One that has nothing to be compared with is drawn pale.
    compared: bool
    # Its experiment holds groups that were taken with other settings, or the animal was taken in another way than most:
    # drawn hollow, and offered to be left out (``without_other_settings``).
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
    # The images whose background can hold light of the cells, because nuclei and their surroundings leave less than 40% of the place free.
    crowded: list[str] | None
    # The exposure that the values were brought to; None when it is the same in all images, or could not be made up for.
    exposure_ms: float | None


class LivePositiveUnit(RegionModel):
    """The limit of one experiment (or animal), and the histogram of all its nuclei on the common axis."""
    # As in ``LiveUnit.unit``, with the groups that it holds: animals of two groups can have the same number.
    unit: str
    conditions: list[str]
    nuclei: int
    # None while it is not known whether all of them are positive or none (``LiveUndivided``).
    positive: int | None
    limit: float
    # Where the limit stands on the axis, in bins from its left end.
    limit_at: float
    # How many nuclei lie in every bin of the axis.
    counts: list[int]
    # Whether its nuclei make two populations, and where the limit is from.
    divided: bool
    found_from: Source
    # The way in which its images were taken, 0 for that of most: an experiment has a limit for each (positive-nuclei/1.1.0).
    settings: int = 0


class LiveNuclei(RegionModel):
    """Every nucleus that was judged, column by column: its image by its place in ``images``, its number there, and whether
    it is positive (None as long as that is not known). Only the last changes with the slider."""
    image: list[int]
    region: list[int]
    positive: list[bool] | None


class LivePositive(RegionModel):
    shift: float | None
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
    # The images that it does not hold, because the stain that it is about is another one there, or missing.
    other_stains: list[OtherStain]
    saturated_observations: int
    saturated_fields: int
    p_value: PValueState
    # What the screen says beside the figure, in its own words.
    notes: list[ComparisonNote]
    # The sentences of the legend about the brightness, the positive nuclei, saturated cells, the differences, the tests, how the images were
    # taken, and what the researcher left out and corrected, as a saved figure has them.
    legend: list[str]
    # None for a measure that reads no stain.
    brightness: LiveBrightness | None
    # What the differences would be without the experiments that are drawn hollow; None when there are none.
    without_other_settings: WithoutOtherSettings | None
    # Where the stain was measured: in the nucleus, or over the nucleus and the ring around it. None where the request names no place.
    place: PlaceDecision | None
    # The positive nuclei with their limits (positive-nuclei/1.0.0 or 1.1.0); None for another measure.
    positive: LivePositive | None


class LiveUndivided(RegionModel):
    """The answer about positive nuclei whose nuclei make one population in an experiment ("undivided" in ``positive.units``): whether
    all of them are positive or none is not known, so there is no share. The histogram and the limit where the slider starts are
    there; once the researcher sets the slider, also to 0, or names a control without the first antibody (``negative_control``), there is a ``LiveComparison``. The brightness is measured all the same."""
    reason: Literal["positive_nuclei_not_divided"] = "positive_nuclei_not_divided"
    images: list[str]
    positive: LivePositive
    other_stains: list[OtherStain]
    # Which experiments it is about, and a control that holds no nuclei.
    notes: list[ComparisonNote]


class LiveComparisonAnswer(RegionModel):
    # The design that this answers. A kept figure names it, so that it cannot be made of a design that changed meanwhile.
    experiment_sha256: str
    # In the order of the figure; one without a group while no image has one.
    groups: list[LiveGroup]
    # One for each measure asked for; an error code where it has no value in these results.
    comparisons: list[LiveComparison | LiveUndivided | str]
    # Images without values: the detection failed, or its files are gone.
    without_result: list[str]
    # Images that were detected with other settings, or measured in another way, than most: they are not in the figure.
    measured_otherwise: list[str]
    # Images measured before there were rings, of which a measure asks where its stain is. The brightness in their nuclei stands in
    # until they are measured again on the same outlines (``measure_again`` of a run), which needs no question.
    without_rings: list[str]


def _part(model: type[RegionModel], row: dict[str, Any]) -> dict[str, Any]:
    """What the screen shows of a row of the result."""
    return {name: row.get(name, field.default if not field.is_required() else None) for name, field in model.model_fields.items()}


def _positive(judged, nuclei, place: dict[str, int]) -> dict[str, Any]:
    """The limits and their histograms, and every nucleus of the images in the answer, which does not hold those of a control without
    the first antibody. ``place``: that of every image there."""
    images = [place.get(fid) for fid in nuclei.images]
    shown = [index for index, image in enumerate(nuclei.image.tolist()) if images[image] is not None]
    decision = judged.decision.model_dump(mode="json")
    return {"shift": decision["shift"], "axis": decision["axis"], "units": [_part(LivePositiveUnit, row) for row in decision["units"]],
            "nuclei": {"image": [images[index] for index in nuclei.image[shown].tolist()], "region": nuclei.region[shown].tolist(),
                       "positive": judged.positive[shown].tolist() if judged.decision.measured else None}}


def _undivided(judged, source) -> LiveUndivided:
    from cytellect_analysis.experiment_comparison_positive import notes

    nuclei = source.nuclei
    return LiveUndivided.model_validate({"images": nuclei.images, "positive": _positive(judged, nuclei, {fid: index for index, fid in enumerate(nuclei.images)}),
                                         "other_stains": source.other_stains, "notes": notes(nuclei, judged)})


def _without(request: dict[str, Any], control: str | None) -> dict[str, Any]:
    """The groups of a comparison without the control that has no first antibody: it says how bright negative nuclei are."""
    if control is None:
        return request
    return {**request, "conditions": [name for name in request["conditions"] if name != control], "control": None if request["control"] == control else request["control"],
            "contrasts": None if request["contrasts"] is None else [pair for pair in request["contrasts"] if control not in pair]}


def _answer(value: dict[str, Any], judged=None, nuclei=None) -> LiveComparison:
    from cytellect_analysis.experiment_comparison_text import (
        acquisition_sentences,
        brightness_sentences,
        place_sentences,
        positive_sentences,
        test_annotations,
    )
    from cytellect_analysis.saturation import methods_lines as saturation_lines

    images = sorted({row["field_id"] for row in value["plot_data"]})
    place = {fid: index for index, fid in enumerate(images)}
    unit = {(row["condition"], row["experimental_unit"]): index for index, row in enumerate(value["unit_summary"])}
    rows = [row for row in value["plot_data"] if (row["condition"], row["experimental_unit"]) in unit]
    return LiveComparison.model_validate({
        "spec": value["spec"], "measured_in": value["unit"], "images": images,
        "units": [{**_part(LiveUnit, row), "unit": row["experimental_unit"]} for row in value["unit_summary"]],
        "points": {"unit": [unit[row["condition"], row["experimental_unit"]] for row in rows], "image": [place[row["field_id"]] for row in rows],
                   "region": [row["region_id"] for row in rows], "value": [row["value"] for row in rows]},
        "means": [_part(LiveMean, row) for row in value["means"]], "counts": [_part(LiveCount, row) for row in value["counts"]],
        "changes": [_part(LiveChange, row) for row in value["changes"]],
        "comparisons": [_part(LiveDifference, row) for row in value["comparisons"]],
        "omnibus": _part(LiveOmnibus, value["omnibus"]) if value["omnibus"] else None,
        "left_out": [_part(LiveLeftOut, row) for row in value["method_settings"]["left_out"]],
        "other_stains": value.get("other_stains", []),
        **{name: value["selection"].get(name, 0) for name in ("saturated_observations", "saturated_fields")},
        "p_value": value["p_value"], "notes": value["notes"], "legend": [
            *brightness_sentences(value), *place_sentences(value), *positive_sentences(value), *saturation_lines(value["selection"]),
            *test_annotations(value, value["spec"]["conditions"], "value").legend, *acquisition_sentences(value)],
        "without_other_settings": value["without_other_settings"],
        "brightness": _part(LiveBrightness, value["brightness"]) if value["brightness"] else None,
        "place": value.get("place"),
        "positive": None if judged is None else _positive(judged, nuclei, place)})


def way_of(result: dict[str, Any], report: dict[str, Any], fid: str) -> str:
    """How the outlines and the values of an image came about: the settings of the detection, what was subtracted, and whether
    its pixels are those of a picture made for a screen. What its colours are is asked where one is read (one_colour.py). A saved
    set of results (region_cohorts.py) holds images of one way only, so a figure of several could not be kept."""
    config = result["config"]
    return json.dumps([report.get("protocol_version", "1.0.0"), config.get("measurement"), comparable_region_recipe(config["recipe"]),
                       config["field_snapshot"][fid]["image_info"].get("input_mode", "native")], sort_keys=True)


def supported(selection) -> bool:
    """The measures that the saved tables hold. The others need the outlines as well and are left to the statistics job."""
    if selection.source == "field-summary":
        return selection.positivity is None or positive_nuclei_of(selection) is not None
    return selection.source == "region" and gate_of(selection) is None and not is_feature(selection.metric)


def around_nuclei(selection) -> bool:
    """Whether a measure asks what is around the nuclei (stain_ring.py)."""
    return selection.source in ("region", "field-summary") and (
        selection.metric == RING_RATIO or getattr(positive_nuclei_of(selection) or selection, "place", None) not in (None, "nucleus"))


def lacks_rings(result: dict[str, Any]) -> bool:
    """Whether the nuclei of a result were measured before there were rings, and can be measured again on the same outlines."""
    config = result["config"]
    policy = config.get("measurement") or {}
    return config["recipe"].get("region_set_id") == "nuclei" and policy.get("mode") == "raw_intensity" and policy["version"] in ("1.1.0", "1.3.0")


class Read:
    """What was read for one measure. ``left``: the images without values, and those measured in another way."""

    def __init__(self, source: Any, left: tuple[list[str], list[str]], record: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        self.source, self.left = source, left
        self._record: Callable[[dict[str, Any]], dict[str, Any]] | None = record
        self._told: dict[str, Any] | None = None
        self._lock = threading.Lock()

    def told(self, value: dict[str, Any]) -> dict[str, Any]:
        """The result with how its values came about. No limit and no test changes this, so the tables are let go after the first.
        Two answers can ask at once: the second waits for what the first one finds."""
        with self._lock:
            if self._record is not None:
                self._told, self._record = self._record(value), None
        return {**value, "record": self._told}


class Kept:
    """The last sources whose nuclei were judged. While somebody moves the limit between positive and negative nuclei the same
    tables are asked for again and again, and reading them takes a hundred times as long as judging their nuclei."""
    MOST = 4

    def __init__(self) -> None:
        self._sources: OrderedDict[str, Read] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str, read: Callable[[], Read]) -> Read:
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
    kept = Kept()

    def histories(result: dict[str, Any]) -> dict[str, Any]:
        """How the outlines of every image of a result came about; empty where nothing tells it."""
        try:
            return read_json(store.files.get(result["result_dir"], "provenance.json"))["fields"]
        except STORAGE_FAULTS:
            raise
        except (KeyError, OSError, TypeError, ValueError):
            return {}

    def saved(wid: str, images: list[LiveImage], away: list[str] | None) -> tuple[dict[str, dict], dict[str, dict]]:
        """The results that the images are shown with, and the images as they are registered now. ``away``: those that the researcher
        left out."""
        with store.read() as conn:
            results = rows_by_id(conn, revisions, [image.revision_id for image in images])
            registered = {fid: row for fid, row in rows_by_id(conn, fields, [*(image.field_id for image in images), *(away or ())]).items() if row["workspace_id"] == wid}
        if any((result := results.get(image.revision_id)) is None or result["workspace_id"] != wid for image in images):
            raise HTTPException(404, "revision_not_found")
        if any(fid not in registered for fid in away or ()):
            raise HTTPException(404, "field_not_found")
        return results, registered

    def joined(images: list[LiveImage], places: dict[str, dict], away: list[str] | None, results: dict[str, dict], registered: dict[str, dict]):
        """The measured tables of the images as one source, with their place in the experiment and their current pixel size, and
        with how their outlines came about."""
        reports: dict[str, dict] = {}
        found: dict[str, tuple[LiveImage, dict, dict]] = {}
        missing = []
        for image in sorted(images, key=lambda item: item.field_id):
            fid, result = image.field_id, results[image.revision_id]
            if not is_region(result) or fid not in result["config"].get("field_snapshot", {}) or fid not in registered:
                raise HTTPException(404, "field_not_found")
            if result["state"] != "succeeded" or not result["result_dir"]:
                missing.append(fid)
                continue
            if result["id"] not in reports:
                try:
                    reports[result["id"]] = read_json(store.files.get(result["result_dir"], "measurements.json"))
                except STORAGE_FAULTS:
                    raise
                except (OSError, ValueError):
                    reports[result["id"]] = {"field_tables": {}}  # its file is gone or broken: an image without a result
            report = recalibrated_report(reports[result["id"]], fid, registered[fid]["image_info"].get("calibration"))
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
        told = {result["id"]: result for fid, (_, result, _) in found.items() if ways[fid] == usual}
        history = {rid: histories(result) for rid, result in told.items()}
        for fid, (image, result, report) in found.items():
            if ways[fid] != usual:
                continue
            table, current, original = report["field_tables"][fid], registered[fid]["image_info"], result["config"]["field_snapshot"][fid]
            tables[fid] = {**table, "analysis_revision_id": LIVE, "rows": [{**row, "analysis_revision_id": LIVE} for row in table["rows"]]}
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
        joint = {**shown, "analysis_kind": "region-2d", "protocol_version": protocol, "revision_id": LIVE, "recipe": recipe, "field_tables": tables, "field_masks": masks, "field_failures": [],
                 "excluded_failed_fields": [], "exclusions": exclusions, **({"measurement": policy} if policy is not None else {})}
        # The shared code reads reviewed results only; here the researcher is looking at them.
        config = {**shown, "recipe": recipe, "field_ids": sorted(tables), "field_snapshot": snapshot, "exclusions": exclusions, "backgrounds": {},
                  "review_record": {"confirmed_at": time.time()}, **({"measurement": policy} if policy is not None else {})}
        if away is not None:
            config["left_out"] = [{"field_id": fid, **{name: places[fid][name] for name in ("condition", "experimental_unit", "pair")}} for fid in sorted(away)]
        provenance = {"revision_id": LIVE, "fields": {fid: history[found[fid][1]["id"]].get(fid, {}) for fid in tables}}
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
        tables = cache(lambda: joined(body.images, places, body.left_out, results, registered))
        answers: list[LiveComparison | LiveUndivided | str] = []
        left: tuple[list[str], list[str]] | None = None  # the images without values, and those measured in another way
        for measure in body.measures:
            if not supported(measure.selection) or inside:
                answers.append(UNSUPPORTED)  # The others have their figures all the same.
                continue
            judges = positive_nuclei_of(measure.selection)
            groups_compared = _without(request, None if judges is None else judges.negative_control)
            if not groups_compared["conditions"]:
                answers.append("no_valid_selected_measurements")
                continue
            comparison = RegionComparisonRequestV3(mode="region-experimental-unit", version="3.0.0", selection=measure.selection,
                                                   method=measure.method, p_from=measure.p_from, **groups_compared)
            def read(comparison=comparison):
                report, config, provenance, *left = tables()
                return Read(comparison_source(report, config, comparison), tuple(left), lambda value: with_record(value, report, config, provenance)["record"])
            try:
                if judges is not None:
                    key = [wid, measure.selection.model_dump(mode="json", exclude={"positivity": {"shift"}}), comparison.conditions, places, body.left_out,
                           [(image.field_id, image.revision_id, results[image.revision_id]["state"], registered.get(image.field_id, {}).get("image_info"))
                            for image in body.images]]
                    held = kept.get(hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest(), read)
                    judged = judge_source(held.source, comparison)
                else:
                    held, judged = read(), None
                left = held.left
                if judged is not None and not judged.decision.measured:
                    answers.append(_undivided(judged, held.source))
                    continue
                answers.append(_answer(held.told(compare_source(held.source, comparison, judged=judged, nuclei=False)), judged, held.source.nuclei))
            except ValueError as error:
                code = str(error)
                if code not in SAFE_ERROR_CODES:
                    raise
                answers.append(code)
        groups = [LiveGroup(**own.model_dump(), condition=body.experiment.name_of(own)) for own in body.experiment.compared()]
        without, otherwise = tables()[3:] if left is None else left
        return LiveComparisonAnswer(experiment_sha256=design_sha256(body.experiment), groups=groups, comparisons=answers, without_result=without,
                                    measured_otherwise=otherwise, without_rings=sorted(
                                        image.field_id for image in body.images if lacks_rings(results[image.revision_id]) and image.field_id not in without)
                                    if any(around_nuclei(measure.selection) for measure in body.measures) else [])
