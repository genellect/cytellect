"""The brightness of a stain and the positive nuclei in a region comparison 3.0.0 (experiment_comparison_brightness.py and
experiment_comparison_positive.py).

Single labelled pixels hold the values: 合成の最小の数値, no image is imitated. The brightnesses of the nuclei that are judged
were measured in public images (fixtures/public/positive-nuclei)."""
import json
import math
import re
from typing import get_args

import numpy as np
import pytest
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.common_statistics_contracts import (
    RegionComparisonRequestV2,
)
from cytellect_analysis.common_statistics_figures import render_common_statistics
from cytellect_analysis.descriptive_contracts import DescriptiveRequest
from cytellect_analysis.import_planes import type_of_sum
from cytellect_analysis.older_results import BRIGHTNESS, TIMES, as_before
from cytellect_analysis.pixel_values import SampleType
from cytellect_analysis.positive_nuclei import decide_positive
from cytellect_analysis.region_measurement_v2 import RegionMeasurementSpecV3, measure_regions_versioned
from cytellect_analysis.region_policy import RawIntensityPolicy
from cytellect_analysis.regions import ObservedChannelSpec, RegionSetSpec
from pydantic import ValidationError
from test_positive_nuclei import PLATES, only, runs

STAIN = ObservedChannelSpec(channel_id="edu", label="EdU", stain="EdU", identity_source="filename")
RECIPE = {"id": "region-2d", "version": "1.0.0", "region_set_id": "nuclei", "label": "Nuclei", "source": "manual", "defining_channel_id": None}


def saved(images, *, version="1.3.0", places=None, dtype=np.uint16):
    """A saved analysis: {(group, experiment): {"values": brightness of its nuclei, "background": …, and what its file
    records}}. ``places``: the metadata of an image, when it is not an experiment that holds several groups."""
    policy, tables, snapshot = {"version": version, "mode": "raw_intensity"}, {}, {}
    for number, ((group, run), image) in enumerate(images.items()):
        fid, values = f"f{number:03}", np.asarray(image["values"], float)
        # The nuclei stand close together at the left; the free place beside them is wide enough for a background.
        rows, columns = 64, 80 + math.ceil(values.size / 64)
        labels = np.zeros((rows, columns), np.uint32)
        labels.T.reshape(-1)[:] = 0
        across, down = np.divmod(np.arange(values.size), rows)
        labels[down, across] = np.arange(values.size) + 1
        pixels = np.full(labels.shape, image.get("background", 100), np.float64)
        pixels[down, across] += values
        table = measure_regions_versioned({"edu": pixels.round().astype(image.get("dtype", dtype))}, labels, {}, RegionMeasurementSpecV3(
            measurement=RawIntensityPolicy(**policy), field_id=fid, analysis_revision_id="analysis_1", channels=(STAIN,),
            region_set=RegionSetSpec(region_set_id="nuclei", label="Nuclei", mask_revision_id=f"m_{fid}", source="manual")))
        tables[fid] = table.model_dump(mode="json")
        snapshot[fid] = {"metadata": {"condition": group, "experimental_unit": run, "pair": run, **(places or {})},
                         "image_info": {"shape": list(labels.shape), "calibration": None, "channels": [STAIN.model_dump(mode="json")],
                                        "acquisition": {"version": "acquisition-record/1.0.0", "channels": {"edu": image.get("settings", {})}},
                                        "reading": image.get("reading"), **image.get("record", {})}}
    report = {"analysis_kind": "region-2d", "protocol_version": "3.0.0", "measurement": policy, "revision_id": "analysis_1", "recipe": RECIPE,
              "field_tables": tables, "field_failures": [], "excluded_failed_fields": [], "exclusions": []}
    return report, {"field_ids": list(snapshot), "field_snapshot": snapshot, "recipe": RECIPE, "measurement": policy, "backgrounds": {}, "exclusions": [],
                    "review_record": {"confirmed_at": 123.0}}


def asked(conditions, metric="mean", **more):
    selection = ({"source": "field-summary", "region_set_id": "nuclei", "metric": metric,
                  "positivity": {"gate_protocol": "positive-nuclei/1.0.0", "channel_id": "edu", "shift": more.pop("shift", None)}} if metric.startswith("positive_")
                 else {"source": "region", "region_set_id": "nuclei", "channel_id": "edu", "metric": metric})
    return {"mode": "region-experimental-unit", "version": "3.0.0", "conditions": list(conditions), "control": conditions[0], "selection": selection, **more}


def compared(images, metric="mean", *, more=None, **settings):
    report, config = saved(images, **settings)
    request = asked(list(dict.fromkeys(group for group, _ in images)), metric, **(more or {}))
    result = analyze_region_comparison(report, config, request)
    # What is saved is calculated anew to the same result from the request that it holds.
    assert json.loads(json.dumps(analyze_region_comparison(report, config, result["spec"]))) == json.loads(json.dumps(result))
    return result


def light(brightness, exposure=100.0, **more):
    """What a camera records of a sample that gives ``brightness`` in 100 ms, on an offset of 100."""
    return {"values": np.array(brightness) * exposure / 100, "background": 100, "settings": {"exposure_ms": exposure, "scanned": False}, **more}


EIGHT = {"dtype": np.uint8, "exposure": 50.0, "background": 10}


def days(change=lambda group, run: {}):
    """Three experiments with a control and a drug; the drug gives half as much again."""
    return {(group, run): light([value, value + 40], **change(group, run))
            for run, value in (("day 1", 200), ("day 2", 260), ("day 3", 320)) for group, value in (("DMSO", value), ("Drug", 1.5 * value))}


