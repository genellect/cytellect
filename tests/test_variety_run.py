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
from cytellect_api import regions as api_regions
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
    monkeypatch.setattr(variety_run, "screen", lambda **asked: {} if "fields" in asked else {"fields": [{"name": "a", "files": [
        {"path": name, "colour": Path(name).stem.split("_")[1]} for name in asked["paths"]]}] if len(asked["paths"]) > 1 else []})
    from cytellect_showcase import build
    for name in ("drain", "log"):  # the run puts its own there
        monkeypatch.setattr(build, name, getattr(build, name))

    def go(path: Path, *more: Path, **facts):
        kinds = {axis: next(iter(variety.load("catalog.json")["kinds"][axis])) for axis in variety.AXES[:3]}
        image = {"id": "T1", "channels": 3, "z": 1, "t": 1, "width": 512, "height": 512, "bits": 8, "pixel_size_um": PIXEL, "kinds": {**kinds, "look": []},
                 "expect": {"answer": "outline", "why": "…"}, "files": [{"name": one.name, "sha256": hashlib.sha256(one.read_bytes()).hexdigest()} for one in (path, *more)], **facts}
        folder = tmp_path / "images/T1"
        folder.mkdir(parents=True, exist_ok=True)
        for one in (path, *more):
            shutil.copy(one, folder)
        failed = variety_run.run(variety_run.arguments(images=tmp_path / "images", output=tmp_path / "out", again=True), [image])
        record = json.loads((tmp_path / "out/results.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        assert bool(failed) == bool(record["failures"] or record["answer"] == "absent")  # where nothing ran the run fails, too
        return record, variety_run.report({**variety.load("catalog.json"), "images": [image]}, tmp_path / "out")
    return go


def altered(monkeypatch, change: str) -> None:
    """The process that reads the files, changed so that the researcher would be shown something false."""
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", f"""
import dataclasses, numpy as np
from cytellect_analysis import importing, open_images
{change}
importing.main()
"""))


def described(change: str) -> str:
    """Another way to describe the pictures of a TIFF: `sizes`, `channels` and `pixel_size_um` of each."""
    return f"""
whole = open_images._Tiff.__init__
def less(self, *given, **named):
    whole(self, *given, **named)
    self.pictures = [dataclasses.replace(one, {change}) for one in self.pictures]
open_images._Tiff.__init__ = less"""


# What another reader of this tool has found it to let pass (2026-12-29), and what it stopped already.
EXCHANGED = """
colours_of = importing.colours_of
def other(*given, **named):
    taken, kind, said = colours_of(*given, **named)
    if len(taken) > 1: taken[-1].read, taken[-2].read = taken[-2].read, taken[-1].read
    return taken, kind, said
importing.colours_of = other"""
EXCHANGED_FILES = """
cls = next(one for one in vars(importing).values() if isinstance(one, type) and "_colours" in vars(one))
colours = cls._colours
def other(self, seen, taken, *given, **named):
    if len(taken) > 1: taken[-1].read, taken[-2].read = taken[-2].read, taken[-1].read
    return colours(self, seen, taken, *given, **named)
cls._colours = other"""
LARGEST = """
colours_of = importing.colours_of
importing.colours_of = lambda view, time, heights, exported, lossy=False: colours_of(view, time, heights, "largest", lossy)"""
TIMES_AS_HEIGHTS = """
viewed = importing.viewed
def other(plane, picture, choice):
    view = viewed(plane, picture, choice)
    own, view.sizes = view.plane, {**view.sizes, "Z": view.sizes["T"], "T": view.sizes["Z"]}
    view.plane = lambda c, z, t: own(c, t, z)
    return view
importing.viewed = other"""
CLIPPED = """
colours_of = importing.colours_of
def limited(read):
    def values():
        planes = read()
        own = np.asarray(planes.values)
        return dataclasses.replace(planes, values=np.minimum(own, np.percentile(own, 99.95).astype(own.dtype)))
    return values
def other(*given, **named):
    taken, kind, said = colours_of(*given, **named)
    for one in taken: one.read = limited(one.read)
    return taken, kind, said
importing.colours_of = other"""
TALL = """
plausible_size = importing.plausible_size
def other(x, y):
    size = plausible_size(x, y)
    return size and (size[0], 2 * size[1])
importing.plausible_size = other"""
LOST_FILE = """
whole = open_images._Tiff.__init__
def other(self, path, *given, **named):
    if "FITC" in str(path): raise ValueError("x")
    whole(self, path, *given, **named)
open_images._Tiff.__init__ = other"""


def kinds(record) -> set[str]:
    return {failure["kind"] for failure in record["failures"]}


@pytest.fixture
def stack(tmp_path):
    """Three planes of the real image as the planes along Z of a file of ImageJ."""
    path = tmp_path / "stack.tif"
    tifffile.imwrite(path, tifffile.imread(LSM), imagej=True, resolution=(1 / PIXEL, 1 / PIXEL), metadata={"axes": "ZYX", "unit": "um", "spacing": 0.5})
    return path


@pytest.fixture
def films(tmp_path):
    """The three colours of the real image as the moments of a file of ImageJ, as red, green and blue, and as a file for each."""
    pixels, unit = tifffile.imread(LSM), {"resolution": (1 / PIXEL, 1 / PIXEL), "imagej": True}
    paths = {name: tmp_path / name for name in ("film.tif", "rgb.tif", "a_DAPI.tif", "a_FITC.tif", "a_Cy5.tif")}
    tifffile.imwrite(paths["film.tif"], pixels, **unit, metadata={"axes": "TYX", "unit": "um"})
    tifffile.imwrite(paths["rgb.tif"], np.moveaxis(pixels, 0, -1), photometric="rgb")
    for plane, name in zip(pixels, ("a_DAPI.tif", "a_FITC.tif", "a_Cy5.tif"), strict=True):
        tifffile.imwrite(paths[name], plane, **unit, metadata={"axes": "YX", "unit": "um"})
    return paths


SET = ("a_DAPI.tif", "a_FITC.tif", "a_Cy5.tif")
RGB = {"pixel_size_um": None}


def test_the_other_forms_of_the_image_pass(through, films):
    for names, facts in ((SET, {}), (("rgb.tif",), RGB), (("film.tif",), {"channels": 1, "t": 3})):
        record, _ = through(*(films[name] for name in names), **facts)
        assert record["failures"] == [], record


@pytest.mark.parametrize(("change", "names", "facts", "kind"), [
    (EXCHANGED, (), {}, "names"), (EXCHANGED, ("rgb.tif",), RGB, "names"), (EXCHANGED_FILES, SET, {}, "names"),
    (LARGEST, ("rgb.tif",), RGB, "colours"), (TIMES_AS_HEIGHTS, ("film.tif",), {"channels": 1, "t": 3}, "t"),
    (CLIPPED, (), {}, "values"), (TALL, (), {}, "size"), (LOST_FILE, SET, {}, "refused"),
])
def test_what_would_show_a_researcher_something_false_fails(through, films, monkeypatch, change, names, facts, kind):
    altered(monkeypatch, change)
    record, said = through(*([films[name] for name in names] or [LSM]), **facts)
    assert kind in kinds(record), record
    assert "a_FITC.tif" in said if change is LOST_FILE else True


def test_a_line_that_names_another_plane_than_the_one_that_was_used_fails(through, stack, films, monkeypatch):
    whole = api_regions.reading_lines

    def otherwise(reading):
        for axis, name in (("heights", "first"), ("times", "used")):
            if reading.get(axis):
                reading = {**reading, axis: {**reading[axis], name: min(reading[axis][name] + 1, 2)}}
        return whole(reading)
    monkeypatch.setattr(api_regions, "reading_lines", otherwise)
    assert "lines" in kinds(through(stack, channels=1, z=3)[0])
    assert "lines" in kinds(through(films["film.tif"], channels=1, t=3)[0])


@pytest.mark.parametrize("change", [
    lambda channels: [{**one, "stain": "DAPI"} for one in channels],  # under labels that are right
    lambda channels: [{**one, "label": one["label"][:1], "stain": None} for one in channels],
])
def test_a_wrong_stain_or_a_name_that_says_nothing_fails(through, monkeypatch, change):
    whole = variety_run.Way.named
    monkeypatch.setattr(variety_run.Way, "named", lambda self, channels, *more: whole(self, change(channels), *more))
    assert kinds(through(LSM)[0]) == {"names"}


def test_one_stain_for_every_colour_that_nobody_named_fails(through, films, tmp_path, monkeypatch):
    path, whole = tmp_path / "a_DAPI.tif", variety_run.Way.named
    tifffile.imwrite(path, tifffile.imread(LSM), imagej=True, metadata={"axes": "CYX"})
    assert through(path, **RGB)[0]["failures"] == []
    monkeypatch.setattr(variety_run.Way, "named", lambda self, channels, *more: whole(self, [
        {**one, "label": f"c{number}", "stain": "DAPI"} for number, one in enumerate(channels, 1)], *more))
    assert kinds(through(path, **RGB)[0]) == {"names"}  # the screen shows the stain: DAPI three times


def test_a_value_of_the_resolution_that_the_list_does_not_have_fails(through, tmp_path):
    for unit, size in ((3, 1e4 / 0.26), (1, 1 / 0.26)):
        path = tmp_path / f"{unit}.tif"
        tifffile.imwrite(path, tifffile.imread(LSM), imagej=True, resolution=(size, size), resolutionunit=unit, metadata={"axes": "CYX"})
        assert kinds(through(path, **RGB)[0]) == {"size"}
        assert (kinds(through(path, **RGB, resolution_um=0.26)[0]) == set()) == (unit == 3)


def test_a_name_that_only_the_list_knows_may_be_a_number_and_is_said(through, tmp_path, monkeypatch):
    path, whole, facts = tmp_path / "a_GFP-x_RFP-y.tif", variety_run.Way.named, {**RGB, "colours": ["GFP", "RFP", "DAPI"], "colours_why": "…"}
    tifffile.imwrite(path, tifffile.imread(LSM), imagej=True, metadata={"axes": "CYX"})
    record, _ = through(path, **facts)
    assert kinds(record) == {"names"}  # that the file has no names is for the list to say
    facts["colours_not_in_file"] = True
    record, _ = through(path, **facts)
    assert record["failures"] == [] and sum("番号だけ" in one for one in record["unchecked"]) == 3
    monkeypatch.setattr(variety_run.Way, "named", lambda self, channels, *more: whole(self, [{**one, "label": "GFP"} for one in channels], *more))
    assert kinds(through(path, **facts)[0]) == {"names"}


def test_a_right_name_may_have_one_letter():
    assert all(variety_run.within(word, word) for word in ("A", "核", "DAPI"))
    assert not variety_run.within("D", "DAPI") and not variety_run.within("", "")


def test_a_few_coloured_pixels_on_grey_are_for_the_list_to_judge(through, tmp_path):
    grey = (tifffile.imread(LSM)[0] >> 4).astype(np.uint8)
    picture = np.stack([grey, grey, grey], axis=-1)
    picture[:12, :12] = (120, 70, 20)
    picture[-1, -1] = 255  # each of the three reaches the same top
    path = tmp_path / "spot.tif"
    tifffile.imwrite(path, picture, photometric="rgb")
    assert through(path, **RGB)[0]["failures"] == []
    assert kinds(through(path, **RGB, grey="the reason")[0]) == {"invented"}


TWICE = """
colours_of = importing.colours_of
def other(*given, **named):
    taken, kind, said = colours_of(*given, **named)
    return [*taken, dataclasses.replace(taken[-1], number=len(taken))], kind, said
importing.colours_of = other"""


def test_a_colour_that_the_file_does_not_have_fails(through, monkeypatch):
    altered(monkeypatch, TWICE)
    assert "invented" in kinds(through(LSM)[0])


def test_an_image_that_loses_nothing_passes(through, stack):
    record, said = through(LSM)
    assert (record["failures"], record["answer"], record["fields"]) == ([], "outline", 1), record
    assert "核の検出：Fiji がない" in record["unchecked"] and "核の検出：Fiji がない" in said  # it is said, and not counted as passed
    record, _ = through(stack, channels=1, z=3)
    assert (record["failures"], record["answer"]) == ([], "part"), record
    assert any(line.startswith("Z 3 枚") for line in record["said"])


def test_an_image_that_could_not_be_fetched_is_not_run_and_said(through):
    record, said = through(LSM, files=[{"name": LSM.name, "sha256": "0" * 64}])
    assert (record["answer"], record["failures"]) == ("absent", []) and "画像がない：septin.lsm" in said and "何も確かめていない" in said


def test_what_the_pixels_of_red_green_and_blue_are():
    pixels = tifffile.imread(LSM)
    empty, half = np.zeros_like(pixels[0]), (pixels[0] / 2).astype(np.uint8)
    assert [variety_run.one_colour(planes) for planes in ([pixels[0]] * 3, [empty, pixels[0], empty], [half, pixels[0], empty], list(pixels))] == [
        "equal", "one_hue", "one_hue", "three"]


def test_what_tells_the_files_of_a_set_apart():
    names = ["a_s1_w1248254b0.tif", "a_s1_w29fd6a02e.tif"]
    assert [variety_run.own_part(name, [other for other in names if other != name]) for name in names] == ["w1248254b0", "w29fd6a02e"]


def test_a_colour_that_is_dropped_fails(through, monkeypatch):
    altered(monkeypatch, described('sizes={**one.sizes, "C": one.sizes["C"] - 1}, channels=one.channels[:-1]'))
    record, said = through(LSM)
    assert kinds(record) == {"colours"} and "| 色が、知らせずに落ちる | " in said


def test_planes_along_z_that_are_dropped_fail(through, stack, monkeypatch):
    altered(monkeypatch, described('sizes={**one.sizes, "Z": 1}'))
    record, said = through(stack, channels=1, z=3)
    assert "z" in kinds(record) and "ファイルに 3、画面の文では なし" in said


def test_a_pixel_size_that_is_doubled_fails(through, monkeypatch):
    altered(monkeypatch, described("pixel_size_um=tuple(2 * size for size in one.pixel_size_um)"))
    record, _ = through(LSM)
    assert kinds(record) == {"size"}


def test_a_refusal_without_a_reason_or_a_next_step_fails(through, tmp_path, monkeypatch):
    broken = tmp_path / "broken.tif"
    broken.write_bytes(LSM.read_bytes()[:3000])
    assert kinds(through(broken)[0]) == {"refused"}
    monkeypatch.setattr(api_imports, "no_picture_words", lambda *given, **named: ("E1234", "?"))
    assert kinds(through(broken)[0]) == {"refused", "unreasoned"}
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
    assert variety_run.of_ome(old) == ({"C": 2, "Z": 3, "T": 1}, "ZCT", [("DAPI",), ("GFP",)])
    assert [variety_run.spoken(name) for name in ("c1", "Channel:0:1", None, "Alexa 488")] == ["", "", "", "alexa488"]


def test_the_places_that_are_outlined_do_not_overlap():
    for shape in ((512, 512), (101, 432), (2047, 361), (60, 50)):
        plane = np.zeros(shape)
        plane[shape[0] // 2, shape[1] // 3] = 1
        (top, bottom, left, right), (_, height, start, end) = variety_run.rectangles(plane)
        assert 0 < top < bottom < shape[0] and 0 < left < right < shape[1] and height == shape[0]
        assert start < end <= left or right < start < end == shape[1]
        assert plane[top:bottom, left:right].any()


@pytest.fixture
def chooses(through, monkeypatch):
    """The image with a screen that takes the colour of this number for the nuclei; None: it asks. The stains of the image are three."""
    def go(number: int | None, **facts):
        whole = variety_run.screen
        monkeypatch.setattr(variety_run, "screen", lambda **asked: {field["id"]: "" if number is None else field["image_info"]["channels"][number]["channel_id"]
                                                                    for field in asked["fields"]} if "fields" in asked else whole(**asked))
        return through(LSM, **facts)
    return go


def test_a_guess_that_is_not_the_colour_of_the_list_fails_also_without_fiji(chooses):
    record, said = chooses(1, nuclei=0)
    assert kinds(record) == {"nuclear_colour"} and [one["verdict"] for one in record["chosen"]] == ["wrong"]
    assert record["chosen"][0]["listed"] != record["chosen"][0]["colour"] and "違う 1 点（T1）" in said and "| 核の色の推測が外れる | " in said


def test_the_colour_of_the_list_passes(chooses):
    record, said = chooses(0, nuclei=0)
    assert record["failures"] == [] and [one["verdict"] for one in record["chosen"]] == ["right"] and "一覧と同じ 1 点、違う 0 点" in said


def test_a_choice_where_the_list_knows_no_nuclei_is_recorded_and_no_failure(chooses):
    record, said = chooses(2)
    assert record["failures"] == [] and record["answer"] == "outline" and "一覧に核の色がない 1 点：T1" in said
    assert [(one["verdict"], one["listed"]) for one in record["chosen"]] == [("unknown", None)] and record["chosen"][0]["colour"]


@pytest.mark.parametrize("facts", [{}, {"nuclei": 0}])
def test_a_question_before_the_image_fails_whether_or_not_the_list_knows_the_answer(chooses, facts):
    record, said = chooses(None, **facts)
    assert kinds(record) == {"asked"} and record["chosen"] == [] and "尋ねる：1 点（T1）" in said
