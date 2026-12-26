"""The ring around a nucleus 1.0.0 (stain_ring.py) on registered public images, and policy 1.4.0 that saves it."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis.masks import region_boxes
from cytellect_analysis.recalibration import recalibrated_report
from cytellect_analysis.region_measurement_v2 import (
    RegionMeasurementSpecV3,
    measure_regions_versioned,
    region_table_from_json,
)
from cytellect_analysis.region_policy import RawIntensityPolicy
from cytellect_analysis.regions import Calibration2D, ObservedChannelSpec, RegionSetSpec
from cytellect_analysis.stain_ring import measure_rings, ring_size
from scipy import ndimage

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"
SIZE = Calibration2D(pixel_size_x_um=.8, pixel_size_y_um=.8, source="entered")


def image(well="A01"):
    return {stain: tifffile.imread(PUBLIC / f"bbbc013/{well}-{stain}.tif") for stain in ("dapi", "gfp")}


def outlines(well="A01"):
    with np.load(PUBLIC / "baseline/outlines.npz") as saved:
        return saved[f"bbbc013/{well}/nuclei"].astype(np.uint32)


def table(version, labels, channels, *, calibration=SIZE, region_set="nuclei"):
    return measure_regions_versioned(channels, labels, {}, RegionMeasurementSpecV3(
        measurement=RawIntensityPolicy(version=version, mode="raw_intensity"), field_id="f1", analysis_revision_id="r1", calibration=calibration,
        region_set=RegionSetSpec(region_set_id=region_set, label="Nuclei", mask_revision_id="m1", source="imported"),
        channels=tuple(ObservedChannelSpec(channel_id=cid, label=cid, identity_source="unresolved") for cid in channels)))


@pytest.mark.parametrize("steps", [(.8, .8), (.5, 1.1), (4.0, 4.0)])
def test_rings_are_those_of_the_definition(steps):
    """The definition over the whole image, with the distance to every nucleus one by one; also for pixels that are no squares
    and for such that are wider than the ring."""
    labels, planes = outlines()[:220, :220], {name: plane[:220, :220] for name, plane in image().items()}
    size = ring_size(labels, Calibration2D(pixel_size_y_um=steps[0], pixel_size_x_um=steps[1], source="entered"))
    ids = np.unique(labels)[1:]
    distances = np.stack([ndimage.distance_transform_edt(labels != label, sampling=steps) for label in ids])
    nearest = np.sort(distances, axis=0)
    alone = nearest[0] < nearest[1]
    found = measure_rings(planes, labels, region_boxes(labels), size)
    assert list(found) == ids.tolist() and sum(ring.pixels["gfp"] > 0 for ring in found.values()) > 20
    for own, label in zip(distances, ids.tolist(), strict=True):
        ring = (labels == 0) & (own == nearest[0]) & alone & (own > size.gap_um) & (own <= size.reach_um)
        for name, plane in planes.items():
            assert found[label].pixels[name] == ring.sum()
            assert found[label].mean[name] == (plane[ring].astype(float).mean() if ring.any() else None)


def test_a_policy_with_rings_changes_no_other_value_and_older_tables_keep_every_byte():
    """The hashes are those of the code before there were rings."""
    before = {("A01", "1.1.0"): "831a5318977b091bbce6b13b37248db1965e86ae01fddaa7a4bbd7b7327c7d07",
              ("A01", "1.3.0"): "51a1f80dad015507c272961e3140f533a6cafcba6b0c17b229338ca4033f5d14",
              ("A12", "1.3.0"): "71d8dc959c0f3087b699a3cdd43a99914ee178f59b19dec31ee4d68db2c483a2"}
    for (well, version), expected in before.items():
        assert hashlib.sha256(table(version, outlines(well), image(well), calibration=None).model_dump_json().encode()).hexdigest() == expected
    earlier, now = (table(version, outlines(), image()) for version in ("1.3.0", "1.4.0"))
    assert "ring" not in earlier.model_dump_json()
    new, old = json.loads(now.model_dump_json()), json.loads(earlier.model_dump_json())
    assert new.pop("ring")["pixel_size_from"] == "calibration"
    for row in new["rows"]:
        assert row.pop("ring_px") >= 0
        row.pop("ring_mean", None)
    new["measurement"]["version"] = "1.3.0"
    assert new == old
    assert region_table_from_json(now.model_dump_json()) == now


def test_a_table_says_what_its_policy_says():
    now, earlier = (table(version, outlines(), image()).model_dump_json() for version in ("1.4.0", "1.3.0"))
    for wrong in (now.replace('"version":"1.4.0"', '"version":"1.3.0"'), earlier.replace('"version":"1.3.0"', '"version":"1.4.0"'),
                  now.replace('"ring_px":', '"ring_px":0,"was":', 1)):
        with pytest.raises(ValueError):
            region_table_from_json(wrong)
    # Only nuclei have a cell around them: outlines of cells are measured as before.
    cells = table("1.4.0", outlines(), image(), region_set="cells")
    assert cells.ring is None and "ring" not in cells.model_dump_json()


def test_outlines_without_a_cell_around_them_stop_nothing():
    planes, nuclei = image(), outlines()
    none = table("1.4.0", np.zeros_like(nuclei), planes)
    assert (none.status, none.rows) == ("no_regions", ()) and region_table_from_json(none.model_dump_json()) == none
    # Specks of one pixel, without a pixel size: the assumed one is then far from the truth, and the ring is one pixel wide.
    specks = np.zeros_like(nuclei)
    specks[5::40, 7::40] = np.arange(1, specks[5::40, 7::40].size + 1).reshape(specks[5::40, 7::40].shape)
    found = table("1.4.0", specks, planes, calibration=None)
    assert found.ring.pixel_size_from == "nuclei" and {row.ring_px for row in found.rows} == {4}
    # Nuclei without any gap between them, and one that fills the image.
    for crowded in (np.arange(1, nuclei.size + 1, dtype=np.uint32).reshape(nuclei.shape)[:40, :40], np.ones((40, 40), np.uint32)):
        found = table("1.4.0", crowded, {name: plane[:40, :40] for name, plane in planes.items()})
        assert found.status == "measured" and all((row.ring_px, row.ring_mean) == (0, None) for row in found.rows)
        assert region_table_from_json(found.model_dump_json()) == found
    # Pixels without a number belong to no ring.
    broken = {name: np.where(nuclei > 0, plane, np.nan).astype(np.float32) for name, plane in planes.items()}
    assert {row.ring_px for row in table("1.4.0", nuclei, broken).rows} == {0}


def test_a_pixel_size_that_is_corrected_later_leaves_the_measured_ring():
    now = json.loads(table("1.4.0", outlines(), image()).model_dump_json())
    corrected = recalibrated_report({"field_tables": {"f1": now}}, "f1", {"pixel_size_x_um": .4, "pixel_size_y_um": .4, "source": "entered"})["field_tables"]["f1"]
    assert corrected["ring"] == now["ring"] and [row["ring_mean"] for row in corrected["rows"] if row["ring_px"]] == [row["ring_mean"] for row in now["rows"] if row["ring_px"]]
    assert region_table_from_json(json.dumps(corrected)).calibration.pixel_size_x_um == .4
