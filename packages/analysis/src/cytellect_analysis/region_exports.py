"""Private generic-region bundles and hash-checked approved-mask replay."""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import zipfile
from collections import Counter
from contextlib import suppress
from pathlib import Path

import numpy as np
import tifffile

from . import background_level, stain_ring
from .background_candidate import Occupied, occupied_sha256
from .compartment_review import recipe_in
from .exports import environment
from .exports_csv import write_csv
from .field_bands import band_rows, in_bands, let_go, save_plane
from .images import read_tiff, sha256
from .import_words import FOR_A_SCREEN, methods_sentence, summed
from .masks import polygon_mask, validate_label_array
from .nuclear_detection import (
    ENLARGED_DIAMETER_PX,
    LARGEST_ENLARGEMENT,
    OUTSIZED,
    PROTOCOL_1_2,
    SMALL_DIAMETER_PX,
    WINDOW_PX,
    WINDOWS,
)
from .nuclear_detection import PROTOCOL as SIZED_PROTOCOL
from .nuclear_features import compute_features, selections_of
from .nuclear_scale import TARGET_DIAMETER_PX
from .older_results import TIMES, as_before
from .plan_adoption import planning_methods, validate_revision_plan
from .region_contracts import (
    AdoptedNuclearRecipe,
    AutoScaledNuclearRecipe,
    RegionAnalysisRequest,
    RegionCellposeRecipe,
    RegionCompartmentRecipe,
    RegionImageInfo,
    RegionNuclearRecipe,
    RegionSignalRecipe,
    ScaledNuclearRecipe,
    SizedNuclearRecipe,
    scientific_specification,
)
from .region_measurement_v2 import measure_regions_versioned
from .region_policy import finds_background, has_rings
from .regions import SATURATION_RULE, SaturationRecord, _array_hash
from .roi import write_rois
from .saturation import Limit, saturated_pixels, saved_limits
from .saved_report import check_report, json_pieces, read_report
from .steps import copy_stream

FORMAT = "cytellect-region-reproducibility/1"
METHODS_VERSION = "1.1.0"
AREA_FORMAT = "cytellect-region-reproducibility/2"
AREA_METHODS_VERSION = "1.2.0"
RAW_FORMAT = "cytellect-region-reproducibility/3"
DEPENDENT_FORMAT = "cytellect-region-reproducibility/4"
ZIP_WITHOUT_LARGE_FILES = 2 ** 31 - 2 ** 20  # bytes: a larger file needs the wider sizes of the ZIP format


def bundle_format(policy):
    if policy is not None and policy.mode == "automatic_background":
        return DEPENDENT_FORMAT
    return FORMAT if policy is None else (AREA_FORMAT if policy.mode == "area_only" else RAW_FORMAT)


def _json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        stream.writelines(json_pieces(value))
        stream.write("\n")


def _safe_path(root: Path, relative: str) -> Path:
    if (not isinstance(relative, str) or not relative
            or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) or part in {".", ".."}
                   for part in relative.split("/"))):
        raise ValueError("region_bundle_path_invalid")
    target = root.joinpath(*relative.split("/")).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError("region_bundle_path_invalid")
    return target


def _request(config):
    validate_revision_plan(config)
    if config.get("analysis_kind") != "region-2d":
        raise ValueError("region_bundle_kind_mismatch")
    request = RegionAnalysisRequest.model_validate({
        key: config[key] for key in ("field_ids", "recipe", "backgrounds", "exclusions", "measurement") if key in config
    })
    if not request.field_ids or set(config.get("field_snapshot", {})) != set(request.field_ids):
        raise ValueError("region_bundle_snapshot_invalid")
    return request


def _compartment_initial(recipe) -> str | None:
    """Methods text for nucleolar detector 2.0.0 and nucleoplasm from adopted nucleoli."""
    if recipe.compartment == "nucleoplasm" and recipe.nucleolar_revision_id is not None:
        return (f"Nucleoplasm: each source nucleus minus the union of the adopted, researcher-reviewed nucleoli of "
                f"revision {recipe.nucleolar_revision_id}; no detector or threshold was re-run. A nucleus without an "
                "adopted nucleolus has no nucleoplasm value (missing, not zero). Per-nucleus summaries report "
                "log2(mean nucleoplasm / mean nucleolar union) over union pixels without a pseudocount "
                "(White et al., Mol Cell 2019, doi:10.1016/j.molcel.2019.03.019), with integrated values and the "
                "nucleolar area fraction (Potapova et al., eLife 2023, doi:10.7554/eLife.88799).")
    detector = recipe.detector
    if getattr(detector, "engine", None) in ("cellpose-sam", "cellpose-sam-ncl", "cellpose-sam-ncl-parent"):
        return _cellpose_initial(detector, nucleolar=True)
    if getattr(detector, "protocol_version", None) == "3.0.0":
        return ("Initial masks: compact locally enriched NCL candidates (cytellect-ncl-objects 3.0.0). "
                "Gaussian smoothing and morphological-opening background estimate locate contrast cores; "
                "local annular background and seed intensity determine an adaptive boundary. "
                "Growth, background sampling and hole filling are confined to each adopted nucleus. "
                "Area, solidity and circularity filters reject fragments; clipped nuclear-boundary objects "
                "and ambiguous overlaps are not counted. No image-size or display-LUT normalization is used. "
                "All recorded detector parameters use original-coordinate pixels and input intensity code units. "
                "Measurements use unchanged original pixels, including the filled object envelope. "
                "NCL-defined candidates depend on the measured marker and do not establish stress-independent nucleoli.")
    version = getattr(detector, "protocol_version", None)
    if version not in ("2.0.0", "2.2.0"):
        return None
    physical = getattr(detector, "minimum_area_um2", None)
    minimum = (f"max({detector.minimum_area_px} px, {physical:g} µm² converted with the field's calibration; "
               f"{detector.minimum_area_px} px without one)" if physical is not None else f"{detector.minimum_area_px}")
    size = (f"8-connected components of {minimum}"
            + (f"–{detector.maximum_area_px}" if detector.maximum_area_px is not None else " or more")
            + f" px with solidity ≥ {detector.minimum_solidity:g} are kept.")
    if version == "2.2.0":
        return ("Initial masks: nucleolar candidates from a nucleolar marker channel (cytellect-nucleolar-v2 2.2.0). "
                f"After rolling-ball subtraction (radius {detector.background_radius_px} px) and a Gaussian σ "
                f"{detector.smoothing_sigma_px:g} px, pixels above min + {detector.marker_fraction:g} × (max − min) of the "
                f"nucleus interior (a {detector.rim_exclusion_px} px rim excluded) are candidates (after Potapova et al., "
                f"eLife 2023, doi:10.7554/eLife.88799). {size} A nucleus whose marker contrast (99th minus 75th "
                "percentile of the Gaussian σ 0.9 px smoothed original marker in the nucleus) is below "
                f"{detector.minimum_contrast_snr:g} × the field's noise (1.4826 × MAD of original minus smoothed over "
                "the lower three quarters of nuclear pixels) is indeterminate: its candidates are not adopted and its "
                "nucleolar values are missing, not zero. The criterion is relative to noise, not to nucleolar enrichment. "
                "UBF, FBL or NPM1 mark nucleolar sub-compartments or the granular component; candidates are "
                "marker-defined.")
    if detector.source == "dapi_poor":
        return ("Initial masks: nucleolar candidates are DNA-poor regions of the nuclear stain "
                f"(cytellect-nucleolar-v2 2.0.0). Within each nucleus, after a Gaussian σ {detector.smoothing_sigma_px:g} px "
                f"and excluding a {detector.rim_exclusion_px} px rim, pixels darker than {detector.relative_threshold:g} × "
                f"the median of the eroded interior are candidates (after Kodiha et al., BMC Cell Biol 2011, "
                f"doi:10.1186/1471-2121-12-25). {size} This definition does not use the measured NCL channel and can "
                "under-segment nucleoli.")
    return ("Initial masks: nucleolar candidates from a nucleolar marker channel (cytellect-nucleolar-v2 2.0.0). "
            f"After rolling-ball subtraction (radius {detector.background_radius_px} px) and a Gaussian σ 0.7 px, pixels "
            f"above min + {detector.marker_fraction:g} × (max − min) of the nucleus interior (a {detector.rim_exclusion_px} px rim "
            "excluded) are candidates "
            f"(after Potapova et al., eLife 2023, doi:10.7554/eLife.88799). {size} UBF or FBL mark nucleolar "
            "sub-compartments; candidates are marker-defined.")


