"""Generic OME import using the same bounded, complete-plane TIFF decoder."""
import hashlib
import json
import shutil
from typing import Annotated

import numpy as np
import tifffile
from cytellect_analysis.images import read_tiff, sha256
from cytellect_analysis.recalibration import same_size
from cytellect_analysis.region_contracts import DISPLAY_NAME, RegionFieldInput, RegionImageInfo
from defusedxml import ElementTree
from fastapi import Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select, update

from .acquisition import file_calibration, ome_record, register_acquisition_routes
from .db import fields, uid, workspaces
from .public_uploads import require_registered
from .region_inputs import GENERIC_OME_CODE, RegionReadError


def read_region_ome(path):
    with tifffile.TiffFile(path, _multifile=False) as tif:
        xml = tif.ome_metadata
        if not tif.is_ome or not xml or len(xml) > 4 * 1024 * 1024:
            raise ValueError("valid_ome_metadata_required")
        root = ElementTree.fromstring(xml)
        images = [node for node in root if node.tag.rsplit("}", 1)[-1] == "Image"]
        pixels = [node for image in images for node in image if node.tag.rsplit("}", 1)[-1] == "Pixels"]
        if len(images) != 1 or len(pixels) != 1:
            raise ValueError("single_series_required")
        count = int(pixels[0].attrib["SizeC"])
        if not 1 <= count <= 4:
            raise ValueError("one_to_four_channels_required")
        channels = [node for node in pixels[0] if node.tag.rsplit("}", 1)[-1] == "Channel"]
        if len(channels) != count:
            raise ValueError("ome_channel_count_mismatch")
        names = [node.attrib.get("Name", "").strip() or None for node in channels]
    # The existing decoder verifies Z/T, dimensions, datatype, external UUIDs,
    # IFD coverage and byte ranges before allocating/decoding image planes.
    stack = read_tiff(path, channel_indices=list(range(count)) if count > 1 else None, max_channels=4)
    if count == 1:
        stack = stack[None, ...]
    return stack, names


_UNITS_UM = {"µm": 1.0, "um": 1.0, "\u03bcm": 1.0, "micron": 1.0, "nm": 1e-3, "mm": 1e3}


def ome_pixel_size(path):
    """The pixel size an OME file records (PhysicalSizeX/Y in µm, nm or mm; OME's default unit is µm), or None when
    either is missing, not positive or in another unit."""
    try:
        with tifffile.TiffFile(path, _multifile=False) as tif:
            xml = tif.ome_metadata
        if not xml or len(xml) > 4 * 1024 * 1024:
            return None
        root = ElementTree.fromstring(xml)
        pixels = [node for image in root if image.tag.rsplit("}", 1)[-1] == "Image"
                  for node in image if node.tag.rsplit("}", 1)[-1] == "Pixels"]
        if len(pixels) != 1:
            return None
        values = []
        for axis in ("X", "Y"):
            raw, unit = pixels[0].attrib.get(f"PhysicalSize{axis}"), pixels[0].attrib.get(f"PhysicalSize{axis}Unit", "µm")
            if raw is None or unit not in _UNITS_UM:
                return None
            value = float(raw) * _UNITS_UM[unit]
            if not (value > 0 and value < 1e6):
                return None
            values.append(value)
        return {"pixel_size_x_um": values[0], "pixel_size_y_um": values[1], "source": "ome_metadata"}
    except Exception:
        return None


class CalibrationEntry(BaseModel):
    """The pixel size the researcher entered for registered fields (µm per pixel along X and Y)."""
    model_config = ConfigDict(extra="forbid")
    pixel_size_x_um: float = Field(gt=0, lt=1e6)
    pixel_size_y_um: float = Field(gt=0, lt=1e6)


class WorkspaceCalibration(CalibrationEntry):
    field_ids: Annotated[list[Annotated[str, Field(min_length=1, max_length=100)]], Field(min_length=1, max_length=100)]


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
    except Exception:
        raise RegionReadError(GENERIC_OME_CODE) from None
    return stack, names


