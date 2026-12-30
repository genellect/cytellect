"""Automatic background candidate 1.0.0 and measurement protocol 4.0.0 on synthetic planes, and the two ways to
calculate them (options.py) on registered public images and on synthetic number arrays."""
import json
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import background_candidate
from cytellect_analysis.background_candidate import (
    CONSTANTS,
    _counted_level,
    _level,
    _sorted_tile_levels,
    _tile_levels,
    automatic_background,
    perinuclear,
)
from cytellect_analysis.region_contracts import RegionAnalysisRequest, region_report_from_json
from cytellect_analysis.region_measurement_v2 import (
    RegionMeasurementSpecV3,
    RegionMeasurementSpecV4,
    measure_regions_versioned,
    region_table_from_json,
    require_region_metric,
)
from cytellect_analysis.region_policy import (
    AutomaticBackgroundPolicy,
    RawIntensityPolicy,
    RegionMeasurementPolicy,
    measurement_protocol,
)
from cytellect_analysis.regions import ObservedChannelSpec, RegionSetSpec
from pydantic import ValidationError

POLICY = AutomaticBackgroundPolicy(version="1.2.0", mode="automatic_background")
RECIPE = {"version": "1.2.0", "region_set_id": "nuclei", "label": "Nuclei", "source": "stardist_nuclear",
          "defining_channel_id": "ch1", "nuclear_role_source": "recorded_stain"}
PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"
# Fields with saved nuclei (baseline/outlines.npz) and their stains: 8 bits and 350 nuclei; 153 nuclei in an image that
# is not a whole number of tiles; six nuclei.
A09 = "IXMtest_A09_s1_w1CE70AD49-290D-4312-82E6-CDC717F32637"
SMALL = "ds6b-30min-cis100-294-nuclear-640"
FIELDS = {"bbbc013/A01": ("bbbc013/A01-dapi.tif", "bbbc013/A01-gfp.tif"),
          f"bbbc039/{A09}": (f"bbbc039/image/{A09}.tif",), f"nuclear-scale/{SMALL}": (f"nuclear-scale/{SMALL}.tif",)}


def plane(shape=(256, 256), offset=100):
    """Deterministic symmetric integer noise: offset-2 .. offset+2, median exactly offset."""
    y, x = np.indices(shape)
    return (offset + (y * 7 + x * 3) % 5 - 2).astype(np.uint16)


def disk(shape, cy, cx, radius):
    y, x = np.indices(shape)
    return (y - cy) ** 2 + (x - cx) ** 2 <= radius * radius


def square(shape, cy, cx, half):
    y, x = np.indices(shape)
    return np.maximum(abs(y - cy), abs(x - cx)) <= half


def nuclei_field(offset=100):
    image = plane(offset=offset)
    labels = np.zeros(image.shape, np.uint32)
    for index, (cy, cx) in enumerate([(40, 40), (40, 200), (200, 60), (180, 190), (128, 128)], 1):
        mask = square(image.shape, cy, cx, 12)
        labels[mask] = index
        image[mask] += 900 + 10 * index
    # A dim labelled region yields a native negative correction that must stay signed.
    dim = square(image.shape, 220, 220, 6)
    labels[dim] = 6
    image[dim] = offset - 40
    # An unlabelled bright object is excluded by the bright-pixel rule.
    image[square(image.shape, 100, 30, 6)] = 3000
    return image, labels


def spec(*channels):
    return RegionMeasurementSpecV4(
        measurement=POLICY, field_id="f1", analysis_revision_id="r1",
        region_set=RegionSetSpec(region_set_id="nuclei", label="Nuclei", mask_revision_id="m1", source="imported"),
        channels=tuple(ObservedChannelSpec(channel_id=cid, label=cid.upper(), identity_source="unresolved")
                       for cid in channels),
    )


