"""Additive, owned generic-region endpoints sharing the existing job lifecycle."""

import hashlib
import io
import json
import math
from itertools import chain
from typing import Annotated, Literal

import numpy as np
from cytellect_analysis.display_contracts import (
    PREVIEW_DISPLAY_HEADER,
    REGION_PREVIEW_PNG_RESPONSE,
    OriginalRgbPreviewMetadata,
    RegionPreviewDisplayMetadata,
)
from cytellect_analysis.field_bands import BAND_PIXELS, closing_files
from cytellect_analysis.gfp_gate import (
    apply_control_gate,
    apply_exploratory_gate,
    control_thresholds,
    exploratory_thresholds,
)
from cytellect_analysis.gfp_selection import binding_kind, outlines_cells
from cytellect_analysis.images import (
    LIST_RANGE,
    REDUCED_SIDES,
    beside_pixels,
    open_tiff,
    read_pixels,
    render_preview_with_display,
    sha256,
)
from cytellect_analysis.import_words import axis_note, reading_lines
from cytellect_analysis.masks import outline_corners
from cytellect_analysis.one_colour import known_id
from cytellect_analysis.plane_pictures import drawn_as_before, reduction
from cytellect_analysis.region_contracts import (
    DISPLAY_NAME,
    RegionAnalysisRequest,
    RegionFieldInput,
    RegionFieldMetadata,
    RegionImageInfo,
    RegionMaskEdit,
    RegionMetadataEdit,
    RegionReportType,
    region_report_from_json,
    region_request_config,
    validate_region_report_policy,
)
from cytellect_analysis.region_measurement_v2 import region_table_from_json
from cytellect_analysis.region_metadata import region_metadata_child_config
from cytellect_analysis.saved_report import read_report, table_parts
from fastapi import Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import JSONResponse
from PIL import Image
from pydantic import BaseModel, Field, FiniteFloat, ValidationError, computed_field, model_validator
from sqlalchemy import Text, and_, cast, or_, select

from .acquisition import current_report, read_missing_records
from .columns import VARY, Columns, InColumns, in_pieces, steps
from .db import (
    fields,
    jobs,
    revisions,
    row_order,
    rows_by_id,
)
from .openapi import register_contract_schemas
from .planning import bind_revision_plan, inherit_plan_resolution
from .region_enqueue import enqueue_region, validate_region_request
from .region_ome import register_region_ome_routes
from .registration import OmeInput, receive_field
from .request_body import Checked
from .results import require_result, result_file
from .storage import read_json
from .workspace_selection import selection_at, still_adopted


class RegionFieldView(BaseModel):
    id: str
    workspace_id: str
    metadata: RegionFieldMetadata
    image_info: RegionImageInfo
    synthetic: bool
    display_name: str | None = None

    @computed_field(description="How an import read it, in words: one line for each thing that can be seen or changed")  # type: ignore[prop-decorator]
    @property
    def reading_lines(self) -> list[str]:
        return [] if self.image_info.reading is None else reading_lines(self.image_info.reading.model_dump())

    @computed_field(description="What of the reading changes the values, for the axis of a figure of this field")  # type: ignore[prop-decorator]
    @property
    def axis_note(self) -> str | None:
        return None if self.image_info.reading is None else axis_note(self.image_info.reading.model_dump())


class WaitingEdit(BaseModel):
    """A correction of a field's outlines (`target`) that was accepted: its job, the revision it makes and the one it corrects. It is
    not measured yet (`waiting`: why it waits for more than its turn), or `kept`: measured and not adopted, because that would take away
    outlines that were adopted while it waited. `operation`, `ids` and `polygon`: what was corrected, as it was asked for."""
    job_id: str
    revision_id: str
    corrected_revision_id: str
    field_id: str
    target: str | None
    state: Literal["queued", "running", "kept"]
    waiting: str | None
    operation: Literal["add", "replace", "delete", "merge", "split", "exclude"]
    ids: list[int]
    polygon: list[tuple[float, float]]


