"""Durable workspace runs: queue dependencies on the worker and adopt only explicitly."""

import hashlib
import json
import math
import time
from copy import deepcopy
from typing import Annotated, Any, Literal

from cytellect_analysis.regions import Id, RegionModel
from fastapi import Depends, HTTPException
from pydantic import Field, model_validator
from sqlalchemy import select, update

from .analysis_spec import analysis_spec_at
from .channel_assignments import assignments_at, effective_assignments, with_nuclear
from .db import (
    attempts,
    fields,
    jobs,
    revisions,
    uid,
    workspace_analysis_runs,
    workspace_selections,
    workspaces,
)
from .mask_dependencies import can_rebind_compartment
from .outcomes import ensure_outcomes
from .region_enqueue import enqueue_region
from .workspace_selection import revision_target, selection_at, update_target_adoption

Target = Literal["nuclei", "nucleoli", "nucleoplasm", "cell"]
DONE = {"succeeded", "reused", "failed", "blocked"}
# Queued run steps are bounded per workspace and in all (#317 A1): run steps skip the 10-job cap of direct requests, so
# that a run is ordered by field rather than by stage, and these bounds keep one user from filling the worker's queue.
# A step over a bound stays pending and is queued once an earlier step finishes. The per-workspace bound is above the
# largest number of parallel slots (4), so it does not slow a run.
RUN_STEPS_PER_WORKSPACE = 8
RUN_STEPS_IN_ALL = 32


def run_step_limits(settings):
    """How many run steps may be queued or running, in one workspace and in all. In the Web service a workspace may ask for
    every container there is. Nothing bounds the steps in all: the run of one laboratory would keep those of the others out of
    the queue, where the claim gives each its turn (cloud/job_queue.py)."""
    if settings.runtime == "cloud":
        return settings.cpu_containers + settings.gpu_containers, math.inf
    return RUN_STEPS_PER_WORKSPACE, RUN_STEPS_IN_ALL


class WorkspaceRunRequest(RegionModel):
    request_id: Id
    spec_version: int = Field(ge=1)
    target: Target
    purpose: Literal["preview", "measurement"] = "measurement"
    field_ids: list[Id] = Field(min_length=1, max_length=100)
    # The nuclear stain proposed from the recorded stain name for fields whose stain is not confirmed yet (IN-05): a
    # preview detects on it, and its candidates cannot be adopted until the researcher confirms the stain (U02, L02).
    nuclear_channels: dict[Id, Id] = Field(default_factory=dict, max_length=100)

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.field_ids)) != len(self.field_ids):
            raise ValueError("analysis_run_duplicate_field")
        if self.nuclear_channels and (self.purpose != "preview" or self.target != "nuclei"
                                      or set(self.nuclear_channels) - set(self.field_ids)):
            raise ValueError("analysis_run_nuclear_proposal_invalid")
        return self


def run_view(row, conn=None):
    """The run as the API returns it. With a connection, a queued step whose job a worker has claimed reads
    `running`, with the time its attempt started (#317 A3): the stored steps change only when the worker
    advances the run, which it cannot do while it executes the step."""
    view = {
        key: row[key]
        for key in ("id", "workspace_id", "spec_version", "target", "state", "steps", "created", "updated")
    }
    if conn is None:
        return view
    queued = {step["job_id"]: index for index, step in enumerate(view["steps"])
              if step["state"] == "queued" and step.get("job_id")}
    if not queued:
        return view
    steps = deepcopy(view["steps"])
    claimed = conn.execute(
        select(jobs.c.id, attempts.c.created)
        .join(attempts, attempts.c.id == jobs.c.lease)
        .where(jobs.c.id.in_(list(queued)), jobs.c.state == "running")
    ).all()
    for job_id, started in claimed:
        steps[queued[job_id]].update(state="running", started=started)
    return {**view, "steps": steps}