def units(result):
    return {(row["condition"], row["experimental_unit"]): row["value"] for row in result["unit_summary"]}


def noted(result):
    return [(note["code"], note["conditions"], note["units"]) for note in result["notes"]]


def told(result, folder):
    render_common_statistics(result, folder, formats=("svg",))
    return tuple((folder / name).read_text(encoding="utf-8") for name in ("figure-legend.md", "methods.md"))


def test_a_run_with_another_exposure_is_brought_to_the_others(tmp_path):
    alike = compared(days())
    result = compared(days(lambda group, run: {"exposure": 200.0} if run == "day 2" else {}))
    assert units(alike) == pytest.approx({("DMSO", "day 1"): 220, ("DMSO", "day 2"): 280, ("DMSO", "day 3"): 340,
                                          ("Drug", "day 1"): 320, ("Drug", "day 2"): 410, ("Drug", "day 3"): 500})
    assert units(result) == pytest.approx(units(alike))
    assert (result["brightness"]["basis"], result["brightness"]["exposure_ms"], result["unit"]) == ("above_background", 100, "a.u.")
    assert noted(alike) == [] and noted(result) == [("exposure_differs", [], ["day 2"])] and result["without_other_settings"] is None
    # The ledger keeps what was measured: 100 of the camera and twice the light.
    row = next(row for row in result["observation_ledger"] if row["condition"] == "Drug" and row["experimental_unit"] == "day 2")
    assert (row["measured"], row["value"]) == (100 + 2 * 390, 390)
    legend, methods = told(result, tmp_path)
    assert "(background-subtracted)" in legend and "scaled to 100 ms" in legend and "scaled to 100 ms" in methods
    assert "no intensity normalization" not in methods and "raw original-pixel" not in methods


def test_without_a_background_in_one_image_no_value_is_changed(tmp_path):
    """In one image no free place was found, and its neighbour of the same day was taken with another gain."""
    images = days(lambda group, run: {"exposure": 200.0} if run == "day 2" else {})
    for key, image in images.items():
        image["settings"]["gain"] = 2.0 if key == ("Drug", "day 3") else 1.0
    report, config = saved(images)
    assert analyze_region_comparison(report, config, asked(["DMSO", "Drug"]))["brightness"]["basis"] == "above_background"
    fid = next(fid for fid, field in config["field_snapshot"].items() if field["metadata"] == {"condition": "Drug", "experimental_unit": "day 3", "pair": "day 3"})
    for entry in report["field_tables"][fid]["channel_provenance"]:
        entry["background"].update(status="not_established", level=None, blocks_used=0, reason="background_level_no_free_block")
    result = analyze_region_comparison(report, config, asked(["DMSO", "Drug"]))
    assert result["brightness"]["basis"] == "as_recorded" and result["brightness"]["without_background"] == [fid] and result["brightness"]["exposure_ms"] is None
    assert all(row["measured"] == row["value"] for row in result["observation_ledger"])
    # The exposure is not made up for: it is one of the settings, and the run in which only it differs is named.
    assert noted(result) == [("settings_differ_in_units", ["Drug"], ["day 3"]), ("exposure_differs", [], ["day 2"])]
    legend, methods = told(result, tmp_path)
    assert "was not subtracted from any image, because it is not known for 1 of the 6" in legend and "this was not corrected for" in methods
    # Tables that hold no background at all say the same.
    earlier = compared(days(), version="1.1.0")
    assert earlier["brightness"]["basis"] == "as_recorded" and units(earlier)["DMSO", "day 1"] == 320
    assert "not looked for when these images were measured" in told(earlier, tmp_path)[1]


def numbers_on_the_axis(folder):
    """The labels of the value axis of a drawn figure, with the sign that the figure writes."""
    return re.findall(r'<g id="ytick_\d+">.*?<text[^>]*>([^<]*)</text>', (folder / "figure.svg").read_text(encoding="utf-8"), re.S)


def test_the_axis_begins_at_zero_when_a_nucleus_is_as_dark_as_the_background(tmp_path):
    images = days()
    images["DMSO", "day 1"] = light([-1, 401])  # 99 and 501 on an offset of 100
    told(compared(images), tmp_path)
    assert numbers_on_the_axis(tmp_path)[0] == "0"
    # What lies clearly below the background is shown where it is.
    images["DMSO", "day 1"] = light([-80, 480])
    told(compared(images), tmp_path)
    assert numbers_on_the_axis(tmp_path)[0].startswith("\u2212")


def test_the_interval_of_a_share_ends_where_shares_end(tmp_path):
    """No nucleus, 1 of 20 and 4 of 20 are positive: the interval of their mean reaches below 0."""
    images = {(group, day): light([20] * (20 - count) + [900] * count) for group, counts in (("DMSO", (0, 1, 4)), ("Drug", (10, 11, 12)))
              for day, count in zip(("day 1", "day 2", "day 3"), counts, strict=True)}
    result = compared(images, "positive_fraction")
    legend, _ = told(result, tmp_path)
    assert numbers_on_the_axis(tmp_path)[0] == "0" and "confidence interval of the mean of experiments, drawn from 0% to 100%; they also hold the differences between experiments, and the P value does not." in legend
    summary = (tmp_path / "graphical-summary.csv").read_text(encoding="utf-8-sig")
    assert float(summary.splitlines()[1].split(",")[2]) < 0  # the table holds the interval as it is


