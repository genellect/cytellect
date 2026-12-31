"""Assemble explicit saved field results into an unreviewed immutable cohort."""
import hashlib
import json
import time
from collections import Counter
from collections.abc import Iterator
from copy import deepcopy
from itertools import batched
from typing import Annotated, Literal

from cytellect_analysis.compartment_review import (
    assert_complete_compartments,
    comparable_region_recipe,
    recipe_of_field,
)
from cytellect_analysis.experiment_design import parse_design
from cytellect_analysis.experiment_layout import ExperimentLayout, field_metadata
from cytellect_analysis.experiment_strata import CohortStratum, Digest64, check_cohort_stratum, design_sha256
from cytellect_analysis.images import sha256
from cytellect_analysis.one_colour import (
    Image,
    channels_of,
    colours_of,
    common_nuclear,
    nuclear_channel,
    nuclei_in,
)
from cytellect_analysis.region_contracts import (
    RegionAnalysisRequest,
    RegionFieldMetadata,
    region_report_from_json,
    region_request_config,
    validate_region_report_policy,
)
from cytellect_analysis.region_metadata import current_annotations, image_content
from cytellect_analysis.regions import Id, RegionModel
from fastapi import Depends, HTTPException
from pydantic import Field, model_validator
from sqlalchemy import Text, cast, select, update

from .acquisition import read_missing_records
from .analysis_spec import saved_experiment
from .channel_assignments import apply_channel_assignments, effective_assignments
from .db import (
    fields,
    jobs,
    revisions,
    row_order,
    rows_by_id,
    uid,
    workspace_selections,
    workspaces,
)
from .files import STORAGE_FAULTS
from .regions import is_region
from .request_body import Checked
from .results import require_result, result_file
from .run_recipes import nuclear_recipe_of_way
from .storage import read_json
from .workspace_selection import WorkspaceSelection, assert_selection

SOURCES_AT_ONCE = 16  # whose files are fetched together


class CohortSource(RegionModel):
    field_id: Id
    revision_id: Id


class RegionCohortRequest(RegionModel):
    sources: Annotated[list[CohortSource], Field(min_length=1)]
    # Absent: the groups and experiments of the workspace's saved experiment design 2.0.0, which ``experiment_sha256`` names:
    # the one that the kept figure was shown with.
    metadata: Annotated[dict[Id, RegionFieldMetadata], Field(min_length=1)] | None = None
    experiment_sha256: Digest64 | None = None
    expected_active_revision_id: Id | None
    workspace_selection: WorkspaceSelection | None = None
    # Unresolved-nucleoli policy (Q-05): nuclei without an established nucleolus stay as missing;
    # the review then confirms the per-field list. Absent: every parent must be resolved, as before.
    compartment_missing: Literal["unresolved-as-missing/1.0.0"] | None = None
    # Experiment design 1.1.0: the one declared stratum this cohort holds (required for such a design).
    stratum: CohortStratum | None = None

    @model_validator(mode="after")
    def complete_metadata(self):
        ids = [source.field_id for source in self.sources]
        if len(set(ids)) != len(ids) or (self.metadata is None) == (self.experiment_sha256 is None) or (
                self.metadata is not None and set(ids) != set(self.metadata)):
            raise ValueError("cohort_field_metadata_mismatch")
        return self


def image_identity(info):
    """Confirmation evidence, the pixel size and the record read from the file may evolve; pixels may not. What a channel without a stain is
    called says nothing of its pixels, and results of an earlier version call it by its ID."""
    return {**image_content(info), "channels": [{key: value for key, value in channel.items()
                                  if key not in ("identity_source", "identity_confirmed") and not (key == "label" and channel.get("stain") is None)}
                                 for channel in info["channels"]]}


def nuclei_shown(config, fid) -> str | None:
    """The channel that shows the nuclei of an image: that of its recipe, or, where the regions were drawn, the one with that role."""
    roles = effective_assignments(config["channel_assignments"], fid)["assignments"] if config.get("channel_assignments") else []
    return nuclei_in(config, fid) or next((entry["channel_id"] for entry in roles if entry["role"] == "nuclear"), None)


def one_definition(images: list[Image], defining: dict[str, str | None]) -> bool:
    """Whether the regions of a set of images are one definition. The nuclei are what each image shows them with: DAPI in one and Hoechst in
    another, whatever ID that has there. Regions that another stain defines (nucleoli by NCL) need one stain in all of them, as far as it has a name. What the
    other colours are is asked where they are read: a result holds the images that have its stain (one_colour.py)."""
    if len({image.mode for image in images}) > 1:
        return False
    return sum(any(own == defining.get(fid) for fid, own in colour.ids.items()) for colour in colours_of(images) if colour.name is not None) < 2


