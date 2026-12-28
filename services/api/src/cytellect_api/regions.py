"""Additive, owned generic-region endpoints sharing the existing job lifecycle."""

import hashlib
import io
import json
import math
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
from cytellect_analysis.masks import contours
from cytellect_analysis.one_colour import known_id
from cytellect_analysis.pixel_size import field_pixel_size
from cytellect_analysis.plane_pictures import drawn_as_before, reduction
from cytellect_analysis.region_contracts import (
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
from cytellect_analysis.region_metadata import region_metadata_child_config
from cytellect_analysis.saved_report import read_report
from fastapi import Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import JSONResponse
from PIL import Image
from pydantic import BaseModel, Field, FiniteFloat, ValidationError, computed_field, model_validator
from sqlalchemy import Text, and_, cast, or_, select, update

from .acquisition import current_report, file_calibration, read_missing_records
from .capacity import check_room, ended_by_full_disk, require_disk
from .db import (
    CommitUnanswered,
    fields,
    jobs,
    next_position,
    revisions,
    row_order,
    rows_by_id,
    uid,
    workspaces,
)
from .files import STORAGE_FAULTS
from .openapi import register_contract_schemas
from .planning import bind_revision_plan, inherit_plan_resolution
from .region_enqueue import enqueue_region, validate_region_request
from .region_inputs import (
    GENERIC_IMAGE_CODE,
    REGION_IMAGE_ERRORS,
    REGION_LABEL_ERRORS,
    RegionReadError,
    read_label_tiff,
    read_region_channel,
)
from .region_ome import register_region_ome_routes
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


def holds_other_workflow(conn, wid, *, region: bool) -> bool:
    """Whether the workspace holds images of the other workflow (generic regions, or the nuclear recipes). Every
    registration asks this first, so all images of a workspace are of one kind and any of them answers."""
    held = conn.execute(select(fields.c.image_info).where(fields.c.workspace_id == wid).limit(1)).scalar()
    return held is not None and (held.get("kind") == "region-2d") != region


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
    from cytellect_analysis.gfp_selection import binding_kind

    try:
        binding_kind(rev["config"].get("recipe"))
        recipe = rev["config"].get("recipe", {})
        if (recipe.get("source") == "manual" and recipe.get("region_set_id") == "cell") != (getattr(gate, "unit", "nucleus") == "cell_roi"):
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
def outlines(store, path):
    """The outlines of a saved label image for the screen. Where the picture of a large field shows several pixels as one,
    they have about as many corners as can be seen there; the regions themselves are the label image. How much memory they take
    depends on how long they are, which nobody knows before."""
    with store.files.taking(None):
        labels = np.load(path, allow_pickle=False, mmap_mode="r")
        by = reduction(labels.shape)
        return contours(labels, int(1.4 * by) if by > 1 else 1)


def register_region_routes(api, store, settings, owner, workspace, revision,
                           field_record, queue, touch, child_revision):
    Owner = Annotated[str, Depends(owner)]
    register_contract_schemas(api, RegionPreviewDisplayMetadata)
    register_region_ome_routes(api, store, settings, owner, workspace, touch, RegionFieldView, is_region, holds_other_workflow)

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
    async def upload_region_field(wid: str, who: Owner, specification: str = Form(...),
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
        fid = uid()
        with store.files.draft(wid, "fields", fid) as draft:
            return await save_region_field(draft, wid, fid, spec, channel_files, labels)

    async def save_region_field(draft, wid, fid, spec, channel_files, labels):
        """Write what was sent into the draft, read it and add its row. A request sent again gets the field it made."""
        folder = draft.folder
        uploads = {f"ch{i}": f for i, f in enumerate(channel_files) if f is not None}
        if labels is not None:
            uploads["labels"] = labels
        total = 0
        fingerprint = None

        def existing_upload(conn):
            if spec.client_upload_id is None:
                return None
            existing = conn.execute(select(fields).where(
                fields.c.workspace_id == wid,
                fields.c.client_upload_id == spec.client_upload_id,
            )).mappings().first()
            if existing is not None:
                if existing["upload_fingerprint"] != fingerprint:
                    raise HTTPException(409, "region_upload_id_conflict")
                return dict(existing)
            # Identical bytes under a new client key are a separate field: two
            # fields may genuinely share content. The browser shows a duplicate
            # warning; the researcher decides whether to exclude one.
            # Selecting a detector role can change only the evidence-source tag.
            # It must not duplicate unchanged images or rewrite saved provenance.
            requested_channels = [{key: value for key, value in channel.model_dump(mode="json").items()
                                   if key != "identity_source"} for channel in spec.channels]
            same_name = fields.c.display_name.is_not_distinct_from(spec.display_name)
            for candidate in conn.execute(select(fields).where(
                    fields.c.workspace_id == wid, same_name).order_by(fields.c.id)).mappings():
                info = candidate["image_info"]
                if (not is_region(candidate) or info.get("inputs") != inputs
                        or info.get("input_mode", "native") != spec.input_mode
                        or stated(info) != (spec.calibration.model_dump(mode="json") if spec.calibration else None)
                        or candidate["metadata"] != spec.metadata.model_dump(mode="json")):
                    continue
                channels = [{key: value for key, value in channel.items() if key != "identity_source"}
                             for channel in info["channels"]]
                sources = [channel.get("identity_source") for channel in info["channels"]]
                requested_sources = [getattr(channel, "identity_source", None) for channel in spec.channels]
                # Only a changed role-evidence tag identifies a resend of the same field.
                if channels == requested_channels and sources != requested_sources:
                    return dict(candidate)
            return None

        def stated(info):
            # The size the files record is the same for the same files.
            size = info.get("calibration")
            return None if size and size.get("source") == "file" else size

        reading = REGION_IMAGE_ERRORS
        try:
            inputs = {}
            for slot, file in uploads.items():
                path = folder / f"{slot}.tif"
                with path.open("wb") as stream:
                    while chunk := await file.read(1024 * 1024):
                        total += len(chunk)
                        if total > 256 * 1024**2:
                            raise HTTPException(413, "field_upload_limit")
                        stream.write(chunk)
                inputs[slot] = {"sha256": sha256(path), "bytes": path.stat().st_size}
            if spec.client_upload_id is not None:
                canonical = json.dumps({
                    "specification": spec.model_dump(mode="json", exclude={"client_upload_id"}),
                    "inputs": inputs,
                }, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
                fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                # A known key is resolved before decoding and quota checks. A
                # changed/corrupt resend must not replace the accepted input.
                with store.transaction() as conn:
                    touch(conn, wid)
                    existing = existing_upload(conn)
                    if existing is not None:
                        return existing
            require_disk(store)
            shape = None
            arrays = {}
            for i, channel in enumerate(spec.channels):
                # The intake inspection reads with the same function, so both name the same cause (#284 W4).
                pixels = read_region_channel(folder / f"ch{i}.tif", spec.input_mode)
                if shape is not None and pixels.shape != shape:
                    raise ValueError("channel_dimensions_mismatch")
                shape = pixels.shape
                path = folder / f"channel-{channel.channel_id}.npy"
                np.save(path, pixels, allow_pickle=False)
                arrays[channel.channel_id] = {"sha256": sha256(path), "bytes": path.stat().st_size}
            label_info = None
            if labels is not None:
                reading = REGION_LABEL_ERRORS
                plane = read_label_tiff(folder / "labels.tif", shape)
                path = folder / "labels.npy"
                np.save(path, plane, allow_pickle=False)
                label_info = {"sha256": sha256(path), "bytes": path.stat().st_size}
            if shape is None:
                raise ValueError("region_channels_required")
            recorded = field_pixel_size(folder / f"ch{i}.tif" for i in range(len(spec.channels)))
            info = RegionImageInfo.model_validate({"shape": list(shape), "channels": spec.channels,
                                   "inputs": inputs, "channel_arrays": arrays, "labels_array": label_info,
                                   "calibration": spec.calibration or file_calibration(recorded),
                                   "calibration_proposal": recorded, "input_mode": spec.input_mode})
            require_disk(store)
            storage = draft.publish()
            with store.transaction() as conn:
                touch(conn, wid)
                # Decode outside the write lock, then recheck within the same
                # transaction as quota accounting and insert for racing sends.
                existing = existing_upload(conn)
                if existing is not None:
                    return existing
                w = conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().one()
                check_room(settings, w, total)
                if holds_other_workflow(conn, wid, region=True):
                    raise HTTPException(409, "workflow_kind_mismatch")
                # Channel IDs are local acquisition slots. Newly imported fields retain
                # their own metadata and receive no existing role assignment implicitly.
                conn.execute(fields.insert().values(id=fid, workspace_id=wid,
                             metadata=spec.metadata.model_dump(mode="json"),
                             image_info=info.model_dump(mode="json"), synthetic=False,
                             client_upload_id=spec.client_upload_id, upload_fingerprint=fingerprint,
                             display_name=spec.display_name, position=next_position(conn, wid), storage=storage))
                conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=w["bytes"] + total))
                result = dict(conn.execute(select(fields).where(fields.c.id == fid)).mappings().one())
            draft.keep()
            return result
        except (CommitUnanswered, HTTPException, *STORAGE_FAULTS):
            raise
        except RegionReadError as exc:
            raise HTTPException(422, exc.code) from None
        except ValueError as exc:
            # Only known reader causes are named; never the exception text, which can carry paths or bytes.
            raise HTTPException(422, reading.get(str(exc), GENERIC_IMAGE_CODE)) from None
        except Exception as exc:
            if ended_by_full_disk(store, exc):
                raise HTTPException(413, "disk_full") from None
            raise HTTPException(422, GENERIC_IMAGE_CODE) from None
        finally:
            for file in uploads.values():
                await file.close()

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
            expected_source = (recipe.get("source") in ("manual", "cellpose_cell") and recipe.get("region_set_id") == "cell") if body.unit == "cell_roi" else recipe.get("source") == "stardist_nuclear"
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
    def region_result(rid: str, field_id: str, who: Owner):
        """One field of a revision in one request (#317 A4): its validated report, as `region-measurements`
        returns it, the field's contours, as `region-masks` returns them, and the measurement settings the
        revision recorded. A failed field has its failure in the report and no contours."""
        rev = region_revision(rid, who)
        if field_id not in rev["config"]["field_ids"]:
            raise HTTPException(404, "field_not_found")
        report = current_report(store, rev, read_json(result_file(store, rev, "measurements.json")), field_id)
        typed = region_report_from_json(json.dumps(report))
        validate_region_report_policy(typed, rev["config"])
        masks = None
        if store.files.has(rev["result_dir"], field_id, "labels.npy"):
            masks = {"regions": outlines(store, result_file(store, rev, field_id, "labels.npy")),
                     "metadata": report.get("field_masks", {}).get(field_id)}
        config = rev["config"]
        # Plain JSON already: FastAPI's own walk over every row and outline takes longer than all of the above.
        return JSONResponse({"report": json.loads(typed.model_dump_json()), "masks": masks,
                             "config": {"recipe": config.get("recipe"), "measurement": config.get("measurement"),
                                        "backgrounds": config.get("backgrounds", {}),
                                        "confirmed_channel_ids": config.get("confirmed_channel_ids", [])}})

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
