"""The brightness of a stain and the positive nuclei in a region comparison 3.0.0 (experiment_comparison_brightness.py and
experiment_comparison_positive.py).

Single labelled pixels hold the values: 合成の最小の数値, no image is imitated. The brightnesses of the nuclei that are judged
were measured in public images (fixtures/public/positive-nuclei)."""
import json
import math
import re

import numpy as np
import pytest
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.common_statistics_contracts import (
    RegionComparisonRequestV2,
    RegionComparisonRequestV3,
)
from cytellect_analysis.common_statistics_figures import render_common_statistics
from cytellect_analysis.descriptive_contracts import DescriptiveRequest
from cytellect_analysis.positive_nuclei import decide_positive
from cytellect_analysis.region_measurement_v2 import RegionMeasurementSpecV3, measure_regions_versioned
from cytellect_analysis.region_policy import RawIntensityPolicy
from cytellect_analysis.regions import ObservedChannelSpec, RegionSetSpec
from pydantic import ValidationError
from test_positive_nuclei import PLATES, runs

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
                                        "reading": image.get("reading")}}
    report = {"analysis_kind": "region-2d", "protocol_version": "3.0.0", "measurement": policy, "revision_id": "analysis_1", "recipe": RECIPE,
              "field_tables": tables, "field_failures": [], "excluded_failed_fields": [], "exclusions": []}
    return report, {"field_ids": list(snapshot), "field_snapshot": snapshot, "recipe": RECIPE, "measurement": policy, "backgrounds": {}, "exclusions": [],
                    "review_record": {"confirmed_at": 123.0}}


