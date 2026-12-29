"""After the correction of an outline only what it touched is measured again, and the files are those of a whole measurement.

The images are public ones (fixtures/public) with the outlines that were saved for them; what a detector would find is given."""
from __future__ import annotations

import shutil
import time
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import field_bands, region_measurement_v2
from cytellect_analysis.masks import contours, region_boxes
from cytellect_analysis.region_contracts import (
    RegionCellposeRecipe,
    RegionCompartmentRecipe,
    RegionFieldMetadata,
    RegionImageInfo,
    RegionNuclearRecipe,
)
from cytellect_api.config import Settings
from cytellect_api.db import Store, fields, revisions, workspaces
from cytellect_api.storage import read_json, write_json
from cytellect_worker import regions
from skimage import measure
from skimage.filters import gaussian
from sqlalchemy import update
from test_region_worker import _record

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"
SMALL = "ds6b-30min-cis100-294-nuclear-640"
POLICIES = {"area": {"version": "1.0.0", "mode": "area_only"}, "raw": {"version": "1.1.0", "mode": "raw_intensity"},
            "raw with levels": {"version": "1.3.0", "mode": "raw_intensity"},
            "raw with rings": {"version": "1.4.0", "mode": "raw_intensity"}, "automatic": {"version": "1.2.0", "mode": "automatic_background"}, "confirmed": None}
WAYS = ",", "measurement,corrections"


def dark_parts(plane, nuclei):
    """Outlines inside nuclei from the image itself: the darkest fifth of every nucleus, in pieces."""
    plane, dark = gaussian(plane, 1.5, preserve_range=True), np.zeros(nuclei.shape, bool)
    for nucleus, box in region_boxes(nuclei).items():
        inside = nuclei[box] == nucleus
        dark[box] |= inside & (plane[box] <= np.percentile(plane[box][inside], 20))
    pieces, step = measure.label(dark, connectivity=1), int(nuclei.max()) + 1
    joined = pieces * step + nuclei  # a piece of two touching nuclei is two
    kept = [label for label, count in zip(*np.unique(joined[dark], return_counts=True), strict=True) if count >= 9]
    return np.where(dark & np.isin(joined, kept), np.searchsorted(kept, joined) + 1, 0).astype(np.uint32)


def public_field(name):
    """The planes of a field and its nuclei: 8 bits, two stains and many saturated pixels; or 16 bits."""
    files = {"many": ("bbbc013/A12", {"dna": "bbbc013/A12-dapi.tif", "gfp": "bbbc013/A12-gfp.tif"}),
             "few": (f"nuclear-scale/{SMALL}", {"dna": f"nuclear-scale/{SMALL}.tif"})}[name]
    part = slice(320 if name == "many" else 480)  # still 60 and 6 nuclei, some of them at the edge
    planes = {cid: tifffile.imread(PUBLIC / file)[part, part].copy() for cid, file in files[1].items()}
    return ({**planes, "gfp": planes.get("gfp", planes["dna"][::-1].copy())},  # the second colour of the other one: the image, turned over
            np.load(PUBLIC / "baseline/outlines.npz")[f"{files[0]}/nuclei"][part, part].copy())


@pytest.fixture
def root(tmp_path):
    """A folder that goes with the test: a chain of corrections writes a hundred megabytes."""
    yield tmp_path
    shutil.rmtree(tmp_path, ignore_errors=True)


