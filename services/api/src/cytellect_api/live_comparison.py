"""The comparison of the images as they are now, answered at once (docs/drafts/researcher-flow/plan.md §3).

The figure follows every correction, so it cannot wait for a job of the worker. This route reads the saved measurements of
the results it is given and lets the shared implementation calculate (region comparison 3.0.0): the values and the tests
are the ones a saved comparison has. Nothing is stored and nothing is changed; a figure that is kept is made by the
statistics job, from an immutable set of results.
"""
import time
from typing import Annotated, Any

from cytellect_analysis.common_statistics_contracts import (
    ComparisonNote,
    PValueState,
    RegionComparisonRequestV3,
)
from cytellect_analysis.gfp_selection import gate_of
from cytellect_analysis.nuclear_features import is_feature
from cytellect_analysis.recalibration import recalibrated_report
from cytellect_analysis.region_comparison_contracts import Condition, Text
from cytellect_analysis.region_metadata import current_annotations
from cytellect_analysis.regions import Id, RegionModel
from fastapi import Depends, HTTPException
from pydantic import Field, model_validator
from sqlalchemy import select

from .acquisition import read_missing_records
from .db import fields, revisions
from .regions import is_region
from .storage import read_json

LIVE = "live"


class LiveImage(RegionModel):
    """An image with the result to read, and its place in the experiment as the screen shows it."""
    field_id: Id
    revision_id: Id
    condition: Condition | None = None
    experimental_unit: Text | None = None
    # The experiment or animal, when it holds several groups.
    pair: Text | None = None


class LiveComparisonRequest(RegionModel):
    images: Annotated[list[LiveImage], Field(min_length=1, max_length=5000)]
    # The measure of the figure, and those of the small figures beside it.
    comparisons: Annotated[list[RegionComparisonRequestV3], Field(min_length=1, max_length=16)]

    @model_validator(mode="after")
    def one_result_per_image(self):
        if len({image.field_id for image in self.images}) != len(self.images):
            raise ValueError("live_comparison_duplicate_image")
        return self


class LivePoints(RegionModel):
    """Every value shown, column by column: the unit and the image by their place in ``units`` and ``images``."""
    unit: list[int]
    image: list[int]
    region: list[int | None]
    value: list[float]


class LiveUnit(RegionModel):
    condition: str
    unit: str
    pair: str | None
    value: float
    observations: int
    images: int


class LiveComparison(RegionModel):
    # As the calculation filled it in: the design it found and the test it used.
    spec: RegionComparisonRequestV3
    unit_name: str
    images: list[str]
    units: list[LiveUnit]
    points: LivePoints
    counts: list[dict[str, Any]]
    comparisons: list[dict[str, Any]]
    omnibus: dict[str, Any] | None
    left_out: list[dict[str, Any]]
    selection: dict[str, Any]
    p_value: PValueState
    notes: list[ComparisonNote]


class LiveComparisonAnswer(RegionModel):
    # One for each comparison asked for; an error code where its measure has no value in these results.
    comparisons: list[LiveComparison | str]
    # Images whose result has no measurement (the detection failed), or one made in another way than most of the others.
    without_result: list[str]


def _answer(value: dict[str, Any]) -> LiveComparison:
    images = sorted({row["field_id"] for row in value["plot_data"]})
    place = {fid: index for index, fid in enumerate(images)}
    unit = {(row["condition"], row["experimental_unit"]): index for index, row in enumerate(value["unit_summary"])}
    rows = [row for row in value["plot_data"] if (row["condition"], row["experimental_unit"]) in unit]
    return LiveComparison.model_validate({
        "spec": value["spec"], "unit_name": value["unit"], "images": images,
        "units": [{"condition": row["condition"], "unit": row["experimental_unit"], "pair": row["pair"], "value": row["value"],
                   "observations": row["observations"], "images": row["images"]} for row in value["unit_summary"]],
        "points": {"unit": [unit[row["condition"], row["experimental_unit"]] for row in rows], "image": [place[row["field_id"]] for row in rows],
                   "region": [row["region_id"] for row in rows], "value": [row["value"] for row in rows]},
        "counts": value["counts"], "comparisons": value["comparisons"], "omnibus": value["omnibus"],
        "left_out": value["method_settings"]["left_out"], "selection": value["selection"], "p_value": value["p_value"], "notes": value["notes"]})


