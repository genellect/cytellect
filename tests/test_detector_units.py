"""Every brightness in the settings and records of a detector is a value of the image (detector_units.py): the same image in
other units, with its settings in those units, gives the same outlines and the same record in those units.

The images are public ones of this repository in other units; numbers that are made up check arithmetic and show no cells."""
import json
from pathlib import Path
from typing import get_args

import numpy as np
import pytest
import tifffile
from cytellect_analysis import engine, signal_engine
from cytellect_analysis.compartment_engine import NucleolarDetectorV11
from cytellect_analysis.detector_units import (
    brightnesses,
    for_the_copy,
    levels,
    of_the_image,
    recorded,
    sees_the_image,
)
from cytellect_analysis.ncl_objects import NclObjectDetector, detect_ncl_objects
from cytellect_analysis.nucleolar_detector_v2 import (
    NucleolarDetectorV20,
    NucleolarDetectorV21,
    NucleolarDetectorV22,
)
from cytellect_analysis.pixel_values import Brightness, detector_copy, detector_line, on_the_line
from cytellect_analysis.region_contracts import RegionCompartmentRecipe, RegionRecipeType, RegionSignalRecipe
from cytellect_analysis.signal_engine import SignalDetectorSpec
from cytellect_api.storage import read_json
from cytellect_worker import regions
from scipy import ndimage as ndi
from skimage.filters import threshold_otsu
from test_any_image_worker import analysed, with_planes
from test_region_nuclear_worker import nuclear_fields

PUBLIC = Path(__file__).parents[1] / "fixtures/public"
# The numbers in the settings of the detectors that are no brightness, and what they are. A setting that is one says so in its
# type: Annotated[..., Brightness.LEVEL] or Brightness.DIFFERENCE. Then it is given in values of the image, and for_the_copy
# carries it to the 16-bit copy that the detector sees.
NO_BRIGHTNESS = {
    "in pixels": {"smoothing_sigma_px", "coarse_sigma_px", "background_radius_px", "local_crop_radius_px", "background_inner_radius_px",
                  "background_outer_radius_px", "peak_radius_px", "minimum_core_area_px", "minimum_background_pixels", "minimum_area_px",
                  "maximum_area_px", "hole_fill_max_px", "rim_exclusion_px", "diameter_px", "crop_padding_px", "local_background_radius_px"},
    "in µm²": {"minimum_area_um2"},
    "a part, a percentage, a ratio or a probability": {
        "minimum_peak_ratio", "boundary_fraction", "minimum_solidity", "minimum_circularity", "overlap_suppression_fraction",
        "relative_threshold", "marker_fraction", "probability", "nms", "percentile_low", "percentile_high", "normalization_percentile_low",
        "normalization_percentile_high", "parent_background_percentile", "nuclear_diameter_fraction", "maximum_nuclear_coverage",
        "maximum_size_fraction", "flow_threshold", "cellprob_threshold"},
    "a multiple of the noise of the image": {"minimum_contrast_snr"},
    "of the computation": {"iterations", "batch_size"},
}


def detectors():
    found = {}
    for recipe in get_args(get_args(RegionRecipeType)[0]):
        if "detector" in recipe.model_fields:
            field = recipe.model_fields["detector"]
            for kind in get_args(field.annotation) or (field.annotation,):
                found[kind.__name__] = kind
    return found


def is_number(schema):
    return any(option.get("type") in ("number", "integer") for option in schema.get("anyOf", [schema]))


def test_every_number_in_the_settings_of_a_detector_says_what_it_is():
    known = set().union(*NO_BRIGHTNESS.values())
    kinds = detectors()
    assert {"NuclearDetectorSpec", "SignalDetectorSpec", "NucleolarDetectorV11", "NclObjectDetector", "NucleolarDetectorV22", "CellposeDetectorSpec"} <= set(kinds)
    for name, kind in kinds.items():
        marked = {field for field, info in kind.model_fields.items() if any(isinstance(mark, Brightness) for mark in info.metadata)}
        for field, schema in kind.model_json_schema()["properties"].items():
            if is_number(schema):
                assert (field in marked) != (field in known), (
                    f"{name}.{field}: is it a brightness? Then its type has to say so (pixel_values.Brightness). If not, name it in NO_BRIGHTNESS.")
    assert {name for name, kind in kinds.items() if any(isinstance(mark, Brightness) for info in kind.model_fields.values() for mark in info.metadata)} == {
        "SignalDetectorSpec", "NucleolarDetectorV11", "NclObjectDetector"}


