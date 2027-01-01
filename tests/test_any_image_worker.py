"""The worker on images of any type, number of colours, size and label numbers. Numbers made to check arithmetic."""
import copy
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import psutil
import pytest
import tifffile
from cytellect_analysis import engine, field_bands, nuclear_parts, steps
from cytellect_analysis.compartment_engine import detect_compartments
from cytellect_analysis.masks import apply_compartment_edit, apply_label_edit
from cytellect_analysis.ncl_objects import NclObjectDetector, detect_ncl_objects
from cytellect_analysis.nuclear_parts import detect_by_parts, needs_parts
from cytellect_analysis.nuclear_parts import nuclear_parts as parts_of
from cytellect_analysis.nucleolar_detector_v2 import NucleolarDetectorV22
from cytellect_analysis.region_contracts import RegionSignalRecipe
from cytellect_analysis.region_exports import region_methods, replay_region_bundle
from cytellect_analysis.regions import plane_hash
from cytellect_analysis.signal_engine import SignalDetectorSpec
from cytellect_api.db import fields, revisions
from cytellect_api.storage import read_json
from cytellect_worker import regions
from region_bundles import unpacked
from sqlalchemy import update
from test_importing import Import
from test_region_compartment_worker import compartment_config
from test_region_nuclear_worker import detected_labels, nuclear_fields
from test_region_worker import _record, execute

PUBLIC = Path(__file__).parents[1] / "fixtures/public"


def analysed(store, settings, config, rid):
    """``execute`` for every measurement policy."""
    with store.transaction() as conn:
        conn.execute(revisions.insert().values(id=rid, workspace_id="w", config=config, state="running", reviewed=False,
                                               created=1.0, parent_id=config.get("reuse_revision")))
    regions.run_region_analysis(store, settings, {"revision_id": rid, "workspace_id": "w"}, store.safe_path("results", rid))
    with store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == rid).values(state="succeeded", result_dir=f"results/{rid}"))
    return read_json(store.safe_path("results", rid, "measurements.json"))


def with_planes(store, config, planes):
    """The first field with these planes in place of its own: a nuclear stain and any number of others."""
    folder = store.safe_path("workspaces", "w", "fields", "f1")
    info = config["field_snapshot"]["f1"]["image_info"]
    first = info["channels"][0]
    info["channels"] = [{**first, "channel_id": cid, "label": cid, "stain": "Hoechst" if cid == "dna" else None} for cid in planes]
    for cid, plane in planes.items():
        np.save(folder / f"channel-{cid}.npy", plane, allow_pickle=False)
    (folder / "ome.tif").write_bytes(b"the file that the planes were read from")
    info["inputs"] = {"ome": _record(folder / "ome.tif")}
    info["channel_arrays"] = {cid: _record(folder / f"channel-{cid}.npy") for cid in planes}
    info["shape"] = list(next(iter(planes.values())).shape)
    config["backgrounds"] = {"f1": {cid: copy.deepcopy(config["backgrounds"]["f1"]["actin"]) for cid in planes}}
    with store.transaction() as conn:
        conn.execute(update(fields).where(fields.c.id == "f1").values(image_info=info))


