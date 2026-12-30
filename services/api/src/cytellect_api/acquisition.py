"""What the image files record about their acquisition, kept with each field (genellect/cytellect#337).

Registration reads the record and the pixel size of an OME file. A field registered before that is read once from its
original, which the workspace keeps, the first time the workspace lists or uses it. Pixels are never read or changed.
"""
from typing import Annotated

from cytellect_analysis.acquisition_record import (
    AcquisitionRecord,
    acquisition_dates,
    compare_settings,
    pixel_sizes,
    record_from_ome,
)
from cytellect_analysis.images import open_tiff
from cytellect_analysis.recalibration import recalibrated_report
from cytellect_analysis.region_contracts import RegionImageInfo
from defusedxml import ElementTree
from fastapi import Depends
from sqlalchemy import select, update

from .db import fields

MAX_XML = 4 * 1024 * 1024


def ome_record(path, channel_ids) -> AcquisitionRecord:
    """The file's acquisition record; an absent or malformed one is a record of nothing. A file that cannot be opened now
    raises OSError: that says nothing about its record."""
    try:
        with open_tiff(path) as tif:
            xml = tif.ome_metadata
        if not xml or len(xml) > MAX_XML:
            return AcquisitionRecord()
        return record_from_ome(ElementTree.fromstring(xml), list(channel_ids))
    except OSError:
        raise
    except Exception:
        return AcquisitionRecord()


def file_calibration(proposal) -> dict | None:
    """The file's own pixel size as the field's, marked as read from the file."""
    return None if proposal is None else {"pixel_size_x_um": proposal["pixel_size_x_um"],
                                          "pixel_size_y_um": proposal["pixel_size_y_um"], "source": "file"}


def _needs_record(info) -> bool:
    return info.get("kind") == "region-2d" and set(info.get("inputs", {})) == {"ome"} and info.get("acquisition") is None


def read_missing_records(store, wid) -> None:
    """Read the records of this workspace's OME fields registered before records were kept, once each."""
    pending = [dict(row) for row in store.rows(fields, workspace_id=wid) if _needs_record(row["image_info"])]
    if not pending:
        return
    read = {}
    for row in pending:
        channels = [channel["channel_id"] for channel in row["image_info"]["channels"]]
        try:
            read[row["id"]] = ome_record(store.files.field(wid, row["id"], "ome.tif"), channels)
        except OSError:
            continue  # Read again the next time the workspace is used.
    with store.transaction() as conn:
        for fid, record in read.items():
            current = conn.execute(select(fields.c.image_info).where(fields.c.id == fid)).scalar_one_or_none()
            if current is None or not _needs_record(current):
                continue
            updated = {**current, "acquisition": record.model_dump(mode="json")}
            if updated.get("calibration") is None:
                updated["calibration"] = file_calibration(updated.get("calibration_proposal"))
            RegionImageInfo.model_validate(updated)
            conn.execute(update(fields).where(fields.c.id == fid).values(image_info=updated))  # with what a later version wrote


def current_report(store, rev, report, field_id):
    """A field's own measurement, read with the field's current pixel size. A cohort, which a saved result was calculated
    from, keeps the size it holds."""
    if rev["config"].get("cohort_sources"):
        return report
    row = store.field(field_id)
    if row is None:
        return report
    return recalibrated_report(report, field_id, row["image_info"].get("calibration"))


def register_acquisition_routes(api, store, owner, workspace, is_region):
    Owner = Annotated[str, Depends(owner)]

    @api.get("/v1/workspaces/{wid}/acquisition")
    def acquisition(wid: str, who: Owner):
        """What the workspace's files record, compared by the shared implementation the statistics use: the settings of
        every channel together, as comparisons 2.x weigh them, and of each channel, the pixel sizes, and each field's acquisition date."""
        workspace(wid, who)
        read_missing_records(store, wid)
        rows = {row["id"]: dict(row) for row in store.rows(fields, workspace_id=wid) if is_region(row)}
        infos = {fid: row["image_info"] for fid, row in rows.items()}
        channels = sorted({channel["channel_id"] for info in infos.values() for channel in info["channels"]})
        return {"settings": compare_settings(infos, channels, before=True),
                "channels": {cid: compare_settings(infos, [cid], before=True) for cid in channels},
                "pixel_sizes": pixel_sizes(infos), "dates": acquisition_dates(rows)}
