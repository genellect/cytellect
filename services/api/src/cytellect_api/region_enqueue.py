"""Shared validated region submission for HTTP and persistent workspace orchestration."""
import time
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import dataclass

from cytellect_analysis.engine import nuclear_detection_shape
from cytellect_analysis.masks import polygon_mask
from cytellect_analysis.region_contracts import (
    RegionCellposeRecipe,
    RegionCompartmentRecipe,
    RegionImageInfo,
    region_request_config,
    validate_nuclear_role_evidence,
)
from cytellect_analysis.region_metadata import channel_pixel_identity, image_content
from cytellect_analysis.region_policy import RawIntensityPolicy
from fastapi import HTTPException
from sqlalchemy import select, update

from .channel_assignments import (
    apply_channel_assignments,
    assignments_at,
    assignments_of,
    effective_assignments,
    validate_assigned_roles,
    with_nuclear,
)
from .db import (
    DIRECT_JOBS_WAITING,
    FIELD_ORDER,
    add_job,
    direct_jobs_waiting,
    field_snapshot,
    fields,
    revisions,
    rows_by_id,
    uid,
    workspaces,
)
from .mask_dependencies import can_rebind_compartment
from .outcomes import outcome_of
from .planning import bind_revision_plan, inherit_plan_resolution


def enqueue_region_job(conn, settings, wid, rid, run_step=None, config=None):
    """Queue an analysis job. A direct request is refused while ten other direct jobs wait (`direct_jobs_waiting`); a
    step of a workspace run is not refused and does not count (#317 A1): the cap would otherwise order a run by stage
    instead of by field, and refuse the researcher's own requests while a run is under way. `advance_workspace_runs`
    bounds the queued run steps (`run_step_limits`). `run_step` records the step's position for the claim order, `config` is
    that of the revision."""
    if run_step is None and direct_jobs_waiting(conn, wid) >= DIRECT_JOBS_WAITING:
        raise HTTPException(429, "queue_full")
    jid = add_job(conn, settings, wid, rid, "analysis", {"run_step": run_step} if run_step is not None else {}, config)
    if settings.workspace_retention_mode == "ttl":
        conn.execute(update(workspaces).where(workspaces.c.id == wid).values(expires=time.time() + settings.retention_seconds))
    return jid


# In which version a revision measures raw values, and in which fields (raw_version_of); None for one that holds no such values of its
# own. What a revision was asked for never changes, so each is read once.
RAW_VERSIONS_KEPT = 50_000
_raw_versions: dict[str, tuple[str, tuple[str, ...]] | None] = {}


def raw_version_of(conn, wid):
    """The version in which this analysis measures raw values (region_policy.RawIntensityPolicy); None while it holds none.

    As for the way in which nuclei are sized (workspace_runs.nuclear_scale_of): images added to an analysis are measured as those
    that it holds, and a newer version is used from the next analysis on. Where several were used all the same, it is the one of
    most fields; of equals, the one used last. Comparison sets only repeat the revisions of their fields."""
    own = conn.execute(select(revisions.c.id, revisions.c.created).where(
        revisions.c.workspace_id == wid, revisions.c.state.in_(["queued", "running", "succeeded"]))).all()
    unread = [rid for rid, _ in own if rid not in _raw_versions]
    if len(_raw_versions) + len(unread) > RAW_VERSIONS_KEPT:
        _raw_versions.clear()
        unread = [rid for rid, _ in own]
    for start in range(0, len(unread), 50):
        for rid, row in rows_by_id(conn, revisions, unread[start:start + 50], revisions.c.config).items():
            config, measurement = row["config"], row["config"].get("measurement") or {}
            raw = config.get("cohort_sources") is None and measurement.get("mode") == "raw_intensity"
            _raw_versions[rid] = (measurement["version"], tuple(config.get("field_ids") or ())) if raw else None
    fields_of: dict[str, set] = {}
    last: dict[str, float] = {}
    for rid, created in own:
        if measured := _raw_versions[rid]:
            version, field_ids = measured
            fields_of.setdefault(version, set()).update(field_ids)
            last[version] = max(created, last.get(version, created))
    return max(fields_of, key=lambda version: (len(fields_of[version]), last[version], version), default=None)