# What is read, not how it is detected or measured: the primary-measure declaration (genellect/cytellect#257 RP-04) and
# the measure the image screen shows (genellect/cytellect#317 B6).
# What is read from results and changes no detection or measurement (build_run_request reads settings, processing,
# the channel assignments and the backgrounds): the primary-measure declaration, the measure the image shows, and the
# statistics and figure conditions with the experiment design they compare. Saving them keeps a run's candidates
# adoptable, so the researcher can set up statistics before adopting (#317 D4, U05).
READING_ONLY = (
    "primary_outcome",
    "requested_metric",
    "metrics",
    "selection",
    "statistics",
    "additional_analyses",
    "figure_proposals",
    "figure",
    "figure_presentation",
    "experiment",
)


def same_detection_spec(current, snapshot):
    """Whether two saved specifications agree in content apart from what is read (READING_ONLY). Declaring or showing
    a measure leaves detection and measurement unchanged, so a run's candidates stay adoptable and reusable after it;
    a difference in any other item refuses them. Content decides, not the version number: a save that changes
    nothing else keeps them too."""
    if not current or not snapshot:
        return False
    return {k: v for k, v in current.items() if k not in READING_ONLY} == {
        k: v for k, v in snapshot.items() if k not in READING_ONLY
    }


def request_fingerprint(body):
    # A request without proposed stains keeps the fingerprint it had before they existed.
    value = body.model_dump()
    if not value["nuclear_channels"]:
        del value["nuclear_channels"]
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def step_assignments(snapshot, step):
    """The assignments a step is built from: the saved ones, with the proposed nuclear stain where none is confirmed."""
    return with_nuclear(effective_assignments(snapshot, step["field_id"]), step.get("nuclear_channel"))


def adopted_for(conn, wid, fid, selection):
    entry: dict[str, Any] = next((value for value in selection["entries"] if value.get("field_id") == fid), {})
    targets = dict(entry.get("target_revisions", {}))
    if entry.get("revision_id"):
        rev = conn.execute(select(revisions).where(revisions.c.id == entry["revision_id"])).mappings().first()
        if rev and revision_target(rev):
            targets.setdefault(revision_target(rev), rev["id"])
    result = {}
    for target, rid in targets.items():
        row = conn.execute(select(revisions).where(revisions.c.id == rid)).mappings().first()
        if (
            row
            and row["workspace_id"] == wid
            and row["state"] == "succeeded"
            and row["config"].get("field_ids") == [fid]
        ):
            result[target] = dict(row)
    return result


def nuclear_scale_of(conn, wid):
    """How the nuclei that this analysis holds were sized (`detection_scale`); None while it holds none.

    Images added to an analysis are detected as those it holds, so what one figure compares was found in one way, and
    a newer way is used from the next analysis on (requirement A18). Where several were used all the same, it is the
    one of most fields; of equals, the one used last. Comparison sets only repeat the nuclei of their fields."""
    config = revisions.c.config
    way = config["recipe"]["detection_scale"].as_string()
    fields_of: dict[str, set] = {}
    last: dict[str, float] = {}
    for scale, field_ids, created in conn.execute(
        select(way, config["field_ids"], revisions.c.created)
        .where(
            revisions.c.workspace_id == wid,
            revisions.c.state.in_(["queued", "running", "succeeded"]),
            way.is_not(None),
            config["cohort_sources"].as_string().is_(None),
        )
    ):
        fields_of.setdefault(scale, set()).update(field_ids or [])
        last[scale] = max(created, last.get(scale, created))
    return max(fields_of, key=lambda scale: (len(fields_of[scale]), last[scale], scale), default=None)


def same_recipe(a, b):
    # Defaults are normalized by the same scientific request model before comparing.
    from cytellect_analysis.region_contracts import RegionAnalysisRequest
    from cytellect_analysis.region_policy import RawIntensityPolicy

    try:
        previous = RegionAnalysisRequest(
            recipe=a,
            field_ids=["comparison"],
            backgrounds={},
            measurement=RawIntensityPolicy(version="1.1.0", mode="raw_intensity"),
        )
        return previous.recipe.model_dump(mode="json") == b.model_dump(mode="json")
    except ValueError:
        return False


