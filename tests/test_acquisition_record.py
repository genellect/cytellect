"""Acquisition records read from files instead of asked for (genellect/cytellect#337)."""
import copy

import numpy as np
import pytest
from cytellect_analysis.acquisition_record import (
    AcquisitionRecord,
    compare_settings,
    dates_disjoint,
    light_on,
    pixel_sizes,
    record_from_ome,
    scanned_by,
)
from cytellect_analysis.common_statistics import analyze_region_association, analyze_region_comparison
from cytellect_analysis.common_statistics_contracts import RegionAssociationRequest, RegionComparisonRequestV2
from cytellect_analysis.common_statistics_figures import common_statistics_methods, render_common_statistics
from cytellect_analysis.recalibration import recalibrated_report
from cytellect_analysis.regions import Calibration2D
from cytellect_analysis.untested import untested_reason
from defusedxml import ElementTree
from pydantic import ValidationError
from test_common_statistics import association_request, request_v2
from test_region_comparison import comparison_fixture, comparison_request

# The structure of the registered public ActD files (Zenodo 6643470): exposure per plane, binning per channel, gain only
# on the instrument's detector, the date in UTC.
OME = """<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2015-01">
<Instrument ID="Instrument:0"><Detector Model="ORCA-Fusion" Gain="0" ID="Detector:0"/>
<Objective LensNA="1.4" NominalMagnification="40" ID="Objective:0"/></Instrument>
<Image ID="Image:0"><AcquisitionDate>{date}</AcquisitionDate><ObjectiveSettings ID="Objective:0"/>
<Pixels SizeC="2"><Channel Name="FITC"><DetectorSettings ID="Detector:0" Binning="1x1"/></Channel>
<Channel Name="DAPI"><DetectorSettings ID="Detector:0" Binning="1x1"/></Channel>
<Plane TheC="0" ExposureTime="{exposure}" ExposureTimeUnit="{unit}"/><Plane TheC="1" ExposureTime="5.007" ExposureTimeUnit="ms"/>
</Pixels></Image></OME>"""


def read(exposure="999.992", unit="ms", date="2021-12-01T23:26:09Z"):
    return record_from_ome(ElementTree.fromstring(OME.format(exposure=exposure, unit=unit, date=date)), ["c1", "c2"])


def test_a_file_record_is_read_as_written_and_nothing_is_filled_in():
    record = read()
    # The date is the one the file writes, without a time zone conversion.
    assert record.acquired_on == "2021-12-01"
    assert (record.objective_na, record.objective_magnification) == (1.4, 40)
    assert record.channels["c1"].model_dump() == {"exposure_ms": 999.992, "gain": None, "binning": "1x1", "detector": "ORCA-Fusion"}
    assert read("0.5", "s").channels["c1"].exposure_ms == 500
    # OME writes seconds when no unit is given; an unknown unit, a zero or a broken number is no exposure.
    for exposure, unit in (("1", "tick"), ("0", "ms"), ("x", "ms"), ("nan", "ms")):
        assert read(exposure, unit).channels["c1"].exposure_ms is None
    assert read(date="2021-13-41").acquired_on is None
    empty = record_from_ome(ElementTree.fromstring("<OME><Image><Pixels/></Image></OME>"), ["c1"])
    assert empty == AcquisitionRecord(channels={"c1": {}})


def test_settings_that_are_not_described_for_each_channel_are_nobodys():
    """OME lets channels go undescribed: the one that is described need not be the first."""
    text, lines = OME.format(exposure="1000", unit="ms", date="2021-12-01"), OME.split("\n")
    first, second = lines[4].removeprefix('<Pixels SizeC="2">'), lines[5]
    one = record_from_ome(ElementTree.fromstring(text.replace(first, "")), ["c1", "c2"])
    more = record_from_ome(ElementTree.fromstring(text.replace(second, second * 2)), ["c1", "c2"])
    for record in (one, more):
        assert {name: (channel.binning, channel.detector) for name, channel in record.channels.items()} == {"c1": (None, None), "c2": (None, None)}
        assert (record.channels["c1"].exposure_ms, record.channels["c2"].exposure_ms) == (1000, 5.007)  # Each names its channel.


