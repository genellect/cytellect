"""Generic region jobs using the shared original-pixel measurement protocol.

HTTP ownership/CAS and fenced publication belong to the existing API/supervisor.
This worker independently validates snapshots and source files before measuring.
"""
from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from contextlib import suppress
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache, partial
from pathlib import Path

import numpy as np
from cytellect_analysis.cellpose_engine import detect_cellpose
from cytellect_analysis.compartment_engine import detect_compartments, nucleoplasm_from_adopted_nucleoli
from cytellect_analysis.compartment_review import comparable_region_recipe, recipe_in
from cytellect_analysis.compartment_summary import compartment_regions, compartment_summary
from cytellect_analysis.detector_units import for_the_copy, levels, of_the_image, recorded, sees_the_image
from cytellect_analysis.engine import ONE_RUN_FIELD_SIDE, detect_nuclei, needs_tiles, stop_kept_engine
from cytellect_analysis.field_bands import in_bands, label_areas, let_go, on_disk, save_plane
from cytellect_analysis.images import sha256
from cytellect_analysis.masks import (
    apply_compartment_edit,
    apply_label_edit,
    label_pairs,
    polygon_mask,
    validate_label_array,
    without_labels,
)
from cytellect_analysis.nuclear_detection import detect_sized_field, detect_sized_nuclei
from cytellect_analysis.nuclear_scale import automatic_detection_max_side, estimate_nuclear_diameter
from cytellect_analysis.options import fast
from cytellect_analysis.pixel_values import detector_copy, is_plane
from cytellect_analysis.plan_adoption import validate_revision_plan
from cytellect_analysis.region_contracts import (
    AdoptedNuclearRecipe,
    AutoScaledNuclearRecipe,
    RegionAnalysisRequest,
    RegionCellposeRecipe,
    RegionCompartmentRecipe,
    RegionFieldMetadata,
    RegionImageInfo,
    RegionMaskEdit,
    RegionNuclearRecipe,
    RegionSignalRecipe,
    RegionStoredFile,
    ScaledNuclearRecipe,
    SizedNuclearRecipe,
    region_report_from_json,
    scientific_specification,
    validate_nuclear_role_evidence,
    validate_region_report_policy,
)
from cytellect_analysis.region_corrections import Unchanged, unchanged_regions
from cytellect_analysis.region_measurement_v2 import RegionMeasurementSpecType, measure_regions_versioned
from cytellect_analysis.region_metadata import channel_pixel_identity, image_content, validate_region_reuse
from cytellect_analysis.region_policy import finds_background, measurement_protocol
from cytellect_analysis.regions import _array_hash, plane_hash
from cytellect_analysis.saturation import limits_of, limits_of_unchanged
from cytellect_analysis.saved_files import statistics_files
from cytellect_analysis.saved_report import read_report
from cytellect_analysis.signal_engine import detect_positive_regions
from cytellect_api.capacity import ended_by_full_disk
from cytellect_api.db import jobs, revisions
from cytellect_api.files import STORAGE_FAULTS
from cytellect_api.mask_dependencies import can_rebind_compartment
from cytellect_api.observations import saved_without_observations
from cytellect_api.storage import read_json, write_json

from .kept_files import keep_file
from .leftovers import drop_planes
from .provenance import software_identity
from .report_files import checked_outlines, write_report, write_table

# Rows of a table (regions x colours) beside which the JVM of the detections, two gigabytes, may stay in memory; and what a row
# needs while the table of its field is made and written.
ROWS_BESIDE_THE_ENGINE, ROW_BYTES = 200_000, 2_300
REGION_FIELD_ERRORS = {
    "cellpose_adapter_missing", "cellpose_runtime_missing", "cellpose_model_missing",
    "cellpose_adapter_integrity_failed", "cellpose_model_integrity_failed", "cellpose_input_invalid",
    "cellpose_model_identity_mismatch", "cellpose_model_protocol_mismatch",
    "cellpose_inference_failed", "cellpose_inference_timeout", "cellpose_output_shape_invalid",
    "cellpose_gpu_unavailable", "cellpose_runtime_version_mismatch", "cellpose_memory_exhausted",
    "cellpose_remote_url_invalid", "cellpose_remote_rejected", "cellpose_remote_unreachable",
    "cellpose_remote_unavailable", "cellpose_remote_failed", "cellpose_remote_output_invalid",
    "cellpose_remote_version_mismatch", "cellpose_remote_input_too_large", "cellpose_remote_input_invalid",
    "cellpose_remote_gpu_required", "cellpose_remote_disabled", "cellpose_remote_quota_exceeded",
    "cellpose_remote_revoked", "cellpose_remote_auth_required",
    # In the Web service, whose detection and measurement run in two containers (cellpose_engine.ANSWERS).
    "cellpose_answer_recorded", "cellpose_answer_missing",
    "region_input_file_missing", "region_input_file_size_mismatch", "region_input_file_hash_mismatch",
    "region_source_array_invalid", "region_source_shape_or_dtype_invalid",
    "region_source_snapshot_missing", "region_source_snapshot_mismatch", "region_field_kind_mismatch",
    "region_imported_labels_required", "region_manual_source_has_imported_labels",
    "region_parent_mask_missing", "region_parent_mask_mismatch", "region_stale_mask_revision",
    "region_edit_requires_parent", "region_edit_set_mismatch", "region_unknown_excluded_object",
    "region_unknown_defining_channel", "region_channel_or_background_mapping_mismatch",
    "region_background_nonempty_boolean_shape_required", "region_background_overlaps_measured_regions",
    "acquisition_limit_inconsistent_with_source", "calibrated_region_area_unrepresentable",
    "region_plane_limit_exceeded", "invalid_label_array", "invalid_edit_labels", "unknown_label",
    "label_id_exhausted", "replace_requires_one_label", "overlap_requires_explicit_merge",
    "select_labels", "merge_requires_multiple_labels", "split_requires_one_label",
    "split_requires_partial_region", "invalid_polygon", "polygon_outside_image",
    "degenerate_polygon", "empty_polygon", "unsupported_label_operation",
    "nucleolus_outside_parent", "nucleoli_span_parents", "nucleoplasm_is_derived",
    "compartment_nucleolar_source_invalid", "compartment_nucleolar_mask_mismatch",
    "region_automatic_source_has_imported_labels", "region_parent_detector_provenance_invalid",
    "fiji_not_configured", "fiji_assets_unavailable", "fiji_artifact_hash_mismatch", "fiji_model_hash_mismatch",
    "fiji_bundled_jdk_unavailable", "fiji_detection_capacity_exceeded", "fiji_timeout",
    "fiji_process_unavailable", "fiji_execution_failed", "fiji_input_dimensions", "fiji_input_format",
    "fiji_invalid_output_labels", "fiji_invalid_output_provenance",
    "fiji_temporary_path_invalid", "fiji_temporary_path_too_long",
    "region_area_only_backgrounds_forbidden", "region_measurement_protocol_mismatch",
    "region_automatic_background_roi_conflict", "region_background_exclusion_invalid",
    "region_metric_not_measured", "region_rows_exceed_memory", "signal_threshold_indeterminate",
    "compartment_nuclear_source_invalid", "compartment_source_image_mismatch",
    "compartment_nuclear_mask_mismatch", "compartment_nuclear_source_excluded",
    "nuclear_recorded_stain_required", "unknown_defining_channel",
    "cohort_source_invalid", "cohort_source_changed", "cohort_source_field_not_measured",
}


