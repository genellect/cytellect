"""Allowlisted scientific jobs. Parent supervises children; only fenced DB commit publishes."""

import argparse
import shutil
import time

import numpy as np
from cytellect_analysis import options
from cytellect_analysis.contracts import MaskEdit, Recipe, StatisticsRequest
from cytellect_analysis.descriptive import describe_numeric
from cytellect_analysis.descriptive_contracts import parse_descriptive_request
from cytellect_analysis.descriptive_output import render_descriptive_output
from cytellect_analysis.exports import build_export_bundle
from cytellect_analysis.figures import render_figures
from cytellect_analysis.masks import apply_edit, detect_nucleoli, polygon_mask
from cytellect_analysis.measurement import apply_gfp_gate, measure, normalize_nucleolar_states
from cytellect_analysis.numeric_export import build_numeric_bundle
from cytellect_analysis.numerical_csv import analyze_numeric
from cytellect_analysis.plan_adoption import validate_revision_plan
from cytellect_analysis.saved_files import statistics_files
from cytellect_analysis.statistics import analyze_sensitivity
from cytellect_api.capacity import ended_by_full_disk
from cytellect_api.config import Settings
from cytellect_api.db import (
    Store,
    assistant_messages,
    attempts,
    fields,
    imports,
    jobs,
    proposal_drafts,
    replaced_fields,
    result_discussions,
    revisions,
    sessions,
    tables,
    workspace_analysis_runs,
    workspace_analysis_specs,
    workspace_channel_assignments,
    workspace_field_links,
    workspace_selections,
    workspaces,
)
from cytellect_api.storage import read_json, write_json
from sqlalchemy import delete, select, update

from .errors import SAFE_ERRORS
from .provenance import software_identity

# Every table with rows of a workspace, besides `workspaces` itself (purge_workspace).
WORKSPACE_ROWS = (attempts, tables, fields, replaced_fields, imports, revisions, jobs, proposal_drafts, assistant_messages,
                  result_discussions, workspace_selections, workspace_channel_assignments, workspace_analysis_specs,
                  workspace_analysis_runs, workspace_field_links)

FIELD_ERRORS = {
    "fiji_not_configured",
    "fiji_adapter_not_installed",
    "background_missing",
    "parent_revision_unavailable",
    "unknown_label",
    "overlap_requires_explicit_merge",
    "nucleolus_outside_parent",
    "nucleolus_requires_single_parent",
    "invalid_polygon",
    "empty_polygon",
    "polygon_outside_image",
    "split_requires_partial_region",
    "unknown_excluded_nucleus",
}


def _load_channels(field, files, image_info):
    return {name: np.load(files.field(field["workspace_id"], field["id"], f"{name}.npy"), allow_pickle=False)
            for name in image_info.get("channel_roles", ("dapi", "ncl", "gfp"))}


def _initial_masks(field, files, channels, recipe, settings, destination, nuclei=None):
    if settings.fiji_executable:
        from cytellect_analysis.engine import detect

        result = detect(channels, recipe, destination / "engine", settings.fiji_executable, nuclei=nuclei,
                        scratch_root=destination.parent.parent)
        return *result[:2], np.zeros_like(result[0]), result[2]
    if field["synthetic"]:
        if nuclei is not None:
            if recipe.id == "gfp-nuclear-2d":
                nucleoli, statuses = np.zeros_like(nuclei), {}
            else:
                nucleoli, statuses = detect_nucleoli(nuclei, channels["ncl"], channels["dapi"], recipe)
            return (
                nuclei,
                nucleoli,
                np.zeros_like(nuclei),
                {"engine": "synthetic-python-reference", "candidate_status": statuses},
            )
        with np.load(files.field(field["workspace_id"], field["id"], "synthetic-truth.npz"), allow_pickle=False) as truth:
            return (
                truth["nuclei"],
                np.zeros_like(truth["nuclei"]) if recipe.id == "gfp-nuclear-2d" else truth["nucleoli"],
                np.zeros_like(truth["nuclei"]),
                {"engine": "synthetic-truth"},
            )
    raise ValueError("fiji_not_configured")


def failed_fields(report):
    """The fields that a first-release result has no outlines of. Of any other field a missing file is a lost one."""
    return {row["field_id"] for name in ("field_failures", "excluded_failed_fields") for row in report.get(name) or []}


