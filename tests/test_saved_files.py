"""The saved files the worker reads: those an export copies (cytellect_analysis/saved_files.py), and what is recorded when
one of them is not there.

The regions are the published outlines of two registered BBBC039 images. The first releases measured a stain that no image
registered here has, and a lost file needs no image: these tests use synthetic (合成) arrays, the smallest with an outline
and a value for each field. Nothing here says anything about detection or biology.
"""

import errno
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from cytellect_analysis.region_exports import replay_region_bundle
from cytellect_analysis.replay import replay
from cytellect_api.db import fields, jobs
from cytellect_api.files import LocalFiles
from cytellect_api.storage import read_json
from cytellect_showcase._executor import run_job
from cytellect_worker.main import run_export
from region_bundles import unpacked
from sqlalchemy import update
from test_api_worker import HEADERS, authenticated
from test_public_bbbc039 import benchmark
from test_region_api import tiff_bytes

PAGES = {"version": "2.0.0", "layout": "field-pages"}


class Workspace:
    """One workspace of the API, whose jobs run in this process with the worker's handlers."""

    def __init__(self, folder):
        self.client, app, self.settings = authenticated(folder)
        self.store = app.state.store
        self.id = self.post("workspaces", 201, json={"title": "saved files"})["id"]

    def post(self, url, status=202, **request):
        response = self.client.post(f"/v1/{url}", headers=HEADERS, **request)
        assert response.status_code == status, (url, response.text)
        return response.json()

    def run(self, url, **request):
        """Queue one job and run it: what the API answered, and the finished job."""
        queued = self.post(url, **request)
        assert run_job(self.store, self.settings, self.store.claim())
        job = self.store.one(jobs, id=queued["job_id"])
        assert job["state"] == "succeeded", (url, job["error"])
        return queued, job


def public_regions(folder):
    """Two fields measured from their published outlines, with a description on pages."""
    space, ids = Workspace(folder), []
    for item, condition in zip(benchmark.verify()["images"], "AB", strict=False):
        outlines = benchmark.decode_ground_truth(benchmark.FIXTURE / item["mask"]["path"])
        ids.append(space.post(f"workspaces/{space.id}/region-fields", 201, data={"specification": json.dumps({
            "metadata": {"condition": condition}, "channels": [
                {"channel_id": "dna", "label": "DNA", "stain": "Hoechst", "identity_confirmed": True}]})}, files={
            "ch0": ("image.tif", (benchmark.FIXTURE / item["image"]["path"]).read_bytes(), "image/tiff"),
            "labels": ("outlines.tif", tiff_bytes(outlines), "image/tiff")})["id"])
    measured, _ = space.run(f"workspaces/{space.id}/region-analyses", json={
        "field_ids": ids, "recipe": {"region_set_id": "nuclei", "label": "Nuclei", "source": "imported"},
        "measurement": {"version": "1.2.0", "mode": "automatic_background"}})
    space.post(f"revisions/{measured['revision_id']}/review", 200, json={})
    space.run(f"revisions/{measured['revision_id']}/descriptive", json={"mode": "descriptive", "figure_policy": PAGES, "selection": {
        "source": "region", "region_set_id": "nuclei", "channel_id": "dna", "metric": "mean"}})

    def repeat(*folders):
        found = replay_region_bundle(*folders)
        assert found["matched_saved_measurements"] and found["matched_saved_descriptions"]

    return space, measured["revision_id"], repeat