def test_a_sum_over_a_region_loses_the_background_of_every_pixel():
    report, config = saved(days())
    for table in report["field_tables"].values():  # the same nuclei with four pixels, one of which holds no number
        for row in table["rows"]:
            row.update(area_px=4, integrated=3 * row["mean"], missing_pixels=1, touches_border=False)
        for entry in table["channel_provenance"]:
            entry.update(dtype="float32", storage_maximum=float(np.finfo(np.float32).max), missing_pixels=len(table["rows"]))
    result = analyze_region_comparison(report, config, asked(["DMSO", "Drug"], "integrated"))
    assert units(result)["DMSO", "day 1"] == pytest.approx(3 * 220) and result["unit"] == "a.u. × pixel"


def test_a_stack_is_compared_by_its_light_and_not_by_its_steps(tmp_path):
    """The same sample in 10 planes of 1 µm and in 20 of 0.5 µm: the sums differ twofold, the light does not."""
    def stack(planes, step):
        return {"reading": {"format": "CZI", "reader": "pylibCZIrw", "colours": [{"channel_id": "edu"}],
                            "heights": {"count": planes, "mode": "projection", "first": 0, "last": planes - 1, "step_um": step}}, "dtype": np.uint32}
    images = days(lambda group, run: stack(20, .5) if run == "day 2" else stack(10, 1.0))
    for (_, run), image in images.items():
        planes = 20 if run == "day 2" else 10
        image.update(values=image["values"] * planes, background=100 * planes)
    result = compared(images)
    assert result["unit"] == "a.u. × µm" and units(result) == pytest.approx({key: 10 * value for key, value in units(compared(days())).items()})
    # Its values are those of 16-bit planes, whatever the type of their sum.
    assert result["brightness"]["comparable"] and noted(result) == []
    legend, _ = told(result, tmp_path)
    assert "the sum of its planes times their distance" in legend


def typed(name):
    return {"plane_types": {"edu": name}}


WIDE, SMALL = {"value_ranges": {"edu": {"smallest": 100, "background": 100, "largest": 900}}}, {"recorded_bits": {"edu": 8}}


@pytest.mark.parametrize(("first", "second", "differ"), [
    # (type of the sums, planes, what the image records of its planes)
    ((np.float32, 10, {}), (np.float64, 10, {}), False),  # fractions with 32 and with 64 bits, imported before their range was recorded
    ((np.float32, 10, WIDE), (np.float64, 10, WIDE), False),
    ((np.float64, 10, {}), (np.float64, 10, WIDE), False),  # one kind of images, imported before and after
    ((np.uint32, 300, {}), (np.uint32, 10, {}), False),  # 16 bits: 300 planes of 8 bits have sums of this type, too
    ((np.uint32, 300, {}), (np.uint16, 10, {}), False),  # and 8 bits
    ((np.uint32, 10, SMALL), (np.uint16, 10, SMALL), False),  # a colour of 8 bits that its file holds with 16
    ((np.uint32, 300, SMALL), (np.uint32, 10, {}), True),  # 8 and 16 bits
    ((np.uint16, 10, {}), (np.uint32, 10, {}), True),
    ((np.uint32, 10, {}), (np.float32, 10, {}), True),  # whole numbers and fractions
    ((np.uint32, 10, {}), (np.float64, 10, {}), True),  # whatever the second was, it was none of 16 bits
    # Stored with fractions, because it stands beside a colour of them: 16 bits, a detector of 12, and 8 bits.
    ((np.float64, 10, {"recorded_bits": {"edu": 16}}), (np.float32, 10, {}), True),
    ((np.float64, 10, {"recorded_bits": {"edu": 12}}), (np.float32, 10, {}), True),
    ((np.float32, 10, SMALL), (np.float32, 10, WIDE), True),
    ((np.float32, 10, SMALL), (np.uint16, 10, SMALL), False),
    ((np.float64, 10, {"recorded_bits": {"edu": 15}}), (np.int32, 10, {}), False),  # whole numbers with a sign
    # Imported since the type of the planes is recorded.
    ((np.float64, 10, typed("int32")), (np.float32, 10, {**WIDE, **typed("float32")}), True),
    ((np.float64, 10, typed("int32")), (np.float64, 10, typed("uint32")), True),
    ((np.float64, 10, typed("uint16")), (np.uint32, 10, typed("uint16")), False),
    ((np.float32, 10, typed("float32")), (np.float64, 10, typed("float64")), False),
])
def test_the_type_of_a_sum_makes_no_difference_that_its_planes_need_not_have(first, second, differ):
    """The planes of all images span the same depth, so that nothing but their type can differ."""
    def image(group, run):
        kind, planes, record = first if group == "DMSO" else second
        return {"dtype": kind, "record": record, "reading": {"format": "CZI", "reader": "pylibCZIrw", "colours": [{"channel_id": "edu"}],
                "heights": {"count": planes, "mode": "projection", "first": 0, "last": planes - 1, "step_um": 27 / (planes - 1)}}}
    result = compared(days(image))
    assert ("storage" in [item["item"] for item in result["brightness"]["settings_left"]]) is differ
    assert result["brightness"]["comparable"] is not differ and result["p_value"]["shown"] is not differ
    # The limit of an experiment means the same in its images, or it does not.
    control = min(group for group, _ in plates())
    share = compared(plates(lambda group, plate: image("DMSO" if group == control else "Drug", plate)), "positive_fraction")
    assert ("threshold_types_differ" in [code for code, *_ in noted(share)]) is differ


