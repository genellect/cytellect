"""Where a stain is measured in a region comparison 3.0.0 (experiment_comparison_place.py), on registered public images: FKHR-EGFP
of BBBC013, in the cytoplasm without the drug (well A01) and in the nucleus at its highest dose (A12). The quarters of a well
stand for its experiments. Positive nuclei by settings: the measured EdU of fixtures/public/positive-nuclei."""
import json
import math

import numpy as np
import pytest
from cytellect_analysis.background_level import background_levels
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.common_statistics_contracts import RegionAssociationRequest, RegionComparisonRequestV2
from cytellect_analysis.common_statistics_figures import render_common_statistics
from cytellect_analysis.descriptive_contracts import DescriptiveRequest
from cytellect_analysis.publication_figure import axis_title
from cytellect_analysis.region_measurement_v2 import RegionMeasurementSpecV3, measure_regions_versioned
from cytellect_analysis.region_policy import RawIntensityPolicy
from cytellect_analysis.regions import ObservedChannelSpec, RegionSetSpec
from pydantic import ValidationError
from test_experiment_comparison_brightness import RECIPE, asked, compared, noted, saved, units
from test_positive_nuclei_alike import mixed
from test_stain_ring import image, outlines

DRUG = {"A01": "Control", "A12": "Drug"}


