"""Generic OME import using the same bounded, complete-plane TIFF decoder."""
from typing import Annotated

from cytellect_analysis.images import channel_names, open_tiff, read_tiff
from cytellect_analysis.recalibration import same_size
from cytellect_analysis.region_contracts import RegionFieldInput, RegionImageInfo
from defusedxml import ElementTree
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import update

from .acquisition import register_acquisition_routes
from .db import fields, rows_by_id
from .region_inputs import GENERIC_OME_CODE, refusal
from .request_body import Checked


def read_region_ome(path):
    with open_tiff(path) as tif:
        xml = tif.ome_metadata
        if not tif.is_ome or not xml or len(xml) > 4 * 1024 * 1024:
            raise ValueError("valid_ome_metadata_required")
        root = ElementTree.fromstring(xml)
        images = [node for node in root if node.tag.rsplit("}", 1)[-1] == "Image"]
        pixels = [node for image in images for node in image if node.tag.rsplit("}", 1)[-1] == "Pixels"]
    # The existing decoder verifies the one image, Z/T, dimensions, datatype, external UUIDs, IFD coverage and byte
    # ranges before allocating/decoding image planes.
    stack = read_tiff(path, every_channel=True, max_channels=4)
    if stack.ndim == 2:
        stack = stack[None, ...]
    return stack, channel_names(images[0], pixels[0], len(stack))


class CalibrationEntry(BaseModel):
    """The pixel size the researcher entered for registered fields (µm per pixel along X and Y)."""
    model_config = ConfigDict(extra="forbid")
    pixel_size_x_um: float = Field(gt=0, lt=1e6)
    pixel_size_y_um: float = Field(gt=0, lt=1e6)


class WorkspaceCalibration(CalibrationEntry):
    field_ids: Annotated[list[Annotated[str, Field(min_length=1, max_length=100)]], Field(min_length=1)]


def ome_channels(names):
    """The channel specifications registration derives from OME names; no stain or role is invented."""
    return [{"channel_id": f"c{i + 1}", "label": name or f"c{i + 1}", "stain": name,
             "identity_source": "ome_metadata" if name else "unresolved"} for i, name in enumerate(names)]


def read_region_ome_channels(path):
    """Decode an OME file as registration does, or raise its reason code; shared with the intake inspection.

    The channel names are checked here too, so a name registration cannot store is refused by both.
    """
    try:
        stack, names = read_region_ome(path)
        RegionFieldInput.model_validate({"version": "1.1.0", "channels": ome_channels(names)})
    except Exception as exc:
        raise refusal(exc, GENERIC_OME_CODE) from None
    return stack, names


def register_region_ome_routes(api, store, owner, workspace, touch, view_model, is_region):
    Owner = Annotated[str, Depends(owner)]

    register_acquisition_routes(api, store, owner, workspace, is_region)

    def enter_calibration(wid, field_ids, body):
        """The size before it is kept in the field's history. Saved measurements keep their pixel counts, and areas in
        µm² are read from them with the new size; a saved result keeps the size it was calculated with."""
        entered = {"pixel_size_x_um": body.pixel_size_x_um, "pixel_size_y_um": body.pixel_size_y_um, "source": "entered"}
        with store.transaction() as conn:
            rows = {fid: row for fid, row in rows_by_id(conn, fields, field_ids).items()
                    if row["workspace_id"] == wid and is_region(row)}
            if set(rows) != set(field_ids):
                raise HTTPException(404, "field_not_found")
            for fid, row in rows.items():
                info = row["image_info"]
                if same_size(info.get("calibration"), entered):
                    continue
                # The oldest entries go first; the file's own size stays in calibration_proposal.
                history = [*info.get("calibration_history", []), info.get("calibration")][-100:]
                updated = RegionImageInfo.model_validate({**info, "calibration": entered, "calibration_history": history})
                # What a later version wrote beside it stays.
                size = {name: updated.model_dump(mode="json")[name] for name in ("calibration", "calibration_history")}
                conn.execute(update(fields).where(fields.c.id == fid).values(image_info={**info, **size}))
            touch(conn, wid)
            saved = rows_by_id(conn, fields, field_ids)
        return [saved[fid] for fid in field_ids]

    @api.put("/v1/workspaces/{wid}/region-fields/{fid}/calibration", response_model=view_model)
    def field_calibration(wid: str, fid: str, body: Checked[CalibrationEntry], who: Owner):
        """The researcher corrects one field's pixel size, before or after it is measured (requirement M-02)."""
        workspace(wid, who)
        return enter_calibration(wid, [fid], body)[0]

    @api.put("/v1/workspaces/{wid}/calibration", response_model=list[view_model])  # type: ignore[valid-type]
    def workspace_calibration(wid: str, body: Checked[WorkspaceCalibration], who: Owner):
        """The same correction for several fields at once: all of them change, or none."""
        workspace(wid, who)
        return enter_calibration(wid, list(dict.fromkeys(body.field_ids)), body)