def run_analysis(store, settings, job, output):
    revision = store.one(revisions, id=job["revision_id"])
    if revision is None:
        raise ValueError("revision_not_found")
    config = revision["config"]
    validate_revision_plan(config)
    if config.get("analysis_kind") == "region-2d":
        from .regions import run_region_analysis

        return run_region_analysis(store, settings, job, output)
    if config.get("analysis_kind") is not None:
        raise ValueError("unknown_analysis_kind")
    recipe = Recipe.model_validate(config["recipe"])
    output.mkdir(parents=True, exist_ok=False)
    parent = None
    previous_report = {}
    previous_provenance = {}
    if config.get("reuse_revision"):
        parent = store.one(revisions, id=config["reuse_revision"])
        if (
            parent is None
            or parent["workspace_id"] != revision["workspace_id"]
            or parent["state"] != "succeeded"
        ):
            raise ValueError("parent_revision_unavailable")
        previous_report = read_json(store.files.get(parent["result_dir"], "measurements.json"))
        previous_provenance = read_json(store.files.get(parent["result_dir"], "provenance.json"))
    reused = set(parent["config"]["field_ids"]) - failed_fields(previous_report) if parent else set()
    invalidated = set(previous_report.get("invalidated_nucleoli", []))
    accepted = (
        set((parent["review_record"] or {}).get("accepted_invalidated_fields", [])) if parent else set()
    )
    invalidated -= accepted
    edit = MaskEdit.model_validate(config["edit"]) if config.get("edit") else None
    cells, objects, manual_rows, failures, excluded_failures = [], [], [], [], []
    engine_provenance = {}
    for field_id in config["field_ids"]:
        exclusion = next(
            (
                e["reason"]
                for e in config["exclusions"]
                if e["field_id"] == field_id and e["nucleus_id"] is None
            ),
            None,
        )
        try:
            field = store.field(field_id)
            if field is None or field["workspace_id"] != revision["workspace_id"]:
                raise ValueError("field_snapshot_missing")
            snapshot = config["field_snapshot"][field_id]
            channels = _load_channels(field, store.files, snapshot["image_info"])
            destination = output / field_id
            destination.mkdir()
            nucleolar_states = {}
            if parent is not None and field_id in reused:
                with np.load(store.files.get(parent["result_dir"], field_id, "masks.npz"), allow_pickle=False) as old:
                    nuclei, nucleoli, manual = old["nuclei"], old["nucleoli"], old["manual"]
                engine_provenance[field_id] = {
                    "engine": "reused-reviewed-labels",
                    "source_revision": parent["id"],
                    "source_provenance": previous_provenance.get("fields", {}).get(field_id, {}),
                }
                nucleolar_states = {row["nucleus_id"]: row["nucleolar_status"]
                                     for row in previous_report.get("cells", [])
                                     if row["field_id"] == field_id and row.get("nucleolar_status")
                                     not in (None, "none_or_indeterminate")}
                if edit and edit.field_id == field_id:
                    before_nuclei, before_nucleoli = nuclei, nucleoli
                    nuclei, nucleoli, manual = apply_edit(nuclei, nucleoli, manual, edit)
                    if edit.layer == "nuclei" and recipe.id != "gfp-nuclear-2d":
                        invalidated.add(field_id)
                        changed = before_nuclei != nuclei
                        affected = set(np.unique(before_nuclei[changed])) | set(np.unique(nuclei[changed]))
                        failed_parents = [label for label, state in nucleolar_states.items()
                                          if state == "processing_failed"]
                        failed_pixels = np.isin(before_nuclei, failed_parents)
                        for label in affected - {0}:
                            # Changing a nuclear outline alone cannot turn a
                            # failed candidate operation into a reviewable absence.
                            nucleolar_states[int(label)] = (
                                "processing_failed" if np.any(failed_pixels & (nuclei == label))
                                else "review_required")
                    elif edit.layer == "nucleoli":
                        for label in np.unique(nuclei[before_nucleoli != nucleoli]):
                            if label:
                                nucleolar_states[int(label)] = (
                                    "candidate" if np.any(nucleoli[nuclei == label]) else "no_candidate")
                if field_id in config.get("resegment_fields", []):
                    nuclei, nucleoli, _, provenance = _initial_masks(
                        field, store.files, channels, recipe, settings, destination, nuclei=nuclei
                    )
                    engine_provenance[field_id] = provenance
                    nucleolar_states = normalize_nucleolar_states(provenance)
                    invalidated.discard(field_id)
            else:
                nuclei, nucleoli, manual, provenance = _initial_masks(
                    field, store.files, channels, recipe, settings, destination
                )
                engine_provenance[field_id] = provenance
                nucleolar_states = normalize_nucleolar_states(provenance)
            background = config["backgrounds"].get(field_id)
            if recipe.id == "ncl-legacy-rgb":
                background_mask = np.zeros(nuclei.shape, dtype=bool)
            else:
                if not background:
                    raise ValueError("background_missing")
                background_mask = polygon_mask(nuclei.shape, background["polygon"])
            fc, fo, fm = measure(
                channels, nuclei, nucleoli, background_mask, recipe, snapshot["metadata"], field_id, manual,
                nucleolar_states=nucleolar_states,
            )
            engine_provenance[field_id]["nucleolar_states"] = {
                row["nucleus_id"]: row["nucleolar_status"] for row in fc}
            excluded = {
                e["nucleus_id"]: e["reason"] for e in config["exclusions"] if e["field_id"] == field_id
            }
            known_nuclei = {r["nucleus_id"] for r in fc}
            if any(key is not None and key not in known_nuclei for key in excluded):
                raise ValueError("unknown_excluded_nucleus")
            for row in fc:
                reason = exclusion or excluded.get(row["nucleus_id"])
                if reason:
                    row.update(excluded=True, exclusion_reason=reason)
            np.savez_compressed(destination / "masks.npz", nuclei=nuclei, nucleoli=nucleoli, manual=manual)
            cells.extend(fc)
            objects.extend(fo)
            manual_rows.extend(fm)
        except Exception as exc:
            if exclusion:
                excluded_failures.append({"field_id": field_id, "reason": exclusion})
                invalidated.discard(field_id)
            else:
                failures.append(
                    {
                        "field_id": field_id,
                        "reason": str(exc)
                        if str(exc) in FIELD_ERRORS | SAFE_ERRORS
                        else "field_analysis_failed",
                        "category": type(exc).__name__,
                    }
                )
    cells = apply_gfp_gate(cells, recipe)
    report = {
        "revision_id": revision["id"],
        "recipe": recipe.model_dump(),
        "engine_provenance": engine_provenance,
        "cells": cells,
        "nucleoli": objects,
        "nucleolar_failures": [{"field_id": row["field_id"], "nucleus_id": row["nucleus_id"]}
                               for row in cells if row["nucleolar_status"] == "processing_failed"],
        "manual_rois": manual_rows,
        "field_failures": failures,
        "excluded_failed_fields": excluded_failures,
        "invalidated_nucleoli": sorted(invalidated),
    }
    write_json(output / "measurements.json", report)
    write_json(
        output / "provenance.json",
        {
            "fields": engine_provenance,
            "software": software_identity(),
            "revision_id": revision["id"],
            "recipe": recipe.model_dump(),
            "seed": recipe.seed,
            "input_hashes": {fid: f["image_info"]["inputs"] for fid, f in config["field_snapshot"].items()},
        },
    )
    return output