# A scanned image as OME describes it, with the time of the whole image where an exposure would stand.
SCANNED = """<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Instrument ID="Instrument:0"><Detector ID="Detector:0"/></Instrument>
<Image ID="Image:0"><Pixels SizeC="1"><Channel AcquisitionMode="LaserScanningConfocalMicroscopy" PinholeSize="95.5" PinholeSizeUnit="µm" EmissionWavelength="519">
<LightSourceSettings ID="LightSource:0" Attenuation="0.9" Wavelength="405"/><LightSourceSettings ID="LightSource:1" Attenuation="{kept}" Wavelength="488"/>
<DetectorSettings ID="Detector:0" Voltage="{voltage}"/></Channel><Plane TheC="0" ExposureTime="{time}" ExposureTimeUnit="ms"/></Pixels></Image></OME>"""


def scan(kept=0.75, voltage=738, time=1000):
    return record_from_ome(ElementTree.fromstring(SCANNED.format(kept=kept, voltage=voltage, time=time)), ["c1"]).model_dump(mode="json")


def test_a_scanned_image_has_a_gain_a_laser_and_a_pinhole_and_no_exposure():
    assert scan()["channels"]["c1"] == {
        "exposure_ms": None, "gain": 738, "binning": None, "detector": None, "light_power": 25, "pinhole_um": 95.5, "scanned": True,
        "before": {"exposure_ms": 1000, "gain": None, "binning": None, "detector": None}}
    # A record without what is read since then keeps its bytes.
    assert list(AcquisitionRecord(channels={"c1": {"exposure_ms": 5}}).model_dump()["channels"]["c1"]) == ["exposure_ms", "gain", "binning", "detector"]


def test_scanned_images_are_compared_by_what_their_light_depends_on():
    def found(*records):
        return compare_settings({f"f{index}": {"acquisition": record} for index, record in enumerate(records)}, ["c1"])
    # The time of the image is no setting: twice the lines take twice as long.
    same = found(scan(), scan(time=2000))
    assert (same["state"], same["recorded_field_ids"]) == ("same", ["f0", "f1"])
    other = found(scan(), scan(kept=0.5), scan(voltage=600))
    assert other["state"] == "different" and [(row["item"], [value["value"] for value in row["values"]]) for row in other["differences"]] == [
        ("gain", [600, 738]), ("light_power", [25, 50])]
    # Half a percent more voltage is three percent more signal. What a microscope writes for the 650 V that were set is not.
    assert found(scan(voltage=650), scan(voltage=653.5))["state"] == "different" and found(scan(voltage=650.006), scan(voltage=649.986))["state"] == "same"
    # Whether an image was scanned was not recorded before: what was the same setting then is the same when it is replayed.
    earlier = [{"channels": {"c1": {"exposure_ms": None, "gain": gain, "binning": None, "detector": None}}} for gain in (650, 653.5)]
    assert found(*earlier)["differences"] == []
    camera = {**scan(), "channels": {"c1": {"exposure_ms": 100, "gain": 738, "scanned": False}}}
    assert ("scanned", [False, True]) in [(row["item"], [value["value"] for value in row["values"]]) for row in found(scan(), camera)["differences"]]


@pytest.mark.parametrize(("kind", "scanned"), [
    ("LaserScanningConfocalMicroscopy", True), ("LSM", True), ("MultiPhotonMicroscopy", True), ("Widefield Fluorescence, Laser Scan Confocal", True),
    ("Brightfield, Laser Scan Confocal", True), ("WideField", False), ("Widefield Fluorescence, Spinning Disk Confocal", False), ("SlitScanConfocal", False),
    ("SPIM", False), ("Brightfield", None), ("Other", None), ("", None), (None, None)])