def read_ahead(store, wid: str, sources: list[CohortSource], known: dict[str, dict]) -> Iterator[CohortSource]:
    """The sources in their order, with the reports of some of them fetched together before the first of these is looked at."""
    place = {source: row["result_dir"] for source in (item.revision_id for item in sources)
             if (row := known.get(source)) and row["workspace_id"] == wid and row["result_dir"]}
    store.files.ask_ahead(place.values())
    for some in batched(sources, SOURCES_AT_ONCE):
        store.files.bring((place[source.revision_id], name) for source in some if source.revision_id in place
                          for name in ("measurements.json", "provenance.json"))
        yield from some


def images_of(order: list[str], snapshot: dict, nuclei: dict[str, str | None]) -> list[Image]:
    return [Image(fid, channels_of(snapshot[fid]["image_info"]), nuclei[fid], snapshot[fid]["image_info"].get("input_mode", "native")) for fid in order]


def how_shown(order: list[str], nuclei: dict[str, str | None], recipe: dict | None) -> dict:
    """What a set of results says of its images for their colours (one_colour.py): their order on the screen, and the channels that show
    the nuclei where they are not the one of the recipe."""
    usual = nuclear_channel(recipe) if recipe else None
    return {**({"image_order": order} if len(order) > 1 else {}),
            **({"nuclear_channels": {fid: channel for fid, channel in nuclei.items() if channel is not None and channel != usual}} if len({*nuclei.values()}) > 1 else {})}


