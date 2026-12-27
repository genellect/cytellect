"""Nuclei at the size at which they explain the image (nuclear-size/1.2.0, 1.3.0): the search, the recipe, the worker, Fiji.

The search is tested on registered public images, with two stand-ins for the detector: the outlines drawn for an image
(BBBC039), from which what a wrong detection copy gives (a clump, pieces, nothing) is made; and what Fiji/StarDist found in
fifteen small images on the copies that the search asks for (fixtures/public/nuclear-size). Detections of today need Fiji."""
import json
import math
import os
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import nuclear_detection, nuclear_noise
from cytellect_analysis.engine import EngineUnavailable, needs_tiles, nuclear_detection_shape
from cytellect_analysis.nuclear_detection import (
    ENLARGED_DIAMETER_PX,
    EXPLAINED_WELL,
    LARGEST_ENLARGEMENT,
    MAXIMUM_LOOKS,
    PROTOCOL,
    PROTOCOL_1_2,
    SMALL_DIAMETER_PX,
    WINDOW_PX,
    _Structure,
    detect_sized_field,
    detect_sized_nuclei,
    estimate_nuclear_size,
    explained_share,
    windows_with_structure,
)
from cytellect_analysis.nuclear_noise import Noise, contrasts, is_noise, noise_of
from cytellect_analysis.nuclear_scale import (
    TARGET_DIAMETER_PX,
    automatic_detection_max_side,
    estimate_nuclear_diameter,
)
from cytellect_analysis.region_contracts import NuclearDetectorSpec, RegionAnalysisRequest, SizedNuclearRecipe
from cytellect_analysis.region_exports import _sized_field, _sized_methods, region_methods
from cytellect_api.db import workspaces
from cytellect_api.storage import read_json
from cytellect_worker import regions
from scipy import ndimage as ndi
from skimage.segmentation import expand_labels
from skimage.transform import resize
from test_public_bbbc039 import benchmark
from test_region_cohorts import HEADERS, finish_analysis, setup_cohort
from test_region_nuclear_worker import detected_labels, nuclear_fields
from test_region_worker import execute

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"
FIELDS = benchmark.verify()["images"]
CROPS = PUBLIC / "nuclear-size"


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


class Recorded:
    """What Fiji/StarDist found in a small public crop on each copy, given back for the copy that is asked for."""
    def __init__(self, name):
        self.image = tifffile.imread(CROPS / f"{name}.tif")
        with np.load(CROPS / "detections.npz") as saved:
            found = {key.partition("/")[2]: saved[key].astype(np.uint32) for key in saved.files if key.startswith(f"{name}/")}
        self.drawn = found.pop("drawn", None)
        self.found, self.asked = {int(side): labels for side, labels in found.items()}, []

    def on(self, side):
        copy = max(nuclear_detection_shape(self.image.shape, detection_max_side=side, in_tiles=max(self.found) > max(self.image.shape)))
        nearest = min(self.found, key=lambda known: abs(known - copy))
        assert abs(nearest - copy) <= 0.03 * copy, f"no detection was recorded on a copy of {copy} px"
        return self.found[nearest]

    def __call__(self, side, number):
        self.asked.append(side)
        return self.on(side), {}

    def of_one_estimate(self):
        """The result of nuclear-size/1.1.0."""
        return self.on(automatic_detection_max_side(self.image.shape, estimate_nuclear_diameter(self.image)["diameter_px"]))


def matched(drawn, found):
    """Drawn nuclei that one found nucleus covers, with more than half of their union in common."""
    pairs, pixels = np.unique(drawn.astype(np.int64) * (int(found.max()) + 1) + found, return_counts=True)
    a, b = np.divmod(pairs, int(found.max()) + 1)
    union = np.bincount(drawn.ravel())[a] + np.bincount(found.ravel())[b] - pixels
    return int(((a > 0) & (b > 0) & (pixels > 0.5 * union)).sum())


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
    assert (record["looks"][0]["reason"], record["kept_because"]) == ("components", "only_detection")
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
    # In a large field, which is judged on blocks of pixels, it is greatest where the nuclei are, not half a block beside.
    image, drawn = (np.tile(array, (6, 6)) for array in (image, drawn))
    share = explained_share(image, drawn, 20)
    assert all(explained_share(image, np.roll(drawn, (shift, shift), (0, 1)), 20) < share for shift in (-2, 2))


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
    assert record["kept_because"] == "explains_most"
    assert [look["reason"] for look in record["looks"]] == ["parts", "components"]
    # However far apart they are, neither is thrown away; when they agree, that of 1.1.0 is used.
    sizes[1] = 9 * sizes[0]
    assert estimate_nuclear_size(image)["diameters_px"] == sizes
    sizes[1] = 1.5 * sizes[0]
    assert estimate_nuclear_size(image)["diameters_px"] == sizes[1:]


def test_nuclei_found_in_pieces_are_looked_at_again_on_a_coarser_copy():
    image, drawn = field()
    detector = Detector(in_pieces(drawn), drawn)
    labels, _, record = detect_sized_nuclei(image, detector)
    assert labels is drawn and record["kept"] == 1
    first, second = record["looks"]
    assert first["nuclei"] > 2 * second["nuclei"]
    assert second["detection_long_side_px"] == round(first["detection_long_side_px"] / 3)


def around(labels, share):
    """The square window in which the nucleus nearest to the middle of the field is so wide, as part of the side."""
    middle = [length / 2 for length in labels.shape]
    number = min(range(1, int(labels.max()) + 1), key=lambda n: math.dist(
        [np.mean(place) for place in np.nonzero(labels == n)] or middle, middle) if (labels == n).any() else math.inf)
    places = np.nonzero(labels == number)
    side = min(round(2 * math.sqrt(len(places[0]) / math.pi) / share), *labels.shape)
    start = [min(max(0, round(float(np.mean(place)) - side / 2)), length - side)
             for place, length in zip(places, labels.shape, strict=True)]
    return tuple(slice(begin, begin + side) for begin in start), number