def first_field(space, index, condition):
    """A field of the first releases with one nucleus and its nucleolus: its number, and the background of its analysis."""
    nuclei, nucleoli = np.zeros((2, 16, 16), np.uint32)
    nuclei[5:11, 5:11] = nucleoli[7:9, 7:9] = 1
    planes = {"dapi": np.where(nuclei, 40, 4), "ncl": 10 + 20 * nuclei + (30 + 5 * index) * nucleoli, "gfp": np.where(nuclei, 8, 2)}
    fid = space.post(f"workspaces/{space.id}/fields", 201, data={"metadata": json.dumps({
        "condition": condition, "experimental_unit": f"culture-{index}", "sample": f"sample-{index}", "acquisition_date": "batch-1"})}, files={
        role: (f"{role}.tif", tiff_bytes(plane.astype(np.uint16)), "image/tiff") for role, plane in planes.items()})["id"]
    np.savez(space.store.root / "workspaces" / space.id / "fields" / fid / "synthetic-truth.npz", nuclei=nuclei, nucleoli=nucleoli)
    with space.store.transaction() as conn:
        conn.execute(update(fields).where(fields.c.id == fid).values(synthetic=True))
    return fid, {"confirmed": True, "polygon": [[0, 0], [3, 0], [3, 3], [0, 3]]}


def first_fields(folder, conditions):
    """Such fields in a new workspace, and the settings of their analysis."""
    space = Workspace(folder)
    backgrounds = dict(first_field(space, index, condition) for index, condition in enumerate(conditions))
    return space, list(backgrounds), {"backgrounds": backgrounds}


def first_release(folder):
    """Four such fields, with a description on pages and a comparison repeated on nucleoli corrected twice."""
    space, ids, settings = first_fields(folder, "AABB")
    measured, _ = space.run(f"workspaces/{space.id}/analyses", json=settings)
    made = [rid := measured["revision_id"]]
    for fid in ids[:2]:
        corrected, _ = space.run(f"revisions/{made[-1]}/edits", json={
            "field_id": fid, "layer": "nucleoli", "operation": "add", "polygon": [[6, 9], [7, 9], [7, 10], [6, 10]], "parent_id": 1})
        made.append(corrected["revision_id"])
    for revision in made:
        space.post(f"revisions/{revision}/review", 200, json={})
    space.run(f"revisions/{rid}/descriptive", json={"mode": "descriptive", "figure_policy": PAGES, "selection": {
        "source": "legacy-cell", "metric": "ncl_nucleus_mean_corrected"}})
    space.run(f"revisions/{rid}/statistics", json={
        "metric": "ncl_nucleoli_mean_corrected", "baseline": "A", "comparisons": [["A", "B"]], "independent_units_confirmed": True,
        "sensitivity_region_revision_ids": made[1:]})
    return space, rid, replay


class Fetched(LocalFiles):
    """Hands over a folder that holds only the files it was asked for, as a window does that has to fetch them."""

    def __init__(self, store, place):
        super().__init__(store)
        self.place = place

    def folder(self, result_dir, names):
        for name in names:
            copy = self.place / result_dir / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.get(result_dir, name), copy)
        return self.place / result_dir


@pytest.mark.parametrize("saved", [public_regions, first_release])
def test_every_file_an_export_copies_is_named(tmp_path, saved):
    space, rid, repeat = saved(tmp_path / "data")
    space.store.files = Fetched(space.store, tmp_path / "fetched")
    _, export = space.run(f"revisions/{rid}/export?include_raw=true")
    assert list((tmp_path / "fetched").rglob("figure-001.svg"))
    bundle = unpacked(space.store.root / export["result_dir"])
    repeat(bundle, bundle / "raw", tmp_path / "replayed")


def test_a_field_of_the_first_releases_without_a_file_is_recorded_as_failed_and_exported_without_outlines(tmp_path):
    space, (whole, lost), settings = first_fields(tmp_path / "data", "AB")
    array = space.store.files.field(space.id, lost, "ncl.npy")
    kept = array.read_bytes()
    array.unlink()
    first, job = space.run(f"workspaces/{space.id}/analyses", json=settings)
    report = read_json(space.store.files.get(job["result_dir"], "measurements.json"))
    assert report["field_failures"] == [{"field_id": lost, "reason": "field_analysis_failed", "category": "FileNotFoundError"}]
    _, export = space.run(f"revisions/{first['revision_id']}/export")
    masks = space.store.root / export["result_dir"] / "bundle" / "masks"
    assert [folder.name for folder in masks.iterdir()] == [whole]
    # Measured again from that result: the field that had failed, and one that is new, are looked at for the first time.
    array.write_bytes(kept)
    new, background = first_field(space, 2, "A")
    settings["backgrounds"][new] = background
    _, job = space.run(f"workspaces/{space.id}/analyses", json={**settings, "reuse_revision": first["revision_id"]})
    report = read_json(space.store.files.get(job["result_dir"], "measurements.json"))
    assert not report["field_failures"]
    assert {fid: record["engine"] for fid, record in report["engine_provenance"].items()} == {
        whole: "reused-reviewed-labels", lost: "synthetic-truth", new: "synthetic-truth"}


