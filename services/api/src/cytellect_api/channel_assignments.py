"""Explicit current channel identities, separate from immutable upload/revision records."""
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Annotated, Any, Literal, cast, get_args

from cytellect_analysis.one_colour import Image, channels_of, nuclear_channel, of_all, offered
from cytellect_analysis.regions import Id, Label, RegionModel
from fastapi import Depends, HTTPException
from pydantic import Field, field_validator, model_validator
from sqlalchemy import select

from .db import fields, revisions, rows_by_id, uid, workspace_channel_assignments
from .request_body import Checked
from .workspace_selection import selection_at


class ChannelAssignment(RegionModel):
    channel_id: Id
    stain: Label | None
    role: Literal["nuclear", "measure", "unused"]

    @field_validator("stain")
    @classmethod
    def descriptive_stain(cls, value):
        if value is not None and (not value.strip() or any(ord(char) < 32 for char in value)):
            raise ValueError("channel_stain_invalid")
        return value.strip() if value is not None else None


# How roles that no person chose were found: by the names in the image's own file, or by its pixels and the other images. The
# latter is no evidence: the workspace decides it anew with every image that comes. Absent: a person chose them (or it is older).
# Roles can also be those of an image before it with the same colours, which a person had chosen or the names of its file say.
Decided = Literal["name", "image", "as_person", "as_name"]
# Who stands behind the roles of an image, for everything that reads them: a person who chose them, the names in its own file, or nobody:
# then they are a guess. A stain that comes with a guess is that of other images, and nobody has said it of this one either.
Stands = Literal["person", "name", "guess"]


def decided_of(group: Mapping[str, Any]) -> Decided | None:
    """How the roles of a group of images were found. It is kept in its ID, which the versions before 2026-12-30 read as any other: a field
    that they do not know would keep them from opening the workspace."""
    way = group["id"].partition("-")[0]
    return cast(Decided, way) if way in get_args(Decided) else None


def stands_behind(effective: Mapping[str, Any]) -> Stands:
    """``effective``: what `effective_assignments` gives."""
    way = effective.get("decided")
    return "guess" if way == "image" else "name" if way in ("name", "as_name") else "person"


class ChannelAssignmentGroup(RegionModel):
    id: Id
    field_ids: list[Id]
    channel_ids: list[Id]
    assignments: list[ChannelAssignment]
    decided: Decided | None = Field(default=None, exclude_if=lambda value: value is None)


class ChannelAssignments(RegionModel):
    version: int = Field(ge=0)
    assignments: list[ChannelAssignment]
    global_field_ids: list[Id] = Field(default_factory=list)
    groups: list[ChannelAssignmentGroup] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique(self):
        if len({item.channel_id for item in self.assignments}) != len(self.assignments):
            raise ValueError("duplicate_channel_assignment")
        if sum(item.role == "nuclear" for item in self.assignments) > 1:
            raise ValueError("single_nuclear_channel_required")
        return self


class WorkspaceColour(RegionModel):
    """A colour of all images together, with a channel ID that stands for it in a request."""
    channel_id: Id
    label: str
    stain: str | None
    nuclear: bool
    ids: dict[Id, Id]  # what its channel is called in every image that has it


class ChannelAssignmentsWrite(RegionModel):
    version: int = Field(ge=0)
    assignments: list[ChannelAssignment]
    field_ids: list[Id] | None = None
    decided: Decided | None = None

    @model_validator(mode="after")
    def unique(self):
        ChannelAssignments(version=self.version, assignments=self.assignments)
        if self.field_ids is not None and (not self.field_ids or len(set(self.field_ids)) != len(self.field_ids)):
            raise ValueError("channel_assignment_field_selection_invalid")
        if self.decided is not None and self.field_ids is None:
            raise ValueError("channel_assignment_decided_without_fields")
        return self


def assignments_at(conn, wid):
    row = conn.execute(select(workspace_channel_assignments).where(
        workspace_channel_assignments.c.workspace_id == wid)).mappings().first()
    return {"version": row["version"], "assignments": row["assignments"], "global_field_ids": row["global_field_ids"], "groups": row["groups"]} if row else {"version": 0, "assignments": [], "global_field_ids": [], "groups": []}


def assignments_of(snapshot, field_ids):
    """The snapshot as far as it is about these fields, whose assignments it gives as the whole one does. An analysis
    keeps this part: a workspace has one analysis per field and region, and each would repeat every other field."""
    own = set(field_ids)
    groups = [{**group, "field_ids": [fid for fid in group["field_ids"] if fid in own]} for group in snapshot["groups"]]
    return {**snapshot, "global_field_ids": [fid for fid in snapshot["global_field_ids"] if fid in own],
            "groups": [group for group in groups if group["field_ids"]]}


