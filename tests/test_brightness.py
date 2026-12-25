"""How the brightness of the compared images is decided (brightness.py). 合成の最小の数値：画像はなく、背景と設定の値だけを書く。"""
import pytest
from cytellect_analysis.brightness import (
    BESIDE,
    BrightnessDecision,
    BrightnessImage,
    ImageSettings,
    brightness,
    decide_brightness,
    settings_between_groups,
    settings_of,
)
from pydantic import ValidationError

RUNS = [(f"{group}{run}", group, run) for run in ("1", "2", "3") for group in "AB"]
ANIMALS = [(f"a{number}", "A" if number < 3 else "B", f"m{number}") for number in range(6)]
PAIR = [("B", "A")]


def images(places=RUNS, background=100.0, **settings):
    """The images with settings that are one value for all, or a function of the image's id, group and run."""
    def of(value, place):
        return value(*place) if callable(value) else value
    return [BrightnessImage(field_id=place[0], group=place[1], unit=place[2], background=of(background, place),
                            settings=ImageSettings(**{name: of(value, place) for name, value in settings.items()})) for place in places]


def codes(decision):
    return [note.code for note in decision.notes]


def left(decision):
    return {setting.item: [(value.value, value.field_ids) for value in setting.values] for setting in decision.settings_left}


def test_every_value_is_taken_above_the_background_of_its_image():
    found = decide_brightness(images(background=lambda fid, group, run: 100.0 + 10 * int(run)))
    assert found.basis == "above_background" and found.comparable and codes(found) == ["above_background"]
    assert {fid: brightness(500.0, one) for fid, one in found.images.items()} == {"A1": 390, "B1": 390, "A2": 380, "B2": 380, "A3": 370, "B3": 370}
    # A sum over the pixels of a region loses the background of each of them.
    assert brightness(50_000.0, found.images["A1"], pixels=200) == 50_000 - 200 * 110


def test_without_a_background_in_one_image_all_values_stay_as_recorded():
    def background(fid, group, run):
        return None if run == "3" else 100.0
    found = decide_brightness(images(background=background))
    assert found.basis == "as_recorded" and found.without_background == ["A3", "B3"]
    assert {brightness(500.0, one) for one in found.images.values()} == {500.0}
    assert found.notes[-1].model_dump(exclude_defaults=True) == {"code": "as_recorded", "fields": 2, "of": 6}


def test_a_missing_background_is_that_of_the_images_beside_it_that_were_taken_alike():
    places = [("a", "A", "1"), ("b", "A", "1"), ("c", "B", "1"), ("d", "B", "1")]
    found = decide_brightness(images(places, background=lambda fid, *_: {"a": 100.0, "b": 104.0, "c": 110.0, "d": None}[fid]))
    assert found.images["d"].background == 104 and found.images["d"].background_from == "unit"
    assert codes(found) == ["above_background", "background_of_unit"]
    # A camera writes its exposure with a rest, and a scanning microscope the time of the whole image.
    for exposure, scanned in (((999.992, 1000.0), None), ((1000.0, 3000.0), True)):
        found = decide_brightness(images(places[:2], background=lambda fid, *_: 100.0 if fid == "a" else None, scanned=scanned,
                                         exposure_ms=lambda fid, *_, values=exposure: values[fid == "b"]))
        assert found.images["b"].background_from == "unit"
    # An image with another gain says nothing of it.
    other = decide_brightness(images(places, background=lambda fid, *_: None if fid == "d" else 100.0, gain=lambda fid, *_: 2.0 if fid == "d" else 1.0))
    assert other.basis == "as_recorded" and other.without_background == ["d"]


def test_only_what_lies_above_the_background_is_divided_by_the_exposure():
    """The camera adds an offset to the light: values of the same sample at 100 and at 250 ms become equal."""
    offset, light = 100.0, 3.0  # per ms
    found = decide_brightness(images(background=lambda fid, group, run: offset + (.2 * 250 if run == "2" else .2 * 100),
                                     exposure_ms=lambda fid, group, run: 250.0 if run == "2" else 100.0))
    values = {fid: brightness(offset + (light + .2) * (250 if fid.endswith("2") else 100), one) for fid, one in found.images.items()}
    assert found.exposure_ms == 100 and found.comparable and values == pytest.approx(dict.fromkeys(values, 300.0))
    said = {note.code: note for note in found.notes}
    assert (said["exposure_differs"].units, said["exposure_differs"].times, said["exposure_differs"].corrected) == (["2"], 2.5, True)
    assert said["scaled_to_exposure"].exposure_ms == 100
    # Never without a background: the offset would be divided, too. The exposure is then a setting that differs.
    raw = decide_brightness(images(background=None, exposure_ms=lambda fid, group, run: 250.0 if run == "2" else 100.0))
    assert raw.exposure_ms is None and {one.factor for one in raw.images.values()} == {1.0} and not raw.comparable
    assert left(raw) == {"exposure_ms": [(100.0, ["A1", "A3", "B1", "B3"]), (250.0, ["A2", "B2"])]}
    assert next(note for note in raw.notes if note.code == "exposure_differs").corrected is False