def supported(comparison: RegionComparisonRequestV3) -> bool:
    """The measures that the saved tables hold. The others need the outlines as well and are left to the statistics job."""
    selection = comparison.selection
    if selection.source == "field-summary":
        return selection.positivity is None
    return selection.source == "region" and gate_of(selection) is None and not is_feature(selection.metric)


def register_live_comparison_routes(api, store, owner, workspace):
    Owner = Annotated[str, Depends(owner)]

    def joined(wid: str, images: list[LiveImage]):
        """The measured tables of the images as one source, with their place in the experiment and their current pixel size."""
        with store.read() as conn:
            wanted = {image.revision_id for image in images}
            results = {row["id"]: dict(row) for row in conn.execute(select(revisions).where(
                revisions.c.workspace_id == wid, revisions.c.id.in_(wanted))).mappings()}
            registered = {row["id"]: dict(row) for row in conn.execute(select(fields).where(
                fields.c.workspace_id == wid, fields.c.id.in_({image.field_id for image in images}))).mappings()}
        if wanted - set(results):
            raise HTTPException(404, "revision_not_found")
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
                reports[result["id"]] = read_json(store.files.get(result["result_dir"], "measurements.json"))
            report = recalibrated_report(reports[result["id"]], fid, registered[fid]["image_info"].get("calibration"))
            if fid in report["field_tables"]:
                found[fid] = image, result, report
            else:
                missing.append(fid)
        if not found:
            raise HTTPException(409, "analysis_not_ready")
        # Only values that were measured in one way are compared: with the background subtracted, or as they are.
        ways = {fid: report.get("protocol_version", "1.0.0") for fid, (_, _, report) in found.items()}
        protocol = max(sorted(set(ways.values())), key=list(ways.values()).count)
        missing += [fid for fid, way in ways.items() if way != protocol]
        _, first, report = found[next(fid for fid, way in ways.items() if way == protocol)]
        recipe, policy = first["config"]["recipe"], report.get("measurement")
        tables, snapshot, exclusions = {}, {}, []
        for fid, (image, result, report) in found.items():
            if ways[fid] != protocol:
                continue
            table, current, original = report["field_tables"][fid], registered[fid]["image_info"], result["config"]["field_snapshot"][fid]
            tables[fid] = {**table, "analysis_revision_id": LIVE, "rows": [{**row, "analysis_revision_id": LIVE} for row in table["rows"]]}
            snapshot[fid] = {**original, "image_info": current_annotations(original["image_info"], current),
                             "metadata": {**(original.get("metadata") or {}), "condition": image.condition,
                                          "experimental_unit": image.experimental_unit, "pair": image.pair}}
            exclusions += [item for item in result["config"].get("exclusions", []) if item["field_id"] == fid]
        joint = {"analysis_kind": "region-2d", "protocol_version": protocol, "revision_id": LIVE, "recipe": recipe, "field_tables": tables, "field_failures": [],
                 "excluded_failed_fields": [], "exclusions": exclusions, **({"measurement": policy} if policy is not None else {})}
        # The shared code reads reviewed results only; here the researcher is looking at them.
        config = {"recipe": recipe, "field_ids": sorted(tables), "field_snapshot": snapshot, "exclusions": exclusions, "backgrounds": {},
                  "review_record": {"confirmed_at": time.time()}, **({"measurement": policy} if policy is not None else {})}
        return joint, config, sorted(missing)

    @api.post("/v1/workspaces/{wid}/live-comparison", response_model=LiveComparisonAnswer)
    def compare(wid: str, body: LiveComparisonRequest, who: Owner):
        from cytellect_analysis.common_statistics import SAFE_ERROR_CODES, analyze_region_comparison

        workspace(wid, who)
        if not all(supported(comparison) for comparison in body.comparisons):
            raise HTTPException(422, "live_comparison_unsupported")
        read_missing_records(store, wid)
        report, config, missing = joined(wid, body.images)
        answers: list[LiveComparison | str] = []
        for comparison in body.comparisons:
            try:
                answers.append(_answer(analyze_region_comparison(report, config, comparison)))
            except ValueError as error:
                code = str(error)
                if code not in SAFE_ERROR_CODES:
                    raise
                answers.append(code)
        return LiveComparisonAnswer(comparisons=answers, without_result=missing)