def run_statistics(store, job, output):
    source = store.one(revisions, id=job["revision_id"])
    if source is None or source["workspace_id"] != job["workspace_id"]:
        raise ValueError("revision_not_found")
    validate_revision_plan(source["config"])
    if job["payload"].get("mode") == "descriptive":
        from .descriptive import run_descriptive

        return run_descriptive(store, job, output)
    if (job["payload"].get("mode") == "region-association"
            or (job["payload"].get("mode") == "region-experimental-unit"
                and job["payload"].get("version") in ("2.0.0", "2.1.0"))):
        from .common_statistics import run_common_statistics

        return run_common_statistics(store, job, output)
    if job["payload"].get("mode") == "region-experimental-unit":
        from .region_comparisons import run_region_comparison

        return run_region_comparison(store, job, output)
    from cytellect_analysis.region_sensitivity import DEFINITION_KEYS
    from cytellect_analysis.review import unresolved_nucleolar_failures
    from cytellect_api.region_sensitivity import validate_region_revision

    revision = store.one(revisions, id=job["revision_id"])
    report = read_json(store.files.get(revision["result_dir"], "measurements.json"))
    accepted = set((revision["review_record"] or {}).get("accepted_invalidated_fields", []))
    if (
        not revision["reviewed"]
        or report["field_failures"]
        or set(report.get("invalidated_nucleoli", [])) - accepted
    ):
        raise ValueError("review_required")
    if unresolved_nucleolar_failures(report, revision["config"]):
        raise ValueError("nucleolar_processing_failed")
    request = StatisticsRequest.model_validate(job["payload"])
    alternate_rows = {}
    alternate_sources: list[dict] = []
    for rid in request.sensitivity_region_revision_ids:
        alternate = store.one(revisions, id=rid)
        if alternate is None:
            raise ValueError("region_sensitivity_revision_unavailable")
        alternate_report = validate_region_revision(store, revision, alternate, check_masks=True)
        alternate_rows[rid] = alternate_report["cells"]
        relative_path = f"alternatives/{len(alternate_sources)}"
        destination = output / relative_path
        destination.mkdir(parents=True, exist_ok=False)
        write_json(destination / "revision.json", {"id": rid, "config": {
            **alternate["config"], "review_record": alternate["review_record"] or {}}})
        write_json(destination / "measurements.json", alternate_report)
        shutil.copyfile(store.files.get(alternate["result_dir"], "provenance.json"), destination / "provenance.json")
        for fid in alternate["config"]["field_ids"]:
            target = destination / "masks" / fid / "labels.npz"
            target.parent.mkdir(parents=True)
            shutil.copyfile(store.files.get(alternate["result_dir"], fid, "masks.npz"), target)
        alternate_sources.append({"revision_id": rid, "relative_path": relative_path,
                                  "reviewed": True, "nucleolar_definition": {
                                      key: alternate["config"]["recipe"][key] for key in sorted(DEFINITION_KEYS)}})
    result = analyze_sensitivity(report["cells"], request, alternate_rows=alternate_rows)
    result["region_sensitivity_sources"] = alternate_sources
    result["revision_id"] = revision["id"]
    result["figure"] = render_figures(result, output)
    write_json(output / "result.json", result)
    return output


