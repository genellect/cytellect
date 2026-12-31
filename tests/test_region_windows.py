"""A region is read inside its bounding box, and the steps that do so, nucleolar detection and the binding of model instances to
nuclei, give the results of reading the whole image for every region."""
import json
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import cellpose_engine, ncl_objects, ncl_signal_support, nucleolar_detector_v2
from cytellect_analysis.cellpose_engine import bind_nucleolar_candidates, exclude_nuclear_scale_candidates
from cytellect_analysis.masks import region_boxes
from cytellect_analysis.ncl_signal_support import refine_ncl_signal_support
from cytellect_analysis.nucleolar_detector_v2 import (
    NucleolarDetectorV20,
    NucleolarDetectorV21,
    NucleolarDetectorV22,
    _detection_signals,
    detect_nucleoli_v2,
)
from cytellect_analysis.region_windows import grown, inside
from scipy import ndimage as ndi
from skimage import restoration
from skimage.restoration import rolling_ball

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"
A09 = "IXMtest_A09_s1_w1CE70AD49-290D-4312-82E6-CDC717F32637"
SMALL = "ds6b-30min-cis100-294-nuclear-640"
# Corners of registered public images with saved nuclei (baseline/outlines.npz): their one stain stands in for every
# channel, because only the two ways of reading are compared and not what is detected.
APART = (f"nuclear-scale/{SMALL}", f"nuclear-scale/{SMALL}.tif", 640)  # 16 bits, six nuclei
CROWDED = (f"bbbc039/{A09}", f"bbbc039/image/{A09}.tif", 260)  # 16 bits, 29 nuclei
CROWDED_8_BITS = ("bbbc013/A01", "bbbc013/A01-gfp.tif", 220)  # 36 nuclei, the signal beside them too


def public_corner(field, image, size):
    nuclei = np.load(PUBLIC / "baseline/outlines.npz")[f"{field}/nuclei"]
    return tifffile.imread(PUBLIC / image)[:size, :size], nuclei[:size, :size]


def scattered(labels):
    """The same regions with large, sparse numbers in another order."""
    return (labels.astype(np.int64) * 65_537_003 % 4_294_967_291).astype(np.uint32)


def whole_image(labels):
    return dict.fromkeys(region_boxes(labels), (slice(0, labels.shape[0]), slice(0, labels.shape[1])))


def both_ways(monkeypatch, calculate):
    """With the whole image read for every region, and in boxes."""
    with monkeypatch.context() as patch:
        for module in (nucleolar_detector_v2, cellpose_engine, ncl_signal_support):
            patch.setattr(module, "region_boxes", whole_image)
        whole = calculate()
    return whole, calculate()


def assert_same(monkeypatch, calculate):
    """Arrays and records, with their types and order; the result."""
    whole, new = both_ways(monkeypatch, calculate)
    for one, other in zip(whole, new, strict=True):
        if isinstance(one, np.ndarray):
            np.testing.assert_array_equal(one, other, strict=True)
        else:
            assert json.dumps(one) == json.dumps(other)
    return new


@pytest.fixture
def labels():
    found = np.zeros((9, 12), np.uint32)
    found[0:3, 0:4] = 7  # touches two borders
    found[1:6, 5:9] = 2
    found[2:5, 6:8] = 0  # a hole
    found[3, 6] = 4_000_000_000  # one pixel, inside the box of another region
    found[7, 0] = found[8, 10] = 3  # two separate parts
    return found


def test_every_label_has_a_box_that_holds_all_of_it(labels):
    windows = region_boxes(labels)
    assert list(windows) == [2, 3, 7, 4_000_000_000]
    image = np.arange(labels.size).reshape(labels.shape)
    for label, window in windows.items():
        np.testing.assert_array_equal(image[window][labels[window] == label], image[labels == label])
    assert region_boxes(np.zeros((4, 4), np.uint32)) == {}


@pytest.mark.parametrize("margin", [0, 1, 4, 50])
def test_a_window_grown_and_found_again_is_the_same_place(margin, labels):
    image = np.arange(labels.size).reshape(labels.shape)
    for window in region_boxes(labels).values():
        outer = grown(window, margin, labels.shape)
        padded = np.pad(image, margin, constant_values=-1)[window[0].start:window[0].stop + 2 * margin,
                                                           window[1].start:window[1].stop + 2 * margin]
        np.testing.assert_array_equal(image[outer].ravel(), padded[padded >= 0])
        np.testing.assert_array_equal(image[outer][inside(window, outer)], image[window])