def test_settings_and_records_go_to_the_copy_and_back_by_what_they_are():
    line = {"value_of_step_0": -10.0, "steps_per_unit": 200.0}
    given = NclObjectDetector(core_contrast=3, core_coarse_contrast=2, background_signal_floor=5, minimum_peak_difference=400)
    assert {name: kind for name, (_, kind) in brightnesses(given).items()} == {
        "core_contrast": Brightness.DIFFERENCE, "core_coarse_contrast": Brightness.DIFFERENCE,
        "background_signal_floor": Brightness.LEVEL, "minimum_peak_difference": Brightness.DIFFERENCE}
    steps = for_the_copy(given, line)
    assert (steps.core_contrast, steps.core_coarse_contrast, steps.background_signal_floor) == (600, 400, 3000)
    assert steps.minimum_peak_difference == 65535  # more than any image of 16 bits has
    assert steps.model_dump(exclude=set(brightnesses(given))) == given.model_dump(exclude=set(brightnesses(given)))
    assert for_the_copy(given, None) is given and levels(given) == [5] and levels(SignalDetectorSpec(threshold_method="otsu")) == []
    record = {"threshold": 3000, "rule": "signal > threshold", "nucleolar_thresholds": {"7": {"detection_minimum": 2000, "otsu_bin": 9}}, "runs": [{"threshold": None}]}
    assert of_the_image(record, recorded(NucleolarDetectorV11()), line) == {
        "threshold": 5, "rule": "signal > threshold", "nucleolar_thresholds": {"7": {"detection_minimum": 0, "otsu_bin": 9}}, "runs": [{"threshold": None}]}
    marker = {"minimum": 0, "threshold": 100, "marker_noise": 20, "marker_contrast_snr": 6}
    assert of_the_image(marker, recorded(NucleolarDetectorV22()), line) == {"minimum": 0, "threshold": 0.5, "marker_noise": 0.1, "marker_contrast_snr": 6}
    assert of_the_image(record, {}, None) is record


# --- the same image in other units, through the worker ---

def image():
    """A public image of nuclei whose values fill the 16 bits: as fractions, its copy holds the same numbers."""
    plane = tifffile.imread(PUBLIC / "nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif")[:320, :320].astype(float)
    return np.rint((plane - plane.min()) * 65535 / (plane.max() - plane.min())).astype(np.uint16)