def run_table_statistics(store, job, output):
    table = store.one(tables, id=job["revision_id"])
    if table is None or table["workspace_id"] != job["workspace_id"]:
        raise ValueError("table_not_found")
    data = read_json(store.files.table(job["workspace_id"], table["id"], "table.json"))
    descriptive = job["payload"].get("mode") == "descriptive"
    result = (describe_numeric(data["rows"], parse_descriptive_request(job["payload"])) if descriptive
              else analyze_numeric(data["rows"], StatisticsRequest.model_validate(job["payload"])))
    result["table_id"] = table["id"]
    result["figure"] = (render_descriptive_output(result, output) if descriptive else render_figures(result, output))
    build_numeric_bundle(
        output,
        content=store.files.table(job["workspace_id"], table["id"], "input.csv").read_bytes(),
        table_id=table["id"], result=result, provenance={"software": software_identity()},
    )
    write_json(output / "result.json", result)
    return output


def run_export(store, job, output):
    revision = store.one(revisions, id=job["revision_id"])
    if revision["config"].get("analysis_kind") == "region-2d":
        from .regions import run_region_export

        return run_region_export(store, job, output)
    from .region_export_sources import bundle_file

    files, field_ids = store.files, revision["config"]["field_ids"]
    report = read_json(files.get(revision["result_dir"], "measurements.json"))

    def masks():
        # Decode only one field while the bundle writer consumes it.
        for fid in sorted(set(field_ids) - failed_fields(report)):
            with np.load(files.get(revision["result_dir"], fid, "masks.npz"), allow_pickle=False) as data:
                yield fid, {k: data[k] for k in ("nuclei", "nucleoli", "manual")}
    raw = []
    if job["payload"].get("include_raw", False):
        for fid, snapshot in revision["config"]["field_snapshot"].items():
            for role in snapshot["image_info"]["inputs"]:
                raw.append((f"{fid}/{role}.tif", bundle_file(files.field, output, revision["workspace_id"], fid, f"{role}.tif")))
    statistics_results: list[dict] = []
    statistics_roots = []
    for record in store.rows(jobs, revision_id=revision["id"], kind="statistics", state="succeeded"):
        result = read_json(files.get(record["result_dir"], "result.json"))
        statistics_roots.append((len(statistics_results),
                                 files.folder(record["result_dir"], statistics_files(result, field_ids))))
        statistics_results.append(result)
    build_export_bundle(
        output,
        report=report,
        config={**revision["config"], "review_record": revision["review_record"] or {}},
        provenance=read_json(files.get(revision["result_dir"], "provenance.json")),
        field_masks=masks(),
        raw_files=raw,
        statistics_results=statistics_results,
        statistics_roots=statistics_roots,
        include_raw=bool(job["payload"].get("include_raw", False)),
    )
    write_json(
        output / "result.json",
        {"files": ["analysis.zip", "methods.md"], "raw_included": bool(raw), "revision_id": revision["id"]},
    )
    return output


def process_one(store, settings, session=None, capacity=1, warming=None, enough_warm=None, being_warmed=None):
    """Advance the workspace runs, then run one job if fewer than `capacity` are running. With a session, the job
    runs in that analysis session (#317 A1); without one, in a new child process, as before.

    `warming` (a lock shared by a worker's slots) lets one slot at a time start a cold analysis engine on a run
    step: Fiji's JVMs and models starting together on every slot slowed one another and the first field waited
    for all of them. Warmth is per workspace: a session is warm only for the workspace it analysed last, as a job of
    another workspace restarts its child. A slot takes the run steps of the workspace it is warm for freely, and
    those of another workspace only while it holds the lock; otherwise it takes other jobs. `enough_warm()` gives
    the workspaces for which as many slots are warm as run steps may run at once, and `being_warmed()` the workspace
    on which other slots act ahead of a run (`warm_ahead`: up to two start an engine, a stale-warm one warms its engine
    again), until the last of them ends; a cold slot leaves their run steps to those slots, as they take the next step
    within moments, while a cold one would start an engine for it. A slot that has finished warming ahead is warm for the workspace and takes its run
    steps freely while another still warms.
    """
    from cytellect_api.db import run_step
    from cytellect_api.workspace_runs import advance_workspace_runs

    from .supervision import execute
    advanced = advance_workspace_runs(store, settings)
    mine, holding, enough = None, False, set()
    if session is not None and warming is not None:
        mine = session.warm_for()
        enough = set(enough_warm()) if enough_warm is not None else set()
        enough |= set(being_warmed()) if being_warmed is not None else set()
        holding = warming.acquire(blocking=False)

    def run_steps(workspace_id, starts=holding):
        return session is None or warming is None or workspace_id == mine or (starts and workspace_id not in enough)
    try:
        job = store.claim(capacity, run_steps=run_steps)
        if job is None and session is None and (job := store.claim_import()) is not None:
            from .imports import run_import

            run_import(store, settings, job)  # a worker without slots does everything in turn
            return True
        # The lock is kept only while this slot starts an engine for a run step; it is not needed for other jobs.
        if holding and (job is None or run_step(job["payload"]) is None or job["workspace_id"] == mine):
            holding = False
            warming.release()
        if job is None:
            return advanced
        execute(store, settings, job, session)
        if session is not None and job["kind"] == "analysis":
            session.warmed()
    finally:
        if holding:
            warming.release()
    advance_workspace_runs(store, settings)
    return True