def test_the_kind_of_microscope_by_its_name(kind, scanned):
    assert scanned_by(kind) is scanned


@pytest.mark.parametrize(("lines", "seen", "power"), [
    ({405: 5}, None, 5), ({405: 5, 561: 2}, 580, 2), ({405: 5, 561: 2}, 460, 5), ({405: 5, 561: 2}, None, None), ({}, 500, None)])
def test_the_line_that_lit_a_colour(lines, seen, power):
    """Of several it is the longest one below the light that the detector sees."""
    assert light_on(lines, seen) == power


def infos(*exposures, date="2021-12-01"):
    return {f"f{index}": {"acquisition": None if value is None else read(value, date=date).model_dump(mode="json")}
            for index, value in enumerate(exposures)}


def test_settings_are_same_different_partial_or_absent():
    # A camera's own rounding (999.992 ms against 1000 ms) is the same setting.
    same = compare_settings(infos("999.992", "1000"), ["c1"])
    assert (same["state"], same["field_count"], same["differences"]) == ("same", 2, [])
    different = compare_settings(infos("1000", "500", "1000"), ["c1"])
    assert different["state"] == "different"
    assert different["differences"] == [{"item": "exposure_ms", "channel_id": "c1", "values": [
        {"value": 500.0, "field_ids": ["f1"]}, {"value": 1000.0, "field_ids": ["f0", "f2"]}]}]
    # The other channel was exposed alike: only the stain that differs is affected.
    assert compare_settings(infos("1000", "500"), ["c2"])["state"] == "same"
    partial = compare_settings(infos("1000", None), ["c1"])
    assert (partial["state"], partial["recorded_field_ids"]) == ("partial", ["f0"])
    assert compare_settings(infos(None, None), ["c1"])["state"] == "absent"
    # A known difference is told although another field records nothing.
    assert compare_settings(infos("1000", "500", None), ["c1"])["state"] == "different"
    # An objective alone does not show that the exposures agree.
    unexposed = infos("x", "x")
    assert compare_settings(unexposed, ["c1"])["state"] == "partial"


def test_pixel_sizes_and_dates():
    size = {"pixel_size_x_um": .1625, "pixel_size_y_um": .1625}
    close = {"pixel_size_x_um": .16250000000000006, "pixel_size_y_um": .1625}
    assert pixel_sizes({"a": {"calibration": size}, "b": {"calibration": close}})["state"] == "same"
    assert pixel_sizes({"a": {"calibration": size}, "b": {"calibration": {**size, "pixel_size_y_um": .2}}})["state"] == "different"
    assert pixel_sizes({"a": {"calibration": size}, "b": {}})["state"] == "partial"
    assert pixel_sizes({"a": {}, "b": {"calibration": None}})["state"] == "absent"
    assert dates_disjoint(["2021-12-01"], ["2021-12-02", None])
    assert not dates_disjoint(["2021-12-01", "2021-12-02"], ["2021-12-02"])
    assert not dates_disjoint([None], ["2021-12-02"])


def recorded(*, runs="separate", test="welch-t", metric="mean_corrected", paired=False):
    raw = comparison_request(paired=paired, metric=metric).model_dump(mode="json")
    design = {key: value for key, value in raw["design"].items() if key != "confirmed"}
    raw.pop("missingness_confirmed")
    return RegionComparisonRequestV2.model_validate({
        **raw, "version": "2.1.0", "test": test, "design": {**design, "runs": runs}, "estimates": "comparison-estimates/1.0.0",
        "acquisition_review": {"basis": "file-records"}})