def _cellpose_initial(detector, *, nucleolar=False) -> str:
    preprocessing = ("Detection copy: Gaussian smoothing followed by disk-shaped grayscale opening and "
                     "nonnegative local-background subtraction, then recorded percentile normalization. "
                     if detector.engine == "cellpose-sam-ncl" else "")
    if detector.engine == "cellpose-sam-ncl-parent":
        preprocessing = ("Detection copy: smooth the original NCL plane before masking, subtract each adopted nucleus's "
                         "recorded intensity percentile, then normalize independent padded parent crops. "
                         "Diameter is explicit or a recorded fraction of the parent's equivalent diameter. "
                         "Robust original-pixel noise and local NCL enrichment reject weak/unenriched candidates. "
                         "Valid individual candidates remain visible when a truncated sibling requires review; "
                         "that parent's complement/aggregate is missing until adoption. ")
        if detector.protocol_version in ("4.2.1", "4.3.0"):
            preprocessing += (f"Whole candidate instances covering more than {detector.maximum_nuclear_coverage:g} "
                              "of an adopted nucleus with at least 0.9 parent purity are rejected as nuclear-scale "
                              "objects; raw labels and rejection measurements are retained. "
                              "A parent containing only these rejected objects is indeterminate, not a measured zero. ")
        if detector.protocol_version == "4.3.0":
            preprocessing += ("Signal-support refinement 1.0.0 smooths the original plane (sigma 0.9 px), uses each parent's "
                              "upper three-class Multi-Otsu threshold, disk closing (radius 2 px) and hole filling. "
                              "Distance watershed with h-maxima (max(1 px, 0.15 times component maximum distance)) "
                              "separates adjacent bodies. Support must overlap at least half a model anchor, avoid the "
                              "parent boundary, occupy at most half the parent and exceed the original mean of its "
                              "within-parent eight-iteration dilation ring outside signal support. Matching support "
                              "is unioned with model anchors, merging supported fragments, retaining unmatched anchors "
                              "and splitting disconnected outputs. Review/indeterminate states are preserved. "
                              "Original model labels, anchors, support labels and lineage are retained. ")
    definition = ("Candidate masks wholly contained by exactly one adopted StarDist nucleus; "
                  "cross-parent and boundary-truncated candidates are retained for review, not measured as nucleoli."
                  if nucleolar else "Cell ROI candidates on the explicitly selected defining stain.")
    return (f"Initial masks: offline Cellpose-SAM {detector.protocol_version}, model {detector.model}, "
            f"SHA256 {detector.model_sha256}. {definition} The model is not a nucleolus-specific biological classifier. "
            + preprocessing + "Detection-only normalization and any diameter resampling leave original measurement pixels unchanged. "
            "Saved original-coordinate integer labels define measured regions. Detector settings: "
            + json.dumps(detector.model_dump(mode="json"), sort_keys=True) + ".")


SCALE_RECIPES = {"nuclear-size/1.0.0": "1.7.0", "nuclear-size/1.1.0": "1.7.0", PROTOCOL_1_2: "1.9.0", SIZED_PROTOCOL: "1.9.0"}
SIZE_ORIGINS = {"given": "given", "components": "estimated from the connected foreground",
                "parts": "estimated from the separated parts"}
COPY_REASONS = {"finest": "on the finest copy", "coarser": "on a three times coarser copy", "windows": "at the scale of the windows"}
KEPT_REASONS = {"only_detection": "the only detection", "explains_most": "it explains most",
                "explains_as_much": "it explains about as much as the best one, with fewer or better resolved nuclei",
                "nearest_to_the_given": "its nuclei are nearest to the given diameter"}


def _sized_methods(protocol):
    small, most, windows, wide, beside = "small images are not enlarged", "three detections at most", "", "", ""
    if protocol != PROTOCOL_1_2:
        small = (f"nuclei narrower than {SMALL_DIAMETER_PX} px in the finest copy that one run of the detector takes were also "
                 f"looked for in a copy in which they are about {ENLARGED_DIAMETER_PX} px wide, enlarged {LARGEST_ENLARGEMENT} "
                 "times at most")
        most += ", besides that of an enlarged copy"
        wide = (f" Objects more than {OUTSIZED:g} times wider than the median of their detection (bands of tissue, folds) counted "
                "neither in the typical diameter, which is then that median, nor in the share.")
        beside = ", covered at least half of the nuclei of that best one"
        windows = (f" A field with a side of more than 4096 px was searched in this way in up to {WINDOWS} windows of "
                   f"{WINDOW_PX} px, those with the strongest contrast between neighbouring pixels; the whole field was then "
                   "detected once, at the scale of the window whose nuclei had the middle size.")
    return (f"Detection scale: {protocol}. The typical nucleus diameter of a field was given, or estimated from the nuclear "
            "channel in two ways. Connected foreground, the estimate of nuclear-size/1.1.0: block mean to a <=512 px grid, "
            "Gaussian sigma 2 grid px, subtraction of the large-scale background by a grey opening with a square of a "
            "quarter of the grid's long side, Otsu threshold, hole filling, area-weighted median component. Separated "
            "parts: <=1024 px grid, Gaussian sigma 1 grid px, the same subtraction and threshold, only pixels brighter than "
            "the mean of the window of a tenth of the long side around them, hole filling, touching parts divided by a "
            "watershed on the smoothed distance map, area-weighted median part. Where the two differed by a factor of no "
            "more than 1.6, the first was used; otherwise nuclei were detected at both sizes. The detection copy was reduced "
            f"so that the diameter is about {TARGET_DIAMETER_PX} px; {small}. The nuclei found were "
            "judged by the share of the image's structure that they explain, on the <=1024 px grid: 1 minus the squared "
            "differences from a model (the mean brightness of every nucleus, and between them a background smoothed with a "
            "Gaussian of twice their typical diameter) divided by the squared differences from that background without "
            "nuclei. Brightness beyond 1.5 times that of the usual nucleus above the background did not count, so that a few "
            f"bright spots do not decide.{wide} Where the nuclei explained less than 0.65, were typically wider than a quarter of "
            "the field's long side, or were narrower than 0.6 of the diameter looked for, detection was repeated on the "
            f"finest copy or on one three times coarser, {most}. The one that explained most was kept, each "
            "judged against the backgrounds that belong to all of them (root mean square of the unexplained parts); of those "
            f"that explained at least 0.9 as much as the best{beside} and had no more than 1.5 times the fewest nuclei, the one with "
            f"nuclei nearest to {TARGET_DIAMETER_PX} px on its copy. With a given diameter, the detection whose nuclei are "
            "nearest to it was kept. Nuclei that explained no more than an uneven background would, and less than half on "
            f"their own terms, were discarded.{windows} StarDist segments nuclei of "
            "the size range of its training data (Schmidt et al. 2018). Label edges are coarser by the reduction factor and "
            "can be corrected; measurements retain original pixels.")


def _mixed_ways(scales):
    """A set whose nuclei were sized in different ways: which way every field has."""
    fields_of: dict[str, list[str]] = {}
    for fid, scale in sorted(scales.items()):
        fields_of.setdefault(scale.get("protocol") or "not recorded", []).append(fid)
    return ("The nuclei of this set were sized in different ways: "
            + "; ".join(f"{way}{f' (nuclear recipe {SCALE_RECIPES[way]})' if way in SCALE_RECIPES else ''}: "
                        f"field{'s' if len(fids) > 1 else ''} {', '.join(fids)}" for way, fids in sorted(fields_of.items()))
            + ". The number and the area of the nuclei found can differ between these ways, and with them the values of "
            "groups that hold different shares of each.")