class Workspace:
    """One field in a store. Every revision is calculated in both ways; the results of the new one are what follows from."""

    def __init__(self, root, planes, found, monkeypatch, *, added=None, limits=None):
        self.store, self.settings = Store(root / "private"), Settings(root / "private", fiji_executable=None)
        self.root, self.channels, self.patch, self.reused = root, list(planes), monkeypatch, []
        folder = self.store.safe_path("workspaces", "w", "fields", "f1")
        folder.mkdir(parents=True)
        for index, (cid, plane) in enumerate(planes.items()):
            tifffile.imwrite(folder / f"ch{index}.tif", plane, photometric="minisblack")
            np.save(folder / f"channel-{cid}.npy", plane)
        for cid, plane in (added or {}).items():
            np.save(folder / f"outline-{cid}.npy", plane)
        shape = next(iter(planes.values())).shape
        self.background = [[0, 0], [shape[1], 0], [shape[1], shape[0]], [0, shape[0]]]
        info = RegionImageInfo.model_validate({
            "shape": list(shape), "calibration": {"pixel_size_x_um": 0.108, "pixel_size_y_um": 0.11, "confirmed": True},
            "channels": [{"channel_id": cid, "label": cid, "stain": "Hoechst" if cid == "dna" else None, "identity_confirmed": True,
                          **({"acquisition_saturation_value": limits[cid], "acquisition_saturation_confirmed": True}
                             if limits and cid in limits else {})} for cid in planes],
            "inputs": {f"ch{index}": _record(folder / f"ch{index}.tif") for index in range(len(planes))},
            "channel_arrays": {cid: _record(folder / f"channel-{cid}.npy") for cid in planes},
            "outline_arrays": {cid: _record(folder / f"outline-{cid}.npy") for cid in added or {}},
            **({"reading": {
                "version": "field-reading/1.0.0", "import_id": "i1", "sources": [{"path": "two.tif", "sha256": "0" * 64, "bytes": 1}],
                "format": "TIFF", "reader": "tifffile", "form": "two planes", "heights": {"mode": "projection", "first": 0, "last": 1, "count": 2},
                "colours": [{"channel_id": cid, "number": number} for number, cid in enumerate(planes)]}} if added else {}),
        }).model_dump(mode="json")
        self.field = {"id": "f1", "workspace_id": "w", "metadata": RegionFieldMetadata().model_dump(mode="json"),
                      "image_info": info, "synthetic": False}
        now = time.time()
        with self.store.transaction() as conn:
            conn.execute(workspaces.insert().values(id="w", owner="o", title="test", created=now, expires=now + 3600, deleted=False, bytes=0))
            conn.execute(fields.insert().values(**self.field))
        states = {str(nucleus): "candidate" if (found["nucleoli"][found["nuclei"] == nucleus] > 0).any() else "no_candidate"
                  for nucleus in region_boxes(found["nuclei"])}
        monkeypatch.setattr(regions, "detect_nuclei", lambda *_, **__: (found["nuclei"].copy(), {"engine": "saved outlines"}))
        monkeypatch.setattr(regions, "detect_cellpose", lambda *_, **__: (found["cell"].copy(), {"engine": "saved outlines"}))
        monkeypatch.setattr(regions, "detect_compartments", lambda *, nuclei, **_: (
            {"nucleoli": found["nucleoli"].copy(), "nucleoplasm": np.where(found["nucleoli"], 0, nuclei)}, {"nucleolar_states": states}))
        look = regions._unchanged
        monkeypatch.setattr(regions, "_unchanged", lambda *args, **options: self.reused.append(look(*args, **options)) or self.reused[-1])

    def settings_of(self, target, measurement, nucleoli="nucleoli"):
        stain = {"region_set_id": target, "label": target, "defining_channel_id": self.channels[-1],
                 "nuclear_revision_id": "nuclei", "nuclear_channel_id": "dna"}
        recipe = {"nuclei": lambda: RegionNuclearRecipe(region_set_id="nuclei", label="nuclei", defining_channel_id="dna",
                                                        nuclear_stain_confirmed=True),
                  "cell": lambda: RegionCellposeRecipe(**stain),
                  "nucleoli": lambda: RegionCompartmentRecipe(**stain, compartment="nucleoli"),
                  "nucleoplasm": lambda: RegionCompartmentRecipe(**stain, compartment="nucleoplasm", nucleolar_revision_id=nucleoli)}[target]()
        policy = POLICIES[measurement]
        return {"analysis_kind": "region-2d", "recipe": recipe.model_dump(mode="json"), "field_ids": ["f1"],
                "field_snapshot": {"f1": self.field}, "exclusions": [], **({"measurement": policy} if policy else {}),
                "backgrounds": {} if policy else {"f1": {cid: {"polygon": self.background, "confirmed": True} for cid in self.channels}}}

    def row(self, rid, config, **values):
        return {"id": rid, "workspace_id": "w", "config": config, "state": "running", "reviewed": False, "created": 1.0,
                "parent_id": config.get("reuse_revision"), **values}

    def run(self, rid, config, output, correction=None, paths=WAYS[1]):
        self.patch.setenv("CYTELLECT_FAST_PATHS", paths)
        # As for a correction that is saved only when it has succeeded, the database does not know the revision yet.
        regions.run_region_analysis(self.store, self.settings, {"revision_id": rid, "workspace_id": "w"}, output,
                                    revision=self.row(rid, config), correction=correction)

    def first(self, rid, config):
        output = self.store.safe_path("results", rid)
        self.run(rid, config, output)
        self.save(rid, config)

    def save(self, rid, config):
        with self.store.transaction() as conn:
            conn.execute(revisions.insert().values(**self.row(rid, config, state="succeeded", result_dir=f"results/{rid}")))
        assert read_json(self.store.safe_path("results", rid, "measurements.json"))["field_failures"] == []

    def corrected(self, rid, config, replaced=None):
        """Both ways give the same files. Returns whether the new one took rows from the saved table."""
        whole, output = self.root / "whole" / rid, self.store.safe_path("results", rid)
        self.run(rid, config, whole, paths=WAYS[0])
        self.reused.clear()
        self.run(rid, config, output, regions.Correction(replaced and self.store.one(revisions, id=replaced)))
        assert files(whole) == files(output)
        shutil.rmtree(whole, ignore_errors=True)
        self.save(rid, config)
        return self.reused[-1] is not None

    def labels(self, rid):
        return np.load(self.store.safe_path("results", rid, "f1", "labels.npy"))


