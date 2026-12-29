"""Positive nuclei 1.1.0: a limit for each class of images that were taken with the same settings, and what the comparison 3.0.0
makes of groups that were not taken alike."""
import json

import numpy as np
import pytest
from cytellect_analysis.brightness import (
    EXPOSURE_ALIKE,
    BrightnessImage,
    ImageSettings,
    decide_brightness,
    taken_alike,
)
from cytellect_analysis.experiment_comparison_images import NAMED_EXPOSURE, SETTINGS, Taken
from cytellect_analysis.positive_nuclei import decide_positive, decide_positive_alike, is_positive
from cytellect_analysis.positive_nuclei_contracts import PositiveDecisionAlike
from test_positive_nuclei import PUBLIC, mixed, runs


def decision(settings):
    """{image: its settings}, all with a background."""
    return decide_brightness([BrightnessImage(field_id=fid, unit=fid.split("_")[-1], background=10.0, settings=ImageSettings(**own)) for fid, own in settings.items()])


class Value:
    """The value of one group in one experiment, as the comparison reads it."""
    def __init__(self, group, unit):
        self.group, self.unit, self.block = group, unit, unit


def taken(settings, *, classes=True):
    """The groups of images named "group_run", in the ways in which they were taken: the classes of the limits, or each setting."""
    own = decision(settings)
    ways = [taken_alike(own)] if classes else [{fid: index for index, value in enumerate(left.values) for fid in value.field_ids} for left in own.settings_left]
    return Taken({tuple(fid.split("_")): {fid} for fid in settings}, {SETTINGS: ways})


def why_not(settings, first="A", second="B", *, within=True, **more):
    names = sorted({fid.split("_")[1] for fid in settings})
    return taken(settings, **more).why_not([Value(first, name) for name in names], [Value(second, name) for name in names], within)


@pytest.mark.parametrize("marker", sorted(PUBLIC))
@pytest.mark.parametrize("shift", [None, 0, 1.5])
def test_images_that_were_all_taken_alike_have_the_limits_of_1_0_0(marker, shift):
    earlier = json.loads(decide_positive(runs(marker), above_background=True, shift=shift).model_dump_json())
    now = json.loads(decide_positive_alike({0: runs(marker)}, above_background=True, shift=shift).model_dump_json())
    assert [own.pop("settings") for own in now["units"]] == [0] * len(earlier["units"]) and now.pop("version") == "positive-nuclei/1.1.0"
    assert earlier.pop("version") == "positive-nuclei/1.0.0" and now == earlier


def test_another_gain_gets_a_limit_of_its_own_and_hides_no_positive_nucleus():
    """Real nuclei, a fifth of them positive, in one run; half of the images were taken with a thirtieth of the light."""
    bright, dim = mixed("EdU", .2, 1000, 1), mixed("EdU", .2, 1000, 2) / 30
    one = decide_positive({"run": {"A": bright, "B": dim}}, above_background=True, comparable=False)
    assert np.mean(dim > one.units[0].limit) < .1
    own = decide_positive_alike({0: {"run": {"A": bright}}, 1: {"run": {"B": dim}}}, above_background=True)
    assert [(unit.settings, unit.unit, unit.conditions) for unit in own.units] == [(0, "run", ["A"]), (1, "run", ["B"])]
    assert all(unit.positive / unit.nuclei == pytest.approx(.2, abs=.01) for unit in own.units)
    assert PositiveDecisionAlike.model_validate_json(own.model_dump_json()) == own
    assert sum(is_positive(value, "run", own.model_copy(update={"units": own.units[1:]})) for value in dim) == own.units[1].positive


def test_the_classes_are_the_settings_that_the_brightness_leaves():
    camera = {"A_1": {"exposure_ms": 100.0, "scanned": False}, "B_1": {"exposure_ms": 200.0, "scanned": False}}
    assert set(taken_alike(decision(camera)).values()) == {0}  # divided by the exposure: nothing is left
    unknown = {fid: {"exposure_ms": own["exposure_ms"]} for fid, own in camera.items()}  # no camera, as far as the files say
    assert set(taken_alike(decision(unknown)).values()) == {0, 1}
    laser = {"A_1": {"gain": 50.0, "scanned": True}, "B_1": {"gain": 50.0, "scanned": True}, "A_2": {"gain": 58.0, "scanned": True, "pinhole_um": 20.0}, "B_2": {"scanned": True, "pinhole_um": 40.0},
             "C_2": {"scanned": True}}
    classes = taken_alike(decision(laser))
    assert classes["A_1"] == classes["B_1"] and classes["A_2"] != classes["A_1"] and classes["B_2"] != classes["A_2"]
    # A file that records nothing is no class of its own: the comparison says nothing against it, either.
    assert classes["C_2"] in {classes["A_1"], classes["A_2"]}
    # Every difference that the comparison sees in these images parts two classes, and every two classes differ in one that it sees.
    ways = [{fid: value.value for value in left.values for fid in value.field_ids} for left in decision(laser).settings_left]
    for a in laser:
        for b in laser:
            if any(a in way and b in way and way[a] != way[b] for way in ways):
                assert classes[a] != classes[b]


