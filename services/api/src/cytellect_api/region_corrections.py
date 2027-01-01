"""One request for the correction of an outline: it is saved, measured and adopted, or nothing is (K13-2 of the cloud migration plan).

The numbers are calculated in this process and wait for no job. The files are written before the transaction that names them, and
that transaction asks once more whether the page of the researcher still shows what is adopted. So a correction is seen as a whole or
not at all, and one that is refused or ends half-way leaves neither a revision nor a job nor a file.
"""

import math
import threading
import time
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
from cytellect_analysis.field_bands import closing_files
from cytellect_analysis.options import fast
from cytellect_analysis.region_contracts import Point, RegionExclusion, RegionMaskEdit, RegionReportType
from cytellect_analysis.region_corrections import touched_regions
from cytellect_analysis.regions import Id, RegionModel
from cytellect_analysis.saved_report import read_report
from fastapi import Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError

from .capacity import DATABASE_BYTES, disk_is_full
from .channel_assignments import assignments_at
from .columns import VARY, InColumns, in_pieces
from .db import add_job, attempts, events, jobs, revisions, rows_by_id, uid, workspaces
from .files import delete_folder, unanswered
from .outcomes import analysis_outcome, outcome_of
from .planning import bind_revision_plan
from .regions import field_columns, field_result, is_region, outlines
from .request_body import Checked
from .views import ContourView
from .workspace_selection import (
    Target,
    WorkspaceSelection,
    adopted_revisions,
    revision_target,
    selection_at,
    update_target_adoption,
    write_selection,
)

# Corrections that are calculated at the same time have so many pixels together; a larger image is alone. Who has no turn within
# these seconds is told to try again.
PIXELS_AT_ONCE, TURN_SECONDS = 12_000_000, 10
# Each of them, and each that waits for its turn, holds one of the 40 threads that answer all requests. The page sends one at a time.
CORRECTIONS_AT_ONCE, WAITING_AT_ONCE = 4, 4
# What a revision says of the one change that made it. Its successor has a change of its own.
CHANGES = ("region_edit", "region_metadata_edit", "channel_annotation_edit", "calibration_edit")


class RegionCorrection(RegionModel):
    """The change, and what the page showed when it was drawn."""
    field_id: Id
    region_set_id: Id
    operation: Literal["add", "replace", "split", "merge", "delete", "exclude"]
    ids: Annotated[list[Annotated[int, Field(ge=1, le=4294967295)]], Field(max_length=1000)] = Field(default_factory=list)
    polygon: Annotated[list[Point], Field(max_length=10000)] = Field(default_factory=list)
    reason: Annotated[str, Field(max_length=200)] | None = Field(default=None, description="Why the regions are left out (`exclude` only)")
    expected_mask_revision_id: Id
    selection_version: int = Field(ge=0)
    channel_assignment_version: int = Field(ge=0)

    @model_validator(mode="after")
    def one_change(self):
        if self.operation != "exclude":
            self.edit()
            if self.reason is not None:
                raise ValueError("region_edit_takes_no_reason")
        return self

    def edit(self) -> RegionMaskEdit:
        return RegionMaskEdit.model_validate(self.model_dump(include=set(RegionMaskEdit.model_fields)))

    def exclusions(self) -> list[dict[str, Any]]:
        try:
            if not self.ids or self.polygon or len(set(self.ids)) != len(self.ids):
                raise ValueError
            return [RegionExclusion(field_id=self.field_id, region_id=region, reason=self.reason or "").model_dump(mode="json") for region in self.ids]
        except ValueError:
            raise HTTPException(422, "region_exclusion_requires_ids_and_reason") from None


class CorrectedOutlines(BaseModel):
    changed: list[ContourView] = Field(description="The outlines of the regions that are new or have other pixels")
    removed_ids: list[int]
    metadata: dict[str, Any]


class CorrectedRegions(BaseModel):
    target: Target | None
    revision_id: str
    report: RegionReportType
    config: dict[str, Any]
    masks: CorrectedOutlines


class DroppedResult(BaseModel):
    target: Target
    revision_id: str


