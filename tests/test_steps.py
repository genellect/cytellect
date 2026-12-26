"""Every long calculation says that it goes on: after each step of it, not after its end."""
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest
from cytellect_analysis import (
    cellpose_engine,
    engine,
    field_bands,
    images,
    measurement,
    nuclear_parts,
    roi,
    steps,
)
from cytellect_analysis.measurement import region_values
from cytellect_api.storage import read_json
from cytellect_worker import child
from cytellect_worker.supervision import SIGN


def counted(monkeypatch, module):
    given = []
    monkeypatch.setattr(module, "step_done", lambda: given.append(1))
    return given


def test_a_step_touches_the_file_of_the_job_and_nothing_else(tmp_path, monkeypatch):
    file, now = tmp_path / "step-done", [100.0]
    monkeypatch.setattr(steps.time, "monotonic", lambda: now[0])
    steps.step_done()  # no job runs: as in the service, and in the public demo
    with steps.signs_go_to(file):
        assert not file.exists()
        steps.step_done()
        first = file.stat().st_mtime_ns
        file.unlink()
        now[0] += 0.5
        steps.step_done()
        assert not file.exists()  # once a second is enough
        now[0] += 0.6
        steps.step_done()
        assert file.stat().st_mtime_ns >= first
    assert not file.exists()
    now[0] += 5
    steps.step_done()
    assert not file.exists()


def test_a_folder_that_is_gone_ends_no_analysis(tmp_path):
    with steps.signs_go_to(tmp_path / "gone" / "step-done"):
        steps.step_done()


def test_the_child_of_the_worker_shows_the_steps_of_its_job(tmp_path, monkeypatch):
    shown = []

    def analysis(store, settings, job, output):
        steps.step_done()
        shown.append((output.parent / SIGN).exists())

    monkeypatch.setattr(child, "run_analysis", analysis)
    store = SimpleNamespace(files=SimpleNamespace(work=lambda name: tmp_path))
    child._run_job(store, None, {"kind": "analysis"}, tmp_path / "request.json")
    assert shown == [True] and read_json(tmp_path / "status.json") == {"error": None}
    assert not (tmp_path / SIGN).exists()


def test_bands_and_regions_are_steps(monkeypatch):
    given = counted(monkeypatch, field_bands)
    monkeypatch.setattr(field_bands, "BAND_PIXELS", 50)
    assert len(list(field_bands.band_rows((40, 10)))) == len(given) == 8
    given = counted(monkeypatch, measurement)
    region_values(np.arange(9).reshape(3, 3), np.eye(3, dtype=bool), 1.0)
    assert len(given) == 1


@pytest.mark.parametrize("session", [False, True])
def test_every_run_of_the_engine_is_a_step(tmp_path, monkeypatch, session):
    given, ran = counted(monkeypatch, engine), []
    monkeypatch.setattr(engine, "_bridge_launch", lambda *args: (tmp_path, tmp_path, {}, ["-cp", "none"]))
    monkeypatch.setattr(engine, "_run", lambda *args: ran.append("run"))

    class Session:
        def run(self, *args):
            ran.append("session")

    monkeypatch.setattr(engine, "_session", Session() if session else None)
    engine._execute_bridge(tmp_path, tmp_path, tmp_path, tmp_path)
    assert ran == ["session" if session else "run"] and len(given) == 1


def test_every_piece_of_a_file_is_a_step(tmp_path, monkeypatch):
    """An export of 45 GB of images takes an hour for its ZIP alone, on a quick computer."""
    file = tmp_path / "ome.tif"
    file.write_bytes(np.random.default_rng(0).bytes(3 * steps.PIECE_BYTES + 5))
    given = counted(monkeypatch, images)
    images.sha256(file)
    assert len(given) == 4
    given = counted(monkeypatch, steps)
    steps.copy_file(file, tmp_path / "copy.tif")
    with zipfile.ZipFile(tmp_path / "all.zip", "w") as archive, archive.open("ome.tif", "w") as target, file.open("rb") as source:
        steps.copy_stream(source, target)
    assert len(given) == 8 and (tmp_path / "copy.tif").read_bytes() == zipfile.ZipFile(tmp_path / "all.zip").read("ome.tif") == file.read_bytes()
    given = counted(monkeypatch, roi)
    roi.write_rois(np.eye(9, dtype=np.uint32), tmp_path / "rois.zip")
    assert len(given) == 9


def test_parts_and_tiles_are_steps(tmp_path, monkeypatch):
    given = counted(monkeypatch, nuclear_parts)
    monkeypatch.setattr(nuclear_parts, "ONE_PART_SIDE", 100)
    monkeypatch.setattr(nuclear_parts, "PART_PX", 100)
    nuclei = np.zeros((300, 200), np.uint32)
    nuclei[20:40, 20:40], nuclei[220:240, 20:40], nuclei[220:240, 120:140] = 1, 2, 3
    nuclear_parts.detect_by_parts(nuclei, lambda part, folder: (np.zeros_like(part.nuclei), {}), tmp_path)
    assert len(given) == 3
    given = counted(monkeypatch, cellpose_engine)
    monkeypatch.setattr(cellpose_engine, "CORE_PX", 128)
    monkeypatch.setattr(cellpose_engine, "MARGIN_PX", 64)
    monkeypatch.setattr(cellpose_engine, "_detect_once", lambda plane, *args: (np.zeros(plane.shape, np.uint32), {"runtime": {}}))
    _, info = cellpose_engine._detect_cells_in_tiles(np.zeros((90, 400), np.uint8), cellpose_engine.CellposeDetectorSpec(), tmp_path / "cells")
    assert len(given) == info["detection_tiles"]["count"] > 1