def _stored(has: Callable[..., bool], find: Callable[..., Path], *parts: str) -> Path:
    """The path of a saved file that a measurement reads, or region_input_file_missing. `has` decides, as Path.is_file
    did, so that a drive that does not answer still gives the code it gave."""
    if not has(*parts):
        raise ValueError("region_input_file_missing")
    return find(*parts)


@lru_cache(maxsize=1024)
def _hash_of(name: str, *_state: int) -> str:
    """The SHA-256 of a file, calculated once by this process while nothing about the file changes. By its name alone: a path that is kept
    here would keep the file in use for as long, and its room in the Web service (cytellect_api/cloud/cache.py)."""
    return sha256(Path(name))


def _verify_file(path: Path, record: RegionStoredFile) -> None:
    state = path.stat()
    if state.st_size != record.bytes:
        raise ValueError("region_input_file_size_mismatch")
    known = _hash_of(str(path), state.st_ino, state.st_size, state.st_mtime_ns, state.st_ctime_ns) if fast("corrections") else sha256(path)
    if known != record.sha256:
        raise ValueError("region_input_file_hash_mismatch")


def _load_array(path: Path, record: RegionStoredFile) -> np.ndarray:
    _verify_file(path, record)
    array = np.load(path, allow_pickle=False, mmap_mode="r")
    if not isinstance(array, np.ndarray):
        raise ValueError("region_source_array_invalid")
    return array


def _file_record(path: Path) -> dict:
    return {"sha256": sha256(path), "bytes": path.stat().st_size}


def _has_large_field(config: dict) -> bool:
    return any(in_bands(snapshot["image_info"]["shape"]) for snapshot in config["field_snapshot"].values())


def _make_room(labels: np.ndarray, colours: int, settings) -> None:
    """For a table with very many rows the engine ends. One that would still end the job at its limit of memory is not made: the
    outlines of the field stay, and the other fields are measured."""
    if int(labels.max()) * colours <= ROWS_BESIDE_THE_ENGINE:
        return
    import psutil  # the public demo has none, and no such field

    stop_kept_engine()
    if psutil.Process().memory_info().rss + len(label_areas(labels)) * colours * ROW_BYTES > settings.worker_memory_mb * 1024 ** 2:
        raise ValueError("region_rows_exceed_memory")


# What a detector leaves that says how the outlines were made: Cellpose's own labels and its receipt.
ENGINE_RECORDS = frozenset({"cellpose-raw-labels.npy", "cellpose-anchor-labels.npy", "cellpose-signal-support-labels.npy",
                            "cellpose-receipt.json"})


def _drop_working_files(folder: Path) -> None:
    """Removes the copies a detector worked on, once its outlines are saved. Nothing reads them again, and they take more
    room than the image. One that another program holds stays. The detection that sets the size of the nuclei by itself works in
    a folder of its own in here."""
    if not folder.is_dir():
        return
    for path in list(folder.iterdir()):
        if path.is_dir() and not path.is_symlink():
            _drop_working_files(path)
        elif path.name not in ENGINE_RECORDS and path.is_file():
            with suppress(OSError):
                path.unlink()
    with suppress(OSError):
        folder.rmdir()


def _initial_labels(original_file: Callable[[str], Path], image_info: RegionImageInfo, source: str) -> np.ndarray:
    if source == "manual":
        if image_info.labels_array is not None:
            raise ValueError("region_manual_source_has_imported_labels")
        return np.zeros(image_info.shape, dtype=np.uint32)
    if image_info.labels_array is None:
        raise ValueError("region_imported_labels_required")
    labels = _load_array(original_file("labels.npy"), image_info.labels_array)
    validate_label_array(labels)
    if list(labels.shape) != image_info.shape:
        raise ValueError("region_source_shape_or_dtype_invalid")
    return labels


def _compartment_nuclei(store, recipe, workspace_id, fid, image_info, folder: Path | None = None):
    source = store.one(revisions, id=recipe.nuclear_revision_id)
    if (not source or source["workspace_id"] != workspace_id or source["state"] != "succeeded"
            or not source["result_dir"] or source["config"].get("analysis_kind") != "region-2d"
            or source["config"].get("recipe", {}).get("source") != "stardist_nuclear"
            or source["config"]["recipe"].get("defining_channel_id") != recipe.nuclear_channel_id):
        raise ValueError("compartment_nuclear_source_invalid")
    original = source["config"].get("field_snapshot", {}).get(fid)
    if (original is None or image_content(RegionImageInfo.model_validate(original["image_info"]).model_dump(mode="json"))
            != image_content(image_info.model_dump(mode="json"))):
        raise ValueError("compartment_source_image_mismatch")
    report = checked_outlines(store.files.get(source["result_dir"], "measurements.json"), source["config"])
    mask = report.get("field_masks", {}).get(fid)
    if (not mask or fid not in report.get("field_tables", {}) or mask["source"] != "stardist_nuclear"
            or mask["shape"] != image_info.shape):
        raise ValueError("compartment_nuclear_source_invalid")
    labels = _load_array(_stored(store.files.has, store.files.get, source["result_dir"], fid, "labels.npy"),
                         RegionStoredFile.model_validate(mask["file"]))
    validate_label_array(labels)
    if list(labels.shape) != image_info.shape or _array_hash(labels, "<u4") != mask["mask_sha256"]:
        raise ValueError("compartment_nuclear_mask_mismatch")
    exclusions = [item for item in report["exclusions"] if item["field_id"] == fid]
    if any(item["region_id"] is None for item in exclusions):
        raise ValueError("compartment_nuclear_source_excluded")
    source_labels = labels
    labels = without_labels(labels, [item["region_id"] for item in exclusions],
                            folder and folder / "nuclei-used.npy")
    return labels, source_labels, {"revision_id": source["id"], "mask_revision_id": mask["mask_revision_id"],
                    "mask_sha256": mask["mask_sha256"], "exclusions": exclusions,
                    "effective_mask_sha256": _array_hash(labels, "<u4"),
                    "nuclear_channel_id": recipe.nuclear_channel_id}


