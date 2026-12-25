"""Values of any type, any number of colours and any size are measured as they are; a detector sees a 16-bit copy.

Numbers and labels here are made to check arithmetic: they are no picture of anything.
"""
import json
import math

import numpy as np
import pytest
from cytellect_analysis import background_candidate, field_bands, masks, pixel_values
from cytellect_analysis.masks import label_pairs, polygon_window, region_boxes
from cytellect_analysis.measurement import region_values
from cytellect_analysis.pixel_values import (
    detector_copy,
    detector_line,
    mean,
    on_the_line,
    sample_code,
    total,
)
from cytellect_analysis.region_measurement_v2 import (
    RegionMeasurementSpecV2,
    RegionMeasurementSpecV3,
    RegionMeasurementSpecV4,
    RegionMeasurementTableV4,
    measure_regions_versioned,
)
from cytellect_analysis.region_policy import (
    AutomaticBackgroundPolicy,
    RawIntensityPolicy,
    RegionMeasurementPolicy,
)
from cytellect_analysis.regions import (
    BackgroundSpec,
    ChannelSpec,
    RegionMeasurementSpec,
    RegionSetSpec,
    plane_hash,
)

TYPES = [np.int8, np.int16, np.int32, np.uint32, np.int64, np.uint64, np.float16, np.float32, np.float64]


def specification(protocol: str, *names: str):
    common = {"field_id": "f1", "analysis_revision_id": "a1",
              "region_set": RegionSetSpec(region_set_id="cells", label="Cells", mask_revision_id="m1", source="imported"),
              "channels": tuple(ChannelSpec(channel_id=name, label=name, identity_confirmed=True) for name in names)}
    if protocol == "1.0.0":
        return RegionMeasurementSpec(**common, backgrounds=tuple(
            BackgroundSpec(channel_id=name, roi_revision_id="b1", confirmed=True) for name in names))
    if protocol == "2.0.0":
        return RegionMeasurementSpecV2(**common, measurement=RegionMeasurementPolicy(version="1.0.0", mode="area_only"))
    if protocol == "3.0.0":
        return RegionMeasurementSpecV3(**common, measurement=RawIntensityPolicy(version="1.1.0", mode="raw_intensity"))
    return RegionMeasurementSpecV4(**common, measurement=AutomaticBackgroundPolicy(version="1.2.0", mode="automatic_background"))


def measured(protocol, channels, labels, **more):
    background = np.zeros(labels.shape, bool)
    background[-1] = True
    masks = {name: background for name in channels} if protocol == "1.0.0" else {}
    return measure_regions_versioned(channels, labels, masks, specification(protocol, *channels), **more)