def test_known_offset_is_recovered_exactly_and_corrections_use_original_pixels():
    image, labels = nuclei_field()
    original, original_labels = image.copy(), labels.copy()
    mask, record = automatic_background(image, labels)
    assert mask is not None and record["reason"] is None
    assert float(np.median(image[mask])) == 100.0
    assert not np.any(mask & (labels > 0))
    assert not mask[square(image.shape, 100, 30, 6)].any()
    assert record["quadrants"] == [0, 1, 2, 3] and record["retained_tile_count"] >= 4
    assert record["constants"] == CONSTANTS

    table = measure_regions_versioned({"ch1": image}, labels, {}, spec("ch1"))
    assert table.protocol_version == "4.0.0" and table.measurement == POLICY
    background = table.channel_provenance[0].background
    assert background.status == "established" and background.background_median == 100.0
    assert background.background_source == "automatic_candidate" and background.confirmed is False
    assert background.background_pixel_count == int(mask.sum())
    for row in table.rows:
        values = image[labels == row.region_id].astype(np.float64)
        assert row.mean == values.mean() and row.integrated == values.sum()
        assert row.mean_corrected == pytest.approx(values.mean() - 100.0, abs=1e-12)
        assert row.median_corrected == float(np.median(values)) - 100.0
        assert row.integrated_corrected == pytest.approx(values.sum() - values.size * 100.0, abs=1e-9)
        assert row.correction_missing_reason is None
    dim = next(row for row in table.rows if row.region_id == 6)
    assert dim.mean_corrected == -40.0 and dim.integrated_corrected == -40.0 * dim.area_px
    np.testing.assert_array_equal(image, original)
    np.testing.assert_array_equal(labels, original_labels)
    assert region_table_from_json(table.model_dump_json()) == table


def test_confluent_field_leaves_corrections_missing_without_failing():
    image = plane()
    labels = np.zeros(image.shape, np.uint32)
    labels[8:-8, 8:-8] = 1
    mask, record = automatic_background(image, labels)
    assert mask is None and record["reason"] == "automatic_background_insufficient_tiles"
    table = measure_regions_versioned({"ch1": image}, labels, {}, spec("ch1"))
    row = table.rows[0]
    assert row.mean == float(image[labels == 1].mean())
    assert (row.mean_corrected, row.median_corrected, row.integrated_corrected) == (None, None, None)
    assert row.correction_missing_reason == "automatic_background_insufficient_tiles"
    background = table.channel_provenance[0].background
    assert background.status == "not_established" and background.background_median is None
    assert background.confirmed is False


def test_quadrant_rule_requires_three_quadrants():
    image = plane()
    labels = np.zeros(image.shape, np.uint32)
    labels[:, 128:] = 1
    mask, record = automatic_background(image, labels)
    assert mask is None and record["reason"] == "automatic_background_insufficient_coverage"
    assert record["retained_tile_count"] >= 4 and record["quadrants"] == [0, 2]
    # Fewer than four full tiles never establishes a background.
    small = plane((63, 63))
    mask, record = automatic_background(small, np.zeros(small.shape, np.uint8))
    assert mask is None and record["reason"] == "automatic_background_insufficient_tiles"


def test_channels_fail_independently():
    image, labels = nuclei_field()
    flat = np.full(image.shape, 7, np.uint8)
    flat[:, 128:] = 200  # every tile in the right half is a shifted, rejected median
    flat[labels > 0] = 50
    table = measure_regions_versioned({"ch1": image, "ch2": flat}, labels, {}, spec("ch1", "ch2"))
    by_channel = {item.channel.channel_id: item.background for item in table.channel_provenance}
    assert by_channel["ch1"].status == "established"
    assert by_channel["ch2"].reason == "automatic_background_insufficient_coverage"
    assert all(row.mean_corrected is None for row in table.rows if row.channel_id == "ch2")
    assert all(row.mean_corrected is not None for row in table.rows if row.channel_id == "ch1")


