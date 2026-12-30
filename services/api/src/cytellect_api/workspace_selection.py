"""Persisted field adoption; whole-ledger CAS prevents stale tabs changing cohorts."""
from typing import Annotated, Literal

from cytellect_analysis.experiment_design import ShortLabel
from cytellect_analysis.gfp_selection import outlines_cells
from cytellect_analysis.regions import FIELD_EXCLUSION_REASON_MAX, Id, RegionModel
from fastapi import Depends, HTTPException
from pydantic import Field, model_validator
from sqlalchemy import select

from .db import FIELD_ORDER, fields, jobs, revisions, rows_by_id, workspace_selections, workspaces
from .request_body import Checked

Target = Literal["nuclei", "gfp", "ncl", "nucleoli", "nucleoplasm", "cell"]


# A file name as the researcher chose it (a folder-relative path when one is known). Names are research data:
# they stay in this database and the researcher's own export and are never logged. A proposal request sends the
# names of a registered field, relative to the folder the researcher chose, within the consented scope (SECURITY.md).
IntakeName = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f\x7f]+$")]
ReasonCode = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[a-z0-9_]+$")]


def _omitted(value):
    return value is None


class IntakeTarget(RegionModel):
    """Where the researcher asked the images to go; applied once the field exists (#284 control C)."""
    run_id: Id
    group_id: Id
    sample: ShortLabel | None = None


class WorkspaceIntake(RegionModel):
    """What the app knows about one attempted field: its files, how far it got and why it stopped.

    Rows without a field (pending, rejected) are technical missing data: they are counted in the
    comparison's n breakdown, never asked for a reason, and never block a comparison (#284 decision 2)."""
    names: list[IntakeName] = Field(min_length=1, max_length=16)
    state: Literal["pending", "rejected", "registered"]
    stage: Literal["inspect", "register"] | None = Field(default=None, exclude_if=_omitted)
    code: ReasonCode | None = Field(default=None, exclude_if=_omitted)
    target: IntakeTarget | None = Field(default=None, exclude_if=_omitted)
    # The researcher recorded that an image with the same pixels as another is a separate acquisition.
    separate: Literal[True] | None = Field(default=None, exclude_if=_omitted)


class WorkspaceSelectionEntry(RegionModel):
    id: Id
    field_id: Id | None = None
    revision_id: Id | None = None
    exclusion_reason: str | None = Field(default=None, min_length=1, max_length=FIELD_EXCLUSION_REASON_MAX)
    target_revisions: dict[Target, Id] | None = Field(default=None, max_length=6, exclude_if=_omitted)
    intake: WorkspaceIntake | None = Field(default=None, exclude_if=_omitted)

    @model_validator(mode="after")
    def coherent(self):
        if (self.revision_id or self.target_revisions) and not self.field_id:
            raise ValueError("field_required")
        if self.intake and (self.intake.state == "registered") != bool(self.field_id):
            raise ValueError("intake_state_mismatch")
        if self.exclusion_reason is not None and not self.exclusion_reason.strip():
            raise ValueError("exclusion_reason_required")
        return self


class WorkspaceSelection(RegionModel):
    version: int = Field(ge=0)
    entries: list[WorkspaceSelectionEntry]

    @model_validator(mode="after")
    def unique(self):
        ids = [entry.id for entry in self.entries]
        fids = [entry.field_id for entry in self.entries if entry.field_id]
        if len(ids) != len(set(ids)) or len(fids) != len(set(fids)):
            raise ValueError("duplicate_selection")
        return self


def revision_target(revision):
    recipe = revision["config"].get("recipe", {})
    if outlines_cells(recipe):
        return "cell"
    if recipe.get("source") == "stardist_nuclear":
        return "nuclei"
    if recipe.get("source") == "fiji_nuclear_compartment":
        return recipe.get("compartment")
    if recipe.get("source") == "fiji_positive_regions":
        return {"gfp_positive": "gfp", "ncl_positive": "ncl"}.get(recipe.get("region_set_id"))
    return None