def warm_workspaces(sessions, run_slots):
    """The workspaces for which at least `run_slots` of the sessions are warm (`process_one`'s `enough_warm`)."""
    from collections import Counter

    warm = Counter(workspace for workspace in (value.warm_for() for value in sessions) if workspace is not None)
    return {workspace for workspace, count in warm.items() if count >= run_slots}


# How long an idle slot waits for an engine started ahead of a run (#317, SP-10) before it stops the session. The
# slots that warm one workspace share this limit, so its run steps never wait longer for them.
WARM_AHEAD_SECONDS = 60
# At most this many slots start engines ahead for the same workspace at once: three JVMs starting together slowed one
# another (19.8 s each against 13.4 s alone, 4 cores), and more has not been measured on more cores.
WARM_AHEAD_AT_ONCE = 2
# A slot that would start an engine joins a warm-ahead only with at least this much of the shared deadline left: an
# engine start took 14 s here and 44 s on a cold disk, and a joiner that cannot finish would only stop its own child.
WARM_AHEAD_JOIN_SECONDS = 30
# A session warm for a workspace for longer than this acts on a new request for it: it warms its running engine again
# on the bundled image, so the engine's idle limit and the session's warmth start again (a long addition asks twice).
WARM_KEEP_SECONDS = 60


class Slots:
    """What a worker's slots share (#317 A1, requirements SP-05 and SP-10): their sessions, the lock for starting a
    cold engine on a run step (`warming`, see `process_one`), the short lock under which an idle slot decides to act
    ahead of a run (`ahead`, see `warm_ahead`), the workspace being warmed ahead, how many slots act on it and how
    many of them start an engine, the workspace warmed last (for `refresh_idle`), and how many slots are busy (running
    a job, warming ahead, or replacing their child).
    """

    def __init__(self, count, sessions=None):
        import threading

        self.count = count
        self.sessions = [] if sessions is None else sessions
        self.run_slots = count - 1 if count >= 3 else count
        # As many slots as run steps may run at once, but never the last idle one and at most WARM_AHEAD_AT_ONCE.
        self.ahead_limit = max(0, min(self.run_slots, count - 1, WARM_AHEAD_AT_ONCE))
        self.warming = threading.Lock()
        self.ahead = threading.Lock()
        self._state = threading.Lock()
        self._busy = 0
        self._target: tuple[str, float] | None = None  # the workspace being warmed ahead and its deadline
        self._acting = 0  # slots acting on it: starting an engine, or warming a running one again
        self._starting = 0  # those of them that start an engine
        self._answered = False  # whether an engine answered during this warm-ahead
        self._serial = 0
        self._warmed: tuple[int, str, float] | None = None  # the last warmed target: serial, workspace, valid until
        self._refreshed: dict[int, int] = {}  # per session (id): the serial of the target decided for it

    def enough_warm(self):
        return warm_workspaces(self.sessions, self.run_slots)

    def being_warmed(self):
        """The workspace on which slots act ahead of a run, as a set (empty when none). It stays set until the last of
        those slots ends."""
        with self._state:
            return set() if self._target is None else {self._target[0]}

    def target(self):
        """The workspace being warmed ahead and its deadline (`time.monotonic()`), or None."""
        with self._state:
            return self._target

    def busy(self):
        """Counts the calling slot busy while the returned context is open (a poll that may claim and run a job, or a
        child being replaced)."""
        from contextlib import contextmanager

        @contextmanager
        def counted():
            with self._state:
                self._busy += 1
            try:
                yield
            finally:
                with self._state:
                    self._busy -= 1
        return counted()

    def reserve(self):
        """Counts the calling (idle) slot busy for a warm-ahead if another slot stays idle; returns whether it did."""
        with self._state:
            if self.count - self._busy - 1 < 1:
                return False
            self._busy += 1
            return True

    def release(self):
        """Ends a reservation: the slot is idle again."""
        with self._state:
            self._busy -= 1

    def _counts(self, workspace_id):
        """Sessions warm for the workspace (any age), whether one of them is stale-warm, and slots starting it."""
        sessions = [value for value in self.sessions if value.warm_for() == workspace_id]
        stale = any(stale_warm(value, workspace_id) for value in sessions)
        with self._state:
            starting = self._starting if self._target is not None and self._target[0] == workspace_id else 0
        return len(sessions), stale, starting

    def role(self, workspace_id, session, deadline, joining):
        """What `session` would do for `workspace_id` before `deadline`: "keep" (it is stale-warm: warm its running
        engine again), "start" (it is not warm for it, and the sessions warm for it and the slots starting it are
        fewer than `ahead_limit`; a joiner needs WARM_AHEAD_JOIN_SECONDS left), or None (a fresh-warm session, the
        limit, or too little time)."""
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        if session.warm_for() == workspace_id:
            return "keep" if stale_warm(session, workspace_id) else None
        if joining and remaining < WARM_AHEAD_JOIN_SECONDS:
            return None
        warm, _, starting = self._counts(workspace_id)
        return "start" if warm + starting < self.ahead_limit else None

    def wanted(self, workspace_id, session, deadline):
        """`Store.take_engine_warm_request`'s answer for `session`: True when it may act on the request, None when no
        slot needs to (no session is stale-warm and enough are warm or starting), otherwise False (another slot could
        act, so the request stays). Reads memory only."""
        if self.role(workspace_id, session, deadline, joining=False) is not None:
            return True
        warm, stale, starting = self._counts(workspace_id)
        return None if not stale and warm + starting >= self.ahead_limit else False

    def act(self, workspace_id, deadline, role):
        """Counts the calling slot acting on `workspace_id`, which becomes the target if none is being warmed."""
        with self._state:
            if self._target is None:
                self._target = (workspace_id, deadline)
                self._serial += 1
                self._answered = False
            self._acting += 1
            self._starting += role == "start"

    def acted(self, role, answered):
        """Ends the calling slot's action; the last one to end clears the target, which is recorded as warmed last if
        an engine answered during it."""
        with self._state:
            self._acting -= 1
            self._starting -= role == "start"
            self._answered = self._answered or answered
            if self._acting == 0 and self._target is not None:
                if self._answered:
                    self._warmed = (self._serial, self._target[0], time.monotonic() + WARM_AHEAD_SECONDS)
                self._target = None

    def refresh_due(self, session):
        """The serial and workspace of the target warmed last if no decision was made for `session` on it, no slot
        acts ahead and it ended less than WARM_AHEAD_SECONDS ago, or None."""
        with self._state:
            if self._acting or self._warmed is None or time.monotonic() >= self._warmed[2]:
                return None
            serial, workspace_id, _ = self._warmed
            return None if self._refreshed.get(id(session)) == serial else (serial, workspace_id)

    def refreshed(self, session, serial):
        """Records the final decision for `session` on the target `serial`."""
        with self._state:
            self._refreshed[id(session)] = serial