def stand_in(monkeypatch):
    """What ImageJ does with the plane that it is given (CytellectEngine.java), without its watershed."""
    monkeypatch.setattr(engine, "runtime_info", lambda executable: (Path("/fiji"), Path("/java"), {"model": {"sha256": "a" * 64}, "plugins": []}))
    monkeypatch.setattr(engine, "_engine_identity", lambda *args, **more: {"model_sha256": "a" * 64})

    def chosen(plane, method, threshold):
        if method == "manual":
            return plane > threshold, {"threshold": threshold}
        low, high = plane.min(), plane.max()
        bins = np.minimum(255, ((plane - low) * np.float32(256) / (high - low)).astype(int))
        return bins > signal_engine.imagej_otsu(np.bincount(bins.ravel(), minlength=256)), {}

    def signal(output, runtime, java, scratch):
        parameters = json.loads((output / "request.json").read_text())["detector"]
        plane = ndi.gaussian_filter(tifffile.imread(output / "signal.tif").astype(np.float32), parameters["smoothing_sigma_px"])
        selected, found = chosen(plane, parameters["threshold_method"], parameters["threshold"])
        labels = ndi.label(selected, np.ones((3, 3)))[0]
        tifffile.imwrite(output / "regions.tif", labels.astype(np.float32), photometric="minisblack")
        info = {"operation": "signal-only", "parameters": parameters, "biological_positivity_established": False, **found,
                "detection_minimum": float(plane.min()), "detection_maximum": float(plane.max()), "status": "candidate" if labels.any() else "no_candidate"}
        (output / "engine-result.json").write_text(json.dumps(info))

    def compartments(channels, recipe, output, executable, *, nuclei, scratch_root):
        nucleoli, states, thresholds = np.zeros(nuclei.shape, np.uint32), {}, {}
        for nucleus in np.unique(nuclei[nuclei > 0]).tolist():
            plane = channels["ncl"].astype(np.float32)
            inside = np.zeros(nuclei.shape, bool)
            inside[nuclei == nucleus], found = chosen(plane[nuclei == nucleus], recipe.compartment_threshold_method, recipe.compartment_threshold)
            labels = ndi.label(inside, np.ones((3, 3)))[0]
            nucleoli[labels > 0] = labels[labels > 0] + nucleoli.max()
            states[str(nucleus)] = "candidate" if labels.any() else "no_candidate"
            thresholds[str(nucleus)] = {"detection_minimum": float(plane[nuclei == nucleus].min()), **found}
        return nuclei, nucleoli, {"nuclei_reused": True, "nucleolar_states": states, "nucleolar_thresholds": thresholds}

    monkeypatch.setattr(engine, "_execute_bridge", signal)
    monkeypatch.setattr(engine, "detect", compartments)

    def nuclei(image, parameters, destination, executable, scratch_root=None, **more):
        smooth = ndi.gaussian_filter(image.astype(float), 2)
        labels = ndi.label(smooth > threshold_otsu(smooth))[0]
        labels[np.isin(labels, np.flatnonzero(np.bincount(labels.ravel()) < 200))] = 0
        return labels.astype(np.uint32), {}

    monkeypatch.setattr(regions, "detect_nuclei", nuclei)


NCL = NclObjectDetector(core_contrast=600, core_coarse_contrast=400, minimum_peak_difference=900, background_signal_floor=500,
                        minimum_peak_ratio=1.02, minimum_circularity=0.2, minimum_solidity=0.5)
CASES = {
    "ncl": NCL, "marker": NucleolarDetectorV21(), "noise": NucleolarDetectorV22(minimum_contrast_snr=0.5), "dna-poor": NucleolarDetectorV20(relative_threshold=0.9),
    "manual": NucleolarDetectorV11(threshold_method="manual", threshold=30_000.0), "otsu": NucleolarDetectorV11(),
    "signal": SignalDetectorSpec(threshold_method="manual", threshold=20_000.0, smoothing_sigma_px=1), "signal-otsu": SignalDetectorSpec(threshold_method="otsu")}


def in_units(detector, unit):
    return detector.model_copy(update={name: value * unit for name, (value, _) in brightnesses(detector).items()})


def close(value, expected, unit, kinds, name=""):
    """The same record, with every brightness in the other unit."""
    if isinstance(expected, dict):
        assert set(value) == set(expected), name
        for key in expected:
            close(value[key], expected[key], unit, kinds, key)
    elif isinstance(expected, list):
        for one, other in zip(value, expected, strict=True):
            close(one, other, unit, kinds, name)
    elif isinstance(expected, float) and not isinstance(expected, bool):
        assert value == pytest.approx(expected * (unit if name in kinds else 1), rel=1e-4), name
    else:
        assert value == expected, name