def test_a_float_image_of_many_colours_is_measured_as_it_is_and_detected_on_a_copy(tmp_path, monkeypatch):
    store, settings, config = nuclear_fields(tmp_path)
    dna = np.linspace(-0.5, 1.5, 64, dtype=np.float32).reshape(8, 8)
    dna[2, 2] = np.nan
    planes = {"dna": dna, **{f"c{number}": np.full((8, 8), number - 4, np.int32) for number in range(1, 9)}}
    with_planes(store, config, planes)
    seen = []

    def detector(image, parameters, destination, executable, scratch_root=None):
        seen.append(np.array(image))
        return detected_labels(), {"model": parameters.model, "parameters": parameters.model_dump(mode="json")}

    monkeypatch.setattr(regions, "detect_nuclei", detector)
    report = execute(store, settings, config)
    assert report["field_failures"] == []
    assert seen[0].dtype == np.uint16 and seen[0].max() == 65535 and seen[0][0, 0] == 0 and seen[0][2, 2] == 0
    provenance = read_json(store.safe_path("results", "r1", "provenance.json"))
    detected = provenance["fields"]["f1"]["detector"]
    assert detected["input_sha256"] == plane_hash(dna)
    line = detected["copies_seen_by_the_detector"]["dna"]
    assert line["source_dtype"] == "float32" and line["pixels_without_a_number"] == 1
    assert line["value_of_step_0"] == -0.5 and line["steps_per_unit"] == pytest.approx(65535 / 2)
    rows = {(row["region_id"], row["channel_id"]): row for row in report["field_tables"]["f1"]["rows"]}
    inside = [float(value) for value in dna[2:4, 2:4].ravel()[1:]]
    first = rows[7, "dna"]
    assert first["missing_pixels"] == 1 and first["mean"] == pytest.approx(sum(inside) / 3, rel=1e-15)
    assert len(rows) == 18 and rows[19, "c1"]["mean"] == -3 and rows[19, "c8"]["integrated"] == 16
    methods = region_methods(config, report, provenance)
    assert "every channel (float32, int32), summed" in methods and "1 pixels that hold no number" in methods
    assert "the detector saw channel dna (float32) as a 16-bit copy" in methods
    # Saved nuclei are bound to the plane itself, so that a later revision takes them as they are.
    repeated = execute(store, settings, {**config, "reuse_revision": "r1"}, "r2")
    assert repeated["field_failures"] == [] and len(seen) == 1


def test_a_threshold_is_given_in_values_of_the_image(tmp_path, monkeypatch):
    store, settings, config = nuclear_fields(tmp_path)
    plane = np.linspace(-1, 3, 64).reshape(8, 8)
    with_planes(store, config, {"dna": plane, "actin": plane.astype(np.float32)})
    config["recipe"] = RegionSignalRecipe(region_set_id="signal", label="Signal", defining_channel_id="dna", detector=SignalDetectorSpec(
        threshold_method="manual", threshold=1.0)).model_dump(mode="json")

    def threshold(image, parameters, destination, executable, scratch_root=None):
        return (image > parameters.threshold).astype(np.uint32), {"status": "candidate"}

    monkeypatch.setattr(regions, "detect_positive_regions", threshold)
    config["backgrounds"]["f1"] = {cid: {"polygon": [[0, 0], [8, 0], [8, 1], [0, 1]], "confirmed": True} for cid in ("dna", "actin")}
    report = execute(store, settings, config)
    assert report["field_failures"] == [] and report["recipe"]["detector"]["threshold"] == 1.0
    labels = np.load(store.safe_path("results", "r1", "f1", "labels.npy"))
    np.testing.assert_array_equal(labels > 0, plane > 1.0)


def as_windows_deletes(monkeypatch):
    """Windows deletes no file that is open; here a file that is mapped into the memory of this process is refused, too."""
    if sys.platform == "linux":
        unlink = Path.unlink

        def refusing(path, missing_ok=False):
            if str(path.resolve()) in Path("/proc/self/maps").read_text():
                raise PermissionError(path)
            unlink(path, missing_ok)

        monkeypatch.setattr(Path, "unlink", refusing)


