"""Build registered recipes from persisted intent, never from a client-supplied job script."""
from copy import deepcopy
from math import floor

from cytellect_analysis.cellpose_engine import CellposeDetectorSpec, NclParentCellposeDetectorSpec
from cytellect_analysis.ncl_objects import NclObjectDetector
from cytellect_analysis.nuclear_scale import PROTOCOLS as EARLIER_NUCLEAR_SCALES
from cytellect_analysis.nucleolar_detector_v2 import MINIMUM_CONTRAST_SNR
from cytellect_analysis.region_contracts import RegionAnalysisRequest, records_nuclei
from cytellect_analysis.region_policy import RAW_VERSION

from .analysis_spec import AnalysisSpec
from .channel_assignments import stands_behind

# Protocols of new detection runs. The public demo's in-browser runtime pins the ones its recordings were made
# with (services/showcase runtime.py), so its replay is unchanged until the demo is recorded again.
# CYTELLECT_NUCLEAR_SCALE takes an earlier way of sizing the nuclei back into use for new runs (config.py).
NUCLEAR_SCALE_PROTOCOL = "nuclear-size/1.3.0"
# Marker protocol 2.2.0 (decisions 20, 22) failed its pre-registered acceptance criteria on public images
# (docs/public-nucleolar-shape-validation.md); it is not the default. Adopting it awaits the owner's decision.
MARKER_PROTOCOL = "2.1.0"


def nuclear_recipe_of_way(recipe: dict, way: str) -> dict:
    """The same nuclei, sized in this way."""
    same = {name: value for name, value in recipe.items() if name not in ("version", "detection_scale", "nucleus_diameter_px")}
    return {**same, "version": "1.7.0" if way in EARLIER_NUCLEAR_SCALES else "1.9.0", "detection_scale": way}


def _round(value):
    # Match JavaScript Math.round for the nonnegative detector calibrations.
    return floor(value + 0.5)


def _nucleolar_defaults(definition):
    um = definition["pixelUm"]

    def pixels(length, fallback, maximum):
        return min(maximum, max(1, _round(length / um))) if um else fallback

    marker = definition["source"] == "marker"
    detector = {"engine": "cytellect-nucleolar-v2", "protocol_version": MARKER_PROTOCOL if marker else "2.0.0",
                "source": "marker" if marker else "dapi_poor",
                "smoothing_sigma_px": 0.7 if marker else (min(20, _round(0.35 / um * 10) / 10) if um else 2),
                "rim_exclusion_px": pixels(0.6, 4, 100), "relative_threshold": definition["relative"],
                "marker_fraction": 0.4, "background_radius_px": pixels(1.0, 10, 200),
                "minimum_area_px": max(1, _round(0.3 / (um * um))) if um else 4,
                "maximum_area_px": None, "minimum_solidity": 0.6}
    if marker and MARKER_PROTOCOL == "2.2.0":
        # Protocol 2.2.0 (decisions 20, 22, not adopted): the 4 px floor and 0.3 um2 converted with the
        # field's own calibration in the worker; the noise-based marker contrast rule per nucleus.
        # A workspace pixel size (pixelUm) does not set it: the minimum comes from each field's calibration.
        detector.update(minimum_area_px=4, minimum_area_um2=0.3, minimum_contrast_snr=MINIMUM_CONTRAST_SNR)
    return detector


def nuclear_role(channel: str | None, assignments: dict, parent_recipe: dict) -> str:
    """Whether a recorded stain says that this colour shows the nuclei, as things are now: a stain that was called otherwise since does not
    support what an earlier result was made with. Who else said it is kept beside the recipe (`unsaid_roles`)."""
    entry = next((item for item in assignments["assignments"] if item["channel_id"] == channel), None)
    before = parent_recipe.get("nuclear_role_source") if parent_recipe.get("defining_channel_id") == channel else None
    if entry is None:  # nothing was saved of it since
        return before or "user_selected_role"
    recorded = stands_behind(assignments) == "name" or before == "recorded_stain"
    return "recorded_stain" if recorded and records_nuclei(entry["stain"]) else "user_selected_role"