def _sized_field(fid, scale):
    """What was done for one field to find the size of its nuclei: every estimate, every detection, and why one was kept."""
    begin = f"Field {fid} detection scale {scale['protocol']}: "
    if "looks" not in scale:  # nuclear-size/1.0.0 and 1.1.0: one estimate, one detection
        side = scale.get("detection_max_side_px")
        copy = "detection on the image as it is" if side is None else f"long side of the detection copy at most {side} px"
        if scale.get("diameter_px") is None:
            return begin + f"no nucleus diameter could be estimated ({scale.get('missing_reason') or 'not recorded'}); {copy}."
        return begin + f"nucleus diameter used {scale['diameter_px']:.1f} px (estimated from the connected foreground); {copy}."
    looks, kept = scale["looks"], scale["looks"][scale["kept"]]
    if "windows" in scale:  # A field beyond one run: each window was searched like a field, and says so in its provenance.
        nuclei = f"{kept['nuclei']} nuclei" if kept["nuclei"] != 1 else "1 nucleus"
        size = "no nuclei found in them" if kept["looked_for_diameter_px"] is None else f"nucleus diameter {kept['looked_for_diameter_px']:.1f} px"
        return (begin + f"{size}, looked for in {len(scale['windows'])} window{'' if len(scale['windows']) == 1 else 's'} "
                f"({sum(len(window['looks']) for window in scale['windows'])} detections); the whole field was detected once, on a "
                f"copy with a long side of {kept['detection_long_side_px']} px: {nuclei}.")
    if scale.get("diameter_px") is None:
        size = "no nuclei found"
    else:
        origin = SIZE_ORIGINS.get(kept.get("reason"), "typical size of the nuclei found")
        size = f"nucleus diameter used {scale['diameter_px']:.1f} px ({origin})"
    estimates = ", ".join(f"{name} {scale[key]:.1f} px" if scale.get(key) else f"{name} none" for key, name in
                          (("component_diameter_px", "connected foreground"), ("separated_diameter_px", "separated parts"))
                          if key in scale)
    given = f"Given diameter: {scale['diameters_px'][0]:.1f} px" if scale["diameter_source"] == "given" else None
    lines = [begin + size, *filter(None, [given or estimates and f"Estimates: {estimates}"])]
    for number, look in enumerate(looks, start=1):
        wanted = (f"for {look['looked_for_diameter_px']:.1f} px" if look["looked_for_diameter_px"] is not None
                  else COPY_REASONS.get(look.get("reason"), "at another size"))
        apart = f", {look['outsized']} of them too wide for nuclei" if look.get("outsized") else ""
        found = (f"{look['nuclei']} object{'s' if look['nuclei'] > 1 else ''}, which do not stand out clearly from the noise of the image and do not count"
                 if look.get("noise") else
                 f"{look['nuclei']} object{'s' if look['nuclei'] > 1 else ''}{apart}, typical diameter {look['typical_diameter_px']:.1f} px"
                 + (f", explaining {look['explained_share']:.2f}" if look["explained_share"] is not None else "")
                 if look["nuclei"] else "no objects")
        lines.append(f"Detection {number} {wanted}, copy with a long side of {look['detection_long_side_px']} px: {found}")
    because = scale.get("kept_because")
    if because == "nothing_explained":
        lines.append("What was found explains no more than an uneven background and was discarded"
                     if any(look["nuclei"] - look.get("noise", 0) for look in looks) else "No nuclei is the result")
    else:
        lines.append(f"Detection {scale['kept'] + 1} was kept" + (f": {KEPT_REASONS[because]}" if because in KEPT_REASONS else ""))
    return ". ".join(lines) + "."


def _tiles_field(fid, engine):
    """What is particular to a detection in tiles, or on an enlarged copy (nuclear detector protocol 1.3.0)."""
    transform, tiles = engine["coordinate_transform"], engine.get("detection_tiles")
    line = (f"Field {fid} detection protocol 1.3.0: original image {transform['original_shape_yx']} YX; "
            f"detection image {transform['detection_shape_yx']} YX; scale X={transform['scale_x']}, Y={transform['scale_y']}. ")
    if engine.get("detection_resize_applied"):
        line += ("Detection-only resizing uses anti-aliased bilinear interpolation and numpy-rint to source dtype. Labels are "
                 "restored by nearest-neighbour pixel-centre mapping to original coordinates. ")
    if tiles and tiles["count"] > 1:
        line += (f"The copy was detected in {tiles['count']} overlapping tiles (up to {tiles['core_px']} px and a margin of "
                 f"{tiles['margin_px']} px), all normalized with the percentiles of the whole copy. A nucleus belongs to the "
                 "tile that holds its centre; of two that two tiles saw in one place, by the NMS threshold, the larger was "
                 f"kept ({tiles['seen_by_two_tiles_kept_once']}), and the pieces of objects wider than the margin were put "
                 f"together ({tiles['pieces_put_together']}). ")
    return line + "Measurement uses the original-resolution measurement planes."


def _copies_field(fid, copies):
    """How the detector saw planes that are not of 8 or 16 bits."""
    return " ".join(
        f"Field {fid}: the detector saw channel {cid} ({record['source_dtype']}) as a 16-bit copy, step = (value - "
        f"{record['value_of_step_0']:g}) x {record['steps_per_unit']:g}, rounded ({record['rule']}"
        + (f"; {record['pixels_without_a_number']} pixels without a number as step 0" if record["pixels_without_a_number"] else "")
        + (f"; {record['values_below_the_line'] + record['values_above_the_line']} values beyond the ends cut to them"
           if record["values_below_the_line"] + record["values_above_the_line"] else "")
        + "). The measurement used the original values." for cid, record in sorted(copies.items())
    ) + " Thresholds and other brightnesses in the settings and records of the detector are values of the image, not steps."


def _values_line(report):
    """What the measured values are; only for the 8 and 16 bits without a sign that were always taken as before."""
    records = [entry for table in report["field_tables"].values() for entry in table["channel_provenance"]]
    kinds = {entry["dtype"] for entry in records}
    types = sorted(kinds - {"uint8", "uint16"})
    missing = sum(entry.get("missing_pixels", 0) for entry in records)
    if not types:
        return "Measurement uses unchanged native 8/16-bit grayscale values. Display LUTs are not measurements."
    return ("Measurement uses the unchanged native values of every channel ("
            + ", ".join([*(["8/16-bit integers"] if kinds - set(types) else []), *types])
            + "), summed in 64-bit floats. Display LUTs are not measurements."
            + (f" {missing} pixels that hold no number (NaN or infinite) were left out of every value and are counted per "
               "region (missing_pixels)." if missing else ""))


def _saturation_lines(report):
    """Which pixels count as saturated, for the channels where they are not simply those at the end of 8 or 16 bits."""
    found = Counter((entry["channel"]["channel_id"], record["limit"], record["found_by"], record.get("of_added_planes", False),
                     record.get("elsewhere_unknown", False))
                    for table in report["field_tables"].values() for entry in table["channel_provenance"]
                    if (record := entry.get("saturation")))
    words = {"type": "the end of the type of the file", "recorded_bits": "the end of the bits that the file records",
             "values": "a limit that shows in the values: far more pixels hold it than the values just below it"}
    said = [f"channel {cid} of {count} field{'' if count == 1 else 's'}: "
            + ("unknown, because the values were calculated after the image was taken and show no limit" if limit is None else
               f"{limit:.10g}, {words[found_by]}" + (", in any of the planes that were added along Z" if added else "")
               + (" (unknown for regions without such a pixel, because the values were calculated after the image was taken)" if hidden else ""))
            for (cid, limit, found_by, added, hidden), count in sorted(found.items(), key=str)]
    return [f"The storage-limit fraction counts the pixels at the largest value that the image can hold (rule {SATURATION_RULE}). "
            "Where that is not the end of an 8 or 16-bit file: " + "; ".join(said) + "."] if said else []


def region_methods(config, report, provenance):
    check_report(report, config)
    return _region_methods(config, report, provenance)


