"""Automatic nuclear detection scale (nuclear-size/1.0.0 and 1.1.0): estimate, choice, recipe and worker."""
import copy
import json
import os
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis.nuclear_scale import (
    TARGET_DIAMETER_PX,
    automatic_detection_max_side,
    estimate_nuclear_diameter,
)
from cytellect_analysis.region_contracts import AutoScaledNuclearRecipe, RegionAnalysisRequest
from cytellect_analysis.region_exports import region_methods
from cytellect_api.storage import read_json
from cytellect_worker import regions
from test_region_nuclear_worker import detected_labels, nuclear_fields
from test_region_worker import execute

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"
# The registered nuclear images, all that there were on 2026-12-28: the diameter that nuclear-size/1.1.0 estimates, and the
# longer side of the copy that is searched for nuclei, None where that is the image itself. Results saved with 1.1.0 are
# calculated again with these. They do not say that an estimate is right: those of very-wide-nucleus and embryo are far from
# what people drew (86 px, cut by the edge, and 13 px), and the planes without nuclei have an estimate, too. Later protocols
# are for those (test_nuclear_detection.py).
ESTIMATES = {
    "bbbc013/A01-dapi.tif": (21.41, None),
    "bbbc013/A06-dapi.tif": (21.76, None),
    "bbbc013/A12-dapi.tif": (21.41, None),
    "bbbc039/image/IXMtest_A09_s1_*.tif": (35.18, None),
    "bbbc039/image/IXMtest_A12_s7_*.tif": (37.42, None),
    "bbbc039/image/IXMtest_A16_s2_*.tif": (35.90, None),
    "bbbc039/image/IXMtest_A22_s8_*.tif": (32.23, None),
    "bbbc039/image/IXMtest_B02_s9_*.tif": (31.27, None),
    "nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif": (57.71, 444),
    "nuclear-size/chromocentres-24h.tif": (71.64, 286),
    "nuclear-size/chromocentres-48h.tif": (115.60, 177),
    "nuclear-size/counted-photons.tif": (17.95, None),
    "nuclear-size/embryo.tif": (371.92, 137),
    "nuclear-size/empty-plane-3.tif": (211.90, 64),
    "nuclear-size/empty-plane-6.tif": (142.06, 72),
    "nuclear-size/glow-without-nuclei.tif": (73.34, 380),
    "nuclear-size/jpeg-blocks.tif": (11.06, None),
    "nuclear-size/muscle-band.tif": (63.95, 625),
    "nuclear-size/noisy-plane-10.tif": (100.36, 102),
    "nuclear-size/noisy-plane-12.tif": (94.80, 108),
    "nuclear-size/one-small-nucleus.tif": (15.31, None),
    "nuclear-size/organoid.tif": (264.27, 77),
    "nuclear-size/touching-wide-nuclei.tif": (114.35, 135),
    "nuclear-size/very-wide-nucleus.tif": (54.04, 98),
    "nuclear-size/wide-nuclei.tif": (221.56, 88),
    "nuclear-size/wide-nucleus.tif": (121.60, 97),
}


def test_every_registered_image_keeps_its_estimate_and_the_size_of_its_copy():
    found = {}
    for name in ESTIMATES:
        path, = PUBLIC.glob(name)
        image = tifffile.imread(path)
        record = estimate_nuclear_diameter(image)
        assert record["protocol"] == "nuclear-size/1.1.0" and record["missing_reason"] is None
        side = automatic_detection_max_side(image.shape, record["diameter_px"])
        found[name] = (pytest.approx(record["diameter_px"], abs=0.02), side)
        # Wide nuclei are searched for in a copy where they have the target size, and small ones are never enlarged.
        assert side == (None if record["diameter_px"] <= TARGET_DIAMETER_PX else pytest.approx(
            max(64, max(image.shape) * TARGET_DIAMETER_PX / record["diameter_px"]), abs=0.5))
    assert found == ESTIMATES