def build_run_request(spec: dict, target: str, field_id: str, parents: dict,
                      channel_assignments: dict, nuclear_scale: str | None = None,
                      raw_version: str | None = None) -> RegionAnalysisRequest:
    """Mirror runtimeRecipe; parents are persisted, owned revisions resolved by orchestration. ``raw_version``: how the
    analysis has measured raw values so far (region_enqueue.raw_version_of), None while it holds none: then as a new analysis
    does. The version that ``spec`` was saved with says nothing."""
    spec = AnalysisSpec.model_validate(spec).model_dump(mode="json")
    if target not in ("nuclei", "nucleoli", "nucleoplasm", "cell"):
        raise ValueError("analysis_run_target_invalid")
    if channel_assignments["version"] != spec["channel_assignment_version"]:
        raise ValueError("analysis_run_channel_assignments_changed")
    settings = spec["settings"]
    processing = spec["processing"] or {}
    parent = parents.get("nuclei")
    parent_recipe = (parent or {}).get("config", {}).get("recipe", {})
    choices = [item["channel_id"] for item in channel_assignments["assignments"] if item["role"] == "nuclear"]
    if not choices and channel_assignments["version"] == 0 and parent_recipe.get("source") == "stardist_nuclear":
        choices = [parent_recipe["defining_channel_id"]]
    if target == "cell":
        choices = [item["channel_id"] for item in channel_assignments["assignments"] if item["role"] != "unused"][:1]
    if target != "cell" and len(choices) != 1:
        raise ValueError("analysis_run_nuclear_channel_required")
    # A hand-drawn cell boundary has no detector channel requirement. Unknown
    # stain identities remain unknown; the registered images are still measured.
    channel = choices[0] if choices else None
    if target == "cell":
        cell = settings["cellDefinition"]
        proposed = processing.get("cells")
        if cell["source"] == "cellpose":
            channel = cell["channel"]
            known = {item["channel_id"] for item in channel_assignments["assignments"] if item["role"] != "unused"}
            if not channel:
                raise ValueError("analysis_run_cell_channel_required")
            if channel_assignments["version"] and channel not in known:
                raise ValueError("analysis_run_cell_channel_unknown")
            detector = (deepcopy(proposed["detector"]) if proposed and proposed["channel"] == channel
                        else CellposeDetectorSpec().model_dump(mode="json"))
            recipe = {"id": "region-2d", "version": "1.8.0", "source": "cellpose_cell", "region_set_id": "cell",
                      "label": "細胞", "defining_channel_id": channel, "detector": detector}
            if parent and parent_recipe.get("source") == "stardist_nuclear":
                recipe.update(nuclear_revision_id=parent["id"], nuclear_channel_id=parent_recipe["defining_channel_id"])
        else:
            recipe = {"id": "region-2d", "version": "1.0.0", "source": "manual", "region_set_id": "cell",
                      "label": "細胞ROI", "defining_channel_id": channel}
    elif target == "nuclei":
        side = settings["nuclearMaxSide"]
        proposed = processing.get("nuclei")
        detector = deepcopy(proposed["detector"]) if proposed and proposed["channel"] == channel else {
            "engine": "fiji-stardist-2d", "model": "Versatile (fluorescent nuclei)",
            "percentile_low": 1, "percentile_high": 99.8}
        detector.update(probability=settings["nuclearProbability"], nms=settings["nuclearNms"])
        role = nuclear_role(channel, channel_assignments, parent_recipe)
        # Re-running saved automatically scaled nuclei keeps their scale protocol (saved records are not upgraded) and
        # the diameter that was given for them.
        same = parent_recipe if parent_recipe.get("defining_channel_id") == channel else {}
        scale = same.get("detection_scale") or nuclear_scale or NUCLEAR_SCALE_PROTOCOL
        sized = ({"version": "1.5.0", "detection_max_side_px": side} if side is not None
                 else {"version": "1.7.0", "detection_scale": scale} if scale in EARLIER_NUCLEAR_SCALES
                 else {"version": "1.9.0", "detection_scale": scale, "nucleus_diameter_px": same.get("nucleus_diameter_px")})
        recipe = {"id": "region-2d", "region_set_id": "nuclei",
                  "label": "核", "source": "stardist_nuclear", "defining_channel_id": channel,
                  "nuclear_role_source": role, "detector": detector, **sized}
    else:
        if not parent or parent_recipe.get("source") != "stardist_nuclear" or parent_recipe.get("defining_channel_id") != channel:
            raise ValueError("analysis_run_nuclear_parent_required")
        definition = settings["nucleolarDefinition"]
        defining = channel if definition["source"] == "dapi_poor" else definition["marker"]
        if not defining:
            raise ValueError("analysis_run_nucleolar_marker_required")
        if channel_assignments["version"] and defining not in {item["channel_id"] for item in channel_assignments["assignments"] if item["role"] != "unused"}:
            raise ValueError("analysis_run_nucleolar_marker_unknown")
        proposed = processing.get("nucleoli")
        proposed_detector = proposed["detector"] if proposed and proposed["channel"] == defining else None
        historical = (parents.get("nucleoli") or {}).get("config", {}).get("recipe", {})
        historical_detector = historical.get("detector", {})
        if (not proposed and definition["source"] == "marker"
                and historical.get("defining_channel_id") == defining
                and historical_detector.get("engine") == "cytellect-nucleolar-v2"
                and historical_detector.get("source") == "marker"
                and historical_detector.get("protocol_version") == "2.0.0"):
            proposed_detector = historical_detector
        if definition["source"] == "ncl":
            algorithm = definition["algorithm"]
            engine = {"cellpose": "cellpose-sam-ncl-parent", "objects": "cytellect-ncl-objects", "legacy": "fiji-nucleolar-compartments"}.get(algorithm)
            compatible = ("cellpose-sam", "cellpose-sam-ncl", "cellpose-sam-ncl-parent") if algorithm == "cellpose" else (engine,)
            if proposed_detector and (engine is None or proposed_detector["engine"] in compatible):
                detector = deepcopy(proposed_detector)
            elif algorithm == "cellpose":
                detector = NclParentCellposeDetectorSpec().model_dump(mode="json")
            elif algorithm == "legacy":
                detector = {"engine": "fiji-nucleolar-compartments", "protocol_version": "1.1.0", "threshold_method": "otsu", "threshold": None,
                            "smoothing_sigma_px": 0, "minimum_area_px": 1, "maximum_area_px": None, "split_touching": False}
            else:
                detector = NclObjectDetector().model_dump(mode="json")
            # Visible explicit settings override the compatible saved/AI detector.
            # Null sigma/minimum retain its setting (or the established default);
            # null maximum explicitly removes the upper area bound.
            for source, destination in (() if detector["engine"] in ("cellpose-sam", "cellpose-sam-ncl", "cellpose-sam-ncl-parent") else (("nucleolarSigma", "smoothing_sigma_px"), ("nucleolarMinimumArea", "minimum_area_px"))):
                if settings[source] is not None:
                    detector[destination] = settings[source]
            if detector["engine"] not in ("cellpose-sam", "cellpose-sam-ncl", "cellpose-sam-ncl-parent") and (detector["engine"] == "fiji-nucleolar-compartments" or settings["nucleolarMaximumArea"] is not None):
                detector["maximum_area_px"] = settings["nucleolarMaximumArea"]
        else:
            detector = _nucleolar_defaults(definition)
            if proposed_detector and proposed_detector["engine"] == "cytellect-nucleolar-v2" and proposed_detector["source"] == detector["source"]:
                detector = deepcopy(proposed_detector)
            detector["relative_threshold"] = definition["relative"]
            for source, destination in (("nucleolarSigma", "smoothing_sigma_px"), ("nucleolarRim", "rim_exclusion_px"), ("nucleolarMinimumArea", "minimum_area_px")):
                if settings[source] is not None and not (
                    source == "nucleolarSigma" and detector["source"] == "marker"
                    and detector["protocol_version"] == "2.0.0"
                ):
                    detector[destination] = settings[source]
            if settings["nucleolarMinimumArea"] is not None and detector["protocol_version"] == "2.2.0":
                detector["minimum_area_um2"] = None  # an explicit pixel minimum is the minimum
            detector["maximum_area_px"] = settings["nucleolarMaximumArea"]
        recipe = {"id": "region-2d", "version": "1.4.0", "source": "fiji_nuclear_compartment", "region_set_id": target,
                  "label": "核小体" if target == "nucleoli" else "核質", "compartment": target,
                  "nuclear_revision_id": parent["id"], "nuclear_channel_id": channel,
                  "defining_channel_id": defining, "detector": detector}
        if target == "nucleoplasm":
            child = parents.get("nucleoli")
            child_recipe = (child or {}).get("config", {}).get("recipe", {})
            if not child or child_recipe.get("nuclear_revision_id") != parent["id"]:
                raise ValueError("analysis_run_nucleolar_parent_required")
            recipe["nucleolar_revision_id"] = child["id"]
    measurement = spec["measurement"] or ({"version": "1.2.0", "mode": "automatic_background"}
                  if settings["background"] == "automatic" else {"version": RAW_VERSION, "mode": "raw_intensity"})
    if measurement["mode"] == "raw_intensity":
        measurement = {**measurement, "version": raw_version or RAW_VERSION}
    backgrounds = {}
    confirmed = []
    if settings["background"] == "confirmed_roi":
        measurement = None
        backgrounds = {field_id: spec["backgrounds"].get(field_id, {})}
        confirmed = [cid for cid in spec["confirmed_channel_ids"] if cid in backgrounds[field_id]]
        if not backgrounds[field_id] or set(backgrounds[field_id]) - set(confirmed):
            raise ValueError("analysis_run_background_confirmation_required")
    return RegionAnalysisRequest.model_validate({"field_ids": [field_id], "recipe": recipe,
                                                 "measurement": measurement, "backgrounds": backgrounds,
                                                 "confirmed_channel_ids": confirmed})