def _region_methods(config, report, provenance):
    request = _request(config)
    area_only = request.measurement is not None and request.measurement.mode == "area_only"
    raw_only = request.measurement is not None and request.measurement.mode == "raw_intensity"
    nuclear = isinstance(request.recipe, (RegionNuclearRecipe, AdoptedNuclearRecipe, ScaledNuclearRecipe, AutoScaledNuclearRecipe, SizedNuclearRecipe))
    initial = ("Initial masks: a confirmed nuclear-stain channel was submitted to the fixed offline Fiji/StarDist 2D "
               "Versatile (fluorescent nuclei) model. This model defines nuclei, not whole cells or nucleoli."
               if nuclear else f"Initial masks: {request.recipe.source}; no automatic detector was executed in this recipe.")
    signal = isinstance(request.recipe, RegionSignalRecipe)
    if isinstance(request.recipe, RegionCellposeRecipe):
        initial = _cellpose_initial(request.recipe.detector)
    if signal:
        initial = ("Initial masks: Fiji/ImageJ thresholding and connected components on the defining channel. "
                   "These exploratory signal-positive areas do not establish biological positivity, nuclei or nucleoli.")
    compartment = isinstance(request.recipe, RegionCompartmentRecipe)
    if compartment:
        initial = ("Initial masks: within-nucleus NCL-enriched candidates from the recorded Fiji compartment detector. "
                   "Nucleoplasm is the source nucleus minus the candidate union only for eligible classified nuclei. "
                   "Unclassified or failed nuclei are retained as missing parents, never whole-nucleus substitutes.")
        initial = _compartment_initial(request.recipe) or initial
    lines = ["# Cytellect region measurement Methods", "",
             "Generated from recorded settings; review the biological definitions before publication.", "",
             (f"Methods template {AREA_METHODS_VERSION}; region measurement protocol 2.0.0." if area_only else
              f"Methods template {METHODS_VERSION}; region measurement protocol 1.0.0."),
             f"Analysis revision: {report['revision_id']}.",
             f"Region definition: {request.recipe.label}; logical ID {request.recipe.region_set_id}.",
             initial,
             "Saved integer labels in original image coordinates define measured pixel unions. "
             "A region ID does not by itself establish a whole biological cell.",
             _values_line(report),
             ("Area-only measurement was requested. No fluorescence summary, signal-saturation fraction or "
              "background correction was calculated; unavailable values are null with explicit not-requested reasons." if area_only else
              "For each channel, a user-confirmed ROI outside all measured regions supplies the background median. "
             "Raw mean, midpoint median and pixel sum are reported with their background-subtracted counterparts. "
              "Negative corrected intensities remain signed; integrated intensity is not concentration."),
             ("Physical area requires confirmed X and Y pixel sizes; otherwise only pixel area is available." if area_only else
              "Physical area requires confirmed X and Y pixel sizes; otherwise only pixel area is available. "
              "Storage-limit and confirmed acquisition-saturation fractions are distinct; unknown limits remain missing."),
             *_saturation_lines(report), ""]
    if raw_only:
        lines[4] = f"Methods template {'1.6.0' if has_rings(request.measurement, request.recipe.region_set_id) else '1.5.0' if finds_background(request.measurement) else '1.3.0'}; region measurement protocol 3.0.0."
        lines = [line for line in lines if not line.startswith("For each channel, a user-confirmed ROI")]
        lines.append("Raw mean, midpoint median and pixel sum use unchanged source pixels. "
                     + ("The level of the background was found for every field and channel and recorded "
                        f"({background_level.ALGORITHM} {background_level.PROTOCOL_VERSION}); it is not subtracted from these values, and corrected values remain null (background_not_established)."
                        if finds_background(request.measurement) else
                        "No background has been established; corrected values remain null (background_not_established)."))
        if has_rings(request.measurement, request.recipe.region_set_id):
            lines.append(f"Around every nucleus the mean of a ring was measured ({stain_ring.VERSION}): the pixels in no nucleus, more than {stain_ring.GAP_UM:g} and at most "
                         f"{stain_ring.REACH_UM:g} µm from its outline (at least one pixel) and nearer to it than to every other nucleus. Without a recorded pixel size the middle nucleus of the "
                         f"image was taken to be {stain_ring.NUCLEUS_UM:g} µm wide. A nucleus without any such pixel has no ring.")
    if request.measurement is not None and request.measurement.mode == "automatic_background":
        lines[4] = "Methods template 1.4.0; region measurement protocol 4.0.0."
        lines = [line for line in lines if not line.startswith("For each channel, a user-confirmed ROI")]
        lines.append("An automatic background candidate is calculated by the recorded protocol, excluding measured regions and all source nuclei when applicable. Its median is subtracted from raw means and medians; area times the median is subtracted from integrated intensity. Negative values remain signed. Unavailable candidates retain raw values and explicit missing corrected values. This candidate is not a researcher-confirmed background ROI.")
    display_fields = [fid for fid in request.field_ids
                      if config["field_snapshot"][fid]["image_info"].get("input_mode") == "display-rgb"]
    if display_fields:
        lines = [line.replace("Measurement uses unchanged native 8/16-bit grayscale values. Display LUTs are not measurements.",
                              "Native inputs retain original grayscale pixels; display RGB inputs use the conversion below.")
                 .replace("use unchanged source pixels", "use the recorded input measurement plane") for line in lines]
        lines.append("Display-RGB input transform 1.0.0: max(R,G,B), ignoring alpha, at original resolution. "
                     "These intensities are display-code values (0–255), not acquired raw fluorescence. "
                     "Acquisition LUTs, clipping and gamma cannot be reversed. Original TIFFs and input mode are retained for replay.")
        lines.append("Display-RGB fields: " + ", ".join(display_fields) + ".")
    if isinstance(request.recipe, (AdoptedNuclearRecipe, ScaledNuclearRecipe, AutoScaledNuclearRecipe, SizedNuclearRecipe)):
        lines = [line.replace("a confirmed nuclear-stain channel", "the adopted nuclear-role channel") for line in lines]
        lines.append(f"Nuclear role evidence: {request.recipe.nuclear_role_source}; adoption does not certify segmentation quality.")
    # How the size of the detection copy was chosen. Every field says so itself: a set can hold fields that were sized
    # in different ways, each of which belongs to a version of the recipe.
    scales = {fid: (provenance.get("fields", {}).get(fid, {}).get("detector") or {}).get("detection_scale") or {}
              for fid in request.field_ids}
    protocols = {scale["protocol"] for scale in scales.values() if scale.get("protocol")}
    if not protocols and isinstance(request.recipe, (AutoScaledNuclearRecipe, SizedNuclearRecipe)):
        protocols = {request.recipe.detection_scale}
    if isinstance(request.recipe, (RegionNuclearRecipe, AdoptedNuclearRecipe, ScaledNuclearRecipe, AutoScaledNuclearRecipe, SizedNuclearRecipe)):
        detector = request.recipe.detector
        versions = " and ".join(sorted({SCALE_RECIPES.get(protocol, request.recipe.version) for protocol in protocols})) or request.recipe.version
        lines.extend([
            (f"Nuclear recipe {versions}; defining channel {request.recipe.defining_channel_id}."
             if isinstance(request.recipe, (AdoptedNuclearRecipe, ScaledNuclearRecipe, AutoScaledNuclearRecipe, SizedNuclearRecipe)) else
             f"Nuclear recipe {request.recipe.version}; confirmed defining channel {request.recipe.defining_channel_id}."),
            f"Detection normalization percentiles {detector.percentile_low:g}–{detector.percentile_high:g}; "
            f"probability threshold {detector.probability:g}; NMS threshold {detector.nms:g}.",
            "Saved labels use original image coordinates. Detection preprocessing does not alter "
            "measurement pixels. Corrected labels are preserved when metadata/background changes or a batch expands.",
        ])
    if isinstance(request.recipe, ScaledNuclearRecipe):
        lines.append(f"Requested detection maximum side: {request.recipe.detection_max_side_px} px; "
                     "no upscaling. Runtime capacity can reduce detection further. "
                     "The actual transform is recorded per field; measurements retain original pixels.")
    if len(protocols) > 1:
        lines.append(_mixed_ways(scales))
    for protocol in sorted(protocols):
        if protocol in (PROTOCOL_1_2, SIZED_PROTOCOL):
            lines.append(_sized_methods(protocol))
            continue
        flattened = protocol != "nuclear-size/1.0.0"
        lines.append(f"Detection scale: {protocol}. Per field, the typical nucleus diameter was "
                     "estimated from the nuclear channel (block mean to a <=512 px grid, Gaussian sigma 2 grid px, "
                     + ("subtraction of the large-scale background by a grey opening with a square of a quarter of the "
                        "grid's long side, " if flattened else "")
                     + "Otsu threshold, hole filling, area-weighted median component), and the detection copy was "
                     "reduced so that this "
                     f"diameter is about {TARGET_DIAMETER_PX} px; small images are not enlarged. StarDist segments "
                     "nuclei of the size range of its training data (Schmidt et al. 2018). The estimate and the "
                     "detection size are recorded per field; label edges are coarser by the reduction factor and can be "
                     "corrected; measurements retain original pixels.")
    if signal:
        lines.append(f"Signal detector protocol 1.0.0; recipe {request.recipe.version}; "
                     f"defining channel {request.recipe.defining_channel_id}; settings "
                     + json.dumps(request.recipe.detector.model_dump(mode="json"), sort_keys=True) + ".")
    if others := config.get("nuclear_channels"):
        lines.append("The nuclei have another channel ID in some fields: " + ", ".join(f"{fid} {cid}" for fid, cid in sorted(others.items())) + ".")
    for fid in request.field_ids:
        info = RegionImageInfo.model_validate(config["field_snapshot"][fid]["image_info"])
        labels = "; ".join(f"{channel.channel_id}: {channel.label} (stain: {channel.stain or 'not recorded'})"
                           for channel in info.channels)
        lines.append(f"Field {fid}: {labels}.")
        if info.reading is not None:
            lines.append(f"Field {fid}: {methods_sentence(info.reading.model_dump())}")
        event = provenance.get("fields", {}).get(fid, {}).get("detector")
        if event and event.get("copies_seen_by_the_detector"):
            lines.append(_copies_field(fid, event["copies_seen_by_the_detector"]))
        if (nuclear or signal or compartment) and event:
            engine = event.get("engine", {})
            if compartment:
                lines.append(f"Field {fid} nuclear source: " + json.dumps(provenance["fields"][fid].get("nuclear_source"), sort_keys=True) + ".")
                lines.append(f"Field {fid} nucleolar detector settings: " + request.recipe.detector.model_dump_json() + ".")
                if engine.get("nucleolar_thresholds") is not None:
                    lines.append(f"Field {fid} recorded nuclear thresholds: " + json.dumps(engine["nucleolar_thresholds"], sort_keys=True) + ".")
                lines.append(f"Field {fid} compartment parent states: " + json.dumps({key: engine.get(key) for key in ("nucleolar_states", "parent_ids", "eligible_nucleus_ids", "excluded_nucleus_ids", "missing_parent_count", "missing_parent_reasons", "nucleoplasm_missing_reasons", "compartment_missing_parent_count")}, sort_keys=True) + ".")
            if engine.get("nuclear_detector_protocol_version") in ("1.1.0", "1.2.0"):
                transform = engine["coordinate_transform"]
                lines.append(
                    f"Field {fid} detection protocol {engine['nuclear_detector_protocol_version']}: original image {transform['original_shape_yx']} YX; "
                    f"detection image {transform['detection_shape_yx']} YX; "
                    f"scale X={transform['scale_x']}, Y={transform['scale_y']}. "
                    "Detection-only resizing uses anti-aliased bilinear interpolation and numpy-rint to source dtype. "
                    "Labels are restored by nearest-neighbour pixel-centre mapping to original coordinates. "
                    "Measurement uses the original-resolution measurement planes. "
                    "Reduced detection resolution may change segmentation and requires inspection.")
            if engine.get("nuclear_detector_protocol_version") == "1.3.0":
                lines.append(_tiles_field(fid, engine))
            if scales[fid]:
                lines.append(_sized_field(fid, scales[fid]))
            lines.append(f"Field {fid} detector origin: revision {event.get('origin_revision_id')}; "
                         f"executed in this attempt: {event.get('executed_this_attempt')}; "
                         f"source pixels SHA-256: {event.get('input_sha256')}; "
                         f"model SHA-256: {engine.get('model_sha256', 'unavailable')}.")
        elif nuclear:
            lines.append(f"Field {fid}: no successful detector origin is recorded; inspect the retained failure ledger.")
    infos = [config["field_snapshot"][fid]["image_info"] for fid in request.field_ids]
    if any(info.get("reading") for info in infos):
        lines = [re.sub(r"^Measurement uses (?=.*unchanged native)", "Measurement uses, where a field does not say otherwise, ", line) for line in lines]
        lines.append("Imported fields are measured and replayed from `<field_id>/ome.tif`, which holds the planes taken from the chosen files; these are "
                     "named in revision.json with their SHA-256 and stay unchanged in the workspace.")
    lines.extend(["", f"Unresolved failed fields: {len(report.get('field_failures', []))}; "
                  f"explicitly excluded failed fields: {len(report.get('excluded_failed_fields', []))}.",
                  "Failures, absent regions, exclusions and missing calibration/saturation are retained in measurements.json. "
                  "Exclusions do not overwrite raw measurements. Independent replication is not inferred from regions or fields.",
                  "Descriptive figures display observations without inferential confidence intervals or p-values. "
                  "Experimental-unit comparisons, when present, have separately recorded design, acquisition review, "
                  "aggregation, contrast families, missingness and statistical Methods.",
                  "Replay validates original file hashes and remeasures the saved masks of successfully measured fields. "
                  "Failed/unmeasured fields are preserved diagnostically and are not reclassified by replay. "
                  "No model download or automatic segmentation is executed.",
                  f"Scientific source identity: {provenance.get('software', {}).get('source_sha256', 'unavailable')}.",
                  "Original images are excluded unless explicitly requested. This bundle contains research information; keep it private.", ""])
    if config.get("workspace_selection"):
        lines.extend(["Workspace adoption ledger (fields excluded by the user with their reasons, and images that were not registered with their file names and reason codes; the latter are technical missing data, not exclusions):",
                      json.dumps(config["workspace_selection"], ensure_ascii=False, sort_keys=True), ""])
    return "\n".join(lines + planning_methods(config))