class RegionCorrectionView(BaseModel):
    """What the page needs to show the correction without reading anything again."""
    results: list[CorrectedRegions] = Field(description="The corrected regions, then the nucleoplasm that was made again from them")
    selection: WorkspaceSelection
    dropped: list[DroppedResult] = Field(description="Results that were adopted and belong to the earlier outlines")


@dataclass
class _Made:
    """A revision that is not saved yet."""
    before: Mapping[str, Any]  # the revision that it takes the place of
    row: dict[str, Any]
    output: Path
    attempt: str
    job: str = field(default_factory=uid)
    outcome: dict[str, Any] = field(default_factory=dict)


class _Turns:
    """How much is calculated at the same time."""

    def __init__(self) -> None:
        self._free, self._taken, self._running, self._waiting = threading.Condition(), 0, 0, 0

    @contextmanager
    def turn(self, pixels: int) -> Iterator[None]:
        def fits() -> bool:
            return not self._running or (self._running < CORRECTIONS_AT_ONCE and self._taken + pixels <= PIXELS_AT_ONCE)

        with self._free:
            if not fits():
                if self._waiting >= WAITING_AT_ONCE:
                    raise HTTPException(503, "busy_try_again")
                self._waiting += 1
                try:
                    if not self._free.wait_for(fits, TURN_SECONDS):
                        raise HTTPException(503, "busy_try_again")
                finally:
                    self._waiting -= 1
            self._running, self._taken = self._running + 1, self._taken + pixels
        try:
            yield
        finally:
            with self._free:
                self._running, self._taken = self._running - 1, self._taken - pixels
                self._free.notify_all()


class _UnsavedFiles:
    """The files of the Store, and those of the results that are not published yet."""

    def __init__(self, files, folders: Mapping[str, Path]) -> None:
        self._files, self._folders = files, folders

    def __getattr__(self, name):
        return getattr(self._files, name)

    def get(self, *parts: str) -> Path:
        if parts[0] not in self._folders:
            return self._files.get(*parts)
        path = self._folders[parts[0]].joinpath(*parts[1:])
        if not path.is_file():
            raise FileNotFoundError("stored_file_missing")
        return path

    def has(self, *parts: str) -> bool:
        return self._folders[parts[0]].joinpath(*parts[1:]).is_file() if parts[0] in self._folders else self._files.has(*parts)


class _Unsaved:
    """The Store as it will be once these revisions are saved: nucleoplasm is made from nucleoli that nobody else can see yet."""

    def __init__(self, store, made: list[_Made]) -> None:
        self._store, self._one = store, store.one
        self._rows = {one.row["id"]: one.row for one in made}
        self.files = _UnsavedFiles(store.files, {one.row["result_dir"]: one.output for one in made})

    def __getattr__(self, name):
        return getattr(self._store, name)

    def one(self, table, **filters):
        return (self._rows.get(filters.get("id")) if table is revisions else None) or self._one(table, **filters)


def _corrected_config(rev: Mapping[str, Any], body: RegionCorrection) -> dict[str, Any]:
    config = {name: deepcopy(value) for name, value in rev["config"].items() if name not in CHANGES}
    config["reuse_revision"] = rev["id"]
    if body.operation != "exclude":
        return {**config, "region_edit": body.edit().model_dump(mode="json")}
    added = body.exclusions()
    named = {(item["field_id"], item["region_id"]) for item in added}
    return {**config, "exclusions": [
        *(item for item in config.get("exclusions", []) if (item["field_id"], item["region_id"]) not in named), *added]}


def _targets(entry: Mapping[str, Any]) -> dict[str, str]:
    return dict(entry.get("target_revisions") or {})


@closing_files()
def _outlines_since(store, before: Mapping[str, Any], after: Mapping[str, Any], fid: str) -> tuple[list[dict], list[int]]:
    """The outlines that `before` does not have as they are, and the numbers of those that are gone."""
    old, new = (store.files.get(rev["result_dir"], fid, "labels.npy") for rev in (before, after))
    touched = touched_regions(*(np.load(path, allow_pickle=False, mmap_mode="r") for path in (old, new)))
    changed = outlines(store, new, touched) if touched else []
    return changed, sorted(touched - {item["id"] for item in changed})