def test_uneven_illumination_gives_one_global_median_and_records_its_spread():
    # Documented behaviour: a linear gradient is not removed. No tile is rejected,
    # b is the median of all retained pixels and the retained tile-median range
    # records the unevenness for review.
    y, x = np.indices((256, 256))
    image = (100 + x // 4).astype(np.uint16)
    mask, record = automatic_background(image, np.zeros(image.shape, np.uint8))
    assert mask is not None and mask.all()
    assert record["median_rejected_tile_count"] == 0 and record["dispersion_rejected_tile_count"] == 0
    assert float(np.median(image[mask])) == 131.5
    assert (record["retained_tile_median_min"], record["retained_tile_median_max"]) == (103.5, 159.5)


def test_diffuse_blob_is_excluded_and_rejected():
    y, x = np.indices((256, 256))
    blob = plane().astype(np.float64) + 400 * np.exp(-((y - 64) ** 2 + (x - 64) ** 2) / (2 * 25 ** 2))
    image = np.round(blob).astype(np.uint16)
    mask, record = automatic_background(image, np.zeros(image.shape, np.uint8))
    assert mask is not None and float(np.median(image[mask])) == 100.0
    assert record["median_rejected_tile_count"] > 0 and not mask[64, 64]
    assert record["quadrants"] == [1, 2, 3]


def test_field_wide_diffuse_signal_is_a_documented_limitation():
    # Diffuse signal covering most of the field cannot be distinguished from
    # background; the candidate reports that level, which is why it is never
    # recorded as human-confirmed.
    image = plane()
    image[:, 52:] += 200
    mask, record = automatic_background(image, np.zeros(image.shape, np.uint8))
    assert mask is not None and float(np.median(image[mask])) == 300.0
    assert record["median_rejected_tile_count"] > 0


def test_low_quantized_signal_is_not_excluded_by_zero_mad():
    y, x = np.indices((256, 256))
    image = (((x + 2 * y) % 7) == 0).astype(np.uint8)
    labels = np.zeros(image.shape, np.uint32)
    labels[square(image.shape, 128, 128, 10)] = 1
    image[labels > 0] = 2
    table = measure_regions_versioned({"ch1": image}, labels, {}, spec("ch1"))
    assert table.channel_provenance[0].background.background_median == 0.0
    assert table.rows[0].mean_corrected == 2.0


def test_deterministic_and_input_validation():
    image, labels = nuclei_field()
    first_mask, first = automatic_background(image, labels)
    second_mask, second = automatic_background(image.copy(), labels.copy())
    assert first == second
    np.testing.assert_array_equal(first_mask, second_mask)
    one = measure_regions_versioned({"ch1": image}, labels, {}, spec("ch1"))
    two = measure_regions_versioned({"ch1": image}, labels, {}, spec("ch1"))
    assert one.model_dump_json() == two.model_dump_json()
    with pytest.raises(ValueError, match="protocol_unknown"):
        automatic_background(image, labels, protocol="2.0.0")
    with pytest.raises(ValueError, match="region_source_shape_or_dtype_invalid"):
        automatic_background(image.astype(complex), labels)
    with pytest.raises(ValueError, match="region_background_exclusion_invalid"):
        automatic_background(image, labels[:10])


def test_additional_exclusion_is_recorded_and_used():
    image, labels = nuclei_field()
    extra = np.zeros(labels.shape, np.uint32)
    extra[:, :100] = 1
    table = measure_regions_versioned({"ch1": image}, labels, {}, spec("ch1"), background_exclusion=extra)
    background = table.channel_provenance[0].background
    assert background.additional_exclusion is True
    assert background.quadrants == (1, 3) and background.reason == "automatic_background_insufficient_coverage"
    raw = RegionMeasurementSpecV3(**{**spec("ch1").model_dump(), "protocol_version": "3.0.0",
                                     "measurement": RawIntensityPolicy(version="1.1.0", mode="raw_intensity")})
    with pytest.raises(ValueError, match="region_background_exclusion_invalid"):
        measure_regions_versioned({"ch1": image}, labels, {}, raw, background_exclusion=extra)


def test_confirmed_roi_and_automatic_candidate_are_never_mixed():
    image, labels = nuclei_field()
    with pytest.raises(ValueError, match="region_automatic_background_roi_conflict"):
        measure_regions_versioned({"ch1": image}, labels, {"ch1": labels == 0}, spec("ch1"))
    roi = {"polygon": [[0, 0], [10, 0], [10, 10]], "confirmed": True}
    with pytest.raises(ValidationError, match="region_automatic_background_roi_conflict"):
        RegionAnalysisRequest.model_validate({"recipe": RECIPE, "measurement": POLICY.model_dump(),
                                              "backgrounds": {"f1": {"ch1": roi}}})
    with pytest.raises(ValidationError, match="region_area_only_backgrounds_forbidden"):
        RegionAnalysisRequest.model_validate({"recipe": RECIPE, "measurement": {"version": "1.0.0", "mode": "area_only"},
                                              "backgrounds": {"f1": {"ch1": roi}}})


def test_recorded_table_rejects_confirmation_or_correction_tampering():
    image, labels = nuclei_field()
    payload = json.loads(measure_regions_versioned({"ch1": image}, labels, {}, spec("ch1")).model_dump_json())
    confirmed = json.loads(json.dumps(payload))
    confirmed["channel_provenance"][0]["background"]["confirmed"] = True
    with pytest.raises(ValueError):
        region_table_from_json(json.dumps(confirmed))
    shifted = json.loads(json.dumps(payload))
    shifted["rows"][0]["mean_corrected"] += 1
    with pytest.raises(ValueError):
        region_table_from_json(json.dumps(shifted))
    constants = json.loads(json.dumps(payload))
    constants["channel_provenance"][0]["background"]["constants"]["tile_size_px"] = 16
    with pytest.raises(ValueError):
        region_table_from_json(json.dumps(constants))
    relabelled = json.loads(json.dumps(payload))
    relabelled["protocol_version"] = "3.0.0"
    with pytest.raises(ValueError):
        region_table_from_json(json.dumps(relabelled))


def test_existing_policy_versions_keep_their_protocols_and_metrics():
    assert measurement_protocol(None) == "1.0.0"
    assert measurement_protocol(RegionMeasurementPolicy(version="1.0.0", mode="area_only")) == "2.0.0"
    assert measurement_protocol(RawIntensityPolicy(version="1.1.0", mode="raw_intensity")) == "3.0.0"
    assert measurement_protocol(POLICY) == "4.0.0"
    with pytest.raises(ValueError, match="region_metric_not_measured"):
        require_region_metric(RawIntensityPolicy(version="1.1.0", mode="raw_intensity"), "mean_corrected")
    require_region_metric(POLICY, "mean_corrected")
    with pytest.raises(ValidationError):
        AutomaticBackgroundPolicy(version="1.1.0", mode="automatic_background")


def test_versioned_downstream_methods_support_protocol_4_and_reject_mismatch():
    from cytellect_analysis.descriptive import region_report_measurement_policy
    from cytellect_analysis.region_exports import DEPENDENT_FORMAT, _request, bundle_format

    assert region_report_measurement_policy({"protocol_version": "4.0.0", "measurement": POLICY.model_dump()}) == POLICY
    with pytest.raises(ValueError, match="region_measurement_protocol_mismatch"):
        region_report_measurement_policy({"protocol_version": "3.0.0", "measurement": POLICY.model_dump()})
    config = {"analysis_kind": "region-2d", "field_ids": ["f1"], "recipe": RECIPE,
              "measurement": POLICY.model_dump(), "backgrounds": {}, "exclusions": [],
              "field_snapshot": {"f1": {}}}
    assert _request(config).measurement == POLICY
    assert bundle_format(POLICY) == DEPENDENT_FORMAT
    with pytest.raises(ValueError, match="region_bundle_snapshot_invalid"):
        _request({**config, "field_snapshot": {}})


def test_worker_records_automatic_unconfirmed_background(tmp_path, monkeypatch):
    from cytellect_worker.regions import run_region_analysis
    from test_api_worker import HEADERS, authenticated
    from test_region_api import tiff_bytes

    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "Synthetic fixture"}).json()["id"]
    image, labels = nuclei_field()
    specification = {"version": "1.1.0", "channels": [
        {"channel_id": "ch1", "label": "DAPI", "stain": "DAPI", "identity_source": "filename"}]}
    uploaded = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
                           data={"specification": json.dumps(specification)},
                           files={"ch0": ("synthetic.tif", tiff_bytes(image), "image/tiff")})
    assert uploaded.status_code == 201, uploaded.text
    fid = uploaded.json()["id"]
    monkeypatch.setattr("cytellect_worker.regions.detect_nuclei", lambda *a, **k: (labels, {"engine": "test-fixture"}))
    roi = {"polygon": [[0, 0], [10, 0], [10, 10]], "confirmed": True}
    rejected = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json={
        "field_ids": [fid], "recipe": RECIPE, "measurement": POLICY.model_dump(), "backgrounds": {fid: {"ch1": roi}}})
    assert rejected.status_code == 422
    response = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json={
        "field_ids": [fid], "recipe": RECIPE, "measurement": POLICY.model_dump(), "backgrounds": {}})
    assert response.status_code == 202, response.text
    claimed = app.state.store.claim()
    output = app.state.store.safe_path("results", claimed["id"])
    run_region_analysis(app.state.store, settings, claimed, output)
    assert app.state.store.finish(claimed, app.state.store.relative_path(output))
    measured = client.get(f"/v1/revisions/{response.json()['revision_id']}/region-measurements")
    assert measured.status_code == 200, measured.text
    report = measured.json()
    assert report["protocol_version"] == "4.0.0" and report["field_failures"] == []
    table = report["field_tables"][fid]
    background = table["channel_provenance"][0]["background"]
    assert background["background_source"] == "automatic_candidate" and background["confirmed"] is False
    assert background["background_median"] == 100.0 and background["additional_exclusion"] is False
    row = next(item for item in table["rows"] if item["region_id"] == 6)
    assert row["mean_corrected"] == -40.0
    assert region_report_from_json(json.dumps(report)).protocol_version == "4.0.0"
    assert not list(output.glob("*/background-*.npy"))
    client.close()
    app.state.store.engine.dispose()