def _intensity_source(info):
    reading = info.get("reading") or {}
    if info.get("input_mode") == "display-rgb":
        return "display_code_max_rgb"
    if reading.get("exported") and reading["format"] in FOR_A_SCREEN:
        return "display_code_rgb"
    return "sum_of_z_planes" if summed(info) else "acquired_grayscale"


def _long_rows(report, config):
    exclusions = {(item["field_id"], item.get("region_id")): item["reason"] for item in report["exclusions"]}
    for fid in sorted(report["field_tables"]):
        table = report["field_tables"][fid]
        channels = {item["channel"]["channel_id"]: item["channel"] for item in table["channel_provenance"]}
        metadata = config["field_snapshot"][fid]["metadata"]
        for row in table["rows"]:
            channel = channels[row["channel_id"]]
            reason = exclusions.get((fid, None)) or exclusions.get((fid, row["region_id"]))
            yield {**row, "region_label": table["region_set"]["label"],
                   "channel_label": channel["label"], "stain": channel["stain"],
                   "input_mode": config["field_snapshot"][fid]["image_info"].get("input_mode", "native"),
                   "intensity_source": _intensity_source(config["field_snapshot"][fid]["image_info"]),
                   **metadata, "excluded": bool(reason), "exclusion_reason": reason}


def _write_long_rows(path: Path, report, config) -> None:
    columns = dict.fromkeys(key for row in _long_rows(report, config) for key in row)
    write_csv(path, _long_rows(report, config), columns=list(columns))


def uses_compartment_summary(spec):
    return isinstance(spec, dict) and (spec.get("selection") or {}).get("source") == "compartment-summary"


def _uses_common_statistics(result):
    from .common_statistics_contracts import COMMON_COMPARISONS

    return (result.get("analysis_kind") == "region-association"
            or (result.get("analysis_kind") == "region-comparison"
                and result.get("region_comparison_version") in COMMON_COMPARISONS))


def _statistics_methods_template(result):
    if _uses_common_statistics(result):
        from .common_statistics_figures import CommonStatisticsMethodsTemplate

        return CommonStatisticsMethodsTemplate.model_validate(
            result.get("figure", {}).get("common_statistics_methods")
        ).model_dump(mode="json")
    from .statistical_methods import saved_methods_template

    return saved_methods_template(result)


def _descriptive_shapes(result, dependencies, config):
    if result["spec"]["selection"]["metric"] not in ("nucleolar_eccentricity", "largest_nucleolus_fraction", "nucleolar_circularity"):
        return None
    from .nucleolar_shape import nucleolar_eccentricity
    from .region_export_dependencies import checked_parent

    shapes = {}
    for fid, entry in dependencies.items():
        shape = config["field_snapshot"][fid]["image_info"]["shape"]
        _, nuclei = checked_parent(entry, "nuclear", shape)
        _, nucleoli = checked_parent(entry, "nucleolar", shape)
        shapes[fid] = nucleolar_eccentricity(nuclei, nucleoli)
    return shapes


def _recompute_statistics(report, config, result, dependencies=None, provenance=None, features=None):
    """A saved result, calculated again: by the rules of today, or by those of its time if it was saved before (older_results.py)."""
    today = _calculate_statistics(report, config, result, dependencies, provenance, features)
    if _matches(result, today):
        return _as_written(result, today)
    for time in reversed(TIMES[:-1]):
        with as_before(time):
            older = _calculate_statistics(report, config, result, dependencies, provenance, features)
        if _matches(result, older):
            return _as_written(result, older)
    return today


def _as_written(saved, calculated):
    """Without the parts that are empty and that the saved result does not know."""
    return {key: value for key, value in calculated.items() if key in saved}


def _matches(saved, calculated) -> bool:
    return all(saved.get(key) == value for key, value in calculated.items())