def with_records(exposures, dates=None):
    """The fixture's fields with a record each (its first channel is `actin`)."""
    report, config = comparison_fixture((("A", [1, 2, 4]), ("B", [4, 6, 9])))
    for index, (fid, field) in enumerate(sorted(config["field_snapshot"].items())):
        exposure = exposures[index] if isinstance(exposures, list) else exposures
        record = None if exposure is None else {
            "version": "acquisition-record/1.0.0", "acquired_on": (dates or {}).get(fid[0], "2021-12-01"), "objective_na": None,
            "objective_magnification": None, "channels": {"actin": {"exposure_ms": exposure, "gain": None, "binning": None, "detector": None}}}
        field["image_info"]["acquisition"] = record
        field["metadata"]["acquisition_date"] = None
    return report, config


def paired_days(*channels):
    """Three days that hold both groups, each with how its images were taken."""
    report, config = with_records(1000.0)
    for fid, field in config["field_snapshot"].items():
        field["image_info"]["acquisition"]["channels"]["actin"] = channels[int(fid[1:])]
        field["metadata"]["pair"] = f"r{fid[1:]}"
    return report, config


def test_settings_that_are_read_since_take_no_p_value_from_a_comparison_2():
    """Comparisons 2.x have none when any setting differs, also between days that hold both groups. They keep to what they knew."""
    request, plain = recorded(paired=True, test="paired-t"), {"exposure_ms": None, "gain": 700.0, "binning": None, "detector": None}
    usual = analyze_region_comparison(*paired_days(plain, plain, plain), request)
    assert usual["acquisition"]["test_withheld"] == [] and usual["comparisons"][0]["p_value"] == pytest.approx(.0202, abs=1e-4)
    laser = [{**plain, "light_power": power, "pinhole_um": 60.0 + power, "scanned": True} for power in (2.0, 2.0, 2.5)]
    # A Nikon file: 1 stood for the voltage, and the time of the image for an exposure. One of the days was imported before.
    before = {"exposure_ms": 1000.0, "gain": 1.0, "binning": None, "detector": None}
    nikon = [{**plain, "gain": gain, "scanned": True, "before": before} for gain in (103.0, 90.0)]
    lsm = [{**plain, "gain": gain, "scanned": True, "before": dict.fromkeys(before)} for gain in (849.0, 660.0, 849.0)]
    for channels, same in ((laser, True), ([*nikon, before], None), (lsm, None)):
        found = analyze_region_comparison(*paired_days(*channels), request)
        assert found["comparisons"] == usual["comparisons"] and found["acquisition"]["test_withheld"] == [] and found["acquisition"]["settings"]["differences"] == []
        assert not same or found["acquisition"] == usual["acquisition"]
    # A comparison 3.0.0 weighs all of them.
    infos = {str(index): {"acquisition": {"channels": {"actin": own}}} for index, own in enumerate(laser)}
    assert [row["item"] for row in compare_settings(infos, ["actin"])["differences"]] == ["light_power"] and compare_settings(infos, ["actin"], before=True)["differences"] == []


def test_same_records_are_tested_without_any_statement_or_typed_date():
    report, config = with_records(1000.0)
    request = recorded()
    assert "confirmed" not in str(request.model_dump(mode="json"))
    result = analyze_region_comparison(report, config, request)
    assert result["acquisition"]["settings"]["state"] == "same" and result["acquisition"]["test_withheld"] == []
    assert result["comparisons"][0]["p_value"] is not None
    assert set(result["acquisition"]["field_batches"].values()) == {"2021-12-01"}
    # The same numbers as the earlier request, which stated what nobody had checked.
    for field in config["field_snapshot"].values():
        field["metadata"]["acquisition_date"] = "2021-12-01"
    earlier = analyze_region_comparison(report, config, request_v2(test="welch-t", estimates="comparison-estimates/1.0.0"))
    assert earlier["comparisons"] == result["comparisons"] and earlier["estimates"] == result["estimates"]
    assert "acquisition_comparability_user_confirmed_not_machine_verified" not in result["warnings"]