def both_ways(calculate, monkeypatch):
    results = []
    for paths in (",", "measurement"):
        monkeypatch.setenv("CYTELLECT_FAST_PATHS", paths)
        results.append(calculate())
    return results


def assert_same_record(image, regions, monkeypatch):
    (mask, record), (new_mask, new_record) = both_ways(lambda: automatic_background(image, regions), monkeypatch)
    assert json.dumps(record) == json.dumps(new_record)
    np.testing.assert_array_equal(mask, new_mask, strict=True)


@pytest.mark.parametrize("field", FIELDS)
def test_integer_images_give_the_same_record(field, monkeypatch):
    labels = np.load(PUBLIC / "baseline/outlines.npz")[f"{field}/nuclei"]
    images = {f"ch{index}": tifffile.imread(PUBLIC / name) for index, name in enumerate(FIELDS[field], 1)}
    for image in images.values():
        assert_same_record(image, labels, monkeypatch)
        assert_same_record(image, np.zeros_like(labels), monkeypatch)
        for height, width in ((127, 191), (129, 192), (31, 400), (96, 5)):  # too few tiles, odd and even sizes
            assert_same_record(image[-height:, -width:], labels[-height:, -width:], monkeypatch)
    # Every other nucleus is measured, and all of them stay out of the background.
    table, new_table = both_ways(lambda: measure_regions_versioned(
        images, np.where(labels % 2, labels, 0), {}, spec(*images), background_exclusion=labels), monkeypatch)
    assert {item.background.status for item in table.channel_provenance} == {"established"}
    assert table.model_dump_json() == new_table.model_dump_json()