def _calculate_statistics(report, config, result, dependencies, provenance, features):
    from .descriptive import describe_regions
    from .descriptive_contracts import parse_descriptive_request
    from .region_export_dependencies import inputs
    nuclear, summaries, _ = inputs(dependencies or {}, report, config)
    _statistics_methods_template(result)
    if result.get("analysis_kind") not in ("descriptive", "region-comparison", "region-association") or result.get("source_kind") != "region-2d":
        raise ValueError("region_export_statistics_unsupported")
    if result.get("revision_id") != report["revision_id"]:
        raise ValueError("region_export_statistics_revision_mismatch")
    confirmed_at = (config.get("review_record") or {}).get("confirmed_at")
    if isinstance(confirmed_at, bool) or not isinstance(confirmed_at, (int, float)):
        raise ValueError("region_export_statistics_review_required")
    if not math.isfinite(confirmed_at) or confirmed_at <= 0:
        raise ValueError("region_export_statistics_review_required")
    if config.get("exclusions", []) != report.get("exclusions", []):
        raise ValueError("region_export_statistics_source_mismatch")
    # The shared adapter enforces coverage, explicit exclusions, channel identity,
    # units and source selection; exporting a figure cannot bypass those checks.
    if _uses_common_statistics(result):
        from .common_statistics import analyze_region_association, analyze_region_comparison
        from .common_statistics_contracts import parse_common_statistics_request

        request = parse_common_statistics_request(result["spec"])
        if request.mode == "region-association":
            calculated = analyze_region_association(report, config, request, nuclear=nuclear, features=features)
        else:
            calculated = analyze_region_comparison(report, config, request, summaries=summaries, nuclear=nuclear,
                                                    shapes=_descriptive_shapes(result, dependencies or {}, config),
                                                    features=features)
    elif result["analysis_kind"] == "region-comparison":
        from .region_comparison import compare_regions
        from .region_comparison_contracts import RegionComparisonRequest

        calculated = compare_regions(report, config, RegionComparisonRequest.model_validate(result["spec"]))
    else:
        if uses_compartment_summary(result.get("spec")):
            from .compartment_observations import describe_compartment_summary
            calculated = describe_compartment_summary(report, config["field_snapshot"],
                parse_descriptive_request(result["spec"]), summaries, nuclear=nuclear,
                shapes=_descriptive_shapes(result, dependencies or {}, config))
        elif result["spec"]["selection"]["source"] == "field-summary":
            from .field_summary_source import describe_field_summary
            calculated = describe_field_summary(report, config["field_snapshot"], parse_descriptive_request(result["spec"]), nuclear=nuclear)
        else:
            calculated = describe_regions(report, config["field_snapshot"], parse_descriptive_request(result["spec"]),
                                          nuclear=nuclear, features=features)
    calculated["revision_id"] = report["revision_id"]
    if result.get("analysis_kind") == "descriptive":
        from .experiment_strata import with_stratum

        with_stratum(calculated, config)
    if result.get("analysis_kind") == "descriptive" and result.get("source_review") != "automatic_unreviewed":
        from .compartment_review import with_compartment_missing

        with_compartment_missing(calculated, config)
    if result.get("source_review") == "automatic_unreviewed":
        if config.get("recipe", {}).get("version") not in ("1.2.0", "1.3.0", "1.4.0", "1.5.0", "1.7.0", "1.9.0") or result["spec"].get("mode") != "descriptive":
            raise ValueError("region_export_statistics_unrecognized_fields")
        calculated["source_review"] = "automatic_unreviewed"
    if "mask_corrections" in result:
        from .mask_corrections import with_mask_corrections

        if provenance is None:
            raise ValueError("region_export_statistics_source_mismatch")
        with_mask_corrections(calculated, report, provenance)
    if result.get("record") is not None:
        from .experiment_comparison_result import with_record

        if provenance is None:
            raise ValueError("region_export_statistics_source_mismatch")
        with_record(calculated, report, config, provenance, result["record"])
    if set(result) - (set(calculated) | {"figure"}):
        raise ValueError("region_export_statistics_unrecognized_fields")
    return calculated


def _render_statistics(calculated, folder, *, methods_template=None, saved_figure=None):
    if _uses_common_statistics(calculated):
        from .common_statistics_figures import render_common_statistics

        version = (saved_figure or {}).get("common_statistics_figure_version", "1.0.0")
        return render_common_statistics(calculated, folder, methods_template=methods_template,
                                        figure_version=version)
    if calculated["analysis_kind"] == "region-comparison":
        from .region_comparison_figures import render_region_comparison

        return render_region_comparison(calculated, folder, methods_template=methods_template)
    from .descriptive_figures import render_descriptive

    return render_descriptive(calculated, folder, methods_template=methods_template)


def build_region_bundle(destination: Path, *, report, config, provenance, mask_files,
                        raw_files=(), statistics_results=(), statistics_roots=(), include_raw=False,
                        omitted_statistics=(), dependencies=None, features=None, outline_files=None):
    """Bundle owned server paths only; public URL/access checks belong to the API. ``features`` carries the
    nuclear-features/1.0.0 values of nuclear shape or signal results (worker ``load_nuclear_features``). ``outline_files``: field ->
    channel -> the plane with the largest values along Z, for channels that are sums; it shows their saturated pixels.

    ``statistics_results`` are taken one at a time, and may be read as they are asked for: each names every region of the
    experiment, and the memory of a job has no room for those of several measures of a thousand images together."""
    request = _request(config)
    check_report(report, config)
    if report.get("analysis_kind") != "region-2d" or report.get("recipe") != request.recipe.model_dump(mode="json"):
        raise ValueError("region_bundle_report_mismatch")
    mask_files = dict(mask_files)
    if set(mask_files) != set(report["field_masks"]):
        raise ValueError("region_bundle_masks_incomplete")
    statistics_roots = dict(statistics_roots)
    dependencies = dependencies or {}
    for fid, entry in dependencies.items():
        if entry.get("nuclear", {}).get("identity") != provenance.get("fields", {}).get(fid, {}).get("nuclear_source"):
            raise ValueError("region_bundle_parent_identity_mismatch")
    from .region_export_dependencies import inputs
    _, _, background_exclusions = inputs(dependencies, report, config)
    for fid, table in report["field_tables"].items():
        if finds_background(request.measurement):
            labels = np.load(mask_files[fid], allow_pickle=False, mmap_mode="r")
            extra = background_exclusions.get(fid)
            excluded = occupied_sha256(Occupied((labels,) if extra is None else (labels, extra)))
            for channel in table["channel_provenance"]:
                bg = channel["background"]
                if bg["additional_exclusion"] != (extra is not None) or bg["exclusion_mask_sha256"] != excluded:
                    raise ValueError("region_bundle_background_exclusion_mismatch")
    created = not destination.exists()
    destination.mkdir(parents=True, exist_ok=True)
    archive_path = destination / "analysis.zip"
    try:
        with _Bundle(archive_path, destination / "bundle") as bundle:
            _fill_bundle(bundle, destination, report=report, config=config, provenance=provenance, request=request,
                         mask_files=mask_files, raw_files=raw_files, statistics_results=statistics_results,
                         statistics_roots=statistics_roots, include_raw=include_raw, omitted_statistics=omitted_statistics,
                         dependencies=dependencies, features=features, outline_files=outline_files or {})
    except BaseException:
        # A refused export leaves nothing that could be taken for one, unless another program holds it.
        for path in (archive_path, destination / "methods.md"):
            with suppress(OSError):
                path.unlink()
        if created:
            with suppress(OSError):
                destination.rmdir()
        raise
    return archive_path


class _Bundle:
    """The ZIP of an export, written while its files are made. They are made below `content` and leave it with `pack`, so
    that the outlines of a thousand fields are never on the disk a second time beside the archive."""

    def __init__(self, archive_path: Path, content: Path):
        self.archive_path, self.content = archive_path, content
        self.hashes: dict[str, str] = {}

    def __enter__(self):
        self.content.mkdir(exist_ok=False)
        self.archive = zipfile.ZipFile(self.archive_path, "w", compression=zipfile.ZIP_DEFLATED)
        return self

    def __exit__(self, *failure):
        try:
            # Listed by name, whatever order they were made in.
            self.archive.infolist().sort(key=lambda entry: entry.filename.split("/"))
            self.archive.close()
        finally:
            shutil.rmtree(self.content, ignore_errors=True)

    def add(self, name: str, source: Path, digest: str | None = None) -> None:
        """A file that stays where it is. `digest`: its SHA-256, when the caller has just checked it."""
        entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
        entry.compress_type = zipfile.ZIP_DEFLATED
        entry.external_attr = 0o600 << 16
        self.hashes[name] = digest or sha256(source)
        with source.open("rb") as stream, self.archive.open(entry, "w", force_zip64=source.stat().st_size > ZIP_WITHOUT_LARGE_FILES) as target:
            copy_stream(stream, target)

    def pack(self) -> None:
        """Moves the files made so far into the archive. One that another program holds (Windows; `held_files`) is in it all
        the same, and is deleted by a later call or at the end."""
        for path in sorted(path for path in self.content.rglob("*") if path.is_file()):
            name = path.relative_to(self.content).as_posix()
            if name not in self.hashes:
                self.add(name, path)
            with suppress(PermissionError):
                path.unlink()
        for folder in self.content.iterdir():
            shutil.rmtree(folder, ignore_errors=True)