@pytest.mark.parametrize("parameters", [
    NucleolarDetectorV20(), NucleolarDetectorV20(smoothing_sigma_px=0, rim_exclusion_px=0),
    NucleolarDetectorV20(source="marker"),
    NucleolarDetectorV21(), NucleolarDetectorV21(smoothing_sigma_px=0, rim_exclusion_px=0, minimum_solidity=0),
    NucleolarDetectorV22(minimum_contrast_snr=2),
], ids=["2.0.0 dark", "2.0.0 dark, no smoothing or rim", "2.0.0 marker", "2.1.0", "2.1.0, no smoothing or rim", "2.2.0"])
@pytest.mark.parametrize("corner", [APART, CROWDED, CROWDED_8_BITS], ids=["apart", "crowded", "crowded, 8 bits"])
def test_nucleoli_are_the_same_both_ways(corner, parameters, monkeypatch):
    image, nuclei = public_corner(*corner)
    nuclei = scattered(nuclei)
    _, info = assert_same(monkeypatch, lambda: detect_nucleoli_v2(image, image, nuclei, parameters, pixel_area_um2=0.1))
    assert list(info["nucleolar_states"]) == sorted(set(nuclei.ravel().tolist()) - {0})
    assert_same(monkeypatch, lambda: detect_nucleoli_v2(image, image, np.zeros_like(nuclei), parameters))


@pytest.mark.parametrize("parameters", [
    NucleolarDetectorV20(), NucleolarDetectorV21(), NucleolarDetectorV21(smoothing_sigma_px=0),
], ids=["dark", "marker", "marker, no smoothing"])
def test_a_window_is_filtered_as_in_the_whole_image(parameters):
    image, nuclei = public_corner(*APART)
    whole, new = (_detection_signals(image, windows(nuclei), parameters) for windows in (whole_image, region_boxes))
    for nucleus, window in region_boxes(nuclei).items():
        np.testing.assert_array_equal(whole[nucleus][window], new[nucleus], strict=True)


@pytest.mark.parametrize(("corner", "reads"), [(APART, 6), (CROWDED, 1)], ids=["apart", "crowded"])
def test_the_filters_read_the_windows_or_the_image_once(corner, reads, monkeypatch):
    image, nuclei = public_corner(*corner)
    sizes = []
    monkeypatch.setattr(restoration, "rolling_ball",
                        lambda raw, radius: sizes.append(raw.size) or rolling_ball(raw, radius=radius))
    both_ways(monkeypatch, lambda: detect_nucleoli_v2(image, image, nuclei, NucleolarDetectorV21()))
    whole, *new = sizes
    assert whole == image.size and len(new) == reads
    assert new == [image.size] if reads == 1 else sum(new) < image.size


def test_every_nucleus_is_a_step(monkeypatch):
    """By these signs a long job is known to go on."""
    given = []
    for module in (nucleolar_detector_v2, ncl_objects):
        monkeypatch.setattr(module, "step_done", lambda: given.append(1))
    image, nuclei = public_corner(*CROWDED)
    dark = np.where(nuclei == nuclei.max(), 0, image)  # one that says nothing is a step, too
    detect_nucleoli_v2(dark, dark, nuclei, NucleolarDetectorV21())
    assert len(given) == len(region_boxes(nuclei)) == 29
    ncl_objects.detect_ncl_objects(image, ncl_objects.NclObjectDetector(), nuclei=nuclei)
    assert len(given) == 2 * 29


@pytest.mark.parametrize(("corner", "nuclear_sized", "reasons"), [
    (CROWDED, True, {"touches_nuclear_boundary"}),
    (CROWDED_8_BITS, False, {"touches_nuclear_boundary", "crosses_nuclear_boundary", "multiple_parent_nuclei",
                             "outside_adopted_nuclei"}),
], ids=["crowded", "crowded, 8 bits"])
def test_binding_is_the_same_both_ways(corner, nuclear_sized, reasons, monkeypatch):
    """The labels stand in for a model's answer: the bright parts of a public image, alone and several with one number."""
    image, nuclei = public_corner(*corner)
    parents = scattered(nuclei)
    parts = ndi.label(image > np.percentile(image[nuclei > 0], 60))[0].astype(np.uint32)
    for raw in (scattered(parts), np.where(parts, parts % 7 + 1, 0).astype(np.uint32)):
        filtered, excluded = assert_same(monkeypatch, lambda: exclude_nuclear_scale_candidates(raw, parents, 0.5))
        labels, binding = assert_same(monkeypatch, lambda: bind_nucleolar_candidates(filtered, parents))
        assert_same(monkeypatch, lambda: refine_ncl_signal_support(image, labels, nuclei))
        # Every way to treat a candidate occurs.
        assert bool(excluded) == nuclear_sized and labels.any()
        assert {item["reason"] for item in binding["review_candidates"]} == reasons
    nothing = np.zeros_like(parts)
    _, binding = assert_same(monkeypatch, lambda: bind_nucleolar_candidates(nothing, parents))
    assert binding["nucleolar_states"] == dict.fromkeys(region_boxes(parents), "no_candidate")
    assert_same(monkeypatch, lambda: bind_nucleolar_candidates(parts, nothing))