def register_region_cohort_routes(api, store, owner, workspace, revision, queue):
    Owner = Annotated[str, Depends(owner)]

    @api.get("/v1/revisions/{rid}/workspace-selection", response_model=WorkspaceSelection)
    def saved_selection(rid: str, who: Owner):
        saved = revision(rid, who)
        adoption = saved["config"].get("workspace_selection")
        if not adoption:
            raise HTTPException(404, "workspace_selection_not_found")
        return adoption

    @api.post("/v1/workspaces/{wid}/region-cohorts", status_code=202)
    def assemble(wid: str, body: Checked[RegionCohortRequest], who: Owner):
        workspace(wid, who)
        read_missing_records(store, wid)
        registered = {row["id"]: row for row in store.rows(fields, workspace_id=wid)}
        ids = {source.field_id for source in body.sources}
        adoption = body.workspace_selection.model_dump(mode="json") if body.workspace_selection else None
        excluded_ids = {entry["field_id"] for entry in adoption["entries"] if entry["exclusion_reason"] and entry["field_id"]} if adoption else set()
        # An image that never became a field (rejected or interrupted upload) is technical missing data: the saved
        # selection keeps its row and the n breakdown counts it, and it never blocks a comparison (#284 decision 2).
        with store.read() as conn:
            design = saved_experiment(conn, wid)
        metadata, left_out = body.metadata, None
        if metadata is None:
            layout = parse_design(design) if design is not None else None
            if not isinstance(layout, ExperimentLayout):
                raise HTTPException(422, "cohort_field_metadata_mismatch")
            if design_sha256(layout) != body.experiment_sha256:
                raise HTTPException(409, "cohort_experiment_changed")
            away = excluded_ids & registered.keys()
            places = field_metadata(layout, ids | away)  # also those that the design does not name yet
            # The legend and Methods say what the researcher left out: of which experiment or group, as far as it is known.
            left_out = [{"field_id": fid, "condition": own.condition, "experimental_unit": own.experimental_unit, "pair": own.pair}
                        for fid in sorted(away) if (own := places[fid])]
            metadata = {fid: places[fid] for fid in ids}
        try:
            reasons = {entry["field_id"]: entry["exclusion_reason"] for entry in (adoption or {}).get("entries", [])
                       if entry["field_id"] and entry["exclusion_reason"]}
            stratum = check_cohort_stratum(design, body.stratum, ids, excluded_ids,
                                           {fid: value.model_dump(mode="json") for fid, value in metadata.items()},
                                           exclusion_reasons=reasons, registered_ids=set(registered))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        # A stratified cohort holds exactly one declared stratum; otherwise every workspace field, as before.
        scope = set(stratum["field_ids"]) if stratum else set(registered)
        if adoption:
            included = {entry["field_id"]: entry["revision_id"] for entry in adoption["entries"]
                        if not entry["exclusion_reason"] and entry["field_id"] in scope}
            if included != {source.field_id: source.revision_id for source in body.sources}:
                raise HTTPException(409, "workspace_selection_incomplete")
        if (ids | (excluded_ids & scope) != scope or not scope <= set(registered) or ids & excluded_ids
                or any(not is_region(registered[fid]) for fid in scope)):
            raise HTTPException(409, "cohort_all_workspace_fields_required")
        snapshot, pins, source_records, backgrounds = {}, {}, {}, {}
        exclusions: list[dict] = []
        recipes: dict[str, dict] = {}
        nuclei: dict[str, str | None] = {}  # the channel that shows them
        recipe = policy = None
        with store.read() as conn:
            known = rows_by_id(conn, revisions, [source.revision_id for source in body.sources])
        with store.files.known():
            for source in read_ahead(store, wid, sorted(body.sources, key=lambda item: item.field_id), known):
                saved = known.get(source.revision_id)
                if not saved or saved["workspace_id"] != wid or not is_region(saved):
                    raise HTTPException(404, "revision_not_found")
                require_result(store, saved)
                config = saved["config"]
                fid = source.field_id
                if fid not in config.get("field_snapshot", {}):
                    raise HTTPException(409, "cohort_source_field_missing")
                if recipe is not None and (comparable_region_recipe(config["recipe"]) != comparable_region_recipe(recipe) or config.get("measurement") != policy):
                    raise HTTPException(409, "cohort_recipe_mismatch")
                # A source can be such a set itself: then its recipe names the way of most of its fields, and this one's stands beside it.
                way = (config.get("nuclear_scales") or {}).get(fid)
                recipes[fid] = nuclear_recipe_of_way(config["recipe"], way) if way else config["recipe"]
                shown = nuclei_shown(config, fid)
                nuclei[fid], recipes[fid] = shown, recipe_of_field(recipes[fid], shown)
                recipe, policy = recipes[fid], config.get("measurement")
                try:
                    report_file = result_file(store, saved, "measurements.json")
                    report = read_json(report_file)
                    validate_region_report_policy(region_report_from_json(json.dumps(report)), config)
                    provenance_file = (result_file(store, saved, "provenance.json")
                                       if config["recipe"].get("source") == "fiji_nuclear_compartment" else None)
                    provenance = read_json(provenance_file) if provenance_file is not None else None
                except STORAGE_FAULTS:
                    raise
                except (ValueError, OSError):
                    raise HTTPException(409, "cohort_source_invalid") from None
                if provenance is not None:
                    # A nucleus whose nucleolus was not found (or not resolved) leaves the compartment
                    # incomplete; the researcher has to see which condition blocks the statistics.
                    try:
                        assert_complete_compartments(config, report, provenance, [fid], policy=body.compartment_missing)
                    except ValueError as exc:
                        # Under the policy a state that cannot be kept as missing keeps its own reason.
                        raise HTTPException(409, str(exc) if body.compartment_missing else "cohort_compartments_unresolved") from None
                if fid not in report["field_tables"] or fid not in report["field_masks"]:
                    raise HTTPException(409, "cohort_source_field_not_measured")
                original = config["field_snapshot"][fid]
                registered_source = apply_channel_assignments(store, wid, [registered[fid]],
                    assignment_snapshot=config.get("channel_assignments", {"version": 0, "assignments": []}))[0]
                if image_identity(original["image_info"]) != image_identity(registered_source["image_info"]):
                    raise HTTPException(409, "cohort_source_image_changed")
                mask = report["field_masks"][fid]
                pins[fid] = {"revision_id": saved["id"], "mask_revision_id": mask["mask_revision_id"],
                             "mask_sha256": mask["mask_sha256"], "report_sha256": sha256(report_file),
                             "provenance_sha256": sha256(provenance_file or result_file(store, saved, "provenance.json"))}
                source_records[saved["id"]] = saved
                # The statistics use the field's current pixel size and acquisition record (genellect/cytellect#337).
                snapshot[fid] = {**deepcopy(original), "image_info": current_annotations(original["image_info"], registered[fid]["image_info"]),
                                 "metadata": metadata[fid].model_dump(mode="json")}
                exclusions.extend(item for item in config.get("exclusions", []) if item["field_id"] == fid)
                if fid in config.get("backgrounds", {}):
                    backgrounds[fid] = deepcopy(config["backgrounds"][fid])
        order = [fid for fid in registered if fid in snapshot]
        images = images_of(order, snapshot, nuclei)
        defining = {fid: None if (by := value.get("defining_channel_id")) == nuclear_channel(value) else by for fid, value in recipes.items()}
        if not one_definition(images, defining):
            raise HTTPException(409, "cohort_channel_identity_mismatch")
        # An analysis keeps one way of sizing its nuclei (workspace_runs.nuclear_scale_of). A set that holds several all the
        # same is recorded with the recipe of the way that most of its fields have, and names the way of every field.
        ways = {fid: value["detection_scale"] for fid, value in recipes.items() if value.get("detection_scale")}
        counts = Counter(ways.values())
        if len(counts) > 1:
            common = max(counts, key=lambda way: (counts[way], way))
            recipe = next(recipes[fid] for fid in ways if ways[fid] == common)
        # Its recipe names the channel that shows the nuclei in most of the images, and the set those of the others.
        most = common_nuclear(images)
        if recipe and most is not None:
            recipe = recipe_of_field(recipe, most)
        # What one image has only by the researcher's word cannot be said to stand in all files.
        if recipe and any(value.get("nuclear_role_source") == "user_selected_role" for value in recipes.values()):
            recipe = {**recipe, "nuclear_role_source": "user_selected_role"}
        if recipe and recipe.get("nucleus_diameter_px") is not None:
            recipe = {**recipe, "nucleus_diameter_px": None}  # Given for a field; its provenance keeps it.
        request = RegionAnalysisRequest.model_validate({"field_ids": sorted(ids), "recipe": recipe, "measurement": policy,
                                                       "backgrounds": backgrounds, "exclusions": exclusions})
        config = {**region_request_config(request), "analysis_kind": "region-2d",
                  "field_snapshot": snapshot, "cohort_sources": pins,
                  "cohort_version": "1.0.0" if policy == {"version": "1.1.0", "mode": "raw_intensity"} else "1.1.0"}
        if len(counts) > 1:
            config["nuclear_scales"] = ways
        config.update(how_shown(order, nuclei, recipe))
        if adoption:
            config["workspace_selection"] = adoption
        if left_out is not None:
            config["left_out"] = left_out
        if body.compartment_missing is not None:
            config["compartment_missing"] = body.compartment_missing
        if stratum is not None:
            config["stratum"] = stratum
        fingerprint = hashlib.sha256(json.dumps(config, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        config["cohort_request_sha256"] = fingerprint
        with store.transaction() as conn:
            live = conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().one()
            if not store.workspace_is_live(live) or live["owner"] != who:
                raise HTTPException(404, "workspace_not_found")
            if adoption:
                assert_selection(conn, wid, adoption)
            elif conn.execute(select(workspace_selections.c.workspace_id).where(workspace_selections.c.workspace_id == wid)).first():
                raise HTTPException(409, "workspace_selection_required")
            # Same request after response loss can recover its queued/completed job.
            # The fingerprint is searched for as text: PostgreSQL does not look into a document that holds a NUL character.
            existing = [item for item in conn.execute(select(revisions.c.id, revisions.c.config).where(
                revisions.c.workspace_id == wid, revisions.c.state.in_(["queued", "running", "succeeded"]),
                cast(revisions.c.config, Text).contains(fingerprint)).order_by(*row_order(revisions))).mappings()
                if item["config"].get("cohort_request_sha256") == fingerprint]
            for item in existing:
                if (not item["config"].get("reuse_revision")
                        and live["active_revision"] in (body.expected_active_revision_id, item["id"])):
                    job = conn.execute(select(jobs).where(jobs.c.revision_id == item["id"], jobs.c.kind == "analysis")
                                       .order_by(*row_order(jobs))).mappings().first()
                    if job:
                        return {"revision_id": item["id"], "job_id": job["id"]}
            if live["active_revision"] != body.expected_active_revision_id:
                raise HTTPException(409, "stale_revision")
            present = set(conn.execute(select(fields.c.id).where(fields.c.workspace_id == wid)).scalars())
            if (not scope <= present) if stratum else present != ids | excluded_ids:
                raise HTTPException(409, "cohort_all_workspace_fields_required")
            # The saved design must still be the one the stratum was read from.
            current = saved_experiment(conn, wid)
            if stratum is not None and (current is None or design_sha256(current) != stratum["design_sha256"]):
                raise HTTPException(409, "cohort_stratum_design_changed")
            if body.metadata is None and current != design:
                raise HTTPException(409, "cohort_experiment_changed")
            # Recheck immutable source identity under the same write lock as enqueue.
            unchanged = rows_by_id(conn, revisions, source_records)
            for sid, expected in source_records.items():
                current = unchanged.get(sid)
                if (not current or current["workspace_id"] != wid or current["state"] != "succeeded"
                        or current["result_dir"] != expected["result_dir"] or current["config"] != expected["config"]):
                    raise HTTPException(409, "cohort_source_changed")
            rid = uid()
            conn.execute(revisions.insert().values(id=rid, workspace_id=wid, parent_id=live["active_revision"],
                         config=config, state="queued", reviewed=False, created=time.time()))
            jid = queue(conn, wid, rid, "analysis", {}, config)
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(active_revision=rid))
        return {"revision_id": rid, "job_id": jid}
