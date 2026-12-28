"""How the brightness of the compared images is decided (brightness.py). 合成の最小の数値：画像はなく、背景と設定の値だけを書く。"""
import numpy as np
import pytest
from cytellect_analysis.brightness import (
    BrightnessDecision,
    BrightnessImage,
    ImageSettings,
    brightness,
    decide_brightness,
    settings_of,
)
from pydantic import ValidationError

IMAGES = [(f"{group}{run}", run) for run in ("1", "2", "3") for group in "AB"]


def images(places=IMAGES, background=100.0, **settings):
    """The images with settings that are one value for all, or a function of the image's id and run."""
    def of(value, place):
        return value(*place) if callable(value) else value
    return [BrightnessImage(field_id=place[0], unit=place[1], background=of(background, place),
                            settings=ImageSettings(**{name: of(value, place) for name, value in settings.items()})) for place in places]


def left(decision):
    return {setting.item: [(value.value, value.field_ids) for value in setting.values] for setting in decision.settings_left}


def factors(decision):
    return {fid: one.factor for fid, one in decision.images.items()}


def test_every_value_is_taken_above_the_background_of_its_image():
    found = decide_brightness(images(background=lambda fid, run: 100.0 + 10 * int(run)))
    assert found.basis == "above_background" and found.comparable and not found.exposures and found.stacks is None
    assert {fid: brightness(500.0, one) for fid, one in found.images.items()} == {"A1": 390, "B1": 390, "A2": 380, "B2": 380, "A3": 370, "B3": 370}
    # A sum over the pixels of a region loses the background of each of them.
    assert brightness(50_000.0, found.images["A1"], pixels=200) == 50_000 - 200 * 110


def test_without_a_background_in_one_image_all_values_stay_as_recorded():
    found = decide_brightness(images(background=lambda fid, run: None if run == "3" else 100.0))
    assert found.basis == "as_recorded" and found.without_background == ["A3", "B3"]
    assert {brightness(500.0, one) for one in found.images.values()} == {500.0}


def test_a_missing_background_is_that_of_the_images_beside_it_that_were_taken_alike():
    places = [("a", "1"), ("b", "1"), ("c", "1"), ("d", "1")]
    found = decide_brightness(images(places, background=lambda fid, _: {"a": 100.0, "b": 104.0, "c": 110.0, "d": None}[fid]))
    assert found.images["d"].background == 104 and [fid for fid, one in found.images.items() if one.background_from == "unit"] == ["d"]
    # A camera writes its exposure with a rest, and a scanning microscope the time of the whole image.
    for exposure, scanned in (((999.992, 1000.0), None), ((1000.0, 3000.0), True)):
        found = decide_brightness(images(places[:2], background=lambda fid, _: 100.0 if fid == "a" else None, scanned=scanned,
                                         exposure_ms=lambda fid, _, values=exposure: values[fid == "b"]))
        assert found.images["b"].background_from == "unit"
    # An image with another gain, or of another experiment, says nothing of it.
    other = decide_brightness(images(places, background=lambda fid, _: None if fid == "d" else 100.0, gain=lambda fid, _: 2.0 if fid == "d" else 1.0))
    assert other.basis == "as_recorded" and other.without_background == ["d"]
    assert decide_brightness(images([*places[:3], ("d", "2")], background=lambda fid, _: None if fid == "d" else 100.0)).without_background == ["d"]


def test_only_what_lies_above_the_background_is_divided_by_the_exposure():
    """The camera adds an offset to the light: values of the same sample at 100 and at 250 ms become equal."""
    offset, light = 100.0, 3.0  # per ms
    found = decide_brightness(images(scanned=False, background=lambda fid, run: offset + (.2 * 250 if run == "2" else .2 * 100),
                                     exposure_ms=lambda fid, run: 250.0 if run == "2" else 100.0))
    values = {fid: brightness(offset + (light + .2) * (250 if fid.endswith("2") else 100), one) for fid, one in found.images.items()}
    assert found.exposure_ms == 100 and found.comparable and values == pytest.approx(dict.fromkeys(values, 300.0))
    assert [(own.exposure_ms, own.field_ids) for own in found.exposures] == [(100, ["A1", "A3", "B1", "B3"]), (250, ["A2", "B2"])]
    # Never without a background: the offset would be divided, too. The exposure is then a setting that differs.
    raw = decide_brightness(images(scanned=False, background=None, exposure_ms=lambda fid, run: 250.0 if run == "2" else 100.0))
    assert raw.exposure_ms is None and set(factors(raw).values()) == {1.0} and not raw.comparable
    assert left(raw) == {"exposure_ms": [(100.0, ["A1", "A3", "B1", "B3"]), (250.0, ["A2", "B2"])]} and len(raw.exposures) == 2