def effective_assignments(snapshot, field_id):
    for group in snapshot.get("groups", []):
        if field_id in group["field_ids"]:
            return {"version": snapshot["version"], "assignments": group["assignments"], **({"decided": way} if (way := decided_of(group)) else {})}
    # Pre-migration saved revision snapshots retain their historical meanings.
    entries = snapshot["assignments"] if "global_field_ids" not in snapshot or field_id in snapshot["global_field_ids"] else []
    return {"version": snapshot["version"], "assignments": entries}


def unsaid_roles(snapshot, field_ids) -> dict[str, str]:
    """The images whose roles no person chose, each with how they were found. It is kept with a result (role_evidence)."""
    behind = {fid: stands_behind(effective_assignments(snapshot, fid)) for fid in field_ids}
    return {fid: "name" if way == "name" else "image" for fid, way in behind.items() if way != "person"}


def said_by_person(snapshot) -> dict[str, Any]:
    """The assignments that a person chose for these images. What a name says stands in the file of the image already, and what was taken from
    other images is said by those."""
    return {**snapshot, "groups": [group if decided_of(group) is None else {**group, "assignments": []} for group in snapshot.get("groups", [])]}


def entries_of(snapshot) -> Callable[[str], list]:
    """The entries that `effective_assignments` gives for a field, for asking about many: one group can name a thousand."""
    own: dict[str, list] = dict.fromkeys(snapshot.get("global_field_ids", ()), snapshot["assignments"])
    for group in reversed(snapshot.get("groups", [])):
        own.update(dict.fromkeys(group["field_ids"], group["assignments"]))
    others = [] if "global_field_ids" in snapshot else snapshot["assignments"]
    return lambda field_id: own.get(field_id, others)


def apply_channel_assignments(store, wid, rows, *, include_roles=False, assignment_snapshot=None):
    if assignment_snapshot is None:
        with store.read() as conn:
            assignment_snapshot = assignments_at(conn, wid)
    result = deepcopy([dict(row) for row in rows])
    for row in result:
        effective = effective_assignments(assignment_snapshot, row["id"])
        assigned, stands = {entry["channel_id"]: entry for entry in effective["assignments"]}, stands_behind(effective)
        for channel in row["image_info"].get("channels", []):
            entry = assigned.get(channel["channel_id"])
            if entry is None:
                continue
            if include_roles and stands == "guess":
                # With the stain of its own file, if that names one.
                channel["assignment_guessed"] = {"stain": None if channel.get("identity_source") in ("user_entered", "unresolved") else channel.get("stain")}
            channel.pop("identity_confirmed", None)
            if entry["stain"] is not None and entry["stain"] == channel.get("stain") and channel.get("identity_source") in ("filename", "ome_metadata"):
                channel["label"] = entry["stain"]  # as its own file says it: nobody entered it
            elif entry["stain"] is not None:
                channel.update(stain=entry["stain"], label=entry["stain"], identity_source="user_entered")
            elif channel.get("stain"):  # taken away by the researcher
                channel.update(stain=None, label=channel["channel_id"], identity_source="unresolved")
            else:  # it stays called as its file calls it ("EdU")
                channel.setdefault("identity_source", "unresolved")
            if include_roles:
                channel["assignment_role"] = entry["role"]
    return result


def with_nuclear(effective, channel):
    """A field's assignments with `channel` as its nuclear stain; unchanged when None."""
    if channel is None:
        return effective
    others = [entry for entry in effective["assignments"] if entry["channel_id"] != channel]
    return {**effective, "assignments": [*others, {"channel_id": channel, "stain": None, "role": "nuclear"}]}


def validate_assigned_roles(recipe, snapshot):
    assigned = {entry["channel_id"]: entry for entry in snapshot["assignments"]}
    defining = getattr(recipe, "defining_channel_id", None)
    nuclear = defining if recipe.source == "stardist_nuclear" else getattr(recipe, "nuclear_channel_id", None)
    if defining in assigned and assigned[defining]["role"] == "unused":
        raise HTTPException(422, "channel_assignment_unused")
    if nuclear in assigned and assigned[nuclear]["role"] != "nuclear":
        raise HTTPException(422, "channel_assignment_nuclear_role_required")


def told(saved):
    """The assignments as the workspace asks for them."""
    return {**saved, "groups": [{**group, **({"decided": way} if (way := decided_of(group)) else {})} for group in saved["groups"]]}