def validate_region_request(store, body, selected, reused_masks=()):
    ids = {f["id"] for f in selected}
    if not ids:
        raise HTTPException(422, "images_required")
    if set(body.backgrounds) - ids or any(e.field_id not in ids for e in body.exclusions):
        raise HTTPException(422, "unknown_region_field")
    excluded = {e.field_id for e in body.exclusions if e.region_id is None}
    for f in selected:
        info = RegionImageInfo.model_validate(f["image_info"])
        try:
            validate_nuclear_role_evidence(body.recipe, info)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        channels = {c.channel_id for c in info.channels}
        if body.recipe.defining_channel_id is not None and body.recipe.defining_channel_id not in channels:
            raise HTTPException(422, "unknown_defining_channel")
        if body.recipe.source == "imported" and info.labels_array is None:
            raise HTTPException(422, "region_labels_required")
        if body.recipe.source == "manual" and info.labels_array is not None:
            raise HTTPException(422, "manual_region_source_requires_no_imported_labels")
        if isinstance(body.recipe, RegionCompartmentRecipe) or (isinstance(body.recipe, RegionCellposeRecipe) and body.recipe.nuclear_revision_id is not None):
            source = store.one(revisions, id=body.recipe.nuclear_revision_id)
            if (not source or source["workspace_id"] != f["workspace_id"] or source["state"] != "succeeded"
                    or not source["result_dir"] or source["config"].get("analysis_kind") != "region-2d"
                    or source["config"].get("recipe", {}).get("source") != "stardist_nuclear"
                    or source["config"]["recipe"].get("defining_channel_id") != body.recipe.nuclear_channel_id):
                raise HTTPException(422, "compartment_nuclear_source_invalid")
            original = source["config"].get("field_snapshot", {}).get(f["id"])
            if original is None or image_content(original["image_info"]) != image_content(f["image_info"]):
                raise HTTPException(422, "compartment_source_image_mismatch")
            outcome = outcome_of(store, source)
            if outcome is None or f["id"] not in outcome["measured"] or f["id"] not in outcome["masks"]:
                raise HTTPException(422, "compartment_nuclear_source_invalid")
        if body.recipe.source == "fiji_positive_regions" and info.labels_array is not None:
            raise HTTPException(422, "signal_source_requires_no_imported_labels")
        if body.recipe.source == "cellpose_cell" and info.labels_array is not None:
            raise HTTPException(422, "cellpose_source_requires_no_imported_labels")
        if body.recipe.source == "stardist_nuclear":
            if info.labels_array is not None:
                raise HTTPException(422, "nuclear_source_requires_no_imported_labels")
            if f["id"] not in reused_masks:
                # Only detection is bounded; saved labels and measurement
                # pixels retain the original coordinates and resolution.
                nuclear_detection_shape((info.shape[0], info.shape[1]))
        if f["id"] in excluded:
            continue
        if body.measurement is not None:
            # The request model requires exactly {} for area-only; absence
            # of background is never converted into a zero-valued ROI.
            continue
        if any(channel.get("identity_confirmed") is not True for channel in f["image_info"]["channels"]):
            raise HTTPException(422, "confirmed_channels_required_for_corrected_protocol")
        backgrounds = body.backgrounds.get(f["id"], {})
        if set(backgrounds) != channels:
            raise HTTPException(422, "confirm_background_for_every_channel")
        for bg in backgrounds.values():
            polygon_mask(info.shape, bg.polygon)


@dataclass(frozen=True)
class RunContext:
    """What the steps of a run have in common, read once for all that are queued in one transaction."""
    workspace: dict
    assignments: dict
    fields: dict[str, dict]