def test_the_usual_exposure_is_that_of_most_images_and_cameras_write_it_with_a_rest():
    found = decide_brightness(images(scanned=False, exposure_ms=lambda fid, run: {"1": 999.992, "2": 1000.0, "3": 500.0}[run]))
    assert found.exposure_ms == 999.992 and [found.images[fid].factor for fid in ("A1", "A2", "A3")] == [1, 1, pytest.approx(999.992 / 500)]
    # Of as many images each, the shorter one.
    assert decide_brightness(images(IMAGES[:4], scanned=False, exposure_ms=lambda fid, run: {"1": 300.0, "2": 100.0}[run])).exposure_ms == 100


def test_an_exposure_that_is_not_recorded_is_that_of_the_run_or_nothing_is_divided():
    found = decide_brightness(images(scanned=False, exposure_ms=lambda fid, run: None if fid == "A2" else 200.0 if run == "2" else 100.0))
    assert found.images["A2"].factor == .5
    unknown = decide_brightness(images(scanned=False, exposure_ms=lambda fid, run: {"1": 100.0, "2": 200.0, "3": None}[run]))
    assert unknown.exposure_ms is None and "exposure_ms" in left(unknown)


def test_the_time_of_a_scanned_image_is_no_exposure():
    """A laser scanning microscope writes the time of the whole image: 1 s, or 3 s where it scans the colours one after the
    other. The light of a pixel is the same (public files of Zenodo 7950222; docs/methods.md)."""
    found = decide_brightness(images(exposure_ms=lambda fid, run: 3000.0 if fid.startswith("B") else 1000.0, scanned=True))
    assert found.exposure_ms is None and set(factors(found).values()) == {1.0} and found.comparable and not found.exposures
    mixed = decide_brightness(images(exposure_ms=100.0, scanned=lambda fid, run: run == "2"))
    assert left(mixed) == {"scanned": [(False, ["A1", "A3", "B1", "B3"]), (True, ["A2", "B2"])]}


@pytest.mark.parametrize("sign", [{}, {"pinhole_um": 30.0}, {"detector": "GaAsP PMT"}, {"detector": "ORCA-Flash4.0"}])
def test_an_exposure_is_divided_by_only_where_the_file_says_that_it_was_no_scanner(sign):
    """Records from before 2026-12-25 never say it: of a scanned Nikon image they hold the time of the whole image, 3 s for one group
    and 1 s for the others, whose light is the same."""
    times = {"exposure_ms": lambda fid, run: 3000.0 if fid == "B1" else 1000.0}
    for scanned in (None, lambda fid, run: None if fid == "A2" else False):  # also when one of the images does not say it
        found = decide_brightness(images(**times, **sign, scanned=scanned))
        assert set(factors(found).values()) == {1} and found.exposure_ms is None and "exposure_ms" in left(found) and not found.comparable
    assert factors(decide_brightness(images(**times, **sign, scanned=False)))["B1"] == pytest.approx(1 / 3)