def test_a_field_of_many_bands_gives_the_files_of_the_field_in_one_piece(tmp_path, monkeypatch):
    """With small bands every plane of the run lies on disk; what is saved does not change by a byte."""
    as_windows_deletes(monkeypatch)
    saved = []
    for rid, pixels, rows in (("whole", None, 200_000), ("rows", None, 1), ("bands", 24, 200_000)):
        store, settings, config = nuclear_fields(tmp_path / rid)
        if pixels:
            monkeypatch.setattr(field_bands, "BAND_PIXELS", pixels)
        monkeypatch.setattr(regions, "ROWS_BESIDE_THE_ENGINE", rows)

        def detector(image, parameters, destination, executable, scratch_root=None):
            destination.mkdir(parents=True)
            np.save(destination / engine.LARGE_LABELS, detected_labels())
            return np.load(destination / engine.LARGE_LABELS, mmap_mode="r"), {}

        monkeypatch.setattr(regions, "detect_nuclei", detector)
        ended = []
        monkeypatch.setattr(regions, "stop_kept_engine", lambda: ended.append(rid))
        report = execute(store, settings, config)
        assert report["field_failures"] == []
        # A large field, or one with very many regions and colours, needs the two gigabytes of the engine.
        assert ended == ([] if rid == "whole" else [rid])
        root = store.safe_path("results", "r1")
        saved.append({path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()
                      and path.name not in ("provenance.json", engine.LARGE_LABELS)})
        assert not (root / "f1/engine").exists()  # the working copies of the detector
        assert not store.safe_path("results", "scratch", "f1").exists()
    assert saved[0] == saved[1] == saved[2]