def what_was_corrected(config, corrected) -> dict:
    """Of a revision that a correction makes. One without an edit of outlines leaves out regions that the one it corrects has."""
    if edit := config.get("region_edit"):
        return {key: edit[key] for key in ("operation", "ids", "polygon")}
    before = {(one["field_id"], one["region_id"]) for one in corrected["exclusions"]}
    return {"operation": "exclude", "polygon": [], "ids": [one["region_id"] for one in config["exclusions"]
                                                           if one["region_id"] is not None and (one["field_id"], one["region_id"]) not in before]}


def is_region(value):
    return value.get("config", value.get("image_info", {})).get("analysis_kind",
           value.get("image_info", {}).get("kind")) == "region-2d"


def require_compartment_revision(rev):
    """A compartment-summary selection needs nucleoplasm derived from adopted nucleoli."""
    from cytellect_analysis.compartment_observations import require_compartment_source

    try:
        require_compartment_source(rev["config"].get("recipe"))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def require_gfp_gate_source(rev, selection):
    """A GFP nucleus filter needs adopted nuclear identity, known controls and the GFP channel.

    The worker repeats the full binding against the saved nuclear rows; these are
    the immediate request-level refusals.
    """
    gate = getattr(selection, "gfp_gate", None)
    if gate is None:
        return
    try:
        binding_kind(rev["config"].get("recipe"))
        recipe = rev["config"].get("recipe", {})
        if outlines_cells(recipe) != (getattr(gate, "unit", "nucleus") == "cell_roi"):
            raise ValueError("gfp_gate_nuclear_source_invalid")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    snapshot = rev["config"].get("field_snapshot", {})
    if set(gate.control_field_ids) - set(snapshot):
        raise HTTPException(422, "gfp_gate_unknown_control_field")
    if not any(known_id(gate.gfp_channel_id, field["image_info"].get("channels", [])) for field in snapshot.values()):
        raise HTTPException(422, "gfp_gate_channel_unknown")


class GfpGateField(BaseModel):
    field_id: Annotated[str, Field(min_length=1, max_length=100)]
    revision_id: Annotated[str, Field(min_length=1, max_length=100)]
    control: bool = False


class GfpGateRequest(BaseModel):
    gfp_channel_id: Annotated[str, Field(min_length=1, max_length=100)]
    percentile: Annotated[float, Field(ge=50, lt=100)] = 99.0
    fields: Annotated[list[GfpGateField], Field(min_length=1)]
    method: Literal["negative_control", "manual", "batch_otsu"] = "negative_control"
    threshold: FiniteFloat | None = None
    values: Literal["raw", "corrected"] = "raw"
    unit: Literal["nucleus", "cell_roi"] = "nucleus"

    @model_validator(mode="after")
    def valid_gate(self):
        if self.unit == "cell_roi" and self.method == "negative_control":
            raise ValueError("cell_roi_requires_exploratory_gate")
        if len({item.field_id for item in self.fields}) != len(self.fields):
            raise ValueError("gfp_gate_duplicate_field")
        if (self.method == "manual") != (self.threshold is not None):
            raise ValueError("gfp_exploratory_threshold_invalid")
        if self.method == "negative_control" and self.values != "raw":
            raise ValueError("gfp_control_gate_requires_raw_values")
        if self.method != "negative_control" and any(item.control for item in self.fields):
            raise ValueError("gfp_exploratory_gate_has_no_control_fields")
        return self


# The version of render_preview_with_display's output; a change of the rendered pixels or format changes it.
PREVIEW_RENDERER = "grayscale-png/2"


@closing_files()
def drawing(path):
    """How many bytes of memory a preview of this plane takes at most while it is drawn (tests/test_preview_display.py measures it):
    more for each pixel where its values are not looked up in a table, and of a large plane one band of rows at a time."""
    plane = np.load(path, allow_pickle=False, mmap_mode="r")
    if drawn_as_before(plane):
        return plane.size * 13 + 1024**2
    return min(plane.size, BAND_PIXELS) * 32 + 1024**2