def test_a_crowded_image_takes_the_background_of_the_open_ones_beside_it():
    """A treatment that thins the cells would else be a difference of the background: in a layer without gaps the darkest places hold
    light of the cells."""
    level = {"A1": 400.0, "B1": 100.0, "A2": 90.0, "B2": 110.0, "A3": 300.0, "B3": 320.0}
    free = {"A1": .35, "B1": .7, "A2": .1, "B2": .6, "A3": .1, "B3": .02}
    known = [one.model_copy(update={"free": free[one.field_id]}) for one in images(background=lambda fid, run: level[fid])]
    found = decide_brightness(known)
    assert {fid: (one.background, one.background_from) for fid, one in found.images.items()} == {
        "A1": (100, "unit"), "B1": (100, "image"), "A2": (90, "image"), "B2": (110, "image"),  # light of cells makes no level lower
        "A3": (300, "image"), "B3": (320, "image")}
    assert found.crowded == ["A3", "B3"]  # nothing beside them shows more: said, and subtracted all the same
    assert decide_brightness([one.model_copy(update={"free": .4}) for one in known]).images["A1"].background == 400
    # One that was taken in another way says nothing of it.
    other = [one.model_copy(update={"settings": one.settings.model_copy(update={"gain": 2.0 if one.field_id == "B1" else 1.0})}) for one in known]
    assert decide_brightness(other).images["A1"].background == 400 and decide_brightness(other).crowded == ["A1", "A3", "B3"]


def changed_by_crowding(higher, crowded=5, others=5, signal=100.0, spread=5.0, light=0.0, studies=200):
    """By how much a crowded group comes out brighter than an open one with the same signal, on average, in parts of the signal.
    ``higher``: how much brighter the background of the open images really is. ``light``: of cells, in the levels of the crowded ones."""
    rng, changes = np.random.default_rng(0), []
    for _ in range(studies):
        places = [(f"{group}{number}", "1") for group, count in (("A", crowded), ("B", others)) for number in range(count)]
        real = {fid: 100 + rng.normal(0, spread) + (higher if fid[0] == "B" else 0) for fid, _ in places}
        found = decide_brightness([one.model_copy(update={"free": .2 if one.field_id[0] == "A" else .8}) for one in images(
            places, background=lambda fid, run, real=real: real[fid] + (light if fid[0] == "A" else 0))])
        own = {group: np.mean([brightness(real[fid] + signal, found.images[fid]) for fid, _ in places if fid[0] == group]) for group in "AB"}
        changes.append((own["A"] - own["B"]) / signal)
    return np.mean(changes)


def test_a_background_that_is_really_higher_in_the_open_images_is_not_taken_from_the_crowded_ones():
    for others in (5, 2, 1):
        assert abs(changed_by_crowding(40, others=others)) < .02 and abs(changed_by_crowding(0, light=30, others=others)) < .02
    assert abs(changed_by_crowding(0)) < .01


def test_what_a_crowded_image_takes_makes_no_group_brighter():
    """The lower of the two was taken first: with backgrounds that differ from image to image a crowded group came out 8 % brighter,
    and 33 of 100 studies without a difference found one."""
    rng = np.random.default_rng(0)
    changes = []
    for _ in range(300):
        places = [(f"{group}{run}{number}", str(run)) for group in "AB" for run in range(4) for number in range(5)]
        level = {fid: 100 + rng.normal(0, 10) for fid, _ in places}
        found = decide_brightness([one.model_copy(update={"free": .2 if one.field_id[0] == "A" else .8}) for one in images(places, background=lambda fid, run, level=level: level[fid])])
        crowded, open_ = (np.mean([brightness(level[fid] + 50, found.images[fid]) for fid, _ in places if fid[0] == group]) for group in "AB")
        changes.append(crowded - open_)
    assert abs(np.mean(changes)) < .6  # of 50; it was 4


def test_a_picture_for_looking_at_is_named_and_never_divided():
    found = decide_brightness(images(exposure_ms=lambda fid, run: 200.0 if run == "2" else 100.0, exported=True))
    assert found.exported == ["A1", "A2", "A3", "B1", "B2", "B3"] and found.exposure_ms is None and list(left(found)) == ["exposure_ms"]