def advance_workspace_runs(store, settings, workspace_ids=None):
    """One SQLite write lock fences step selection, job creation and step publication.

    No in-memory lease is needed: after a restart, committed queued jobs resume via
    the existing worker leases; uncommitted jobs and steps roll back together.
    What finished steps measured is read from their revisions (outcomes.py); the lock is never held while a file is read.
    `workspace_ids` advances the runs of these workspaces alone (the Web service, which has no limit over all).
    """
    from .run_recipes import build_run_request

    unfinished = [workspace_analysis_runs.c.state.in_(["queued", "running"])]
    if workspace_ids is not None:
        unfinished.append(workspace_analysis_runs.c.workspace_id.in_(list(workspace_ids)))
    per_workspace, in_all = run_step_limits(settings)
    with store.read() as conn:
        under_way = conn.execute(
            select(workspace_analysis_runs.c.id, workspace_analysis_runs.c.workspace_id, workspace_analysis_runs.c.state)
            .where(*unfinished)
        ).all()
    if not under_way:
        return False
    waiting = {row.id for row in under_way}
    # A run is "queued" for one pass only: its first.
    ensure_outcomes(store, {row.workspace_id for row in under_way},
                    starting={row.workspace_id for row in under_way if row.state == "queued"})
    progressed = False
    with store.transaction() as conn:
        active = (
            conn.execute(
                select(workspace_analysis_runs)
                .where(*unfinished)
                .order_by(workspace_analysis_runs.c.created)
            )
            .mappings()
            .all()
        )
        queued: dict[str, int] = {}
        scales: dict[str, str | None] = {}
        for record in active:
            for value in record["steps"]:
                if value["state"] == "queued":
                    queued[record["workspace_id"]] = queued.get(record["workspace_id"], 0) + 1
        for record in active:
            if record["id"] not in waiting:
                continue  # Started since: the results it builds on may have no outcome yet. The next pass takes it.
            run = dict(record)
            wid = run["workspace_id"]
            steps = deepcopy(run["steps"])
            workspace = conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().first()
            if not store.workspace_is_live(workspace):
                conn.execute(
                    update(workspace_analysis_runs)
                    .where(workspace_analysis_runs.c.id == run["id"])
                    .values(state="cancelled", updated=time.time())
                )
                continue
            changed = False
            for step in steps:
                if step["state"] == "queued":
                    job = conn.execute(select(jobs).where(jobs.c.id == step["job_id"])).mappings().first()
                    outcome = None
                    if job and job["state"] == "succeeded":
                        outcome = conn.execute(
                            select(revisions.c.outcome).where(revisions.c.id == step["revision_id"])
                        ).scalar()
                        if outcome is None:
                            continue  # Finished since ensure_outcomes looked; the next pass takes it.
                    if job and job["state"] in ("succeeded", "failed", "cancelled"):
                        attempt = (
                            conn.execute(select(attempts.c.created).where(attempts.c.id == job["lease"])).first()
                            if job.get("lease") else None
                        )
                        if attempt:
                            step["started"] = attempt[0]
                        step["finished"] = time.time()
                        queued[wid] = queued.get(wid, 1) - 1
                        step["state"] = "failed" if job["state"] == "cancelled" else job["state"]
                        step["error"] = job.get("error") or (
                            "analysis_run_cancelled" if job["state"] == "cancelled" else None
                        )
                        if outcome is not None and step["field_id"] not in outcome["measured"]:
                            step["state"], step["error"] = (
                                "failed", outcome["failures"].get(step["field_id"]) or "analysis_run_field_failed"
                            )
                        changed = True
                if step["state"] != "pending":
                    continue
                preceding = [
                    value for value in steps[: steps.index(step)] if value["field_id"] == step["field_id"]
                ]
                if any(value["state"] in ("failed", "blocked") for value in preceding):
                    step.update(state="blocked", error="analysis_run_dependency_failed")
                    changed = True
                    continue
                if any(value["state"] not in ("reused", "succeeded") for value in preceding):
                    continue
                if queued.get(wid, 0) >= per_workspace or sum(queued.values()) >= in_all:
                    continue
                if assignments_at(conn, wid) != run["assignments_snapshot"]:
                    step.update(state="failed", error="channel_assignments_changed")
                    changed = True
                    continue
                parents = adopted_for(conn, wid, step["field_id"], run["selection_snapshot"])
                for earlier in preceding:
                    parents[earlier["target"]] = dict(
                        conn.execute(select(revisions).where(revisions.c.id == earlier["revision_id"]))
                        .mappings()
                        .one()
                    )
                try:
                    specification = run["spec_snapshot"]
                    source_field = (
                        conn.execute(select(fields).where(fields.c.id == step["field_id"])).mappings().one()
                    )
                    channel_ids = {value["channel_id"] for value in source_field["image_info"]["channels"]}
                    background_ids = set(specification.get("backgrounds", {}).get(step["field_id"], {}))
                    pending_background = specification["settings"]["background"] == "confirmed_roi" and (
                        not channel_ids.issubset(background_ids)
                        or not channel_ids.issubset(set(specification.get("confirmed_channel_ids", [])))
                    )
                    if step.get("purpose") == "preview" and pending_background:
                        specification = deepcopy(specification)
                        specification["settings"]["background"] = "raw"
                        specification["measurement"] = {"version": "1.1.0", "mode": "raw_intensity"}
                        specification["backgrounds"] = {}
                        specification["confirmed_channel_ids"] = []
                        step["background_pending"] = True
                    if wid not in scales:
                        scales[wid] = nuclear_scale_of(conn, wid) or settings.nuclear_scale
                    request = build_run_request(
                        specification,
                        step["target"],
                        step["field_id"],
                        parents,
                        step_assignments(run["assignments_snapshot"], step),
                        scales[wid],
                    )
                    existing = parents.get(step["target"])
                    def reusable_recipe(candidate):
                        return same_recipe(candidate["config"]["recipe"], request.recipe) or can_rebind_compartment(
                            store, candidate["config"]["recipe"], request.recipe.model_dump(mode="json"),
                            wid, [step["field_id"]],
                        )
                    # A selected-field preview can supply the same candidate to a later
                    # batch. An unchanged adopted mask (including corrections) wins.
                    if not existing or not reusable_recipe(existing):
                        previous_runs = (
                            conn.execute(
                                select(workspace_analysis_runs)
                                .where(
                                    workspace_analysis_runs.c.workspace_id == wid,
                                    workspace_analysis_runs.c.state.in_(["succeeded", "failed", "cancelled"]),
                                    workspace_analysis_runs.c.id != run["id"],
                                )
                                .order_by(workspace_analysis_runs.c.created.desc())
                            )
                            .mappings()
                            .all()
                        )
                        # A step of an earlier run is reused when its own request is the same: the recipe (with its
                        # parent revisions), the measurement policy, the backgrounds and the channel assignments are
                        # compared below, and the selection the runs were made from must agree. When only the channel
                        # assignments changed since (IN-05), the outlines are the same: the step then keeps the mask and
                        # measures it again under the saved ones. A changed pixel size measures nothing again: the areas in
                        # µm² are read with the field's current size (genellect/cytellect#337). A step that finished
                        # in a run that later failed or was cancelled is a finished result too. Other
                        # items of the specification (for example the nucleolar settings an AI answer changed) do not
                        # enter this step's request, so its result would be the same (#326, plan §13.14). Adopting a
                        # run still requires the whole specification to agree (accept_run, analysis_spec_changed).
                        for previous in previous_runs:
                            if previous["selection_snapshot"] != run["selection_snapshot"]:
                                continue
                            pin = next(
                                (
                                    value
                                    for value in previous["steps"]
                                    if value["field_id"] == step["field_id"]
                                    and value["target"] == step["target"]
                                    and value["state"] in ("succeeded", "reused")
                                    and (
                                        not value.get("background_pending") or step.get("background_pending")
                                    )
                                ),
                                None,
                            )
                            candidate = (
                                conn.execute(select(revisions).where(revisions.c.id == pin["revision_id"]))
                                .mappings()
                                .first()
                                if pin
                                else None
                            )
                            if (
                                candidate
                                and candidate["state"] == "succeeded"
                                and same_recipe(candidate["config"]["recipe"], request.recipe)
                            ):
                                existing = dict(candidate)
                                break
                    if (
                        existing
                        and reusable_recipe(existing)
                    ):
                        old_policy = existing["config"].get("measurement")
                        requested_policy = (
                            request.measurement.model_dump(mode="json") if request.measurement else None
                        )
                        if (
                            same_recipe(existing["config"]["recipe"], request.recipe)
                            and old_policy == requested_policy
                            and existing["config"].get("backgrounds", {})
                            == request.model_dump(mode="json")["backgrounds"]
                            and effective_assignments(
                                existing["config"].get("channel_assignments", {"version": 0, "assignments": []}),
                                step["field_id"],
                            )["assignments"]
                            == effective_assignments(run["assignments_snapshot"], step["field_id"])["assignments"]
                        ):
                            step.update(
                                state="reused",
                                revision_id=existing["id"],
                                recipe=existing["config"]["recipe"],
                                error=None,
                            )
                            changed = True
                            continue
                        request = type(request).model_validate(
                            {
                                **request.model_dump(mode="json"),
                                "reuse_revision": existing["id"],
                                "exclusions": existing["config"].get("exclusions", []),
                            }
                        )
                    fields_in_order = list(dict.fromkeys(value["field_id"] for value in steps))
                    position = {"run": run["id"], "created": run["created"],
                                "field": fields_in_order.index(step["field_id"]), "step": len(preceding)}
                    submitted = enqueue_region(store, settings, wid, request, conn=conn, activate=False,
                                               run_step=position, proposed_nuclear=step.get("nuclear_channel"))
                    step.update(
                        state="queued", **submitted, recipe=request.recipe.model_dump(mode="json"), error=None
                    )
                    queued[wid] = queued.get(wid, 0) + 1
                    changed = True
                except HTTPException as error:
                    step.update(state="failed", error=str(error.detail))
                    changed = True
                except ValueError as error:
                    allowed = {"analysis_run_nuclear_parent_required", "analysis_run_nucleolar_marker_required",
                               "analysis_run_nucleolar_marker_unknown", "analysis_run_nucleolar_parent_required",
                               "analysis_run_background_confirmation_required"}
                    allowed.update({"analysis_run_cell_channel_required", "analysis_run_cell_channel_unknown"})
                    code = str(error)
                    step.update(state="failed", error=code if code in allowed else "analysis_run_settings_invalid")
                    changed = True
            terminal = all(step["state"] in DONE for step in steps)
            state = (
                ("failed" if any(step["state"] in ("failed", "blocked") for step in steps) else "succeeded")
                if terminal
                else "running"
            )
            if changed or state != run["state"]:
                conn.execute(
                    update(workspace_analysis_runs)
                    .where(workspace_analysis_runs.c.id == run["id"])
                    .values(steps=steps, state=state, updated=time.time())
                )
                progressed = True
    return progressed


