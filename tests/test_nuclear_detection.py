"""Nuclei at the size at which they explain the image (nuclear-size/1.2.0, 1.3.0): the search, the recipe, the worker, Fiji.

The search is tested on registered public images with the outlines drawn for them (BBBC039) in place of the detector: what
a wrong detection copy gives (a clump, pieces, nothing) is made from those outlines. Real detections need Fiji."""
import json
import math
import os
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis.engine import needs_tiles, nuclear_detection_shape
from cytellect_analysis.nuclear_detection import (
    ENLARGED_DIAMETER_PX,
    EXPLAINED_WELL,
    LARGEST_ENLARGEMENT,
    MAXIMUM_LOOKS,
    PROTOCOL,
    PROTOCOL_1_2,
    SMALL_DIAMETER_PX,
    WINDOW_PX,
    detect_sized_field,
    detect_sized_nuclei,
    estimate_nuclear_size,
    explained_share,
    windows_with_structure,
)
from cytellect_analysis.nuclear_scale import (
    TARGET_DIAMETER_PX,
    automatic_detection_max_side,
    estimate_nuclear_diameter,
)
from cytellect_analysis.region_contracts import NuclearDetectorSpec, RegionAnalysisRequest, SizedNuclearRecipe
from cytellect_analysis.region_exports import region_methods
from cytellect_api.storage import read_json
from cytellect_worker import regions
from skimage.segmentation import expand_labels
from skimage.transform import resize
from test_public_bbbc039 import benchmark
from test_region_cohorts import HEADERS, finish_analysis, setup_cohort
from test_region_nuclear_worker import detected_labels, nuclear_fields
from test_region_worker import execute

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"
FIELDS = benchmark.verify()["images"]


def field(number=0):
    """A public image of U2OS nuclei and the outlines drawn for it."""
    item = FIELDS[number]
    return (tifffile.imread(benchmark.FIXTURE / item["image"]["path"]),
            benchmark.decode_ground_truth(benchmark.FIXTURE / item["mask"]["path"]).astype(np.uint32))


def count(labels):
    return len(np.unique(labels)) - 1