def adopted_revisions(conn, entries) -> dict[str, dict]:
    """What `update_target_adoption` asks of the revisions these rows name, by id."""
    named = [rid for entry in entries for rid in (entry.get("revision_id"), *(entry.get("target_revisions") or {}).values()) if rid]
    return rows_by_id(conn, revisions, named, revisions.c.workspace_id, revisions.c.state, revisions.c.config)


def selected_revision(known, wid, fid, rid):
    rev = known.get(rid)
    if (not rev or rev["workspace_id"] != wid or rev["state"] != "succeeded"
            or rev["config"].get("field_ids") != [fid] or rev["config"].get("cohort_sources")):
        raise HTTPException(409, "workspace_selection_invalid_revision")
    return rev


def update_target_adoption(known, wid, entry, before):
    """`known`: the revisions both rows name (`adopted_revisions`)."""
    # Omitted maps from older clients preserve previously adopted targets.
    targets = dict(entry.get("target_revisions", (before or {}).get("target_revisions", {})))
    # The region in use stays adopted when another one is chosen. Rows of earlier versions do not name it: they had no
    # map at all, or left out cells that Cellpose found.
    if before and before.get("revision_id"):
        previous = selected_revision(known, wid, entry["field_id"], before["revision_id"])
        previous_target = revision_target(previous)
        if previous_target and previous_target not in before.get("target_revisions", {}):
            targets.setdefault(previous_target, previous["id"])
    active = selected_revision(known, wid, entry["field_id"], entry["revision_id"]) if entry["revision_id"] else None
    active_target = revision_target(active) if active else None
    if active_target and active is not None:
        targets[active_target] = active["id"]
    resolved = {}
    for target, rid in targets.items():
        rev = selected_revision(known, wid, entry["field_id"], rid)
        if revision_target(rev) != target:
            raise HTTPException(409, "workspace_target_revision_mismatch")
        resolved[target] = rev
    nucleus = resolved.get("nuclei")
    for target in ("nucleoli", "nucleoplasm"):
        derived = resolved.get(target)
        if not derived:
            continue
        recipe = derived["config"]["recipe"]
        if (not nucleus or recipe.get("nuclear_revision_id") != nucleus["id"]
                or recipe.get("nuclear_channel_id") != nucleus["config"]["recipe"].get("defining_channel_id")):
            if active_target == target:
                raise HTTPException(409, "workspace_derived_revision_stale")
            targets.pop(target)
    plasm = resolved.get("nucleoplasm") if "nucleoplasm" in targets else None
    source = plasm["config"]["recipe"].get("nucleolar_revision_id") if plasm else None
    # Nucleoplasm derived from adopted nucleoli is current only for those nucleoli.
    if source is not None and targets.get("nucleoli") != source:
        if active_target == "nucleoplasm":
            raise HTTPException(409, "workspace_derived_revision_stale")
        targets.pop("nucleoplasm")
    if targets or "target_revisions" in entry or "target_revisions" in (before or {}):
        entry["target_revisions"] = targets


def selection_at(conn, wid):
    saved = conn.execute(select(workspace_selections).where(workspace_selections.c.workspace_id == wid)).mappings().first()
    if saved:
        entries = [dict(entry) for entry in saved["entries"]]
        known = {entry["field_id"] for entry in entries}
        waiting = {entry["id"]: entry for entry in entries if not entry["field_id"]}
        for fid, upload in conn.execute(select(fields.c.id, fields.c.client_upload_id).where(
                fields.c.workspace_id == wid).order_by(*FIELD_ORDER)):
            if fid in known:
                continue
            interrupted = waiting.pop(upload, None)
            if interrupted:
                # The upload reached the API but its answer did not reach the app, or the app has not saved it yet.
                interrupted["field_id"] = fid
                if interrupted.get("intake"):
                    interrupted["intake"] = registered_intake(interrupted["intake"])
            else:
                entries.append({"id": fid, "field_id": fid, "revision_id": None, "exclusion_reason": None})
        return {"version": saved["version"], "entries": entries}
    # Old workspaces have no per-field adoption history. Preserve the current
    # revision where available. Ambiguous old field histories require adoption.
    active = conn.execute(select(workspaces.c.active_revision).where(workspaces.c.id == wid)).scalar_one()
    choices: dict[str, list[str]] = {}
    for rid, config in conn.execute(select(revisions.c.id, revisions.c.config).where(
            revisions.c.workspace_id == wid, revisions.c.state == "succeeded")):
        if len(config.get("field_ids") or ()) == 1 and not config.get("cohort_sources"):
            choices.setdefault(config["field_ids"][0], []).append(rid)
    entries = []
    for fid in conn.execute(select(fields.c.id).where(fields.c.workspace_id == wid).order_by(*FIELD_ORDER)).scalars():
        own = choices.get(fid, [])
        chosen = active if active in own else own[0] if len(own) == 1 else None
        entries.append({"id": fid, "field_id": fid, "revision_id": chosen, "exclusion_reason": None})
    return {"version": 0, "entries": entries}