def stale_warm(session, workspace_id):
    """Whether the session is warm for the workspace, but last counted warm WARM_KEEP_SECONDS ago or longer."""
    if session.warm_for() != workspace_id:
        return False
    age = session.warm_age()
    return age is not None and age >= WARM_KEEP_SECONDS


def warm_ahead(store, settings, session, slots, stopped=None, timeout=WARM_AHEAD_SECONDS):
    """On an idle slot, start the analysis engine for a workspace whose screen asked for it (#317, requirement SP-10):
    images were added or a message went to the AI, so a run is likely soon. Returns whether an engine answered.

    Only with two or more slots and only while another slot stays idle, so a waiting job (statistics, a correction)
    always finds a free slot; an acting slot cannot claim. One workspace at a time. The decision is taken under the
    short lock `Slots.ahead`, not held while the engine starts: the slot reserves itself, then joins the workspace
    being warmed or, when none is, takes a request (`Store.take_engine_warm_request`) it can act on; a request that
    another slot could act on stays for it, and one that no slot needs is cleared. A busy worker leaves requests for a
    later poll, and a request of another workspace waits until the warm-ahead ends.

    A slot acts in one of two ways (`Slots.role`). A cold slot starts an engine while the sessions warm for the
    workspace and the slots starting it are fewer than `Slots.ahead_limit` (as many as run steps may run at once, at
    most WARM_AHEAD_AT_ONCE); a joiner needs WARM_AHEAD_JOIN_SECONDS of the shared deadline left. A session warm for
    the workspace for WARM_KEEP_SECONDS or longer warms its running engine again (a short warm-up), so a long addition
    that asks again keeps the engine; it adds no engine and is not counted toward the limit. A session warm more
    recently does nothing. Slots that join share the first slot's deadline, so the workspace's run steps never wait
    longer than `timeout` for them. The lock for cold engine starts on run steps (`warming`) is not taken: runs of
    other workspaces start as before, and only the run steps of the workspace being warmed are left to these slots
    (`process_one`'s `being_warmed`) until the last one ends. Only an engine that answered counts as warm. A failure,
    a timeout or the worker stopping (`stopped`) is not retried, never stops the slot and leaves the other acting
    slots counted: the first job then starts the engine, as it did before.
    """
    if (session is None or slots is None or settings.worker_concurrency < 2 or slots.count < 2
            or slots.ahead_limit < 1 or not settings.fiji_executable):
        return False
    if not slots.ahead.acquire(blocking=False):
        return False
    try:
        if not slots.reserve():
            return False
        try:
            target = slots.target()
            if target is None:
                deadline = time.monotonic() + timeout
                workspace_id = store.take_engine_warm_request(
                    wanted=lambda value: slots.wanted(value, session, deadline))
            else:
                workspace_id, deadline = target
            role = None if workspace_id is None else slots.role(workspace_id, session, deadline, target is not None)
            if role is None:
                slots.release()
                return False
            slots.act(workspace_id, deadline, role)
        except Exception:
            slots.release()
            return False
    finally:
        slots.ahead.release()
    answered = False
    try:
        try:
            if session.prepare(workspace_id, settings, store, max(0.0, deadline - time.monotonic()), stopped):
                # Counted warm before the slot stops acting, so `enough_warm` sees it first.
                session.warmed()
                answered = True
        except Exception:
            try:
                session.stop()
            except Exception:
                pass
        return answered
    finally:
        slots.acted(role, answered)
        slots.release()