@pytest.mark.parametrize("dtype", TYPES)
@pytest.mark.parametrize("protocol", ["1.0.0", "3.0.0", "4.0.0"])
def test_every_type_is_measured_with_its_own_values(protocol, dtype):
    values = np.array([[3, 7, 100, 4], [90, 20, 2, 5], [1, 1, 1, 1]]).astype(dtype)
    if np.dtype(dtype).kind != "u":
        values[0, 0] = -3
    if np.dtype(dtype).kind == "f":
        values[1, 0] = 0.25
    labels = np.array([[7, 7, 0, 9], [7, 0, 0, 9], [0, 0, 0, 0]], np.uint32)
    table = measured(protocol, {"actin": values}, labels)
    record = table.channel_provenance[0]
    assert record.dtype == np.dtype(dtype).name and record.pixel_sha256 == plane_hash(values)
    assert record.storage_maximum == (np.iinfo(dtype).max if np.dtype(dtype).kind in "iu" else np.finfo(dtype).max)
    for row, inside in zip(table.rows, (values[labels == 7], values[labels == 9]), strict=True):
        exact = [float(value) for value in inside]
        assert (row.mean, row.median, row.integrated) == (sum(exact) / len(exact), sorted(exact)[(len(exact) - 1) // 2]
                                                          if len(exact) % 2 else sum(exact) / 2, sum(exact))
        # Nobody can know it of fractions, and of whole numbers with signs beyond 16 bits (saturation.py).
        assert row.storage_limit_fraction == (None if np.dtype(dtype).name in ("int32", "int64", "float16", "float32", "float64") else 0)
        assert "missing_pixels" not in row.model_dump()
        if protocol == "1.0.0":
            assert row.mean_corrected == pytest.approx(row.mean - 1) and row.integrated_corrected == row.integrated - len(exact)
    assert type(table).model_validate_json(table.model_dump_json()) == table


def test_sums_do_not_lose_whole_numbers():
    large = np.full(3000, 2 ** 53 + 1, np.int64)
    large[::2] = -(2 ** 52)
    assert total(large) == float(sum(int(value) for value in large))
    unsigned = np.array([2 ** 64 - 1, 2 ** 63 + 5, 1], np.uint64)
    assert total(unsigned) == float(sum(int(value) for value in unsigned)) and mean(unsigned) == total(unsigned) / 3
    counts = np.full(100_000, 4_294_967_295, np.uint32)
    assert total(counts) == 4_294_967_295 * 100_000 and mean(counts) == 4_294_967_295


def test_the_background_is_the_median_in_64_bits():
    """The middle between two values of 32 bits has no number of 32 bits here. In bands it was taken in 64 already."""
    plane = np.full((8, 8), 16_777_216, np.float32)
    plane[:, 4:] = 16_777_218
    assert pixel_values.median(plane) == background_candidate.pixel_median(plane) == 16_777_217
    assert pixel_values.median(np.array([3, 4], np.uint8)) == 3.5
    labels = np.zeros((8, 8), np.uint32)
    labels[0, 0] = 1
    table = measured("1.0.0", {"a": plane}, labels)
    assert table.channel_provenance[0].background_median == 16_777_217


@pytest.mark.parametrize("dtype", ["uint8", "uint16", "int32", "uint64", "float32", "float64"])
def test_a_region_larger_than_a_band_has_the_values_of_one_that_is_not(dtype, monkeypatch):
    """It is measured without copies in 64 bits. Fractions are added in pieces: their sum may differ in the last digit."""
    random = np.random.default_rng(1)
    for size in (999, 1000):
        plane = random.integers(0, np.iinfo(dtype).max, (1, size), dtype, endpoint=True) if dtype[0] != "f" else random.normal(5, 900, (1, size)).astype(dtype)
        for background in (0.0, 17.5, 901.25):
            monkeypatch.undo()
            one = region_values(plane, np.ones((1, size), bool), background)
            monkeypatch.setattr(field_bands, "BAND_PIXELS", 7)
            assert region_values(plane, np.ones((1, size), bool), background) == one  # the size of a band changes no digit
            monkeypatch.setattr(pixel_values, "PIECE", 7)
            pieces = region_values(plane, np.ones((1, size), bool), background)
            assert pieces["median"] == one["median"] == np.median(plane.astype(np.float64)) and pieces["median_corrected"] == one["median_corrected"]
            assert pieces == (one if dtype[0] != "f" else pytest.approx(one, rel=1e-14))


def test_an_outline_around_a_large_part_of_a_field_holds_the_same_pixels(monkeypatch):
    random = np.random.default_rng(2)
    drawings = [random.uniform(0, 200, (points, 2)) for points in (3, 4, 9, 40)] + [np.array([[0, 0], [200, 0], [200, 150], [0, 150]]),
               np.array([[3.5, 7.5], [90.5, 7.5], [90.5, 60.5], [3.5, 60.5]])]
    drawings = [np.minimum(drawing, (200, 150)) for drawing in drawings]
    plain = [polygon_window((150, 200), drawing) for drawing in drawings]
    monkeypatch.setattr(field_bands, "BAND_PIXELS", 100)
    rows, asked = field_bands.band_rows, []
    monkeypatch.setattr(masks, "band_rows", lambda shape, pixels: asked.append(1) or rows(shape, 7 * shape[1]))
    for drawing, (window, inside) in zip(drawings, plain, strict=True):
        found, mask = polygon_window((150, 200), drawing)
        assert found == window
        np.testing.assert_array_equal(mask, inside)
    assert len(asked) == len(drawings)
    with pytest.raises(ValueError, match="empty_polygon"):
        polygon_window((150, 200), [[10.1, 0], [10.2, 0], [10.2, 150], [10.1, 150]])


def test_large_values_of_both_signs_have_consistent_values():
    """Their mean is close to 0: the table checks the corrected mean against mean - background."""
    random = np.random.default_rng(8)
    plane = np.rint(random.normal(0, 1e12, (128, 128)))
    plane[64:] = random.normal(3, 1, (64, 128))
    labels = np.zeros(plane.shape, np.uint32)
    labels[:40, :100] = 5
    for protocol in ("1.0.0", "3.0.0", "4.0.0"):
        row = measured(protocol, {"a": plane}, labels).rows[0]
        assert row.integrated == pytest.approx(row.mean * 4000, rel=1e-12)


@pytest.mark.parametrize("protocol", ["1.0.0", "3.0.0", "4.0.0"])
def test_pixels_without_a_number_are_left_out_and_counted(protocol):
    values = np.array([[np.nan, 6, 2, np.inf], [4, 8, 1, np.nan], [1, np.nan, 1, 1]], np.float32)
    labels = np.array([[1, 1, 0, 2], [1, 3, 0, 2], [0, 0, 0, 0]], np.uint32)
    table = measured(protocol, {"actin": values}, labels)
    first, second, third = table.rows
    assert table.channel_provenance[0].missing_pixels == 4
    assert (first.area_px, first.mean, first.median, first.integrated, first.missing_pixels) == (3, 5, 5, 10, 1)
    assert (second.area_px, second.mean, second.median, second.integrated, second.missing_pixels) == (2, None, None, None, 2)
    assert second.intensity_missing_reason == "no_pixel_with_a_number"
    assert third.mean == 8 and "missing_pixels" not in third.model_dump()
    if protocol == "1.0.0":
        assert (first.mean_corrected, first.integrated_corrected) == (4, 8) and second.mean_corrected is None
    if protocol == "4.0.0":
        assert second.correction_missing_reason == "no_pixel_with_a_number"
    assert type(table).model_validate_json(table.model_dump_json()) == table


def test_any_number_of_colours_and_any_label_number():
    labels = np.array([[2 ** 32 - 1, 2 ** 24 + 1, 2 ** 24 + 2, 70_000]], np.uint32)
    channels = {f"ch{number}": np.array([[number, 1, 2, 3]], np.uint16) for number in range(1, 24)}
    for protocol in ("2.0.0", "3.0.0", "4.0.0"):
        table = measured(protocol, channels, labels)
        assert [row.region_id for row in table.rows][::23] == [70_000, 2 ** 24 + 1, 2 ** 24 + 2, 2 ** 32 - 1]
        assert len(table.channel_provenance) == 23 and len(table.rows) == 92


@pytest.mark.parametrize("protocol", ["1.0.0", "2.0.0", "3.0.0", "4.0.0"])
@pytest.mark.parametrize("dtype", [np.uint8, np.uint16, np.int32, np.float32])
def test_a_field_read_in_bands_gives_the_record_of_the_field_in_one_piece(protocol, dtype, tmp_path, monkeypatch):
    random = np.random.default_rng(3)
    shape = (300, 260)
    plane = random.normal(120, 9, shape) + 90 * (np.indices(shape) // 20 % 5 == 0).all(axis=0)
    plane = plane.astype(dtype) if np.dtype(dtype).kind != "f" else (plane / 3000 - 0.03).astype(dtype)
    if np.dtype(dtype).kind == "f":
        plane[random.random(shape) < 0.01] = np.nan
    y, x = np.indices(shape)
    # Slanted: a region begins and ends at another column in every band.
    labels = np.where((np.indices(shape) // 20 % 5 == 0).all(axis=0) & (abs(y % 20 - x % 20) < 14), 1 + y // 100 * 3 + x // 100, 0)
    labels = (labels * 9_000_000).astype(np.uint32)
    extra = np.roll(labels, 30, axis=0)
    more = {"background_exclusion": extra} if protocol == "4.0.0" else {}
    whole = measured(protocol, {"a": plane, "b": plane[::-1].copy()}, labels, **more)
    boxes = region_boxes(labels)
    for name, array in {"a": plane, "b": plane[::-1], "labels": labels, "extra": extra}.items():
        np.save(tmp_path / f"{name}.npy", array)
    saved = {name: np.load(tmp_path / f"{name}.npy", mmap_mode="r") for name in ("a", "b", "labels", "extra")}
    pairs = label_pairs(labels, extra + labels // 9_000_000)
    monkeypatch.setattr(field_bands, "BAND_PIXELS", 260 * 7)  # every region, 20 rows high, lies in three bands or four
    more = {"background_exclusion": saved["extra"]} if more else {}
    banded = measured(protocol, {name: saved[name] for name in "ab"}, saved["labels"], **more)
    assert banded.model_dump_json() == whole.model_dump_json() and region_boxes(saved["labels"]) == boxes
    assert label_pairs(saved["labels"], extra + labels // 9_000_000) == pairs and {sum(under.values()) for under in pairs.values()} == {358}
    if protocol == "4.0.0":
        assert isinstance(whole, RegionMeasurementTableV4)
        assert {item.background.status for item in whole.channel_provenance} == {"established"}
        assert [item.background.value_step is None for item in whole.channel_provenance] == [np.dtype(dtype).kind != "f"] * 2


def test_the_background_of_fractions_does_not_depend_on_their_scale():
    """A camera image divided by a number has the same background pixels: the unit of its values is that of its 16-bit copy."""
    random = np.random.default_rng(12)
    counts = np.rint(random.normal(400, 12, (256, 256)))
    counts[40:80, 40:80] = 9000
    labels = np.zeros(counts.shape, np.uint32)
    labels[40:80, 40:80] = 1
    records = [measured("4.0.0", {"a": (counts / scale).astype(np.float64)}, labels).channel_provenance[0].background
               for scale in (1.0, 1e3, 1e6)]
    assert len({record.background_mask_sha256 for record in records}) == 1 and records[0].status == "established"
    assert [record.background_median * scale for record, scale in zip(records, (1.0, 1e3, 1e6), strict=True)] == pytest.approx([400] * 3, abs=1)


def test_8_and_16_bits_are_their_own_copy():
    for dtype in (np.uint8, np.uint16):
        plane = np.arange(12, dtype=dtype).reshape(3, 4)
        copy, record = detector_copy(plane)
        assert copy is plane and record is None
    assert [sample_code(np.dtype(dtype)) for dtype in (np.uint8, np.uint16, np.float32)] == ["|u1", "<u2", "<f4"]


@pytest.mark.parametrize("dtype", TYPES)
def test_whole_numbers_within_16_bits_reach_the_detector_unchanged(dtype):
    top = 127 if np.dtype(dtype) == np.int8 else 2048 if np.dtype(dtype) == np.float16 else 65535 if np.dtype(dtype) != np.int16 else 32767
    plane = np.array([[0, 5, 9, top]], dtype)
    copy, record = detector_copy(plane)
    assert copy.dtype == np.uint16 and copy.tolist() == [[0, 5, 9, top]]
    assert record["rule"] == "whole numbers, unchanged" and record["steps_per_unit"] == 1 and record["source_dtype"] == np.dtype(dtype).name


def test_other_values_are_put_on_one_line_that_is_recorded():
    signed, record = detector_copy(np.array([[-5, 0, 60_000]], np.int32))
    assert signed.tolist() == [[0, 5, 60_005]] and record["value_of_step_0"] == -5
    fractions = np.linspace(0, 0.8, 1000, dtype=np.float32).reshape(20, 50)
    copy, record = detector_copy(fractions)
    assert record["rule"] == "linear" and record["value_of_step_0"] == 0 and copy.max() == 65535 and copy.min() == 0
    np.testing.assert_allclose(copy / record["steps_per_unit"], fractions, atol=0.5 / record["steps_per_unit"])
    # A threshold in the units of the image, at the same place of the copy.
    assert float(on_the_line(0.4, record)) == pytest.approx(65535 / 2, rel=1e-6)
    long_counts, record = detector_copy(np.arange(0, 10 ** 9, 10 ** 6, dtype=np.uint32).reshape(20, 50))
    assert long_counts.max() == 65535 and record["steps_per_unit"] == pytest.approx(65535 / 999_000_000)


def test_a_stray_value_does_not_press_the_image_into_a_few_steps():
    plane = np.random.default_rng(1).random((200, 300)).astype(np.float32)
    plane[5, 5], plane[7, 7], plane[9, 9] = 1e20, -1e18, np.nan
    copy, record = detector_copy(plane)
    assert (record["values_above_the_line"], record["pixels_without_a_number"]) != (0, 0)
    assert copy[5, 5] == 65535 and copy[7, 7] == 0 and copy[9, 9] == 0 and record["pixels_without_a_number"] == 1
    kept = np.ones(plane.shape, bool)
    kept[[5, 7, 9], [5, 7, 9]] = False
    assert np.unique(copy[kept]).size > 300  # as many steps as an image of 8 bits has, and more
    # A bright object that covers little of a dark image is no stray value.
    dark = np.full((200, 300), 0.01, np.float32) + np.random.default_rng(2).random((200, 300)).astype(np.float32) * 0.01
    dark[50:60, 50:60] = 0.9
    assert detector_line(dark)["steps_per_unit"] == pytest.approx(65535 / 0.9)


def test_planes_without_a_range():
    for plane, rule in ((np.full((3, 3), 0.5, np.float32), "linear"), (np.full((3, 3), np.nan), "no pixel holds a number"),
                        (np.full((3, 3), -0.5), "one value")):
        copy, record = detector_copy(plane)
        assert record["rule"] == rule and np.unique(copy).size == 1 and math.isfinite(record["steps_per_unit"])
    json.dumps(record, allow_nan=False)


def test_a_large_copy_is_a_file_and_the_same_copy(tmp_path, monkeypatch):
    plane = np.random.default_rng(7).normal(0, 3, (90, 70)).astype(np.float32)
    small, line = detector_copy(plane)
    monkeypatch.setattr(field_bands, "BAND_PIXELS", 700)
    large, same = detector_copy(plane, tmp_path / "copy.npy")
    assert isinstance(large, np.memmap) and same == line
    np.testing.assert_array_equal(small, large)
    assert pixel_values.missing_pixels(plane) == 0