def files(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


def edited(config, parent, operation, ids=(), polygon=()):
    return {**config, "reuse_revision": parent, "region_edit": {
        "field_id": "f1", "region_set_id": config["recipe"]["region_set_id"], "operation": operation, "ids": [int(i) for i in ids],
        "polygon": [[float(x), float(y)] for x, y in polygon], "expected_mask_revision_id": None}}


def shrunk(labels, region, share=0.8):
    """The outline of a region, drawn closer to its middle."""
    points = np.array(max((item["points"] for item in contours(labels, only=(region,))), key=len))
    middle = points.mean(axis=0)
    return middle + (points - middle) * share


def free_square(labels, within=None, side=6):
    """A square in which no region lies, and that lies in one nucleus where ``within`` gives the nuclei."""
    for y in range(0, labels.shape[0] - side, 3):
        for x in range(0, labels.shape[1] - side, 3):
            place = slice(y, y + side), slice(x, x + side)
            if not labels[place].any() and (within is None or within[y, x] and (within[place] == within[y, x]).all()):
                return [[x, y], [x + side, y], [x + side, y + side], [x, y + side]]
    raise AssertionError("no room")


def neighbours(labels, nuclei=None):
    """Two regions that lie next to each other (of one nucleus)."""
    boxes = region_boxes(labels)
    middles = {label: np.array([(ys.start + ys.stop) / 2, (xs.start + xs.stop) / 2]) for label, (ys, xs) in boxes.items()}
    parent = {label: 0 if nuclei is None else int(nuclei[labels == label][0]) for label in boxes}
    return min(((one, two) for one in boxes for two in boxes if one < two and parent[one] == parent[two]),
               key=lambda pair: float(np.linalg.norm(middles[pair[0]] - middles[pair[1]])))


def chain(space, target, measurement, nuclei=None):
    """Every correction one after the other, then one more from an earlier version, as after undoing. Yields the versions."""
    base = space.settings_of(target, measurement)
    given = nuclei if target == "nucleoli" else None
    labels = space.labels(target)
    boxes = region_boxes(labels)
    at_edge = next((label for label, (ys, xs) in boxes.items() if ys.start == 0 or xs.start == 0), next(iter(boxes)))
    largest = max(boxes, key=lambda label: np.count_nonzero(labels[boxes[label]] == label))
    ys, xs = boxes[largest]
    half = [[xs.start, ys.start], [(xs.start + xs.stop) // 2, ys.start], [(xs.start + xs.stop) // 2, ys.stop], [xs.start, ys.stop]]
    beside = neighbours(labels, given)
    steps = [("replace", (largest,), shrunk(labels, largest)), ("replace", (largest,), shrunk(labels, largest, 0.9)),
             ("replace", (at_edge,), shrunk(labels, at_edge, 0.7)), ("add", (), None), ("split", (largest,), half),
             ("merge", beside, ()), ("delete", (beside[0],), ())]
    last = target
    for number, (operation, ids, polygon) in enumerate(steps):
        rid = f"{target}-{number}"
        square = free_square(space.labels(last), given) if polygon is None else polygon
        assert space.corrected(rid, edited(base, last, operation, ids, square))
        yield rid
        last = rid
    excluded = {**base, "reuse_revision": last, "exclusions": [{"field_id": "f1", "region_id": next(iter(region_boxes(space.labels(last)))), "reason": "out of focus"}]}
    assert space.corrected(f"{target}-excluded", excluded)
    undone = edited(base, f"{target}-2", "delete", (largest,))
    assert space.corrected(f"{target}-undone", undone)


def of_type(planes, dtype):
    """The same pixels as fractions of the range, one of them without a number; or as numbers of 32 bits around zero."""
    if dtype is np.float32:
        planes = {cid: plane.astype(dtype) / np.iinfo(plane.dtype).max for cid, plane in planes.items()}
        planes["dna"][::16, ::16] = np.nan
    return {cid: plane.astype(dtype) - (300 if dtype is np.int32 else 0) for cid, plane in planes.items()} if dtype else planes


@pytest.mark.parametrize(("name", "dtype", "band", "measurement"), [
    *(("many", None, None, measurement) for measurement in POLICIES), *(("few", None, None, measurement) for measurement in POLICIES),
    *(("few", np.float32, None, measurement) for measurement in ("raw", "raw with levels", "raw with rings", "automatic", "confirmed")),
    ("few", np.int32, 480 * 160, "automatic"), ("few", np.int32, 480 * 160, "raw with levels"), ("many", None, 320 * 96, "automatic"),
    ("many", None, 320 * 96, "raw with levels"), ("many", None, 320 * 96, "raw with rings"),
    ("many", None, 320 * 96, "confirmed")])
def test_a_correction_writes_the_files_of_a_full_measurement(name, dtype, band, measurement, root, monkeypatch):
    planes, nuclei = public_field(name)
    if band:  # as a field of more than 4,096 x 4,096 pixels
        monkeypatch.setattr(field_bands, "BAND_PIXELS", band)
    planes, nucleoli = of_type(planes, dtype), dark_parts(planes["dna"], nuclei)
    space = Workspace(root, planes, {"nuclei": nuclei, "nucleoli": nucleoli, "cell": nuclei}, monkeypatch,
                      limits={"dna": 3729} if name == "few" and dtype is None and measurement == "raw" else None)
    height, width = nuclei.shape
    space.background = [[width - x, height - y] for x, y in free_square(nuclei[::-1, ::-1], side=12)]  # where nothing is added
    for target in ("nuclei", "nucleoli", "cell"):
        space.first(target, space.settings_of(target, measurement))
    space.first("plasm", space.settings_of("nucleoplasm", measurement))
    for _ in chain(space, "nuclei", measurement):
        pass
    for _ in chain(space, "cell", measurement):
        pass
    plasm = "plasm"
    for rid in chain(space, "nucleoli", measurement, nuclei):  # after each the nucleoplasm is made again
        assert space.corrected(f"plasm-{rid}", space.settings_of("nucleoplasm", measurement, rid), plasm)
        plasm = f"plasm-{rid}"


@pytest.fixture
def corrected_nucleus(root, monkeypatch):
    """A field with automatic background, its nuclei and the settings after which one of them is gone."""
    planes, nuclei = public_field("few")
    space = Workspace(root, planes, {"nuclei": nuclei, "nucleoli": dark_parts(planes["dna"], nuclei)}, monkeypatch)
    config = space.settings_of("nuclei", "automatic")
    space.first("nuclei", config)
    return space, edited(config, "nuclei", "delete", (next(iter(region_boxes(nuclei))),))


def test_only_the_touched_regions_are_measured(corrected_nucleus, monkeypatch):
    space, config = corrected_nucleus
    read = []
    values = region_measurement_v2.region_values
    monkeypatch.setattr(region_measurement_v2, "region_values", lambda *args: read.append(1) or values(*args))
    nuclei = space.labels("nuclei")
    largest = max(region_boxes(nuclei), key=lambda label: np.count_nonzero(nuclei == label))
    config["region_edit"].update(operation="replace", ids=[int(largest)], polygon=shrunk(nuclei, largest).tolist())
    space.run("one", config, space.root / "one", regions.Correction())
    assert len(read) == 2  # one nucleus in two colours
    # Without the switch, or for whoever does not ask for it, everything is measured.
    space.run("one", config, space.root / "all", regions.Correction(), paths=",")
    space.run("one", config, space.root / "all-2")
    assert len(read) == 2 + 2 * 2 * len(region_boxes(nuclei))
    assert files(space.root / "one") == files(space.root / "all") == files(space.root / "all-2")


def spoiled(change):
    """The change of a saved report that the table is no longer to be taken from, and that another value in it would show."""
    def spoil(space):
        path = space.store.safe_path("results", "nuclei", "measurements.json")
        report = read_json(path)
        table = report["field_tables"]["f1"]
        change(table)
        for row in table["rows"]:
            row["touches_border"] = not row["touches_border"]
        write_json(path, report)
    return spoil


def other_software(**changes):
    """The table was made by another code, or by the same code with another Python or, of another commit, other libraries."""
    def spoil(space):
        path = space.store.safe_path("results", "nuclei", "provenance.json")
        record = read_json(path)
        write_json(path, {**record, "software": {**record["software"], **changes}})
    return spoil


@pytest.mark.parametrize("spoil", [
    spoiled(lambda table: table["channel_provenance"].reverse()),
    spoiled(lambda table: table["channel_provenance"][1].update(pixel_sha256="0" * 64)),
    spoiled(lambda table: table.update(mask_sha256="0" * 64)),
    spoiled(lambda table: table["calibration"].update(pixel_size_x_um=0.108 * (1 + 1e-15))),
    other_software(source_sha256="0" * 64), other_software(git_commit="0" * 40), other_software(python="3.0.0"),
], ids=["order of the channels", "pixels", "outlines", "pixel size", "other code", "other commit", "other Python"])
def test_a_table_of_something_else_is_not_used(spoil, corrected_nucleus, monkeypatch):
    space, config = corrected_nucleus
    spoil(space)
    monkeypatch.setattr(regions, "checked_outlines", lambda path, config: read_json(path))
    assert not space.corrected("changed", config)


@pytest.mark.parametrize("before", ["area", "raw", "raw with levels", "raw with rings", "confirmed"])
def test_a_table_of_another_policy_is_not_used(before, corrected_nucleus):
    """As when the background was changed: the outlines stay, and the values are others."""
    space, config = corrected_nucleus
    space.first("other", {**space.settings_of("nuclei", before), "reuse_revision": "nuclei",
                          "backgrounds": {"f1": {cid: {"polygon": [[0, 0], [9, 0], [9, 9], [0, 9]], "confirmed": True} for cid in space.channels}}
                          if before == "confirmed" else {}})
    assert not space.corrected("changed", {**config, "reuse_revision": "other"})


def test_the_nucleoplasm_of_another_image_or_with_lost_files_is_not_used(corrected_nucleus):
    space, _ = corrected_nucleus
    space.first("nucleoli", space.settings_of("nucleoli", "raw"))
    plasm = space.settings_of("nucleoplasm", "raw")
    space.first("plasm", plasm)
    first = next(iter(region_boxes(space.labels("nucleoli"))))
    assert space.corrected("edited", edited(space.settings_of("nucleoli", "raw"), "nucleoli", "delete", (first,)))
    again = space.settings_of("nucleoplasm", "raw", "edited")
    assert space.corrected("used", again, "plasm")
    other = {**plasm, "field_snapshot": {"f1": {**space.field, "image_info": {**space.field["image_info"], "recorded_bits": {"dna": 12}}}}}
    with space.store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == "plasm").values(config=other))
    assert not space.corrected("other", again, "plasm")
    np.save(space.store.safe_path("results", "used", "f1", "labels.npy"), np.zeros((3, 3), np.uint32))
    assert not space.corrected("lost", again, "used")


@pytest.mark.parametrize(("operation", "reason"), [("replace", "overlap_requires_explicit_merge"),
                                                   ("add", "region_background_overlaps_measured_regions")])
def test_a_correction_that_is_refused_is_refused_in_the_same_way(operation, reason, corrected_nucleus):
    space, _ = corrected_nucleus
    nuclei = space.labels("nuclei")
    space.background = free_square(nuclei)
    config = space.settings_of("nuclei", "confirmed")
    space.first("confirmed", config)
    one, two = list(region_boxes(nuclei))[:2]
    ids, polygon = ((one,), shrunk(nuclei, two)) if operation == "replace" else ((), space.background)
    with pytest.raises(AssertionError, match=reason):  # raised once the files of both ways have been compared
        space.corrected("refused", edited(config, "confirmed", operation, ids, polygon))


def test_the_level_of_the_background_is_that_of_the_corrected_outlines(corrected_nucleus):
    """The rows are taken from the saved table, the background of the field is not: it lies where no nucleus is now."""
    space, _ = corrected_nucleus
    config = space.settings_of("nuclei", "raw with levels")
    space.first("levels", config)
    nuclei = space.labels("nuclei")
    largest = max(region_boxes(nuclei), key=lambda label: np.count_nonzero(nuclei == label))
    assert space.corrected("fewer", edited(config, "levels", "delete", (largest,)))
    before, after = (read_json(space.store.safe_path("results", rid, "measurements.json"))["field_tables"]["f1"] for rid in ("levels", "fewer"))
    for one, other in zip(before["channel_provenance"], after["channel_provenance"], strict=True):
        assert one["background"]["level"] is not None and other["background"]["blocks_used"] > one["background"]["blocks_used"]
        assert other["background"]["exclusion_mask_sha256"] != one["background"]["exclusion_mask_sha256"]


def test_the_rings_beside_a_corrected_nucleus_are_measured_again(corrected_nucleus):
    """A ring ends at the next nucleus: the one beside a nucleus that was removed grows, though its own outline is the same."""
    space, _ = corrected_nucleus
    config = space.settings_of("nuclei", "raw with rings")
    space.first("rings", config)
    gone = neighbours(space.labels("nuclei"))[0]
    assert space.corrected("fewer", edited(config, "rings", "delete", (gone,)))
    before, after = ({(row["region_id"], row["channel_id"]): row["ring_px"] for row in read_json(
        space.store.safe_path("results", rid, "measurements.json"))["field_tables"]["f1"]["rows"]} for rid in ("rings", "fewer"))
    assert set(before) - set(after) == {(gone, cid) for cid in space.channels} and any(after[key] != before[key] for key in after)


@pytest.mark.parametrize("measurement", ["raw", "raw with levels", "raw with rings", "automatic"])
def test_a_sum_of_planes_keeps_the_saturated_pixels_of_its_planes(measurement, root, monkeypatch):
    """Two public planes as a stack: its sum is measured, and its largest values say what is saturated."""
    planes, nuclei = public_field("many")
    whole = {cid: plane.astype(np.uint32) + plane[::-1] for cid, plane in planes.items()}
    space = Workspace(root, whole, {"nuclei": nuclei, "nucleoli": nuclei, "cell": nuclei}, monkeypatch,
                      added={cid: np.maximum(plane, plane[::-1]) for cid, plane in planes.items()})
    space.first("nuclei", space.settings_of("nuclei", measurement))
    for rid in chain(space, "nuclei", measurement):
        table = read_json(space.store.safe_path("results", rid, "measurements.json"))["field_tables"]["f1"]
        assert table["channel_provenance"][0]["saturation"]["of_added_planes"]
        assert 0 < sum(row["storage_limit_fraction"] > 0 for row in table["rows"]) < len(table["rows"])


@pytest.mark.parametrize("band", [None, 640 * 32])
def test_the_outlines_of_some_regions_are_those_of_all(band, monkeypatch):
    if band:
        monkeypatch.setattr(field_bands, "BAND_PIXELS", band)
    labels = public_field("many")[1]
    some = [label for label in region_boxes(labels) if label % 3 == 0]
    assert region_boxes(labels, some) == {label: box for label, box in region_boxes(labels).items() if label in some}
    assert contours(labels, only=some) == [item for item in contours(labels) if item["id"] in some]
    assert region_boxes(labels, [4_000_000_000]) == {}


def test_a_file_is_hashed_again_only_after_it_changed(tmp_path, monkeypatch):
    path = tmp_path / "plane.npy"
    np.save(path, np.arange(9))
    record, hashed = regions.RegionStoredFile(**_record(path)), []
    monkeypatch.setattr(regions, "sha256", lambda path: hashed.append(path) or _record(path)["sha256"])
    for paths, times in ((",", 2), (WAYS[1], 3)):
        monkeypatch.setenv("CYTELLECT_FAST_PATHS", paths)
        for _ in range(2):
            regions._load_array(path, record)
        assert len(hashed) == times
    np.save(path, np.arange(9)[::-1])
    with pytest.raises(ValueError, match="region_input_file_hash_mismatch"):
        regions._load_array(path, record)