def quarters(name="FKHR", *, version="1.4.0", settings=lambda well, run: {}):
    """A saved analysis of the four quarters of both wells, with all their nuclei."""
    policy, tables, snapshot = {"version": version, "mode": "raw_intensity"}, {}, {}
    stain = ObservedChannelSpec(channel_id="edu", label="GFP", stain=name, identity_source="filename")
    for well, group in DRUG.items():
        plane, labels = image(well)["gfp"], outlines(well)
        middle = [side // 2 for side in labels.shape]
        for run in range(4):
            part = tuple(slice(None, half) if place == 0 else slice(half, None) for place, half in zip(divmod(run, 2), middle, strict=True))
            fid = f"{well}-{run + 1}"
            table = measure_regions_versioned({"edu": np.ascontiguousarray(plane[part])}, np.ascontiguousarray(labels[part]), {}, RegionMeasurementSpecV3(
                measurement=RawIntensityPolicy(**policy), field_id=fid, analysis_revision_id="analysis_1", channels=(stain,),
                region_set=RegionSetSpec(region_set_id="nuclei", label="Nuclei", mask_revision_id=f"m_{fid}", source="manual")))
            tables[fid] = table.model_dump(mode="json")
            snapshot[fid] = {"metadata": {"condition": group, "experimental_unit": str(run + 1), "pair": str(run + 1)},
                             "image_info": {"shape": list(labels[part].shape), "calibration": None, "channels": [stain.model_dump(mode="json")],
                                            "acquisition": {"version": "acquisition-record/1.0.0", "channels": {"edu": settings(well, run)}}}}
    report = {"analysis_kind": "region-2d", "protocol_version": "3.0.0", "measurement": policy, "revision_id": "analysis_1", "recipe": RECIPE,
              "field_tables": tables, "field_failures": [], "excluded_failed_fields": [], "exclusions": []}
    return report, {"field_ids": list(snapshot), "field_snapshot": snapshot, "recipe": RECIPE, "measurement": policy, "backgrounds": {}, "exclusions": [],
                    "review_record": {"confirmed_at": 123.0}}


def compare(analysis, metric="mean", place=None, **more):
    """The comparison, calculated a second time from the request that it holds."""
    request = asked(["Control", "Drug"], metric, **more)
    if place is not None:
        own = request["selection"].get("positivity", request["selection"])
        own.update({"place": place}, **({"gate_protocol": "positive-nuclei/1.1.0"} if "positivity" in request["selection"] else {}))
    result = analyze_region_comparison(*analysis, request)
    assert analyze_region_comparison(*analysis, json.loads(json.dumps(result["spec"]))) == result
    return result


def told(result, folder):
    render_common_statistics(result, folder, formats=("svg",))
    return tuple((folder / name).read_text(encoding="utf-8") for name in ("figure-legend.md", "methods.md"))


def level_of(analysis, fid):
    """The background of a quarter by the definition: its own, or where less than 40% of it is free of cells that of the same quarter of
    the other well, if that one shows more and is darker."""
    found = {}
    for well in DRUG:
        record = analysis[0]["field_tables"][well + fid[3:]]["channel_provenance"][0]["background"]
        found[well] = record["level"], record["blocks_used"] / (record["block_count"] - record["uniform_block_count"])
    (own, free), (other, other_free) = found[fid[:3]], found[{"A01": "A12", "A12": "A01"}[fid[:3]]]
    return min(own, other) if free < .4 <= other_free else own


def of_unit(analysis, fid, *, ring):
    """The mean of an image by the definition: of every nucleus, with the pixels of its ring or without, above the background."""
    table = analysis[0]["field_tables"][fid]
    level = level_of(analysis, fid)
    rows = [(row["mean"], row["area_px"], row.get("ring_mean") or 0, row["ring_px"] if ring else 0) for row in table["rows"]]
    return np.mean([(mean * area + around * pixels) / (area + pixels) for mean, area, around, pixels in rows]) - level


def test_a_stain_around_the_nucleus_is_measured_with_the_ring(tmp_path):
    """The drug takes FKHR out of the cytoplasm. Of all nuclei together it is in the nucleus: those that have most hold it there. The
    researcher can choose the cell by one press, and a name that is not known leaves the choice to the pixels."""
    analysis = quarters()
    inside, cell = compare(analysis, place="nucleus"), compare(analysis, place="cell")
    assert (inside["place"]["place"], inside["place"]["found_from"]) == ("nucleus", "researcher") and (cell["place"]["place"], cell["place"]["found_from"]) == ("cell", "researcher")
    for result, ring in ((inside, False), (cell, True)):
        assert units(result) == {(DRUG[fid[:3]], fid[-1]): pytest.approx(of_unit(analysis, fid, ring=ring), rel=1e-12) for fid in analysis[0]["field_tables"]}
    automatic = compare(analysis, place="automatic")
    assert automatic["place"]["place"] == "nucleus" and automatic["place"]["found_from"] == "pixels" and units(automatic) == units(inside)
    legend, methods = told(cell, tmp_path / "cell")
    assert "FKHR was measured over each nucleus and a ring 0.5 to 3 µm around it, as the researcher chose." in legend
    assert "In 8 images without a recorded pixel size the middle nucleus was taken to be 12 µm wide." in methods and axis_title(cell)[0] == "Nuclear and perinuclear FKHR mean intensity"
    legend, methods = told(automatic, tmp_path / "automatic")
    assert "ring" not in legend and "The place of a stain (stain-place/1.0.0) is decided once for all images together" in methods


@pytest.mark.parametrize("asked_for", [("mean", "cell"), ("mean", "automatic"), ("log2_nucleus_over_ring", None), ("positive_fraction", "cell")])
def test_a_stain_with_another_id_in_some_images_is_measured_at_the_same_place(asked_for):
    """The rings, the backgrounds and the name of the stain are read under the ID that the colour has in every image."""
    metric, place = asked_for
    more = {"shift": 0.0} if metric == "positive_fraction" else {}
    first, second = quarters(), quarters()
    report, config = second
    for fid in ("A01-1", "A12-3"):
        report["field_tables"][fid] = json.loads(json.dumps(report["field_tables"][fid]).replace('"channel_id": "edu"', '"channel_id": "c2"'))
        info = config["field_snapshot"][fid]["image_info"]
        info["channels"][0]["channel_id"] = "c2"
        info["acquisition"]["channels"] = {"c2": info["acquisition"]["channels"]["edu"]}
    one, other = compare(first, metric, place, **more), compare(second, metric, place, **more)
    assert units(other) == units(one) and len(units(one)) == 8 and other.get("place") == one.get("place")
    judged = [[(row["field_id"], row["region_id"], row["positive"]) for row in result.get("nucleus_ledger", [])] for result in (one, other)]
    assert judged[0] == judged[1] and bool(judged[0]) == (metric == "positive_fraction")


def test_the_groups_do_not_enter_the_place():
    """The wells themselves differ in it. Whichever is called what, a comparison has one place for both."""
    analysis = quarters()
    first = compare(analysis, place="automatic")["place"]
    for own in analysis[1]["field_snapshot"].values():
        own["metadata"]["condition"] = {"Control": "Drug", "Drug": "Control"}[own["metadata"]["condition"]]
    assert compare(analysis, place="automatic")["place"] == first


def test_a_request_without_a_place_is_answered_as_before_there_were_rings():
    """Byte by byte, from tables with rings and without; and the nucleus stands in where no ring was measured."""
    with_rings, without = quarters(), quarters(version="1.3.0")
    now, before = compare(with_rings), compare(without)
    assert "place" not in now and "place" not in json.dumps(now["spec"])
    fields = ("unit_summary", "comparisons", "changes", "means", "brightness", "notes", "acquisition")
    assert {key: now[key] for key in fields} == {key: before[key] for key in fields}
    for place in ("automatic", "cell"):
        old = compare(without, place=place)
        assert old["place"] == {"version": "stain-place/1.0.0", "place": "nucleus", "found_from": "not_measured", "ratio": None, "read": 0, "nuclei": 0}
        assert units(old) == units(before)


def test_the_ratio_says_where_the_stain_went(tmp_path):
    analysis = quarters()
    result = compare(analysis, "log2_nucleus_over_ring")
    assert result["unit"] == "log2 ratio" and result["brightness"] is None and "place" not in result
    for fid, table in analysis[0]["field_tables"].items():
        level, rows = level_of(analysis, fid), table["rows"]
        own = [math.log2((row["mean"] - level) / (row.get("ring_mean") - level)) for row in rows if row.get("ring_mean") is not None and row["mean"] > level and row.get("ring_mean") > level]
        assert units(result)[DRUG[fid[:3]], fid[-1]] == pytest.approx(np.mean(own), rel=1e-12)
        assert sum(row["field_id"] == fid for row in result["missingness"]) == len(rows) - len(own)
    assert all(value < 0 if group == "Control" else value > 1 for (group, _), value in units(result).items())
    row, = result["comparisons"]
    assert row["change"]["kind"] == "times" and row["change"]["value"] > 3 and row["p_value"] < .01
    legend, methods = told(result, tmp_path)
    assert "The ratio is the mean FKHR brightness in a nucleus over that in a ring 0.5 to 3 µm around it, both above the background of their image." in legend
    assert "mean of the logarithms (log2)" in methods and "Nuclei without a ratio: " in methods and "raw original-pixel" not in methods
    assert axis_title(result) == ("FKHR nucleus/surroundings ratio", "log2")


def test_a_gain_cancels_out_in_the_ratio_and_another_pinhole_does_not():
    """In every experiment the drug was taken with another setting."""
    def reason(item, metric):
        return compare(quarters(settings=lambda well, run: {item: {"A01": 1.0, "A12": 2.0}[well]}), metric)["p_value"]["reason"]
    assert reason("gain", "mean") == "settings_differ" and reason("gain", "log2_nucleus_over_ring") is None
    assert reason("pinhole_um", "log2_nucleus_over_ring") == "settings_differ"


def test_images_without_rings_or_without_a_background_have_no_ratio():
    with pytest.raises(ValueError, match="no_valid_selected_measurements"):
        compare(quarters(version="1.3.0"), "log2_nucleus_over_ring")
    # Taken in another way than the others of its experiment, whose background it cannot have.
    report, config = quarters(settings=lambda well, run: {"gain": 2.0 if (well, run) == ("A01", 0) else 1.0})
    record = report["field_tables"]["A01-1"]["channel_provenance"][0]["background"]
    # An image that is full of cells: what background_level.py says of outlines that leave no place free.
    full = background_levels({"edu": image()["gfp"][:64, :64]}, np.ones((64, 64), np.uint32))["edu"]
    assert full.level is None
    empty = measure_regions_versioned({"edu": image()["gfp"][:64, :64]}, np.ones((64, 64), np.uint32), {}, RegionMeasurementSpecV3(
        measurement=RawIntensityPolicy(version="1.4.0", mode="raw_intensity"), field_id="x", analysis_revision_id="r",
        channels=(ObservedChannelSpec(channel_id="edu", label="GFP", identity_source="unresolved"),),
        region_set=RegionSetSpec(region_set_id="nuclei", label="Nuclei", mask_revision_id="m", source="manual"))).model_dump(mode="json")["channel_provenance"][0]["background"]
    record.clear()
    record.update(empty)
    result = compare((report, config), "log2_nucleus_over_ring")
    assert ("Control", "1") not in units(result) and len(units(result)) == 7
    assert {row["reason"] for row in result["missingness"] if row["field_id"] == "A01-1"} <= {"background_not_established", "no_ring"}


def test_positive_cells_are_judged_where_the_stain_is(tmp_path):
    """By the brightness over the nucleus and its ring; the ledger holds the values that were judged."""
    analysis = quarters()
    with pytest.raises(ValueError, match="positive_nuclei_not_divided"):
        compare(analysis, "positive_fraction", "cell")  # nothing tells which are positive, until the researcher sets the limit
    result = compare(analysis, "positive_fraction", "cell", shift=0.0)
    assert result["positive"]["version"] == "positive-nuclei/1.1.0" and result["place"]["place"] == "cell"
    row = next(own for own in result["nucleus_ledger"] if own["field_id"] == "A12-1")
    table = analysis[0]["field_tables"]["A12-1"]
    own = next(own for own in table["rows"] if own["region_id"] == row["region_id"])
    whole = (own["mean"] * own["area_px"] + (own.get("ring_mean") or 0) * own["ring_px"]) / (own["area_px"] + own["ring_px"])
    assert row["measured"] == pytest.approx(whole) and row["brightness"] == pytest.approx(whole - level_of(analysis, "A12-1"))
    assert all(own["positive"] == (own["brightness"] > own["limit"]) for own in result["nucleus_ledger"])
    legend, methods = told(result, tmp_path)
    assert "A cell was positive when the mean FKHR brightness of its nucleus and the ring around it was above a limit" in legend
    assert "the brightness over every nucleus and its ring" in methods and axis_title(result)[0] == "FKHR-positive cells"


def alike(images, **more):
    """The comparison with a limit for every setting. An image of the experiment "1 dim" is one of the experiment "1"."""
    request = asked(list(dict.fromkeys(group for group, _ in images)), "positive_fraction")
    request["selection"]["positivity"].update(gate_protocol="positive-nuclei/1.1.0", **more)
    report, config = saved(images)
    for own in config["field_snapshot"].values():
        run = own["metadata"]["pair"].split()[0]
        own["metadata"].update(experimental_unit=run, pair=run)
    return analyze_region_comparison(report, config, request)


def test_images_that_were_taken_alike_have_the_limits_of_1_0_0():
    images = {(group, run): {"values": mixed("EdU", part, 200, seed)} for seed, run in enumerate("123") for group, part in (("Control", .4), ("Drug", .1))}
    earlier, now = compared(images, "positive_fraction"), alike(images)
    assert [{key: value for key, value in own.items() if key != "settings"} for own in now["positive"]["units"]] == earlier["positive"]["units"]
    for key in ("nucleus_ledger", "unit_summary", "comparisons", "notes"):
        assert now[key] == earlier[key], key


def test_every_setting_has_a_limit_of_its_own_and_the_ledger_names_it(tmp_path):
    """In every experiment both groups have an image with a tenth of the laser: one limit for both images hides its nuclei."""
    images, parts = {}, {}
    for seed, run in enumerate("123"):
        for group, part in (("Control", .4 - .03 * seed), ("Drug", .1 + .02 * seed)):
            parts[group, run] = part
            for dim in (False, True):
                images[group, f"{run} dim" if dim else run] = {"values": mixed("EdU", part, 200, seed) / (10 if dim else 1), "settings": {"light_power": .2 if dim else 2.0, "scanned": True}}
    result = alike(images)
    found = {(own["unit"], own["settings"]): own["limit"] for own in result["positive"]["units"]}
    assert list(found) == [(run, settings) for run in "123" for settings in (0, 1)] and all(own["divided"] for own in result["positive"]["units"])
    assert units(result) == {key: pytest.approx(part, abs=.02) for key, part in parts.items()}
    assert len(result["nucleus_ledger"]) == 2400 and {(own["experimental_unit"], own["limit"]) for own in result["nucleus_ledger"]} == {(unit, value) for (unit, _), value in found.items()}
    legend, methods = told(result, tmp_path)
    assert "a limit found for each experiment and each of the 2 settings of the microscope that its images were taken with (" in legend and "1, settings 2: " in methods
    assert result["p_value"]["shown"] and [code for code, *_ in noted(result) if code.startswith("settings")] == []


def test_a_limit_without_another_experiment_of_its_settings_is_said_to_be_unconfirmed(tmp_path):
    """Three experiments, one of them taken with another gain: the others confirm each other, and not that one. Hardly any positive
    nucleus in it is named as well."""
    images = {(group, run): {"values": mixed("EdU", .03 if run == "3" else part, 300, seed), "settings": {"gain": 60.0 if run == "3" else 50.0, "scanned": True}}
              for seed, run in enumerate("123") for group, part in (("Control", .4), ("Drug", .2))}
    result = alike(images)
    assert [(own["unit"], own["settings"]) for own in result["positive"]["units"]] == [("1", 0), ("2", 0), ("3", 1)]
    assert [note["code"] for note in result["notes"]][:2] == ["limit_unconfirmed", "few_positive"]
    assert next(note for note in result["notes"] if note["code"] == "few_positive")["units"] == ["3"]
    legend = told(result, tmp_path)[0]
    assert "1 of these 3 limits is confirmed by no other experiment that was taken with the same settings." in legend and "Only 3.0% of the nuclei of 3 were positive." in legend
    same = alike({key: {**image, "settings": {"gain": 50.0, "scanned": True}} for key, image in images.items()})
    assert "limit_unconfirmed" not in [note["code"] for note in same["notes"]]


def test_a_group_whose_settings_are_its_own_has_no_p_value():
    """All of its nuclei are positive, and nothing in them says so: no share is given. Where the researcher leaves the slider at its
    start, they are taken for the negative ones, and no P value is made of it."""
    images = {(group, run): {"values": mixed("EdU", part, 200, seed), "settings": {"gain": gain, "scanned": True}}
              for seed, run in enumerate("123") for group, part, gain in (("Control", .05, 50.0), ("Drug", 1.0, 60.0))}
    with pytest.raises(ValueError, match="positive_nuclei_not_divided"):
        alike(images)
    result = alike(images, shift=0.0)
    assert units(result)["Drug", "1"] < .2 and result["comparisons"] == [] and result["p_value"] == {"shown": False, "reason": "settings_differ", "from_two": False}


def test_only_a_comparison_3_knows_a_place():
    mean = {"source": "region", "region_set_id": "nuclei", "channel_id": "edu", "metric": "mean"}
    for own in ({**mean, "place": "automatic"}, {**mean, "metric": "log2_nucleus_over_ring"}):
        with pytest.raises(ValidationError, match="stain_place_comparison_3_required"):
            DescriptiveRequest.model_validate({"mode": "descriptive", "selection": own})
        for model in (RegionComparisonRequestV2, RegionAssociationRequest):
            with pytest.raises(ValidationError):
                model.model_validate({"selection": own, "x_selection": own, "y_selection": own})
    for wrong in ({**mean, "metric": "median", "place": "cell"}, {**mean, "region_set_id": "cells", "place": "cell"}):
        with pytest.raises(ValidationError, match="stain_place_nuclear_mean_only"):
            asked_of = asked(["A", "B"])
            asked_of["selection"] = wrong
            from cytellect_analysis.common_statistics_contracts import RegionComparisonRequestV3
            RegionComparisonRequestV3.model_validate(asked_of)