@pytest.mark.parametrize("share", [0.3, 0.5, 0.8])
@pytest.mark.parametrize("number", range(len(FIELDS)))
def test_a_nucleus_that_fills_much_of_the_field_stays_one(number, share):
    """As at high magnification, with the detector as it is there: on a fine copy it finds the texture of a wide nucleus."""
    whole, drawn = field(number)
    window, _ = around(drawn, share)
    factor = math.ceil(600 / (window[0].stop - window[0].start))
    image = enlarged(np.ascontiguousarray(whole[window]), factor)
    nuclei = np.unique(drawn[window], return_inverse=True)[1].reshape(whole[window].shape).astype(np.uint32)
    nuclei = enlarged(nuclei, factor)
    width = share * max(image.shape)

    def detector(side, _):
        on_the_copy = width * max(nuclear_detection_shape(image.shape, detection_max_side=side)) / max(image.shape)
        return (nuclei if on_the_copy < 90 else in_pieces(nuclei, round(width / 5), round(width / 40))), {}
    labels, _, record = detect_sized_nuclei(image, detector)
    assert labels is nuclei, record
    # The measure holds for them, too: right outlines explain the image well however wide the nuclei are.
    assert explained_share(image, nuclei, width) >= EXPLAINED_WELL


def test_wide_nuclei_that_the_detector_cut_on_its_own_copy_are_found_whole():
    """HaCaT cells and a cryosection (public, with drawn outlines) in which nuclei fill a third to a half of the field."""
    for name in ("wide-nucleus", "wide-nuclei"):
        crop = Recorded(name)
        labels, _, record = detect_sized_nuclei(crop.image, crop)
        assert count(labels) == record["looks"][record["kept"]]["nuclei"] < record["looks"][0]["nuclei"]
        assert matched(crop.drawn, labels) == count(labels) >= matched(crop.drawn, crop.of_one_estimate())


def test_wide_nuclei_that_touch_are_looked_at_again_though_what_was_found_explains_the_image():
    """Neuroblastoma cells (public, with drawn outlines): on the copy of the estimate two nuclei are one, and halves of
    others are missing. That explains the image well all the same; only their width asks for the finest copy."""
    crop = Recorded("touching-wide-nuclei")
    labels, _, record = detect_sized_nuclei(crop.image, crop)
    first, second = record["looks"]
    assert first["explained_share"] >= EXPLAINED_WELL and first["nuclei"] == count(crop.of_one_estimate()) == 5
    assert second["reason"] == "finest" and crop.asked[1] is None
    assert count(labels) == matched(crop.drawn, labels) == 8


@pytest.mark.parametrize("name,nuclei,by_eye", [("chromocentres-48h", 20, 21), ("chromocentres-24h", 17, 19)])
def test_the_bright_spots_of_a_nucleus_do_not_pass_for_nuclei(name, nuclei, by_eye):
    """Mouse nuclei with chromocentres, among condensed bodies of dying cells: on a fine copy the spots are found, 131 and
    86 of them, and hold more of the brightness differences than the nuclei."""
    crop = Recorded(name)
    labels, _, record = detect_sized_nuclei(crop.image, crop)
    assert count(labels) == nuclei and abs(nuclei - by_eye) <= 2
    assert max(look["nuclei"] for look in record["looks"]) > 4 * by_eye
    # What counts ends at 1.5 times the brightness of a usual nucleus, and the spots do not set what is usual.
    structure = _Structure(crop.image)
    inside = labels[structure.places] > 0
    background, usual = np.median(structure.grid[~inside]), np.median(structure.grid[inside])
    assert 1.4 < (structure.grid.max() - background) / (usual - background) < 1.6


def test_the_limit_on_brightness_does_not_cut_into_usual_nuclei():
    for image, drawn in map(field, range(len(FIELDS))):
        structure = _Structure(image)
        inside = structure.grid[drawn[structure.places] > 0]
        assert np.median(inside) < structure.grid.max()
        # Nor where a window holds hardly any nucleus, and what stands out is mostly noise.
    crop = Recorded("one-small-nucleus")
    labels, _, record = detect_sized_nuclei(crop.image, crop)
    assert count(labels) == matched(crop.drawn, labels) == 1 and record["kept_because"] == "explains_most"


def test_a_noisy_plane_keeps_its_nuclei_and_an_empty_one_has_none():
    """Planes of one public stack: weak nuclei under noise, which a coarser copy averages, and none below the cells."""
    for name, nuclei in (("noisy-plane-12", 17), ("noisy-plane-10", 14)):
        crop = Recorded(name)
        labels, _, record = detect_sized_nuclei(crop.image, crop)
        assert count(labels) == nuclei and np.array_equal(labels, crop.of_one_estimate())
    assert record["looks"][0]["nuclei"] == 0  # on the finest copy of plane 10 the detector sees nothing at all
    for name in ("empty-plane-6", "empty-plane-3"):  # of the second one the finest copy shows an object, too
        crop = Recorded(name)
        labels, _, record = detect_sized_nuclei(crop.image, crop)
        assert count(crop.of_one_estimate()) == 1 and count(labels) == 0 and record["kept_because"] == "nothing_explained"
    assert record["looks"][0]["nuclei"] == 1