# Synthetic numbers and labels, only to check the arithmetic where a public image has no such case.
SIDE = (160, 160)
BETWEEN = np.where(np.indices(SIDE).sum(axis=0) % 2, 7, 8)  # as many pixels at 7 as at 8: their median is 7.5
CORNERS = np.zeros(SIDE, np.uint32)
CORNERS[0, 0], CORNERS[-1, 77] = 4_000_000_000, 5
SPOTS = np.zeros(SIDE, bool)
SPOTS[::40, ::40] = True
EDGES = {
    "no region": (plane(SIDE), np.zeros(SIDE, np.uint32)), "only regions": (plane(SIDE), np.ones(SIDE, np.uint32)),
    "single pixels at the border": (plane(SIDE), CORNERS), "single pixels of a mask": (plane(SIDE), SPOTS),
    "8 bits": (plane(SIDE).astype(np.uint8), SPOTS), "between two values": (BETWEEN.astype(np.uint16), CORNERS),
    "one value": (np.full(SIDE, 9, np.uint16), SPOTS), "zero": (np.zeros(SIDE, np.uint8), CORNERS),
    "saturated, 8 bits": (np.full(SIDE, 255, np.uint8), SPOTS), "saturated": (np.full(SIDE, 65535, np.uint16), SPOTS),
    "partly saturated": (np.where(BETWEEN == 7, 65535, 65532).astype(np.uint16), CORNERS),
    "one row": (plane((1, 160)), SPOTS[:1]), "one column": (plane((160, 1)), SPOTS[:, :1]),
}