def register_channel_assignment_routes(api, store, owner, workspace, touch):
    Owner = Annotated[str, Depends(owner)]

    @api.get("/v1/workspaces/{wid}/channel-assignments", response_model=ChannelAssignments)
    def get_assignments(wid: str, who: Owner):
        workspace(wid, who)
        with store.read() as conn:
            return told(assignments_at(conn, wid))

    @api.get("/v1/workspaces/{wid}/colours", response_model=list[WorkspaceColour])
    def get_colours(wid: str, who: Owner):
        """The colours of all images together, as the results tell them apart (one_colour.py): what 統計 and グラフ can ask for."""
        workspace(wid, who)
        rows = [row for row in store.rows(fields, workspace_id=wid) if row["image_info"].get("channels")]
        with store.read() as conn:
            saved = assignments_at(conn, wid)
            entries = {entry["field_id"]: entry for entry in reversed(selection_at(conn, wid)["entries"]) if entry.get("field_id")}
            rows = apply_channel_assignments(store, wid, rows, include_roles=True, assignment_snapshot=saved)
            named = {row["id"]: next((channel["channel_id"] for channel in row["image_info"]["channels"] if channel.get("assignment_role") == "nuclear"), None) for row in rows}
            # (Nuclei that were adopted before roles were saved name their channel.)
            adopted = {fid: (entry.get("target_revisions") or {}).get("nuclei") or entry.get("revision_id") for fid, entry in entries.items() if fid in named and named[fid] is None}
            recipes = {rid: row["config"].get("recipe") for rid, row in rows_by_id(conn, revisions, [rid for rid in adopted.values() if rid], revisions.c.config).items()}
        images = [Image(row["id"], channels_of(row["image_info"]), named[row["id"]] or nuclear_channel(recipes.get(adopted.get(row["id"]) or "")),
                        row["image_info"].get("input_mode", "native"), bool((entries.get(row["id"]) or {}).get("exclusion_reason"))) for row in rows]
        found = []
        unused = {(row["id"], channel["channel_id"]) for row in rows for channel in row["image_info"]["channels"] if channel.get("assignment_role") == "unused"}
        # What the researcher uses in no image comes last.
        for channel_id, colour in sorted(offered(images), key=lambda one: {*one[1].ids.items()} <= unused):
            named_as = of_all(colour.channels)
            found.append({"channel_id": channel_id, "label": named_as["label"], "stain": named_as.get("stain"), "nuclear": colour.nuclear, "ids": colour.ids})
        return found

    @api.put("/v1/workspaces/{wid}/channel-assignments", response_model=ChannelAssignments)
    def save_assignments(wid: str, body: Checked[ChannelAssignmentsWrite], who: Owner):
        workspace(wid, who)
        with store.transaction() as conn:
            touch(conn, wid)
            previous = assignments_at(conn, wid)
            if previous["version"] != body.version:
                raise HTTPException(409, "channel_assignments_changed")
            registered = conn.execute(select(fields).where(fields.c.workspace_id == wid)).mappings().all()
            registered_ids = {row["id"] for row in registered}
            selected_ids = set(body.field_ids) if body.field_ids is not None else registered_ids
            if selected_ids - registered_ids:
                raise HTTPException(422, "channel_assignment_unknown_field")
            selected = [row for row in registered if row["id"] in selected_ids]
            configurations = {tuple(sorted(channel["channel_id"] for channel in row["image_info"].get("channels", []))) for row in selected}
            if body.field_ids is not None and len(configurations) != 1:
                raise HTTPException(422, "channel_assignment_mixed_configuration")
            ids = {channel["channel_id"] for row in selected for channel in row["image_info"].get("channels", [])}
            supplied = {entry.channel_id for entry in body.assignments}
            if supplied - ids:
                raise HTTPException(422, "channel_assignment_unknown_channel")
            if ids != supplied:
                raise HTTPException(422, "channel_assignments_all_channels_required")
            entries = [entry.model_dump() for entry in body.assignments]
            if body.field_ids is None:
                updated = {"version": body.version + 1, "assignments": entries, "global_field_ids": sorted(selected_ids), "groups": []}
            else:
                groups = [{**group, "field_ids": [fid for fid in group["field_ids"] if fid not in selected_ids]}
                          for group in previous["groups"]]
                groups = [group for group in groups if group["field_ids"]]
                groups.append({"id": f"{body.decided}-{uid()}" if body.decided else uid(), "field_ids": sorted(selected_ids), "channel_ids": sorted(ids), "assignments": entries})
                updated = {"version": body.version + 1, "assignments": previous["assignments"],
                           "global_field_ids": [fid for fid in previous["global_field_ids"] if fid not in selected_ids], "groups": groups}
            if previous["version"]:
                conn.execute(workspace_channel_assignments.update().where(
                    workspace_channel_assignments.c.workspace_id == wid).values(**updated))
            else:
                conn.execute(workspace_channel_assignments.insert().values(workspace_id=wid, **updated))
            return told(updated)