def register_workspace_run_routes(api, store, owner, workspace, touch):
    Owner = Annotated[str, Depends(owner)]

    def owned_run(wid, run_id, who):
        workspace(wid, who)
        row = store.one(workspace_analysis_runs, id=run_id, workspace_id=wid)
        if not row:
            raise HTTPException(404, "analysis_run_not_found")
        return row

    @api.get("/v1/workspaces/{wid}/runs")
    def list_runs(wid: str, who: Owner):
        workspace(wid, who)
        with store.read() as conn:
            current = analysis_spec_at(conn, wid)
            assignments = assignments_at(conn, wid)
            # `spec_current`: the run answers the saved specification (same version, or same content apart from
            # the declaration) and the stains as they are now, so its candidates can be recovered and adopted after
            # a reload; accept_run refuses the others.
            return [
                {**run_view(row, conn), "spec_current": assignments == row["assignments_snapshot"]
                 and (row["spec_version"] == current["version"] or same_detection_spec(current["spec"], row["spec_snapshot"]))}
                for row in store.rows(workspace_analysis_runs, workspace_id=wid)
            ]

    @api.get("/v1/workspaces/{wid}/runs/{run_id}")
    def get_run(wid: str, run_id: str, who: Owner):
        row = owned_run(wid, run_id, who)
        with store.read() as conn:
            return run_view(row, conn)

    @api.post("/v1/workspaces/{wid}/runs", status_code=202)
    def start_run(wid: str, body: WorkspaceRunRequest, who: Owner):
        workspace(wid, who)
        with store.transaction() as conn:
            previous = (
                conn.execute(
                    select(workspace_analysis_runs).where(
                        workspace_analysis_runs.c.workspace_id == wid,
                        workspace_analysis_runs.c.request_id == body.request_id,
                    )
                )
                .mappings()
                .first()
            )
            fingerprint = request_fingerprint(body)
            if previous:
                if previous["request_fingerprint"] != fingerprint:
                    raise HTTPException(409, "analysis_run_request_id_conflict")
                return run_view(previous)
            spec = analysis_spec_at(conn, wid)
            if spec["version"] != body.spec_version or not spec["spec"]:
                raise HTTPException(409, "analysis_spec_changed")
            if spec["spec"]["target"] != body.target:
                raise HTTPException(409, "analysis_run_target_mismatch")
            assignments = assignments_at(conn, wid)
            if assignments["version"] != spec["spec"]["channel_assignment_version"]:
                raise HTTPException(409, "channel_assignments_changed")
            selection = selection_at(conn, wid)
            if not conn.execute(
                select(workspace_selections.c.workspace_id).where(workspace_selections.c.workspace_id == wid)
            ).first():
                conn.execute(workspace_selections.insert().values(workspace_id=wid, **selection))
            registered = set(conn.execute(select(fields.c.id).where(fields.c.workspace_id == wid)).scalars())
            if set(body.field_ids) - registered:
                raise HTTPException(422, "analysis_run_unknown_field")
            for fid, channel in body.nuclear_channels.items():
                info = conn.execute(select(fields.c.image_info).where(fields.c.id == fid)).scalar_one()
                assigned = {entry["channel_id"]: entry["role"] for entry in effective_assignments(assignments, fid)["assignments"]}
                if channel not in {value["channel_id"] for value in info["channels"]} or assigned.get(channel) == "unused":
                    raise HTTPException(422, "analysis_run_nuclear_proposal_invalid")
            proposed = {fid: channel for fid, channel in body.nuclear_channels.items()
                        if not any(entry["role"] == "nuclear" for entry in effective_assignments(assignments, fid)["assignments"])}
            entries = {value.get("field_id"): value for value in selection["entries"]}
            if any(fid not in entries or entries[fid].get("exclusion_reason") for fid in body.field_ids):
                raise HTTPException(409, "analysis_run_unselected_field")
            cell = spec["spec"]["settings"].get("cellDefinition", {})
            if body.target == "cell" and cell.get("source") == "cellpose":
                if not cell.get("channel"):
                    raise HTTPException(422, "analysis_run_cell_channel_required")
                if any(cell["channel"] not in {a["channel_id"] for a in effective_assignments(assignments, fid)["assignments"] if a["role"] != "unused"}
                       for fid in body.field_ids):
                    raise HTTPException(422, "analysis_run_cell_channel_unknown")
            if body.target in ("nucleoli", "nucleoplasm"):
                definition = spec["spec"]["settings"]["nucleolarDefinition"]
                if definition["source"] != "dapi_poor" and not definition["marker"]:
                    raise HTTPException(422, "analysis_run_nucleolar_marker_required")
                for fid in body.field_ids:
                    mapped = effective_assignments(assignments, fid)["assignments"]
                    nuclear = [a["channel_id"] for a in mapped if a["role"] == "nuclear"]
                    if len(nuclear) != 1:
                        raise HTTPException(422, "analysis_run_nuclear_parent_required")
                    if definition["source"] != "dapi_poor" and definition["marker"] not in {a["channel_id"] for a in mapped if a["role"] == "measure"}:
                        raise HTTPException(422, "analysis_run_nucleolar_marker_unknown")
                    if definition["source"] == "ncl" and ((spec["spec"].get("processing") or {}).get("nucleoli") or {}).get("detector", {}).get("engine") != "fiji-nucleolar-compartments":
                        from .run_recipes import build_run_request
                        parents = adopted_for(conn, wid, fid, selection)
                        parent = parents.get("nuclei")
                        if not parent:
                            raise HTTPException(422, "analysis_run_nuclear_parent_required")
                        requested = build_run_request(spec["spec"], "nuclei", fid, parents, effective_assignments(assignments, fid))
                        if not same_recipe(parent["config"]["recipe"], requested.recipe):
                            raise HTTPException(422, "analysis_run_nuclear_parent_required")
            order = (
                ["cell"]
                if body.target == "cell"
                else ["nuclei", "nucleoli", "nucleoplasm"][
                    : ["nuclei", "nucleoli", "nucleoplasm"].index(body.target) + 1
                ]
            )
            steps = [
                {
                    "field_id": fid,
                    "target": target,
                    "purpose": body.purpose,
                    "background_pending": False,
                    "state": "pending",
                    "revision_id": None,
                    "job_id": None,
                    "recipe": None,
                    "error": None,
                    **({"nuclear_channel": proposed[fid]} if fid in proposed else {}),
                }
                for fid in body.field_ids
                for target in order
            ]
            now = time.time()
            row = dict(
                id=uid(),
                workspace_id=wid,
                request_id=body.request_id,
                request_fingerprint=fingerprint,
                spec_version=body.spec_version,
                spec_snapshot=spec["spec"],
                selection_snapshot=selection,
                assignments_snapshot=assignments,
                target=body.target,
                state="queued",
                steps=steps,
                created=now,
                updated=now,
            )
            conn.execute(workspace_analysis_runs.insert().values(**row))
            touch(conn, wid)
            return run_view(row)

    @api.post("/v1/workspaces/{wid}/runs/{run_id}/accept")
    def accept_run(wid: str, run_id: str, who: Owner):
        owned_run(wid, run_id, who)
        with store.transaction() as conn:
            run = (
                conn.execute(select(workspace_analysis_runs).where(workspace_analysis_runs.c.id == run_id))
                .mappings()
                .one()
            )
            if run["state"] == "adopted":
                return run_view(run)
            if any(step.get("background_pending") for step in run["steps"]):
                raise HTTPException(409, "analysis_run_background_required")
            if run["state"] != "succeeded":
                raise HTTPException(409, "analysis_run_not_complete")
            if any(step.get("nuclear_channel") for step in run["steps"]):
                raise HTTPException(409, "analysis_run_nuclear_stain_unconfirmed")
            current_spec = analysis_spec_at(conn, wid)
            if current_spec["version"] != run["spec_version"] and not same_detection_spec(
                current_spec["spec"], run["spec_snapshot"]
            ):
                raise HTTPException(409, "analysis_spec_changed")
            if assignments_at(conn, wid) != run["assignments_snapshot"]:
                raise HTTPException(409, "channel_assignments_changed")
            current = selection_at(conn, wid)
            if current != run["selection_snapshot"]:
                raise HTTPException(409, "workspace_selection_changed")
            entries = deepcopy(current["entries"])
            for step in run["steps"]:
                entry = next(value for value in entries if value.get("field_id") == step["field_id"])
                before = deepcopy(entry)
                entry["revision_id"] = step["revision_id"]
                update_target_adoption(conn, wid, entry, before)
            values = {"version": current["version"] + 1, "entries": entries}
            conn.execute(
                update(workspace_selections)
                .where(workspace_selections.c.workspace_id == wid)
                .values(**values)
            )
            conn.execute(
                update(workspace_analysis_runs)
                .where(workspace_analysis_runs.c.id == run_id)
                .values(state="adopted", updated=time.time())
            )
            touch(conn, wid)
            return run_view({**dict(run), "state": "adopted"})

    @api.post("/v1/workspaces/{wid}/runs/{run_id}/cancel")
    def cancel_run(wid: str, run_id: str, who: Owner):
        owned_run(wid, run_id, who)
        with store.transaction() as conn:
            run = (
                conn.execute(select(workspace_analysis_runs).where(workspace_analysis_runs.c.id == run_id))
                .mappings()
                .one()
            )
            if run["state"] in ("queued", "running"):
                for step in run["steps"]:
                    if step.get("job_id"):
                        cancelled = conn.execute(
                            update(jobs)
                            .where(jobs.c.id == step["job_id"], jobs.c.state.in_(["queued", "running"]))
                            .values(state="cancelled")
                        )
                        if cancelled.rowcount:
                            conn.execute(
                                update(revisions)
                                .where(revisions.c.id == step["revision_id"])
                                .values(state="cancelled")
                            )
                conn.execute(
                    update(workspace_analysis_runs)
                    .where(workspace_analysis_runs.c.id == run_id)
                    .values(state="cancelled", updated=time.time())
                )
                return run_view({**dict(run), "state": "cancelled"})
            return run_view(run)