def test_a_group_with_settings_of_its_own_in_every_run_is_not_compared():
    """Where most nuclei of a group are positive, a limit of its own cannot tell them from negative ones: no share is
    given. Left where the slider starts, its share shrinks. The comparison refuses these groups, so no P value is made of it."""
    treated, control = mixed("EdU", 1.0, 500, 1), mixed("EdU", .02, 500, 2)
    values = {0: {"1": {"A": treated}}, 1: {"1": {"B": control}}}
    unknown = decide_positive_alike(values, above_background=True)
    assert not unknown.measured and {own.positive for own in unknown.units} == {None} and unknown.units[0].found_from == "undivided"
    shrunk = decide_positive_alike(values, above_background=True, shift=0.0)
    assert shrunk.measured and [own.limit for own in shrunk.units] == [own.limit for own in unknown.units]
    shares = [own.positive / own.nuclei for own in shrunk.units]
    assert shares[0] < .1 and abs(shares[0] - shares[1]) < .1
    own_gain = {f"{group}_{run}": {"gain": gain, "scanned": True} for run in "123" for group, gain in (("A", 50.0), ("B", 60.0))}
    assert why_not(own_gain) == why_not(own_gain, classes=False) == SETTINGS and why_not(own_gain, within=False) == SETTINGS
    alike = {fid: {"gain": 50.0, "scanned": True} for fid in own_gain}
    assert why_not(alike) is None


def test_settings_that_differ_crosswise_are_seen_by_the_comparison():
    """Half of the images of B have another gain, the other half another laser: setting by setting half of the two groups is alike,
    while they share no limit at all. The comparison looks at the combinations, as the limits do."""
    crossed = {"A_1": {"gain": 50.0, "light_power": 2.0, "scanned": True}, "B_1": {"gain": 60.0, "light_power": 2.0, "scanned": True},
               "A_2": {"gain": 50.0, "light_power": 2.0, "scanned": True}, "B_2": {"gain": 50.0, "light_power": 4.0, "scanned": True}}
    assert why_not(crossed, within=False, classes=False) == why_not(crossed, within=False) == SETTINGS


def test_one_run_of_three_that_was_taken_alike_does_not_let_the_others_through():
    """The other two have limits of their own, and shares that say less than they should."""
    partly = {f"{group}_{run}": {"gain": 60.0 if group == "B" and run != "1" else 50.0, "scanned": True} for run in "123" for group in "AB"}
    assert why_not(partly) == why_not(partly, classes=False) == why_not(partly, within=False) == SETTINGS


def test_exposures_that_were_not_corrected_for_part_no_class_while_they_are_nearly_the_same():
    """An automatic exposure writes another time in every file. Where it cannot be divided by, times within a tenth share a limit."""
    assert EXPOSURE_ALIKE == NAMED_EXPOSURE
    times = [100.0, 101.5, 104.0, 109.0, 180.0, 185.0]
    own = decide_brightness([BrightnessImage(field_id=f"A_{index}", unit="1", settings=ImageSettings(exposure_ms=time)) for index, time in enumerate(times)])
    assert own.exposure_ms is None and [taken_alike(own)[f"A_{index}"] for index in range(6)] == [0, 0, 0, 0, 1, 1]


def test_one_setting_in_doubt_withholds_every_share_and_a_control_settles_only_its_own():
    """Nothing is taken from one class to another, also not what a control without the first antibody says."""
    known, bright = mixed("EdU", .3, 400, 1), mixed("EdU", 1.0, 400, 2) / 10
    values = {0: {"1": {"A": known}}, 1: {"1": {"A": bright}}}
    found = decide_positive_alike(values, above_background=True)
    assert [(own.settings, own.found_from, own.positive) for own in found.units] == [(0, "own", None), (1, "undivided", None)] and not found.measured
    negative = mixed("EdU", 0.0, 400, 3)
    beside = {**values, 1: {"1": {**values[1]["1"], "none": negative / 10}}}
    settled = decide_positive_alike(beside, above_background=True, control="none")
    assert settled.measured and [own.found_from for own in settled.units] == ["own", "control"] and settled.units[1].positive > 350
    elsewhere = {**values, 0: {"1": {**values[0]["1"], "none": negative}}}
    assert not decide_positive_alike(elsewhere, above_background=True, control="none").measured


def test_no_class_without_a_nucleus_to_judge_stops_the_others():
    values = mixed("EdU", .2, 200)
    found = decide_positive_alike({0: {"1": {"A": values}}, 1: {"1": {"A": []}}, 2: {"1": {"control": values}}, 3: {"2": {"A": [12.0]}}}, above_background=True, control="control")
    assert [(own.settings, own.nuclei) for own in found.units] == [(0, 200), (3, 1)]
    with pytest.raises(ValueError, match="positive_nuclei_values_invalid"):
        decide_positive_alike({0: {"1": {"A": []}}}, above_background=True)
