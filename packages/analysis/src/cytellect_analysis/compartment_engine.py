"""NCL compartments within supplied, immutable original-coordinate nuclei."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, FiniteFloat, TypeAdapter, model_validator

from .cellpose_engine import (
    RECORDED,
    CellposeDetectorSpec,
    NclCellposeDetectorSpec,
    NclParentCellposeDetectorSpec,
    answers_of_all,
    detect_cellpose,
    recording,
)
from .contracts import Recipe
from .field_bands import band_rows, in_bands, label_areas, let_go, scratch_plane
from .masks import label_pairs, validate_label_array, validate_labels
from .measurement import normalize_nucleolar_states
from .ncl_objects import NclObjectDetector, detect_ncl_objects
from .nuclear_parts import Part, detect_by_parts, needs_parts, nuclear_parts
from .nucleolar_detector_v2 import (
    NucleolarDetectorV20,
    NucleolarDetectorV21,
    NucleolarDetectorV22,
    detect_nucleoli_v2,
)
from .pixel_values import Brightness, is_plane
from .regions import RegionModel, _array_hash, plane_hash
from .steps import step_done


class NucleolarDetectorSpec(RegionModel):
    engine: Literal["fiji-nucleolar-compartments"] = "fiji-nucleolar-compartments"
    protocol_version: Literal["1.0.0"] = "1.0.0"
    smoothing_sigma_px: Annotated[FiniteFloat, Field(ge=0, le=10)] = 0.0
    minimum_area_px: Annotated[int, Field(ge=1, le=100000)] = 1
    split_touching: bool = False


class NucleolarDetectorV11(RegionModel):
    """Opt-in threshold/area controls; the saved 1.0 detector remains unchanged."""
    engine: Literal["fiji-nucleolar-compartments"] = "fiji-nucleolar-compartments"
    protocol_version: Literal["1.1.0"] = "1.1.0"
    threshold_method: Literal["otsu", "manual"] = "otsu"
    threshold: Annotated[FiniteFloat | None, Brightness.LEVEL] = None
    smoothing_sigma_px: Annotated[FiniteFloat, Field(ge=0, le=10)] = 0.0
    minimum_area_px: Annotated[int, Field(strict=True, ge=1, le=100000)] = 1
    maximum_area_px: Annotated[int, Field(strict=True, ge=1)] | None = None
    split_touching: bool = False

    @model_validator(mode="after")
    def valid_threshold_and_area(self):
        if (self.threshold_method == "manual") != (self.threshold is not None):
            raise ValueError("nucleolar_threshold_rule_invalid")
        if self.maximum_area_px is not None and self.maximum_area_px < self.minimum_area_px:
            raise ValueError("nucleolar_area_range_invalid")
        return self


NucleolarDetector = Annotated[NucleolarDetectorSpec | NucleolarDetectorV11 | NucleolarDetectorV20 | NucleolarDetectorV21 | NucleolarDetectorV22 | NclObjectDetector | CellposeDetectorSpec | NclCellposeDetectorSpec | NclParentCellposeDetectorSpec,
                              Field(discriminator="protocol_version")]


class _ControlledCompartmentRecipe(Recipe):
    """Internal fixed-bridge extension, never an alternate legacy/GFP recipe."""
    compartment_threshold_method: Literal["otsu", "manual"]
    compartment_threshold: FiniteFloat | None = None
    maximum_area_px: int | None = None


def derive_compartment_masks(
    nuclei: np.ndarray, nucleoli: np.ndarray, states: dict, *, retain_review_candidates: bool = False,
    folder: Path | None = None,
) -> tuple[dict[str, np.ndarray], dict]:
    """Require a classified candidate before deriving its complementary region.

    A detector's candidate-free result does not establish that the whole nucleus
    is biological nucleoplasm. Retain the parent and its reason in provenance,
    but do not manufacture a valid compartment mask or a zero-intensity row.
    The masks of a large field are written to ``folder`` if there is one.
    """
    validate_labels(nuclei, nucleoli)
    outcomes = normalize_nucleolar_states({"nucleolar_states": states})
    nucleus_ids = set(label_areas(nuclei))
    if set(outcomes) != nucleus_ids:
        raise ValueError("compartment_parent_states_incomplete")
    parents = {child: next(iter(under)) for child, under in label_pairs(nucleoli, nuclei).items()}
    candidate_parents = set(parents.values())
    eligible = {parent for parent, state in outcomes.items() if state == "candidate"}
    if eligible - candidate_parents:
        raise ValueError("compartment_candidate_mask_missing")
    omitted = {parent: state for parent, state in outcomes.items() if parent not in eligible}
    # A truncated sibling does not erase a valid, fully contained candidate.
    # In 1.1.0 its individual mask remains inspectable/measurable, but the parent
    # complement and aggregate are missing until researcher adoption resolves it.
    visible_parents = eligible | ({parent for parent, state in outcomes.items() if state == "review_required"}
                                  if retain_review_candidates else set())
    nucleolar_labels, nucleoplasm_labels = (
        scratch_plane(nuclei.shape, np.uint32, None if folder is None else folder / f"{name}.npy")
        for name in ("nucleoli", "nucleoplasm"))
    for rows in band_rows(nuclei.shape):
        parent = nuclei[rows]
        nucleolar_labels[rows] = np.where(np.isin(parent, sorted(visible_parents)), nucleoli[rows], 0)
        nucleoplasm_labels[rows] = np.where(np.isin(parent, sorted(eligible)) & (nucleolar_labels[rows] == 0), parent, 0)
        let_go(nuclei, nucleoli, nucleolar_labels, nucleoplasm_labels)
    kept_parents = {child: parent for child, parent in parents.items() if parent in visible_parents}
    missing_nucleoplasm = sorted(eligible - set(label_areas(nucleoplasm_labels)))
    return {"nucleoli": nucleolar_labels, "nucleoplasm": nucleoplasm_labels}, {
        "compartment_protocol_version": "1.1.0" if retain_review_candidates else "1.0.1",
        "compartment_status": "incomplete" if omitted or missing_nucleoplasm else "complete" if nucleus_ids else "no_nuclei",
        "nucleolar_states": outcomes, "parent_ids": kept_parents,
        "nuclear_count": len(nucleus_ids), "eligible_nucleus_ids": sorted(eligible),
        "excluded_nucleus_ids": omitted, "missing_parent_count": len(omitted),
        "missing_parent_reasons": dict(sorted(Counter(omitted.values()).items())),
        "compartment_missing_parent_count": {"nucleoli": len(omitted),
                                             "nucleoplasm": len(omitted) + len(missing_nucleoplasm)},
        "nucleoplasm_missing_reasons": {parent: "empty_after_subtraction" for parent in missing_nucleoplasm},
        "candidate_free_policy": "omit_both_compartments_retain_parent_state",
        **({"review_parent_policy": "retain_valid_individual_candidates_omit_parent_complement",
            "incomplete_nucleolar_parent_ids": sorted(visible_parents - eligible)} if retain_review_candidates else {}),
        "nucleoplasm_definition": "eligible parent nuclear pixels minus union of its NCL candidates",
        "nucleoplasm_label_identity": "parent_nucleus_id",
    }


def adopted_nucleolar_states(nuclei: np.ndarray, nucleoli: np.ndarray, detector_states: Mapping | None
                             ) -> dict[int, str]:
    """Each parent's state from the researcher-adopted (possibly edited) nucleoli.

    A parent with at least one adopted nucleolus is a candidate, whatever the detector
    recorded (an added or kept nucleolus is the researcher's decision). A parent without
    one keeps its recorded reason; a recorded candidate whose nucleoli were all removed
    becomes ``no_candidate``. The comparisons, descriptions and nucleus table share this.
    """
    validate_labels(nuclei, nucleoli)
    recorded = normalize_nucleolar_states({"nucleolar_states": dict(detector_states or {})})
    with_children = {parent for under in label_pairs(nucleoli, nuclei).values() for parent in under}
    states = {}
    for parent in label_areas(nuclei):
        if parent in with_children:
            states[parent] = "candidate"
        else:
            previous = recorded.get(parent, "no_candidate")
            states[parent] = "no_candidate" if previous == "candidate" else previous
    return states


def nucleoplasm_from_adopted_nucleoli(nuclei: np.ndarray, nucleoli: np.ndarray, detector_states: dict,
                                      folder: Path | None = None) -> tuple[np.ndarray, dict]:
    """Derive nucleoplasm from the researcher-adopted (possibly edited) nucleoli.

    Never re-thresholds. A parent with at least one adopted nucleolus is a
    candidate; a parent whose candidates were all removed, or which never had
    one, keeps its recorded detector reason (default ``no_candidate``) and has
    no nucleoplasm row, exactly as for detector output (protocol 1.0.1).
    """
    states = adopted_nucleolar_states(nuclei, nucleoli, detector_states)
    masks, details = derive_compartment_masks(nuclei, nucleoli, states, folder=folder)
    details["nucleoplasm_definition"] = "eligible parent nuclear pixels minus union of its adopted nucleoli"
    details["nucleolar_source"] = "adopted_revision"
    return masks["nucleoplasm"], details


def detect_compartments(
    channels: dict[str, np.ndarray], nuclei: np.ndarray, parameters: NucleolarDetector,
    output_dir: Path, executable: str, scratch_root: Path | None = None, *, pixel_area_um2: float | None = None,
) -> tuple[dict[str, np.ndarray], dict]:
    """Reuse ImageJ per-nucleus Otsu / MorphoLibJ, never rerun StarDist.

    The caller verifies source revision ownership/hash and records native versus
    display-RGB semantics. ``pixel_area_um2`` is the field's confirmed calibration; only the
    marker protocol 2.2.0 reads it (physical minimum area). These internal role names do not infer a stain from an
    arbitrary plane. All returned masks and measurements use original coordinates.
    """
    from . import engine

    if isinstance(parameters, dict) and "protocol_version" not in parameters:
        parameters = {"protocol_version": "1.0.0", **parameters}
    parameters = TypeAdapter(NucleolarDetector).validate_python(parameters)
    validate_label_array(nuclei)
    if set(channels) != {"dapi", "ncl"}:
        raise ValueError("compartment_channels_required")
    if any(not is_plane(image) or image.shape != nuclei.shape
           or image.dtype not in (np.uint8, np.uint16) and not isinstance(parameters, NclObjectDetector) for image in channels.values()):
        raise ValueError("compartment_source_shape_or_dtype_invalid")
    source_hashes = {role: plane_hash(image) for role, image in channels.items()}
    nuclear_hash = _array_hash(nuclei, "<u4")
    folder = output_dir if in_bands(nuclei.shape) else None
    in_parts = needs_parts(nuclei, max(label_areas(nuclei), default=0))
    if isinstance(parameters, (NucleolarDetectorV20, NclObjectDetector, CellposeDetectorSpec, NclCellposeDetectorSpec, NclParentCellposeDetectorSpec)):
        # Protocol 2.0.0 defines nucleoli from DNA-poor holes or a stable marker,
        # never from the NCL signal being measured. No Fiji call is needed.
        def inside(planes: dict[str, np.ndarray], nuclei: np.ndarray, folder: Path) -> tuple[np.ndarray, dict]:
            if isinstance(parameters, (CellposeDetectorSpec, NclCellposeDetectorSpec, NclParentCellposeDetectorSpec)):
                return detect_cellpose(planes["ncl"], parameters, folder, nuclei=nuclei)
            if isinstance(parameters, NclObjectDetector):
                return detect_ncl_objects(planes["ncl"], parameters, nuclei=nuclei)
            marker = planes["ncl"] if parameters.source == "marker" else None
            return detect_nucleoli_v2(planes["dapi"], marker, nuclei, parameters, pixel_area_um2=pixel_area_um2)

        if in_parts:
            def of_part(part: Part, folder: Path) -> tuple[np.ndarray, dict]:
                return inside({role: np.array(image[part.window]) for role, image in channels.items()}, part.nuclei, folder)

            output_dir.mkdir(parents=True, exist_ok=True)
            left: list[bool] = []
            for number, part in enumerate(nuclear_parts(nuclei) if recording() else ()):
                with answers_of_all(left):
                    of_part(part, output_dir / f"part-{number + 1}")
                step_done()
            if left:
                raise ValueError(RECORDED)
            nucleoli, info = detect_by_parts(nuclei, of_part, output_dir)
        else:
            nucleoli, info = inside(channels, nuclei, output_dir)
        masks, details = derive_compartment_masks(nuclei, nucleoli, normalize_nucleolar_states(info),
                                                retain_review_candidates=isinstance(parameters, NclParentCellposeDetectorSpec),
                                                folder=folder)
        info.update(details)
        info.update({"input_sha256": source_hashes, "parent_nuclear_mask_sha256": nuclear_hash,
                     "canonical_mask_sha256": {name: _array_hash(mask, "<u4") for name, mask in masks.items()},
                     "input_shape_yx": list(nuclei.shape), "nuclear_detection_performed": False,
                     "coordinate_transform": {"scale_x": 1, "scale_y": 1}})
        return masks, info
    recipe = Recipe(id="ncl-native-2d", nucleolar_method="ncl-otsu",
                    smoothing_sigma_px=parameters.smoothing_sigma_px,
                    minimum_area_px=parameters.minimum_area_px,
                    split_touching=parameters.split_touching)
    if isinstance(parameters, NucleolarDetectorV11):
        if parameters.threshold is not None and not 0 <= parameters.threshold <= np.iinfo(channels["ncl"].dtype).max:
            raise ValueError("nucleolar_threshold_outside_input_range")
        recipe = _ControlledCompartmentRecipe(
            **recipe.model_dump(), compartment_threshold_method=parameters.threshold_method,
            compartment_threshold=parameters.threshold, maximum_area_px=parameters.maximum_area_px,
        )
    returned_nuclei, nucleoli, info = engine.detect(
        channels, recipe, output_dir, executable, nuclei=nuclei, scratch_root=scratch_root,
    )
    if (_array_hash(nuclei, "<u4") != nuclear_hash
            or any(plane_hash(image) != source_hashes[role] for role, image in channels.items())):
        raise engine.EngineUnavailable("compartment_source_modified")
    if (returned_nuclei is not nuclei and not np.array_equal(returned_nuclei, nuclei)) or info.get("nuclei_reused") is not True:
        raise engine.EngineUnavailable("fiji_modified_preserved_nuclei")
    masks, details = derive_compartment_masks(nuclei, nucleoli, normalize_nucleolar_states(info), folder=folder)
    info.update(details)
    info.update({"operation": "nuclear-compartments", "engine": "Fiji / ImageJ / MorphoLibJ",
                 "parameters": parameters.model_dump(mode="json"),
                 "input_sha256": source_hashes, "parent_nuclear_mask_sha256": nuclear_hash,
                 "canonical_mask_sha256": {name: _array_hash(mask, "<u4") for name, mask in masks.items()},
                 "input_shape_yx": list(nuclei.shape), "nuclear_detection_performed": False,
                 "coordinate_transform": {"scale_x": 1, "scale_y": 1},
                 "ncl_definition_circularity": "candidate masks depend on the NCL signal being measured"})
    if isinstance(parameters, NucleolarDetectorV11):
        info["nucleolar_detector_protocol_version"] = "1.1.0"
    # The retained runtime contains this model, but it was not used in this call.
    info.pop("model", None)
    info.pop("model_sha256", None)
    return masks, info