def test_a_different_exposure_withholds_the_p_value_of_the_intensity_only():
    report, config = with_records([1000.0, 1000.0, 1000.0, 1000.0, 500.0, 1000.0])
    intensity = analyze_region_comparison(report, config, recorded())
    assert intensity["acquisition"]["test_withheld"] == ["acquisition_settings_differ"]
    assert intensity["acquisition"]["settings"]["differences"][0]["values"][0] == {"value": 500.0, "field_ids": ["B1"]}
    assert intensity["spec"]["test"] == "none" and intensity["comparisons"] == []
    # The means and the values stay.
    assert [row["mean"] for row in intensity["means"]] == [pytest.approx(7 / 3), pytest.approx(19 / 3)]
    assert intensity["estimates"]["difference"]["estimate"] is None
    area = analyze_region_comparison(report, config, recorded(metric="area_px", test="none"))
    assert area["acquisition"]["test_withheld"] == [] and area["acquisition"]["settings"] is None
    # The area is tested: the fixture's regions all have one size, which only a test refuses.
    with pytest.raises(ValueError, match="comparison_not_estimable"):
        analyze_region_comparison(report, config, recorded(metric="area_px"))
    # A stored result is described again alike (an export recomputes it from its own request).
    assert analyze_region_comparison(report, config, intensity["spec"]) == intensity


def test_images_with_different_types_of_numbers_are_described_and_not_tested():
    report, config = with_records(1000.0)
    provenance = report["field_tables"]["B1"]["channel_provenance"][0]
    provenance.update(dtype="float32", storage_maximum=float(np.finfo(np.float32).max))
    result = analyze_region_comparison(report, config, recorded())
    assert result["acquisition"]["test_withheld"] == ["acquisition_value_types_differ"] and result["comparisons"] == []
    assert [row["mean"] for row in result["means"]] == [pytest.approx(7 / 3), pytest.approx(19 / 3)]
    assert untested_reason(result) == "the images hold different types of numbers, whose scales can differ"


def test_fractions_that_may_lie_on_other_scales_are_said_and_tested():
    """In 2.x as in 3.0.0: an image that ends at 1 beside one whose background lies above 1. It can be right, so nothing is withheld."""
    report, config = with_records(1000.0)
    for table in report["field_tables"].values():
        table["channel_provenance"][0].update(dtype="float64" if table is report["field_tables"]["B1"] else "float32")
    channel = report["field_tables"]["A1"]["channel_provenance"][0]["channel"]["channel_id"]
    before = analyze_region_comparison(report, config, recorded())
    assert before["acquisition"]["test_withheld"] == [] and "scales_may_differ" not in before["acquisition"]
    for fid, (background, largest) in {"A1": (20.0, 300.0), "B1": (0.01, 1.0)}.items():
        config["field_snapshot"][fid]["image_info"]["value_ranges"] = {channel: {"smallest": 0.0, "background": background, "largest": largest}}
    result = analyze_region_comparison(report, config, recorded())
    assert result["comparisons"] == before["comparisons"] != [] and result["warnings"] == before["warnings"]
    said = "hold only values from 0 to 1, while the background of others lies above 1"
    assert common_statistics_methods(result).count(said) == 1 and said not in common_statistics_methods(before)


@pytest.mark.parametrize("exposures, warning", [(None, "acquisition_records_absent"),
                                                ([1000.0, 1000.0, None, 1000.0, 1000.0, None], "acquisition_records_partial")])
def test_missing_records_never_stop_a_comparison(exposures, warning):
    report, config = with_records(exposures)
    result = analyze_region_comparison(report, config, recorded())
    assert result["comparisons"][0]["p_value"] is not None
    assert warning in result["warnings"]