@pytest.mark.parametrize("name", ["wide-nucleus", "wide-nuclei", "one-small-nucleus", "touching-wide-nuclei"])
def test_the_estimate_is_near_the_size_that_people_drew(name):
    """Of the six registered images with drawn outlines, these four. The other two are far off (ESTIMATES)."""
    with np.load(PUBLIC / "nuclear-size/detections.npz") as saved:
        areas = np.sort(np.bincount(saved[f"{name}/drawn"].ravel())[1:])
    # The nucleus that half of all nuclear pixels are reached with: pieces at the edge of the crop hardly count.
    drawn = 2 * np.sqrt(areas[np.searchsorted(areas.cumsum(), areas.sum() / 2)] / np.pi)
    estimate = estimate_nuclear_diameter(tifffile.imread(PUBLIC / f"nuclear-size/{name}.tif"))["diameter_px"]
    assert estimate == pytest.approx(drawn, rel=0.15)


def test_the_copy_has_bounds():
    assert automatic_detection_max_side((4000, 4000), 4000.0) == 64
    assert automatic_detection_max_side((4000, 4000), 50.0) == 2048
    assert automatic_detection_max_side((100, 100), None) is None


def test_no_foreground_or_uniform_image_keeps_capacity_only_detection_with_a_reason():
    assert estimate_nuclear_diameter(np.full((64, 64), 7, np.uint16))["missing_reason"] == "uniform_image"
    with pytest.raises(ValueError, match="nuclear_scale_input_invalid"):
        estimate_nuclear_diameter(np.zeros((4, 4, 3), np.uint8))


def auto_recipe():
    return AutoScaledNuclearRecipe(region_set_id="nuclei", label="Nuclei", defining_channel_id="dna",
                                   nuclear_role_source="recorded_stain")


def test_recipe_is_a_separate_version_with_a_fixed_scale_protocol():
    data = auto_recipe().model_dump(mode="json")
    assert data["version"] == "1.7.0" and data["detection_scale"] == "nuclear-size/1.1.0"
    assert RegionAnalysisRequest.model_validate({"field_ids": ["f1"], "recipe": data}).recipe == auto_recipe()
    with pytest.raises(ValueError):
        AutoScaledNuclearRecipe.model_validate({**data, "detection_scale": "nuclear-size/9.9.9"})
    # Saved 1.0.0 recipes keep their protocol and replay with the 1.0.0 estimate.
    saved = AutoScaledNuclearRecipe.model_validate({**data, "detection_scale": "nuclear-size/1.0.0"})
    assert saved.detection_scale == "nuclear-size/1.0.0"
    with pytest.raises(ValueError, match="nuclear_scale_protocol_invalid"):
        estimate_nuclear_diameter(np.ones((8, 8), np.uint16), "nuclear-size/9.9.9")


BACKGROUND_FIELD = Path(__file__).resolve().parents[1] / "fixtures/public/nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif"


def background_field():
    return tifffile.imread(BACKGROUND_FIELD)


def test_large_scale_background_does_not_become_the_typical_nucleus():
    """Regression on a registered public field (DS6b, 0.325 um/px; nuclei about 50-90 px).

    Its nuclear channel carries a background brighter than the nuclear contrast across much of the
    field. 1.0.0 thresholds it into one field-spanning component, so the detection copy shrinks to the
    minimum side and StarDist finds one "nucleus". 1.1.0 removes the large-scale background first.
    """
    image = background_field()
    old = estimate_nuclear_diameter(image, "nuclear-size/1.0.0")
    assert old["diameter_px"] > 400  # the failure: about ten nuclear diameters
    record = estimate_nuclear_diameter(image)
    assert record["protocol"] == "nuclear-size/1.1.0" and record["missing_reason"] is None
    assert 40 <= record["diameter_px"] <= 110
    assert record["background_opening_side_grid_px"] == 81  # 320 px grid (factor 2): a quarter of it, odd
    side = automatic_detection_max_side(image.shape, record["diameter_px"])
    assert side is None or side >= 0.35 * max(image.shape)
    # 1.0.0 replay is unchanged by the new protocol.
    assert estimate_nuclear_diameter(image, "nuclear-size/1.0.0") == old