@pytest.mark.parametrize("name,before", [("jpeg-blocks", 41), ("counted-photons", 2470)])
def test_an_empty_field_has_no_nuclei_whatever_its_noise_looks_like(name, before):
    """Two public 8-bit fields without a nucleus: the blocks of a JPEG, no more than 2 of 255 above the ground, and single photons.
    The detector stretches both to full brightness, and an enlarged copy shows a pixel as wide as a nucleus."""
    crop = Recorded(name)
    labels, _, record = detect_sized_nuclei(crop.image, crop)
    enlarged = next(look for look in record["looks"] if look["reason"] == "enlarged")
    assert enlarged["nuclei"] == enlarged["noise"] == before and enlarged["explained_share"] == 0
    assert not labels.any() and record["diameter_px"] is None and record["kept_because"] == "nothing_explained"
    assert "is no more than the noise of the image" in field_line(record) and "no nuclei found" in field_line(record)
    # The same in a field that is searched in windows and then detected as a whole.
    labels, _, record = detect_sized_field(crop.image, lambda part, side, number: (crop.found[max(crop.found)], {}), diameter_px=5.0)
    assert not labels.any() and record["kept_because"] == "nothing_explained" and record["looks"][0]["noise"] == before
    assert field_line({**record, "windows": []}).endswith(f"{before} objects, of which the usual one is no more than the noise of the image. No nuclei is the result.")


@pytest.mark.parametrize("name", ["touching-wide-nuclei", "wide-nuclei", "noisy-plane-12", "noisy-plane-10", "one-small-nucleus", "very-wide-nucleus"])
def test_dim_nuclei_are_not_taken_for_noise(name):
    """How bright they are does not matter, only the noise beside them: the drawn nuclei of public crops, also with as few as one or
    two steps of brightness, with 12 bits moved up to 16, on an offset, and as fractions."""
    crop = Recorded(name)
    image, drawn = crop.image, crop.drawn if crop.drawn is not None else detect_sized_nuclei(crop.image, crop)[0].astype(np.int64)
    above = float(np.median(contrasts(image, drawn)[0]))
    ways = {"as it is": image, "12 bits in 16": image.astype(np.uint32) * 16, "offset": image.astype(np.uint32) + 5000, "fractions": image.astype(np.float32) / float(image.max())}
    if noise_of(image).pixel < above / 4:  # what is left of planes that are mostly noise says nothing
        dark = float(np.percentile(image, 5))
        ways |= {f"{steps} steps": np.clip((image.astype(float) - dark) / above * steps, 0, 255).round().astype(np.uint8) for steps in (1, 2, 3)}
    assert [way for way, seen in ways.items() if is_noise(seen, drawn, noise_of(seen))] == []


@pytest.mark.parametrize("photons", [.35, .7, 1.5])
@pytest.mark.parametrize("name", ["touching-wide-nuclei", "wide-nuclei", "noisy-plane-12", "noisy-plane-10", "very-wide-nucleus"])
def test_nuclei_of_less_than_a_photon_to_the_pixel_are_not_taken_for_noise(name, photons):
    """The drawn nuclei of public crops, seen with so few photons that most of their pixels are 0. Counts are exact, however they are written:
    one step of the numbers is one photon and no rounding. Objects of the noise beside them stay what they are."""
    crop = Recorded(name)
    drawn = crop.drawn if crop.drawn is not None else detect_sized_nuclei(crop.image, crop)[0].astype(np.int64)
    dark = float(np.percentile(crop.image, 5))
    light = np.clip(crop.image.astype(float) - dark, 0, None) / (float(crop.image[drawn > 0].mean()) - dark)
    counts = np.random.default_rng(7).poisson(photons * light + .03)
    bright = ndi.label(np.where(drawn > 0, 0, counts) >= 1)[0] if photons < 1 else None
    for written in (counts.astype(np.uint8), (counts * 36).astype(np.uint16), counts.astype(np.uint16) + 100, counts.astype(np.float32) / 7):
        assert not is_noise(written, drawn, noise_of(written))
        assert bright is None or is_noise(written, bright, noise_of(written))


def test_numbers_that_were_rounded_together_are_no_photons():
    """The blocks of a JPEG and the clouds of a smooth plane are one step high, too, but neighbours have them together."""
    crop = Recorded("jpeg-blocks")
    cloud = ndi.gaussian_filter(Recorded("wide-nuclei").image.astype(float), 12)
    cloud = (3 * (cloud - cloud.min()) / np.ptp(cloud)).round().astype(np.uint8)
    for image in (crop.image, cloud):
        assert nuclear_noise._each_by_itself(image, np.ones(image.shape, bool), noise_of(image)) is None


@pytest.mark.parametrize("unit", [2, 3, 4, 8, 16])
def test_an_image_that_was_enlarged_by_repeating_its_pixels_is_judged_as_it_was(unit):
    def enlarged(plane):
        return plane.repeat(unit, axis=0).repeat(unit, axis=1)
    for name in ("wide-nuclei", "noisy-plane-12", "counted-photons"):
        crop = Recorded(name)
        found = crop.found[max(crop.found)]
        once, now = noise_of(crop.image), noise_of(enlarged(crop.image))
        assert (now.unit, now.block, now.pixel) == (unit, 0, pytest.approx(once.pixel)) and once.unit == 1
        assert is_noise(enlarged(crop.image), enlarged(found), now) == is_noise(crop.image, found, once) == (name == "counted-photons")


def test_a_copy_that_shows_noise_changes_nothing_in_what_the_others_explain(monkeypatch):
    """An unstained section got 1,694 objects of an enlarged copy instead of 183, only because a coarse one was noise."""
    def looks(name):
        crop = Recorded(name)
        return detect_sized_nuclei(crop.image, crop)[2]["looks"]
    before = looks("organoid")
    assert len(before) > 1
    coarsest = min(look["detection_long_side_px"] for look in before)
    seen = [look["nuclei"] for look in before if look["detection_long_side_px"] == coarsest]
    monkeypatch.setattr("cytellect_analysis.nuclear_detection.is_noise", lambda image, labels, *more: count(labels) in seen)
    after = looks("organoid")
    assert [look["noise"] for look in after if look["detection_long_side_px"] == coarsest] == seen
    assert [look["explained_share"] for look in after if "noise" not in look] == [look["explained_share"] for look in before if look["detection_long_side_px"] != coarsest]