def in_pieces(labels, size=8, gap=2):
    """Squares in place of every nucleus, as its texture is found on a copy that is too fine."""
    y, x = (np.arange(length) for length in labels.shape)
    square = (y // size)[:, None] * (x.max() // size + 1) + x // size + 1
    inside = (labels > 0) & (y % size >= gap)[:, None] & (x % size >= gap)
    pieces = np.unique(np.where(inside, labels.astype(np.int64) * (int(square.max()) + 1) + square, 0), return_inverse=True)[1]
    return pieces.reshape(labels.shape).astype(np.uint32)


def enlarged(array, factor):
    return np.kron(array, np.ones((factor, factor), array.dtype))


class Detector:
    """Answers the detections one after another, and remembers the sizes that were asked for."""
    def __init__(self, *answers):
        self.answers, self.sides = answers, []

    def __call__(self, side, number):
        assert number == len(self.sides)
        self.sides.append(side)
        return self.answers[number], {"answer": number}


def without_nuclei(side=256):
    """The darkest window of the public images in which no nucleus was drawn: background and noise, no fragments."""
    windows = [image[y:y + side, x:x + side] for image, drawn in map(field, range(len(FIELDS)))
               for y in range(0, image.shape[0] - side, 8) for x in range(0, image.shape[1] - side, 8)
               if not drawn[y:y + side, x:x + side].any()]
    return min(windows, key=lambda window: int(window.max()))


def nuclear_side(image, diameter):
    """The longest side that is asked for; None for the finest copy."""
    side = round(max(image.shape) * TARGET_DIAMETER_PX / diameter)
    return side if side < max(nuclear_detection_shape(image.shape)) else None


def typical_diameter(labels):
    """The size that covers half of what the nuclei cover, as an equivalent diameter."""
    areas = np.sort(np.bincount(labels.ravel())[1:])
    return 2 * math.sqrt(float(areas[np.searchsorted(np.cumsum(areas), areas.sum() / 2)]) / math.pi)


@pytest.mark.parametrize("number", range(len(FIELDS)))
def test_drawn_nuclei_explain_the_image_and_are_kept_without_a_second_detection(number):
    image, drawn = field(number)
    detector = Detector(drawn)
    labels, engine, record = detect_sized_nuclei(image, detector)
    assert labels is drawn and engine == {"answer": 0} and record["protocol"] == PROTOCOL
    assert record["looks"][0]["explained_share"] >= EXPLAINED_WELL and record["kept"] == 0
    assert record["looks"][0]["looked_for_diameter_px"] == record["diameter_px"] and record["diameter_source"] == "image"
    # A field that the estimate of 1.1.0 sized well gets the detection copy it had before.
    before = estimate_nuclear_diameter(image)["diameter_px"]
    assert record["component_diameter_px"] == before and record["diameters_px"] == [before]
    side = automatic_detection_max_side(image.shape, before)
    assert nuclear_detection_shape(image.shape, detection_max_side=detector.sides[0]) == \
        nuclear_detection_shape(image.shape, detection_max_side=side)


def test_the_share_that_nuclei_explain_falls_when_they_are_missing_merged_or_elsewhere():
    image, drawn = field()
    share = explained_share(image, drawn, 20)
    assert share > 0.6
    assert explained_share(image, np.zeros_like(drawn), 0) == 0
    assert explained_share(image, np.where(drawn % 2, drawn, 0), 20) < share - 0.1
    assert explained_share(image, np.ones_like(drawn), 600) < 0.2
    assert explained_share(image, np.roll(drawn, (10, 10), (0, 1)), 20) < share - 0.2
    # Neither the brightness nor the contrast of an image changes it.
    assert explained_share(image // 2 + 1000, drawn, 20) == pytest.approx(share, abs=0.02)


def test_touching_nuclei_found_as_one_are_looked_at_again_on_the_finest_copy():
    """A clump that spans the field, as a whole embryo was one nucleus with nuclear-size/1.1.0."""
    image, drawn = field()
    whole = np.zeros_like(drawn)
    whole[20:-20, 20:-20] = 1
    detector = Detector(enlarged(whole, 4), enlarged(drawn, 4))
    labels, _, record = detect_sized_nuclei(enlarged(image, 4), detector)
    assert count(labels) == count(drawn) and record["kept"] == 1 and len(record["looks"]) == 2
    assert detector.sides[0] is not None and detector.sides[1] is None and record["detection_max_side_px"] is None
    assert record["diameter_px"] == pytest.approx(record["looks"][1]["typical_diameter_px"])


@pytest.mark.parametrize("right", [0, 1])
def test_when_the_two_estimates_part_both_sizes_are_looked_at(monkeypatch, right):
    """Nuclei that touch, or the texture within them: the image decides, after the detection, not the estimate."""
    image, drawn = (enlarged(array, 3) for array in field())
    typical = typical_diameter(drawn)
    sizes = [typical, 2.4 * typical] if right == 0 else [typical / 2.4, typical]
    monkeypatch.setattr("cytellect_analysis.nuclear_detection._separated_diameter", lambda image: sizes[0])
    monkeypatch.setattr("cytellect_analysis.nuclear_detection.estimate_nuclear_diameter",
                        lambda image, protocol: {"diameter_px": sizes[1]})
    clumps = enlarged(expand_labels((field()[1] > 0).astype(np.uint32), 12), 3)
    detector = Detector(*((drawn, clumps) if right == 0 else (in_pieces(drawn, 20), drawn)))
    labels, _, record = detect_sized_nuclei(image, detector)
    assert labels is drawn and record["kept"] == right and record["diameter_px"] == sizes[right]
    assert detector.sides == [nuclear_side(image, size) for size in sizes]
    # Three times apart or more, the larger one is a clump, or the field: it is not looked at.
    sizes[1] = 3.1 * sizes[0]
    assert estimate_nuclear_size(image)["diameters_px"] == sizes[:1]


def test_nuclei_found_in_pieces_are_looked_at_again_on_a_coarser_copy():
    image, drawn = field()
    detector = Detector(in_pieces(drawn), drawn)
    labels, _, record = detect_sized_nuclei(image, detector)
    assert labels is drawn and record["kept"] == 1
    first, second = record["looks"]
    assert first["nuclei"] > 2 * second["nuclei"]
    assert second["detection_long_side_px"] == round(first["detection_long_side_px"] / 3)


def test_a_field_without_nuclei_has_none():
    """A coarse copy shows the noise as one object, and that object explains nothing."""
    empty = without_nuclei()
    nothing, everything = np.zeros(empty.shape, np.uint32), np.ones(empty.shape, np.uint32)
    for answers in ((everything, nothing, everything), (nothing, everything, everything), (nothing, nothing, nothing)):
        labels, _, record = detect_sized_nuclei(empty, Detector(*answers))
        assert count(labels) == 0 and record["diameter_px"] is None


def test_at_most_three_detections_and_none_of_the_same_size():
    image = enlarged(field()[0], 4)
    nothing = np.zeros(image.shape, np.uint32)
    _, _, record = detect_sized_nuclei(image, Detector(*[nothing] * (MAXIMUM_LOOKS + 1)))
    sizes = sorted(look["detection_long_side_px"] for look in record["looks"])
    assert len(sizes) <= MAXIMUM_LOOKS and all(b / a > 1.35 for a, b in zip(sizes, sizes[1:], strict=False))


def test_a_given_diameter_takes_the_place_of_the_estimate():
    image, drawn = (enlarged(array, 3) for array in field())
    typical = typical_diameter(drawn)
    detector = Detector(drawn)
    _, _, record = detect_sized_nuclei(image, detector, diameter_px=typical)
    assert detector.sides == [round(max(image.shape) * TARGET_DIAMETER_PX / typical)]
    assert record["diameter_source"] == "given" and record["diameter_px"] == typical
    assert "component_diameter_px" not in record  # the image was not asked
    # Nuclei in pieces: once more on a coarser copy, and the detection nearest to the given size is kept.
    labels, _, record = detect_sized_nuclei(image, Detector(in_pieces(drawn, 20), drawn), diameter_px=typical)
    assert labels is drawn and record["kept"] == 1
    for invalid in (0, -3, math.inf, math.nan):
        with pytest.raises(ValueError, match="nuclear_scale_diameter_invalid"):
            detect_sized_nuclei(image, Detector(drawn), diameter_px=invalid)


def small_field(factor=4):
    """The public field as a low magnification shows it: its pixels averaged in blocks, its nuclei 8 px wide."""
    image, drawn = field()
    height, width = (length // factor * factor for length in image.shape)
    blocks = image[:height, :width].reshape(height // factor, factor, width // factor, factor)
    return np.rint(blocks.mean(axis=(1, 3))).astype(image.dtype), drawn[factor // 2:height:factor, factor // 2:width:factor]


def test_small_nuclei_are_looked_at_in_an_enlarged_copy_too():
    image, drawn = small_field()
    typical, length = typical_diameter(drawn), max(image.shape)
    assert 6 < typical < SMALL_DIAMETER_PX
    missed = np.where(drawn % 3 == 0, drawn, 0)  # what the detector finds of nuclei as small as these
    detector = Detector(missed, drawn)
    labels, _, record = detect_sized_nuclei(image, detector)
    found = record["looks"][0]["typical_diameter_px"]
    assert labels is drawn and record["kept"] == 1 and detector.sides[0] is None
    assert detector.sides[1] == round(length * min(LARGEST_ENLARGEMENT, ENLARGED_DIAMETER_PX / found)) > length
    assert record["looks"][1]["detection_long_side_px"] == record["detection_max_side_px"] == detector.sides[1]
    assert needs_tiles(image.shape, detector.sides[1]) and not needs_tiles(image.shape, detector.sides[0])
    # 1.2.0 has no copy larger than the image, and a detection that explains the image is not repeated for its small nuclei
    # when these are 15 px wide or more.
    detector = Detector(missed, missed, missed)
    record = detect_sized_nuclei(image, detector, protocol=PROTOCOL_1_2)[2]
    assert all(side is None or side <= length for side in detector.sides) and record["protocol"] == PROTOCOL_1_2
    image, drawn = small_field(2)
    assert len(detect_sized_nuclei(image, Detector(drawn))[2]["looks"]) == 1


def test_a_field_with_small_nuclei_that_the_detector_misses_is_enlarged_by_the_estimate():
    image, drawn = small_field()
    nothing = np.zeros_like(drawn)
    labels, _, record = detect_sized_nuclei(image, Detector(nothing, drawn, nothing, nothing))
    assert labels is drawn and record["looks"][record["kept"]]["detection_long_side_px"] > max(image.shape)
    given = Detector(drawn)
    detect_sized_nuclei(image, given, diameter_px=8.0)
    assert given.sides == [round(max(image.shape) * 2.5)]
    detect_sized_nuclei(image, given := Detector(drawn), diameter_px=8.0, protocol=PROTOCOL_1_2)
    assert given.sides == [None]
    with pytest.raises(ValueError, match="nuclear_scale_protocol_invalid"):
        detect_sized_nuclei(image, given, protocol="nuclear-size/1.1.0")


def large_field():
    """Two public fields, one of them twice, in a dark plane beyond the side that is looked at as a whole."""
    plane, outlines = np.full((2304, 5120), 200, np.uint16), np.zeros((2304, 5120), np.uint32)
    for number, (y, x) in ((0, (0, 0)), (0, (900, 4300)), (1, (1500, 2100))):
        image, drawn = field(number)
        window = slice(y, y + image.shape[0]), slice(x, x + image.shape[1])
        plane[window], outlines[window] = image, np.where(drawn, drawn + outlines.max(), 0)
    return plane, outlines


def test_the_size_in_a_large_field_is_looked_for_in_windows_and_used_for_the_whole():
    plane, outlines = large_field()
    windows = windows_with_structure(plane)
    assert len(windows) == 2 and all(side.stop - side.start == WINDOW_PX for window in windows for side in window)
    assert len({np.unique(outlines[window]).size > 1 for window in windows}) == 1  # each of them holds nuclei
    calls = []

    def detect(part, side, number):
        assert number == len(calls)
        calls.append((part.shape, side))
        if part.shape == plane.shape:
            return outlines, {"whole": True}
        window = next(window for window in windows if np.array_equal(part, plane[window]))
        return outlines[window], {"whole": False}

    labels, engine_info, record = detect_sized_field(plane, detect)
    assert labels is outlines and engine_info == {"whole": True}
    looks = sum(len(window["looks"]) for window in record["windows"])
    assert [shape for shape, _ in calls] == [(WINDOW_PX, WINDOW_PX)] * looks + [plane.shape]
    middle = min(record["windows"], key=lambda window: window["diameter_px"])
    assert record["diameter_px"] == middle["diameter_px"] and record["detection_max_side_px"] == calls[-1][1]
    assert calls[-1][1] == round(max(plane.shape) * middle["scale"]) and record["kept"] == 0
    assert record["looks"][0]["nuclei"] == count(outlines)
    # A given size needs no window.
    calls.clear()
    record = detect_sized_field(plane, detect, diameter_px=80.0)[2]
    assert calls == [(plane.shape, plane.shape[1] // 2)] and record["diameter_source"] == "given" and "windows" not in record
    calls.clear()
    detect_sized_field(plane, detect, diameter_px=8.0)
    assert calls == [(plane.shape, round(plane.shape[1] * 2.5))]
    calls.clear()
    detect_sized_field(plane, detect, diameter_px=2.0)  # never more than three times
    assert calls == [(plane.shape, plane.shape[1] * 3)]
    # Without nuclei the field is detected all the same.
    empty = np.zeros_like(outlines)
    record = detect_sized_field(plane, lambda part, side, number: (empty[:part.shape[0], :part.shape[1]], {}))[2]
    assert record["diameter_px"] is None and record["looks"][0]["nuclei"] == 0


@pytest.mark.parametrize("width", [1, 3, 50, 64, 100])
def test_a_strip_beyond_one_run_has_windows_too(width):
    """A line scan, or a cut through a slide: narrower than the blocks that the windows are chosen by."""
    strip = np.full((width, 6000), 200, np.uint16)
    strip[:, 3000:3600] = np.arange(600) % 40 * 90
    for plane, long in ((strip, 1), (strip.T, 0)):
        window = windows_with_structure(plane)[0]
        assert window[long].start <= 3000 and window[long].stop >= 3600 and window[1 - long] == slice(0, width)
        labels = np.zeros(plane.shape, np.uint32)
        record = detect_sized_field(plane, lambda part, side, number: (np.zeros(part.shape, np.uint32), {}))[2]
        assert record["looks"][0]["nuclei"] == labels.max()


def test_the_estimate_measures_nuclei_that_touch_and_leaves_a_uniform_image_open():
    image, drawn = field()
    typical = typical_diameter(drawn)
    # Reduced to low magnification the nuclei of this dense field merge into clumps.
    low = np.rint(image[:516, :696].reshape(258, 2, 348, 2).mean(axis=(1, 3))).astype(image.dtype)
    estimate = estimate_nuclear_size(low)
    assert estimate["separated_diameter_px"] == pytest.approx(typical / 2, rel=0.2)
    assert estimate_nuclear_size(np.full((64, 64), 7, np.uint16)) == {
        "component_diameter_px": None, "separated_diameter_px": None, "diameters_px": []}


def recipe(**given):
    return SizedNuclearRecipe(region_set_id="nuclei", label="Nuclei", defining_channel_id="dna",
                              nuclear_role_source="recorded_stain", **given)


def test_recipe_is_a_version_of_its_own_with_an_optional_diameter():
    data = recipe().model_dump(mode="json")
    assert (data["version"], data["detection_scale"], data["nucleus_diameter_px"]) == ("1.9.0", PROTOCOL, None)
    assert RegionAnalysisRequest.model_validate({"field_ids": ["f1"], "recipe": data}).recipe == recipe()
    assert recipe(nucleus_diameter_px=85.5).nucleus_diameter_px == 85.5
    for invalid in (0, -1, "85", math.nan):
        with pytest.raises(ValueError):
            recipe(nucleus_diameter_px=invalid)


@pytest.mark.parametrize("diameter", [None, 5.0])
def test_worker_records_how_the_size_was_found_and_reuses_the_nuclei(tmp_path, monkeypatch, diameter):
    store, settings, config = nuclear_fields(tmp_path)
    config["recipe"] = recipe(nucleus_diameter_px=diameter).model_dump(mode="json")
    folders = []

    def detector(image, parameters, destination, executable, scratch_root=None, *, detection_max_side=None, in_tiles=False):
        folders.append(destination)
        destination.mkdir(parents=True)
        return detected_labels(), {}
    monkeypatch.setattr(regions, "detect_nuclei", detector)
    report = execute(store, settings, config)
    assert not report["field_failures"]
    provenance = read_json(store.safe_path("results", "r1", "provenance.json"))
    scale = provenance["fields"]["f1"]["detector"]["detection_scale"]
    assert scale["protocol"] == PROTOCOL and len(scale["looks"]) == len(folders)
    assert scale["diameter_source"] == ("image" if diameter is None else "given")
    # What a detector leaves lies in the field's folder "engine", as ever; only that of the kept detection stays.
    assert {folder.parent.name for folder in folders} == {"engine"}
    assert [folder.exists() for folder in folders] == [number == scale["kept"] for number in range(len(folders))]
    methods = region_methods(config, report, provenance)
    assert f"Detection scale: {PROTOCOL}." in methods
    assert f"Field f1 detection scale {PROTOCOL}: nucleus diameter used" in methods
    assert diameter is None or "nucleus diameter used 5.0 px (given)" in methods
    detections = len(folders)
    repeated = execute(store, settings, {**config, "reuse_revision": "r1"}, "r2")
    assert not repeated["field_failures"] and len(folders) == detections
    provenance["fields"]["f1"]["detector"]["detection_scale"]["protocol"] = "nuclear-size/1.1.0"
    store.safe_path("results", "r1", "provenance.json").write_text(json.dumps(provenance))
    refused = execute(store, settings, {**config, "reuse_revision": "r1"}, "r3")
    assert refused["field_failures"] == [{"field_id": "f1", "reason": "region_parent_detector_provenance_invalid"}]


def test_a_field_without_nuclei_is_measured_as_none(tmp_path, monkeypatch):
    store, settings, config = nuclear_fields(tmp_path)
    config["recipe"] = recipe().model_dump(mode="json")
    monkeypatch.setattr(regions, "detect_nuclei", lambda image, *a, **k: (np.zeros(image.shape, np.uint32), {}))
    report = execute(store, settings, config)
    assert report["field_failures"] == [] and report["field_tables"]["f1"]["rows"] == []
    provenance = read_json(store.safe_path("results", "r1", "provenance.json"))
    assert f"Field f1 detection scale {PROTOCOL}: no nuclei found" in region_methods(config, report, provenance)


def test_fields_sized_in_different_ways_are_compared_together(tmp_path, monkeypatch):
    """New images of a workspace that has nuclei of 1.1.0, and a field whose diameter was given, join one comparison."""
    auto = {"version": "1.7.0", "detection_scale": "nuclear-size/1.1.0"}
    given = {"version": "1.9.0", "detection_scale": PROTOCOL, "nucleus_diameter_px": 7.0}
    client, app, settings, wid, body, _ = setup_cohort(tmp_path, nuclear=True, monkeypatch=monkeypatch, recipes=[auto, given])
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert queued.status_code == 202, queued.text
    report = finish_analysis(app, settings)
    assert report["field_failures"] == [] and report["recipe"].get("nucleus_diameter_px") is None
    saved = app.state.store.one(regions.revisions, id=queued.json()["revision_id"])
    provenance = read_json(app.state.store.safe_path(saved["result_dir"], "provenance.json"))
    methods = region_methods(saved["config"], report, provenance)
    assert "Detection scale: nuclear-size/1.1.0." in methods and f"Detection scale: {PROTOCOL}." in methods
    assert "nucleus diameter used 7.0 px (given)" in methods


# --- the real detector ---

@pytest.fixture
def fiji(tmp_path):
    executable = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not executable:
        pytest.skip("Real Fiji runtime not configured; this check has NOT passed")
    from cytellect_analysis.engine import detect_nuclei

    def find(image, name="field", **given):
        return detect_sized_nuclei(image, lambda side, number: detect_nuclei(
            image, NuclearDetectorSpec(), tmp_path / f"{name}-{number}", executable, detection_max_side=side,
            in_tiles=needs_tiles(image.shape, side)), **given)
    return find


@pytest.mark.fiji
def test_real_detections_keep_whole_nuclei_at_every_magnification(fiji):
    """The public BBBC013 field as it is, and enlarged six times as with a higher magnification: the nuclei are the same
    ones (touching ones are told apart a little better), whether their size is estimated or given."""
    original = tifffile.imread(PUBLIC / "bbbc013/A01-dapi.tif")
    labels, _, record = fiji(original)
    large = np.rint(resize(original, (3840, 3840), order=1, preserve_range=True)).astype(original.dtype)
    estimated, _, sized = fiji(large, "estimated")
    assert sized["detection_max_side_px"] is not None and len(sized["looks"]) == 1
    assert count(labels) <= count(estimated) <= 1.15 * count(labels)
    given, _, sized = fiji(large, "given", diameter_px=6 * record["looks"][0]["typical_diameter_px"])
    assert sized["detection_max_side_px"] is not None and count(given) == pytest.approx(count(estimated), rel=0.05)


@pytest.mark.fiji
def test_real_detections_find_the_nuclei_behind_a_wrong_estimate(fiji, monkeypatch):
    """As in tissue: the estimate takes the field for one nucleus, the detector finds clumps, and the search goes on."""
    image, drawn = field()
    right, _, _ = fiji(image)
    monkeypatch.setattr("cytellect_analysis.nuclear_detection.estimate_nuclear_size", lambda image: {
        "component_diameter_px": 600.0, "separated_diameter_px": 600.0, "diameters_px": [600.0]})
    found, _, record = fiji(image, "wrong")
    assert record["looks"][0]["nuclei"] < count(drawn) / 4  # what 1.1.0 would have returned
    assert np.array_equal(found, right) and count(found) == pytest.approx(count(drawn), rel=0.15)


@pytest.mark.fiji
def test_real_detections_of_a_field_without_nuclei_and_of_one_under_a_bright_background(fiji):
    labels, _, record = fiji(without_nuclei(), "empty")
    assert count(labels) == 0 and record["diameter_px"] is None
    image = tifffile.imread(PUBLIC / "nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif")
    labels, _, _ = fiji(image, "background")
    areas = np.bincount(labels.ravel())[1:]
    assert count(labels) >= 5 and areas.max() < 0.05 * image.size