def test_groups_imaged_on_different_days_are_described():
    report, config = with_records(1000.0, {"A": "2021-12-01", "B": "2021-12-02"})
    result = analyze_region_comparison(report, config, recorded())
    assert result["acquisition"]["test_withheld"] == ["acquisition_dates_disjoint"] and result["comparisons"] == []
    area = analyze_region_comparison(report, config, recorded(metric="area_px", test="none"))
    assert area["acquisition"]["test_withheld"] == []
    # The days cross between the groups, so every group has both; within each run they still differ.
    report, config = with_records(1000.0)
    for fid, day in (("A0", 1), ("B0", 2), ("A1", 2), ("B1", 1), ("A2", 1), ("B2", 1)):
        config["field_snapshot"][fid]["metadata"]["acquisition_date"] = f"2021-12-0{day}"
    paired = analyze_region_comparison(report, config, recorded(paired=True, test="paired-t"))
    assert paired["acquisition"]["test_withheld"] == ["acquisition_pair_dates_differ"]
    assert len(paired["estimates"]["runs"]) == 3


def test_different_pixel_sizes_withhold_a_test_in_pixels():
    report, config = with_records(1000.0)
    for index, field in enumerate(config["field_snapshot"].values()):
        field["image_info"]["calibration"] = Calibration2D(pixel_size_x_um=.1 if index else .2, pixel_size_y_um=.1, source="file").model_dump(mode="json")
    for fid, field in config["field_snapshot"].items():
        report = recalibrated_report(report, fid, field["image_info"]["calibration"])
    assert analyze_region_comparison(report, config, recorded(metric="area_px"))["acquisition"]["test_withheld"] == ["acquisition_pixel_sizes_differ"]
    assert analyze_region_comparison(report, config, recorded(metric="area_um2"))["acquisition"]["test_withheld"] == []


@pytest.mark.parametrize("runs, words", [("shared", "the runs divided the same cells"),
                                         ("unknown", "it is not known whether the runs were prepared separately"),
                                         ("not_stated", "how the runs were prepared was not stated")])
def test_only_separately_prepared_runs_are_tested(runs, words, tmp_path):
    with pytest.raises(ValidationError, match="region_comparison_independent_runs_required"):
        recorded(runs=runs)
    report, config = with_records(1000.0)
    result = analyze_region_comparison(report, config, recorded(runs=runs, test="none"))
    assert [row["mean"] for row in result["means"]] and result["comparisons"] == []
    methods = common_statistics_methods(result)
    assert words in methods and "confirmed" not in methods.split("Warning:")[0].replace("saved confirmed background ROI median", "")
    drawn = {**result, "spec": {**result["spec"], "plot": {**result["spec"]["plot"], "kind": "superplot", "language": "en"}}}
    render_common_statistics(drawn, tmp_path)
    assert words in (tmp_path / "figure-legend.md").read_text(encoding="utf-8")


def test_the_figure_text_names_what_the_files_record(tmp_path):
    report, config = with_records([1000.0, 1000.0, 1000.0, 1000.0, 500.0, 1000.0])
    result = analyze_region_comparison(report, config, recorded())
    result["spec"]["plot"].update(kind="superplot", language="en")
    render_common_statistics(result, tmp_path)
    assert "the image files record different acquisition settings" in (tmp_path / "figure-legend.md").read_text(encoding="utf-8")
    assert "record different exposure" in common_statistics_methods(result)


def test_an_association_of_runs_not_known_to_be_independent_is_the_scatter_alone(tmp_path):
    report, config = with_records(1000.0)
    raw = association_request().model_dump(mode="json")
    raw.pop("missingness_confirmed")
    design = {"kind": "independent", "unit_definition": "run", "pairing_basis": None}
    base = {**raw, "version": "1.2.0", "acquisition_review": {"basis": "file-records"}}
    with pytest.raises(ValidationError, match="region_comparison_independent_runs_required"):
        RegionAssociationRequest.model_validate({**base, "design": {**design, "runs": "unknown"}})
    result = analyze_region_association(report, config, {**base, "method": "none", "design": {**design, "runs": "not_stated"}})
    assert result["associations"] == [] and len(result["unit_summary"]) == 6
    assert "descriptive_association_no_coefficient_or_test" in result["warnings"]
    result["spec"]["plot"].update(language="en")
    render_common_statistics(result, tmp_path)
    assert "No correlation coefficient or test was calculated" in (tmp_path / "figure-legend.md").read_text(encoding="utf-8")
    tested = analyze_region_association(report, config, {**base, "design": {**design, "runs": "separate"}})
    assert [row["n_units"] for row in tested["associations"]] == [3, 3]