def test_the_blocks_of_a_jpeg_are_seen_only_where_they_are():
    assert noise_of(Recorded("jpeg-blocks").image) == Noise(pytest.approx(1, abs=.01), 2, 1)
    assert all(noise_of(Recorded(name).image).block == 0 for name in ("wide-nuclei", "noisy-plane-12", "empty-plane-6", "counted-photons"))
    # A plane of one value, and one that is too small to tell its noise.
    assert noise_of(np.zeros((40, 40), np.uint16)) == noise_of(np.arange(144, dtype=np.uint8).reshape(12, 12)) == Noise(0, 0)


def test_a_glow_that_only_a_coarse_copy_shows_is_no_nucleus():
    """A stain without nuclei (public, DNA damage foci): on a coarse copy its glow passes for one object, which explains more
    than it leaves open, as a nucleus as wide as the field does. The finest copy decides: a nucleus shows there, too."""
    crop = Recorded("glow-without-nuclei")
    labels, _, record = detect_sized_nuclei(crop.image, crop)
    assert count(crop.of_one_estimate()) > 0 and count(labels) == 0 and record["kept_because"] == "nothing_explained"
    glow = min(record["looks"], key=lambda look: look["detection_long_side_px"])
    assert glow["nuclei"] == 1 and max(record["looks"], key=lambda look: look["detection_long_side_px"])["nuclei"] == 0
    assert explained_share(crop.image, crop.on(glow["detection_max_side_px"]), glow["typical_diameter_px"]) > 0.5


def test_a_nucleus_nearly_as_wide_as_the_field_is_not_taken_for_an_uneven_background():
    """Two thirds of the field (public, with drawn outlines): a background that varies within the field can take its
    place, but it explains far more than it leaves open."""
    crop = Recorded("very-wide-nucleus")
    labels, _, record = detect_sized_nuclei(crop.image, crop)
    assert count(labels) == matched(crop.drawn, labels) == 1
    assert record["looks"][record["kept"]]["typical_diameter_px"] > 0.6 * max(crop.image.shape)


def test_an_embryo_is_not_one_nucleus_however_well_its_outline_explains_the_image():
    """A fruit fly embryo on a dark field (public, 289 nuclei drawn), found as one object on two copies. Against a stiff
    background it explains more than its nuclei do, and nothing against theirs: a detection has to hold against every one."""
    crop = Recorded("embryo")
    labels, _, record = detect_sized_nuclei(crop.image, crop, protocol=PROTOCOL_1_2)
    assert [look["nuclei"] for look in record["looks"]] == [1, 1, 324] and count(crop.of_one_estimate()) == 1
    assert explained_share(crop.image, crop.of_one_estimate(), record["component_diameter_px"]) > 0.8
    assert record["kept"] == 2 and matched(crop.drawn, labels) >= 0.95 * count(crop.drawn)
    # Its nuclei are narrower than 15 px: 1.3.0 asks for an enlarged copy too (the recording has none: it answers with
    # the finest one), and keeps them all the same.
    labels, _, record = detect_sized_nuclei(crop.image, crop)
    assert [look["reason"] for look in record["looks"]].count("enlarged") == 1
    assert matched(crop.drawn, labels) >= 0.95 * count(crop.drawn)


def test_a_clump_does_not_win_by_the_glow_around_it():
    """An organoid (public): as one object it takes the glow of the tissue for itself. Judged against the background that
    goes with its nuclei as well, it explains far less than they do."""
    crop = Recorded("organoid")
    labels, _, record = detect_sized_nuclei(crop.image, crop)
    assert count(crop.of_one_estimate()) == 1 and count(labels) == 88
    # Nuclei there touch, and lie in a glow: only what is brighter than its surroundings measures them.
    assert record["separated_diameter_px"] == pytest.approx(typical_diameter(labels), rel=0.3)


def test_small_nuclei_beside_a_bright_band_are_found_and_the_band_is_no_nucleus():
    """The edge of a section of mouse muscle (public): on a coarse copy the bright fold is two objects as wide as half the field.
    With 1.2.0 their area decided what a usual nucleus is, and their brightness how much the detection explains."""
    crop = Recorded("muscle-band")
    before, _, record = detect_sized_nuclei(crop.image, crop, protocol=PROTOCOL_1_2)
    assert count(before) == 19 and record["looks"][2]["typical_diameter_px"] > 500 and "outsized" not in record["looks"][2]
    labels, _, record = detect_sized_nuclei(crop.image, crop)
    assert count(labels) == 52 and record["kept"] == 1 and np.array_equal(labels, crop.on(None))
    coarse = record["looks"][2]
    assert (coarse["nuclei"], coarse["outsized"]) == (19, 2) and coarse["typical_diameter_px"] < 40
    line = field_line({**record, "diameter_source": "image"})
    assert "19 objects, 2 of them too wide for nuclei, typical diameter" in line


def test_wide_nuclei_among_specks_stay_nuclei_of_the_copy_that_shows_them_whole():
    """The other way round: large nuclei, and more specks than nuclei. On the copy on which the nuclei are 40 px wide the detector
    finds nothing eight times smaller; where a finer one shows the specks too, that copy does not explain the image."""
    crop = Recorded("chromocentres-48h")
    whole = crop.on(177)
    assert nuclear_detection._without_outsized(whole)[1] == 0
    for name in ("wide-nucleus", "wide-nuclei", "touching-wide-nuclei", "very-wide-nucleus", "organoid"):
        crop = Recorded(name)
        kept = [detect_sized_nuclei(crop.image, crop, protocol=protocol)[0] for protocol in (PROTOCOL_1_2, PROTOCOL)]
        assert np.array_equal(*kept)
    # Two objects do not say which of them is the nucleus.
    pair = np.zeros((400, 400), np.uint32)
    pair[50:350, 50:350], pair[5:15, 5:15] = 1, 2
    assert nuclear_detection._without_outsized(pair)[1] == 0