def refresh_idle(session, slots):
    """After a warm-ahead in which an engine answered, replace the child of an idle slot that would not serve that
    workspace's next job with a fresh one, once per warmed workspace (#317). The workspace's first job that is not a
    run step (cohort assembly, statistics, a correction) usually runs on the slot kept free, and would otherwise pay a
    child start; a session still serves one workspace. A child with an engine (a running descendant, such as another
    workspace's warm JVM) is never replaced; one without loses nothing, as a fresh child serves its workspace too. Not
    while slots act ahead, whose engine starts a child start would slow. The slot counts busy while its child is
    replaced. A child that cannot start is tried again on a later poll while the warm-up is recent. Returns whether
    the child was replaced."""
    if session is None or slots is None:
        return False
    due = slots.refresh_due(session)
    if due is None:
        return False
    serial, workspace_id = due
    if session.serves(workspace_id) or session.has_engine():
        slots.refreshed(session, serial)
        return False
    with slots.busy():
        session.stop()
        # As at the slot's start: a child that cannot start now is started again for the next job.
        try:
            session.start()
        except OSError:
            session.stop()
            return False
    slots.refreshed(session, serial)
    return True


def slot_step(store, settings, session, slots, stopped=None):
    """One poll of a slot: a job when one can be taken; otherwise, on an idle poll, an engine started ahead of a run
    (`warm_ahead`) or a fresh child after one (`refresh_idle`). Returns whether the slot did any; jobs always come
    first."""
    with slots.busy():
        if process_one(store, settings, session, slots.count, slots.warming, slots.enough_warm, slots.being_warmed):
            return True
    return warm_ahead(store, settings, session, slots, stopped) or refresh_idle(session, slots)


def unless_disk_full(store, step, *given):
    """`step`, or False when the database could not write because the disk is full. The worker does not end then: it goes on
    asking, and takes up the jobs when there is room again."""
    try:
        return step(*given)
    except Exception as error:
        if not ended_by_full_disk(store, error):
            raise
        return False


def start_slots(store, settings, stopped, poll_seconds=0.25):
    """Run `settings.worker_concurrency` slots, each with its own analysis session (#317 A1, requirement SP-05).

    Each slot claims a job when one waits and fewer than the configured number run (Store.claim), so jobs of several
    fields run at once and other jobs go first. An idle slot may start an engine ahead of a run (`warm_ahead`) or,
    after one, replace a child without an engine that is bound to another workspace with a fresh one
    (`refresh_idle`). A
    slot's unexpected error stops every slot: the caller re-raises it, as the single loop did. What fails while an import is
    read ends neither (imports.py). Returns the threads and the list that receives an error.
    """
    import threading

    from .supervision import AnalysisSession

    capacity = settings.worker_concurrency
    failures = []
    slots = Slots(capacity)

    def slot():
        session = AnalysisSession()
        slots.sessions.append(session)
        try:
            # The session imports the analysis code now, so the first job does not wait for it. A child that cannot
            # start now is started again for the first job, whose failure stays that job's own, as with one-shot
            # children.
            try:
                session.start()
            except OSError:
                session.stop()
            while not stopped.is_set():
                if not unless_disk_full(store, slot_step, store, settings, session, slots, stopped):
                    stopped.wait(poll_seconds)
        except BaseException as error:
            failures.append(error)
            stopped.set()
        finally:
            session.stop()

    def read_imports():
        from .imports import import_loop

        try:
            import_loop(store, settings, stopped)
        except BaseException as error:
            failures.append(error)
            stopped.set()

    threads = [threading.Thread(target=slot, daemon=True, name=f"cytellect-slot-{index}") for index in range(capacity)]
    threads.append(threading.Thread(target=read_imports, daemon=True, name="cytellect-imports"))
    for thread in threads:
        thread.start()
    return threads, failures


def _delete_folder(path) -> bool:
    """Delete a folder with what is in it; False when there is none. What another cleanup deletes first is not missed."""
    def failed(_function, _path, error):
        if not isinstance(error, FileNotFoundError):
            raise error

    if not path.exists():
        return False
    shutil.rmtree(path, onexc=failed)
    return True