@pytest.mark.parametrize("change", [
    {"design": {"kind": "independent", "confirmed": True, "unit_definition": "u", "pairing_basis": None}},
    {"missingness_confirmed": True},
    {"acquisition_review": {"basis": "same-settings", "confirmed": True}},
    {"version": "2.0.0"},
])
def test_records_and_statements_are_never_mixed(change):
    with pytest.raises(ValidationError):
        RegionComparisonRequestV2.model_validate({**recorded().model_dump(mode="json"), **change})


def test_a_corrected_pixel_size_changes_only_the_areas_in_um2():
    report, _ = comparison_fixture()
    before = copy.deepcopy(report)
    changed = recalibrated_report(report, "A0", {"pixel_size_x_um": .5, "pixel_size_y_um": .25, "source": "entered"})
    assert report == before
    rows = zip(before["field_tables"]["A0"]["rows"], changed["field_tables"]["A0"]["rows"], strict=True)
    for old, new in rows:
        assert new["area_um2"] == old["area_px"] * .125 and new["area_missing_reason"] is None
        assert {**new, "area_um2": None, "area_missing_reason": old["area_missing_reason"]} == {**old, "area_um2": None}
    assert changed["field_tables"]["A1"] is report["field_tables"]["A1"]
    assert recalibrated_report(changed, "A0", None)["field_tables"]["A0"]["rows"] == before["field_tables"]["A0"]["rows"]


def test_a_pixel_size_says_where_it_came_from():
    assert Calibration2D(pixel_size_x_um=1, pixel_size_y_um=1, source="file").model_dump() == {
        "pixel_size_x_um": 1, "pixel_size_y_um": 1, "source": "file"}
    # One saved before the source was recorded keeps its bytes.
    assert Calibration2D(pixel_size_x_um=1, pixel_size_y_um=1, confirmed=True).model_dump() == {
        "pixel_size_x_um": 1, "pixel_size_y_um": 1, "confirmed": True}
    for extra in ({}, {"confirmed": True, "source": "file"}):
        with pytest.raises(ValidationError, match="calibration_source_required"):
            Calibration2D(pixel_size_x_um=1, pixel_size_y_um=1, **extra)


def test_sizes_from_two_sources_leave_one_record_on_every_table_of_a_field():
    # The nuclei were measured with the file's size, which the researcher then left and entered again.
    report, _ = comparison_fixture()
    file, entered = ({"pixel_size_x_um": .5, "pixel_size_y_um": .5, "source": source} for source in ("file", "entered"))
    measured = recalibrated_report(report, "A0", file)
    assert recalibrated_report(measured, "A0", entered)["field_tables"]["A0"]["calibration"] == entered
    assert recalibrated_report(measured, "A0", file) is measured


def test_separate_runs_too_few_to_test_are_not_called_unconfirmed():
    report, config = with_records(1000.0)
    result = analyze_region_comparison(report, config, recorded(test="none"))
    methods = common_statistics_methods(result)
    assert "too few runs were available for a test" in methods and "not confirmed" not in methods
    result["warnings"].append("channel_gate_exploratory_threshold_without_negative_control")
    assert "the positivity threshold was not set from a negative control" in common_statistics_methods(result)


def test_a_file_that_cannot_be_opened_is_not_a_file_without_a_record(tmp_path):
    from cytellect_api.acquisition import ome_record

    with pytest.raises(FileNotFoundError):
        ome_record(tmp_path / "ome.tif", ["c1"])
    (tmp_path / "ome.tif").write_bytes(b"not a TIFF")
    assert ome_record(tmp_path / "ome.tif", ["c1"]).acquired_on is None