def test_the_usual_exposure_is_that_of_most_images_and_cameras_write_it_with_a_rest():
    found = decide_brightness(images(exposure_ms=lambda fid, group, run: {"1": 999.992, "2": 1000.0, "3": 500.0}[run]))
    assert found.exposure_ms == 999.992 and [found.images[fid].factor for fid in ("A1", "A2", "A3")] == [1, 1, pytest.approx(999.992 / 500)]
    # Of as many images each, the shorter one.
    assert decide_brightness(images(RUNS[:4], exposure_ms=lambda fid, group, run: {"1": 300.0, "2": 100.0}[run])).exposure_ms == 100


def test_an_exposure_that_is_not_recorded_is_that_of_the_run_or_nothing_is_divided():
    found = decide_brightness(images(exposure_ms=lambda fid, group, run: None if fid == "A2" else 200.0 if run == "2" else 100.0))
    assert found.images["A2"].factor == .5
    unknown = decide_brightness(images(exposure_ms=lambda fid, group, run: {"1": 100.0, "2": 200.0, "3": None}[run]))
    assert unknown.exposure_ms is None and "exposure_ms" in left(unknown)


def test_the_time_of_a_scanned_image_is_no_exposure():
    """A laser scanning microscope writes the time of the whole image: 1 s, or 3 s where it scans the colours one after the
    other. The light of a pixel is the same (public files of Zenodo 7950222; docs/methods.md)."""
    found = decide_brightness(images(exposure_ms=lambda fid, group, run: 3000.0 if group == "B" else 1000.0, scanned=True))
    assert found.exposure_ms is None and {one.factor for one in found.images.values()} == {1.0}
    assert found.comparable and codes(found) == ["above_background"]
    mixed = decide_brightness(images(exposure_ms=100.0, scanned=lambda fid, group, run: run == "2"))
    assert left(mixed) == {"scanned": [(False, ["A1", "A3", "B1", "B3"]), (True, ["A2", "B2"])]}


def test_a_picture_for_looking_at_is_said_and_never_divided():
    found = decide_brightness(images(exposure_ms=lambda fid, group, run: 200.0 if run == "2" else 100.0, exported=True))
    assert codes(found)[0] == "exported_pictures" and found.exposure_ms is None
    assert found.notes[0].model_dump(exclude_defaults=True) == {"code": "exported_pictures", "fields": 6, "of": 6}


def test_a_stack_is_the_sum_of_its_planes_times_their_distance():
    """The same light in 20 planes of 0.5 µm and in 10 of 1 µm, each above its background; without one, the mean of the planes."""
    def planes(fid, group, run):
        return 20 if run == "2" else 10
    settings = {"planes": planes, "step_um": lambda fid, group, run: .5 if run == "2" else 1.0}
    found = decide_brightness(images(background=lambda *place: 100.0 * planes(*place), **settings))
    values = {fid: brightness((100 + 7.0) * planes(fid, "", fid[1]), one) for fid, one in found.images.items()}
    assert found.per_um is True and found.comparable and values == pytest.approx(dict.fromkeys(values, 70.0))
    assert found.notes[-1].model_dump(exclude_defaults=True) == {"code": "sum_along_z", "planes": [10, 20], "step_um": [.5, 1.0]}
    raw = decide_brightness(images(background=None, **settings))
    assert raw.per_um is False and brightness(1070.0, raw.images["A1"]) == pytest.approx(107) and "planes" in left(raw)
    # A stack that shows much less of the depth lacks a part of the light, and one plane is no stack.
    assert list(left(decide_brightness(images(planes=lambda fid, group, run: 5 if run == "2" else 10, step_um=1.0)))) == ["depth_um"]
    assert list(left(decide_brightness(images(planes=lambda fid, group, run: 1 if run == "2" else 10, step_um=1.0)))) == ["stack"]


@pytest.mark.parametrize(("item", "usual", "other"), [
    ("gain", 1.0, 2.0), ("binning", "1x1", "2x2"), ("detector", "Orca", "Flash"), ("light_power", 5.0, 10.0), ("pinhole_um", 20.4, 58.8),
    ("objective_na", .75, 1.4), ("objective_magnification", 20.0, 40.0), ("storage", "uint8", "uint16")])