@pytest.mark.parametrize("planes", [2, 10, 300])
@pytest.mark.parametrize("kind", get_args(SampleType))
def test_a_sum_is_read_as_it_was_in_results_from_before(kind, planes):
    """As the version read it that knew nothing of the planes: the first type with sums of this one, whatever is recorded now."""
    from cytellect_analysis.experiment_comparison_brightness import stored_as

    total = type_of_sum(np.dtype(kind), planes).name
    first = {"uint16": "uint8", "uint32": "uint16" if planes < 258 else "uint8", "int16": "int8", "int32": "int16" if planes < 257 else "int8", "float64": "int32"}
    field = {"field_id": "f", "channel_provenance": [{"channel": {"channel_id": "edu"}, "dtype": total}], "image_info": {
        **typed(kind), "recorded_bits": {"edu": 8} if kind in ("uint8", "uint16") else {}, "reading": {"heights": {"mode": "projection", "first": 0, "last": planes - 1}}}}
    with as_before(BRIGHTNESS):
        assert stored_as([field], "edu") == {"f": first.get(total, "fractions")}
    assert stored_as([field], "edu") == {"f": "fractions" if kind.startswith("float") else "uint8" if kind == "uint16" else kind}


def test_an_image_that_could_be_like_either_of_two_others_differs_from_none():
    from cytellect_analysis.experiment_comparison_brightness import stored_as

    images = {("a", "1"): {"dtype": np.float32}, ("b", "1"): {"dtype": np.uint32}, ("c", "1"): {"dtype": np.float64}, ("d", "1"): {"dtype": np.float64}}
    reading = {"heights": {"count": 5, "mode": "projection", "first": 0, "last": 4, "step_um": 1.0}}
    for (group, _), image in images.items():
        image.update(values=[1, 2, 3], reading=reading if group in "cd" else None)
    report, config = saved(images)
    fields = [{"field_id": fid, "image_info": own["image_info"], "channel_provenance": report["field_tables"][fid]["channel_provenance"]}
              for fid, own in config["field_snapshot"].items()]
    assert stored_as(fields, "edu") == {"f000": "fractions", "f001": "uint32"}  # fractions, or whole numbers of 32 bits
    assert stored_as([fields[0], *fields[2:]], "edu") == dict.fromkeys(("f000", "f002", "f003"), "fractions")
    assert len({*stored_as(fields[2:], "edu").values()}) == 1


def test_cells_without_a_gap_do_not_make_a_difference_of_the_background(tmp_path):
    """In every image of one group cells leave no free place, and the darkest place is three times as bright as the background."""
    report, config = saved(days())
    asked_for = asked(["DMSO", "Drug"])
    usual = analyze_region_comparison(report, config, asked_for)

    def crowd(only):
        for fid, field in config["field_snapshot"].items():
            if field["metadata"]["condition"] in only:
                record = report["field_tables"][fid]["channel_provenance"][0]["background"]
                record.update(blocks_used=1, block_count=20, uniform_block_count=0, level=300.0)
    crowd(["Drug"])
    result = analyze_region_comparison(report, config, asked_for)
    assert units(result) == pytest.approx(units(usual)) and "crowded" not in result["brightness"]
    assert "in which none was found or nuclei and their surroundings leave less than 40% of the place free, that of the images of the same experiment" in told(result, tmp_path / "one")[0]
    crowd(["DMSO", "Drug"])
    result = analyze_region_comparison(report, config, asked_for)
    assert len(result["brightness"]["crowded"]) == len(config["field_snapshot"])
    assert "the nuclei and their surroundings leave less than 40% of the place free, and no image that was taken alike shows more: the background that was subtracted there can hold light of the cells." in told(result, tmp_path / "both")[0]


def test_numbers_of_other_bits_and_pictures_for_looking_at_are_named():
    # The numbers of one day are of one type: the changes within the days are compared, and no mean is drawn over two scales.
    mixed = compared(days(lambda group, run: EIGHT if run == "day 1" else {}))
    alike = compared(days(lambda group, run: {"exposure": 50.0, "background": 10} if run == "day 1" else {}))
    assert mixed["comparisons"][0]["p_value"] == pytest.approx(alike["comparisons"][0]["p_value"]) and noted(mixed) == noted(alike) == [("exposure_differs", [], ["day 1"])]
    assert [row["mean"] for row in mixed["means"]] == [None, None] and mixed["acquisition"]["without_mean"] == ["DMSO", "Drug"] and mixed["brightness"]["basis"] == "above_background"
    # Within a day the two groups have no common unit.
    mixed = compared(days(lambda group, run: EIGHT if (group, run) == ("Drug", "day 1") else {}))
    assert mixed["p_value"]["reason"] == "storage_differs" and noted(mixed)[0] == ("storage_differs", ["Drug"], [])
    pictures = compared(days(lambda group, run: {"reading": {"format": "JPEG", "reader": "Pillow", "colours": [{"channel_id": "edu"}]}, "exposure": 100.0}))
    assert [(note["code"], note["fields"]) for note in pictures["notes"]] == [("exported_pictures", 6)] and pictures["p_value"]["shown"]


def test_corrected_values_are_those_of_the_tables():
    """Whether the background is subtracted from a brightness follows from all its images. Who asks for the corrected values of the
    tables gets these, or that they were not measured where nobody outlined a background."""
    with pytest.raises(ValueError, match="region_metric_not_measured"):
        compared(days(), "mean_corrected")


# --- Positive nuclei ---

def plates(change=lambda group, plate: {}):
    """The EdU brightness of the nuclei of three plates with four treatments (S-BIAD1013), as images of their own."""
    return {(group, plate): {"values": values.round(), "background": 500, **change(group, plate)}
            for plate, own in runs("EdU", *PLATES).items() for group, values in own.items()}


