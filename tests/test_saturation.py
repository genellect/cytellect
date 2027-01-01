"""Which pixels are saturated is decided in one place, for every image and colour (saturation.py). The images are public ones of
this repository, cut, scaled or darkened by arithmetic; where only the counting is checked, the numbers are made up."""
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import field_bands
from cytellect_analysis.gfp_selection import gate_warnings
from cytellect_analysis.nucleus_table import _channel_values
from cytellect_analysis.region_contracts import RegionImageInfo
from cytellect_analysis.region_measurement_v2 import measure_regions_versioned
from cytellect_analysis.regions import ChannelSpec, SaturationRecord
from cytellect_analysis.saturation import (
    Limit,
    by_condition,
    end_of_type,
    largest_values,
    limits_of,
    methods_lines,
    record_of,
    saturated,
    saturated_pixels,
    saved_limits,
    warnings_of,
)
from test_pixel_values import measured, specification

PUBLIC = Path(__file__).parents[1] / "fixtures/public"
IMAGES = sorted((PUBLIC / "bbbc039/image").glob("*.tif")) + [PUBLIC / "nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif"]


def image(number=0):
    return tifffile.imread(IMAGES[number])


def cut(plane, percentile=99.5):
    """An image as a detector gives it that ends at this percentile of its values."""
    return np.minimum(plane, int(np.percentile(plane, percentile)))


def found(plane, bits=None):
    record = record_of(plane, bits)
    return record.found_by, record.limit


def known(plane, bits=None):
    """Whether a region without a pixel at the limit has none that is saturated."""
    record = record_of(plane, bits)
    return record.limit is not None and not record.elsewhere_unknown