@pytest.mark.parametrize(("lost", "category"), [("gone", "FileNotFoundError"), ("a folder", "FileNotFoundError"), ("a link", "StoredLinkError")])
def test_lost_outlines_are_neither_left_out_nor_drawn_again(tmp_path, lost, category):
    """The report names the fields that failed. A measured field whose outlines are gone would else lose, without a word, its
    outlines in an export and its corrections in a new measurement."""
    space, (whole, broken), settings = first_fields(tmp_path / "data", "AB")
    first, job = space.run(f"workspaces/{space.id}/analyses", json=settings)
    outlines = space.store.files.get(job["result_dir"], broken, "masks.npz")
    kept = outlines.rename(tmp_path / "masks.npz")
    if lost == "a folder":
        outlines.mkdir()
    elif lost == "a link":
        outlines.symlink_to(kept)
    with pytest.raises(FileNotFoundError):
        run_export(space.store, {"revision_id": first["revision_id"], "payload": {}}, tmp_path / "export")
    _, job = space.run(f"workspaces/{space.id}/analyses", json={**settings, "reuse_revision": first["revision_id"]})
    report = read_json(space.store.files.get(job["result_dir"], "measurements.json"))
    assert report["field_failures"] == [{"field_id": broken, "reason": "field_analysis_failed", "category": category}]
    assert list(report["engine_provenance"]) == [whole]


def test_outlines_on_a_drive_that_does_not_answer_are_not_left_out_of_an_export(tmp_path, monkeypatch):
    """Since Python 3.14 Path.is_file says no there, as it does for a field that failed and has none."""
    space, _, settings = first_fields(tmp_path / "data", "A")
    measured, _ = space.run(f"workspaces/{space.id}/analyses", json=settings)
    is_file = Path.is_file

    def not_now(ask):
        def answer(path, *args, **options):
            if Path(path).name == "masks.npz" and options.get("follow_symlinks", True):
                raise OSError(errno.EIO, "not now")
            return ask(path, *args, **options)
        return answer

    monkeypatch.setattr(Path, "stat", not_now(Path.stat))
    monkeypatch.setattr(np, "load", not_now(np.load))
    monkeypatch.setattr(Path, "is_file", lambda path, **options: path.name != "masks.npz" and is_file(path, **options))
    with pytest.raises(OSError, match="not now"):
        run_export(space.store, {"revision_id": measured["revision_id"], "payload": {}}, tmp_path / "export")


def test_an_export_reports_a_changed_original_before_a_lost_one(tmp_path):
    space, (fid,), settings = first_fields(tmp_path / "data", "A")
    measured, _ = space.run(f"workspaces/{space.id}/analyses", json=settings)
    job = {"revision_id": measured["revision_id"], "workspace_id": space.id, "payload": {"include_raw": True}}
    space.store.files.field(space.id, fid, "ncl.tif").unlink()
    with pytest.raises(FileNotFoundError):
        run_export(space.store, job, tmp_path / "lost")
    changed = space.store.files.field(space.id, fid, "dapi.tif")
    changed.write_bytes(changed.read_bytes() + b" ")
    with pytest.raises(ValueError, match="raw_export_hash_mismatch"):
        run_export(space.store, job, tmp_path / "both")