def _add_statistics(bundle: _Bundle, *, report, config, provenance, statistics_results, statistics_roots, dependencies, features):
    """Each saved result, calculated again from the measurements and drawn; one that differs refuses the export."""
    content = bundle.content
    results, index = iter(statistics_results), 0
    while (result := next(results, None)) is not None:
        calculated = _recompute_statistics(report, config, result, dependencies, provenance, features)
        if not _matches(result, calculated):
            raise ValueError("region_export_statistics_source_mismatch")
        folder = content / "statistics" / str(index)
        if calculated["analysis_kind"] == "descriptive" and "figure_policy" in calculated["spec"]:
            from .descriptive_output import copy_descriptive_output

            if index not in statistics_roots:
                raise ValueError("descriptive_output_source_required")
            figure = copy_descriptive_output(result, Path(statistics_roots[index]), folder)
        else:
            template, saved_figure = _statistics_methods_template(result), result.get("figure")
            del result  # Its regions are the calculated ones, which are drawn next.
            figure = _render_statistics(calculated, folder, methods_template=template, saved_figure=saved_figure)
        _json(folder / "result.json", {**calculated, "figure": figure})
        bundle.pack()
        index += 1


def _fill_bundle(bundle: _Bundle, destination: Path, *, report, config, provenance, request, mask_files, raw_files,
                 statistics_results, statistics_roots, include_raw, omitted_statistics, dependencies, features, outline_files):
    content = bundle.content
    # First: what refuses the export is found before anything else is made.
    _add_statistics(bundle, report=report, config=config, provenance=provenance, statistics_results=statistics_results,
                    statistics_roots=statistics_roots, dependencies=dependencies, features=features)
    _json(content / "measurements.json", report)
    _json(content / "revision.json", {"id": report["revision_id"], "config": config})
    _json(content / "provenance.json", provenance)
    _json(content / "environment.json", environment())
    if dependencies:
        for fid, entry in dependencies.items():
            folder = _safe_path(content, f"dependencies/{fid}")
            folder.mkdir(parents=True)
            _json(folder / "sources.json", {key: value for key, value in entry.items() if not key.endswith("_labels")})
            for kind in ("nuclear", "nucleolar"):
                if kind in entry:
                    save_plane(folder / f"{kind}.npy", entry[kind + "_labels"], np.uint32)
            bundle.pack()
    _write_long_rows(content / "regions.csv", report, config)
    write_csv(content / "field-outcomes.csv", [{"field_id": fid, "outcome": status}
                                                for fid, status in report["field_outcomes"].items()])
    for fid, source in sorted(mask_files.items()):
        record = report["field_masks"][fid]
        source = Path(source)
        if source.stat().st_size != record["file"]["bytes"] or sha256(source) != record["file"]["sha256"]:
            raise ValueError("region_bundle_mask_file_mismatch")
        labels = np.load(source, mmap_mode="r", allow_pickle=False)
        validate_label_array(labels)
        if _array_hash(labels, "<u4") != record["mask_sha256"] or list(labels.shape) != record["shape"]:
            raise ValueError("region_bundle_mask_pixels_mismatch")
        folder = _safe_path(content, f"masks/{fid}")
        folder.mkdir(parents=True)
        bundle.add(f"masks/{fid}/labels.npy", source, record["file"]["sha256"])
        _write_label_tiff(folder / "labels.tif", labels)
        write_rois(labels, folder / "regions-rois.zip")
        for cid, where in _saturated_planes(fid, report, config, dependencies, outline_files).items():
            np.save(_safe_path(folder, f"saturated-{cid}.npy"), where, allow_pickle=False)
        # Failed fields may have invalid background geometry; its original input
        # is retained in config, without falsely exporting a confirmed raster.
        if fid in report["field_tables"] and request.measurement is None:
            for cid, background in request.backgrounds[fid].items():
                mask = polygon_mask(labels.shape, background.polygon)
                np.save(_safe_path(folder, f"background-{cid}.npy"), mask, allow_pickle=False)
        bundle.pack()
    raw_manifest = []
    if include_raw:
        raw_files = list(raw_files)
        expected = {f"{fid}/{slot}.tif": record for fid, snapshot in config["field_snapshot"].items()
                    for slot, record in snapshot["image_info"]["inputs"].items()}
        if len(raw_files) != len(expected) or {name for name, _ in raw_files} != set(expected):
            raise ValueError("region_raw_inputs_incomplete")
        for name, source in raw_files:
            _safe_path(content, f"raw/{name}")
            source = Path(source)
            if source.stat().st_size != expected[name]["bytes"] or sha256(source) != expected[name]["sha256"]:
                raise ValueError("region_raw_input_mismatch")
            bundle.add(f"raw/{name}", source, expected[name]["sha256"])
            raw_manifest.append({"path": f"raw/{name}", "sha256": expected[name]["sha256"]})
    if omitted_statistics:
        # Recorded, not silently dropped: these saved results cannot be replayed from this bundle.
        _json(content / "statistics-omitted.json", list(omitted_statistics))
    methods = _region_methods(config, report, provenance)
    (content / "methods.md").write_text(methods, encoding="utf-8")
    (destination / "methods.md").write_text(methods, encoding="utf-8")
    (content / "replay.py").write_text(
        '"""Use the locked Cytellect environment recorded in this bundle."""\n'
        'from cytellect_analysis.region_exports import main\n'
        'if __name__ == "__main__":\n    main()\n', encoding="utf-8")
    (content / "REPLAY.md").write_text(
        "# Reproduce region measurements\n\nUse the exact source/environment recorded in provenance.json and environment.json.\n\n"
        "    python replay.py --bundle-dir . --raw-dir /private/originals --output-dir /private/replayed\n\n"
        "Originals are mapped to `<field_id>/<internal_slot>.tif` from revision.json. Use `--raw-dir raw` only "
        "when source files were explicitly included. Every original file needed by a successfully measured field "
        "is hash-checked. Saved corrected labels are canonical; segmentation is not rerun. Failed/unmeasured "
        "fields remain diagnostic and are not reassessed. Descriptive or experimental-unit figures are regenerated "
        "from the recorded selector, design and source metadata. A zero exit status confirms regenerated "
        "measurements and statistical values equal the saved values. "
        "It does not confirm biological annotation correctness. Keep input and output directories private.\n", encoding="utf-8")
    bundle.pack()
    _json(content / "manifest.json", {
        "format": DEPENDENT_FORMAT if dependencies else bundle_format(request.measurement),
        "revision_id": report["revision_id"], "raw_included": include_raw, "raw_files": raw_manifest,
        "replay_scope": "saved masks of measured fields -> measurements -> recorded statistics and figures; failures preserved",
        "files": dict(bundle.hashes),
    })
    bundle.pack()


def _saturated_planes(fid, report, config, dependencies, outline_files) -> dict[str, np.ndarray]:
    """Of the channels of a field that are sums along Z: which pixels are saturated. The bundle has the sums, and not the planes."""
    source = dependencies.get(fid, {}).get("nuclear", {}).get("report", {})
    entries = [entry for tables in (report["field_tables"], source.get("field_tables", {})) if fid in tables
               for entry in tables[fid]["channel_provenance"] if (entry.get("saturation") or {}).get("of_added_planes")]
    planes = {}
    for entry in entries:
        record, cid = SaturationRecord.model_validate(entry["saturation"]), entry["channel"]["channel_id"]
        if record.limit is None:
            continue
        file = Path(outline_files[fid][cid])
        saved = config["field_snapshot"][fid]["image_info"]["outline_arrays"][cid]
        if file.stat().st_size != saved["bytes"] or sha256(file) != saved["sha256"]:
            raise ValueError("region_raw_input_mismatch")
        where = saturated_pixels(Limit(record, record.limit, np.load(file, mmap_mode="r", allow_pickle=False)))
        if where is not None:
            planes[cid] = where
    return planes


def _write_label_tiff(path: Path, labels: np.ndarray) -> None:
    if not in_bands(labels.shape):
        tifffile.imwrite(path, np.asarray(labels, dtype=np.uint32), metadata={"axes": "YX"})
        return
    target = tifffile.memmap(path, shape=labels.shape, dtype=np.uint32, metadata={"axes": "YX"})
    for rows in band_rows(labels.shape):
        target[rows] = labels[rows]
        let_go(labels, target)


