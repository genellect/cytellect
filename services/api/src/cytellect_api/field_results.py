"""A field's saved result without its regions: what a list of many fields shows and asks of each.

The values and the outlines of the regions are read for the fields on screen (`region-result`). Everything else about the
results of a workspace comes from here, in one answer and from the database alone, however many fields it has.
"""
from collections import Counter
from collections.abc import Iterable
from typing import Annotated, Any

from cytellect_analysis.region_policy import PROTOCOL_BY_MODE
from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from .acquisition import read_missing_records
from .db import in_pieces, revisions, rows_by_id
from .outcomes import outcome_with_fields
from .workspace_selection import selection_at

# What `field_result` asks of a revision.
COLUMNS = (revisions.c.workspace_id, revisions.c.state, revisions.c.config, revisions.c.result_dir, revisions.c.outcome)


class FieldResult(BaseModel):
    """The result a finished analysis holds for one field. `failure`: why it has none; its counts are then 0."""
    field_id: str
    revision_id: str
    recipe: dict[str, Any]
    measurement: dict[str, Any] | None
    protocol_version: str
    exclusions: list[dict[str, Any]]
    backgrounds: dict[str, Any]
    confirmed_channel_ids: list[str]
    mask_revision_id: str | None
    regions: int = Field(description="The outlined regions, excluded ones included")
    channels: list[str] = Field(description="The channels measured")
    saturated: list[str] = Field(description="The channels with a saturated pixel in a region that is not excluded")
    channel_provenance: list[dict[str, Any]] = Field(description="What each channel, named by its ID, was measured from")
    stains: dict[str, str | None] = Field(description="Each channel's stain as the analysis recorded it")
    failure: str | None
    corrections: int | None = Field(default=None, description="How many outlines were changed by hand (`corrections_in`), of a result in use")


def corrections_in(conn, results: Iterable[str]) -> Counter[str]:
    """How many outlines of these results (by id) were changed by hand since they were found: each region that was added, deleted, drawn
    again, split or merged, as the column of the statistics counts them (mask_corrections.py). Leaving a region out changes no outline.
    Every correction is a result made from the one before it: those of all are followed back in one question."""
    count: Counter[str] = Counter()
    edit, before = revisions.c.config["region_edit"], revisions.c.config["reuse_revision"].as_string()
    for some in in_pieces(dict.fromkeys(results)):
        made = select(revisions.c.id.label("result"), edit.label("edit"), before.label("before")).where(revisions.c.id.in_(some)).cte("made", recursive=True)
        made = made.union_all(select(made.c.result, edit, before).join(made, revisions.c.id == made.c.before))
        for rid, change in conn.execute(select(made.c.result, made.c.edit)):
            if change:
                count[rid] += len(change["ids"]) if change["operation"] in ("delete", "merge") else 1
    return count


def field_result(store, revision, fid) -> FieldResult:
    config, outcome = revision["config"], outcome_with_fields(store, revision)
    summary = outcome["fields"].get(fid, {})
    measurement = config.get("measurement")
    return FieldResult(
        field_id=fid, revision_id=revision["id"], recipe=config["recipe"], measurement=measurement,
        protocol_version="1.0.0" if measurement is None else PROTOCOL_BY_MODE[measurement["mode"]],
        exclusions=config.get("exclusions", []), backgrounds=config.get("backgrounds", {}),
        confirmed_channel_ids=config.get("confirmed_channel_ids", []),
        mask_revision_id=(outcome["masks"].get(fid) or {}).get("mask_revision_id"),
        regions=summary.get("regions", 0), channels=summary.get("channels", []), saturated=summary.get("saturated", []),
        channel_provenance=summary.get("provenance", []),
        stains={channel["channel_id"]: channel.get("stain")
                for channel in config["field_snapshot"][fid]["image_info"]["channels"]},
        failure=None if summary else outcome["failures"].get(fid) or "region_field_analysis_failed")


def field_results(store, conn, wid, wanted) -> list[FieldResult]:
    """`wanted`: revision and field of each. One that is not a finished analysis of that field in this workspace is left
    out."""
    known = rows_by_id(conn, revisions, [rid for rid, _ in wanted], *COLUMNS)
    return [field_result(store, known[rid], fid) for rid, fid in wanted
            if rid in known and known[rid]["workspace_id"] == wid and known[rid]["state"] == "succeeded"
            and known[rid]["config"].get("analysis_kind") == "region-2d" and fid in known[rid]["config"]["field_snapshot"]]


def register_field_result_routes(api, store, owner, workspace):
    Owner = Annotated[str, Depends(owner)]

    @api.get("/v1/workspaces/{wid}/adopted-results", response_model=list[FieldResult])
    def adopted_results(wid: str, who: Owner):
        """The results the workspace's fields use (every region of every field), without their regions."""
        workspace(wid, who)
        read_missing_records(store, wid)
        with store.read() as conn:
            wanted = [(rid, entry["field_id"]) for entry in selection_at(conn, wid)["entries"] if entry["field_id"]
                      for rid in dict.fromkeys([entry.get("revision_id"), *(entry.get("target_revisions") or {}).values()]) if rid]
            count = corrections_in(conn, [rid for rid, _ in wanted])
            return [result.model_copy(update={"corrections": count[result.revision_id]}) for result in field_results(store, conn, wid, wanted)]
