"""One image field is registered here, whoever holds its files: the windows of the API that receive them, and later the one that
takes them from the object storage.

The files are written into a draft and measured there, looked up under the key of the upload, read, published, and only then
named by a row. Nothing that a sender says of a file is saved. An import (cytellect_worker/imports.py) registers its fields
itself: it has no sender who asks twice, and exchanges many of them in one step.
"""
import hashlib
import json
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from cytellect_analysis.images import sha256
from cytellect_analysis.pixel_size import field_pixel_size
from cytellect_analysis.region_contracts import RegionFieldInput, RegionImageInfo
from fastapi import HTTPException, UploadFile
from sqlalchemy import select, update

from .acquisition import file_calibration, ome_record
from .capacity import check_room, ended_by_full_disk, require_disk
from .db import CommitUnanswered, fields, next_position, uid, workspaces
from .files import STORAGE_FAULTS, Draft
from .region_inputs import (
    GENERIC_IMAGE_CODE,
    GENERIC_OME_CODE,
    REGION_IMAGE_ERRORS,
    REGION_LABEL_ERRORS,
    RegionReadError,
    read_label_tiff,
    read_region_channel,
)
from .region_ome import ome_channels, read_region_ome_channels

# The files of one field together.
FIELD_LIMIT = 256 * 1024**2


@dataclass(frozen=True)
class OmeInput:
    """What is sent with one OME file (`ome`). Its channels are named in the file itself. With one file for each channel
    (`ch0`, `ch1`, …) and the outlines (`labels`) a RegionFieldInput is sent."""
    client_upload_id: str | None = None
    display_name: str | None = None


def holds_other_workflow(conn, wid, *, region: bool) -> bool:
    """Whether the workspace holds images of the other workflow (generic regions, or the nuclear recipes). Every
    registration asks this first, so all images of a workspace are of one kind and any of them answers."""
    held = conn.execute(select(fields.c.image_info).where(fields.c.workspace_id == wid).limit(1)).scalar()
    return held is not None and (held.get("kind") == "region-2d") != region


def measured(path: Path) -> dict[str, Any]:
    return {"sha256": sha256(path), "bytes": path.stat().st_size}


def receive(folder: Path, uploads: Mapping[str, UploadFile]) -> dict[str, dict[str, Any]]:
    """Write the files that were sent as `<slot>.tif`, and return what they are there."""
    total, inputs = 0, {}
    for slot, upload in uploads.items():
        path = folder / f"{slot}.tif"
        with path.open("wb") as stream:
            while chunk := upload.file.read(1024 * 1024):
                total += len(chunk)
                if total > FIELD_LIMIT:
                    raise HTTPException(413, "field_upload_limit")
                stream.write(chunk)
        inputs[slot] = measured(path)
    return inputs


@contextmanager
def refusing(store, unreadable: str) -> Iterator[None]:
    """Around what is done with the files of a draft: whatever goes wrong with them is answered with the reason that is known,
    else with `unreadable`, never with the text of an exception, which can carry paths or bytes."""
    try:
        yield
    except (CommitUnanswered, HTTPException, *STORAGE_FAULTS):
        raise
    except RegionReadError as exc:
        raise HTTPException(422, exc.code) from None
    except Exception as exc:
        if ended_by_full_disk(store, exc):
            raise HTTPException(413, "disk_full") from None
        raise HTTPException(422, unreadable) from None


def receive_field(store, settings, touch, wid: str, sent: RegionFieldInput | OmeInput, uploads: Mapping[str, UploadFile]) -> dict:
    """Register the field that a request holds the files of."""
    fid = uid()
    unreadable = GENERIC_OME_CODE if isinstance(sent, OmeInput) else GENERIC_IMAGE_CODE
    with store.files.draft(wid, "fields", fid) as draft, refusing(store, unreadable):
        return register_field(store, settings, touch, wid, fid, draft, sent, receive(draft.folder, uploads))


def register_field(store, settings, touch, wid: str, fid: str, draft: Draft, sent: RegionFieldInput | OmeInput,
                   inputs: Mapping[str, Mapping[str, Any]]) -> dict:
    """Read the files of a draft and add their row. An upload that is sent again gets the field it made: then the draft is not
    kept. The caller has written the files itself, as regular files within FIELD_LIMIT, and measured them there: `inputs` is
    that (receive), and is not checked again."""
    total = sum(entry["bytes"] for entry in inputs.values())
    fingerprint = fingerprint_of(sent, inputs)

    def existing(conn):
        if sent.client_upload_id is None:
            return None
        row = conn.execute(select(fields).where(
            fields.c.workspace_id == wid, fields.c.client_upload_id == sent.client_upload_id)).mappings().first()
        if row is None:
            return None if isinstance(sent, OmeInput) else sent_with_other_evidence(conn, wid, sent, inputs)
        if row["upload_fingerprint"] != fingerprint:
            raise HTTPException(409, "region_upload_id_conflict")
        return dict(row)

    if sent.client_upload_id is not None:
        # A known key is resolved before decoding and quota checks. A changed or corrupt resend must not replace the accepted input.
        with store.transaction() as conn:
            touch(conn, wid)
            if (row := existing(conn)) is not None:
                return row
    require_disk(store)
    spec, info = read_field(draft.folder, sent, inputs)
    require_disk(store)
    storage = draft.publish()
    with store.transaction() as conn:
        # Decoded outside the write lock, so asked again in the transaction that adds the row: two sends can race.
        touch(conn, wid)
        if (row := existing(conn)) is not None:
            return row
        check_room(settings, conn.execute(select(workspaces.c.bytes).where(workspaces.c.id == wid)).mappings().one(), total)
        if holds_other_workflow(conn, wid, region=True):
            raise HTTPException(409, "workflow_kind_mismatch")
        # Channel IDs are local acquisition slots. Newly imported fields retain
        # their own metadata and receive no existing role assignment implicitly.
        conn.execute(fields.insert().values(
            id=fid, workspace_id=wid, metadata=spec.metadata.model_dump(mode="json"), image_info=info.model_dump(mode="json"),
            synthetic=False, client_upload_id=spec.client_upload_id, upload_fingerprint=fingerprint, display_name=spec.display_name,
            position=next_position(conn, wid), storage=storage))
        conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=workspaces.c.bytes + total))
        result = dict(conn.execute(select(fields).where(fields.c.id == fid)).mappings().one())
    draft.keep()
    return result