@pytest.mark.parametrize("case", CASES)
def test_the_same_image_in_other_units_gives_the_same_outlines_and_record(case, tmp_path, monkeypatch):
    stand_in(monkeypatch)
    plane, detector, found = image(), CASES[case], {}
    for name, unit in (("counts", 1), ("fractions", 1 / 4096)):
        store, settings, config = nuclear_fields(tmp_path / name)
        with_planes(store, config, dict.fromkeys(("dna", "ncl"), plane if unit == 1 else (plane * unit).astype(np.float32)))
        config.update(measurement={"version": "1.1.0", "mode": "raw_intensity"}, backgrounds={})
        given = detector if unit == 1 else in_units(detector, unit)
        if isinstance(detector, SignalDetectorSpec):
            recipe = RegionSignalRecipe(region_set_id="signal", label="Signal", defining_channel_id="ncl", detector=given)
        else:
            assert analysed(store, settings, config, "nuclear")["field_failures"] == []
            source = "dna" if getattr(detector, "source", None) == "dapi_poor" else "ncl"
            recipe = RegionCompartmentRecipe(region_set_id="nucleoli", label="Nucleoli", compartment="nucleoli", nuclear_revision_id="nuclear",
                                             nuclear_channel_id="dna", defining_channel_id=source, detector=given)
        report = analysed(store, settings, {**config, "recipe": recipe.model_dump(mode="json")}, "r1")
        assert report["field_failures"] == []
        record = read_json(store.safe_path("results", "r1", "provenance.json"))["fields"]["f1"]["detector"]
        assert record["parameters"] == given.model_dump(mode="json") == record["engine"].get("parameters", record["parameters"])
        assert ("copies_seen_by_the_detector" in record) == (unit != 1 and not sees_the_image(detector))
        found[name] = np.load(store.safe_path("results", "r1", "f1", "labels.npy")), record["engine"]
    (labels, engine_record), (others, other_record) = found["counts"], found["fractions"]
    assert labels.any()
    np.testing.assert_array_equal(others, labels)
    differing = {"parameters", "input_sha256", "input_dtype"}
    kinds = {**recorded(detector), **dict.fromkeys(("local_background", "peak"))} if case == "ncl" else recorded(detector)
    close({key: value for key, value in other_record.items() if key not in differing},
          {key: value for key, value in engine_record.items() if key not in differing}, 1 / 4096, kinds)


def test_a_difference_beyond_the_range_of_an_image_says_nothing_about_its_nucleoli():
    plane = image() / np.float32(65535)
    nuclei = np.zeros(plane.shape, np.uint32)
    nuclei[50:200, 50:200] = 4
    labels, info = detect_ncl_objects(plane, NclObjectDetector(), nuclei=nuclei)
    assert not labels.any() and info["nucleolar_states"] == {4: "indeterminate"}
    assert info["nucleolar_thresholds"][4]["rejections"] == ["difference_beyond_the_range_of_the_image"]
    labels, info = detect_ncl_objects((plane * 30).astype(np.uint8), NclObjectDetector(), nuclei=nuclei)  # as ever in 8 and 16 bits
    assert info["nucleolar_states"] == {4: "no_candidate"} and info["nucleolar_thresholds"][4]["rejections"] == []


# --- where the line of the copy ends ---

def spots(unit, size=18):
    """A camera's background with one bright square that covers less than a ten-thousandth of it: numbers, no picture."""
    counts = np.rint(np.random.default_rng(1).normal(100, 8, (2048, 2048)))
    counts[1000:1000 + size, 1000:1000 + size] = 20_000
    return counts.astype(np.uint16) if unit == 1 else (counts * unit).astype(np.float32)


@pytest.mark.parametrize("threshold", [150.0, 5000.0, 12_000.0, 19_990.0])
def test_what_lies_above_a_threshold_is_found_however_little_it_covers(threshold):
    plane = spots(1)
    for unit in (1e-3, 0.37):
        copy, line = detector_copy(spots(unit), levels=[threshold * unit])
        steps = for_the_copy(SignalDetectorSpec(threshold_method="manual", threshold=threshold * unit), line).threshold
        np.testing.assert_array_equal(copy > steps, plane > threshold)
    line = detector_line(spots(1e-3), [25.0])  # above everything
    assert on_the_line(25.0, line) > 65535
    # One value that is out of all proportion does not press a threshold, or what lies above it, into the first steps.
    broken = spots(1e-3)
    broken[5, 5], broken[7, 7] = 1e12, -1e9
    copy, line = detector_copy(broken, levels=[threshold * 1e-3])
    steps = float(on_the_line(threshold * 1e-3, line))
    expected = plane > threshold
    expected[5, 5] = True
    np.testing.assert_array_equal(copy > steps, expected)