def test_every_nucleus_is_judged_by_the_limit_of_its_plate(tmp_path):
    images = plates()
    result = compared(images, "positive_fraction")
    expected = decide_positive({plate: {group: image["values"] for (group, name), image in images.items() if name == plate} for plate in PLATES}, above_background=True)
    found = {own["unit"]: own for own in result["positive"]["units"]}
    assert {plate: own["limit"] for plate, own in found.items()} == {own.unit: own.limit for own in expected.units}
    assert units(result) == {(group, plate): float((image["values"] > found[plate]["limit"]).mean()) for (group, plate), image in images.items()}
    assert result["brightness"]["basis"] == "above_background" and result["unit"] == "fraction of evaluable nuclei" and noted(result) == []
    # Every nucleus is listed with its measured brightness, and the histograms hold all of them.
    ledger = result["nucleus_ledger"]
    assert len(ledger) == sum(image["values"].size for image in images.values()) == sum(sum(own["counts"]) for own in found.values())
    assert all(row["positive"] == (row["brightness"] > found[row["experimental_unit"]]["limit"]) and row["measured"] == row["brightness"] + 500 for row in ledger)
    legend, methods = told(result, tmp_path)
    assert "A nucleus was positive when its mean EdU brightness was above a limit found in each experiment between the two populations of its nuclei" in legend
    assert "positive-nuclei/1.0.0" in methods and "Every nucleus with its brightness is listed" in methods
    assert (tmp_path / "positive-nuclei.csv").read_text(encoding="utf-8-sig").count("\n") == len(ledger) + 1 and (tmp_path / "positive-limits.csv").is_file()


def test_the_slider_moves_all_limits_together_and_a_count_is_one_of_whole_nuclei():
    images = plates()
    here, higher = (compared(images, "positive_count", more={"shift": shift}) for shift in (None, 1.0))
    for before, after in zip(here["positive"]["units"], higher["positive"]["units"], strict=True):
        assert after["found"] == before["found"] == pytest.approx(before["limit"], rel=1e-3) and after["limit"] == pytest.approx(2 * before["limit"], rel=2e-3)
        assert after["positive"] < before["positive"] and after["counts"] == before["counts"]
    assert here["positive"]["axis"] == higher["positive"]["axis"]
    assert all(value == sum(row["positive"] for row in higher["nucleus_ledger"] if (row["condition"], row["experimental_unit"]) == key)
               for key, value in units(higher).items())


def test_another_exposure_and_other_bits_of_one_plate_change_no_share(tmp_path):
    """Every plate has its own limit. Within a plate the groups have to be taken alike, as for a brightness."""
    alike = compared(plates(), "positive_fraction")
    images = plates(lambda group, plate: {"settings": {"exposure_ms": 100.0 if plate == PLATES[0] else 400.0, "gain": 2.0 if plate == PLATES[1] else 1.0, "scanned": False}})
    for (_, plate), image in images.items():
        if plate != PLATES[0]:
            image["values"] = image["values"] * 4
    result = compared(images, "positive_fraction", dtype=np.uint32)
    # The plates were taken with different gains, so no limit says anything of another one: that is all that is said.
    assert units(result) == units(alike) and noted(result) == [("limit_unconfirmed", [], [])] and result["p_value"]["shown"]
    assert "No other experiment confirms any of the limits: they were taken with different settings, so that their brightness cannot be compared." in told(result, tmp_path)[0]
    group = result["spec"]["conditions"][1]
    images[group, PLATES[2]]["settings"] = {"exposure_ms": 400.0, "gain": 2.0, "scanned": False}
    result = compared(images, "positive_fraction", dtype=np.uint32)
    assert noted(result) == [("limit_unconfirmed", [], []), ("settings_differ_in_units", [group], [PLATES[2]])]
    assert {row["experimental_unit"] for row in result["unit_summary"] if row["other_settings"]} == {PLATES[2]}


def test_a_limit_of_one_experiment_alone_is_said_to_be_confirmed_by_none(tmp_path):
    """Dark nuclei alone can divide among themselves: with other experiments beside them that is seen, here only in the histogram."""
    images = {key: image for key, image in plates().items() if key[1] == PLATES[0]}
    result = compared(images, "positive_fraction")
    assert ("limit_unconfirmed", [], []) in noted(result) and min(units(result).values()) >= 0
    assert "No other experiment confirms the limit: there is none." in told(result, tmp_path)[0]
    # A control confirms it, and what the researcher set needs nobody.
    assert "limit_unconfirmed" not in [note["code"] for note in compared(images, "positive_fraction", more={"shift": 0})["notes"]]
    images["2nd only", PLATES[0]] = {"values": only("EdU", False)[:60].round(), "background": 500}
    report, config = saved(images)
    request = asked([group for group, _ in images if group != "2nd only"], "positive_fraction")
    request["selection"]["positivity"]["negative_control"] = "2nd only"
    assert "limit_unconfirmed" not in [note["code"] for note in analyze_region_comparison(report, config, request)["notes"]]


def test_a_plate_that_does_not_divide_has_the_limit_at_the_place_of_the_others(tmp_path):
    images = plates()
    for (_, plate), image in images.items():
        if plate == PLATES[2]:  # only its negative nuclei
            image["values"] = image["values"][image["values"] < 150]
    result = compared(images, "positive_fraction")
    assert noted(result) == [("few_positive", [], [PLATES[2]])] and [own["found_from"] for own in result["positive"]["units"]] == ["own", "own", "all_units"]
    assert max(value for (_, plate), value in units(result).items() if plate == PLATES[2]) == 0
    legend, methods = told(result, tmp_path)
    assert f"The nuclei of {PLATES[2]} do not divide into two populations; the limit lies between the two populations that the nuclei of all experiments make together." in legend
    assert "below 1 in 10,000, or 1 in 1,000 where no nucleus lies between them over a fourfold distance" in methods