def _compartment_summary_report(inputs, nucleoplasm, channels, table) -> dict:
    """Per-nucleus ratios from original pixels: raw values always, corrected values
    only from an established automatic background (protocol 4.0.0); a channel
    without one keeps its corrected summary missing with the reason."""
    nuclei, nucleoli, identity = inputs
    regions = compartment_regions(nuclei, nucleoli, nucleoplasm)
    report = {"nucleolar_revision": identity,
              "channels": {cid: compartment_summary(nuclei, nucleoli, nucleoplasm, plane, regions=regions)
                           for cid, plane in channels.items()}}
    if table.protocol_version == "4.0.0":
        corrected = {}
        for item in table.channel_provenance:
            cid, background = item.channel.channel_id, item.background
            corrected[cid] = (compartment_summary(nuclei, nucleoli, nucleoplasm, channels[cid],
                                                  background.background_median, regions=regions)
                              if background.status == "established"
                              else {"protocol": "compartment-summary/1.0.0", "rows": [],
                                    "missing_reason": background.reason})
        report["corrected_channels"] = corrected
        report["background"] = "automatic_candidate"
    return report


def _adopted_nucleoli(store, recipe, workspace_id, fid, image_info, folder: Path | None = None):
    """Load the adopted nucleoli labels (with exclusions) that define nucleoplasm."""
    source = store.one(revisions, id=recipe.nucleolar_revision_id)
    source_recipe = (source or {}).get("config", {}).get("recipe", {})
    if (not source or source["workspace_id"] != workspace_id or source["state"] != "succeeded"
            or not source["result_dir"] or source["config"].get("analysis_kind") != "region-2d"
            or source_recipe.get("source") != "fiji_nuclear_compartment"
            or source_recipe.get("compartment") != "nucleoli"
            or source_recipe.get("nuclear_revision_id") != recipe.nuclear_revision_id
            or source_recipe.get("nuclear_channel_id") != recipe.nuclear_channel_id
            or source_recipe.get("defining_channel_id") != recipe.defining_channel_id):
        raise ValueError("compartment_nucleolar_source_invalid")
    report = checked_outlines(store.files.get(source["result_dir"], "measurements.json"), source["config"])
    mask = report.get("field_masks", {}).get(fid)
    if not mask or mask["shape"] != image_info.shape:
        raise ValueError("compartment_nucleolar_source_invalid")
    labels = _load_array(_stored(store.files.has, store.files.get, source["result_dir"], fid, "labels.npy"),
                         RegionStoredFile.model_validate(mask["file"]))
    validate_label_array(labels)
    if _array_hash(labels, "<u4") != mask["mask_sha256"]:
        raise ValueError("compartment_nucleolar_mask_mismatch")
    exclusions = [item for item in report["exclusions"] if item["field_id"] == fid]
    labels = without_labels(labels, [item["region_id"] for item in exclusions if item["region_id"] is not None],
                            folder and folder / "nucleoli-used.npy")
    provenance = read_json(store.files.get(source["result_dir"], "provenance.json"))
    engine = provenance.get("fields", {}).get(fid, {}).get("detector", {}).get("engine", {})
    return labels, engine.get("nucleolar_states", {}), {
        "revision_id": source["id"], "mask_revision_id": mask["mask_revision_id"],
        "mask_sha256": mask["mask_sha256"], "exclusions": exclusions,
        "effective_mask_sha256": _array_hash(labels, "<u4")}


def nuclei_with_nucleoplasm(store, recipe: dict, workspace_id, fid, image_info: dict) -> set[int]:
    """The nuclei of which this recipe leaves nucleoplasm: the numbers of its regions."""
    chosen, info = RegionCompartmentRecipe.model_validate(recipe), RegionImageInfo.model_validate(image_info)
    nuclei, _, _ = _compartment_nuclei(store, chosen, workspace_id, fid, info)
    nucleoli, states, _ = _adopted_nucleoli(store, chosen, workspace_id, fid, info)
    return set(label_areas(nucleoplasm_from_adopted_nucleoli(nuclei, nucleoli, states)[0]))


def _sized_nuclei(image, recipe, destination, executable, scratch_root):
    """The detections of one field, one after another in the running engine; the folder of the kept one stays."""
    looks: list[Path] = []

    def detect(part, side, number):
        looks.append(destination / "engine" / str(number + 1))
        return detect_nuclei(part, recipe.detector, looks[number], executable, scratch_root=scratch_root,
                             detection_max_side=side, in_tiles=needs_tiles(part.shape, side))

    if max(image.shape) > ONE_RUN_FIELD_SIDE:
        labels, engine_info, scale = detect_sized_field(
            image, detect, diameter_px=recipe.nucleus_diameter_px, protocol=recipe.detection_scale)
        kept = looks[-1]  # the windows come first, the field last
    else:
        labels, engine_info, scale = detect_sized_nuclei(
            image, lambda side, number: detect(image, side, number), diameter_px=recipe.nucleus_diameter_px,
            protocol=recipe.detection_scale)
        kept = looks[scale["kept"]]
    for folder in looks:
        if folder != kept:
            shutil.rmtree(folder, ignore_errors=True)
    return labels, engine_info, scale


@dataclass(frozen=True)
class Correction:
    """That a run follows the correction of an outline: it measures only what this touched. It saves time and changes no file."""
    replaced: dict | None = None  # the nucleoplasm that a new one takes the place of, after its nucleoli were corrected