@pytest.mark.parametrize("case", EDGES)
def test_edge_cases_give_the_same_record(case, monkeypatch):
    image, regions = EDGES[case]
    assert_same_record(image, regions, monkeypatch)
    assert_same_record(image[1:, 1:], regions[1:, 1:], monkeypatch)


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
def test_counting_and_sorting_give_the_medians(dtype):
    """Synthetic numbers over the whole range of the pixels, with odd and even numbers of kept ones."""
    values = np.random.default_rng(8).integers(0, np.iinfo(dtype).max, (50, 1024), dtype, endpoint=True)
    kept = np.random.default_rng(3).random(values.shape) < 0.95
    np.testing.assert_array_equal(_sorted_tile_levels(values, kept), _tile_levels(values, kept), strict=True)
    pixels = [tile[used] for tile, used in zip(values, kept)]
    assert [_counted_level(tile) for tile in pixels] == [_level(tile) for tile in pixels]


@pytest.mark.parametrize("shape", [(40, 60), (5, 40), (40, 5), (1, 1)])
def test_the_margin_is_every_pixel_within_eight_pixels(shape):
    regions = np.zeros(shape, np.uint32)
    centres = [(0, 0), (shape[0] // 2, shape[1] // 2), (shape[0] - 1, shape[1] // 3)]
    for row, column in centres:
        regions[row, column] = 7
    expected = np.any([disk(shape, row, column, 8) for row, column in centres], axis=0)
    np.testing.assert_array_equal(perinuclear(regions), expected, strict=True)
    assert not perinuclear(np.zeros(shape, np.uint32)).any()


@pytest.mark.parametrize(("paths", "unused"), [
    (",", ("perinuclear", "_counted_level", "_sorted_tile_levels", "_twice_median")),
    ("measurement", ("_perinuclear_by_distance", "_level", "_tile_levels"))])
def test_the_switch_chooses_the_way(paths, unused, monkeypatch):
    image, labels = nuclei_field()
    margins = []
    monkeypatch.setattr(background_candidate, "perinuclear", lambda regions: margins.append(perinuclear(regions)) or margins[-1])
    for name in unused:
        monkeypatch.setattr(background_candidate, name, None)
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", paths)
    table = measure_regions_versioned({"ch1": image, "ch2": image.T.copy()}, labels, {}, spec("ch1", "ch2"))
    assert [item.background.background_median for item in table.channel_provenance] == [100.0, 100.0]
    # The new way finds the margin once for all channels, and no channel changes it.
    assert len(margins) == (paths == "measurement")
    assert all((margin == perinuclear(labels)).all() for margin in margins)