@pytest.mark.parametrize("name,moved", [
    ("numbers with a sign, read without it", lambda p: p.astype(np.uint32) + 2 ** 31), ("fractions", lambda p: p * 0.01 + 1e7),
    ("far below zero", lambda p: p * 0.01 - 1e7), ("with a stray value at 0", lambda p: with_strays(p * 0.01 + 1e7, 0.0)),
    ("with a stray value below", lambda p: with_strays(p * 0.01 + 1e7, -1e12))])
def test_an_image_on_a_large_constant_keeps_its_steps(name, moved, tmp_path, monkeypatch):
    stand_in(monkeypatch)
    found = {}
    for form, plane in (("itself", image()), ("moved", moved(image()))):
        copy, line = detector_copy(plane)
        assert len(np.unique(copy)) > 0.9 * len(np.unique(plane))
        store, settings, config = nuclear_fields(tmp_path / form)
        with_planes(store, config, {"dna": plane})
        config.update(measurement={"version": "1.1.0", "mode": "raw_intensity"}, backgrounds={})
        assert analysed(store, settings, config, "nuclear")["field_failures"] == []
        found[form] = np.load(store.safe_path("results", "nuclear", "f1", "labels.npy")) > 0
    assert found["itself"].any() and np.mean(found["itself"] != found["moved"]) < 1e-3
    assert line["steps_per_unit"] * np.ptp(np.percentile(moved(image()), (1, 99))) > 6000


def test_the_line_begins_at_zero_where_it_can():
    """Then a pixel that is twice as bright is so in the copy: some detectors compare brightnesses as ratios."""
    fractions = image() * 1e-3 + 0.5
    low = float(np.percentile(fractions - 20, 0.01))
    for plane, black in ((fractions, 0), (fractions + 100, 0), (with_strays(fractions, -1e7), 0), (fractions - 20, float((fractions - 20).min())),
                         (with_strays(fractions - 20, -1e7), low), (with_strays(fractions - 20, -90.0), -90)):
        line = detector_line(plane)
        assert line["value_of_step_0"] == pytest.approx(black, abs=0.2), black
        assert line["steps_per_unit"] * 60 > 6000


def without_numbers(plane):
    plane = plane.copy()
    plane[::7, ::5] = np.nan
    return plane


def with_strays(plane, *values):
    plane = plane.copy()
    plane[3, 3:3 + 2 * len(values):2] = values
    return plane