def register_region_correction_routes(api, store, settings, owner, revision, touch):
    Owner = Annotated[str, Depends(owner)]
    turns = _Turns()

    def correctable(rev, body: RegionCorrection) -> int:
        """Refuse what no other state of the workspace would allow either. Returns how many pixels the image has."""
        config, fid = rev["config"], body.field_id
        if fid not in config["field_ids"]:
            raise HTTPException(404, "field_not_found")
        if (config["field_ids"] != [fid] or config.get("cohort_sources") or rev["state"] != "succeeded" or not rev["result_dir"]):
            raise HTTPException(409, "workspace_selection_invalid_revision")
        if body.region_set_id != config["recipe"]["region_set_id"]:
            raise HTTPException(422, "region_set_mismatch")
        if revision_target(rev) == "nucleoplasm" and body.operation != "exclude":
            raise HTTPException(422, "nucleoplasm_is_derived")
        outcome = outcome_of(store, rev)
        if outcome is None or outcome.get("unreadable"):
            raise HTTPException(409, "parent_revision_unavailable")
        if fid not in outcome["masks"]:
            raise HTTPException(409, "field_failed")
        if outcome["masks"][fid]["mask_revision_id"] != body.expected_mask_revision_id:
            raise HTTPException(409, "stale_region_mask")
        return math.prod(config["field_snapshot"][fid]["image_info"]["shape"])

    def adopted(conn, rev, body: RegionCorrection) -> tuple[dict[str, Any], dict[str, Any]]:
        """The selection and the row of the field, while they are those that the page shows."""
        selection = selection_at(conn, rev["workspace_id"])
        entry = next((row for row in selection["entries"] if row.get("field_id") == body.field_id), None)
        if (selection["version"] != body.selection_version or entry is None
                or rev["id"] not in (entry.get("revision_id"), *_targets(entry).values())):
            raise HTTPException(409, "workspace_selection_changed")
        if assignments_at(conn, rev["workspace_id"])["version"] != body.channel_assignment_version:
            raise HTTPException(409, "channel_assignments_changed")
        return selection, entry

    def planned(before, config) -> _Made:
        attempt, now = uid(), time.time()
        return _Made(before, {"id": uid(), "workspace_id": before["workspace_id"], "parent_id": before["id"], "config": config, "state": "succeeded",
                             "reviewed": False, "review_record": None, "result_dir": f"runs/{attempt}/output", "created": now},
                     store.files.work("runs", attempt, "output"), attempt)

    def begun(conn, one: _Made, made: list[_Made]) -> None:
        """The attempt has a row before its folder is made, by which that is found again if this process stops."""
        conn.execute(attempts.insert().values(id=one.attempt, workspace_id=one.row["workspace_id"], job_id=one.job, created=one.row["created"]))
        made.append(one)

    def measured(one: _Made, of, fid: str, correction) -> str | None:
        """Calculate it. Returns why its image could not be measured, or None."""
        from cytellect_worker.leftovers import END_NOT_SAVED
        from cytellect_worker.regions import run_region_analysis

        one.output.parent.mkdir(parents=True)
        (one.output.parent / END_NOT_SAVED).touch()  # taken away once it is saved
        run_region_analysis(of, settings, {"revision_id": one.row["id"], "workspace_id": one.row["workspace_id"]}, one.output,
                            revision=one.row, correction=correction)
        report = read_report(one.output / "measurements.json")
        one.outcome = analysis_outcome(report)
        if fid in one.outcome["measured"]:
            return None
        return next((item.get("error") or item["reason"] for item in (*report["field_failures"], *report["excluded_failed_fields"])
                     if item["field_id"] == fid), "region_field_analysis_failed")

    def nucleoplasm_config(of, before, nucleoli: str, fid: str) -> dict[str, Any]:
        """The settings with which the adopted nucleoplasm is made again from the corrected nucleoli. What the researcher has left
        out of it stays left out as long as it is there."""
        config = {name: deepcopy(value) for name, value in before["config"].items() if name not in (*CHANGES, "reuse_revision")}
        config["recipe"]["nucleolar_revision_id"] = nucleoli
        if any(item["region_id"] is not None for item in config.get("exclusions", [])):
            from cytellect_worker.regions import nuclei_with_nucleoplasm

            there = nuclei_with_nucleoplasm(of, config["recipe"], before["workspace_id"], fid, config["field_snapshot"][fid]["image_info"])
            config["exclusions"] = [item for item in config["exclusions"] if item["region_id"] is None or item["region_id"] in there]
        bind_revision_plan(config, store.one(workspaces, id=before["workspace_id"])["analysis_plan"], parent_config=before["config"])
        return config

    def shown(of, before, row, fid: str, compact: bool) -> dict[str, Any]:
        result = (field_columns if compact else field_result)(of, row, fid)
        changed, removed = _outlines_since(of, before, row, fid)
        return {"target": revision_target(row), "revision_id": row["id"], **result,
                "masks": {"changed": changed, "removed_ids": removed, "metadata": result["report"]["field_masks"][fid]}}

    def answer(results, selection, dropped) -> dict[str, Any]:
        return {"results": results, "selection": WorkspaceSelection.model_validate(selection).model_dump(mode="json"), "dropped": dropped}

    def forget(made: list[_Made]) -> None:
        """Take away what was written for results that nobody will see. What cannot be deleted now is found by its attempt later
        (cytellect_worker/leftovers.py)."""
        for one in made:
            with suppress(OSError, SQLAlchemyError, HTTPException):
                delete_folder(one.output.parent)
                with store.transaction() as conn:
                    conn.execute(delete(attempts).where(attempts.c.id == one.attempt))

    def saved(rev, body: RegionCorrection, made: list[_Made], places: list[str]) -> tuple[dict[str, Any], list[dict[str, str]]]:
        """The one transaction in which the correction comes to be. Returns the new selection, and what is no longer adopted."""
        from cytellect_worker.leftovers import CORRECTION_SECONDS

        wid = rev["workspace_id"]
        with store.transaction() as conn:
            now = time.time()
            # A computer that slept meanwhile: the clean-up may take the files of so old an attempt at any moment.
            if now - min(one.row["created"] for one in made) > CORRECTION_SECONDS / 2:
                raise HTTPException(503, "busy_try_again")
            touch(conn, wid)
            selection, entry = adopted(conn, rev, body)
            before = dict(entry)
            for number, (one, place) in enumerate(zip(made, places, strict=True)):
                # The second is the later one in every list.
                conn.execute(revisions.insert().values(**{**one.row, "result_dir": place, "created": now + number / 1e6, "outcome": one.outcome}))
            entry["revision_id"] = made[0].row["id"]
            if len(made) > 1:
                entry["target_revisions"] = {**_targets(before), "nucleoplasm": made[1].row["id"]}
            update_target_adoption(adopted_revisions(conn, [entry, before]), wid, entry, before)
            left = _targets(entry)
            dropped = [{"target": target, "revision_id": rid} for target, rid in _targets(before).items() if target not in left]
            for one, place in zip(made, places, strict=True):
                add_job(conn, settings, wid, one.row["id"], "analysis", {"correction": True, "dropped": dropped}, one.row["config"],
                        finished={"id": one.job, "lease": one.attempt, "result_dir": place})
                conn.execute(events.insert().values(id=uid(), kind="job_finished", created=now,
                                                    data={"kind": "analysis", "state": "succeeded", "attempt": 1}))
            updated = {"version": selection["version"] + 1, "entries": selection["entries"]}
            write_selection(conn, wid, updated)
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(active_revision=made[0].row["id"]))
        return updated, dropped

    def saved_before(rev, body: RegionCorrection, compact: bool) -> dict[str, Any] | None:
        """The answer to this very request, where it was saved and the answer was lost. Anything saved after it is another tab's."""
        fid = body.field_id
        with store.read() as conn:
            selection = selection_at(conn, rev["workspace_id"])
            entry: dict[str, Any] = next((row for row in selection["entries"] if row.get("field_id") == fid), {})
            targets = _targets(entry)
            known = rows_by_id(conn, revisions, [rid for rid in (entry.get("revision_id"), targets.get("nucleoplasm")) if rid])
            done = known.get(entry.get("revision_id") or "")
            if (selection["version"] != body.selection_version + 1 or done is None or done["parent_id"] != rev["id"]
                    or done["config"] != _corrected_config(rev, body)):
                return None
            payload = conn.execute(select(jobs.c.payload).where(
                jobs.c.revision_id == done["id"], jobs.c.kind == "analysis").order_by(jobs.c.created, jobs.c.id).limit(1)).scalar() or {}
            pairs = [(rev, done)]
            plasm = known.get(targets.get("nucleoplasm") or "")
            if plasm and plasm is not done and plasm["config"]["recipe"].get("nucleolar_revision_id") == done["id"]:
                pairs += [(before, plasm) for before in rows_by_id(conn, revisions, [plasm["parent_id"]]).values()]
        if not payload.get("correction"):
            return None
        return answer([shown(store, before, row, fid, compact) for before, row in pairs], selection, payload["dropped"])

    def correct_now(rev, body: RegionCorrection, compact: bool) -> dict[str, Any]:
        from cytellect_worker.regions import Correction

        wid, fid, made = rev["workspace_id"], body.field_id, list[_Made]()
        first = planned(rev, _corrected_config(rev, body))
        quick = fast("corrections")
        try:
            with store.transaction() as conn:
                touch(conn, wid)
                _, entry = adopted(conn, rev, body)
                plasm = next(iter(rows_by_id(conn, revisions, [rid for target, rid in _targets(entry).items() if target == "nucleoplasm"]).values()), None)
                begun(conn, first, made)
            if reason := measured(first, store, fid, Correction() if quick else None):
                raise HTTPException(422, reason)
            if revision_target(rev) == "nucleoli" and plasm and plasm["config"]["recipe"].get("nucleolar_revision_id") == rev["id"]:
                of = _Unsaved(store, made)
                second = planned(plasm, nucleoplasm_config(of, plasm, first.row["id"], fid))
                with store.transaction() as conn:
                    touch(conn, wid)
                    begun(conn, second, made)
                if measured(second, of, fid, Correction(replaced=dict(plasm)) if quick else None):
                    forget([made.pop()])  # The nucleoli are right all the same.
            of = _Unsaved(store, made)
            results = [shown(of, one.before, one.row, fid, compact) for one in made]
            sent = [{"id": one.job, "kind": "analysis", "workspace_id": wid, "lease": one.attempt} for one in made]
            with ThreadPoolExecutor(len(made)) as threads:
                places = list(threads.map(store.files.publish_run, sent, [one.output for one in made]))
            selection, dropped = saved(rev, body, made, places)
        except BaseException as error:
            if not unanswered(error):  # else its rows may be saved, and need their files
                forget(made)
            if isinstance(error, Exception) and deleted(wid):  # whatever failed because its files are gone
                raise HTTPException(404, "workspace_not_found") from None
            raise
        settle(made)
        return answer(results, selection, dropped)

    def deleted(wid: str) -> bool:
        with suppress(SQLAlchemyError, HTTPException):
            return not store.workspace_is_live(store.one(workspaces, id=wid))
        return False

    def settle(made: list[_Made]) -> None:
        """The results are saved. In the Web service their files are in the storage, and not needed here."""
        from cytellect_worker.leftovers import END_NOT_SAVED

        for one in made:
            with suppress(OSError):
                if store.files.on_disk:
                    (one.output.parent / END_NOT_SAVED).unlink(missing_ok=True)
                else:
                    delete_folder(one.output.parent)

    @api.post("/v1/revisions/{rid}/region-corrections", response_model=RegionCorrectionView)
    def correct_regions(rid: str, body: Checked[RegionCorrection], who: Owner, compact: InColumns):
        """Correct the adopted regions of one image, measure what that touches and adopt the result, all in this request. The same
        request sent again, as when the answer was lost, changes nothing more and is answered as the first one was. The screen asks for
        the tables in columns (columns.py)."""
        rev = revision(rid, who)
        if not is_region(rev):
            raise HTTPException(409, "region_analysis_required")
        if body.operation == "exclude":
            body.exclusions()
        pixels = correctable(rev, body)
        if disk_is_full(store, DATABASE_BYTES):
            raise HTTPException(413, "disk_full")
        try:
            with turns.turn(pixels):
                done = correct_now(rev, body, compact)
        except HTTPException as refused:
            if refused.detail != "workspace_selection_changed" or (before := saved_before(rev, body, compact)) is None:
                raise
            done = before
        return in_pieces(done) if compact else JSONResponse(done, headers=VARY)  # plain JSON already, as that of region-result
