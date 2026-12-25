"""Files that another program has open, as a virus scanner on Windows does: an export and a drawing are finished all the same.
Simulated: the system refuses to delete or replace a file of that name."""
import os
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from cytellect_analysis import held_files
from cytellect_analysis.region_exports import build_region_bundle
from cytellect_worker.kept_files import share_unchanged
from test_region_export import bundle_inputs
from test_region_worker import execute, setup_fields


@pytest.fixture
def held(monkeypatch):
    """The names of the files that cannot be deleted."""
    names, unlink = set(), os.unlink

    def refused(path, **options):
        if Path(os.fsdecode(path)).name in names:
            raise PermissionError(13, "used by another process", os.fsdecode(path))
        unlink(path, **options)

    monkeypatch.setattr(os, "unlink", refused)
    return names


def members(archive):
    with zipfile.ZipFile(archive) as opened:
        names = opened.namelist()
        assert len(names) == len(set(names)), "a file is in the archive twice"
        # The outlines for Fiji hold the time they were written, and the list of files their hash.
        return names, {name: opened.read(name) for name in names if not name.endswith((".zip", "manifest.json"))}


def test_an_export_has_each_file_once_although_one_cannot_be_deleted(tmp_path, held):
    store, settings, config = setup_fields(tmp_path, count=3)
    report = execute(store, settings, config)
    expected = members(build_region_bundle(tmp_path / "plain", **bundle_inputs(store, config, report)))
    assert not (tmp_path / "plain" / "bundle").exists()
    held.update({"labels.tif", "regions.csv", "measurements.json"})
    assert members(build_region_bundle(tmp_path / "export", **bundle_inputs(store, config, report))) == expected
    left = {path.name for path in (tmp_path / "export" / "bundle").rglob("*") if path.is_file()}
    assert left == held


def test_a_refused_export_gives_its_reason_although_its_archive_is_held(tmp_path, held):
    store, settings, config = setup_fields(tmp_path)
    inputs = {**bundle_inputs(store, config, execute(store, settings, config)), "raw_files": []}
    held.add("analysis.zip")
    with pytest.raises(ValueError, match="region_raw_inputs_incomplete"):
        build_region_bundle(tmp_path / "export", **inputs, include_raw=True)
    assert [path.name for path in (tmp_path / "export").iterdir()] == ["analysis.zip"]
    held.clear()
    with pytest.raises(ValueError, match="region_raw_inputs_incomplete"):
        build_region_bundle(tmp_path / "another", **inputs, include_raw=True)
    assert not (tmp_path / "another").exists()


def test_a_drawing_keeps_its_own_file_where_the_earlier_one_cannot_take_its_place(tmp_path, monkeypatch):
    earlier, output = tmp_path / "earlier", tmp_path / "output"
    for folder in (earlier, output):
        folder.mkdir()
        for name in ("result.json", "observations.csv"):
            (folder / name).write_text("same")
        (folder / "figure.svg").write_text(folder.name)
    files = SimpleNamespace(has=lambda *parts: tmp_path.joinpath(*parts).is_file(), get=lambda *parts: tmp_path.joinpath(*parts))
    tries, replace = [], os.replace

    def refused(source, destination):
        name = Path(destination).name
        tries.append(name)
        # One is let go after a moment, the other is not.
        if name == "observations.csv" or tries.count(name) < 3:
            raise PermissionError(13, "used by another process", str(destination))
        replace(source, destination)

    monkeypatch.setattr(os, "replace", refused)
    monkeypatch.setattr(held_files, "WAITS", (0, 0))
    share_unchanged(files, "earlier", output)
    assert sorted(tries) == ["observations.csv"] * 3 + ["result.json"] * 3
    assert (output / "result.json").samefile(earlier / "result.json")
    assert not (output / "observations.csv").samefile(earlier / "observations.csv")
    assert {path.name: path.read_text() for path in output.iterdir()} == {
        "result.json": "same", "observations.csv": "same", "figure.svg": "output"}