def test_nuclei_too_small_on_a_copy_made_for_something_wide_are_looked_at_on_the_finest():
    """The estimates are those of a band, and the coarse copy shows the small nuclei all the same, a few pixels wide."""
    image, drawn = (enlarged(array, 4) for array in field())
    typical, sides = typical_diameter(drawn), []
    some = np.where(drawn % 2, drawn, 0).astype(np.uint32)

    def detector(side, number):
        sides.append(side)
        return (drawn if side is None else some if number == 0 else np.zeros_like(drawn)), {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(nuclear_detection, "estimate_nuclear_size", lambda image: {
            "component_diameter_px": 4 * typical, "separated_diameter_px": None, "diameters_px": [4 * typical]})
        patch.setattr(nuclear_detection, "EXPLAINED_WELL", 0.2)  # what the detector missed is not what asks for the finest copy
        for protocol, found in ((PROTOCOL_1_2, some), (PROTOCOL, drawn)):
            sides.clear()
            labels, _, record = detect_sized_nuclei(image, detector, protocol=protocol)
            assert (sides[-1] is None) == (protocol == PROTOCOL) and count(labels) == count(found)
    assert [look["reason"] for look in record["looks"]] == ["components", "coarser", "finest"]


def halves(labels):
    """Every nucleus cut in two along the row of its middle."""
    rows = np.arange(labels.shape[0])[:, None]
    middle = np.array([0.0, *(float(np.mean(np.nonzero(labels == n)[0])) if (labels == n).any() else 0.0
                              for n in range(1, int(labels.max()) + 1))])
    return np.where(labels > 0, 2 * labels - (rows < middle[labels]), 0).astype(np.uint32)


def test_of_detections_that_explain_equally_much_the_one_with_whole_nuclei_in_the_right_size_is_kept(monkeypatch):
    image, drawn = (enlarged(array, 3) for array in field())
    typical = typical_diameter(drawn)

    def kept(sizes, *answers):
        monkeypatch.setattr("cytellect_analysis.nuclear_detection._separated_diameter", lambda image: sizes[0])
        monkeypatch.setattr("cytellect_analysis.nuclear_detection.estimate_nuclear_diameter",
                            lambda image, protocol: {"diameter_px": sizes[1]})
        # Nuclei much smaller than they were looked for ask for one more detection, which finds nothing here.
        _, _, record = detect_sized_nuclei(image, Detector(*answers, np.zeros_like(drawn)))
        return record["kept"], record["kept_because"], [look["explained_share"] for look in record["looks"]]
    # The same nuclei twice: that of the copy on which they are nearest to the size that the detector finds best.
    assert kept([typical, 2.4 * typical], drawn, drawn.copy())[0] == 0
    assert kept([typical / 2.4, typical], drawn, drawn.copy())[0] == 1
    # Halves of nuclei explain as much as nuclei, and here lie nearer to that size; but there are twice as many.
    number, because, shares = kept([typical, 2.4 * typical], halves(drawn), drawn)
    assert number == 1 and shares[0] >= shares[1] and because == "explains_as_much"
    # A detection that misses every fifth nucleus does not explain as much, though its copy has the better size.
    number, because, shares = kept([typical, 2.4 * typical], np.where(drawn % 5, drawn, 0).astype(np.uint32), drawn)
    assert number == 1 and shares[0] < shares[1] and because == "explains_most"


def test_a_field_without_nuclei_has_none():
    """A coarse copy shows the noise as one object, and that object explains nothing."""
    empty = without_nuclei()
    nothing, everything = np.zeros(empty.shape, np.uint32), np.ones(empty.shape, np.uint32)
    for answers in ((everything, nothing, everything), (nothing, everything, everything), (nothing, nothing, nothing)):
        for protocol, seen in ((PROTOCOL_1_2, answers), *((PROTOCOL, (*answers, last)) for last in (nothing, everything))):
            labels, _, record = detect_sized_nuclei(empty, Detector(*seen), protocol=protocol)
            assert count(labels) == 0 and record["diameter_px"] is None and record["kept_because"] == "nothing_explained"
    # A given diameter does not make a nucleus of the field either.
    for given in (34, 120, 300):
        for answers in ((everything, everything), (nothing, everything), (nothing, nothing)):
            labels, _, record = detect_sized_nuclei(empty, Detector(*answers), diameter_px=given)
            assert count(labels) == 0 and record["diameter_px"] is None and record["diameter_source"] == "given"


def test_no_copy_is_asked_for_on_which_there_is_nothing_to_see():
    """Strips of a public field, 3 to 40 px high: with a lower side of 1 px the detector fails, and the field with it."""
    image, _ = field()
    for height in (3, 16, 40):
        strip = np.ascontiguousarray(image[100:100 + height])
        detector = Detector(*[np.zeros(strip.shape, np.uint32)] * MAXIMUM_LOOKS)
        detect_sized_nuclei(strip, detector)
        detect_sized_nuclei(strip, given := Detector(*[np.zeros(strip.shape, np.uint32)] * MAXIMUM_LOOKS), diameter_px=600)
        for side in [*detector.sides, *given.sides]:
            assert min(nuclear_detection_shape(strip.shape, detection_max_side=side)) >= min(height, 16)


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
    # An object as large as the field explains nothing, and is no nucleus however near it comes to the given size.
    labels, _, record = detect_sized_nuclei(image, Detector(drawn, np.ones_like(drawn)), diameter_px=8 * typical)
    assert labels is drawn and record["kept"] == 0 and record["kept_because"] == "nearest_to_the_given"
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
        (destination / "nuclear.tif").write_bytes(b"the copy it works on")
        return detected_labels(), {}
    monkeypatch.setattr(regions, "detect_nuclei", detector)
    report = execute(store, settings, config)
    assert not report["field_failures"]
    provenance = read_json(store.safe_path("results", "r1", "provenance.json"))
    scale = provenance["fields"]["f1"]["detector"]["detection_scale"]
    assert scale["protocol"] == PROTOCOL and len(scale["looks"]) == len(folders)
    assert scale["diameter_source"] == ("image" if diameter is None else "given")
    # Each detection works in a folder of its own in the field's folder "engine". Once the outlines are saved, none of it stays.
    assert {folder.parent.name for folder in folders} == {"engine"}
    assert scale["kept"] in range(len(folders)) and not folders[0].parent.exists()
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


def field_line(scale):
    """What the Methods text says about one field."""
    return _sized_field("f1", scale)


def test_methods_say_for_every_field_which_estimate_was_used_how_often_was_detected_and_why_one_was_kept():
    crop = Recorded("chromocentres-24h")
    _, _, record = detect_sized_nuclei(crop.image, crop)
    first, second, third = record["looks"]
    line = field_line(record)
    assert line.startswith(f"Field f1 detection scale {PROTOCOL}: nucleus diameter used {third['typical_diameter_px']:.1f} px "
                           "(typical size of the nuclei found). ")
    assert (f"Estimates: connected foreground {record['component_diameter_px']:.1f} px, "
            f"separated parts {record['separated_diameter_px']:.1f} px. ") in line
    assert (f"Detection 1 for {record['separated_diameter_px']:.1f} px, copy with a long side of 512 px: 86 objects, "
            f"typical diameter {first['typical_diameter_px']:.1f} px, explaining {first['explained_share']:.2f}. ") in line
    assert f"Detection 2 for {record['component_diameter_px']:.1f} px, " in line and f"{second['nuclei']} objects" in line
    assert "Detection 3 on a three times coarser copy, " in line
    assert line.endswith("Detection 3 was kept: it explains about as much as the best one, with fewer or better resolved nuclei.")
    # One detection, the detection that explains most, and no nuclei at all.
    image, drawn = field()
    _, _, record = detect_sized_nuclei(image, Detector(drawn))
    line = field_line(record)
    assert f"nucleus diameter used {record['diameter_px']:.1f} px (estimated from the connected foreground). " in line
    assert line.endswith("Detection 1 was kept: the only detection.") and "Detection 2" not in line
    crop = Recorded("wide-nucleus")
    line = field_line(detect_sized_nuclei(crop.image, crop)[2])
    assert line.endswith("Detection 2 was kept: it explains most.")
    empty = without_nuclei()
    nothing, everything = np.zeros(empty.shape, np.uint32), np.ones(empty.shape, np.uint32)
    line = field_line(detect_sized_nuclei(empty, Detector(everything, nothing, everything, nothing))[2])
    assert line.startswith(f"Field f1 detection scale {PROTOCOL}: no nuclei found. ") and line.endswith(
        "What was found explains no more than an uneven background and was discarded.")
    assert field_line(detect_sized_nuclei(empty, Detector(*[nothing] * 4))[2]).endswith("No nuclei is the result.")
    # The earlier ways: one estimate, one detection.
    record = {**estimate_nuclear_diameter(image), "detection_max_side_px": 300}
    assert field_line(record) == (f"Field f1 detection scale nuclear-size/1.1.0: nucleus diameter used "
                                  f"{record['diameter_px']:.1f} px (estimated from the connected foreground); "
                                  "long side of the detection copy at most 300 px.")
    record = {**estimate_nuclear_diameter(np.full((64, 64), 7, np.uint16)), "detection_max_side_px": None}
    assert field_line(record) == ("Field f1 detection scale nuclear-size/1.1.0: no nucleus diameter could be estimated "
                                  "(uniform_image); detection on the image as it is.")


def test_the_methods_text_gives_the_numbers_that_the_search_uses():
    text = _sized_methods(PROTOCOL)
    for words in (f"<={nuclear_detection.GRID_SIDE} px grid", f"factor of no more than {nuclear_detection.AGREEMENT}",
                  f"diameter is about {TARGET_DIAMETER_PX} px", f"beyond {nuclear_detection.GLARE} times that of the usual nucleus",
                  f"explained less than {nuclear_detection.EXPLAINED_WELL}",
                  f"narrower than {nuclear_detection.SMALLER_THAN_EXPECTED} of the diameter looked for",
                  f"at least {nuclear_detection.EXPLAINED_EQUALLY} as much as the best",
                  f"no more than {nuclear_detection.SAME_NUMBER} times the fewest nuclei"):
        assert words in text, words
    assert (nuclear_detection.SURROUNDINGS, nuclear_detection.WIDE, nuclear_detection.COARSER, MAXIMUM_LOOKS) == (0.1, 0.25, 3, 3)
    assert ("a tenth of the long side" in text and "wider than a quarter of the field's long side" in text
            and "one three times coarser, three detections at most" in text)
    assert nuclear_detection.EXPLAINED_MOSTLY == 0.5 and "less than half on their own terms" in text
    assert "more than 8 times wider than the median" in text and nuclear_detection.OUTSIZED == 8
    assert "too wide" not in _sized_methods(PROTOCOL_1_2) and "times wider" not in _sized_methods(PROTOCOL_1_2)


def test_the_methods_text_of_an_enlarged_copy_and_of_a_large_field():
    """What 1.3.0 adds is said for it alone, with its numbers."""
    earlier, text = _sized_methods(PROTOCOL_1_2), _sized_methods(PROTOCOL)
    assert "small images are not enlarged" in earlier and "enlarged copy" not in earlier and "windows" not in earlier
    assert "small images are not enlarged" not in text and "three detections at most, besides that of an enlarged copy" in text
    assert (f"narrower than {SMALL_DIAMETER_PX} px in the finest copy" in text and f"about {ENLARGED_DIAMETER_PX} px wide" in text
            and f"enlarged {LARGEST_ENLARGEMENT} times at most" in text and f"in up to 3 windows of {WINDOW_PX} px" in text)
    image, drawn = small_field()
    line = field_line(detect_sized_nuclei(image, Detector(np.where(drawn % 3 == 0, drawn, 0), drawn))[2])
    assert "Detection 2 for" in line and line.endswith("Detection 2 was kept: it explains most.")
    plane, outlines = large_field()

    def detect(part, side, number):
        window = next((window for window in windows_with_structure(plane) if np.array_equal(part, plane[window])), ...)
        return outlines[window], {}
    record = detect_sized_field(plane, detect)[2]
    line = field_line(record)
    assert line.startswith(f"Field f1 detection scale {PROTOCOL}: nucleus diameter {record['diameter_px']:.1f} px, looked for in 2 windows (")
    assert line.endswith(f"px: {count(outlines)} nuclei.") and "the whole field was detected once" in line
    line = field_line(detect_sized_field(plane, detect, diameter_px=80.0)[2])
    assert "(given)" in line and "Detection 1 for 80.0 px" in line and line.endswith("Detection 1 was kept: the only detection.")
    line = field_line(detect_sized_field(plane, lambda part, side, number: (np.zeros(part.shape, np.uint32), {}))[2])
    assert "no nuclei found in them, looked for in 2 windows (" in line and line.endswith("px: 0 nuclei.")


def test_a_later_detection_that_fails_fails_the_field_with_its_reason(tmp_path, monkeypatch):
    """Half a search is no result: the field is not measured on what the first detection found."""
    store, settings, config = nuclear_fields(tmp_path)
    config["recipe"] = recipe().model_dump(mode="json")
    calls = []

    def detector(image, *args, **kwargs):
        calls.append(kwargs["detection_max_side"])
        if len(calls) > 1:
            raise EngineUnavailable("fiji_timeout")
        return np.zeros(image.shape, np.uint32), {}
    monkeypatch.setattr(regions, "detect_nuclei", detector)
    monkeypatch.setattr("cytellect_analysis.nuclear_detection.estimate_nuclear_size", lambda image: {
        "component_diameter_px": 900.0, "separated_diameter_px": 5.0, "diameters_px": [5.0, 900.0]})
    monkeypatch.setattr("cytellect_analysis.nuclear_detection.MINIMUM_DETECTION_SIDE", 4)
    monkeypatch.setattr("cytellect_analysis.nuclear_detection.MINIMUM_SHORT_SIDE", 4)
    report = execute(store, settings, config)
    assert len(calls) == 2 and report["field_failures"] == [{"field_id": "f1", "reason": "fiji_timeout"}]
    assert "f1" not in report["field_tables"]


def test_a_field_without_nuclei_is_measured_as_none(tmp_path, monkeypatch):
    store, settings, config = nuclear_fields(tmp_path)
    config["recipe"] = recipe().model_dump(mode="json")
    monkeypatch.setattr(regions, "detect_nuclei", lambda image, *a, **k: (np.zeros(image.shape, np.uint32), {}))
    report = execute(store, settings, config)
    assert report["field_failures"] == [] and report["field_tables"]["f1"]["rows"] == []
    provenance = read_json(store.safe_path("results", "r1", "provenance.json"))
    assert f"Field f1 detection scale {PROTOCOL}: no nuclei found" in region_methods(config, report, provenance)


EARLIER = {"version": "1.7.0", "detection_scale": "nuclear-size/1.1.0"}
SECOND = {"version": "1.9.0", "detection_scale": PROTOCOL_1_2}
GIVEN = {"version": "1.9.0", "detection_scale": PROTOCOL, "nucleus_diameter_px": 7.0}


def two_fields(tmp_path, monkeypatch, *recipes):
    """Two saved fields with one nucleus each: a bright square, where the stand-in for the detector finds one."""
    pixels = np.full((12, 12), 10, np.uint16)
    pixels[4:6, 4:6] = 200
    return setup_cohort(tmp_path, nuclear=True, monkeypatch=monkeypatch, recipes=recipes, pixels=pixels)


def region_set(client, app, settings, wid, body):
    """A comparison set made of the saved fields, its report, record and Methods text."""
    queued = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert queued.status_code == 202, queued.text
    report = finish_analysis(app, settings)
    saved = app.state.store.one(regions.revisions, id=queued.json()["revision_id"])
    provenance = read_json(app.state.store.safe_path(saved["result_dir"], "provenance.json"))
    return saved, report, provenance, region_methods(saved["config"], report, provenance)


@pytest.mark.parametrize("recipes", [(EARLIER, GIVEN), (GIVEN, EARLIER), (SECOND, GIVEN), (GIVEN, SECOND)])
def test_a_set_of_nuclei_that_were_sized_in_different_ways_says_so_for_every_field(tmp_path, monkeypatch, recipes):
    """An analysis keeps one way (test_workspace_runs.py), so such a set arises only by requests that name another. It is
    compared all the same, a field whose diameter was given included, and nothing is hidden (requirement A18)."""
    client, app, settings, wid, body, _ = two_fields(tmp_path, monkeypatch, *recipes)
    saved, report, provenance, methods = region_set(client, app, settings, wid, body)
    assert report["field_failures"] == [] and report["recipe"].get("nucleus_diameter_px") is None
    ways = {source["field_id"]: recipe["detection_scale"] for source, recipe in zip(body["sources"], recipes, strict=True)}
    assert saved["config"]["nuclear_scales"] == provenance["nuclear_scales"] == ways
    # The recipe of the set does not depend on the names of the fields, which are drawn by chance.
    assert (report["recipe"]["version"], report["recipe"]["detection_scale"]) == ("1.9.0", PROTOCOL)
    earlier, version = next((recipe["detection_scale"], recipe["version"]) for recipe in recipes if recipe is not GIVEN)
    assert f"Detection scale: {earlier}." in methods and f"Detection scale: {PROTOCOL}." in methods
    old, new = (next(fid for fid, way in ways.items() if way == wanted) for wanted in (earlier, PROTOCOL))
    assert f"Nuclear recipe {' and '.join(sorted({version, '1.9.0'}))}; defining channel ch1." in methods
    assert (f"The nuclei of this set were sized in different ways: {earlier} (nuclear recipe {version}): "
            f"field {old}; {PROTOCOL} (nuclear recipe 1.9.0): field {new}.") in methods
    assert f"Field {old} detection scale {earlier}: " in methods
    assert f"Field {new} detection scale {PROTOCOL}: nucleus diameter used 7.0 px (given). Given diameter: 7.0 px." in methods
    # Measured again, by either way to ask for it, every field keeps its nuclei, and the set its record.
    request = {"field_ids": sorted(ways), "recipe": saved["config"]["recipe"], "backgrounds": {},
               "measurement": saved["config"]["measurement"], "reuse_revision": saved["id"]}
    again = client.post(f"/v1/workspaces/{wid}/region-analyses", json=request, headers=HEADERS)
    assert again.status_code == 202, again.text
    repeated = finish_analysis(app, settings)
    assert repeated["field_failures"] == [] and set(repeated["field_tables"]) == set(ways)
    assert app.state.store.one(regions.revisions, id=again.json()["revision_id"])["config"]["nuclear_scales"] == ways
    # A set that is made of this one, too: whatever the recipe of the source says, each field keeps its own way.
    made = {**body, "sources": [{**source, "revision_id": saved["id"]} for source in body["sources"]],
            "expected_active_revision_id": app.state.store.one(workspaces, id=wid)["active_revision"]}
    later, report, _, _ = region_set(client, app, settings, wid, made)
    assert report["field_failures"] == [] and set(report["field_tables"]) == set(ways)
    assert later["config"]["nuclear_scales"] == ways


def test_a_set_of_one_way_names_it_once_and_keeps_its_record(tmp_path, monkeypatch):
    client, app, settings, wid, body, _ = two_fields(tmp_path, monkeypatch, GIVEN, GIVEN)
    saved, _, provenance, methods = region_set(client, app, settings, wid, body)
    assert "nuclear_scales" not in saved["config"] and "nuclear_scales" not in provenance
    assert "sized in different ways" not in methods and "Nuclear recipe 1.9.0; defining channel ch1." in methods


def test_nuclei_of_other_detector_settings_are_still_refused(tmp_path, monkeypatch):
    other = {**EARLIER, "detector": {**NuclearDetectorSpec().model_dump(mode="json"), "probability": 0.7}}
    client, _, _, wid, body, _ = two_fields(tmp_path, monkeypatch, EARLIER, other)
    refused = client.post(f"/v1/workspaces/{wid}/region-cohorts", json=body, headers=HEADERS)
    assert (refused.status_code, refused.json()["detail"]) == (409, "cohort_recipe_mismatch")


# --- the real detector ---

@pytest.fixture(scope="module")
def running_engine(tmp_path_factory):
    """One JVM and one compiled bridge for all of them, as the worker keeps them."""
    from cytellect_analysis.engine import close_bridge_session, configure_bridge_cache, enable_bridge_session

    folder = tmp_path_factory.mktemp("engine")
    configure_bridge_cache(folder / "cache")
    enable_bridge_session(folder)
    yield folder
    close_bridge_session()
    configure_bridge_cache(None)


@pytest.fixture
def fiji(tmp_path, running_engine):
    executable = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not executable:
        pytest.skip("Real Fiji runtime not configured; this check has NOT passed")
    from cytellect_analysis.engine import detect_nuclei

    def find(image, name="field", **given):
        return detect_sized_nuclei(image, lambda side, number: detect_nuclei(
            image, NuclearDetectorSpec(), tmp_path / f"{name}-{number}", executable, scratch_root=running_engine,
            detection_max_side=side, in_tiles=needs_tiles(image.shape, side)), **given)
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


@pytest.mark.fiji
@pytest.mark.parametrize("name,seen", [("jpeg-blocks", 41), ("counted-photons", 2470)])
def test_the_detector_outlines_the_noise_of_an_empty_field_and_none_of_it_is_kept(fiji, name, seen):
    labels, _, record = fiji(Recorded(name).image, name)
    assert max(look["nuclei"] for look in record["looks"]) == pytest.approx(seen, rel=0.05)
    assert not labels.any() and record["kept_because"] == "nothing_explained"


@pytest.mark.fiji
@pytest.mark.parametrize("name", ["chromocentres-48h", "chromocentres-24h", "organoid", "wide-nucleus", "wide-nuclei",
                                  "touching-wide-nuclei", "very-wide-nucleus", "one-small-nucleus", "embryo",
                                  "noisy-plane-12", "noisy-plane-10", "empty-plane-6", "empty-plane-3",
                                  "glow-without-nuclei", "muscle-band"])
def test_real_detections_of_the_small_crops_end_as_the_recorded_ones(fiji, name):
    """What the fast tests take from fixtures/public/nuclear-size/detections.npz is what the detector finds today. The recording
    has the copies that 1.2.0 asks for. 1.3.0 gives the same nuclei, and where it takes an enlarged copy as many of the drawn ones."""
    crop = Recorded(name)
    expected, _, recorded = detect_sized_nuclei(crop.image, crop, protocol=PROTOCOL_1_2)
    labels, _, record = fiji(crop.image, name, protocol=PROTOCOL_1_2)
    assert [look["detection_long_side_px"] for look in record["looks"]] == [look["detection_long_side_px"] for look in recorded["looks"]]
    assert record["kept"] == recorded["kept"] and count(labels) == pytest.approx(count(expected), rel=0.05)
    assert matched(expected, labels) >= 0.95 * count(expected)
    present, _, record = fiji(crop.image, f"{name}-1.3.0")
    if record["looks"][record["kept"]]["reason"] == "enlarged":
        assert name in ("embryo", "one-small-nucleus")
        assert matched(crop.drawn, present) >= 0.95 * matched(crop.drawn, labels)
    elif name == "muscle-band":  # where 1.2.0 fails
        assert count(labels) == 19 and count(present) == pytest.approx(52, abs=3)
    else:
        assert count(present) == count(labels) and matched(labels, present) >= 0.95 * count(labels)