def test_worker_sizes_the_detection_copy_per_field_records_it_and_reuses_masks(tmp_path, monkeypatch):
    store, settings, config = nuclear_fields(tmp_path)
    config["recipe"] = auto_recipe().model_dump(mode="json")
    calls = []

    def detector(image, parameters, destination, executable, scratch_root=None, *, detection_max_side=None, in_tiles=False):
        calls.append(detection_max_side)
        return detected_labels(), {}
    monkeypatch.setattr(regions, "detect_nuclei", detector)
    report = execute(store, settings, config)
    assert not report["field_failures"] and len(calls) == 1
    event = read_json(store.safe_path("results", "r1", "provenance.json"))["fields"]["f1"]["detector"]
    scale = event["detection_scale"]
    assert scale["protocol"] == "nuclear-size/1.1.0" and scale["detection_max_side_px"] == calls[0]
    image = np.load(store.safe_path("workspaces", "w", "fields", "f1", "channel-dna.npy"))
    expected = estimate_nuclear_diameter(image)
    assert scale["diameter_px"] == expected["diameter_px"]
    assert calls[0] == automatic_detection_max_side(image.shape, expected["diameter_px"])
    provenance = read_json(store.safe_path("results", "r1", "provenance.json"))
    assert "Detection scale: nuclear-size/1.1.0" in region_methods(config, report, provenance)
    repeated = execute(store, settings, {**config, "reuse_revision": "r1"}, "r2")
    assert not repeated["field_failures"] and len(calls) == 1
    reused = read_json(store.safe_path("results", "r2", "provenance.json"))["fields"]["f1"]["detector"]
    assert reused["detection_scale"] == scale and not reused["executed_this_attempt"]
    tampered = copy.deepcopy(read_json(store.safe_path("results", "r1", "provenance.json")))
    tampered["fields"]["f1"]["detector"]["detection_scale"]["protocol"] = "other"
    store.safe_path("results", "r1", "provenance.json").write_text(json.dumps(tampered))
    refused = execute(store, settings, {**config, "reuse_revision": "r1"}, "r3")
    assert refused["field_failures"] == [{"field_id": "f1", "reason": "region_parent_detector_provenance_invalid"}]


@pytest.mark.fiji
def test_high_resolution_nuclei_are_not_split_into_texture(tmp_path):
    """Regression: oversized nuclei (Airyscan-like) must segment like the original-resolution image.

    The public BBBC013 nuclear image is enlarged six times. Capacity-only detection splits the
    nuclei; the automatic scale must recover the original-resolution count.
    """
    executable = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not executable:
        pytest.skip("Real Fiji runtime not configured; this check has NOT passed")
    import tifffile
    from cytellect_analysis.engine import detect_nuclei
    from cytellect_analysis.region_contracts import NuclearDetectorSpec
    from skimage.transform import resize

    root = Path(__file__).resolve().parents[1]
    original = tifffile.imread(root / "fixtures/public/bbbc013/A01-dapi.tif")
    large = np.rint(resize(original, (original.shape[0] * 6, original.shape[1] * 6), order=1,
                           preserve_range=True)).astype(original.dtype)

    def count(image, side, name):
        labels, _ = detect_nuclei(image, NuclearDetectorSpec(), tmp_path / name, executable,
                                  detection_max_side=side)
        return len(np.unique(labels)) - 1

    reference = count(original, None, "original")
    side = automatic_detection_max_side(large.shape, estimate_nuclear_diameter(large)["diameter_px"])
    assert side is not None
    assert count(large, side, "automatic") == pytest.approx(reference, rel=0.1)
    assert count(large, None, "capacity-only") > reference * 1.1  # the failure this protects against


@pytest.mark.fiji
def test_field_with_large_scale_background_is_not_one_nucleus(tmp_path):
    """Regression (real Fiji): the registered DS6b crop is one "nucleus" under 1.0.0, separate nuclei under 1.1.0.

    StarDist still misses the nuclei inside the brightest background (its percentile normalisation is
    field-wide); that limitation is recorded in docs/public-nucleolar-shape-validation.md, not fixed here.
    """
    executable = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not executable:
        pytest.skip("Real Fiji runtime not configured; this check has NOT passed")
    from cytellect_analysis.engine import detect_nuclei
    from cytellect_analysis.region_contracts import NuclearDetectorSpec

    image = background_field()

    def areas(protocol):
        side = automatic_detection_max_side(image.shape, estimate_nuclear_diameter(image, protocol)["diameter_px"])
        labels, _ = detect_nuclei(image, NuclearDetectorSpec(), tmp_path / protocol.replace("/", "-"), executable,
                                  detection_max_side=side)
        return np.bincount(labels.ravel())[1:][np.bincount(labels.ravel())[1:] > 0]

    assert len(areas("nuclear-size/1.0.0")) <= 2  # the failure this protects against
    fixed = areas("nuclear-size/1.1.0")
    assert len(fixed) >= 5 and fixed.max() < 0.05 * image.size