def test_without_a_background_no_staining_is_said_to_have_been_used(tmp_path):
    images = plates()
    for (_, plate), image in images.items():
        image["background"] = 1
        if plate == PLATES[2]:
            image["values"] = image["values"][image["values"] < 150]
    report, config = saved(images)
    for table in report["field_tables"].values():
        for entry in table["channel_provenance"]:
            entry["background"].update(status="not_established", level=None, blocks_used=0, reason="background_level_no_free_block")
    result = analyze_region_comparison(report, config, asked(list(dict.fromkeys(group for group, _ in images)), "positive_fraction"))
    assert result["brightness"]["basis"] == "as_recorded" and "all_units" in {own["found_from"] for own in result["positive"]["units"]}
    assert not any("stained" in text or "after a factor" in text for text in told(result, tmp_path))


def test_an_experiment_with_hardly_any_positive_nucleus_or_none_is_named(tmp_path):
    """The staining can have failed on that day. Over all plates nothing is rare: the others would hide it."""
    images = plates()
    for (group, plate), image in images.items():
        if plate == PLATES[2]:
            dark = image["values"][image["values"] < 150]
            image["values"] = np.append(dark, [4000.0, 5000, 6000]) if group == "Compound" else dark
    result = compared(images, "positive_fraction")
    note = next(note for note in result["notes"] if note["code"] == "few_positive")
    assert note["units"] == [PLATES[2]] and note["share"] == pytest.approx(3 / sum(image["values"].size for (_, plate), image in images.items() if plate == PLATES[2]))
    assert note["images"] == list(dict.fromkeys(row["field_id"] for row in result["nucleus_ledger"] if row["experimental_unit"] == PLATES[2] and row["positive"]))
    legend, methods = told(result, tmp_path / "few")
    assert f"Only {note['share']:.1%} of the nuclei of {PLATES[2]} were positive." in legend and "were positive." in methods
    images["Compound", PLATES[2]]["values"] = images["Compound", PLATES[2]]["values"][:-3]
    result = compared(images, "positive_fraction")
    note = next(note for note in result["notes"] if note["code"] == "few_positive")
    assert (note["units"], note["share"], note.get("images")) == ([PLATES[2]], 0, None)
    assert f"No nucleus of {PLATES[2]} was positive." in told(result, tmp_path / "none")[0]
    # Of a limit that the researcher set, and where both kinds are in every experiment, nothing is said.
    assert "few_positive" not in [note["code"] for note in compared(images, "positive_fraction", more={"shift": .1})["notes"]]
    assert noted(compared(plates(), "positive_fraction")) == []


def test_a_control_without_nuclei_is_said_and_one_that_lifts_a_limit_too(tmp_path):
    images = plates()
    report, config = saved(images)
    request = asked(list(dict.fromkeys(group for group, _ in images)), "positive_fraction")
    request["selection"]["positivity"]["negative_control"] = "2nd onyl"
    result = analyze_region_comparison(report, config, request)
    assert ("control_without_nuclei", ["2nd onyl"], []) in noted(result) and units(result) == units(analyze_region_comparison(report, config, asked(request["conditions"], "positive_fraction")))
    assert "The group 2nd onyl, named as the control without the first antibody, holds no nucleus with this stain and was not used." in told(result, tmp_path / "missing")[0]
    images.update({("2nd only", plate): {"values": np.random.default_rng(1).lognormal(np.log(2000), .4, 60).round(), "background": 500} for plate in PLATES})
    report, config = saved(images)
    request["selection"]["positivity"]["negative_control"] = "2nd only"
    result = analyze_region_comparison(report, config, request)
    assert {(own["found_from"], own["divided"]) for own in result["positive"]["units"]} == {("control", True)}
    assert "The limit is the upper end of the control without the first antibody." in told(result, tmp_path / "bright")[0]


def test_one_population_gives_no_share_until_the_researcher_sets_the_limit(tmp_path):
    """All nuclei positive, or none: the numbers look the same, so no percentage stands there as if it had been measured."""
    for dark in (True, False):
        images = {key: {**image, "values": np.array([value for value in image["values"] if (value < 150) == dark and (dark or value > 3500)] or [50.0 if dark else 4000.0])}
                  for key, image in plates().items()}
        with pytest.raises(ValueError, match="^positive_nuclei_not_divided$"):
            compared(images, "positive_fraction")
    agreed = compared(images, "positive_fraction", more={"shift": 0})  # the proposed limit, as the researcher's own
    assert "the limit is the choice of the researcher." in told(agreed, tmp_path / "agreed")[0]
    result = compared(images, "positive_fraction", more={"shift": -6.0})
    note = next(note for note in result["notes"] if note["code"] == "one_population")
    assert (note["units"], note["limit_from"]) == ([], "undivided") and min(units(result).values()) > .9
    legend, methods = told(result, tmp_path)
    assert "The nuclei of every experiment do not divide into two populations; the limit is the choice of the researcher." in legend and "times as far" not in legend
    assert "no share of positive nuclei is given until the researcher sets the limit" in methods


