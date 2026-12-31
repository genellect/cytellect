"""Durable workspace runs: queue dependencies on the worker and adopt only explicitly."""

import hashlib
import json
import math
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator
from functools import cache
from itertools import islice
from typing import Annotated, Any, Literal

from cytellect_analysis.regions import Id, RegionModel
from fastapi import Depends, HTTPException
from pydantic import Field, model_validator
from sqlalchemy import select, update

from .analysis_spec import analysis_spec_at
from .channel_assignments import assignments_at, effective_assignments, entries_of, with_nuclear
from .db import (
    attempts,
    fields,
    jobs,
    revisions,
    rows_by_id,
    uid,
    workspace_analysis_runs,
    workspace_selections,
    workspaces,
)
from .field_results import field_results
from .mask_dependencies import can_rebind_compartment
from .outcomes import ensure_outcomes
from .region_enqueue import RunContext, enqueue_region, nuclear_scale_of, raw_version_of
from .request_body import Checked
from .workspace_selection import (
    adopted_revisions,
    family_outlines,
    outlines_of,
    revision_target,
    selection_at,
    update_target_adoption,
)

Target = Literal["nuclei", "nucleoli", "nucleoplasm", "cell"]
DONE = {"succeeded", "reused", "failed", "blocked"}
# Each is made from those before it; cells stand alone.
CHAIN = ["nuclei", "nucleoli", "nucleoplasm"]
# Queued run steps are bounded per workspace and in all (#317 A1): run steps skip the 10-job cap of direct requests, so
# that a run is ordered by field rather than by stage, and these bounds keep one user from filling the worker's queue.
# A step over a bound stays pending and is queued once an earlier step finishes. The per-workspace bound is above the
# largest number of parallel slots (4), so it does not slow a run.
RUN_STEPS_PER_WORKSPACE = 8
RUN_STEPS_IN_ALL = 32
# The most steps one pass decides, so that a run whose results are all there already does not hold the write lock of the
# whole service for its thousand fields. Whoever made the pass makes the next one at once.
RUN_STEPS_PER_PASS = 100
# The finished runs of which the worker keeps what a later one asks (`_earlier_run`), with the time of their last change, which
# only taking a part of one into use is: a run of a thousand fields looks for earlier results after each of them. A run of a thousand
# fields takes about 0.6 MB here.
EARLIER_RUNS_KEPT = 50
# `updated`, a hash of what each field had in use, the finished steps by field and region, and the rows that had something in use.
EarlierRun = tuple[float, dict[str, bytes], dict[tuple[str, str], dict], dict[str, dict[str, Any]]]
_earlier_runs: dict[str, EarlierRun] = {}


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
    field_ids: list[Id] = Field(min_length=1)
    # The nuclear stain proposed from the recorded stain name for fields whose stain is not confirmed yet (IN-05): a
    # preview detects on it, and its candidates cannot be adopted until the researcher confirms the stain (U02, L02).
    nuclear_channels: dict[Id, Id] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.field_ids)) != len(self.field_ids):
            raise ValueError("analysis_run_duplicate_field")
        if self.nuclear_channels and (self.purpose != "preview" or self.target != "nuclei"
                                      or set(self.nuclear_channels) - set(self.field_ids)):
            raise ValueError("analysis_run_nuclear_proposal_invalid")
        return self


class RunAcceptance(RegionModel):
    """`field_ids`: the images whose results are used; without them, all of the run that are not left out. `target`: the region that is used, with those it is
    made from; without it, all that the run found."""
    field_ids: list[Id] | None = Field(default=None, min_length=1)
    target: Target | None = None