def _original_planes(raw_dir: Path, fid: str, info: RegionImageInfo) -> dict[str, np.ndarray]:
    """The planes of a field, read again from its files: one for each colour, or the OME-TIFF that holds them all."""
    paths = {}
    for slot, source in info.inputs.items():
        paths[slot] = path = _safe_path(raw_dir, f"{fid}/{slot}.tif")
        if not path.is_file() or path.stat().st_size != source.bytes or sha256(path) != source.sha256:
            raise ValueError("region_replay_input_mismatch")
    if info.reading is not None:  # the import's own copy: a page for each colour, of any type and size
        with tifffile.TiffFile(paths["ome"]) as tif:
            return {channel.channel_id: page.asarray() for channel, page in zip(info.channels, tif.pages, strict=True)}
    if "ome" in paths:
        count = len(info.channels)
        stack = (read_tiff(paths["ome"], channel_indices=tuple(range(count)), max_channels=4) if count > 1
                 else [read_tiff(paths["ome"], max_channels=4)])
        return {channel.channel_id: plane for channel, plane in zip(info.channels, stack, strict=True)}
    return {channel.channel_id: read_tiff(paths[f"ch{index}"], legacy=info.input_mode == "display-rgb")
            for index, channel in enumerate(info.channels)}


def replay_region_bundle(bundle_dir: Path, raw_dir: Path, output_dir: Path):
    """Recompute successful fields with saved masks; retain failure diagnostics."""
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("format") not in (FORMAT, AREA_FORMAT, RAW_FORMAT, DEPENDENT_FORMAT):
        raise ValueError("region_bundle_format_unsupported")
    for relative, expected_hash in manifest["files"].items():
        path = _safe_path(bundle_dir, relative)
        if not path.is_file() or sha256(path) != expected_hash:
            raise ValueError("region_bundle_file_hash_mismatch")
    record = json.loads((bundle_dir / "revision.json").read_text(encoding="utf-8"))
    config = record["config"]
    request = _request(config)
    report = read_report(bundle_dir / "measurements.json")
    check_report(report, config)
    dependencies = {}
    for fid in report["field_tables"]:
        folder = _safe_path(bundle_dir, f"dependencies/{fid}")
        if (folder / "sources.json").is_file():
            required = f"dependencies/{fid}/sources.json"
            if required not in manifest["files"]:
                raise ValueError("region_bundle_file_hash_mismatch")
            entry = json.loads((folder / "sources.json").read_text(encoding="utf-8"))
            for kind in ("nuclear", "nucleolar"):
                if kind in entry:
                    if f"dependencies/{fid}/{kind}.npy" not in manifest["files"]:
                        raise ValueError("region_bundle_file_hash_mismatch")
                    entry[kind + "_labels"] = np.load(folder / f"{kind}.npy", allow_pickle=False, mmap_mode="r")
            dependencies[fid] = entry
    from .region_export_dependencies import inputs, replay_field
    provenance = json.loads((bundle_dir / "provenance.json").read_text(encoding="utf-8"))
    for fid, entry in dependencies.items():
        if entry.get("nuclear", {}).get("identity") != provenance.get("fields", {}).get(fid, {}).get("nuclear_source"):
            raise ValueError("region_bundle_parent_identity_mismatch")
    _, _, background_exclusions = inputs(dependencies, report, config)
    expected_format = DEPENDENT_FORMAT if dependencies else bundle_format(request.measurement)
    if manifest["format"] != expected_format:
        raise ValueError("region_measurement_protocol_mismatch")
    if request.measurement is not None and (
            any(re.fullmatch(r"masks/[^/]+/background-[^/]+\.npy", name) for name in manifest["files"])
            or any((bundle_dir / "masks").glob("*/background-*.npy"))):
        raise ValueError("region_area_only_backgrounds_forbidden")
    if record["id"] != report["revision_id"] or manifest["revision_id"] != report["revision_id"]:
        raise ValueError("region_bundle_revision_mismatch")
    output_dir.mkdir(parents=True, exist_ok=False)
    tables = {}
    replay_labels, replay_channels = {}, {}
    for fid in sorted(report["field_tables"]):
        info = RegionImageInfo.model_validate(config["field_snapshot"][fid]["image_info"])
        channels = _original_planes(raw_dir, fid, info)
        if any(list(array.shape) != info.shape for array in channels.values()):
            raise ValueError("region_replay_input_shape_mismatch")
        mask_record = report["field_masks"][fid]
        path = _safe_path(bundle_dir, f"masks/{fid}/labels.npy")
        labels = np.load(path, mmap_mode="r", allow_pickle=False)
        validate_label_array(labels)
        if _array_hash(labels, "<u4") != mask_record["mask_sha256"] or list(labels.shape) != mask_record["shape"]:
            raise ValueError("region_bundle_mask_pixels_mismatch")
        replay_labels[fid], replay_channels[fid] = labels, channels
        backgrounds = ({cid: polygon_mask(labels.shape, background.polygon)
                        for cid, background in request.backgrounds[fid].items()}
                       if request.measurement is None else {})
        saturated = {cid: np.load(bundle_dir / name, allow_pickle=False) for cid in channels
                     if (name := f"masks/{fid}/saturated-{cid}.npy") in manifest["files"]}
        table = measure_regions_versioned(channels, labels, backgrounds, scientific_specification(
            field_id=fid, revision_id=report["revision_id"], mask_revision_id=mask_record["mask_revision_id"],
            recipe=recipe_in(request.recipe, (report.get("nuclear_channels") or {}).get(fid)), image_info=info, measurement=request.measurement,
        ), background_exclusion=background_exclusions.get(fid) if finds_background(request.measurement) else None,
           limits=saved_limits(report["field_tables"][fid], info, channels, saturated))
        tables[fid] = table.model_dump(mode="json")
        if fid in dependencies:
            dependencies[fid] = replay_field(dependencies[fid], fid, channels, labels, table, saturated)
    reproduced = {**report, "field_tables": tables}
    _json(output_dir / "measurements.json", reproduced)
    _write_long_rows(output_dir / "regions.csv", reproduced, config)
    descriptions_match = True
    comparisons_match = True
    has_comparisons = False
    associations_match = True
    has_associations = False
    paged_outputs = []
    for path in sorted((bundle_dir / "statistics").glob("*/result.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        replayed = _recompute_statistics(reproduced, config, result, dependencies, provenance, compute_features(
            selections_of(result.get("spec")), reproduced, config["field_snapshot"], replay_labels.__getitem__,
            lambda fid, channel: replay_channels[fid][channel]))
        matches = _matches(result, replayed)
        if result["analysis_kind"] == "region-comparison":
            has_comparisons = True
            comparisons_match &= matches
        elif result["analysis_kind"] == "region-association":
            has_associations = True
            associations_match &= matches
        else:
            descriptions_match &= matches
        folder = output_dir / "statistics" / path.parent.name
        if replayed["analysis_kind"] == "descriptive" and "figure_policy" in replayed["spec"]:
            from .descriptive_output import replay_descriptive_output

            replayed["figure"] = replay_descriptive_output(result, replayed, path.parent, folder)
            paged_outputs.append({"statistics_index": path.parent.name, "status": replayed["figure"]["status"]})
        else:
            replayed["figure"] = _render_statistics(replayed, folder, methods_template=_statistics_methods_template(result),
                                                    saved_figure=result.get("figure"))
        _json(folder / "result.json", replayed)
    comparison = {
        "matched_saved_measurements": tables == report["field_tables"],
        "matched_saved_descriptions": descriptions_match,
        "measured_fields_replayed": sorted(tables),
        "unmeasured_fields_preserved_not_reassessed": sorted(set(request.field_ids or []) - set(tables)),
    }
    if has_comparisons:
        comparison["matched_saved_comparisons"] = comparisons_match
    if has_associations:
        comparison["matched_saved_associations"] = associations_match
    if paged_outputs:
        comparison["descriptive_outputs"] = paged_outputs
        comparison["descriptive_figures_ready"] = all(item["status"] == "ready" for item in paged_outputs)
    _json(output_dir / "replay-verification.json", comparison)
    return comparison


def main():
    parser = argparse.ArgumentParser(description="Replay generic measurements with verified original pixels and saved masks")
    parser.add_argument("--bundle-dir", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    result = replay_region_bundle(args.bundle_dir, args.raw_dir, args.output_dir)
    if (not result["matched_saved_measurements"] or not result["matched_saved_descriptions"]
            or not result.get("matched_saved_comparisons", True)
            or not result.get("matched_saved_associations", True)):
        raise SystemExit("region_replay_measurement_mismatch")
    if not result.get("descriptive_figures_ready", True):
        raise SystemExit("descriptive_replay_figure_unavailable")


if __name__ == "__main__":
    main()