def test_a_stack_is_the_sum_of_its_planes_times_their_distance():
    """The same light in 20 planes of 0.5 µm and in 10 of 1 µm, each above its background; without one, the mean of the planes."""
    def planes(fid, run):
        return 20 if run == "2" else 10
    settings = {"planes": planes, "step_um": lambda fid, run: .5 if run == "2" else 1.0}
    found = decide_brightness(images(background=lambda *place: 100.0 * planes(*place), **settings))
    values = {fid: brightness((100 + 7.0) * planes(fid, fid[1]), one) for fid, one in found.images.items()}
    assert found.comparable and values == pytest.approx(dict.fromkeys(values, 70.0))
    assert found.stacks.model_dump() == {"planes": [10, 20], "step_um": [.5, 1.0], "per_um": True}
    raw = decide_brightness(images(background=None, **settings))
    assert raw.stacks.per_um is False and brightness(1070.0, raw.images["A1"]) == pytest.approx(107) and "planes" in left(raw)
    # A stack that shows much less of the depth lacks a part of the light, and one plane is no stack.
    assert list(left(decide_brightness(images(planes=lambda fid, run: 5 if run == "2" else 10, step_um=1.0)))) == ["depth_um"]
    assert list(left(decide_brightness(images(planes=lambda fid, run: 1 if run == "2" else 10, step_um=1.0)))) == ["stack"]


@pytest.mark.parametrize(("item", "usual", "other"), [
    ("gain", 1.0, 2.0), ("binning", "1x1", "2x2"), ("detector", "Orca", "Flash"), ("light_power", 5.0, 10.0), ("pinhole_um", 20.4, 58.8),
    ("objective_na", .75, 1.4), ("objective_magnification", 20.0, 40.0), ("storage", "uint8", "uint16"), ("exported", False, True)])
def test_a_setting_that_nothing_makes_up_for_is_left(item, usual, other):
    found = decide_brightness(images(**{item: lambda fid, run: other if fid == "B2" else usual}))
    assert {name: dict(values) for name, values in left(found).items()} == {item: {usual: ["A1", "A2", "A3", "B1", "B3"], other: ["B2"]}}
    assert set(factors(found).values()) == {1.0} and not found.comparable
    # What a file does not record is not known to differ.
    if item != "exported":
        assert decide_brightness(images(**{item: lambda fid, run: None if fid == "B2" else usual})).comparable


def test_settings_come_from_the_saved_record_and_from_how_the_image_was_read():
    info = {"acquisition": {"version": "acquisition-record/1.0.0", "objective_na": 1.4, "objective_magnification": 40.0,
                            "channels": {"c1": {"exposure_ms": 5.0, "gain": 0.0, "binning": "1x1", "detector": "ORCA-Fusion"}}},
            "reading": {"heights": {"count": 20, "mode": "projection", "first": 2, "last": 16, "step_um": .5}, "exported": None}}
    assert settings_of(info, "c1", "uint16") == ImageSettings(exposure_ms=5.0, gain=0.0, binning="1x1", detector="ORCA-Fusion", objective_na=1.4,
                                                              objective_magnification=40.0, storage="uint16", planes=15, step_um=.5)
    assert settings_of({}, "c1") == ImageSettings()
    assert settings_of({"reading": {"format": "CZI", "exported": "three", "heights": {"count": 9, "mode": "plane", "first": 4, "last": 4, "step_um": 1.0}}},
                       "c1") == ImageSettings()
    # A picture of red, green and blue that is no file of a microscope, every JPEG, and the pictures of the earlier importer.
    for info in ({"reading": {"format": "TIFF", "exported": "equal"}}, {"reading": {"format": "JPEG", "exported": None}}, {"input_mode": "display-rgb"}):
        assert settings_of(info, "c1") == ImageSettings(exported=True)
    assert not settings_of({"reading": {"format": "TIFF", "exported": None}}, "c1").exported


def test_the_answer_can_be_saved_and_read_again_and_invalid_images_are_refused():
    found = decide_brightness(images(exposure_ms=lambda fid, run: 200.0 if run == "2" else 100.0, gain=lambda fid, _: 2.0 if fid == "A1" else 1.0))
    assert BrightnessDecision.model_validate_json(found.model_dump_json()) == found
    for wrong in ([], images([IMAGES[0], IMAGES[0]])):
        with pytest.raises(ValueError, match="brightness_images_invalid"):
            decide_brightness(wrong)
    with pytest.raises(ValidationError):
        ImageSettings(exposure_ms=0.0)