def purge_workspace(store, wid) -> bool:
    """Remove a deleted or expired workspace: its folders, then its rows. Returns whether its folder was there.

    The files go between two transactions, never inside one. The first closes the workspace, so that no request revives
    it, and reads which folders are its own. The second removes the rows and empties the title: an empty title marks a
    finished purge. A purge that stops in between keeps the title and the rows, and the next cleanup starts it again.
    """
    with store.transaction() as conn:
        now = store.now(conn)
        record = conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().first()
        if record is None or store.workspace_is_live(record, now):
            return False
        if conn.execute(select(jobs.c.id).where(jobs.c.workspace_id == wid, jobs.c.lease_until > now)).first():
            return False  # Its worker still writes, and stops at its next heartbeat.
        conn.execute(update(workspaces).where(workspaces.c.id == wid).values(deleted=True))
        results = [value for table in (revisions, jobs) for value in conn.execute(
            select(table.c.result_dir).where(table.c.workspace_id == wid)).scalars() if value]
        runs = set(conn.execute(select(attempts.c.id).where(attempts.c.workspace_id == wid)).scalars())
    for value in results:
        # Results of the first versions; since then a result is part of its attempt (runs).
        target = store.safe_path(value)
        if target != store.root and target.parts[len(store.root.parts)] in {"artifacts", "results"}:
            _delete_folder(target)
    existed = _delete_folder(store.safe_path("workspaces", wid))
    for attempt in runs:
        _delete_folder(store.safe_path("runs", attempt))
    with store.transaction() as conn:
        if set(conn.execute(select(attempts.c.id).where(attempts.c.workspace_id == wid)).scalars()) - runs:
            return existed  # An attempt recorded meanwhile: its row is needed to find its folder next time.
        for table in WORKSPACE_ROWS:
            conn.execute(delete(table).where(table.c.workspace_id == wid))
        conn.execute(update(workspaces).where(workspaces.c.id == wid)
                     .values(deleted=True, title="", bytes=0, active_revision=None))
    return existed


def _returned_after_purge(store) -> list[str]:
    """Purged workspaces that hold something again. A request that had passed its checks before the deletion can end
    after the purge: an upload leaves a folder, a request that failed leaves its row. (purge_workspace refuses one that
    is alive, whatever its title.)"""
    folder = store.safe_path("workspaces")
    folders = {path.name for path in folder.iterdir()} if folder.is_dir() else set()
    with store.read() as conn:
        purged = select(workspaces.c.id).where(workspaces.c.title == "")
        found = folders & set(conn.execute(purged).scalars())
        for table in WORKSPACE_ROWS:
            found.update(conn.execute(
                select(table.c.workspace_id).where(table.c.workspace_id.in_(purged)).distinct()).scalars())
    return sorted(found)


def cleanup(store):
    now = time.time()
    due: list[str] = []
    if now >= getattr(store, "_scratch_recovery_after", 0):
        from cytellect_analysis.temporary_storage import reap_owned_temporaries
        store._scratch_recovery_after = now + 60
        try:
            # Live engine owners hold OS locks. Finished/crashed jobs leave only
            # creation journals; original inputs and result trees have none.
            reap_owned_temporaries(store.safe_path("runs"), recursive=True)
        except (OSError, ValueError):
            pass
        # A warm descriptor (settings, the proposal token included) left by a worker that stopped while warming
        # ahead (#317 SP-10); a live one is removed by its slot once the child has read it, or at the latest after
        # WARM_AHEAD_SECONDS.
        try:
            for descriptor in store.safe_path("runs").glob(".warm-*.json"):
                if descriptor.stat().st_mtime < now - 5 * WARM_AHEAD_SECONDS:
                    descriptor.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
        from .imports import forget_attempts
        try:
            forget_attempts(store)
        except (OSError, ValueError):
            pass
        # Inspection copies of a process that stopped mid-inspection belong to no workspace (#284 W4).
        from cytellect_api.intake import remove_stale_intake
        remove_stale_intake(store, now)
        due += _returned_after_purge(store)
    ended = sessions.c.revoked.is_(True) | (sessions.c.expires <= now)
    with store.read() as conn:
        due += conn.execute(select(workspaces.c.id).where(
            workspaces.c.deleted.is_(True) | store.workspace_expired_filter(now), workspaces.c.title != "")).scalars()
        sessions_ended = conn.execute(select(sessions.c.digest).where(ended).limit(1)).first() is not None
    removed, failed = 0, None
    for wid in due:
        try:
            removed += purge_workspace(store, wid)
        except (OSError, ValueError) as error:
            failed = failed or error  # A file in use (Windows), a path that is refused: the others go on.
    if sessions_ended:
        with store.transaction() as conn:
            conn.execute(delete(sessions).where(ended))
    if failed is not None:
        raise failed
    return {"workspaces_removed": removed}


def main():
    import threading

    parser = argparse.ArgumentParser(prog="cytellect-worker")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=0.25)
    args = parser.parse_args()
    options.enabled()  # A misspelt name stops the start, not the first analysis.
    settings = Settings.from_env()
    if settings.database_url:
        # The Web service hands its jobs one by one to containers with a database of their own. This loop writes the settings
        # to a file for each job and compares the time of a lease with this computer's clock.
        parser.error("CYTELLECT_DATABASE_URL is set: the worker uses the database in its data folder")
    store = Store.open(settings)
    if args.once:
        cleanup(store)
        process_one(store, settings)
        return
    stopped = threading.Event()
    threads, failures = start_slots(store, settings, stopped, max(args.poll_seconds, 0.05))
    try:
        while not stopped.is_set():
            unless_disk_full(store, cleanup, store)
            stopped.wait(2)
    finally:
        stopped.set()
        for thread in threads:
            thread.join(timeout=30)
    if failures:
        raise failures[0]


if __name__ == "__main__":
    main()
