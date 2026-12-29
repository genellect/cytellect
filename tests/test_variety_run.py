"""The way of the varied images through the product (scripts/variety_run.py): a product that loses something of an image, or turns one
away without a word, does not pass. The pixels are those of a real image (fixtures/public/formats/septin.lsm); no Fiji, and no Node."""
import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_api import imports as api_imports
from cytellect_worker import imports as worker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import variety  # noqa: E402
import variety_run  # noqa: E402

LSM = ROOT / "fixtures/public/formats/septin.lsm"
PIXEL = 0.1956843


@pytest.fixture
def through(tmp_path, monkeypatch):
    """Takes one file through the product and gives what the run has recorded, and how it ended."""
    monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)
    monkeypatch.setattr(api_imports, "RESERVE_BYTES", 0)  # how full the disk of the tests is does not matter
    monkeypatch.setattr(worker, "RESERVE_BYTES", 0)
    monkeypatch.setattr(variety_run, "FEWEST_FREE", 0)
    monkeypatch.setattr(variety_run, "screen", lambda **asked: {"fields": []})
    from cytellect_showcase import build
    for name in ("drain", "log"):  # the run puts its own there
        monkeypatch.setattr(build, name, getattr(build, name))

    def go(path: Path, **facts):
        kinds = {axis: next(iter(variety.load("catalog.json")["kinds"][axis])) for axis in variety.AXES[:3]}
        image = {"id": "T1", "channels": 3, "z": 1, "t": 1, "width": 512, "height": 512, "bits": 8, "pixel_size_um": PIXEL, "kinds": {**kinds, "look": []},
                 "expect": {"answer": "outline", "why": "…"}, "files": [{"name": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}], **facts}
        folder = tmp_path / "images/T1"
        folder.mkdir(parents=True, exist_ok=True)
        if path.parent != folder:
            shutil.copy(path, folder)
        failed = variety_run.run(variety_run.arguments(images=tmp_path / "images", output=tmp_path / "out"), [image])
        record = json.loads((tmp_path / "out/results.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        assert failed == bool(record["failures"])
        return record, variety_run.report({**variety.load("catalog.json"), "images": [image]}, tmp_path / "out")
    return go


def altered(monkeypatch, change: str) -> None:
    """The process that reads the files, with another way to describe their pictures: `sizes`, `channels` and `pixel_size_um` of each."""
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", f"""
import dataclasses
from cytellect_analysis import importing, open_images
whole = open_images._Tiff.__init__
def less(self, *given, **named):
    whole(self, *given, **named)
    self.pictures = [dataclasses.replace(one, {change}) for one in self.pictures]
open_images._Tiff.__init__ = less
importing.main()
"""))


def kinds(record) -> set[str]:
    return {failure["kind"] for failure in record["failures"]}


@pytest.fixture
def stack(tmp_path):
    """Three planes of the real image as the planes along Z of a file of ImageJ."""
    path = tmp_path / "stack.tif"
    tifffile.imwrite(path, tifffile.imread(LSM), imagej=True, resolution=(1 / PIXEL, 1 / PIXEL), metadata={"axes": "ZYX", "unit": "um", "spacing": 0.5})
    return path


def test_an_image_that_loses_nothing_passes(through, stack):
    record, said = through(LSM)
    assert (record["failures"], record["answer"], record["fields"]) == ([], "outline", 1), record
    assert "核の検出：Fiji がない" in record["unchecked"] and "核の検出：Fiji がない" in said  # it is said, and not counted as passed
    record, _ = through(stack, channels=1, z=3)
    assert (record["failures"], record["answer"]) == ([], "part"), record
    assert any(line.startswith("Z 3 枚") for line in record["said"])


def test_an_image_that_could_not_be_fetched_is_not_run_and_said(through):
    record, said = through(LSM, files=[{"name": LSM.name, "sha256": "0" * 64}])
    assert (record["answer"], record["failures"]) == ("absent", []) and "画像がない：septin.lsm" in said


def test_a_colour_that_is_dropped_fails(through, monkeypatch):
    altered(monkeypatch, 'sizes={**one.sizes, "C": one.sizes["C"] - 1}, channels=one.channels[:-1]')
    record, said = through(LSM)
    assert kinds(record) == {"colours"} and "| 色が、知らせずに落ちる | " in said


def test_planes_along_z_that_are_dropped_fail(through, stack, monkeypatch):
    altered(monkeypatch, 'sizes={**one.sizes, "Z": 1}')
    record, said = through(stack, channels=1, z=3)
    assert kinds(record) == {"z"} and "ファイルに 3、製品は 1" in said


def test_a_pixel_size_that_is_doubled_fails(through, monkeypatch):
    altered(monkeypatch, "pixel_size_um=tuple(2 * size for size in one.pixel_size_um)")
    record, _ = through(LSM)
    assert kinds(record) == {"size"}


def test_a_refusal_without_a_reason_or_a_next_step_fails(through, tmp_path, monkeypatch):
    broken = tmp_path / "broken.tif"
    broken.write_bytes(LSM.read_bytes()[:3000])
    assert kinds(through(broken)[0]) == {"refused"}
    monkeypatch.setattr(api_imports, "no_picture_words", lambda *given, **named: ("", None))
    record, said = through(broken)
    assert kinds(record) == {"refused", "unreasoned"} and "理由なし" in said


def test_values_that_are_not_those_of_the_file_fail(through, monkeypatch):
    whole = variety_run.of_tiff

    def otherwise(*given):
        pixels, names, pictures = whole(*given)
        return pixels // 2, names, pictures
    monkeypatch.setattr(variety_run, "of_tiff", otherwise)
    assert "values" in kinds(through(LSM)[0])


def test_the_ways_to_read_a_record_of_ome():
    old = '<OME><Image><Pixels DimensionOrder="XYZCT" PixelType="uint8" SizeC="2" SizeT="1" SizeX="8" SizeY="8" SizeZ="3"/><LogicalChannel Name="DAPI"/><LogicalChannel Name="GFP"/></Image></OME>'
    assert variety_run.of_ome(old) == ({"C": 2, "Z": 3, "T": 1}, "ZCT", ["DAPI", "GFP"])
    assert [variety_run.spoken(name) for name in ("c1", "Channel:0:1", None, "Alexa 488")] == ["", "", "", "alexa488"]


def test_the_places_that_are_outlined_do_not_overlap():
    for shape in ((512, 512), (101, 432), (2047, 361), (60, 50)):
        plane = np.zeros(shape)
        plane[shape[0] // 2, shape[1] // 3] = 1
        (top, bottom, left, right), (_, height, start, end) = variety_run.rectangles(plane)
        assert 0 < top < bottom < shape[0] and 0 < left < right < shape[1] and height == shape[0]
        assert start < end <= left or right < start < end == shape[1]
        assert plane[top:bottom, left:right].any()