def _unchanged(store, source: dict, workspace_id: str, fid: str, image_info: RegionImageInfo,
               specification: RegionMeasurementSpecType, channels: dict[str, np.ndarray], labels: np.ndarray, *,
               checked: bool) -> Unchanged | None:
    """What the table of an earlier revision still says of this field. None, and all is measured, where the revision has none, or
    has it from other code, of another image or from another measurement, and where its files are not as they were saved."""
    try:
        snapshot = source["config"]["field_snapshot"][fid]
        if (source["workspace_id"] != workspace_id or source["state"] != "succeeded"
                or image_content(RegionImageInfo.model_validate(snapshot["image_info"]).model_dump(mode="json"))
                != image_content(image_info.model_dump(mode="json"))):
            return None
        saved = partial(store.files.get, source["result_dir"])
        if read_json(saved("provenance.json"))["software"] != software_identity():
            return None
        if not checked:
            checked_outlines(saved("measurements.json"), source["config"])
        report = read_report(saved("measurements.json"))
        before = _load_array(saved(fid, "labels.npy"), RegionStoredFile.model_validate(report["field_masks"][fid]["file"]))
        return unchanged_regions(report["field_tables"][fid], specification, channels, before, labels)
    except STORAGE_FAULTS:
        raise
    except (OSError, ValueError, KeyError, TypeError):
        return None