def register_region_ome_routes(api, store, settings, owner, workspace, touch, view_model, is_region):
    Owner = Annotated[str, Depends(owner)]

    register_acquisition_routes(api, store, owner, workspace, is_region)

    def enter_calibration(wid, field_ids, body):
        """The size before it is kept in the field's history. Saved measurements keep their pixel counts, and areas in
        µm² are read from them with the new size; a saved result keeps the size it was calculated with."""
        entered = {"pixel_size_x_um": body.pixel_size_x_um, "pixel_size_y_um": body.pixel_size_y_um, "source": "entered"}
        with store.transaction() as conn:
            rows = {row["id"]: row for row in conn.execute(select(fields).where(
                fields.c.workspace_id == wid, fields.c.id.in_(field_ids))).mappings() if is_region(row)}
            if set(rows) != set(field_ids):
                raise HTTPException(404, "field_not_found")
            for fid, row in rows.items():
                info = row["image_info"]
                if same_size(info.get("calibration"), entered):
                    continue
                # The oldest entries go first; the file's own size stays in calibration_proposal.
                history = [*info.get("calibration_history", []), info.get("calibration")][-100:]
                updated = RegionImageInfo.model_validate({**info, "calibration": entered, "calibration_history": history})
                conn.execute(update(fields).where(fields.c.id == fid).values(image_info=updated.model_dump(mode="json")))
            touch(conn, wid)
            saved = {row["id"]: dict(row) for row in conn.execute(select(fields).where(fields.c.id.in_(field_ids))).mappings()}
        return [saved[fid] for fid in field_ids]

    @api.put("/v1/workspaces/{wid}/region-fields/{fid}/calibration", response_model=view_model)
    def field_calibration(wid: str, fid: str, body: CalibrationEntry, who: Owner):
        """The researcher corrects one field's pixel size, before or after it is measured (requirement M-02)."""
        workspace(wid, who)
        return enter_calibration(wid, [fid], body)[0]

    @api.put("/v1/workspaces/{wid}/calibration", response_model=list[view_model])  # type: ignore[valid-type]
    def workspace_calibration(wid: str, body: WorkspaceCalibration, who: Owner):
        """The same correction for several fields at once: all of them change, or none."""
        workspace(wid, who)
        return enter_calibration(wid, list(dict.fromkeys(body.field_ids)), body)

    @api.post("/v1/workspaces/{wid}/region-fields/ome", status_code=201, response_model=view_model)
    async def upload_ome(wid: str, who: Owner, ome: UploadFile = File(...), client_upload_id: str | None = Form(None),
                         display_name: str | None = Form(None)):
        workspace(wid, who)
        if display_name is not None:
            try:
                DISPLAY_NAME.validate_python(display_name)
            except ValidationError:
                await ome.close()
                raise HTTPException(422, "invalid_region_field_specification") from None
        fid = uid()
        folder = store.safe_path("workspaces", wid, "fields", fid)
        folder.mkdir(parents=True)
        keep = False
        total = 0
        try:
            path = folder / "ome.tif"
            with path.open("wb") as stream:
                while chunk := await ome.read(1024 * 1024):
                    total += len(chunk)
                    if total > 256 * 1024**2:
                        raise HTTPException(413, "field_upload_limit")
                    stream.write(chunk)
            digest = sha256(path)
            require_registered(settings.upload_allowlist, digest)
            inputs = {"ome": {"sha256": digest, "bytes": total}}
            # A name is part of the accepted upload; unnamed uploads keep their historical fingerprint.
            identity = inputs if display_name is None else {"display_name": display_name, "inputs": inputs}
            fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()

            def existing(conn):
                if client_upload_id is None:
                    return None
                row = conn.execute(select(fields).where(fields.c.workspace_id == wid,
                    fields.c.client_upload_id == client_upload_id)).mappings().first()
                if row is not None:
                    if row["upload_fingerprint"] != fingerprint:
                        raise HTTPException(409, "region_upload_id_conflict")
                    return dict(row)
                return None

            with store.transaction() as conn:
                touch(conn, wid)
                prior = existing(conn)
                if prior is not None:
                    return prior
            stack, names = read_region_ome_channels(path)
            spec = RegionFieldInput.model_validate({"version": "1.1.0", "client_upload_id": client_upload_id,
                "display_name": display_name, "channels": ome_channels(names)})
            arrays = {}
            for index, channel in enumerate(spec.channels):
                output = folder / f"channel-{channel.channel_id}.npy"
                np.save(output, stack[index], allow_pickle=False)
                arrays[channel.channel_id] = {"sha256": sha256(output), "bytes": output.stat().st_size}
            pixel_size = ome_pixel_size(path)
            info = RegionImageInfo.model_validate({"shape": list(stack.shape[1:]), "channels": spec.channels,
                "inputs": inputs, "channel_arrays": arrays, "labels_array": None,
                "calibration": file_calibration(pixel_size), "calibration_proposal": pixel_size, "input_mode": "native",
                "acquisition": ome_record(path, [channel.channel_id for channel in spec.channels])})
            with store.transaction() as conn:
                touch(conn, wid)
                prior = existing(conn)
                if prior is not None:
                    return prior
                record = conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().one()
                count = conn.execute(select(func.count()).select_from(fields).where(fields.c.workspace_id == wid)).scalar_one()
                if count >= settings.max_fields or record["bytes"] + total > settings.max_upload_bytes:
                    raise HTTPException(413, "workspace_limit")
                if any(not is_region(row) for row in conn.execute(select(fields).where(fields.c.workspace_id == wid)).mappings()):
                    raise HTTPException(409, "workflow_kind_mismatch")
                conn.execute(fields.insert().values(id=fid, workspace_id=wid, metadata=spec.metadata.model_dump(mode="json"),
                    image_info=info.model_dump(mode="json"), synthetic=False, client_upload_id=client_upload_id,
                    upload_fingerprint=fingerprint, display_name=spec.display_name))
                conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=record["bytes"] + total))
                result = dict(conn.execute(select(fields).where(fields.c.id == fid)).mappings().one())
            keep = True
            return result
        except HTTPException:
            raise
        except RegionReadError as exc:
            raise HTTPException(422, exc.code) from None
        except Exception:
            raise HTTPException(422, GENERIC_OME_CODE) from None
        finally:
            if not keep:
                shutil.rmtree(folder)
            await ome.close()