FORMS = {
    "the ground taken off": lambda p: (p * 0.37 - 1500.1).astype(np.float32), "divided by 255": lambda p: ((p // 256) / 255).astype(np.float32),
    "of a few numbers": lambda p: (p // 9000 * 0.1).astype(np.float64), "logarithms": lambda p: np.log1p(p.astype(np.float32)),
    "half precision": lambda p: (p / 65535).astype(np.float16), "beyond 16 bits": lambda p: p.astype(np.uint32) * 40 + 7,
    "of 64 bits": lambda p: p.astype(np.uint64) * 2 ** 48 + 2 ** 63, "whole, some below 0": lambda p: p.astype(np.int32) // 2 - 900,
    "whole": lambda p: p.astype(np.float32), "without numbers": lambda p: without_numbers((p * 0.37).astype(np.float32)),
    "whole, without numbers": lambda p: without_numbers(p.astype(np.float32)), "strays": lambda p: with_strays((p * 0.37).astype(np.float32), 1e9, -1e7)}


@pytest.mark.parametrize("form", FORMS)
def test_the_image_decides_what_lies_above_a_threshold_and_not_the_rounding(form):
    """Also for thresholds that many pixels are equal to, as an empty margin is to 0."""
    plane = FORMS[form](image())
    values = np.unique(plane[np.isfinite(plane)]).astype(np.float64)
    chosen = [*values[[0, 1, 2, len(values) // 3, len(values) // 2, -3, -2, -1]], values[0] - 1, values[-1] + 1, -3.0, 0.0, 0.3]
    order = np.argsort(plane[np.isfinite(plane)], kind="stable")
    for threshold in map(float, chosen):
        copy, line = detector_copy(plane, levels=[threshold])
        settings = SignalDetectorSpec(threshold_method="manual", threshold=threshold)
        steps = for_the_copy(settings, line).threshold
        assert 0 <= steps <= 65535  # what a detector takes
        truth = np.zeros(plane.shape, bool)
        truth[np.isfinite(plane)] = plane[np.isfinite(plane)] > plane.dtype.type(threshold) if plane.dtype.kind == "f" else plane.ravel() > threshold
        np.testing.assert_array_equal(copy > steps, truth, err_msg=str(threshold))
        assert (np.diff(copy[np.isfinite(plane)][order].astype(int)) >= 0).all()  # and what was brighter is not darker now
        assert of_the_image({"threshold": steps}, recorded(settings), line)["threshold"] == pytest.approx(threshold, rel=1e-9, abs=1e-9) or steps == 65535


@pytest.mark.parametrize("smoothing", [0, 1.5])
def test_an_empty_margin_is_not_brighter_than_0(smoothing, tmp_path, monkeypatch):
    """The ground was taken off, and the image was turned or stitched afterwards: what lies outside of it holds 0."""
    stand_in(monkeypatch)
    for number, ground in enumerate((1500.1, 1500.4, 1500.6, 1500.9)):  # 0 lies at another place between two steps each time
        plane = (image() * 0.37 - ground).astype(np.float32)
        plane[:, -80:] = 0
        store, settings, config = nuclear_fields(tmp_path / str(number))
        with_planes(store, config, {"dna": plane})
        config.update(measurement={"version": "1.1.0", "mode": "raw_intensity"}, backgrounds={}, recipe=RegionSignalRecipe(
            region_set_id="signal", label="Signal", defining_channel_id="dna",
            detector=SignalDetectorSpec(threshold_method="manual", threshold=0.0, smoothing_sigma_px=smoothing)).model_dump(mode="json"))
        analysed(store, settings, config, "r1")
        labels = np.load(store.safe_path("results", "r1", "f1", "labels.npy"))
        assert labels[:, :-90].any() and not labels[:, -70:].any()
        if not smoothing:
            np.testing.assert_array_equal(labels > 0, plane > 0)
        record = read_json(store.safe_path("results", "r1", "provenance.json"))["fields"]["f1"]["detector"]
        assert record["engine"]["threshold"] == 0 == record["copies_seen_by_the_detector"]["dna"]["levels"][0]["value"]


def test_otsu_of_a_small_bright_object_is_that_of_the_16_bit_image():
    for unit in (1, 1e-3):
        copy = detector_copy(spots(unit))[0].astype(np.float32)
        bins = np.minimum(255, ((copy - copy.min()) * 256 / (copy.max() - copy.min())).astype(int))
        chosen = bins > signal_engine.imagej_otsu(np.bincount(bins.ravel(), minlength=256))
        assert chosen.sum() == 324 and chosen[1000:1018, 1000:1018].all(), unit


@pytest.mark.parametrize("method,threshold", [("manual", 5.0), ("manual", 15.0), ("otsu", None)])
def test_a_small_bright_object_in_an_image_of_fractions_is_found_through_the_worker(method, threshold, tmp_path, monkeypatch):
    stand_in(monkeypatch)
    store, settings, config = nuclear_fields(tmp_path)
    with_planes(store, config, {"dna": spots(1e-3)})
    config.update(measurement={"version": "1.1.0", "mode": "raw_intensity"}, backgrounds={}, recipe=RegionSignalRecipe(
        region_set_id="signal", label="Signal", defining_channel_id="dna",
        detector=SignalDetectorSpec(threshold_method=method, threshold=threshold, minimum_area_px=20)).model_dump(mode="json"))
    row, = analysed(store, settings, config, "r1")["field_tables"]["f1"]["rows"]
    assert row["area_px"] == 324 and row["mean"] == pytest.approx(20)