def drawing_colours(series):
    """How many bytes of memory drawing_original() takes at most (tests/test_region_original_preview.py measures it): a file in tiles is
    there as it was read, unpacked and put together at the same time."""
    return 4 * math.prod(series.shape) + beside_pixels(series) + 1024**2


def drawing_original(series):
    """The pixels of an RGB original as they are, as (rows, columns, colours), and their PNG."""
    rgb = np.moveaxis(read_pixels(series), series.axes.index("S"), -1)
    output = io.BytesIO()
    Image.fromarray(rgb).save(output, format="PNG")
    return rgb.shape, output.getvalue()


@closing_files()
def outlines(store, path, only=None, read=lambda corners: [{"id": label, "points": points.tolist()} for label, points in corners]):
    """The outlines of a saved label image for the screen, or of the regions `only`. Where the picture of a large field shows several pixels as one,
    they have about as many corners as can be seen there; the regions themselves are the label image. How much memory they take
    depends on how long they are, which nobody knows before. `read`: what is made of each one in its turn."""
    with store.files.taking(None):
        labels = np.load(path, allow_pickle=False, mmap_mode="r")
        by = reduction(labels.shape)
        return read(outline_corners(labels, int(1.4 * by) if by > 1 else 1, only))


def field_result(store, rev, field_id):
    """One field of a saved result as the screen gets it: its validated report, with the field's current pixel size, and the
    measurement settings that the revision recorded. Plain JSON."""
    report = current_report(store, rev, read_json(store.files.get(rev["result_dir"], "measurements.json")), field_id)
    typed = region_report_from_json(json.dumps(report))
    config = rev["config"]
    validate_region_report_policy(typed, config)
    return {"report": json.loads(typed.model_dump_json()), "config": _shown_config(config)}


def _shown_config(config):
    return {"recipe": config.get("recipe"), "measurement": config.get("measurement"), "backgrounds": config.get("backgrounds", {}),
            "confirmed_channel_ids": config.get("confirmed_channel_ids", [])}


LISTS = ("field_failures", "excluded_failed_fields", "exclusions")  # of a report, each item with its field


def current_parts(store, rev, field_id, table):
    """A saved table, read strictly and a few rows at a time (`table_parts`), with the field's current pixel size."""
    for part in table_parts(table):
        said = part.model_dump(mode="json", exclude={"rows"})
        now = current_report(store, rev, {"field_tables": {field_id: {**said, "rows": []}}}, field_id)["field_tables"][field_id]
        if now["calibration"] != said["calibration"]:
            part = region_table_from_json(json.dumps(current_report(
                store, rev, {"field_tables": {field_id: part.model_dump(mode="json")}}, field_id)["field_tables"][field_id]))
        yield part


def report_of_field(store, rev, field_id):
    """The saved report as far as it is about the field that was asked for, and its table in `current_parts` (None where there is none).
    That much is checked as strictly as ever; damage in the table of another field does not stop this one. The report holds the rows of the first region alone: the others were not looked at yet."""
    report = read_report(store.files.get(rev["result_dir"], "measurements.json"))
    own = {name: {field_id: report[name][field_id]} if field_id in report[name] else {} for name in ("field_tables", "field_masks", "field_outcomes")}
    parts = None
    if field_id in own["field_tables"]:
        parts = current_parts(store, rev, field_id, own["field_tables"][field_id])
        first = next(parts)
        parts = chain([first], parts)
        own["field_tables"] = {field_id: first.model_dump(mode="json", exclude={"rows"}) | {"rows": [
            row.model_dump(mode="json") for row in first.rows if row.region_id == first.rows[0].region_id]}}
    typed = region_report_from_json(json.dumps({**report, **own, **{
        name: [item for item in report[name] if item["field_id"] == field_id] for name in LISTS}}))
    validate_region_report_policy(typed, rev["config"])
    return report, typed, parts