def test_a_table_beyond_the_memory_costs_only_itself(tmp_path, monkeypatch):
    """The job would end at its limit, and with it the outlines and the other fields."""
    store, settings, config = nuclear_fields(tmp_path)
    monkeypatch.setattr(regions, "detect_nuclei", lambda *args, **more: (detected_labels(), {}))
    monkeypatch.setattr(regions, "ROWS_BESIDE_THE_ENGINE", 1)
    # Two nuclei in two colours: four rows, for which this leaves room, or not.
    for rid, rows, failures in (("fits", 5, []), ("not", 3, [{"field_id": "f1", "reason": "region_rows_exceed_memory"}])):
        monkeypatch.setattr(regions, "ROW_BYTES", settings.worker_memory_mb * 1024 ** 2 // rows)
        monkeypatch.setattr(psutil.Process, "memory_info", lambda process: SimpleNamespace(rss=0))
        report = execute(store, settings, config, rid)
        assert report["field_failures"] == failures and list(report["field_masks"]) == ["f1"]
        assert store.safe_path("results", rid, "f1", "labels.npy").exists()


def test_a_detection_that_fails_leaves_no_planes(tmp_path, monkeypatch):
    """The copies that it worked on are larger than the image. What the engine said about itself stays."""
    store, settings, config = nuclear_fields(tmp_path)

    def detector(image, parameters, destination, executable, scratch_root=None):
        destination.mkdir(parents=True)
        (destination / "engine-result.json").write_text("{}")
        tifffile.imwrite(destination / "nuclear.tif", image)
        copied = np.lib.format.open_memmap(destination / "nuclei-copy.npy", mode="w+", dtype=np.uint32, shape=image.shape)
        copied[0] = 1
        raise engine.EngineUnavailable("fiji_timeout")

    monkeypatch.setattr(regions, "detect_nuclei", detector)
    report = execute(store, settings, config)
    assert report["field_failures"] == [{"field_id": "f1", "reason": "fiji_timeout"}]
    root = store.safe_path("results", "r1")
    assert {path.name for path in root.rglob("*") if path.is_file()} == {"engine-result.json", "measurements.json", "provenance.json"}


@pytest.mark.skipif(not Path("/proc/self/maps").exists(), reason="only Linux says which files a process has open")
def test_every_plane_of_a_run_is_closed_before_it_is_deleted(tmp_path, monkeypatch):
    """Windows deletes no file that is open, and says nothing: the plane of a large field would stay."""
    store, settings, config = nuclear_fields(tmp_path)
    monkeypatch.setattr(field_bands, "BAND_PIXELS", 24)
    plane = np.linspace(0, 1, 64, dtype=np.float32).reshape(8, 8)
    with_planes(store, config, {"dna": plane, "actin": plane[::-1].copy()})
    config["exclusions"] = [{"field_id": "f1", "region_id": 19, "reason": "out of focus"}]
    deleted, remove = {}, shutil.rmtree

    def rmtree(path, **kwargs):
        files = [str(file) for file in Path(path).rglob("*.npy")]
        deleted[current] = sorted(Path(file).name for file in files)
        with open("/proc/self/maps", encoding="utf-8") as opened:
            assert not [line for line in opened if line.rstrip().endswith(tuple(files) or ("no file",))]
        remove(path, **kwargs)

    def nuclei(image, parameters, destination, executable, scratch_root=None):
        if current == "failed":
            raise engine.EngineUnavailable("fiji_timeout")
        return detected_labels(), {}

    def nucleoli(*, nuclei, **_):
        children = np.zeros_like(nuclei)
        children[2, 2] = 1
        return {"nucleoli": children, "nucleoplasm": np.where(children, 0, nuclei)}, {"nucleolar_states": {"7": "candidate"}}

    monkeypatch.setattr(regions, "detect_nuclei", nuclei)
    monkeypatch.setattr(regions, "detect_compartments", nucleoli)
    monkeypatch.setattr(shutil, "rmtree", rmtree)
    child = compartment_config(config, "nuclear")
    plasm = {**config, "recipe": {**child["recipe"], "region_set_id": "nucleoplasm", "compartment": "nucleoplasm", "nucleolar_revision_id": "nucleoli"}}
    child["exclusions"] = [{"field_id": "f1", "region_id": 1, "reason": "debris"}]
    edit = {"field_id": "f1", "region_set_id": "nuclei", "operation": "delete", "ids": [7], "polygon": []}
    for current, given in (("failed", config), ("nuclear", config), ("nucleoli", child), ("plasm", {**plasm, "exclusions": []}),
                           ("edited", {**config, "exclusions": [], "reuse_revision": "nuclear", "region_edit": edit})):
        report = execute(store, settings, given, current)
        assert bool(report["field_failures"]) == (current == "failed"), (current, report["field_failures"])
    assert deleted == {"failed": ["seen-dna.npy"], "nuclear": ["seen-dna.npy"], "nucleoli": ["nuclei-used.npy", "seen-actin.npy", "seen-dna.npy"],
                       "plasm": ["nuclei-used.npy", "nucleoli-used.npy", "nucleoli.npy", "nucleoplasm.npy"], "edited": ["edited-0.npy"]}


def nucleus_grid(shape, first=1, step=1):
    """Rectangles in rows and columns, numbered from ``first`` in steps of ``step``."""
    y, x = np.indices(shape)
    inside = (y % 40 >= 8) & (y % 40 < 32) & (x % 50 >= 10) & (x % 50 < 40)
    number = y // 40 * (shape[1] // 50 + 1) + x // 50
    return np.where(inside, first + number * step, 0).astype(np.uint32)


@pytest.mark.parametrize("first,step", [(1, 1), (2 ** 24 - 3, 1), (70_000, 90_000_001)])
def test_parts_hold_whole_nuclei_and_give_back_their_numbers(tmp_path, monkeypatch, first, step):
    nuclei = nucleus_grid((400, 500), first, step)
    assert needs_parts(nuclei, int(nuclei.max())) == (nuclei.max() >= 2 ** 24)
    monkeypatch.setattr(nuclear_parts, "ONE_PART_SIDE", 300)
    monkeypatch.setattr(nuclear_parts, "PART_PX", 150)
    monkeypatch.setattr(nuclear_parts, "AROUND_PX", 5)
    numbers = []
    for part in parts_of(nuclei):
        numbers += part.ids
        window = nuclei[part.window]
        np.testing.assert_array_equal(part.nuclei > 0, np.isin(window, part.ids))
        assert [int(np.unique(window[part.nuclei == place + 1])[0]) for place in range(len(part.ids))] == part.ids
    assert sorted(numbers) == [int(value) for value in np.unique(nuclei) if value]

    def detect(part, folder):
        found = np.where((np.indices(part.nuclei.shape).sum(axis=0) % 7 == 0), part.nuclei, 0)
        ids = [int(value) for value in np.unique(found) if value]
        return found, {"engine": "same", "noise": float(len(part.ids)), "nucleolar_states": dict.fromkeys(range(1, len(part.ids) + 1), "candidate"),
                       "nucleolar_thresholds": {str(value): {"threshold": value} for value in ids}, "parent_ids": {value: value for value in ids},
                       "objects": {value: {"parent_id": value} for value in ids}, "review_candidates": [{"parent_ids": [1]}]}

    nucleoli, info = detect_by_parts(nuclei, detect, tmp_path)
    assert info["engine"] == "same" and "noise" not in info and all("noise" in part for part in info["parts"])
    assert set(info["nucleolar_states"]) == set(numbers) and set(info["nucleolar_thresholds"]) == set(map(str, numbers))
    children = {int(child): int(np.unique(nuclei[nucleoli == child])[0]) for child in np.unique(nucleoli) if child}
    assert info["parent_ids"] == children and {child: item["parent_id"] for child, item in info["objects"].items()} == children
    assert len(info["review_candidates"]) == len(info["parts"]) and info["review_candidates"][0]["parent_ids"][0] in numbers


@pytest.mark.parametrize("detector", [NclObjectDetector(core_contrast=5, core_coarse_contrast=2, minimum_peak_difference=5, minimum_peak_ratio=1),
                                      NucleolarDetectorV22(rim_exclusion_px=1, minimum_contrast_snr=0.01)])
def test_nucleoli_of_a_field_in_parts_are_those_of_the_whole_field(tmp_path, monkeypatch, detector):
    """Random numbers smoothed a little: whatever is found, it is found in parts, too, and under any number of the nuclei."""
    from scipy import ndimage as ndi

    marker = ndi.gaussian_filter(np.random.default_rng(5).normal(0, 1, (400, 500)), 4)
    marker = np.rint(300 + 2000 * np.maximum(marker, 0) / marker.max()).astype(np.uint16)
    channels = {"dapi": marker, "ncl": marker}
    nuclei = nucleus_grid(marker.shape)
    whole, first = detect_compartments(channels, nuclei, detector, tmp_path / "whole", "")
    assert len(np.unique(whole["nucleoli"])) > 10
    monkeypatch.setattr(nuclear_parts, "ONE_PART_SIDE", 300)
    monkeypatch.setattr(nuclear_parts, "PART_PX", 200)
    monkeypatch.setattr(nuclear_parts, "AROUND_PX", 64)
    large = np.where(nuclei, nuclei.astype(np.int64) + 2 ** 31, 0).astype(np.uint32)
    parted, second = detect_compartments(channels, large, detector, tmp_path / "parts", "")
    np.testing.assert_array_equal(parted["nucleoli"] > 0, whole["nucleoli"] > 0)
    np.testing.assert_array_equal(parted["nucleoplasm"], np.where(whole["nucleoplasm"], whole["nucleoplasm"].astype(np.int64) + 2 ** 31, 0))
    assert second["nucleolar_states"] == {parent + 2 ** 31: state for parent, state in first["nucleolar_states"].items()}
    assert len(second["parts"]) > 2 and second["nuclear_count"] == first["nuclear_count"]


def test_ncl_objects_of_a_nucleus_do_not_depend_on_the_others():
    """Each nucleus is looked at inside its box: with its neighbours, at the border of the image and with any number."""
    plane = tifffile.imread(PUBLIC / "nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif")[:400, :300]
    nuclei = np.where((np.indices(plane.shape) % 100 < 97).all(axis=0), np.indices(plane.shape)[0] // 100 * 3 + np.indices(plane.shape)[1] // 100 + 70_000, 0).astype(np.uint32)
    detector = NclObjectDetector(minimum_peak_ratio=1.02, minimum_circularity=0.2, minimum_solidity=0.5)
    together, info = detect_ncl_objects(plane, detector, nuclei=nuclei)
    assert len(info["objects"]) >= 5 and len(set(info["parent_ids"].values())) > 3
    alone = np.zeros_like(together)
    for nucleus in info["nucleolar_states"]:
        found, own = detect_ncl_objects(plane, detector, nuclei=np.where(nuclei == nucleus, nuclei, 0))
        assert own["nucleolar_thresholds"][nucleus] == info["nucleolar_thresholds"][nucleus]
        alone[found > 0] = 1
        assert set(np.unique(nuclei[found > 0]).tolist()) <= {nucleus}
    np.testing.assert_array_equal(alone > 0, together > 0)


def test_edits_of_a_large_field_are_written_to_disk(tmp_path, monkeypatch):
    nuclei = nucleus_grid((120, 150))
    nucleoli = np.zeros_like(nuclei)
    nucleoli[12:16, 14:18], nucleoli[20:24, 24:30] = 3, 9
    square = [[15, 26], [20, 26], [20, 30], [15, 30]]
    calls = [("add", [], square), ("delete", [3], []), ("merge", [3, 9], []), ("replace", [3], square), ("split", [9], [[24, 20], [27, 20], [27, 24], [24, 24]])]
    small = [apply_compartment_edit(nucleoli, nuclei, "nucleoli", *call) for call in calls]
    monkeypatch.setattr(field_bands, "BAND_PIXELS", 150 * 7)
    for number, (call, expected) in enumerate(zip(calls, small, strict=True)):
        edited = apply_compartment_edit(nucleoli, nuclei, "nucleoli", *call, file=tmp_path / f"{number}.npy")
        assert isinstance(edited, np.memmap)
        np.testing.assert_array_equal(edited, expected)
    with pytest.raises(ValueError, match="overlap_requires_explicit_merge"):
        apply_label_edit(nuclei, "add", [], square)
    with pytest.raises(ValueError, match="split_requires_partial_region"):
        apply_label_edit(nuclei, "split", [1], [[0, 0], [150, 0], [150, 120], [0, 120]])


def imported_and_drawn(tmp_path, planes, axes, polygon):
    """The import of a file with these planes, one region drawn on it, and the export of its measurement with the original."""
    store, settings, config = nuclear_fields(tmp_path)
    (tmp_path / "chosen").mkdir()
    tifffile.imwrite(tmp_path / "chosen/film.tif", planes, imagej=True, metadata={"axes": axes})
    read = Import(tmp_path / "chosen")
    field, = read.fields.values()
    folder = store.safe_path("workspaces", "w", "fields", "f1")
    for path in (read.folder / "out" / field["folder"]).iterdir():
        shutil.copyfile(path, folder / path.name)
    config["field_snapshot"]["f1"]["image_info"] = field["image_info"]
    config["recipe"] = {"id": "region-2d", "version": "1.0.0", "source": "manual", "region_set_id": "cells", "label": "Cells",
                        "defining_channel_id": None}
    config = {**config, "measurement": {"version": "1.2.0", "mode": "automatic_background"}, "backgrounds": {}}
    first = analysed(store, settings, config, "drawn")
    assert first["field_failures"] == []
    config["reuse_revision"] = "drawn"
    config["region_edit"] = {"field_id": "f1", "region_set_id": "cells", "operation": "add", "ids": [], "polygon": polygon}
    report = analysed(store, settings, config, "r1")
    assert report["field_failures"] == []
    output = store.safe_path("export-attempt")
    regions.run_region_export(store, {"revision_id": "r1", "workspace_id": "w", "payload": {"include_raw": True}}, output)
    unpacked(output)
    return store, report, output


def test_an_imported_image_of_any_type_is_exported_and_replayed(tmp_path, monkeypatch):
    """Six colours of 32-bit floats, some of them negative and one no number, read from a file by the import."""
    random = np.random.default_rng(4)
    planes = np.concatenate([random.normal(0, 1, (1, 300, 200)), random.integers(-9, 9, (5, 300, 200))]).astype(np.float32)
    planes[0, 7, 7] = np.nan
    store, report, output = imported_and_drawn(tmp_path, planes, "CYX", [[5, 5], [90, 5], [90, 60], [5, 60]])
    assert len(report["field_tables"]["f1"]["rows"]) == 6
    assert [path.name for path in (output / "bundle/raw/f1").iterdir()] == ["ome.tif"]
    assert {row["missing_pixels"] for row in report["field_tables"]["f1"]["rows"] if "missing_pixels" in row} == {1}
    result = replay_region_bundle(output / "bundle", output / "bundle/raw", tmp_path / "replay")
    assert result["matched_saved_measurements"] and result["measured_fields_replayed"] == ["f1"]
    monkeypatch.setattr(field_bands, "BAND_PIXELS", 200 * 41)  # as a large field is written: band by band
    in_bands = store.safe_path("export-in-bands")
    regions.run_region_export(store, {"revision_id": "r1", "workspace_id": "w", "payload": {"include_raw": True}}, in_bands)
    unpacked(in_bands)
    np.testing.assert_array_equal(tifffile.imread(in_bands / "bundle/masks/f1/labels.tif"),
                                  tifffile.imread(output / "bundle/masks/f1/labels.tif"))
    assert (in_bands / "bundle/regions.csv").read_bytes() == (output / "bundle/regions.csv").read_bytes()
    # A long export says that it goes on: at every piece of what it puts into the ZIP.
    given, piece = [], 1000
    monkeypatch.setattr(steps, "PIECE_BYTES", piece)
    monkeypatch.setattr(steps, "step_done", lambda: given.append(1))
    in_steps = store.safe_path("export-in-steps")
    regions.run_region_export(store, {"revision_id": "r1", "workspace_id": "w", "payload": {"include_raw": True}}, in_steps)
    unpacked(in_steps)
    sizes = {path.relative_to(in_steps / "bundle").as_posix(): path.stat().st_size for path in (in_steps / "bundle").rglob("*") if path.is_file()}
    assert len(given) >= sum(sizes.values()) // piece > 1000
    assert (in_steps / "analysis.zip").read_bytes()[:4] == (output / "analysis.zip").read_bytes()[:4] == b"PK\x03\x04"
    changed = shutil.copytree(output / "bundle/raw", tmp_path / "originals")
    tifffile.imwrite(changed / "f1/ome.tif", planes + 1)
    with pytest.raises(ValueError, match="region_replay_input_mismatch"):
        replay_region_bundle(output / "bundle", changed, tmp_path / "again")


def test_a_stack_says_where_any_of_its_planes_was_saturated(tmp_path):
    """A public image that is cut at 12 bits, and two darker planes of it. The sum of them has no limit that would show."""
    plane = np.minimum(tifffile.imread(next((PUBLIC / "bbbc039/image").glob("IXMtest_A12*.tif"))) * 3, 4095).astype(np.uint16)
    stack = np.stack([plane // 2, plane, plane // 3])
    stack[0, 100:104, 100:104] = 4095  # and saturated in another plane where the brightest one is not
    y, x = np.unravel_index(plane.argmax(), plane.shape)
    left, top = int(min(max(x - 40, 0), 600)), int(min(max(y - 40, 0), 440))
    polygon = [[left, top], [left + 90, top], [left + 90, top + 70], [left, top + 70]]
    store, report, output = imported_and_drawn(tmp_path, stack, "ZYX", polygon)
    row, = report["field_tables"]["f1"]["rows"]
    labels = np.load(store.safe_path("results", "r1", "f1", "labels.npy"))
    cut_off = (stack == 4095).any(axis=0)
    assert 0 < row["storage_limit_fraction"] == cut_off[labels > 0].mean() < 1
    assert row["mean"] == stack.sum(axis=0)[labels > 0].mean()
    record = report["field_tables"]["f1"]["channel_provenance"][0]["saturation"]
    assert record == {"rule": "saturation/1.0.0", "limit": 4095, "found_by": "values", "of_added_planes": True}
    np.testing.assert_array_equal(np.load(output / "bundle/masks/f1/saturated-c1.npy"), cut_off)
    assert "channel c1 of 1 field: 4095, a limit that shows in the values" in (output / "methods.md").read_text(encoding="utf-8")
    result = replay_region_bundle(output / "bundle", output / "bundle/raw", tmp_path / "replay")
    assert result["matched_saved_measurements"] and result["measured_fields_replayed"] == ["f1"]