def asked(conditions, metric="mean", **more):
    selection = ({"source": "field-summary", "region_set_id": "nuclei", "metric": metric,
                  "positivity": {"gate_protocol": "positive-nuclei/1.0.0", "channel_id": "edu", "shift": more.pop("shift", 0)}} if metric.startswith("positive_")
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
    return {"values": np.array(brightness) * exposure / 100, "background": 100, "settings": {"exposure_ms": exposure}, **more}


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
    # The exposure is not made up for: it is one of the settings. That of day 2 is the same for both groups.
    assert noted(result) == [("settings_differ_in_units", ["Drug"], ["day 3"])]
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
    assert numbers_on_the_axis(tmp_path)[0] == "0" and "confidence interval of the mean of experiments, drawn from 0% to 100%; they also hold" in legend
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


def test_numbers_of_other_bits_and_pictures_for_looking_at_are_named():
    images = days(lambda group, run: {"dtype": np.uint8, "exposure": 50.0, "background": 10} if run == "day 1" else {})
    # Within a day both groups are of one kind; values of days of their own have no common unit.
    assert compared(images)["p_value"]["shown"]
    mixed = compared(images, places={"pair": None})
    assert mixed["p_value"]["reason"] == "storage_differs" and noted(mixed)[0] == ("storage_differs", ["Drug"], [])
    pictures = compared(days(lambda group, run: {"reading": {"format": "JPEG", "reader": "Pillow", "colours": [{"channel_id": "edu"}]}, "exposure": 100.0}))
    assert [(note["code"], note["fields"]) for note in pictures["notes"]] == [("exported_pictures", 6)] and pictures["p_value"]["shown"]


def test_the_background_is_not_asked_for():
    for metric in ("mean_corrected", "integrated_corrected"):
        with pytest.raises(ValidationError, match="comparison_brightness_named_by_its_measure"):
            RegionComparisonRequestV3.model_validate(asked(["DMSO", "Drug"], metric))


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
    here, higher = (compared(images, "positive_count", more={"shift": shift}) for shift in (0, 1.0))
    for before, after in zip(here["positive"]["units"], higher["positive"]["units"], strict=True):
        assert after["found"] == before["found"] == pytest.approx(before["limit"], rel=1e-3) and after["limit"] == pytest.approx(2 * before["limit"], rel=2e-3)
        assert after["positive"] < before["positive"] and after["counts"] == before["counts"]
    assert here["positive"]["axis"] == higher["positive"]["axis"]
    assert all(value == sum(row["positive"] for row in higher["nucleus_ledger"] if (row["condition"], row["experimental_unit"]) == key)
               for key, value in units(higher).items())


def test_another_exposure_and_other_bits_of_one_plate_change_nothing_and_are_not_said():
    """Every plate has its own limit. Within a plate the groups have to be taken alike, as for a brightness."""
    alike = compared(plates(), "positive_fraction")
    images = plates(lambda group, plate: {"settings": {"exposure_ms": 100.0 if plate == PLATES[0] else 400.0, "gain": 2.0 if plate == PLATES[1] else 1.0}})
    for (_, plate), image in images.items():
        if plate != PLATES[0]:
            image["values"] = image["values"] * 4
    result = compared(images, "positive_fraction", dtype=np.uint32)
    assert units(result) == units(alike) and noted(result) == [] and result["p_value"]["shown"]
    group = result["spec"]["conditions"][1]
    images[group, PLATES[2]]["settings"] = {"exposure_ms": 400.0, "gain": 2.0}
    result = compared(images, "positive_fraction", dtype=np.uint32)
    assert noted(result) == [("settings_differ_in_units", [group], [PLATES[2]])]
    assert {row["experimental_unit"] for row in result["unit_summary"] if row["other_settings"]} == {PLATES[2]}


def test_nuclei_that_do_not_divide_are_said_and_take_the_limit_of_the_others(tmp_path):
    images = plates()
    for (_, plate), image in images.items():
        if plate == PLATES[2]:  # only its negative nuclei
            image["values"] = image["values"][image["values"] < 150]
    result = compared(images, "positive_fraction")
    note = result["notes"][0]
    assert (note["code"], note["units"], note["limit_from"]) == ("one_population", [PLATES[2]], "other_units")
    assert f"The nuclei of {PLATES[2]} do not divide into two populations; the limit is that of the other experiments." in told(result, tmp_path)[0]
    # In no plate: the upper end of the negative nuclei, and the line names no plate because it holds for all.
    images = {key: {**image, "values": image["values"][image["values"] < 150]} for key, image in images.items()}
    note = compared(images, "positive_fraction")["notes"][0]
    assert (note["code"], note["units"], note["limit_from"]) == ("one_population", [], "negatives")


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


def test_brightness_and_positive_nuclei_are_read_in_the_stain_whatever_its_channel_is_called():
    """On the second day the stain has another ID; the third image of the drug holds another stain under the ID of the first day. One report is
    read for several measures, as the live comparison does it, and gives the same as each alone."""
    from cytellect_analysis.descriptive import ReportOfSeveral

    whole = {(group, plate): image for (group, plate), image in plates().items()}
    groups = list(dict.fromkeys(group for group, _ in whole))
    report, config = saved(whole)
    fids = list(config["field_snapshot"])
    names = {fid: key for fid, key in zip(fids, whole, strict=True)}
    second, other = [fid for fid in fids if names[fid][1] == names[fids[1]][1]], next(fid for fid in reversed(fids) if names[fid][0] == groups[-1] and names[fid][1] != names[fids[1]][1])
    before = {metric: analyze_region_comparison(report, config, asked(groups, metric)) for metric in ("mean", "integrated", "positive_fraction")}

    def renamed(fid, **more):
        table, info = report["field_tables"][fid], config["field_snapshot"][fid]["image_info"]
        for channel in (table["channel_provenance"][0]["channel"], info["channels"][0]):
            channel.update(more)
        info["acquisition"]["channels"] = {more.get("channel_id", "edu"): next(iter(info["acquisition"]["channels"].values()))}
        for row in table["rows"]:
            row["channel_id"] = more.get("channel_id", "edu")
    for fid in second:
        renamed(fid, channel_id="far_red")
    several = ReportOfSeveral(report)
    for metric, result in before.items():
        for source in (report, several):
            again = analyze_region_comparison(source, config, asked(groups, metric))
            assert [(row["value"], row["observations"]) for row in again["unit_summary"]] == [(row["value"], row["observations"]) for row in result["unit_summary"]], metric
            assert [row["p_value"] for row in again["comparisons"]] == [row["p_value"] for row in result["comparisons"]] and "other_stains" not in again
    renamed(other, stain="NPM1", label="NPM1")
    several = ReportOfSeveral(report)
    for metric in before:
        alone, shared = (json.loads(json.dumps(analyze_region_comparison(source, config, asked(groups, metric)))) for source in (report, several))
        assert alone == shared and [row["field_ids"] for row in alone.get("other_stains", [])] == [[other]], metric