def fingerprint_of(sent: RegionFieldInput | OmeInput, inputs) -> str | None:
    """What an upload is recognised by when its key comes again. It is compared with those of saved rows, so its text stays."""
    if isinstance(sent, OmeInput):
        # A name is part of the accepted upload; unnamed uploads keep their historical fingerprint.
        text = json.dumps(inputs if sent.display_name is None else {"display_name": sent.display_name, "inputs": inputs}, sort_keys=True)
    elif sent.client_upload_id is None:
        return None
    else:
        text = json.dumps({"specification": sent.model_dump(mode="json", exclude={"client_upload_id"}), "inputs": inputs},
                          sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sent_with_other_evidence(conn, wid, spec: RegionFieldInput, inputs) -> dict | None:
    """The field that was registered from the same files, where only the evidence for a channel's role is another: selecting a
    detector role must not duplicate unchanged images or rewrite saved provenance. Identical bytes that are sent under a new key
    otherwise are a separate field: two fields may genuinely share content. The browser shows a duplicate warning; the researcher
    decides whether to exclude one."""
    def without_evidence(channels):
        return [{key: value for key, value in channel.items() if key != "identity_source"} for channel in channels]

    def evidence(channels):
        return [channel.get("identity_source") for channel in channels]

    wanted = spec.model_dump(mode="json")
    for candidate in conn.execute(select(fields).where(
            fields.c.workspace_id == wid, fields.c.display_name.is_not_distinct_from(spec.display_name)).order_by(fields.c.id)).mappings():
        info = candidate["image_info"]
        size = info.get("calibration")
        # The size the files record is the same for the same files.
        stated = None if size and size.get("source") == "file" else size
        if (info.get("inputs") == inputs and info.get("input_mode", "native") == spec.input_mode
                and stated == wanted["calibration"] and candidate["metadata"] == wanted["metadata"]
                and without_evidence(info["channels"]) == without_evidence(wanted["channels"])
                and evidence(info["channels"]) != evidence(wanted["channels"])):
            return dict(candidate)
    return None


def read_field(folder: Path, sent: RegionFieldInput | OmeInput, inputs) -> tuple[RegionFieldInput, RegionImageInfo]:
    """Read the files as the intake inspection does (region_inputs.py), and write the arrays beside them."""
    def saved(name, array):
        np.save(folder / name, array, allow_pickle=False)
        return measured(folder / name)

    planes: Iterable[np.ndarray]
    if isinstance(sent, OmeInput):
        planes, names = read_region_ome_channels(folder / "ome.tif")
        spec = RegionFieldInput.model_validate({"version": "1.1.0", "client_upload_id": sent.client_upload_id,
                                                "display_name": sent.display_name, "channels": ome_channels(names)})
        acquisition = ome_record(folder / "ome.tif", [channel.channel_id for channel in spec.channels])
    else:
        # Read as they are saved, so that not all of them are in memory.
        planes = (read_region_channel(folder / f"ch{i}.tif", sent.input_mode) for i in range(len(sent.channels)))
        spec, acquisition = sent, None
    shape, arrays, labels = None, {}, None
    for channel, pixels in zip(spec.channels, planes, strict=True):
        if shape not in (None, pixels.shape):
            raise RegionReadError(REGION_IMAGE_ERRORS["channel_dimensions_mismatch"])
        shape = pixels.shape
        arrays[channel.channel_id] = saved(f"channel-{channel.channel_id}.npy", pixels)
    if "labels" in inputs:
        try:
            labels = saved("labels.npy", read_label_tiff(folder / "labels.tif", shape))
        except ValueError as exc:
            raise RegionReadError(REGION_LABEL_ERRORS.get(str(exc), GENERIC_IMAGE_CODE)) from None
    recorded = field_pixel_size(folder / f"{slot}.tif" for slot in inputs if slot != "labels")
    return spec, RegionImageInfo.model_validate({
        "shape": list(shape or ()), "channels": spec.channels, "inputs": inputs, "channel_arrays": arrays, "labels_array": labels,
        "calibration": spec.calibration or file_calibration(recorded), "calibration_proposal": recorded,
        "input_mode": spec.input_mode, "acquisition": acquisition})