def run_region_analysis(store, settings, job, output, *, revision: dict | None = None, correction: Correction | None = None):
    """Measure manual/imported or confirmed nuclear regions without invented markers.

    ``revision`` is the row of a revision that is not in the database yet."""
    if revision is None:
        revision = store.one(revisions, id=job["revision_id"])
    if revision is None or revision["workspace_id"] != job["workspace_id"]:
        raise ValueError("revision_not_found")
    config = revision["config"]
    validate_revision_plan(config)
    if config.get("analysis_kind") != "region-2d":
        raise ValueError("region_revision_kind_mismatch")
    request = RegionAnalysisRequest.model_validate({
        key: config[key] for key in ("field_ids", "reuse_revision", "recipe", "backgrounds", "exclusions", "measurement")
        if key in config
    })
    selected = request.field_ids
    if not selected or set(config.get("field_snapshot", {})) != set(selected):
        raise ValueError("region_field_snapshot_invalid")
    if (set(request.backgrounds) - set(selected)
            or any(item.field_id not in selected for item in request.exclusions)):
        raise ValueError("region_unknown_field_reference")
    edit = RegionMaskEdit.model_validate(config["region_edit"]) if config.get("region_edit") else None
    if edit and (edit.field_id not in selected or edit.region_set_id != request.recipe.region_set_id):
        raise ValueError("region_edit_set_mismatch")
    if _has_large_field(config):
        stop_kept_engine()
    parent = None
    dependency_rebind = False
    previous_report, previous_provenance = {}, {}
    if config.get("reuse_revision"):
        parent = store.one(revisions, id=config["reuse_revision"])
        if (parent is None or parent["workspace_id"] != revision["workspace_id"]
                or parent["state"] != "succeeded" or not parent["result_dir"]
                or parent["config"].get("analysis_kind") != "region-2d"):
            raise ValueError("parent_revision_unavailable")
        dependency_rebind = can_rebind_compartment(
            store, parent["config"]["recipe"], request.recipe.model_dump(mode="json"),
            revision["workspace_id"], selected,
        )
        validate_region_reuse(parent, config, request.recipe.model_dump(mode="json"),
                              verified_dependency_rebind=dependency_rebind)
        previous_report = checked_outlines(store.files.get(parent["result_dir"], "measurements.json"), parent["config"])
        previous_provenance = read_json(store.files.get(parent["result_dir"], "provenance.json"))
    elif edit:
        raise ValueError("region_edit_requires_parent")
    cohort = config.get("cohort_sources") if not config.get("reuse_revision") else None
    if cohort is not None and (config.get("cohort_version") not in ("1.0.0", "1.1.0") or set(cohort) != set(selected)
                               or (config.get("cohort_version") == "1.0.0"
                                   and config.get("measurement") != {"version": "1.1.0", "mode": "raw_intensity"})):
        raise ValueError("cohort_source_invalid")
    output.mkdir(parents=True, exist_ok=False)
    field_tables, field_masks, provenance_fields = {}, {}, {}
    table_files: dict[str, Path] = {}  # with all their rows; field_tables has those of one region of each
    outcomes: dict[str, str] = {}
    failures, excluded_failures = [], []
    detector_executed = False
    detector_attempted = False
    for fid in selected:
        field_exclusion = next((item.reason for item in request.exclusions
                                if item.field_id == fid and item.region_id is None), None)
        recipe = recipe_in(request.recipe, (config.get("nuclear_channels") or {}).get(fid))
        detection_started = False
        image: np.ndarray | None = None  # the plane that the detector sees
        labels: np.ndarray | None = None
        scratch = output.parent / "scratch" / fid  # planes that only this run needs: those of a large field lie on disk
        scratch.mkdir(parents=True, exist_ok=True)
        try:
            if cohort is not None:
                pin = cohort[fid]
                parent = store.one(revisions, id=pin["revision_id"])
                if (not parent or parent["workspace_id"] != revision["workspace_id"] or parent["state"] != "succeeded"
                        or not parent["result_dir"] or comparable_region_recipe(parent["config"].get("recipe", {})) != comparable_region_recipe(config["recipe"])
                        or parent["config"].get("measurement") != config.get("measurement")
                        or parent["config"].get("backgrounds", {}).get(fid) != config.get("backgrounds", {}).get(fid)):
                    raise ValueError("cohort_source_invalid")
                saved = partial(store.files.get, parent["result_dir"])
                if (sha256(saved("measurements.json")) != pin["report_sha256"]
                        or sha256(saved("provenance.json")) != pin["provenance_sha256"]):
                    raise ValueError("cohort_source_changed")
                previous_report = checked_outlines(saved("measurements.json"), parent["config"])
                previous_provenance = read_json(saved("provenance.json"))
                original = parent["config"].get("field_snapshot", {}).get(fid)
                supplied = config["field_snapshot"][fid]
                # A cohort supplies the experimental metadata and the field's current pixel size and acquisition record.
                if (original is None or image_content(original["image_info"]) != image_content(supplied["image_info"])
                        or {**original, "metadata": supplied["metadata"], "image_info": supplied["image_info"]} != supplied):
                    raise ValueError("cohort_source_changed")
                mask = previous_report.get("field_masks", {}).get(fid)
                if (fid not in previous_report["field_tables"] or not mask
                        or mask["mask_revision_id"] != pin["mask_revision_id"] or mask["mask_sha256"] != pin["mask_sha256"]):
                    raise ValueError("cohort_source_field_not_measured")
                source_exclusions = [item for item in parent["config"].get("exclusions", []) if item["field_id"] == fid]
                if source_exclusions != [item for item in config.get("exclusions", []) if item["field_id"] == fid]:
                    raise ValueError("cohort_source_changed")
            field = store.field(fid)
            snapshot = config["field_snapshot"][fid]
            if field is None or field["workspace_id"] != revision["workspace_id"]:
                raise ValueError("region_source_snapshot_missing")
            if snapshot.get("id") != fid or snapshot.get("workspace_id") != revision["workspace_id"]:
                raise ValueError("region_source_snapshot_mismatch")
            image_info = RegionImageInfo.model_validate(snapshot["image_info"])
            validate_nuclear_role_evidence(recipe, image_info)
            RegionFieldMetadata.model_validate(snapshot["metadata"])
            original_file = partial(_stored, store.files.field_has, store.files.field, revision["workspace_id"], fid)
            for slot, record in image_info.inputs.items():
                _verify_file(original_file(f"{slot}.tif"), record)
            channels = {channel.channel_id: _load_array(original_file(f"channel-{channel.channel_id}.npy"),
                                                         image_info.channel_arrays[channel.channel_id])
                        for channel in image_info.channels}
            # Outlines are detected on the plane that shows them best: of a stack whose sum is measured, its largest values.
            # Everything below that finds or checks outlines takes `outlines`, and everything that measures takes `channels`.
            outlines = {**channels, **{name: _load_array(original_file(f"outline-{name}.npy"), record)
                                       for name, record in image_info.outline_arrays.items()}}
            if any(list(array.shape) != image_info.shape or not is_plane(array) for array in (*channels.values(), *outlines.values())):
                raise ValueError("region_source_shape_or_dtype_invalid")
            if recipe.defining_channel_id is not None and recipe.defining_channel_id not in channels:
                raise ValueError("region_unknown_defining_channel")
            nuclear = isinstance(recipe, (RegionNuclearRecipe, AdoptedNuclearRecipe, ScaledNuclearRecipe, AutoScaledNuclearRecipe, SizedNuclearRecipe, RegionSignalRecipe, RegionCompartmentRecipe, RegionCellposeRecipe))
            if nuclear and image_info.labels_array is not None:
                raise ValueError("region_automatic_source_has_imported_labels")
            previously_selected = parent is not None and fid in parent["config"]["field_snapshot"]
            old_mask = previous_report.get("field_masks", {}).get(fid) if previously_selected else None
            mask_revision_id = revision["id"]
            history = list(previous_provenance.get("fields", {}).get(fid, {}).get("history", []))
            if cohort is not None:
                history.append({"revision_id": revision["id"], "operation": "cohort_assembly",
                                "source_revision_id": cohort[fid]["revision_id"], "metadata_supplied": True})
            if fid in config.get("region_metadata_edit", {}).get("fields", {}):
                history.append({"revision_id": revision["id"], "operation": "metadata",
                                "metadata_edit_version": "1.0.0"})
            if fid in config.get("channel_annotation_edit", {}).get("fields", {}):
                assert parent is not None
                history.append({"revision_id": revision["id"], "operation": "channel_annotation",
                                "source_revision_id": parent["id"], "annotation_version": "1.0.0"})
            if fid in config.get("calibration_edit", {}).get("fields", {}):
                assert parent is not None
                history.append({"revision_id": revision["id"], "operation": "calibration",
                                "source_revision_id": parent["id"], "calibration_version": "1.0.0"})
            provenance_fields[fid] = {"history": history, "inputs": image_info.model_dump(mode="json")["inputs"],
                                      "source_channels": [c.model_dump(mode="json") for c in image_info.channels]}
            seen: dict[str, tuple[np.ndarray, dict | None]] = {}
            source_nuclei = None
            summary_inputs = None
            # Every source nucleus, including excluded ones, is kept out of an
            # automatic background candidate; it is never used for measurement.
            background_exclusion = None
            if isinstance(recipe, RegionCompartmentRecipe) or (isinstance(recipe, RegionCellposeRecipe) and recipe.nuclear_revision_id is not None):
                source_recipe = (type(recipe).model_validate(parent["config"]["recipe"])
                                 if cohort is not None and parent is not None else recipe)
                source_nuclei, background_exclusion, source_identity = _compartment_nuclei(
                    store, source_recipe, revision["workspace_id"], fid, image_info, scratch)
                provenance_fields[fid]["nuclear_source"] = source_identity
                if old_mask is not None:
                    previous_identity = previous_provenance.get("fields", {}).get(fid, {}).get("nuclear_source")
                    if dependency_rebind and isinstance(previous_identity, dict):
                        previous_identity = {**previous_identity, "revision_id": source_identity["revision_id"]}
                    if previous_identity != source_identity:
                        raise ValueError("compartment_nuclear_mask_mismatch")
            destination = output / fid
            destination.mkdir()
            kept: tuple[Path, dict] | None = None
            if old_mask is not None:
                assert parent is not None
                kept = _stored(store.files.has, store.files.get, parent["result_dir"], fid, "labels.npy"), old_mask["file"]
                labels = _load_array(kept[0], RegionStoredFile.model_validate(old_mask["file"]))
                validate_label_array(labels)
                if (list(labels.shape) != image_info.shape or old_mask["shape"] != image_info.shape
                        or old_mask["region_set_id"] != recipe.region_set_id
                        or old_mask["source"] != recipe.source
                        or _array_hash(labels, "<u4") != old_mask["mask_sha256"]):
                    raise ValueError("region_parent_mask_mismatch")
                mask_revision_id = old_mask["mask_revision_id"]
                if isinstance(recipe, (RegionNuclearRecipe, AdoptedNuclearRecipe, ScaledNuclearRecipe, AutoScaledNuclearRecipe, SizedNuclearRecipe, RegionSignalRecipe, RegionCompartmentRecipe, RegionCellposeRecipe)):
                    detector = deepcopy(previous_provenance.get("fields", {}).get(fid, {}).get("detector"))
                    channel = next(c for c in image_info.channels if c.channel_id == recipe.defining_channel_id)
                    image = outlines[channel.channel_id]
                    pixel_hash = plane_hash(image)
                    recorded_channel = detector.get("defining_channel") if isinstance(detector, dict) else None
                    current_channel = channel.model_dump(mode="json")
                    same_channel = recorded_channel == current_channel
                    if (not same_channel and isinstance(recorded_channel, dict)
                            and fid in config.get("channel_annotation_edit", {}).get("fields", {})
                            and channel_pixel_identity(recorded_channel) == channel_pixel_identity(current_channel)):
                        same_channel = True
                        detector.setdefault("defining_channel_at_detection", deepcopy(recorded_channel))
                        detector["defining_channel"] = current_channel
                    if not same_channel and isinstance(recorded_channel, dict) and current_channel.get("identity_confirmed") is True:
                        # Explicit identity confirmation changes evidence only, never acquisition metadata.
                        same_channel = ({key: value for key, value in recorded_channel.items() if key not in ("identity_source", "identity_confirmed")}
                                        == {key: value for key, value in current_channel.items() if key not in ("identity_source", "identity_confirmed")})
                    if (not isinstance(detector, dict) or not detector.get("origin_revision_id")
                            or not isinstance(detector.get("engine"), dict)
                            or not same_channel
                            or detector.get("input_sha256") != pixel_hash
                            or detector.get("parameters") != recipe.detector.model_dump(mode="json")):
                        raise ValueError("region_parent_detector_provenance_invalid")
                    if (isinstance(recipe, ScaledNuclearRecipe)
                            and detector.get("detection_max_side_px") != recipe.detection_max_side_px):
                        raise ValueError("region_parent_detector_provenance_invalid")
                    if isinstance(recipe, (AutoScaledNuclearRecipe, SizedNuclearRecipe)):
                        # That of the recipe; a set of nuclei that were sized in different ways names that of every field.
                        way = (config.get("nuclear_scales") or {}).get(fid, recipe.detection_scale)
                        if (detector.get("detection_scale") or {}).get("protocol") != way:
                            raise ValueError("region_parent_detector_provenance_invalid")
                    detector["executed_this_attempt"] = False
                    provenance_fields[fid]["detector"] = detector
            else:
                if (edit and edit.field_id == fid) or (previously_selected and fid in previous_report.get("field_tables", {})):
                    raise ValueError("region_parent_mask_missing")
                if isinstance(recipe, (RegionNuclearRecipe, AdoptedNuclearRecipe, ScaledNuclearRecipe, AutoScaledNuclearRecipe, SizedNuclearRecipe, RegionSignalRecipe, RegionCompartmentRecipe, RegionCellposeRecipe)):
                    channel = next(c for c in image_info.channels if c.channel_id == recipe.defining_channel_id)
                    detection_started = True
                    detector_attempted = True
                    # A detector takes 8 or 16 bits. It sees any other plane as a 16-bit copy; the measurement never does.
                    given = recipe.detector  # with its brightnesses in values of the image
                    looked_at = {channel.channel_id}
                    if isinstance(recipe, RegionCompartmentRecipe):
                        looked_at = {channel.channel_id, recipe.nuclear_channel_id}
                    if sees_the_image(given) or getattr(recipe, "nucleolar_revision_id", None) is not None:
                        looked_at = set()
                    for cid in sorted(looked_at):
                        seen[cid] = detector_copy(outlines[cid], scratch / f"seen-{cid}.npy", levels(given) if cid == channel.channel_id else ())
                    image, line = seen.setdefault(channel.channel_id, (outlines[channel.channel_id], None))
                    if (isinstance(recipe, RegionCompartmentRecipe)
                            and recipe.nucleolar_revision_id is not None):
                        assert source_nuclei is not None
                        adopted, states, nucleolar_identity = _adopted_nucleoli(
                            store, recipe, revision["workspace_id"], fid, image_info, scratch)
                        labels, engine_info = nucleoplasm_from_adopted_nucleoli(source_nuclei, adopted, states, scratch)
                        engine_info["nucleolar_revision"] = nucleolar_identity
                        # Written after measurement so an automatic background can be applied.
                        summary_inputs = (source_nuclei, adopted, nucleolar_identity)
                        provenance_fields[fid]["nucleolar_source"] = nucleolar_identity
                    elif isinstance(recipe, RegionCompartmentRecipe):
                        assert source_nuclei is not None
                        stained = recipe.nuclear_channel_id
                        masks, engine_info = detect_compartments(
                            channels={"dapi": seen[stained][0] if stained in seen else outlines[stained], "ncl": image},
                            nuclei=source_nuclei, parameters=for_the_copy(recipe.detector, line),
                            output_dir=destination / "engine", executable=settings.fiji_executable or "",
                            scratch_root=output.parent,
                            # Only marker protocol 2.2.0 reads the calibration (its physical minimum area).
                            **({"pixel_area_um2": image_info.calibration.pixel_size_x_um * image_info.calibration.pixel_size_y_um
                                if image_info.calibration is not None else None}
                               if getattr(recipe.detector, "protocol_version", None) == "2.2.0" else {}),
                        )
                        labels = masks.pop(recipe.compartment)
                        masks.clear()  # of a large field: closes the file of the other one
                    elif isinstance(recipe, RegionCellposeRecipe):
                        labels, engine_info = detect_cellpose(image, recipe.detector, destination / "engine")
                        if source_nuclei is not None:
                            engine_info["nuclear_cell_overlap_pixels"] = {
                                nucleus: dict(sorted(cells.items())) for nucleus, cells in label_pairs(source_nuclei, labels).items()}
                            engine_info["nuclear_association_policy"] = "record_all_overlaps_no_forced_one_to_one"
                    elif isinstance(recipe, RegionSignalRecipe):
                        labels, engine_info = detect_positive_regions(
                            image, for_the_copy(recipe.detector, line), destination / "engine",
                            settings.fiji_executable or "",
                            scratch_root=output.parent,
                        )
                    elif isinstance(recipe, SizedNuclearRecipe):
                        labels, engine_info, scale_record = _sized_nuclei(
                            image, recipe, destination, settings.fiji_executable or "", output.parent)
                    elif isinstance(recipe, AutoScaledNuclearRecipe):
                        # The detection copy is sized from this field's own nuclear pixels.
                        scale_record = of_the_image(estimate_nuclear_diameter(image, recipe.detection_scale), recorded(given), line)
                        scale_record["detection_max_side_px"] = automatic_detection_max_side(
                            image.shape, scale_record["diameter_px"])
                        labels, engine_info = detect_nuclei(
                            image, recipe.detector, destination / "engine", settings.fiji_executable or "",
                            scratch_root=output.parent, detection_max_side=scale_record["detection_max_side_px"],
                        )
                    elif isinstance(recipe, ScaledNuclearRecipe):
                        labels, engine_info = detect_nuclei(
                            image, recipe.detector, destination / "engine", settings.fiji_executable or "",
                            scratch_root=output.parent, detection_max_side=recipe.detection_max_side_px,
                        )
                    else:
                        labels, engine_info = detect_nuclei(
                            image, recipe.detector, destination / "engine", settings.fiji_executable or "",
                            scratch_root=output.parent,
                        )
                    validate_label_array(labels)
                    if list(labels.shape) != image_info.shape:
                        raise ValueError("fiji_invalid_output_labels")
                    detector_executed = True
                    if line is not None:
                        engine_info = of_the_image(engine_info, recorded(given), line)
                        if "parameters" in engine_info:
                            engine_info["parameters"] = given.model_dump(mode="json")
                    provenance_fields[fid]["detector"] = {
                        "protocol_version": "1.0.0", "origin_revision_id": revision["id"],
                        "defining_channel": channel.model_dump(mode="json"),
                        "input_sha256": plane_hash(outlines[channel.channel_id]),
                        "parameters": recipe.detector.model_dump(mode="json"),
                        "engine": engine_info, "executed_this_attempt": True,
                    }
                    if converted := {cid: record for cid, (_, record) in seen.items() if record is not None}:
                        provenance_fields[fid]["detector"]["copies_seen_by_the_detector"] = converted
                    if isinstance(recipe, ScaledNuclearRecipe):
                        provenance_fields[fid]["detector"]["detection_max_side_px"] = recipe.detection_max_side_px
                    if isinstance(recipe, (AutoScaledNuclearRecipe, SizedNuclearRecipe)):
                        provenance_fields[fid]["detector"]["detection_scale"] = scale_record
                    detection_started = False
                    if isinstance(recipe, RegionSignalRecipe) and engine_info.get("status") == "indeterminate":
                        raise ValueError("signal_threshold_indeterminate")
                else:
                    labels = _initial_labels(original_file, image_info, recipe.source)
                history.append({"revision_id": revision["id"], "operation": "initialize",
                                "source": recipe.source})
            if edit and edit.field_id == fid:
                if (edit.expected_mask_revision_id is not None
                        and edit.expected_mask_revision_id != mask_revision_id):
                    raise ValueError("region_stale_mask_revision")
                if isinstance(recipe, RegionCompartmentRecipe):
                    assert source_nuclei is not None
                    labels = apply_compartment_edit(labels, source_nuclei, recipe.compartment,
                                                    edit.operation, edit.ids, edit.polygon, file=scratch / "edited.npy")
                else:
                    labels = apply_label_edit(labels, edit.operation, edit.ids, edit.polygon, file=scratch / "edited.npy")
                kept = None
                mask_revision_id = revision["id"]
                history.append({"revision_id": revision["id"], "operation": "edit",
                                "edit": edit.model_dump(mode="json")})
            label_path = destination / "labels.npy"
            if kept is not None and labels.dtype == np.uint32:
                keep_file(kept[0], label_path)
                label_file = {"sha256": kept[1]["sha256"], "bytes": kept[1]["bytes"]}
            else:
                save_plane(label_path, labels, np.uint32)
                label_file = _file_record(label_path)
            seen.clear()
            # The detector's own files go, and Windows deletes none that is open. The labels of a smaller field are in such a
            # file, too, when small nuclei were detected in tiles of an enlarged copy.
            if on_disk(labels) or in_bands(labels.shape) or max(labels.shape) > ONE_RUN_FIELD_SIDE:
                labels = np.load(label_path, mmap_mode="r", allow_pickle=False)
                let_go(labels, *channels.values(), *outlines.values())
            # Geometry survives background/measurement errors for recovery and review.
            field_masks[fid] = {
                "mask_revision_id": mask_revision_id, "mask_sha256": _array_hash(labels, "<u4"),
                "region_set_id": recipe.region_set_id, "source": recipe.source,
                "shape": list(labels.shape), "file": label_file,
            }
            _drop_working_files(destination / "engine")
            excluded_objects = {item.region_id for item in request.exclusions
                                if item.field_id == fid and item.region_id is not None}
            if excluded_objects and not excluded_objects.issubset(label_areas(labels)):
                raise ValueError("region_unknown_excluded_object")
            backgrounds = request.backgrounds.get(fid, {})
            if request.measurement is None and set(backgrounds) != set(channels):
                raise ValueError("region_channel_or_background_mapping_mismatch")
            # Usually one drawing serves all channels: one mask does, too.
            drawn = {repr(background.polygon): background.polygon for background in backgrounds.values()}
            masks_drawn = {key: polygon_mask(labels.shape, polygon) for key, polygon in drawn.items()}
            background_masks = {cid: masks_drawn[repr(background.polygon)] for cid, background in backgrounds.items()}
            specification = scientific_specification(
                field_id=fid, revision_id=revision["id"], mask_revision_id=mask_revision_id,
                recipe=recipe, image_info=image_info,
                measurement=request.measurement,
            )
            _make_room(labels, len(channels), settings)
            intensities = request.measurement is None or request.measurement.mode != "area_only"
            earlier = (correction.replaced or parent) if correction is not None and fast("corrections") else None
            unchanged = None if earlier is None else _unchanged(
                store, earlier, revision["workspace_id"], fid, image_info, specification, channels, labels, checked=earlier is parent)
            limits = (None if not intensities else limits_of(image_info, channels, outlines) if unchanged is None
                      else limits_of_unchanged(unchanged.planes, outlines))
            table = measure_regions_versioned(channels, labels, background_masks, specification,
                                              background_exclusion=background_exclusion if finds_background(request.measurement) else None,
                                              limits=limits, unchanged=unchanged)
            if (summary_inputs is None and isinstance(recipe, RegionCompartmentRecipe)
                    and isinstance(source_recipe, RegionCompartmentRecipe)
                    and source_recipe.nucleolar_revision_id is not None):
                # Remeasuring an adopted nucleoplasm mask must also regenerate
                # its compartment summaries from the same pinned parent masks.
                # Never redetect or copy summary values from an older policy.
                assert source_nuclei is not None
                adopted, _, nucleolar_identity = _adopted_nucleoli(
                    store, source_recipe, revision["workspace_id"], fid, image_info, scratch)
                summary_inputs = (source_nuclei, adopted, nucleolar_identity)
                provenance_fields[fid]["nucleolar_source"] = nucleolar_identity
            for cid, background in background_masks.items():
                np.save(destination / f"background-{cid}.npy", background, allow_pickle=False)
            if summary_inputs is not None:
                write_json(destination / "compartment-summary.json",
                           _compartment_summary_report(summary_inputs, labels, channels, table))
            table_files[fid] = output.parent / "scratch" / f"{fid}.table.json"
            field_tables[fid] = write_table(table_files[fid], table)
            outcomes[fid] = table.status
            del table
        except STORAGE_FAULTS:
            raise  # It says nothing about this field: the job ends, and none of the others is saved without it.
        except Exception as exc:
            if ended_by_full_disk(store, exc):
                raise  # Not this field's failure: the job ends as `disk_full`.
            error = str(exc) if str(exc) in REGION_FIELD_ERRORS else "region_field_analysis_failed"
            if detection_started:
                provenance_fields[fid]["history"].append({
                    "revision_id": revision["id"], "operation": "detection_failed", "error": error,
                })
            if field_exclusion:
                excluded_failures.append({"field_id": fid, "reason": field_exclusion, "error": error})
                outcomes[fid] = "excluded_failed"
            else:
                failures.append({"field_id": fid, "reason": error})
                outcomes[fid] = "failed"
        finally:
            # Every name that a plane of this run may have: Windows deletes no file that is open.
            seen = {}
            source_nuclei = background_exclusion = summary_inputs = image = adopted = labels = None
            shutil.rmtree(scratch, ignore_errors=True)
            with suppress(OSError):
                scratch.parent.rmdir()  # empty again, unless a file of it is still open
            if fid not in field_masks:
                drop_planes(output / fid / "engine")  # of a detection that failed on its way
    protocol = measurement_protocol(request.measurement)
    policy = {"measurement": request.measurement.model_dump(mode="json")} if request.measurement is not None else {}
    report = {
        "analysis_kind": "region-2d", "protocol_version": protocol, "revision_id": revision["id"],
        "recipe": request.recipe.model_dump(mode="json"), "field_tables": field_tables,
        "field_masks": field_masks, "field_outcomes": outcomes, "field_failures": failures,
        "excluded_failed_fields": excluded_failures,
        "exclusions": [item.model_dump(mode="json") for item in request.exclusions],
        **{name: config[name] for name in ("nuclear_channels", "image_order") if config.get(name)},
        **policy,
    }
    try:
        # Refuse mixed or unknown table protocols before publishing a result. JSON
        # validation preserves the strict tuple-bearing scientific models. Every row was checked when its table was made.
        validate_region_report_policy(region_report_from_json(json.dumps(report)), config)
        write_report(output / "measurements.json", report, table_files)
    finally:
        for file in table_files.values():
            file.unlink(missing_ok=True)
        with suppress(OSError):
            (output.parent / "scratch").rmdir()
    write_json(output / "provenance.json", {
        "analysis_kind": "region-2d", "revision_id": revision["id"], "fields": provenance_fields,
        "software": software_identity(), "recipe": request.recipe.model_dump(mode="json"),
        "measurement_protocol": protocol, "detector_executed": detector_executed,
        "detector_attempted": detector_attempted,
        **({"cohort_sources": cohort, "cohort_version": config["cohort_version"]} if cohort is not None else {}),
        **({name: config[name] for name in ("nuclear_scales", "nuclear_roles", "nuclear_channels") if config.get(name)}),
        **policy,
    })
    return output