def test_a_control_without_the_first_antibody_is_used_and_is_no_group_of_the_figure(tmp_path):
    """Every nucleus of every group is positive. The control, a group of its own in each experiment, says so."""
    images = {key: {**image, "values": image["values"][image["values"] > 3500]} for key, image in plates().items()}
    groups = list(dict.fromkeys(group for group, _ in images))
    own = runs("EdU", *PLATES)
    for plate in PLATES:
        dark = np.concatenate(list(own[plate].values()))
        images["control-neg", plate] = {"values": dark[dark < 150].round(), "background": 500}
    report, config = saved(images)
    request = asked(groups, "positive_fraction")
    with pytest.raises(ValueError, match="positive_nuclei_not_divided"):
        analyze_region_comparison(report, config, request)
    request["selection"]["positivity"]["negative_control"] = "control-neg"
    result = analyze_region_comparison(report, config, request)
    assert set(units(result).values()) == {1.0} and {group for group, _ in units(result)} == set(groups) and result["spec"]["conditions"] == groups
    assert {(one["found_from"], one["divided"]) for one in result["positive"]["units"]} == {("control", False)}
    assert all("control-neg" not in one["conditions"] and one["nuclei"] == one["positive"] for one in result["positive"]["units"])
    dark = [row["positive"] for row in result["nucleus_ledger"] if row["condition"] == "control-neg"]
    assert len(dark) == sum(image["values"].size for (group, _), image in images.items() if group == "control-neg") and np.mean(dark) <= .06
    assert analyze_region_comparison(report, config, result["spec"])["positive"] == result["positive"]
    assert "The limit is the upper end of the control without the first antibody" in told(result, tmp_path)[0]
    with pytest.raises(ValidationError, match="region_comparison_condition_scope_mismatch"):
        analyze_region_comparison(report, config, {**request, "conditions": [*groups, "control-neg"]})


def test_animals_of_two_genotypes_have_one_limit_also_when_their_numbers_are_the_same():
    held = runs("EdU", *PLATES)
    groups = list(held[PLATES[0]])[:2]
    images = {(group, f"{number} of {group}"): {"values": held[plate][group].round(), "background": 500} for group in groups for number, plate in enumerate(PLATES)}
    report, config = saved(images)
    for field in config["field_snapshot"].values():
        name = field["metadata"]["experimental_unit"].split(" of ")[0]
        field["metadata"].update(pair=None, experimental_unit=name)
    result = analyze_region_comparison(report, config, asked(groups, "positive_fraction", unit="animal"))
    found = result["positive"]
    assert found["one_limit"] and len({own["limit"] for own in found["units"]}) == 1 and result["spec"]["design"]["kind"] == "independent"
    assert [(own["unit"], own["conditions"]) for own in found["units"]] == sorted((str(number), [group]) for group in groups for number in range(3))
    assert sum(own["nuclei"] for own in found["units"]) == sum(image["values"].size for image in images.values())


def test_an_image_without_nuclei_and_excluded_nuclei_are_counted_as_for_a_gate():
    images = {**plates(), ("DMSO", "empty"): {"values": [], "background": 500}}
    conditions = list(dict.fromkeys(group for group, _ in plates()))
    images = {(conditions[0] if key[0] == "DMSO" and key[1] == "empty" else key[0], key[1]): image for key, image in images.items()}
    report, config = saved(images)
    empty = next(fid for fid, field in config["field_snapshot"].items() if field["metadata"]["experimental_unit"] == "empty")
    config["field_snapshot"][empty]["metadata"].update(experimental_unit=PLATES[0], pair=PLATES[0])
    out = next(fid for fid, field in config["field_snapshot"].items() if field["metadata"] == {"condition": conditions[0], "experimental_unit": PLATES[0], "pair": PLATES[0]} and fid != empty)
    exclusion = {"field_id": out, "region_id": 1, "region_set_id": "nuclei", "reason": "out of focus"}
    report["exclusions"], config["exclusions"] = [exclusion], [exclusion]
    share, count = (analyze_region_comparison(report, config, asked(conditions, metric)) for metric in ("positive_fraction", "positive_count"))
    assert (out, 1) not in {(row["field_id"], row["region_id"]) for row in share["nucleus_ledger"]}
    row = next(row for row in share["source_fields"] if row["field_id"] == out)["field_summary"]
    assert (row["excluded_region_count"], row["evaluable_count"]) == (1, len(images[conditions[0], PLATES[0]]["values"]) - 1)
    # An image without a nucleus says nothing of a share, and holds no positive one.
    states = [{row["field_id"]: row["status"] for row in result["source_field_ledger"]}[empty] for result in (share, count)]
    assert states == ["no_selected_values", "selected"]


def test_only_a_comparison_3_judges_nuclei_together():
    selection = asked(["a", "b"], "positive_fraction")["selection"]
    with pytest.raises(ValidationError, match="positive_nuclei_comparison_3_required"):
        DescriptiveRequest.model_validate({"mode": "descriptive", "selection": selection})
    with pytest.raises(ValidationError, match="positive_nuclei_comparison_3_required"):
        RegionComparisonRequestV2.model_validate({
            "mode": "region-experimental-unit", "version": "2.0.0", "test": "welch-t", "selection": selection, "conditions": ["a", "b"],
            "design": {"kind": "independent", "confirmed": True, "unit_definition": "cultures"}, "missingness_confirmed": True,
            "comparison_family": {"family_id": "primary", "kind": "control", "control": "a", "contrasts": [["b", "a"]]},
            "acquisition_review": {"confirmed": True, "basis": "same-settings"}})


# --- Types of numbers ---

def test_an_8_bit_colour_is_one_wherever_it_is_kept_and_all_fractions_are_one_type():
    """A colour of 8 bits that lies in a file with one of 16 is kept as uint16, and fractions with 32 or 64 bits are the same numbers."""
    for ways in (({"dtype": np.uint8}, {"dtype": np.uint16, "bits": 8}), ({"dtype": np.float32}, {"dtype": np.float64})):
        images = days(lambda group, run, ways=ways: {**ways[run == "day 1"], "exposure": 20.0, "background": 10})
        report, config = saved(images)
        for field, image in zip(config["field_snapshot"].values(), images.values(), strict=True):
            if "bits" in image:
                field["image_info"]["recorded_bits"] = {"edu": image["bits"]}
        result = analyze_region_comparison(report, config, asked(["DMSO", "Drug"]))
        assert result["brightness"]["settings_left"] == [] and "without_mean" not in result["acquisition"] and result["comparisons"]