def registered_intake(intake):
    """The intake record of a row whose field now exists: the failure it may have had is resolved."""
    return {key: value for key, value in intake.items() if key not in ("stage", "code")} | {"state": "registered"}


def says_something(entry) -> bool:
    """Whether a row says more than that its field is there. A field without a row is one whose outlines are not found yet, so
    fields that an import adds meanwhile change nothing that was selected."""
    return bool(not entry.get("field_id") or entry.get("revision_id") or entry.get("exclusion_reason")
                or entry.get("target_revisions") or entry.get("intake"))


def same_selection(one, other) -> bool:
    return one["version"] == other["version"] and [entry for entry in one["entries"] if says_something(entry)] == [
        entry for entry in other["entries"] if says_something(entry)]


def outlines_of(row) -> set[str]:
    """The outlines a field's row has adopted, of every target. Which of them was chosen last (`revision_id`) changes nothing about them."""
    return {rid for rid in (row.get("revision_id"), *(row.get("target_revisions") or {}).values()) if rid}


def family_outlines(known, row, target) -> set[str]:
    """Those of them that belong with the outlines of `target`: cells stand alone, and nuclei, nucleoli and nucleoplasm are made from
    one another, as `update_target_adoption` treats them. The nuclei that the recipe of Cellpose cells names do not make them one family:
    the detection of cells does not read them (docs/methods.md). `known`: the revisions that the row names."""
    return {rid for rid in outlines_of(row) if rid in known and (revision_target(known[rid]) == "cell") == (target == "cell")}


def same_sources(config, selection) -> bool:
    """Whether a comparison or an association still stands on what is adopted: every field of its set (`config`) has the outlines that it
    reads, and the same fields are left out for the same reason. The rest of the record does not count: its version, the target
    that is shown, outlines of another target, images that were added. A set reads no more of it than that: its nuclei that are left out
    are part of the outlines' revision, nucleoli and nucleoplasm go from the record with the nuclei they were made from, and groups, runs and
    pixel sizes were written into the set when it was put together."""
    rows, pins, stratum = {row["field_id"]: row for row in selection["entries"] if row["field_id"]}, config["cohort_sources"], config.get("stratum")
    scope = set(stratum["field_ids"]) if stratum else None
    for before in config["workspace_selection"]["entries"]:
        fid = before["field_id"]
        if fid is None or fid not in pins and (not before.get("exclusion_reason") or scope is not None and fid not in scope):
            continue
        now = rows.get(fid)
        if now is None or (now.get("exclusion_reason") or None) != (before.get("exclusion_reason") or None):
            return False
        if fid in pins and pins[fid]["revision_id"] not in outlines_of(now):
            return False
    return True


def assert_selection(conn, wid, expected):
    if not same_selection(selection_at(conn, wid), expected):
        raise HTTPException(409, "workspace_selection_changed")


def write_selection(conn, wid, updated):
    if conn.execute(select(workspace_selections.c.workspace_id).where(workspace_selections.c.workspace_id == wid)).first():
        conn.execute(workspace_selections.update().where(workspace_selections.c.workspace_id == wid).values(**updated))
    else:
        conn.execute(workspace_selections.insert().values(workspace_id=wid, **updated))
    return updated