def enqueue_region(store, settings, wid, body, *, conn=None, activate=True, run_step=None, proposed_nuclear=None, context=None):
    """Queue one analysis. `context`: read in the transaction of `conn`, whose lock keeps it as it is."""
    workspace_record = context.workspace if context else store.one(workspaces, id=wid)
    if not store.workspace_is_live(workspace_record):
        raise HTTPException(404, "workspace_not_found")
    if context:
        rows = [context.fields[fid] for fid in body.field_ids]
    elif body.field_ids is None:
        rows = store.rows(fields, workspace_id=wid)
    else:
        wanted = set(body.field_ids)
        with store.read() as read_conn:
            order = [fid for fid in read_conn.execute(select(fields.c.id).where(
                fields.c.workspace_id == wid).order_by(*FIELD_ORDER)).scalars() if fid in wanted]
            rows = list(rows_by_id(read_conn, fields, order).values())
    selected = [dict(f) for f in rows if f["image_info"].get("kind") == "region-2d"]
    if body.field_ids is not None and set(body.field_ids) - {f["id"] for f in selected}:
        raise HTTPException(422, "unknown_region_field")
    if context:
        assignment_snapshot = context.assignments
    else:
        with store.read() as read_conn:
            assignment_snapshot = assignments_at(read_conn, wid)
            # The steps of a run have it from build_run_request.
            if body.measurement is not None and body.measurement.mode == "raw_intensity" and (version := raw_version_of(conn or read_conn, wid)):
                body = body.model_copy(update={"measurement": RawIntensityPolicy(version=version, mode="raw_intensity")})
    for field in selected:
        # A candidate on a proposed stain (IN-05) is judged with it; what is saved stays the researcher's assignments.
        validate_assigned_roles(body.recipe, with_nuclear(effective_assignments(assignment_snapshot, field["id"]), proposed_nuclear))
    selected = apply_channel_assignments(store, wid, selected, assignment_snapshot=assignment_snapshot)
    parent = None
    reused_masks = ()
    annotation_updates = {}
    calibration_updates = {}
    if body.reuse_revision:
        parent = store.one(revisions, id=body.reuse_revision)
        if not parent or parent["state"] != "succeeded" or not parent["result_dir"]:
            raise HTTPException(409, "parent_revision_unavailable")
        if parent["workspace_id"] != wid:
            raise HTTPException(404, "revision_not_found")
        if not set(parent["config"]["field_ids"]).issubset({f["id"] for f in selected}):
            raise HTTPException(409, "batch_must_include_reused_fields")
        if (parent["config"]["recipe"] != body.recipe.model_dump(mode="json")
                and not can_rebind_compartment(store, parent["config"]["recipe"], body.recipe.model_dump(mode="json"),
                                               wid, [f["id"] for f in selected])):
            raise HTTPException(409, "batch_reuse_requires_unchanged_recipe")
        # Experimental metadata is versioned in snapshots, not rewritten on
        # the original upload row. Expanding a trial retains its adopted data.
        previous = parent["config"]["field_snapshot"]
        def same_channels(current, prior):
            if current == prior:
                return True
            if [channel_pixel_identity(channel) for channel in current] == [channel_pixel_identity(channel) for channel in prior]:
                return True
            if not body.confirmed_channel_ids and not all(channel.get("identity_confirmed") is True for channel in prior):
                return False
            # A deliberate background save confirms identity evidence, not different pixels/stains.
            def identity(values):
                return [{key: value for key, value in channel.items() if key not in ("identity_confirmed", "identity_source")} for channel in values]
            return identity(current) == identity(prior)
        if any(f["id"] in previous and not same_channels(f["image_info"]["channels"], previous[f["id"]]["image_info"]["channels"]) for f in selected):
            raise HTTPException(409, "batch_reuse_channel_assignments_changed")
        revised_fields = []
        for field in selected:
            if field["id"] in previous:
                saved = deepcopy(previous[field["id"]])
                if saved["image_info"]["channels"] != field["image_info"]["channels"]:
                    saved["image_info"]["channels"] = deepcopy(field["image_info"]["channels"])
                    annotation_updates[field["id"]] = saved["image_info"]["channels"]
                if saved["image_info"].get("calibration") != field["image_info"].get("calibration"):
                    saved["image_info"]["calibration"] = deepcopy(field["image_info"]["calibration"])
                    calibration_updates[field["id"]] = saved["image_info"]["calibration"]
                revised_fields.append(saved)
            else:
                revised_fields.append(field)
        selected = revised_fields
        outcome = outcome_of(store, parent)
        if outcome is None or outcome.get("unreadable"):
            raise HTTPException(409, "parent_revision_unavailable")
        reused_masks = outcome["masks"]
    if body.confirmed_channel_ids:
        for field in selected:
            declared = {entry["channel_id"]: entry for entry in effective_assignments(assignment_snapshot, field["id"])["assignments"]}
            registered_ids = {channel["channel_id"] for channel in field["image_info"]["channels"]}
            field_backgrounds = body.backgrounds.get(field["id"], {})
            # Saving a polygon against an existing channel image confirms that
            # image/ROI association; it does not identify its unknown stain.
            if any(cid not in registered_ids or cid not in field_backgrounds
                   or not field_backgrounds[cid].confirmed
                   or declared.get(cid, {}).get("role") == "unused"
                   for cid in body.confirmed_channel_ids):
                raise HTTPException(422, "background_channel_identity_required")
            for channel in field["image_info"]["channels"]:
                if channel["channel_id"] in body.confirmed_channel_ids:
                    channel.pop("identity_source", None)
                    channel["identity_confirmed"] = True
    validate_region_request(store, body, selected, reused_masks)
    rid = uid()
    config = {**region_request_config(body), "analysis_kind": "region-2d",
              "field_ids": [f["id"] for f in selected], "field_snapshot": {f["id"]: field_snapshot(f) for f in selected}}
    if assignment_snapshot["version"]:
        config["channel_assignments"] = assignments_of(assignment_snapshot, config["field_ids"])
    if annotation_updates:
        assert parent is not None
        config["channel_annotation_edit"] = {"version": "1.0.0", "source_revision_id": parent["id"],
                                              "fields": annotation_updates}
    if calibration_updates:
        assert parent is not None
        config["calibration_edit"] = {"version": "1.0.0", "source_revision_id": parent["id"], "fields": calibration_updates}
    if parent is not None and parent["config"].get("nuclear_scales"):
        config["nuclear_scales"] = parent["config"]["nuclear_scales"]  # The way of every field of a mixed set stays named.
    if parent is not None:
        config.update({name: parent["config"][name] for name in ("nuclear_channels", "image_order") if parent["config"].get(name)})
    if parent is not None and "plan_resolution" not in body.model_fields_set:
        inherit_plan_resolution(config, parent["config"])
    bind_revision_plan(config, workspace_record.get("analysis_plan"),
                       parent_config=parent["config"] if parent is not None else None)
    with (store.transaction() if conn is None else nullcontext(conn)) as conn:
        if context is None and assignments_at(conn, wid) != assignment_snapshot:
            raise HTTPException(409, "channel_assignments_changed")
        w = context.workspace if context else conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().one()
        if activate and parent is not None and w["active_revision"] != parent["id"]:
            raise HTTPException(409, "stale_revision")
        jid = enqueue_region_job(conn, settings, wid, rid, run_step, config)
        conn.execute(revisions.insert().values(id=rid, workspace_id=wid, parent_id=w["active_revision"],
                     config=config, state="queued", reviewed=False, created=time.time()))
        if activate:
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(active_revision=rid))
    return {"revision_id": rid, "job_id": jid}