@pytest.mark.parametrize("number", range(len(IMAGES)))
def test_a_limit_is_found_where_an_image_was_cut_and_nowhere_else(number):
    plane = image(number)
    fractions = plane * np.float32(0.37) + np.float32(3)
    assert found(plane) == ("type", 65535) and known(plane)
    for calculated in (fractions, plane.astype(np.float32), plane.astype(np.uint32), plane.astype(np.int64)):
        assert found(calculated) == (None, None)  # it may have been cut before, and nothing shows it, also in whole numbers
    ended = cut(plane)
    top = int(ended.max())
    assert found(ended) == ("values", top) and known(ended)
    assert found(ended.astype(np.int32)) == ("values", top) and not known(ended.astype(np.int32))
    scaled = ended * np.float32(0.37) + np.float32(3)
    assert found(scaled) == ("values", float(scaled.max())) and not known(scaled)
    # So dark that few different values are left: their number falls towards the largest one, as in any image.
    for values in (3, 6, 12, 40):
        dark = (plane // max(1, int(plane.max()) // values)).astype(np.uint16)
        assert found(dark) == ("type", 65535), values


def test_the_end_of_a_detector_needs_no_shelf():
    plane = np.minimum(image(1), 3000)  # its largest value is 3,885
    plane[plane == 3000] = 2999
    plane[10, 10] = 4095
    assert found(plane) == ("type", 65535) and found(plane, bits=12) == ("recorded_bits", 4095)
    plane[10, 11] = 4095  # two pixels at exactly the end of 12 bits
    assert found(plane) == ("values", 4095) and found(plane.astype(np.float64)) == ("values", 4095)
    # Whole numbers that end where a detector ends are still its own; an average that ends there is not.
    assert known(plane) and known(plane.astype(np.float32)) and known(np.minimum(image(1), 255).astype(np.float32))
    halved = plane.astype(np.float32)
    halved[0, 0] = 0.5
    assert found(halved) == ("values", 4095) and not known(halved)
    # A record that a value goes beyond is not of these values: they were scaled after the image was taken.
    assert found(plane, bits=11) == ("values", 4095) and found(image(1), bits=10) == ("type", 65535)
    assert found(np.minimum(image(1), 3000), bits=12) == ("values", 3000)  # full below the end of its numbers
    assert found(image(0), bits=16) == ("type", 65535)
    # A colour of a camera that lies in the file beside one of fractions, and so in their type: the file says what it was.
    assert found(image(0).astype(np.float32), bits=16) == ("recorded_bits", 65535) and known(image(0).astype(np.float32), bits=16)
    assert found(image(0) * np.float32(0.5), bits=16) == (None, None)


def test_an_image_of_two_values_or_of_the_numbers_of_regions_shows_no_limit():
    labels = np.repeat(np.repeat(np.arange(1, 31, dtype=np.uint16).reshape(5, 6), 20, axis=0), 20, axis=1)
    assert found(labels) == ("type", 65535)
    assert found((labels > 3).astype(np.uint16)) == ("type", 65535) and found(np.zeros((9, 9), np.uint16)) == ("type", 65535)
    assert found(np.full((9, 9), np.nan)) == (None, None) and found(np.full((9, 9), 255, np.uint8)) == ("type", 255)


@pytest.mark.parametrize("dtype", [np.uint8, np.int16, np.uint16, np.int32, np.uint64, np.float32, np.float64])
def test_the_largest_values_are_counted_in_bands_as_in_one_piece(dtype, monkeypatch):
    plane = np.random.default_rng(4).integers(0, 120, (90, 70)).astype(dtype)
    if np.dtype(dtype).kind == "f":
        plane = plane / dtype(7)
        plane[3, 3], plane[4, 4] = np.nan, np.inf
    values, counts = np.unique(plane[np.isfinite(plane)], return_counts=True)
    expected = dict(zip(values[:-10:-1].tolist(), counts[:-10:-1].tolist(), strict=True))
    assert largest_values(plane) == expected
    monkeypatch.setattr(field_bands, "BAND_PIXELS", 700)
    assert largest_values(plane) == expected and list(largest_values(plane)) == sorted(expected, reverse=True)


def info(names, **more):
    file = {"sha256": "a" * 64, "bytes": 1}
    return RegionImageInfo.model_validate({"shape": [8, 8], "channels": [
        {"channel_id": name, "label": name, "stain": None, "identity_source": "unresolved"} for name in names],
        "inputs": {"ome": file}, "channel_arrays": dict.fromkeys(names, file), **more})


def summed_info(names, **more):
    reading = {"import_id": "i1", "sources": [{"path": "a.czi", "sha256": "b" * 64, "bytes": 1}], "format": "CZI", "reader": "czi", "form": "f",
               "colours": [{"channel_id": name, "number": number} for number, name in enumerate(names)],
               "heights": {"count": 4, "mode": "projection", "first": 0, "last": 3}}
    return info(names, reading=reading, **more)


def regions_of(plane):
    """Some regions of an image, with a hole and an edge each: squares of a coarse grid."""
    y, x = np.indices(plane.shape)
    return np.where((y % 60 < 50) & (x % 80 < 70), y // 60 * 100 + x // 80 + 1, 0).astype(np.uint32)


@pytest.mark.parametrize("protocol", ["1.0.0", "3.0.0", "4.0.0"])
def test_the_same_pixels_are_saturated_in_every_form_of_an_image(protocol):
    """The largest values of a camera of 12 bits, as such, as fractions, and in a sum along Z: the same share in every region."""
    plane = cut(image(1))
    labels = regions_of(plane)
    labels[-1] = 0
    top = int(plane.max())
    planes = [np.where(plane == top, top, plane // part) for part in (1, 2, 3)] + [plane // 4]  # a stack: each of them ends at the limit
    channels = {"sixteen": plane, "fractions": plane * np.float32(0.2), "wide": plane.astype(np.uint32)}
    single = measured(protocol, channels, labels, limits=limits_of(info(channels), channels, {}))
    total = {"sum": sum(one.astype(np.uint32) for one in planes)}
    stack = measured(protocol, total, labels, limits=limits_of(summed_info(["sum"]), total, {"sum": np.maximum.reduce(planes)}))
    expected = {int(label): float(np.mean(plane[labels == label] == top)) for label in np.unique(labels) if label}
    assert 0 < sum(share > 0 for share in expected.values()) < len(expected)
    for name, table in {**dict.fromkeys(channels, single), "sum": stack}.items():
        # Of values that were calculated, it is unknown for a region without a pixel at the limit.
        said = expected if name in ("sixteen", "sum") else {label: share or None for label, share in expected.items()}
        assert {row.region_id: row.storage_limit_fraction for row in table.rows if row.channel_id == name} == said, name
        assert all((row.storage_limit_fraction is None) == (row.storage_limit_missing_reason == "storage_limit_unknown") for row in table.rows)
        assert type(table).model_validate_json(table.model_dump_json()) == table
    records = {item.channel.channel_id: item.saturation for item in (*single.channel_provenance, *stack.channel_provenance)}
    assert {name: (record.found_by, record.of_added_planes) for name, record in records.items()} == {
        "sixteen": ("values", False), "fractions": ("values", False), "wide": ("values", False), "sum": ("values", True)}
    assert records["sum"].limit == top
    # Whoever measures without saying where the limits are gets the same decision, from the values.
    assert measured(protocol, channels, labels) == single
    # Results from before the decision are calculated again as they were: only the end of the type counts.
    before = measured(protocol, channels, labels, limits=end_of_type(channels))
    assert all(row.storage_limit_fraction == 0 for row in before.rows) and '"saturation":' not in before.model_dump_json()


@pytest.mark.parametrize("apart,shows", [(150, False), (4, True)])
@pytest.mark.parametrize("form", [np.float32, np.uint32, "average"])
def test_a_sum_that_another_program_made_never_says_that_a_cut_region_is_not(apart, shows, form):
    """ "Sum Slices" of ImageJ writes whole numbers in 32 bits: what was cut off in some of the planes leaves no trace in them. Where
    bright objects lie at one place in all planes, a limit shows at the pixels that were cut in every plane, and only there."""
    plane = image(1)
    stack = cut(np.stack([plane, np.roll(plane, apart, axis=0), np.roll(plane, apart, axis=1)]))
    added = stack.sum(axis=0, dtype=np.int64)
    added = (added / 3).astype(np.float32) if form == "average" else added.astype(form)
    labels, channels = regions_of(plane), {"a": added}
    table = measured("3.0.0", channels, labels, limits=limits_of(info(channels), channels, {}))
    truly = {label for label in np.unique(labels[(stack == stack.max()).any(axis=0)]).tolist() if label}
    said = {row.region_id: row.storage_limit_fraction for row in table.rows}
    assert table.channel_provenance[0].saturation.elsewhere_unknown == shows == any(said.values())
    assert 5 < len(truly) < len(said) and None in said.values() and 0 not in said.values()
    # The sum that Cytellect makes of the same planes knows it of every region.
    own = measured("3.0.0", channels, labels, limits=limits_of(summed_info(["a"]), channels, {"a": stack.max(axis=0)}))
    assert {row.region_id for row in own.rows if row.storage_limit_fraction} == truly and None not in {row.storage_limit_fraction for row in own.rows}


@pytest.mark.parametrize("limit", [0.3, 0.7])
def test_a_limit_that_a_person_gives_is_met_in_the_type_of_the_image(limit):
    """In 32 bits 0.3 is a little more than 0.3, and 0.7 a little less."""
    plane = np.linspace(0, limit, 100, dtype=np.float32).reshape(10, 10)
    plane[:, 0] = limit
    channel = ChannelSpec(channel_id="a", label="a", identity_confirmed=True, acquisition_saturation_value=limit, acquisition_saturation_confirmed=True)
    given = specification("3.0.0", "a").model_copy(update={"channels": (channel,)})
    row, = measure_regions_versioned({"a": plane}, np.ones((10, 10), np.uint32), {}, given).rows
    assert row.acquisition_saturation_fraction == 0.11
    with pytest.raises(ValueError, match="acquisition_limit_inconsistent_with_source"):
        measure_regions_versioned({"a": plane * 2}, np.ones((10, 10), np.uint32), {}, given)


@pytest.mark.filterwarnings("error")
def test_a_limit_beyond_what_the_type_holds_is_reached_by_no_pixel():
    """Whole numbers of a 16-bit camera as 16-bit fractions, which end at 65,504."""
    plane = np.arange(200, 300, dtype=np.float16).reshape(10, 10)
    plane[0, 0] = 65_504
    limits = limits_of(info(["a"], recorded_bits={"a": 16}), {"a": plane}, {})
    table = measured("3.0.0", {"a": plane}, np.eye(10, dtype=np.uint32), limits=limits)
    assert table.channel_provenance[0].saturation.limit == 65_535 and table.rows[0].storage_limit_fraction == 0


def test_what_nobody_can_know_is_unknown_and_never_zero():
    plane = image(1)
    labels = regions_of(plane)
    channels = {"calculated": plane * np.float32(0.2), "counts": plane.astype(np.uint32) * 40, "camera": plane}
    table = measured("3.0.0", channels, labels, limits=limits_of(info(channels), channels, {}))
    for row in table.rows:
        known = row.channel_id == "camera"
        assert (row.storage_limit_fraction, row.storage_limit_missing_reason) == ((0, None) if known else (None, "storage_limit_unknown"))
        assert saturated(row) is (False if known else None) and saturated(row.model_dump()) is saturated(row)
        value = _channel_values(row, "measure").model_dump(mode="json")
        assert value["storage_limit_fraction"] == row.storage_limit_fraction and ("storage_limit_missing_reason" in value) is not known
    assert {item.channel.channel_id: item.saturation and item.saturation.model_dump(mode="json") for item in table.channel_provenance} == {
        **dict.fromkeys(("calculated", "counts"), {"rule": "saturation/1.0.0", "limit": None, "found_by": None}), "camera": None}
    # A sum whose planes left no trace of their largest values is not taken for one plane.
    total = {"sum": plane}
    assert limits_of(summed_info(["sum"]), total, {})["sum"].value is None
    assert limits_of(summed_info(["sum"]), total, total)["sum"].value is None


def test_a_limit_that_the_researcher_entered_takes_the_place_of_the_search():
    plane = cut(image(1))
    named = info(["a"]).model_dump(mode="json")
    named["channels"][0] = {"channel_id": "a", "label": "a", "identity_confirmed": True, "acquisition_saturation_value": int(plane.max()),
                            "acquisition_saturation_confirmed": True}
    limit = limits_of(RegionImageInfo.model_validate(named), {"a": plane}, {})["a"]
    assert limit.record is None and limit.value == 65535


def test_the_bits_of_the_file_reach_the_decision():
    plane = np.minimum(image(0), 255).astype(np.uint16)
    plane[plane == 255] = 254
    plane[5, 5] = 255  # one pixel of a colour of 8 bits, stored beside one of 16
    channels = {"a": plane}
    assert limits_of(info(["a"]), channels, {})["a"].value != 255
    limit = limits_of(info(["a"], recorded_bits={"a": 8}), channels, {})["a"]
    assert (limit.value, limit.record.found_by) == (255, "recorded_bits")
    with pytest.raises(ValueError, match="region_stored_channel_mapping_invalid"):
        info(["a"], recorded_bits={"b": 8})


def test_saved_tables_are_calculated_again_as_they_were(tmp_path):
    plane = cut(image(1))
    labels = regions_of(plane)
    channels = {"a": plane}
    for limits in (None, limits_of(info(["a"]), channels, {})):
        table = measured("3.0.0", channels, labels, limits=limits)
        again = measured("3.0.0", channels, labels, limits=saved_limits(table.model_dump(mode="json"), info(["a"]), channels, {}))
        assert again == table
    largest = {"a": plane.astype(np.float32)}
    largest["a"][0, :5] = np.nan
    total = {"a": largest["a"] * 3}
    limits = limits_of(summed_info(["a"]), total, largest)
    table = measured("3.0.0", total, labels, limits=limits)
    where = saturated_pixels(limits["a"])
    assert where.dtype == bool and where.sum() == (plane == plane.max()).sum()
    assert measured("3.0.0", total, labels, limits=saved_limits(table.model_dump(mode="json"), summed_info(["a"]), total, {"a": where})) == table
    assert saturated_pixels(Limit(SaturationRecord(limit=9, found_by="values", of_added_planes=True), 9, np.zeros((3, 3)))) is None


def test_a_result_says_how_many_regions_are_saturated_and_of_how_many_nobody_knows():
    row = {"channel_id": "a", "acquisition_saturation_fraction": None}
    tables = {"f1": {"rows": [{**row, "region_id": 1, "storage_limit_fraction": 0.2}, {**row, "region_id": 2, "storage_limit_fraction": 0.0},
                              {**row, "region_id": 1, "channel_id": "b", "storage_limit_fraction": 1.0}]},
              "f2": {"rows": [{**row, "region_id": 1, "storage_limit_fraction": None}]}}
    selected = [{"field_id": "f1", "region_id": 1, "condition": "WT"}, {"field_id": "f1", "region_id": 2, "condition": "WT"},
                {"field_id": "f2", "region_id": 1, "condition": "KO"}]
    counts = by_condition(selected, tables, dict.fromkeys(tables, "a"))
    assert counts == [{"condition": "WT", "regions": 2, "saturated": 1, "unknown": 0}, {"condition": "KO", "regions": 1, "saturated": 0, "unknown": 1}]
    assert warnings_of(counts) == ["selected_regions_have_saturated_pixels", "saturation_of_selected_regions_unknown"]
    known, unknown = methods_lines({"saturation": counts})
    assert "1 of 2 regions (50.0%) of WT, 0 of 1 regions (0.0%) of KO" in known and "too low by an unknown amount" in known
    assert "unknown for 0 of 2 regions (0.0%) of WT, 1 of 1 regions (100.0%) of KO" in unknown
    # In a figure the groups that have some are named alone.
    known, unknown = methods_lines({"saturation": counts}, ["KO", "WT"], "nuclei")
    assert "lie in 1 of 2 nuclei (50.0%) of WT. These nuclei are included" in known and "KO" not in known and "unknown for 1 of 1 nuclei (100.0%) of KO:" in unknown
    assert by_condition(selected[1:2], tables, dict.fromkeys(tables, "a")) == [] and methods_lines({}) == [] and methods_lines(None) == []
    record = {"filter_version": "1.0.0", "by_field": [], "dates": {}, "saturated_gfp_nuclei": 0, "saturation_unknown_nuclei": 3}
    assert "gfp_gate_saturation_unknown" in gate_warnings(record) and "gfp_gate_saturated_gfp_nuclei_present" not in gate_warnings(record)