def edit_to_adopt(conn, corrected, fid):
    """What the job of a correction holds, so that its end adopts it (Store.finish_in): what is corrected, and what the field had
    adopted when it was asked for."""
    entry: dict = next((entry for entry in selection_at(conn, corrected["workspace_id"])["entries"] if entry["field_id"] == fid), {})
    return {"field_id": fid, "corrected": corrected["id"], "target": revision_target(corrected), "targets": entry.get("target_revisions") or {}}


def still_adopted(selection, edit):
    """The field's row, if it still has the revision that was corrected."""
    row = next((entry for entry in selection["entries"] if entry["field_id"] == edit["field_id"]), None)
    return row if row and edit["corrected"] in (row["revision_id"], *(row.get("target_revisions") or {}).values()) else None


def adopt_edit(conn, wid, edit, rid) -> bool:
    """Adopts the correction `rid` as it finishes, if what it corrects is still adopted. What somebody has chosen since stays; an undo
    comes after this and stays too, because a correction finishes once. True where the correction is kept unadopted instead,
    because it would take away outlines that were adopted since: those of other targets that were made from the old ones."""
    current = selection_at(conn, wid)
    before = still_adopted(current, edit)
    if before is None:
        return False
    entry = {**before, "revision_id": rid}
    try:
        update_target_adoption(adopted_revisions(conn, [before, entry]), wid, entry, before)
    except HTTPException:
        return False  # The outlines it was made from are no longer adopted.
    after = entry.get("target_revisions") or {}
    if any(target != edit["target"] and edit["targets"].get(target) != chosen and after.get(target) != chosen
           for target, chosen in (before.get("target_revisions") or {}).items()):
        return True
    write_selection(conn, wid, {"version": current["version"] + 1,
                                "entries": [entry if one is before else one for one in current["entries"]]})
    return False


def give_up_edit(conn, jid) -> bool:
    """A correction that was kept unadopted is not wanted: it is offered no more. Its result stays saved."""
    payload = conn.execute(select(jobs.c.payload).where(jobs.c.id == jid)).scalar() or {}
    if not (payload.get("adopt") or {}).get("kept"):
        return False
    conn.execute(jobs.update().where(jobs.c.id == jid).values(payload={key: value for key, value in payload.items() if key != "adopt"}))
    return True


def register_workspace_selection_routes(api, store, owner, workspace, touch):
    Owner = Annotated[str, Depends(owner)]

    @api.get("/v1/workspaces/{wid}/selection", response_model=WorkspaceSelection)
    def get_selection(wid: str, who: Owner):
        workspace(wid, who)
        with store.read() as conn:
            return selection_at(conn, wid)

    @api.post("/v1/workspaces/{wid}/selection", response_model=WorkspaceSelection)
    def save_selection(wid: str, body: Checked[WorkspaceSelection], who: Owner):
        workspace(wid, who)
        entries = [entry.model_dump(mode="json") for entry in body.entries]
        with store.transaction() as conn:
            touch(conn, wid)
            previous = selection_at(conn, wid)
            if previous["version"] != body.version:
                raise HTTPException(409, "workspace_selection_changed")
            old = {entry["id"]: entry for entry in previous["entries"]}
            current = {entry["id"]: entry for entry in entries}
            # Only a row that never became a field may be removed ("追加をやめる"); a field's row stays.
            if any(old[eid]["field_id"] and says_something(old[eid]) for eid in set(old) - set(current)):
                raise HTTPException(409, "workspace_entries_cannot_disappear")
            registered = set(conn.execute(select(fields.c.id).where(fields.c.workspace_id == wid)).scalars())
            if {entry["field_id"] for entry in entries if entry["field_id"]} - registered:
                raise HTTPException(409, "workspace_all_fields_required")
            # A row saved as it is was checked when it was saved, and a finished revision never changes.
            changed = [(entry, old.get(entry["id"])) for entry in entries if entry != old.get(entry["id"])]
            if any(before and before["field_id"] and before["field_id"] != entry["field_id"] for entry, before in changed):
                raise HTTPException(409, "workspace_field_identity_changed")
            known = adopted_revisions(conn, [row for pair in changed for row in pair if row])
            for entry, before in changed:
                update_target_adoption(known, wid, entry, before)
            return write_selection(conn, wid, {"version": body.version + 1, "entries": entries})