def test_a_run_whose_groups_were_taken_with_another_setting_is_named_and_kept(item, usual, other):
    compared = images(**{item: lambda fid, group, run: other if fid == "B2" else usual})
    decision = decide_brightness(compared)
    found = settings_between_groups(compared, decision, PAIR, matched=True)
    assert [(unit.unit, unit.items, unit.conditions) for unit in found.units] == [("2", [item], ["A", "B"])]
    assert not found.withheld and [note.code for note in found.notes] == ["settings_differ_in_units"]
    assert {one.factor for one in decision.images.values()} == {1.0} and not decision.comparable
    # The same setting in all groups of a run, whatever the other runs have, does not matter within the runs.
    by_run = images(**{item: lambda fid, group, run: other if run == "2" else usual})
    assert settings_between_groups(by_run, decide_brightness(by_run), PAIR, matched=True).units == []


def test_without_one_run_of_equal_settings_there_is_no_p_value():
    compared = images(gain=lambda fid, group, run: 2.0 if group == "B" else 1.0)
    found = settings_between_groups(compared, decide_brightness(compared), PAIR, matched=True)
    assert found.withheld == [["B", "A"]] and [unit.unit for unit in found.units] == ["1", "2", "3"]
    assert [note.model_dump(exclude_defaults=True) for note in found.notes] == [{"code": "settings_differ", "conditions": ["B"], "items": ["gain"]}]
    # Three of four images alike are enough for a P value, and the run is named all the same.
    places = [(f"{group}{run}{field}", group, run) for run in "12" for group in "AB" for field in range(4)]
    partly = images(places, gain=lambda fid, group, run: 2.0 if group == "B" and fid.endswith("3") else 1.0)
    found = settings_between_groups(partly, decide_brightness(partly), PAIR, matched=True)
    assert not found.withheld and [unit.unit for unit in found.units] == ["1", "2"]
    # Only the group that was taken in another way loses its P value.
    three = images([(f"{group}{run}", group, run) for run in "12" for group in "ABC"], gain=lambda fid, group, run: 2.0 if group == "C" else 1.0)
    found = settings_between_groups(three, decide_brightness(three), [("B", "A"), ("C", "A")], matched=True)
    assert found.withheld == [["C", "A"]]


def test_an_exposure_that_was_divided_by_makes_no_run_hollow():
    compared = images(exposure_ms=lambda fid, group, run: 300.0 if fid == "B2" else 100.0)
    decision = decide_brightness(compared)
    assert decision.images["B2"].factor == pytest.approx(1 / 3) and settings_between_groups(compared, decision, PAIR, matched=True).units == []


def test_animals_with_one_group_each_are_compared_over_all_of_them():
    one = images(ANIMALS, gain=lambda fid, *_: 2.0 if fid == "a4" else 1.0)
    found = settings_between_groups(one, decide_brightness(one), PAIR, matched=False)
    assert not found.withheld and [(unit.unit, unit.conditions) for unit in found.units] == [("m4", ["B"])]
    all_of_a_group = images(ANIMALS, gain=lambda fid, group, _: 2.0 if group == "B" else 1.0)
    found = settings_between_groups(all_of_a_group, decide_brightness(all_of_a_group), PAIR, matched=False)
    assert found.withheld == [["B", "A"]] and found.units == [] and found.notes[0].items == ["gain"]


def test_settings_come_from_the_saved_record_and_from_how_the_image_was_read():
    info = {"acquisition": {"version": "acquisition-record/1.0.0", "objective_na": 1.4, "objective_magnification": 40.0,
                            "channels": {"c1": {"exposure_ms": 5.0, "gain": 0.0, "binning": "1x1", "detector": "ORCA-Fusion"}}},
            "reading": {"heights": {"count": 20, "mode": "projection", "first": 2, "last": 16, "step_um": .5}, "exported": None}}
    assert settings_of(info, "c1", "uint16") == ImageSettings(exposure_ms=5.0, gain=0.0, binning="1x1", detector="ORCA-Fusion", objective_na=1.4,
                                                              objective_magnification=40.0, storage="uint16", planes=15, step_um=.5)
    assert settings_of({}, "c1") == ImageSettings()
    assert settings_of({"reading": {"exported": "equal", "heights": {"count": 9, "mode": "plane", "first": 4, "last": 4, "step_um": 1.0}}}, "c1") == ImageSettings(exported=True)


def test_the_answer_can_be_saved_and_read_again_and_invalid_images_are_refused():
    found = decide_brightness(images(exposure_ms=lambda fid, group, run: 200.0 if run == "2" else 100.0, gain=lambda fid, *_: 2.0 if fid == "A1" else 1.0))
    assert BrightnessDecision.model_validate_json(found.model_dump_json()) == found
    assert set(BESIDE) <= set(BrightnessDecision.model_json_schema()["$defs"]["BrightnessNote"]["properties"]["code"]["enum"])
    for wrong in ([], images([RUNS[0], RUNS[0]])):
        with pytest.raises(ValueError, match="brightness_images_invalid"):
            decide_brightness(wrong)
    with pytest.raises(ValidationError):
        ImageSettings(exposure_ms=0.0)