def run_view(row, conn=None, since=None):
    """The run as the API returns it. With a connection, a queued step whose job a worker has claimed reads
    `running`, with the time its attempt started (#317 A3): the stored steps change only when the worker
    advances the run, which it cannot do while it executes the step. `since`: only the steps that changed after that
    `sequence`, and the ones a worker has or is about to have."""
    view = {
        key: row[key]
        for key in ("id", "workspace_id", "spec_version", "target", "state", "steps", "created", "updated")
    }
    # The fields that kept newer outlines when the run was adopted.
    if kept := {step["field_id"] for step in row["steps"] if step.get("kept")}:
        view["kept"] = sorted(kept)
    # `change`: the number of the pass that changed the step last. The caller asks by the run's `sequence`.
    view["sequence"] = max((step.get("change", 0) for step in view["steps"]), default=0)
    # Where images were replaced since, the run has other steps than the caller knows: it gets all of them, and no number, as at
    # its first reading.
    if since is not None and any(step.get("renewed", 0) > since for step in view["steps"]):
        del view["sequence"]
        since = None
    view["steps"] = [{key: value for key, value in step.items() if key not in ("change", "renewed", "kept")} for step in view["steps"]
                     if since is None or step.get("change", 0) > since or step["state"] == "queued"]
    queued = {step["job_id"]: step for step in view["steps"] if step["state"] == "queued" and step.get("job_id")}
    if conn is None or not queued:
        return view
    found = conn.execute(
        select(jobs.c.id, jobs.c.state, jobs.c.waiting, attempts.c.created)
        .outerjoin(attempts, attempts.c.id == jobs.c.lease)
        .where(jobs.c.id.in_(list(queued)))
    ).all()
    for job_id, state, waiting, started in found:
        if state == "running" and started is not None:
            queued[job_id].update(state="running", started=started)
        elif state == "queued" and waiting is not None:  # In the Web service: why it waits for more than its turn (cloud/job_queue.py).
            queued[job_id]["waiting"] = waiting
    return view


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
    nothing else keeps them too. Neither does the version of the stains: those of a run's own fields are compared
    themselves (`same_for_fields`). Which version measures raw values follows from what the analysis holds
    (region_enqueue.raw_version_of), so of the measurement only its kind counts. The region is what a run was asked for: each
    of its steps says which one it found, and working on another one changes nothing for them."""
    if not current or not snapshot:
        return False
    apart = {*READING_ONLY, "channel_assignment_version", "target"}

    def content(spec):
        return {k: v for k, v in spec.items() if k not in apart} | {"measurement": (spec.get("measurement") or {}).get("mode")}
    return content(current) == content(snapshot)


def rows_by_field(selection) -> dict[str, dict]:
    """The rows of the selection that have a field."""
    return {entry["field_id"]: entry for entry in reversed(selection["entries"]) if entry.get("field_id")}


def adoption(entry) -> bytes:
    """What a row of the selection says of its field's results, to be compared with another row. Whether the image is left out is not
    asked, as in `changed_fields`."""
    return hashlib.sha256(json.dumps(sorted(outlines_of(entry))).encode()).digest()


def newer_outlines(conn, run, selection, field_ids) -> dict[str, set[str]]:
    """Of these fields, those whose outlines of the run's family (`family_outlines`) are others than when the run was started, with the
    present ones. Cells that were drawn meanwhile change nothing for a run of nuclei."""
    now, before = rows_by_field(selection), rows_by_field(run["selection_snapshot"])
    rows = {fid: (now.get(fid, {}), before.get(fid, {})) for fid in field_ids}
    other = {fid: pair for fid, pair in rows.items() if outlines_of(pair[0]) != outlines_of(pair[1])}
    known = adopted_revisions(conn, [row for pair in other.values() for row in pair])
    return {fid: present for fid, (row, earlier) in other.items()
            if (present := family_outlines(known, row, run["target"])) != family_outlines(known, earlier, run["target"])}


def changed_fields(conn, run, selection, assignments, own) -> dict[str, str]:
    """Those of these fields that are not as they were when the run was started, each with the code of what changed. Only their own stains
    and adopted results count, not the versions of the two records: an analysis grows over several days, and what is saved for an image
    that is added changes nothing for the others. Nor does it count whether an image was left out: the outlines of one image do not depend
    on the others, and are its own when it is taken back. (A comparison is made of all its images: `same_sources`.) This is the one
    rule for what a run can still be used for, whether it is adopted or shown. `selection` None: the stains alone; with one, the results
    are read with `conn`."""
    changed: dict[str, str] = {}
    if selection is not None and selection != run["selection_snapshot"]:
        there = rows_by_field(selection)
        changed = dict.fromkeys((*newer_outlines(conn, run, selection, own), *(fid for fid in own if fid not in there)), "workspace_selection_changed")
    if assignments != run["assignments_snapshot"]:
        now, before = entries_of(assignments), entries_of(run["assignments_snapshot"])
        changed |= {fid: "channel_assignments_changed" for fid in own if now(fid) != before(fid)}
    return changed


def same_for_fields(run, selection, assignments, field_ids=None, conn=None) -> str | None:
    """None where nothing of these fields (all of the run's) changed (`changed_fields`), else the code of what did: of the stains first."""
    own = {step["field_id"] for step in run["steps"]} if field_ids is None else field_ids
    return min(changed_fields(conn, run, selection, assignments, own).values(), default=None)  # by the alphabet the stains


def request_fingerprint(body):
    # A request without proposed stains keeps the fingerprint it had before they existed.
    value = body.model_dump()
    if not value["nuclear_channels"]:
        del value["nuclear_channels"]
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def step_assignments(snapshot, step):
    """The assignments a step is built from: the saved ones, with the proposed nuclear stain where none is confirmed."""
    return with_nuclear(effective_assignments(snapshot, step["field_id"]), step.get("nuclear_channel"))


def adopted_rows(conn, entries: Iterable[dict[str, Any]]) -> dict[str, dict]:
    """The results these rows of the selection name, by id."""
    return rows_by_id(conn, revisions, [rid for entry in entries
                                        for rid in (entry.get("revision_id"), *entry.get("target_revisions", {}).values()) if rid])


def adopted_for(conn, wid, fid, selection):
    entry: dict[str, Any] = next((value for value in selection["entries"] if value.get("field_id") == fid), {})
    return adopted_of(adopted_rows(conn, [entry]), wid, fid, entry)


def adopted_of(known, wid, fid, entry: dict[str, Any]):
    """The usable adopted results a field's row of the selection names, by region. `known`: `adopted_rows` of it."""
    targets = dict(entry.get("target_revisions", {}))
    active = entry.get("revision_id")
    current = known.get(active) if active else None
    if current and revision_target(current):
        targets.setdefault(revision_target(current), current["id"])
    return {target: known[rid] for target, rid in targets.items()
            if rid in known and known[rid]["workspace_id"] == wid and known[rid]["state"] == "succeeded"
            and known[rid]["config"].get("field_ids") == [fid]}


def same_recipe(a, b):
    # Defaults are normalized by the same scientific request model before comparing.
    from cytellect_analysis.compartment_review import found_alike
    from cytellect_analysis.region_contracts import RegionAnalysisRequest
    from cytellect_analysis.region_policy import RawIntensityPolicy

    try:
        previous = RegionAnalysisRequest(
            recipe=a,
            field_ids=["comparison"],
            backgrounds={},
            measurement=RawIntensityPolicy(version="1.1.0", mode="raw_intensity"),
        )
        return found_alike(previous.recipe.model_dump(mode="json"), b.model_dump(mode="json"))
    except ValueError:
        return False


def advance_workspace_runs(store, settings, workspace_ids=None):
    """One SQLite write lock fences step selection, job creation and step publication.

    No in-memory lease is needed: after a restart, committed queued jobs resume via
    the existing worker leases; uncommitted jobs and steps roll back together.
    What finished steps measured is read from their revisions (outcomes.py); the lock is never held while a file is read.
    `workspace_ids` advances the runs of these workspaces alone (the Web service, which has no limit over all).
    """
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
        for record in active:
            count = sum(1 for value in record["steps"] if value["state"] == "queued")
            queued[record["workspace_id"]] = queued.get(record["workspace_id"], 0) + count
        for record in active:
            # One started since `under_way` was read: the results it builds on may have no outcome yet. The next pass
            # takes it.
            if record["id"] in waiting:
                progressed = _advance_run(store, settings, conn, dict(record), queued, per_workspace, in_all) or progressed
    return progressed


def _advance_run(store, settings, conn, run, queued, per_workspace, in_all) -> bool:
    """Takes what the run's jobs finished, then queues the next steps within the bounds. `queued`: the queued steps of all
    active runs by workspace, kept up to date here. The bounds are those of `run_step_limits`."""
    wid = run["workspace_id"]
    workspace = conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().first()
    if not store.workspace_is_live(workspace):
        conn.execute(
            update(workspace_analysis_runs)
            .where(workspace_analysis_runs.c.id == run["id"])
            .values(state="cancelled", updated=time.time())
        )
        return False
    steps = [dict(step) for step in run["steps"]]
    of_field: dict[str, list[dict]] = {}
    for step in steps:
        of_field.setdefault(step["field_id"], []).append(step)
    change, changed = 1 + max((step.get("change", 0) for step in steps), default=0), False

    def record(step, **values):
        nonlocal changed
        step.update(values, change=change)
        changed = True

    _take_finished(conn, [step for step in steps if step["state"] == "queued"], record,
                   lambda: queued.update({wid: queued[wid] - 1}))
    pending = [step for step in steps if step["state"] == "pending"]
    if pending:
        position = {fid: index for index, fid in enumerate(of_field)}
        adopted = rows_by_field(run["selection_snapshot"])
        earlier = cache(lambda: _earlier_steps(conn, run))
        used = cache(lambda: _last_used(conn, run, list(dict.fromkeys(step["field_id"] for step in pending))[:RUN_STEPS_PER_PASS]))
        # The steps that take over a result which is not in use: its corrections come with it, and nobody saw them a moment ago.
        brought: list[tuple[dict, dict]] = []
        scale = cache(lambda: nuclear_scale_of(conn, wid) or settings.nuclear_scale)
        raw_version = cache(lambda: raw_version_of(conn, wid))
        # Settings a step's request does not read are left out: the design and the statistics name every field.
        settings_read = {key: value for key, value in run["spec_snapshot"].items() if key not in READING_ONLY}
        backgrounds = settings_read.pop("backgrounds", None) or {}
        context = RunContext(workspace=dict(workspace), assignments=assignments_at(conn, wid), fields={})
        decided = 0
        for at, step in enumerate(pending):
            fid, own = step["field_id"], of_field[step["field_id"]]
            preceding = own[: next(index for index, value in enumerate(own) if value is step)]
            if any(value["state"] in ("failed", "blocked") for value in preceding):
                record(step, state="blocked", error="analysis_run_dependency_failed")
                continue
            if any(value["state"] not in ("reused", "succeeded") for value in preceding):
                continue
            if (queued.get(wid, 0) >= per_workspace or sum(queued.values()) >= in_all
                    or decided >= RUN_STEPS_PER_PASS):
                continue
            decided += 1
            if stains := same_for_fields(run, None, context.assignments, [fid]):
                record(step, state="failed", error=stains)
                continue
            if fid not in context.fields:
                # With the images of the steps after it: as many as can still be queued.
                following = dict.fromkeys(value["field_id"] for value in pending[at:])
                context.fields.update(rows_by_id(conn, fields, islice(following, per_workspace)))
            if fid not in context.fields:  # taken out by the researcher, or read in another way since (replacement.py)
                record(step, state="failed", error="analysis_run_image_gone")
                continue
            specification = {**settings_read, "backgrounds": {fid: backgrounds[fid]} if fid in backgrounds else {}}
            _start_step(store, settings, conn, run, step, preceding, adopted.get(fid, {}), earlier, used, scale, raw_version, specification, context,
                        position[fid], record, lambda: queued.update({wid: queued.get(wid, 0) + 1}), lambda *found: brought.append(found))
        corrections = corrections_in(conn, {result["id"]: result for _, result in brought})
        for step, result in brought:
            if corrections[result["id"]]:
                step["corrections"] = corrections[result["id"]]
    terminal = all(step["state"] in DONE for step in steps)
    state = (
        ("failed" if any(step["state"] in ("failed", "blocked") for step in steps) else "succeeded")
        if terminal
        else "running"
    )
    if not changed and state == run["state"]:
        return False
    conn.execute(
        update(workspace_analysis_runs)
        .where(workspace_analysis_runs.c.id == run["id"])
        .values(steps=steps, state=state, updated=time.time())
    )
    return True


def _take_finished(conn, waiting, record, left_queue) -> None:
    """Publishes the end of the queued steps whose jobs ended."""
    if not waiting:
        return
    found = rows_by_id(conn, jobs, [step["job_id"] for step in waiting], jobs.c.state, jobs.c.lease, jobs.c.error)
    ended = [(step, found[step["job_id"]]) for step in waiting
             if step["job_id"] in found and found[step["job_id"]]["state"] in ("succeeded", "failed", "cancelled")]
    outcomes = rows_by_id(conn, revisions, [step["revision_id"] for step, job in ended if job["state"] == "succeeded"],
                          revisions.c.outcome)
    started = rows_by_id(conn, attempts, [job["lease"] for _, job in ended if job["lease"]], attempts.c.created)
    for step, job in ended:
        outcome = outcomes[step["revision_id"]]["outcome"] if job["state"] == "succeeded" else None
        if job["state"] == "succeeded" and outcome is None:
            continue  # Finished since ensure_outcomes looked; the next pass takes it.
        left_queue()
        state = "failed" if job["state"] == "cancelled" else job["state"]
        error = job["error"] or ("analysis_run_cancelled" if job["state"] == "cancelled" else None)
        if outcome is not None and step["field_id"] not in outcome["measured"]:
            state, error = "failed", outcome["failures"].get(step["field_id"]) or "analysis_run_field_failed"
        attempt = started.get(job["lease"])
        record(step, state=state, error=error, finished=time.time(), **({"started": attempt["created"]} if attempt else {}))


def _earlier_run(conn, rid, updated: float, near: frozenset[str]) -> EarlierRun:
    """What a later run asks of an earlier one: what it found adopted of each field (`adoption`, as a hash, and the row), and its
    finished steps by field and region. The runs of `near`, the newest, are kept for the next pass."""
    kept = _earlier_runs.get(rid)
    if kept is None or kept[0] != updated:
        runs = workspace_analysis_runs.c
        recipes: dict[str, dict] = {}  # The fields of a run mostly share one.
        snapshot, steps = conn.execute(select(runs.selection_snapshot, runs.steps).where(runs.id == rid)).one()
        rows = rows_by_field(snapshot)
        kept = (updated, {fid: adoption(row) for fid, row in rows.items()},
                {(step["field_id"], step["target"]): {
                    "revision_id": step["revision_id"], "background_pending": bool(step.get("background_pending")),
                    "recipe": recipes.setdefault(json.dumps(step.get("recipe"), sort_keys=True), step.get("recipe"))}
                 for step in steps if step["state"] in ("succeeded", "reused")},
                {fid: {"revision_id": row.get("revision_id"), "target_revisions": row.get("target_revisions") or {}}
                 for fid, row in rows.items() if outlines_of(row)})
        if rid in near:
            for other in [key for key in list(_earlier_runs) if key not in near]:
                if len(_earlier_runs) < EARLIER_RUNS_KEPT:
                    break
                _earlier_runs.pop(other, None)
            _earlier_runs[rid] = kept
    return kept


def _earlier_steps(conn, run) -> Callable[[str, str], Iterator[dict]]:
    """The finished steps of earlier runs, asked for by field and region, newest first: a preview of some fields can supply
    the same candidates to a later batch. A run counts for a field whose adopted results it found as this one
    does. Whether a step fits is decided by the caller (`_start_step`), which asks for the next one only where it does not.
    The runs are read as far back as is asked, each once for all fields, because each holds the whole selection; of what was
    read, only the steps that count stay."""
    runs, own = workspace_analysis_runs.c, rows_by_field(run["selection_snapshot"])
    earlier = conn.execute(select(runs.id, runs.updated).where(
        runs.workspace_id == run["workspace_id"], runs.state.in_(["succeeded", "failed", "cancelled"]), runs.id != run["id"],
    ).order_by(runs.created.desc(), runs.id)).all()

    unread, near = iter(earlier), frozenset(row.id for row in earlier[:EARLIER_RUNS_KEPT])
    adopted: dict[str, bytes] = {}
    steps: defaultdict[tuple[str, str], list[dict]] = defaultdict(list)
    # The fields that every run read so far names. A run names every field there is: one without a field was made before that
    # field was added, as were those before it.
    everywhere: set[str] | None = None

    def finished(fid, target):
        nonlocal everywhere
        place = 0
        while True:
            # Looked up again after each step: another search may have read on while this one waited.
            while place < len(steps[fid, target]):
                place += 1
                yield steps[fid, target][place - 1]
            row = next(unread, None) if everywhere is None or fid in everywhere else None
            if row is None:
                return
            _, found, made, _ = _earlier_run(conn, row.id, row.updated, near)
            everywhere = set(found) if everywhere is None else everywhere & found.keys()
            for (other, of), step in made.items():
                if other in everywhere:
                    if other not in adopted:
                        adopted[other] = adoption(own.get(other, {}))
                    if found[other] == adopted[other]:
                        steps[other, of].append(step)
    return finished


def _last_used(conn, run, wanted: Collection[str]) -> Callable[[str, str], Iterator[dict]]:
    """The results that a field had in use for a region before this run, asked for by both, the last one first. Each run says what was
    in use when it began, and what replaces something in use was found by a run that began with it: what was in use last under
    other stains or settings is known, and a correction that was undone is not among it. `wanted`: the fields that will be asked for;
    their results are read together."""
    runs, wid = workspace_analysis_runs.c, run["workspace_id"]
    before = conn.execute(select(runs.id, runs.updated).where(
        runs.workspace_id == wid, runs.id != run["id"], runs.created <= run["created"]).order_by(runs.created.desc(), runs.id)).all()
    unread, near = iter(before), frozenset(row.id for row in before[:EARLIER_RUNS_KEPT])
    known: dict[str, dict] = {}
    read: set[str] = set()  # also those that are not there any more
    # Of each field the rows that it had, the last one first: the runs are read as far back as is asked, each once for all fields.
    rows: dict[str, list[dict]] = {}
    fields_then: set[str] | None = None  # Of the run that was read last; one that it does not name was added later.

    def used(fid, target):
        nonlocal fields_then
        said, place = set(), 0
        while True:
            while place < len(rows.get(fid, ())):
                entry = rows[fid][place]
                place += 1
                if outlines_of(entry) - read:
                    new = {rid for of in (fid, *wanted) for row in rows.get(of, ()) for rid in outlines_of(row)} - read
                    known.update(rows_by_id(conn, revisions, new))
                    read.update(new)
                found = adopted_of(known, wid, fid, entry).get(target)
                if found and found["id"] not in said:
                    said.add(found["id"])
                    yield found
            row = next(unread, None) if fields_then is None or fid in fields_then else None
            if row is None:
                return
            _, found_then, _, in_use = _earlier_run(conn, row.id, row.updated, near)
            fields_then = set(found_then)
            for other, entry in in_use.items():
                own = rows.setdefault(other, [])
                if not own or outlines_of(own[-1]) != outlines_of(entry):
                    own.append(entry)
    return used


def corrections_in(conn, results: dict[str, dict]) -> Counter[str]:
    """How many outlines of these results (by id) were changed by hand since they were found: each region that was added, deleted, drawn
    again, split or merged, as the column of the statistics counts them (mask_corrections.py). Leaving a region out changes no outline.
    Every correction is a result made from the one before it: those of all are read together, one step back at a time."""
    count: Counter[str] = Counter()
    configs, reached = {rid: result["config"] for rid, result in results.items()}, {rid: rid for rid in results}
    while reached:
        back = {}
        for rid, at in reached.items():
            if edit := configs[at].get("region_edit"):
                count[rid] += len(edit["ids"]) if edit["operation"] in ("delete", "merge") else 1
            if before := configs[at].get("reuse_revision"):
                back[rid] = before
        configs = {rid: row["config"] for rid, row in rows_by_id(conn, revisions, back.values(), revisions.c.config).items()} if back else {}
        reached = {rid: before for rid, before in back.items() if before in configs}
    return count


def _start_step(store, settings, conn, run, step, preceding, entry, earlier, used, scale, raw_version, specification, context, position,
                record, entered_queue, brought_back) -> None:
    """Takes over a result that answers the step's request, or queues its analysis."""
    from .run_recipes import build_run_request

    wid, fid = run["workspace_id"], step["field_id"]
    parents = adopted_of(adopted_rows(conn, [entry]), wid, fid, entry)
    made = rows_by_id(conn, revisions, [value["revision_id"] for value in preceding])
    for value in preceding:
        parents[value["target"]] = made[value["revision_id"]]
    try:
        channel_ids = {value["channel_id"] for value in context.fields[fid]["image_info"]["channels"]}
        background_ids = set(specification["backgrounds"].get(fid, {}))
        pending_background = specification["settings"]["background"] == "confirmed_roi" and (
            not channel_ids.issubset(background_ids)
            or not channel_ids.issubset(set(specification.get("confirmed_channel_ids", [])))
        )
        if step.get("purpose") == "preview" and pending_background:
            specification = {**specification, "settings": {**specification["settings"], "background": "raw"},
                             "measurement": None, "backgrounds": {},  # None: raw values
                             "confirmed_channel_ids": []}
            step["background_pending"] = True
        def requested(parents):
            return build_run_request(specification, step["target"], fid, parents, step_assignments(run["assignments_snapshot"], step), scale(), raw_version())

        request = requested(parents)
        existing = parents.get(step["target"])

        def reusable_recipe(candidate):
            return same_recipe(candidate["config"]["recipe"], request.recipe) or can_rebind_compartment(
                store, candidate["config"]["recipe"], request.recipe.model_dump(mode="json"), wid, [fid],
            )
        if (not existing or not reusable_recipe(existing)) and request.recipe.source != "manual":
            # What was last in use under these stains and settings comes back, with what was corrected by hand. It is asked for as if
            # it were in use, so that it keeps the versions that it was found with.
            plain = request
            for last in used()(fid, step["target"]):
                request = requested({**parents, step["target"]: last})
                if reusable_recipe(last):
                    existing = last
                    break
                request = plain
        # A selected-field preview can supply the same candidate to a later
        # batch. An unchanged adopted mask (including corrections) wins.
        if not existing or not reusable_recipe(existing):
            # A step of an earlier run is reused when its own request is the same: the recipe (with its
            # parent revisions), the measurement policy, the backgrounds and the channel assignments are
            # compared below, and the field's row of the selection both were made from must agree. When only the channel
            # assignments changed since (IN-05), the outlines are the same: the step then keeps the mask and
            # measures it again under the saved ones. A changed pixel size measures nothing again: the areas in
            # µm² are read with the field's current size (genellect/cytellect#337). A step that finished
            # in a run that later failed or was cancelled is a finished result too. Other
            # items of the specification (for example the nucleolar settings an AI answer changed) do not
            # enter this step's request, so its result would be the same (#326, plan §13.14). Adopting a
            # run still requires the whole specification to agree (accept_run, analysis_spec_changed).
            for value in earlier()(fid, step["target"]):
                if (value["background_pending"] and not step.get("background_pending")
                        or not same_recipe(value["recipe"], request.recipe)):
                    continue
                candidate = rows_by_id(conn, revisions, [value["revision_id"]]).get(value["revision_id"])
                if (
                    candidate
                    and candidate["state"] == "succeeded"
                    and same_recipe(candidate["config"]["recipe"], request.recipe)
                ):
                    existing = candidate
                    break
        if existing and reusable_recipe(existing):
            if existing["id"] not in outlines_of(entry):
                brought_back(step, existing)
            old_policy = existing["config"].get("measurement")
            requested_policy = request.measurement.model_dump(mode="json") if request.measurement else None
            if (
                same_recipe(existing["config"]["recipe"], request.recipe)
                and old_policy == requested_policy
                and existing["config"].get("backgrounds", {}) == request.model_dump(mode="json")["backgrounds"]
                and effective_assignments(
                    existing["config"].get("channel_assignments", {"version": 0, "assignments": []}), fid,
                )["assignments"]
                == effective_assignments(run["assignments_snapshot"], fid)["assignments"]
            ):
                record(step, state="reused", revision_id=existing["id"], recipe=existing["config"]["recipe"], error=None)
                return
            request = type(request).model_validate(
                {
                    **request.model_dump(mode="json"),
                    "reuse_revision": existing["id"],
                    "exclusions": existing["config"].get("exclusions", []),
                }
            )
        place = {"run": run["id"], "created": run["created"], "field": position, "step": len(preceding)}
        submitted = enqueue_region(store, settings, wid, request, conn=conn, activate=False, run_step=place,
                                   proposed_nuclear=step.get("nuclear_channel"), context=context)
        record(step, state="queued", **submitted, recipe=request.recipe.model_dump(mode="json"), error=None)
        entered_queue()
    except HTTPException as error:
        record(step, state="failed", error=str(error.detail))
    except ValueError as error:
        allowed = {"analysis_run_nuclear_parent_required", "analysis_run_nucleolar_marker_required",
                   "analysis_run_nucleolar_marker_unknown", "analysis_run_nucleolar_parent_required",
                   "analysis_run_background_confirmation_required"}
        allowed.update({"analysis_run_cell_channel_required", "analysis_run_cell_channel_unknown"})
        code = str(error)
        record(step, state="failed", error=code if code in allowed else "analysis_run_settings_invalid")


def usable_steps(conn, run, selection, assignments, seen=frozenset()) -> tuple[set[str], list[dict[str, Any]]]:
    """Of a finished run: the images whose results can still be used as things are now, and what of these is not in use yet. `seen`: the
    images that a newer run had, each with whether it was for cells."""
    own = {step["field_id"] for step in run["steps"] if (step["field_id"], step["target"] == "cell") not in seen}
    own -= changed_fields(conn, run, selection, assignments, own).keys()
    rows = rows_by_field(selection)
    return own, [step for step in run["steps"] if step["field_id"] in own and step["revision_id"] not in outlines_of(rows[step["field_id"]])]


def current_run_at(conn, wid):
    """The newest run that answers the saved specification and the stains of its fields as they are now, or None. Of one that has ended
    well, with what can still be used of it (`usable_steps`): what was found of an image that was corrected since is not shown again."""
    current, assignments = analysis_spec_at(conn, wid), assignments_at(conn, wid)
    runs, adopted = workspace_analysis_runs.c, None
    newer: set[str] = set()
    for row in conn.execute(select(runs.id, runs.spec_version, runs.spec_snapshot)
                            .where(runs.workspace_id == wid).order_by(runs.created.desc(), runs.id)):
        if row.spec_version != current["version"] and not same_detection_spec(current["spec"], row.spec_snapshot):
            continue
        found = conn.execute(select(workspace_analysis_runs, workspace_selections.c.entries.label("used")).outerjoin(
            workspace_selections, workspace_selections.c.workspace_id == runs.workspace_id).where(runs.id == row.id)).mappings().one()
        fields_of_run = {step["field_id"] for step in found["steps"]}
        older = bool(newer & fields_of_run)
        newer |= fields_of_run
        # Of an image that a newer run has, an older one counts only while its results can still be adopted.
        if older:
            if found["state"] in ("failed", "cancelled"):
                continue
            adopted = adopted or selection_at(conn, wid)
        if same_for_fields(found, adopted if older else None, assignments, conn=conn) is None:
            if found["state"] == "succeeded":
                # A row is saved with the first change: an image without one uses nothing.
                rows = {fid: {"field_id": fid} for fid in fields_of_run} | rows_by_field({"entries": found["used"] or ()})
                _, steps = usable_steps(conn, found, adopted or {"entries": [*rows.values()]}, assignments)
                return run_view({**found, "steps": steps})
            return run_view(found, conn)
    return None


def register_workspace_run_routes(api, store, owner, workspace, touch):
    Owner = Annotated[str, Depends(owner)]

    def owned_run(wid, run_id, who):
        workspace(wid, who)
        row = store.one(workspace_analysis_runs, id=run_id, workspace_id=wid)
        if not row:
            raise HTTPException(404, "analysis_run_not_found")
        return row

    def with_results(view, conn):
        """The run with the result of each finished step, without its regions (field_results.py)."""
        finished = [(step["revision_id"], step["field_id"]) for step in view["steps"] if step["state"] in ("succeeded", "reused")]
        results = {(value.revision_id, value.field_id): value.model_dump(mode="json")
                   for value in field_results(store, conn, view["workspace_id"], finished)}
        for step in view["steps"]:
            step["result"] = results.get((step["revision_id"], step["field_id"]))
        return view

    @api.get("/v1/workspaces/{wid}/runs/current")
    def current_run(wid: str, who: Owner):
        """The newest run that answers the saved specification and the stains of its fields as they are now (`spec_current` of
        the list), with the results of its finished steps; null when there is none."""
        workspace(wid, who)
        with store.read() as conn:
            view = current_run_at(conn, wid)
            # An adopted run's results are the fields' own (`adopted-results`).
            return view if view is None or view["state"] == "adopted" else with_results(view, conn)

    @api.get("/v1/workspaces/{wid}/runs/waiting")
    def waiting_runs(wid: str, who: Owner):
        """What finished runs found and nobody uses yet: of each image the newest that can be used as things are now, in the runs
        that it lies in, the newest first, with the results. Nuclei and what is made from them are one, cells another."""
        workspace(wid, who)
        with store.read() as conn:
            current, assignments, selection = analysis_spec_at(conn, wid), assignments_at(conn, wid), selection_at(conn, wid)
            runs, waiting = workspace_analysis_runs.c, []
            seen: set[tuple[str, bool]] = set()
            for row in conn.execute(select(runs.id, runs.spec_version, runs.spec_snapshot).where(
                    runs.workspace_id == wid, runs.state == "succeeded").order_by(runs.created.desc(), runs.id)).all():
                if row.spec_version != current["version"] and not same_detection_spec(current["spec"], row.spec_snapshot):
                    continue
                run = conn.execute(select(workspace_analysis_runs).where(runs.id == row.id)).mappings().one()
                own, steps = usable_steps(conn, run, selection, assignments, seen)
                seen |= {(fid, run["target"] == "cell") for fid in own}
                if steps:
                    waiting.append(with_results(run_view({**run, "steps": steps}), conn))
        return waiting

    @api.get("/v1/workspaces/{wid}/runs")
    def list_runs(wid: str, who: Owner):
        workspace(wid, who)
        with store.read() as conn:
            current = analysis_spec_at(conn, wid)
            assignments = assignments_at(conn, wid)
            # `spec_current`: the run answers the saved specification (same version, or same content apart from
            # the declaration) and the stains of its fields as they are now, so its candidates can be recovered and
            # adopted after a reload; accept_run refuses the others.
            return [
                {**run_view(row, conn), "spec_current": same_for_fields(row, None, assignments) is None
                 and (row["spec_version"] == current["version"] or same_detection_spec(current["spec"], row["spec_snapshot"]))}
                for row in store.rows(workspace_analysis_runs, workspace_id=wid)
            ]

    @api.get("/v1/workspaces/{wid}/runs/{run_id}")
    def get_run(wid: str, run_id: str, who: Owner, since: int | None = None, results: bool = False):
        """`since`: the `sequence` the caller has read the run to; only the steps that changed after it are returned.
        `results`: with what each finished step measured, without its regions."""
        row = owned_run(wid, run_id, who)
        with store.read() as conn:
            view = run_view(row, conn, since)
            return with_results(view, conn) if results else view

    @api.post("/v1/workspaces/{wid}/runs", status_code=202)
    def start_run(wid: str, body: Checked[WorkspaceRunRequest], who: Owner):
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
            named = rows_by_id(conn, fields, body.nuclear_channels, fields.c.image_info)
            for fid, channel in body.nuclear_channels.items():
                info = named[fid]["image_info"]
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
                known = adopted_rows(conn, [entries[fid] for fid in body.field_ids])
                for fid in body.field_ids:
                    mapped = effective_assignments(assignments, fid)["assignments"]
                    nuclear = [a["channel_id"] for a in mapped if a["role"] == "nuclear"]
                    if len(nuclear) != 1:
                        raise HTTPException(422, "analysis_run_nuclear_parent_required")
                    if definition["source"] != "dapi_poor" and definition["marker"] not in {a["channel_id"] for a in mapped if a["role"] == "measure"}:
                        raise HTTPException(422, "analysis_run_nucleolar_marker_unknown")
                    if definition["source"] == "ncl" and ((spec["spec"].get("processing") or {}).get("nucleoli") or {}).get("detector", {}).get("engine") != "fiji-nucleolar-compartments":
                        from .run_recipes import build_run_request
                        parents = adopted_of(known, wid, fid, entries[fid])
                        parent = parents.get("nuclei")
                        if not parent:
                            raise HTTPException(422, "analysis_run_nuclear_parent_required")
                        requested = build_run_request(spec["spec"], "nuclei", fid, parents, effective_assignments(assignments, fid))
                        if not same_recipe(parent["config"]["recipe"], requested.recipe):
                            raise HTTPException(422, "analysis_run_nuclear_parent_required")
            order = (
                ["cell"]
                if body.target == "cell"
                else CHAIN[: CHAIN.index(body.target) + 1]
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
    def accept_run(wid: str, run_id: str, who: Owner, body: Checked[RunAcceptance | None] = None):
        """Uses what the run found of the images that are named. Without a name these are the ones that are not left out: nobody approved the
        outlines of an image that is out. Some of its images, or one region, leave the run as an adopted run of their own, and the rest
        waits as before: nothing is computed for it."""
        owned_run(wid, run_id, who)
        chosen, region = set(body.field_ids or ()) if body else set(), body.target if body else None
        with store.transaction() as conn:
            current = selection_at(conn, wid)
            if not chosen:
                there = {step["field_id"] for step in conn.execute(select(workspace_analysis_runs.c.steps).where(
                    workspace_analysis_runs.c.id == run_id, workspace_analysis_runs.c.state != "adopted")).scalar() or ()}
                counted = there - {fid for fid, row in rows_by_field(current).items() if row.get("exclusion_reason")}
                if there and not counted:
                    raise HTTPException(409, "workspace_selection_changed")
                chosen = counted if counted != there else chosen
            part = f"{run_id}/{hashlib.sha256(json.dumps([sorted(chosen), region]).encode()).hexdigest()}" if chosen or region else ""
            taken = conn.execute(select(workspace_analysis_runs).where(
                workspace_analysis_runs.c.workspace_id == wid, workspace_analysis_runs.c.request_id == part)).mappings().first() if part else None
            if taken:  # An answer that was lost is asked for again.
                return run_view(taken)
            run = (
                conn.execute(select(workspace_analysis_runs).where(workspace_analysis_runs.c.id == run_id))
                .mappings()
                .one()
            )
            if run["state"] == "adopted":
                return run_view(run)
            if chosen - {step["field_id"] for step in run["steps"]}:
                raise HTTPException(422, "analysis_run_unknown_field")
            if region and region not in {step["target"] for step in run["steps"]}:
                raise HTTPException(422, "analysis_run_target_mismatch")
            regions = {region, *CHAIN[:CHAIN.index(region)]} if region in CHAIN else {region}

            def used(step):
                return (not chosen or step["field_id"] in chosen) and (not region or step["target"] in regions)
            left = [step for step in run["steps"] if not used(step)]
            run = {**run, "steps": [step for step in run["steps"] if used(step)]}
            # Only what is used counts: what became of another image of the run holds up none of these.
            asked = run["steps"]
            if any(step.get("background_pending") for step in asked):
                raise HTTPException(409, "analysis_run_background_required")
            if run["state"] != "succeeded" and not (run["state"] == "failed" and asked and all(step["state"] in ("succeeded", "reused") for step in asked)):
                raise HTTPException(409, "analysis_run_not_complete")
            if any(step.get("nuclear_channel") for step in asked):
                raise HTTPException(409, "analysis_run_nuclear_stain_unconfirmed")
            current_spec = analysis_spec_at(conn, wid)
            if current_spec["version"] != run["spec_version"] and not same_detection_spec(
                current_spec["spec"], run["spec_snapshot"]
            ):
                raise HTTPException(409, "analysis_spec_changed")
            # Outlines that a field was given since the run began (a correction, another window) are newer than the run's: it keeps them,
            # and the others are adopted.
            assignments, own = assignments_at(conn, wid), {step["field_id"] for step in run["steps"]}
            kept = {fid for fid, present in newer_outlines(conn, run, current, own).items() if present}
            if changed := same_for_fields(run, current, assignments, own - kept, conn):
                raise HTTPException(409, changed)
            steps = [step for step in run["steps"] if step["field_id"] not in kept]
            entries = [dict(entry) for entry in current["entries"]]
            of_field = {entry["field_id"]: entry for entry in reversed(entries) if entry.get("field_id")}
            if any(step["field_id"] not in of_field for step in steps):  # read in another way since: the outlines belong to the old image
                raise HTTPException(409, "workspace_selection_changed")
            known = adopted_revisions(conn, [*(of_field[step["field_id"]] for step in steps), *steps])
            for step in steps:
                entry = of_field[step["field_id"]]
                before = dict(entry)
                entry["revision_id"] = step["revision_id"]
                update_target_adoption(known, wid, entry, before)
            said = [{**step, "kept": True} if step["field_id"] in kept else step for step in run["steps"]]
            values = {"version": current["version"] + 1, "entries": entries}
            conn.execute(
                update(workspace_selections)
                .where(workspace_selections.c.workspace_id == wid)
                .values(**values)
            )
            done = {**run, "state": "adopted", "steps": said, "updated": time.time()}
            if left:
                # Older than the run by as little as there is: the others are what the screen opens with.
                done |= {"id": uid(), "request_id": part, "created": math.nextafter(run["created"], 0)}
                conn.execute(workspace_analysis_runs.insert().values(**done))
                # What is left of an image was found with what it uses now.
                snapshot = {**run["selection_snapshot"], "entries": [
                    of_field[row["field_id"]] if row.get("field_id") in {step["field_id"] for step in steps} else row for row in run["selection_snapshot"]["entries"]]}
                change = {"steps": left, "selection_snapshot": snapshot, "updated": done["updated"]}
            else:
                change = {key: done[key] for key in ("state", "steps", "updated")}
            conn.execute(update(workspace_analysis_runs).where(workspace_analysis_runs.c.id == run_id).values(**change))
            touch(conn, wid)
            return run_view(done)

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
                    if step["state"] == "queued":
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