def run_region_export(store, job, output):
    """Use the same private job/download boundary as the legacy export path."""
    from cytellect_analysis.region_exports import build_region_bundle

    revision = store.one(revisions, id=job["revision_id"])
    if revision is None or revision["workspace_id"] != job["workspace_id"]:
        raise ValueError("revision_not_found")
    config = revision["config"]
    if config.get("analysis_kind") != "region-2d" or revision["state"] != "succeeded":
        raise ValueError("region_revision_kind_mismatch")
    if _has_large_field(config):
        stop_kept_engine()
    from .feature_sources import load_nuclear_features
    from .region_export_sources import bundle_file, collect_dependencies

    files = store.files
    report = read_report(files.get(revision["result_dir"], "measurements.json"))
    raw = []
    include_raw = bool(job["payload"].get("include_raw", False))
    if include_raw:
        for fid, snapshot in config["field_snapshot"].items():
            for slot in snapshot["image_info"]["inputs"]:
                raw.append((f"{fid}/{slot}.tif", bundle_file(files.field, output, revision["workspace_id"], fid, f"{slot}.tif")))
    records = store.rows(jobs, revision_id=revision["id"], kind="statistics", state="succeeded")
    provenance = read_json(files.get(revision["result_dir"], "provenance.json"))
    dependencies = collect_dependencies(store, revision, report, provenance)
    # Without their regions, which `build_region_bundle` reads one result at a time.
    described = [saved_without_observations(files, record["result_dir"]) for record in records]
    statistics_roots = [(index, files.folder(record["result_dir"], statistics_files(result, config["field_ids"])))
                        for index, (record, result) in enumerate(zip(records, described, strict=True))]
    build_region_bundle(
        output, report=report, config={**config, "review_record": revision["review_record"] or {}},
        provenance=provenance,
        mask_files={fid: bundle_file(files.get, output, revision["result_dir"], fid, "labels.npy")
                    for fid in report["field_masks"]},
        raw_files=raw, statistics_results=(read_json(files.get(record["result_dir"], "result.json")) for record in records),
        statistics_roots=statistics_roots, include_raw=include_raw, dependencies=dependencies,
        outline_files={fid: {cid: bundle_file(files.field, output, revision["workspace_id"], fid, f"outline-{cid}.npy")
                             for cid in snapshot["image_info"].get("outline_arrays", {})}
                       for fid, snapshot in config["field_snapshot"].items()},
        features=load_nuclear_features(store, revision, report, [result.get("spec") for result in described]),
    )
    summary = {"files": ["analysis.zip", "methods.md"], "raw_included": include_raw, "revision_id": revision["id"]}
    write_json(output / "result.json", summary)
    return output