def test_every_day_has_a_limit_in_its_own_numbers():
    """The nuclei of three plates, of which one was saved with 8 bits: its limit is found from its own nuclei, and no plate borrows
    the number of another one."""
    def smaller(image):
        return {"values": (image["values"] / 300).round(), "background": 10, "dtype": np.uint8}
    images = plates()
    first = next(iter(PLATES))
    mixed = compared({key: smaller(image) if key[1] == first else image for key, image in images.items()}, "positive_fraction")
    alike = compared(images, "positive_fraction")
    assert mixed["comparisons"] and "without_mean" not in mixed["acquisition"] and not mixed["brightness"]["comparable"]
    limits = {own["unit"]: own for own in mixed["positive"]["units"]}
    assert limits[first]["divided"] and limits[first]["limit"] < 255 and all(
        own["limit"] == limits[own["unit"]]["limit"] for own in alike["positive"]["units"] if own["unit"] != first)
    assert units(mixed) == pytest.approx(units(alike), abs=.03)


def test_nuclei_with_saturated_pixels_are_judged_and_counted(tmp_path):
    """Their brightness is too low by an unknown amount, which can put them on the other side of a limit."""
    images = plates(lambda group, plate: {"exposure": 100.0})
    key = next(iter(images))
    images[key]["values"] = np.minimum(images[key]["values"] * 1000, 65535 - 500)
    cut = int((images[key]["values"] == 65535 - 500).sum())
    result = compared(images, "positive_fraction")
    assert cut and (result["selection"]["saturated_observations"], result["selection"]["saturated_fields"]) == (cut, 1)
    legend, methods = told(result, tmp_path)
    assert all(f"lie in {cut:,} of " in text and "regions (" in text and "These regions are included" in text for text in (legend, methods))
    assert "saturation" not in compared(plates(), "positive_fraction")["selection"]


def test_images_of_two_types_that_share_a_limit_are_not_compared():
    """One group of one plate was saved with 8 bits. The limit of the plate is found from all its nuclei, so it means nothing for the
    two other groups either."""
    images = plates()
    last, (first, *_) = list(dict.fromkeys(group for group, _ in images))[-1], PLATES
    image = images[last, first]
    images[last, first] = {"values": (image["values"] / 300).round(), "background": 10, "dtype": np.uint8}
    result = compared(images, "positive_fraction")
    assert result["comparisons"] == [] and result["omnibus"] is None and result["p_value"]["reason"] == "threshold_types_differ"
    assert result["acquisition"]["test_withheld"] == ["acquisition_value_types_differ"] and len(units(result)) == len(images)


# --- One colour under several IDs ---

def renamed(report, config, fid, new="ch02"):
    """The same image from a file that calls the stain otherwise: its table, its record and its description."""
    field, table = config["field_snapshot"][fid], report["field_tables"][fid]
    info = field["image_info"]
    for channel in (*info["channels"], *(item["channel"] for item in table["channel_provenance"])):
        channel["channel_id"] = new if channel["channel_id"] == "edu" else channel["channel_id"]
    for row in table["rows"]:
        row["channel_id"] = new if row["channel_id"] == "edu" else row["channel_id"]
    if record := info.get("acquisition"):
        record["channels"] = {new if cid == "edu" else cid: own for cid, own in record["channels"].items()}


@pytest.mark.parametrize("metric", ["mean", "integrated", "positive_fraction"])
def test_a_stain_with_another_id_in_one_image_is_read_there(metric, tmp_path):
    images = plates(lambda group, plate: {"settings": {"exposure_ms": 100.0, "scanned": False}})
    images["Compound", PLATES[0]].update(settings={"exposure_ms": 200.0, "scanned": False}, values=images["Compound", PLATES[0]]["values"] * 2)
    report, config = saved(images)
    request = asked(list(dict.fromkeys(group for group, _ in images)), metric)
    usual = analyze_region_comparison(report, config, request)
    fid = next(fid for fid, field in config["field_snapshot"].items() if field["metadata"]["condition"] == "Compound" and field["metadata"]["experimental_unit"] == PLATES[0])
    renamed(report, config, fid)
    result = analyze_region_comparison(report, config, request)
    assert units(result) == units(usual) and result["brightness"] == usual["brightness"] and result["positive"] == usual["positive"]
    assert result["selection"] == usual["selection"] and result["brightness"]["images"][fid]["factor"] == .5 and "other_stains" not in result
    now, before = ([line for line in told(own, tmp_path / name)[1].splitlines() if own["source_fingerprint"] not in line] for own, name in ((result, "now"), (usual, "usual")))
    assert now == before


# --- Results from before ---

def test_a_result_from_before_the_brightness_was_decided_is_calculated_as_it_was():
    """A comparison 3.0.0 of the first days was saved without any of this; an export has to find the same numbers (older_results.py)."""
    report, config = saved(days(lambda group, run: {"exposure": 200.0} if run == "day 2" else {}), version="1.1.0")
    now = analyze_region_comparison(report, config, asked(["DMSO", "Drug"]))
    for time in TIMES[:TIMES.index(BRIGHTNESS)]:
        with as_before(time):
            before = analyze_region_comparison(report, config, asked(["DMSO", "Drug"]))
        assert before["brightness"] is None and before["positive"] is None and "nucleus_ledger" not in before
        assert not any({"measured", "other_settings"} & row.keys() for name in ("plot_data", "unit_summary", "observation_ledger") for row in before[name])
        assert before["comparisons"] == now["comparisons"]