def field_columns(store, rev, field_id):
    """`field_result` in the form of columns.py, with the table and the mask of this field alone. All rows of a large field at once take a
    gigabyte of memory."""
    report, typed, parts = report_of_field(store, rev, field_id)
    answer = typed.model_dump(mode="json")
    if parts is not None:
        columns, table = Columns(), answer["field_tables"][field_id]
        for part in parts:
            columns.add(part.rows)
        del table["rows"]
        table["columns"] = columns.answer()
    return {"report": {**answer, **{name: report[name] for name in (*LISTS, "field_outcomes")}}, "config": _shown_config(rev["config"])}


def register_region_routes(api, store, settings, owner, workspace, revision,
                           field_record, queue, touch, child_revision):
    Owner = Annotated[str, Depends(owner)]
    register_contract_schemas(api, RegionPreviewDisplayMetadata)
    register_region_ome_routes(api, store, owner, workspace, touch, RegionFieldView, is_region)

    @api.post("/v1/workspaces/{wid}/region-fields/ome", status_code=201, response_model=RegionFieldView)
    def upload_ome(wid: str, who: Owner, ome: UploadFile = File(...), client_upload_id: str | None = Form(None),
                   display_name: str | None = Form(None)):
        workspace(wid, who)
        if display_name is not None:
            try:
                DISPLAY_NAME.validate_python(display_name)
            except ValidationError:
                raise HTTPException(422, "invalid_region_field_specification") from None
        return receive_field(store, settings, touch, wid, OmeInput(client_upload_id, display_name), {"ome": ome})

    def region_revision(rid, who):
        rev = revision(rid, who)
        if not is_region(rev):
            raise HTTPException(409, "region_analysis_required")
        return rev

    def validate_request(body, selected, reused_masks=()):
        return validate_region_request(store, body, selected, reused_masks)

    @api.get("/v1/workspaces/{wid}/region-fields", response_model=list[RegionFieldView])
    def list_region_fields(wid: str, who: Owner):
        workspace(wid, who)
        read_missing_records(store, wid)
        return [dict(f) for f in store.rows(fields, workspace_id=wid) if is_region(f)]

    @api.post("/v1/workspaces/{wid}/region-fields", status_code=201, response_model=RegionFieldView)
    def upload_region_field(wid: str, who: Owner, specification: str = Form(...),
                            ch0: UploadFile = File(...), ch1: UploadFile | None = File(None),
                            ch2: UploadFile | None = File(None), ch3: UploadFile | None = File(None),
                            labels: UploadFile | None = File(None)):
        workspace(wid, who)
        try:
            spec = RegionFieldInput.model_validate_json(specification)
        except ValidationError:
            raise HTTPException(422, "invalid_region_field_specification") from None
        channel_files = [ch0, ch1, ch2, ch3]
        if (len(spec.channels) > len(channel_files)
                or any((file is not None) != (i < len(spec.channels)) for i, file in enumerate(channel_files))):
            raise HTTPException(422, "region_channel_file_count_mismatch")
        uploads = {f"ch{i}": file for i, file in enumerate(channel_files)} | {"labels": labels}
        return receive_field(store, settings, touch, wid, spec, {slot: file for slot, file in uploads.items() if file is not None})

    @api.get("/v1/region-fields/{fid}/preview", response_class=Response, responses=REGION_PREVIEW_PNG_RESPONSE)
    def preview(fid: str, channel_id: str, who: Owner, low: float = 0, high: float = 100, gain: float = 1,
                size: Literal["full", "reduced", "small"] = "full", plane: Literal["measured", "outline"] = "measured"):
        """A colour of a field. `plane=outline` shows the plane that outlines are detected on (the largest value of a stack);
        it is the measured one where there is no other."""
        f = field_record(fid, who)
        if not is_region(f):
            raise HTTPException(404, "field_not_found")
        info = RegionImageInfo.model_validate(f["image_info"])
        if (channel_id not in info.channel_arrays or not 0 <= low < high <= 100 or not 0.1 <= gain <= 10):
            raise HTTPException(422, "invalid_display_settings")
        if info.input_mode == "display-rgb":
            slot = next(i for i, channel in enumerate(info.channels) if channel.channel_id == channel_id)
            recorded = info.inputs[f"ch{slot}"]
            if not store.files.field_has(f["workspace_id"], fid, f"ch{slot}.tif"):
                raise HTTPException(409, "region_original_image_mismatch")
            original = store.files.field(f["workspace_id"], fid, f"ch{slot}.tif")
            if original.stat().st_size != recorded.bytes or sha256(original) != recorded.sha256:
                raise HTTPException(409, "region_original_image_mismatch")
            with open_tiff(original) as tif:
                series = tif.series[0]
                if series.axes in ("YXS", "SYX"):
                    if (len(tif.series) != 1 or series.dtype != np.uint8 or len(series.shape) != 3
                            or series.shape[series.axes.index("S")] not in (3, 4)):
                        raise HTTPException(422, "unsupported_original_rgb_preview")
                    shape = tuple(series.shape[series.axes.index(axis)] for axis in "YX")
                    if shape != tuple(info.shape):
                        raise HTTPException(409, "region_original_image_mismatch")
                    if (low, high, gain) != (0, 100, 1):
                        raise HTTPException(422, "original_rgb_preview_has_no_contrast_adjustment")
                    if series.shape[series.axes.index("S")] == 4 and tuple(getattr(tif.pages[0], "extrasamples", ())) != (2,):
                        # Premultiplied/unspecified alpha cannot be represented as
                        # unchanged straight-alpha PNG samples without guessing.
                        raise HTTPException(422, "unsupported_original_rgb_alpha")
                    with store.files.taking(drawing_colours(series)):
                        shape, png = drawing_original(series)
                    original_display = OriginalRgbPreviewMetadata(
                        field_id=fid, requested_channel=channel_id,
                        source_axes="YXS" if series.axes == "YXS" else "SYX", source_shape=series.shape,
                        rendered_shape=shape, color_mode="RGBA" if shape[2] == 4 else "RGB",
                        alpha_preserved=shape[2] == 4, source_file_sha256=recorded.sha256,
                    )
                    return Response(png, media_type="image/png", headers={
                        PREVIEW_DISPLAY_HEADER: original_display.model_dump_json(),
                    })
        if size == "small" and (low, high) == (0, 100):
            low, high = LIST_RANGE
        shown = "outline" if plane == "outline" and channel_id in info.outline_arrays else "channel"
        if not store.files.field_has(f["workspace_id"], fid, f"{shown}-{channel_id}.npy"):
            raise HTTPException(404, "field_not_found")  # read in another way since, and no result was made with it
        path = store.files.field(f["workspace_id"], fid, f"{shown}-{channel_id}.npy")
        # Rendered previews are kept. The key holds the plane's identity, the display settings and the renderer's version.
        key = hashlib.sha256(json.dumps([PREVIEW_RENDERER, *(["outline"] if shown == "outline" else []), channel_id, low, high, gain, path.stat().st_size,
                                         path.stat().st_mtime_ns, *([size] if size != "full" else [])]).encode("ascii")).hexdigest()[:32]

        @closing_files()
        def draw():
            pixels = np.load(path, allow_pickle=False, mmap_mode="r")
            png, display = render_preview_with_display(
                {channel_id: pixels}, channel_id, low, high, gain, field_id=fid, composite=False, side=REDUCED_SIDES.get(size),
            )
            return json.dumps(display.model_dump(), ensure_ascii=True, separators=(",", ":")).encode("ascii"), png

        header, png = store.files.preview(f["workspace_id"], fid, (f"{key}.json", f"{key}.png"), draw, drawing(path))
        return Response(png, media_type="image/png", headers={PREVIEW_DISPLAY_HEADER: header.decode("ascii")})

    @api.post("/v1/workspaces/{wid}/region-analyses", status_code=202)
    def start(wid: str, body: Checked[RegionAnalysisRequest], who: Owner):
        workspace(wid, who)
        return enqueue_region(store, settings, wid, body)

    @api.get("/v1/revisions/{rid}/region-compartment-status")
    def compartment_status(rid: str, who: Owner):
        rev = region_revision(rid, who)
        require_result(store, rev)
        if rev["config"].get("recipe", {}).get("source") != "fiji_nuclear_compartment":
            raise HTTPException(409, "compartment_revision_required")
        provenance = read_json(result_file(store, rev, "provenance.json"))
        return {"revision_id": rid, "fields": {
            fid: {"nuclear_source": value.get("nuclear_source"),
                  **{key: value.get("detector", {}).get("engine", {}).get(key) for key in (
                      "nucleolar_states", "parent_ids", "eligible_nucleus_ids", "excluded_nucleus_ids",
                      "missing_parent_count", "missing_parent_reasons", "nucleoplasm_missing_reasons", "compartment_missing_parent_count")}}
            for fid, value in provenance.get("fields", {}).items()}}

    @api.post("/v1/workspaces/{wid}/gfp-gate")
    def gfp_gate(wid: str, body: Checked[GfpGateRequest], who: Owner):
        """Classify saved nuclei by mean GFP intensity; no new pixel masks are created."""
        workspace(wid, who)
        rows = []
        for item in body.fields:
            rev = region_revision(item.revision_id, who)
            recipe = rev["config"].get("recipe", {})
            expected_source = outlines_cells(recipe) if body.unit == "cell_roi" else recipe.get("source") == "stardist_nuclear"
            if rev["workspace_id"] != wid or not expected_source or item.field_id not in rev["config"]["field_ids"]:
                raise HTTPException(409, "gfp_gate_requires_nuclear_revision")
            report = read_json(result_file(store, rev, "measurements.json"))
            table = report.get("field_tables", {}).get(item.field_id)
            if table is None:
                raise HTTPException(409, "field_failed")
            excluded = {e["region_id"] for e in report.get("exclusions", []) if e["field_id"] == item.field_id}
            if None in excluded:
                continue
            record = field_record(item.field_id, who)
            if body.gfp_channel_id not in {channel["channel_id"] for channel in record["image_info"].get("channels", [])}:
                raise HTTPException(422, "gfp_gate_channel_unknown")
            # New exploratory gates bind dates to the measured snapshot, matching formal statistics.
            metadata = (record["metadata"] or {}) if body.method == "negative_control" else rev["config"].get("field_snapshot", {}).get(item.field_id, {}).get("metadata", {})
            for row in table["rows"]:
                if row["channel_id"] == body.gfp_channel_id and row["region_id"] not in excluded:
                    rows.append({"field_id": item.field_id, "region_id": row["region_id"], "gfp_mean": row.get("mean_corrected" if body.values == "corrected" else "mean"),
                                 "acquisition_date": metadata.get("acquisition_date"), "control": item.control})
        if body.method == "negative_control" and not any(row["control"] for row in rows):
            raise HTTPException(422, "gfp_gate_requires_control_fields")
        if body.method == "negative_control":
            thresholds = control_thresholds(rows, body.percentile)
            gated = apply_control_gate(rows, thresholds)
        else:
            thresholds = exploratory_thresholds(rows, body.method, body.threshold)
            gated = apply_exploratory_gate(rows, thresholds)
        counts: dict[str, dict[str, int]] = {}
        for row in gated:
            value = counts.setdefault(row["field_id"], {"positive": 0, "negative": 0, "control": 0, "unselected": 0})
            key = "control" if row["control"] else "positive" if row["gfp_positive"] else "negative" if row["gfp_gate_reason"] in ("within_control_range", "at_or_below_exploratory_threshold") else "unselected"
            value[key] += 1
        objects = [{key: row[key] for key in ("field_id", "region_id", "gfp_mean", "gfp_positive", "gfp_gate_reason")} for row in gated]
        return {**thresholds, "gfp_channel_id": body.gfp_channel_id, "values": body.values, "unit": body.unit,
                "field_counts": counts, "objects": objects, "nuclei": objects if body.unit == "nucleus" else []}

    @api.get("/v1/revisions/{rid}/compartment-summary")
    def compartment_summary(rid: str, field_id: str, who: Owner):
        """Per-nucleus nucleolar/nucleoplasmic summary computed by the worker (never in the browser)."""
        rev = region_revision(rid, who)
        if field_id not in rev["config"]["field_ids"]:
            raise HTTPException(404, "field_not_found")
        require_result(store, rev)
        if not store.files.has(rev["result_dir"], field_id, "compartment-summary.json"):
            raise HTTPException(409, "compartment_summary_unavailable")
        return read_json(result_file(store, rev, field_id, "compartment-summary.json"))

    @api.get("/v1/revisions/{rid}/region-measurements", response_model=RegionReportType)
    def measurements(rid: str, who: Owner):
        rev = region_revision(rid, who)
        report = read_json(result_file(store, rev, "measurements.json"))
        for fid in list(report.get("field_tables", {})):
            report = current_report(store, rev, report, fid)
        typed = region_report_from_json(json.dumps(report))
        validate_region_report_policy(typed, rev["config"])
        return typed

    @api.get("/v1/revisions/{rid}/region-masks")
    def masks(rid: str, field_id: str, who: Owner):
        rev = region_revision(rid, who)
        if field_id not in rev["config"]["field_ids"]:
            raise HTTPException(404, "field_not_found")
        require_result(store, rev)
        if not store.files.has(rev["result_dir"], field_id, "labels.npy"):
            raise HTTPException(409, "field_failed")
        report = read_report(result_file(store, rev, "measurements.json"))
        return {"regions": outlines(store, result_file(store, rev, field_id, "labels.npy")),
                "metadata": report.get("field_masks", {}).get(field_id)}

    @api.get("/v1/revisions/{rid}/region-result")
    def region_result(rid: str, field_id: str, who: Owner, compact: InColumns):
        """One field of a revision in one request (#317 A4): its validated report, as `region-measurements`
        returns it, the field's contours, as `region-masks` returns them, and the measurement settings the
        revision recorded. A failed field has its failure in the report and no contours. The screen asks for it in
        columns (columns.py), with the table and the mask of this field alone."""
        rev = region_revision(rid, who)
        if field_id not in rev["config"]["field_ids"]:
            raise HTTPException(404, "field_not_found")
        require_result(store, rev)
        result = (field_columns if compact else field_result)(store, rev, field_id)
        masks = None
        if store.files.has(rev["result_dir"], field_id, "labels.npy"):
            masks = {"regions": outlines(store, result_file(store, rev, field_id, "labels.npy"), **({"read": steps} if compact else {})),
                     "metadata": result["report"].get("field_masks", {}).get(field_id)}
        if compact:
            return in_pieces({**result, "masks": masks})
        # Plain JSON already: FastAPI's own walk over every row and outline takes longer than all of the above.
        return JSONResponse({**result, "masks": masks}, headers=VARY)

    @api.post("/v1/revisions/{rid}/region-edits", status_code=202)
    def edit(rid: str, body: Checked[RegionMaskEdit], who: Owner, adopt: bool = False):
        """`adopt`: the field uses the corrected outlines as soon as they are measured, also when the screen that asked for them
        is closed by then, unless it uses other ones than those of this revision."""
        parent = region_revision(rid, who)
        require_result(store, parent)
        if body.field_id not in parent["config"]["field_ids"]:
            raise HTTPException(404, "field_not_found")
        if body.region_set_id != parent["config"]["recipe"]["region_set_id"]:
            raise HTTPException(422, "region_set_mismatch")
        if not store.files.has(parent["result_dir"], body.field_id, "labels.npy"):
            raise HTTPException(409, "field_failed")
        if body.expected_mask_revision_id is not None:
            metadata = read_report(result_file(store, parent, "measurements.json")).get("field_masks", {}).get(body.field_id, {})
            if metadata.get("mask_revision_id") != body.expected_mask_revision_id:
                raise HTTPException(409, "stale_region_mask")
        config = {k: v for k, v in parent["config"].items() if k not in ("region_edit", "region_metadata_edit", "channel_annotation_edit", "calibration_edit")}
        config.update(reuse_revision=rid, region_edit=body.model_dump(mode="json"))
        return child_revision(parent, config, body.field_id if adopt else None)

    @api.post("/v1/revisions/{rid}/region-reconfigure", status_code=202)
    def reconfigure(rid: str, body: Checked[RegionAnalysisRequest], who: Owner, adopt: bool = False):
        """`adopt`: as for `region-edits`, of a revision of one field."""
        parent = region_revision(rid, who)
        require_result(store, parent)
        if body.recipe.model_dump(mode="json") != parent["config"]["recipe"]:
            raise HTTPException(409, "region_definition_requires_new_analysis")
        if body.field_ids is not None and set(body.field_ids) != set(parent["config"]["field_ids"]):
            raise HTTPException(409, "field_selection_requires_new_analysis")
        selected = list(parent["config"]["field_snapshot"].values())
        validate_request(body, selected, read_report(result_file(store, parent, "measurements.json")).get("field_masks", {}))
        config = {k: v for k, v in parent["config"].items() if k not in ("region_edit", "region_metadata_edit", "channel_annotation_edit", "calibration_edit")}
        # Returning to v1 removes the v2 policy instead of retaining it through
        # an update of the old revision dictionary. Other v1 defaults stay exact.
        config.pop("measurement", None)
        request_config = region_request_config(body)
        request_config.pop("field_ids", None)
        config.update(request_config, reuse_revision=rid)
        if "plan_resolution" not in body.model_fields_set:
            inherit_plan_resolution(config, parent["config"])
        bind_revision_plan(config, workspace(parent["workspace_id"], who).get("analysis_plan"),
                           parent_config=parent["config"])
        return child_revision(parent, config, parent["config"]["field_ids"][0] if adopt else None)

    @api.get("/v1/workspaces/{wid}/waiting-edits", response_model=list[WaitingEdit])
    def waiting_edits(wid: str, who: Owner):
        """The corrections asked for with `adopt` that are not measured yet, or were kept and can still be adopted, oldest first."""
        workspace(wid, who)
        with store.read() as conn:
            found = conn.execute(select(jobs.c.id, jobs.c.revision_id, jobs.c.payload, jobs.c.state, jobs.c.waiting).where(
                jobs.c.workspace_id == wid, jobs.c.kind == "analysis",
                or_(jobs.c.state.in_(["queued", "running"]), and_(jobs.c.state == "succeeded", cast(jobs.c.payload, Text).contains('"kept"'))),
            ).order_by(*row_order(jobs))).all()
            edits = [(job, job.payload["adopt"]) for job in found if job.payload.get("adopt")]
            selection = selection_at(conn, wid) if any(edit.get("kept") for _, edit in edits) else None
            configs = {rid: found["config"] for rid, found in rows_by_id(conn, revisions, [
                rid for job, edit in edits for rid in (job.revision_id, edit["corrected"])], revisions.c.config).items()}
        return [{"job_id": job.id, "revision_id": job.revision_id, "corrected_revision_id": edit["corrected"], "field_id": edit["field_id"],
                 "target": edit["target"], "state": "kept" if edit.get("kept") else job.state, "waiting": job.waiting if job.state == "queued" else None,
                 **what_was_corrected(configs[job.revision_id], configs[edit["corrected"]])}
                for job, edit in edits if not edit.get("kept") or still_adopted(selection, edit)]

    @api.post("/v1/revisions/{rid}/region-metadata", status_code=202)
    def metadata(rid: str, body: Checked[RegionMetadataEdit], who: Owner):
        parent = region_revision(rid, who)
        require_result(store, parent)
        try:
            config = region_metadata_child_config(parent, body)
        except ValueError:
            raise HTTPException(422, "unknown_region_metadata_field") from None
        return child_revision(parent, config)
