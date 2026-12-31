"""Whatever files are chosen, each place that was imaged becomes one field with the values of the file, and what was read and how
is said. The planes made here are synthetic (合成), numbers drawn at random: they check the arithmetic and the arrangement, not a
biological image. The files of the makers are real ones (fixtures/public/formats)."""
import hashlib
import importlib.util
import io
import json
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import importing
from cytellect_analysis.acquisition_record import image_type
from cytellect_analysis.colour_identity import Colour, KnownColours
from cytellect_analysis.import_images import Images
from cytellect_analysis.import_planes import (
    holds_regions,
    hue_of,
    mask_of,
    positions,
    put_together,
    said_of,
    type_of_sum,
)
from cytellect_analysis.import_sets import File, arranged, look, settled, stem
from cytellect_analysis.import_words import axis_note, methods_lines, methods_sentence, reading_lines
from cytellect_analysis.importing import Reading, common_name, main, named, specification, with_gaps
from cytellect_analysis.one_colour import Image as OneImage
from cytellect_analysis.one_colour import colours_of
from cytellect_analysis.open_images import Channel, OutOfRoom, Picture
from cytellect_analysis.reading_contracts import ImportPlan
from cytellect_analysis.region_contracts import RegionImageInfo
from cytellect_analysis.saturation import limits_of
from PIL import Image

FORMATS = Path(__file__).parents[1] / "fixtures/public/formats"
RNG = np.random.default_rng(20261225)
NAMELESS = "色の名前の記録がない画像：名前の記録がないほかの 1 色の画像と、同じ色として扱う"


def numbers(*shape, kind=np.uint16, top=4000):
    return RNG.integers(0, top, shape).astype(kind)


@pytest.fixture(autouse=True)
def without_the_general_reader(monkeypatch):
    monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)
    monkeypatch.setattr(importing.readers, "_general", None)


class Import:
    """The files below a folder, read as one import."""

    def __init__(self, root: Path, plan=None, **more):
        self.root, self.folder = root, root.parent / f"{root.name}-read"
        shutil.rmtree(self.folder, ignore_errors=True)
        for name in ("out", "scratch"):
            (self.folder / name).mkdir(parents=True)
        files = [File(path.relative_to(root).as_posix(), path, path.stat().st_size, number=number)
                 for number, path in enumerate(sorted(path for path in root.rglob("*") if path.is_file()))]
        self.events, self.count = [], len(files)
        self.known = more.pop("known", None) or KnownColours()
        images = Images(more.pop("rows", ()), more.pop("others", ()), frozenset(more.pop("use", ())))
        Reading("import-1", files, self.folder / "out", self.folder / "scratch", lambda event: self.events.append(json.loads(json.dumps(event))),
                settled(ImportPlan.model_validate(plan or {}).model_dump(mode="json"), {file.number: file.path for file in files}), images, known=self.known,
                within=root, **{"strict": True, **more}).run()
        self.fields = {event["field"]["name"]: event["field"] for event in self.events if "field" in event}
        end = next((event for event in self.events if "end" in event), {"sets": {}})
        self.aside = [one for told in end["sets"].values() for one in told["aside"]]
        self.without = {one["path"]: one["why"] for told in (*self.events, *end["sets"].values()) for one in told.get("without", ())}
        self.there = [one for told in end["sets"].values() for one in told["fields"]]  # all that are images now, read or left as they were
        self.gone = {one["id"]: one["heirs"] for one in end.get("gone", ())}  # those that left, each with the ones that took its place

    def info(self, name=None) -> RegionImageInfo:
        return RegionImageInfo.model_validate(self.fields[name or next(iter(self.fields))]["image_info"])

    def array(self, channel, name=None, plane="channel"):
        return np.load(self.folder / "out" / self.fields[name or next(iter(self.fields))]["folder"] / f"{plane}-{channel}.npy")

    @property
    def done(self) -> dict:
        """The fields as they are saved, and what was seen in the files, for another reading."""
        return {"rows": [row(field) for field in self.fields.values()], "seen": {event["set"]: event["record"] for event in self.events if "record" in event}}


def row(field) -> dict:
    """A field as the next reading hears of it."""
    reading = field["image_info"]["reading"]
    return {"id": field["key"], "name": field["name"], "way": field["way"], "made_of": field["made_of"], "asked": "", "new": False, "waits": False,
            "lacks": sum(len(lost["planes"]) for lost in reading.get("not_read", ())), "passing": field["passing"], "bytes": [],
            "colours": [[one["number"], one["channel_id"], one["matched"]] for one in reading["colours"]]}


@pytest.fixture
def root(tmp_path):
    (tmp_path / "chosen").mkdir()
    return tmp_path / "chosen"


# --- planes ---

def test_along_z_the_values_are_the_sum_and_the_outlines_come_from_the_largest(root):
    stack = numbers(5, 2, 30, 40, top=30000)
    tifffile.imwrite(root / "cells.tif", stack, imagej=True, metadata={"axes": "ZCYX", "spacing": 0.5, "unit": "um"}, resolution=(5, 5))
    read = Import(root)
    info = read.info("cells")
    for index, channel in enumerate(info.channels):
        assert np.array_equal(read.array(channel.channel_id), stack[:, index].sum(axis=0, dtype=np.uint64)) and read.array(channel.channel_id).dtype == np.uint32
        assert np.array_equal(read.array(channel.channel_id, plane="outline"), stack[:, index].max(axis=0)) and read.array("c1", plane="outline").dtype == np.uint16
    # The background of the sum is that of the planes, so nothing has to be subtracted before.
    assert np.array_equal(read.array("c1") - 5.0 * 7, (stack[:, 0].astype(float) - 7).sum(axis=0))
    assert info.reading.heights.model_dump() == {"count": 5, "mode": "projection", "first": 0, "last": 4, "step_um": 0.5}
    assert set(info.outline_arrays) == {"c1", "c2"} and info.calibration.pixel_size_x_um == pytest.approx(0.2)
    assert reading_lines(info.reading.model_dump()) == ["Z 5 枚（間隔 0.5 µm）：明るさは合計、輪郭は最大値"] and axis_note(info.reading.model_dump()) == "Z 5 枚の合計"
    # The copy that the rest of the product reads holds the same values and the same record.
    with tifffile.TiffFile(read.folder / "out" / read.fields["cells"]["folder"] / "ome.tif") as ours:
        assert np.array_equal(ours.asarray(), np.stack([read.array("c1"), read.array("c2")]))


@pytest.mark.parametrize(("choice", "used", "mode"), [
    ({"heights": {"mode": "plane", "first": 3}}, [3], "plane"), ({"heights": {"first": 1, "last": 2}}, [1, 2], "projection"),
    ({"heights": {"first": 4, "last": 90}}, [4, 5], "projection"), ({"heights": {"mode": "plane", "first": 90}}, [5], "plane")])
def test_another_plane_or_a_range(root, choice, used, mode):
    stack = numbers(6, 20, 20)
    tifffile.imwrite(root / "a.tif", stack, imagej=True, metadata={"axes": "ZYX", "spacing": 1, "unit": "um"})
    form = Import(root).fields["a"]["form"]
    read = Import(root, forms={form: choice})
    heights = read.info().reading.heights
    assert (heights.mode, heights.first, heights.last) == (mode, used[0], used[-1]) and np.array_equal(read.array("c1"), stack[used].sum(axis=0))
    assert bool(read.info().outline_arrays) is (len(used) > 1)


def test_sums_stay_exact_and_their_type_does_not_depend_on_the_values():
    """Values of two types are not tested against each other: a dark and a bright stack of one experiment are to have one."""
    for kind, top, expected in ((np.uint8, 3, np.uint16), (np.uint8, 255, np.uint16), (np.uint16, 9, np.uint32), (np.uint16, 60000, np.uint32),
                                (np.int16, 30000, np.int32)):
        stack = numbers(9, 8, 8, kind=kind, top=top) - (np.int16(5) if kind == np.int16 else 0)
        stack[:, 0, 0] = top
        result = put_together(lambda z, stack=stack: stack[z], range(9))
        assert result.values.dtype == expected and np.array_equal(result.values, stack.sum(axis=0, dtype=np.int64)), kind
    values = numbers(4, 8, 8).astype(np.float32) / 7
    values[2, 0, 0] = np.nan
    result = put_together(lambda z: values[z], range(4))
    assert result.values.dtype == np.float32 and np.isnan(result.values[0, 0]) and result.outline[0, 0] == np.nanmax(values[:, 0, 0])
    assert [type_of_sum(np.dtype(kind), count) for kind, count in ((np.uint8, 257), (np.uint8, 258), (np.uint32, 2), (np.int8, 256))] == [
        np.uint16, np.uint32, np.float64, np.int16]
    whole = np.array([[[1, 2]], [[3, 2 ** 40]]], np.int64)
    result = put_together(lambda z: whole[z], range(2))
    assert result.values.tolist() == [[4, 2 ** 40 + 2]] and result.outline.tolist() == [[3, 2 ** 40]]


def test_colours_of_different_types_keep_their_values(root):
    """One colour with a sign, one without, as when a deconvolved copy lies beside the raw one."""
    planes = {"a_c1.tif": numbers(20, 20) - np.int16(2000), "a_c2.tif": numbers(20, 20, kind=np.uint32, top=2 ** 32 - 1), "a_c3.tif": numbers(20, 20, kind=np.uint8, top=200)}
    for name, plane in planes.items():
        tifffile.imwrite(root / name, plane, metadata=None)
    read = Import(root, {"fields": [planned("a", *((name, {"colour": name[2:4]}) for name in planes))]})
    for name, plane in planes.items():
        assert np.array_equal(read.array(name[2:4]), plane) and read.array(name[2:4]).dtype == np.float64
    with tifffile.TiffFile(next((read.folder / "out").rglob("ome.tif"))) as ours:
        assert np.array_equal(ours.asarray(), np.stack(list(planes.values())))


def test_a_plane_that_is_missing_is_named_and_left_out():
    stack = numbers(4, 6, 6)

    def read(z):
        if z in (1, 3):
            raise ValueError("damaged")
        return stack[z]

    result = put_together(read, range(4))
    assert result.missing == [1, 3] and np.array_equal(result.values, stack[[0, 2]].sum(axis=0))
    assert put_together(read, [1]).values is None
    with pytest.raises(MemoryError):  # no fault of the file
        put_together(lambda z: (_ for _ in ()).throw(MemoryError()), range(2))


def test_a_section_that_stands_upright_is_one_picture_and_no_sum(root):
    rows = numbers(12, 1, 30)
    tifffile.imwrite(root / "xz.ome.tif", rows, ome=True, photometric="minisblack", metadata={
        "axes": "ZYX", "PhysicalSizeX": 0.2, "PhysicalSizeXUnit": "um", "PhysicalSizeY": 0.2, "PhysicalSizeYUnit": "um", "PhysicalSizeZ": 0.5, "PhysicalSizeZUnit": "um"})
    read = Import(root)
    info = read.info()
    assert np.array_equal(read.array("c1"), rows[:, 0]) and info.reading.heights is None and info.reading.upright and not info.outline_arrays
    assert (info.calibration.pixel_size_x_um, info.calibration.pixel_size_y_um) == (pytest.approx(0.2), pytest.approx(0.5))
    reading = info.reading.model_dump()
    assert "立てて撮った断面：縦が Z" in reading_lines(reading) and "whose rows are heights" in methods_sentence(reading) and axis_note(reading) is None


def test_of_a_film_the_first_moment_is_used_until_another_is_chosen(root):
    film = numbers(4, 2, 20, 20)
    tifffile.imwrite(root / "film.tif", film, imagej=True, metadata={"axes": "TCYX", "finterval": 30.0})
    read = Import(root)
    assert np.array_equal(read.array("c2"), film[0, 1]) and axis_note(read.fields["film"]["image_info"]["reading"]) == "0 分"
    later = Import(root, single={read.fields["film"]["key"]: {"time": 2}})
    assert np.array_equal(later.array("c1"), film[2, 0]) and later.info().reading.times.used == 2


def test_planes_that_nobody_explains_are_not_put_together(root):
    stack = numbers(9, 20, 20)
    tifffile.imwrite(root / "nine.tif", stack, metadata=None, photometric="minisblack")
    tifffile.imwrite(root / "three.tif", stack[:3], metadata=None, photometric="minisblack")
    read = Import(root)
    nine, three = read.info("nine").reading, read.info("three").reading
    assert (nine.heights.mode, nine.heights.first, nine.axis) == ("middle", 4, "not_recorded") and np.array_equal(read.array("c1", "nine"), stack[4])
    assert reading_lines(nine.model_dump()) == ["並びの記録がない 9 枚のうち、真ん中の 5 枚目", NAMELESS] and axis_note(nine.model_dump()) == "9 枚の真ん中の 1 枚"
    assert three.axis == "not_recorded" and len(three.colours) == 3 and reading_lines(three.model_dump()) == ["並びの記録がない 3 枚を、3 つの色として"]
    # The researcher knows: heights, or moments, or colours.
    forms = {read.fields[name]["form"]: {"axis": "heights"} for name in ("nine", "three")}
    known = Import(root, forms=forms)
    assert known.info("nine").reading.axis == "chosen" and np.array_equal(known.array("c1", "nine"), stack.sum(axis=0))
    assert np.array_equal(known.array("c1", "three"), stack[:3].sum(axis=0)) and len(known.info("three").channels) == 1
    film = Import(root, forms={name: {"axis": "times", "time": 1} for name in forms})
    assert np.array_equal(film.array("c1", "nine"), stack[1]) and film.info("nine").reading.times.count == 9 and film.info("nine").reading.heights is None


def test_heights_whose_numbers_lie_far_apart_are_the_ones_that_there_are(root):
    """The name of a file may hold a date where others have the number of a height."""
    assert with_gaps([1, 2, 4]) == [1, 2, 3, 4] and with_gaps([0, 2, 4]) == [0, 2, 4] and with_gaps([7]) == [7] and with_gaps([1, 2, 90]) == [1, 2, 90]
    far, planes = [1, 2, 20241226153012], numbers(3, 20, 20)
    assert with_gaps(far) == far and with_gaps([-10 ** 30, 0, 10 ** 30]) == [-10 ** 30, 0, 10 ** 30]
    for z, plane in zip(far, planes, strict=True):
        tifffile.imwrite(root / f"p_Z{z:02}.tif", plane, metadata=None)
    tifffile.imwrite(root / "q.tif", planes[0].T, metadata=None)
    read = Import(root, plan={"fields": [{"name": "p", "files": [{"path": f"p_Z{z:02}.tif", "z": z, "t": z} for z in far]}]})
    assert set(read.fields) == {"p", "q"}
    read = Import(root, plan={"fields": [{"name": "p", "files": [{"path": f"p_Z{z:02}.tif", "z": z} for z in far]}]})
    assert set(read.fields) == {"p", "q"} and np.array_equal(read.array("c1", "p"), planes.sum(axis=0)) and not read.without


def test_a_copy_has_the_very_type_that_was_announced(tmp_path, monkeypatch):
    """A system may have two types for the same numbers: C int and C long on Windows, C long and C long long here."""
    one = np.dtype("l")
    other = next(kind for kind in map(np.dtype, "iq") if kind == one)
    assert one == other and one.char != other.char
    monkeypatch.setattr(importing.readers, "_document", lambda *_: b"")
    plane = numbers(12, 14, kind=one)
    picture = Picture(name="a", sizes={**dict.fromkeys("CZT", 1), "Y": 12, "X": 14}, dtype=one, channels=(Channel(),))
    for number, saved, wanted in ((0, one, other), (1, other, one), (2, np.dtype(np.uint16), other)):
        np.save(tmp_path / f"{number}.npy", plane.astype(saved))
        importing.write_copy(tmp_path / f"{number}.tif", [tmp_path / f"{number}.npy"], picture, wanted)
        assert np.array_equal(tifffile.imread(tmp_path / f"{number}.tif"), plane)


# --- red, green and blue ---

def test_red_green_and_blue_are_one_colour_when_they_hold_one(root):
    grey, dark = numbers(60, 60, kind=np.uint8, top=256), numbers(60, 60, kind=np.uint8, top=5)
    Image.fromarray(np.dstack([grey] * 3)).save(root / "grey.png")
    Image.fromarray(np.dstack([grey // 2, dark * 0, grey])).save(root / "violet.png")
    Image.fromarray(np.dstack([grey, grey.T, dark])).save(root / "merge.png")
    white = np.full((60, 60, 3), 230, np.uint8)
    white[20:40, 20:40] = (120, 60, 90)
    white[5:15, 5:15] = (90, 60, 150)
    Image.fromarray(white).save(root / "stained.png")
    read = Import(root)
    kinds = {name: (field["image_info"]["reading"]["exported"], [channel["label"] for channel in field["image_info"]["channels"]]) for name, field in read.fields.items()}
    assert kinds == {"grey": ("equal", ["c1"]), "violet": ("one_hue", ["Blue"]), "merge": ("three", ["Red", "Green", "Blue"]), "stained": ("three", ["Red", "Green", "Blue"])}
    ids = {name: [channel.channel_id for channel in read.info(name).channels] for name in ("violet", "merge", "stained")}
    assert np.array_equal(read.array(ids["violet"][0], "violet"), grey) and np.array_equal(read.array(ids["merge"][1], "merge"), grey.T)
    assert ids["violet"][0] == ids["merge"][2] and set(ids["merge"]).isdisjoint(ids["stained"])
    assert read.info("stained").reading.bright_ground and not read.info("merge").reading.bright_ground
    assert axis_note(read.fields["merge"]["image_info"]["reading"]) == "書き出した画像の値"
    one = Import(root, forms={read.fields["merge"]["form"]: {"exported": "largest"}})
    assert len(one.info("merge").channels) == 1 and np.array_equal(np.load(next((one.folder / "out" / one.fields["merge"]["folder"]).glob("channel-*.npy"))),
                                                                  np.maximum.reduce([grey, grey.T, dark]))


def test_a_photograph_shares_no_colour_with_a_stain_and_an_export_says_that_it_does(root):
    known = KnownColours()
    known.identify([Colour("Blue", "DAPI"), Colour("Green", "Alexa Fluor 488"), Colour("Red", "Alexa Fluor 594")])
    white = np.full((60, 60, 3), 230, np.uint8)
    white[20:40, 20:40] = (120, 60, 90)
    white[5:15, 5:15] = (90, 60, 150)
    Image.fromarray(white).save(root / "stained.png")
    Image.fromarray(numbers(60, 60, 3, kind=np.uint8, top=90)).save(root / "export.png")
    read = Import(root, known=known)
    said = "染色の名前ではなく、表示の色（緑など）で、ほかの画像と色をそろえた"
    assert [one.channel_id for one in read.info("export").channels] == ["alexa594", "alexa488", "dapi"]
    assert [one.channel_id for one in read.info("stained").channels] == ["red", "green", "blue"]
    assert {name: said in reading_lines(field["image_info"]["reading"]) for name, field in read.fields.items()} == {"export": True, "stained": False}


def test_a_colour_picture_loses_nothing_by_itself():
    """Rule 8: one colour only where red, green and blue say the same at every pixel, however dark or sparse a second one is."""
    grey, nothing = numbers(200, 200, kind=np.uint8, top=250), np.zeros((200, 200), np.uint8)
    assert hue_of(grey, grey, grey)[0] == "equal"
    few = nothing.copy()
    few[5:15, 5:15] = 200  # a few cells on black are what the picture shows
    assert hue_of(nothing, few, nothing)[:3] == ("one_hue", 1, "Green")
    # Dark: the plane that carries something is the one that is measured, and no empty one.
    dark = numbers(200, 200, kind=np.uint8, top=12)
    assert hue_of(dark, nothing, nothing)[:3] == ("one_hue", 0, "Red") and hue_of(dark, nothing, dark)[:3] == ("one_hue", 0, "Magenta")
    assert hue_of(np.minimum(dark, 1), nothing, nothing)[:3] == ("one_hue", 0, "Red")
    # Half of the brightness in one plane, rounded, is still one hue.
    assert hue_of(grey, np.round(grey * 0.5).astype(np.uint8), nothing)[:3] == ("one_hue", 0, "Red")
    # Sparse or weak: a few pixels of another colour, or one that is hardly brighter than nothing, are a second one.
    for value, size in ((255, 1), (40, 3), (2, 20)):
        second = nothing.copy()
        second[100:100 + size, 100:100 + size] = value
        assert hue_of(second, grey, nothing)[0] == "three" and hue_of(dark, second, nothing)[0] == "three"
    marked = grey.copy()
    marked[10:12, 10:90] = 255
    assert hue_of(marked, grey, grey)[0] == "three"
    # Of a stack each plane counts, also where the largest values hide what one of them shows.
    stack = np.zeros((2, 3, 20, 20), np.uint8)
    stack[0, 0, 5:9, 5:7], stack[1, :2, 5:9, 5:9] = 100, 200
    assert hue_of(*stack.max(axis=0))[0] == "one_hue" and hue_of(*stack.sum(axis=0, dtype=np.uint16), 2)[0] == "three"


def test_what_a_jpeg_leaves_astray_is_no_second_colour():
    """A real image (septin.lsm), shown in one hue and packed: its other planes are not quite empty. A second stain is seen all the same."""
    with importing.open_images(FORMATS / "septin.lsm") as file:
        plane = file.plane(file.pictures[0], c=1).astype(np.float64)
    shown, nothing = (plane / plane.max() * 255).astype(np.uint8), np.zeros(plane.shape, np.uint8)

    def packed(red, green, blue, quality=90):
        out = io.BytesIO()
        Image.fromarray(np.dstack([red, green, blue])).save(out, "JPEG", quality=quality)
        return np.moveaxis(np.asarray(Image.open(out)), -1, 0)

    for quality in (95, 75):
        assert packed(nothing, shown, nothing, quality)[0].any()
        assert hue_of(*packed(nothing, shown, nothing, quality), lossy=True)[:3] == ("one_hue", 1, "Green")
        assert hue_of(*packed(shown, shown, shown, quality), lossy=True)[0] == "equal"
    second = nothing.copy()
    second[40:54, 40:54] = 15  # weak, and on 14 x 14 pixels
    assert hue_of(*packed(second, shown, nothing), lossy=True)[0] == "three" and hue_of(*packed(second, shown // 20, nothing), lossy=True)[0] == "three"


# --- files of one field ---

def write_colours(folder, names, shape=(20, 20), kind=np.uint16):
    folder.mkdir(parents=True, exist_ok=True)
    planes = {name: numbers(*shape, kind=kind) for name in names}
    for name, plane in planes.items():
        tifffile.imwrite(folder / name, plane, metadata=None)
    return planes


def planned(name, *files, overlays=()):
    return {"name": name, "files": [{"path": path, **more} for path, more in files], "overlays": list(overlays)}


def test_one_file_for_each_colour_in_any_order_gives_the_same_colours_the_same_id(root):
    planes = {**write_colours(root / "Rep1", ["1_DAPI.tif", "1_GFP.tif"]), **write_colours(root / "Rep2", ["2_GFP.tif", "2_DAPI.tif", "2_Cy5.tif"])}
    plan = {"fields": [
        planned("Rep1/1", ("Rep1/1_DAPI.tif", {"colour": "DAPI", "stain": "DAPI"}), ("Rep1/1_GFP.tif", {"colour": "GFP", "stain": "GFP"})),
        planned("Rep2/2", ("Rep2/2_GFP.tif", {"colour": "GFP", "stain": "GFP"}), ("Rep2/2_DAPI.tif", {"colour": "DAPI", "stain": "DAPI"}), ("Rep2/2_Cy5.tif", {"colour": "Cy5"}))]}
    read = Import(root, plan)
    assert [[channel.channel_id for channel in read.info(name).channels] for name in ("Rep1/1", "Rep2/2")] == [["dapi", "gfp"], ["gfp", "dapi", "cy5"]]
    assert np.array_equal(read.array("dapi", "Rep2/2"), planes["2_DAPI.tif"]) and np.array_equal(read.array("gfp", "Rep1/1"), planes["1_GFP.tif"])
    assert [colour.matched for colour in read.info("Rep2/2").reading.colours] == ["name", "name", "new"]
    assert {channel.identity_source for channel in read.info("Rep1/1").channels} == {"filename"}
    assert [source.path for source in read.info("Rep1/1").reading.sources] == ["Rep1/1_DAPI.tif", "Rep1/1_GFP.tif"]


def test_a_colour_picture_named_after_one_stain_shows_it_in_the_colour_that_holds_nearly_all(root):
    """As a microscope's software exports DAPI in blue: a scale bar and a little noise in the other two, which are kept."""
    signal, noise = numbers(60, 60, kind=np.uint8, top=250), numbers(60, 60, kind=np.uint8, top=9)
    blue, green, spread = np.dstack([noise, noise.T, signal]), np.dstack([noise, signal.T, noise.T]), np.dstack([signal, signal.T, noise])
    for picture_ in (blue, green, spread):
        picture_[50:52, 10:50] = 255
    for name, picture_ in {"1_DAPI.png": blue, "1_EdU.png": green, "2_DAPI.png": spread}.items():
        Image.fromarray(picture_).save(root / name)
    read = Import(root, {"fields": [planned("1", ("1_DAPI.png", {"colour": "DAPI", "stain": "DAPI"}), ("1_EdU.png", {"colour": "EdU", "stain": "EdU"})),
                                    planned("2", ("2_DAPI.png", {"colour": "DAPI", "stain": "DAPI"}))]})
    named = {channel.stain: channel.channel_id for channel in read.info("1").channels if channel.stain}
    assert set(named) == {"DAPI", "EdU"} and len(read.info("1").channels) == 6
    assert np.array_equal(read.array(named["DAPI"], "1"), blue[..., 2]) and np.array_equal(read.array(named["EdU"], "1"), green[..., 1])
    # Nobody knows which of two colours is the stain.
    assert [channel.stain for channel in read.info("2").channels] == [None, None, None]


@pytest.mark.parametrize("name", ["GFP", "DAPI"])
def test_the_name_of_a_file_says_nothing_of_its_colours_when_it_has_several(root, name):
    """One word of a name that may be written after several stains: nobody knows of which of the colours it is, nor that they come in its
    order. The colours keep what the file itself calls them, or are counted."""
    planes = numbers(3, 30, 30)
    (root / name).mkdir()
    for path, turn in (("two.tif", 1), (f"{name}/folder.tif", -1)):
        tifffile.imwrite(root / path, planes[:2, ::turn], imagej=True, metadata={"axes": "CYX"})
    tifffile.imwrite(root / "said.tif", planes[1:], imagej=True, metadata={"axes": "CYX", "Labels": ["Ch1", "Ch2"]})
    Image.fromarray(np.moveaxis(planes >> 5, 0, -1).astype(np.uint8)).save(root / "three.png")
    tifffile.imwrite(root / "one.tif", planes[0], metadata=None)
    paths = ("two.tif", f"{name}/folder.tif", "said.tif", "three.png", "one.tif")
    read = Import(root, {"fields": [{"files": [{"path": path, "colour": name, "stain": name}]} for path in paths]})
    by_path = {field["image_info"]["reading"]["sources"][0]["path"]: field["image_info"]["channels"] for field in read.fields.values()}
    assert {path: [(one["label"], one["stain"]) for one in by_path[path]] for path in paths} == {
        "two.tif": [("c1", None), ("c2", None)], f"{name}/folder.tif": [("c1", None), ("c2", None)], "said.tif": [("Ch1", None), ("Ch2", None)],
        "three.png": [("Red", None), ("Green", None), ("Blue", None)], "one.tif": [(name, name)]}


def test_files_whose_names_have_different_stains_are_not_joined_by_place_or_number(root):
    planes = numbers(4, 30, 30)
    for number, name in enumerate(("a_GFP", "b_GFP", "c_RFP")):
        tifffile.imwrite(root / f"{name}.tif", planes[:2] + number, imagej=True, metadata={"axes": "CYX"})
    read = Import(root, {"fields": [{"files": [{"path": f"{name}.tif", "colour": name[2:], "stain": name[2:]}]} for name in ("a_GFP", "b_GFP", "c_RFP")]})
    found = {name: [(one["channel_id"], one["label"]) for one in field["image_info"]["channels"]] for name, field in read.fields.items()}
    assert found["a_GFP"] == found["b_GFP"] == [("c1", "c1"), ("c2", "c2")] and found["c_RFP"] == [("c1-2", "c1"), ("c2-2", "c2")]
    # Both facts are of the reading: a channel goes into every result, and a version before these facts reads the image without them.
    assert [[(one["matched"], one.get("apart"), one["of_file"]) for one in read.fields[name]["image_info"]["reading"]["colours"]] for name in ("b_GFP", "c_RFP")] == [
        [("position", None, "GFP")] * 2, [("new", True, "RFP")] * 2]
    assert all("of_file" not in one for field in read.fields.values() for one in field["image_info"]["channels"])
    assert {name: reading_lines(field["image_info"]["reading"]) for name, field in read.fields.items()} == {
        "a_GFP": [], "b_GFP": ["色の名前の記録がないため、ほかの画像と、色の並びの順でそろえた"],
        "c_RFP": ["ファイルの名前にある染色がほかの画像と違うため、色の並びの順や番号ではそろえず、別の色にした"]}


def test_among_several_files_a_name_tells_whose_red_and_green_it_is(root):
    planes = (numbers(6, 30, 30) >> 5).astype(np.uint8)
    for path, part in (("1_DAPI.png", planes[:3]), ("1_EdU.png", planes[3:])):
        Image.fromarray(np.moveaxis(part, 0, -1)).save(root / path)
    read = Import(root, {"fields": [planned("1", ("1_DAPI.png", {"colour": "DAPI", "stain": "DAPI"}), ("1_EdU.png", {"colour": "EdU"}))]})
    assert [(one.label, one.stain) for one in read.info("1").channels] == [(f"{name} {shade}", None) for name in ("DAPI", "EdU") for shade in ("Red", "Green", "Blue")]


def test_a_size_that_only_the_resolution_may_hold_is_told_and_not_used(root):
    """As scikit-image writes it: a resolution, and no word that it is the size of a pixel."""
    plane = numbers(20, 20)
    options = {"imagej": True, "metadata": {"axes": "YX"}}
    tifffile.imwrite(root / "beside.tif", plane, resolution=(1e4 / 0.26, 1e4 / 0.26), resolutionunit=3, **options)
    tifffile.imwrite(root / "no-unit.tif", plane, resolution=(1 / 0.26, 1 / 0.26), resolutionunit=1, **options)
    tifffile.imwrite(root / "recorded.tif", plane, resolution=(1 / 0.26, 1 / 0.26), imagej=True, metadata={"axes": "YX", "unit": "um"})
    tifffile.imwrite(root / "screen.tif", plane, resolution=(72, 72), resolutionunit=2, metadata=None)
    read = Import(root)
    assert [name for name in read.fields if read.info(name).calibration] == ["recorded"]
    told = {name: [line for line in reading_lines(field["image_info"]["reading"]) if "解像度" in line] for name, field in read.fields.items()}
    assert told == {"beside": ["画素の大きさの記録なし。TIFF の解像度の欄：1 画素 0.26 µm"], "recorded": [], "screen": [],
                    "no-unit": ["画素の大きさの記録なし。TIFF の解像度の欄：1 画素 0.26（単位の記録なし）"]}


def test_the_pixels_say_which_colour_shows_the_nuclei_where_no_name_does(root):
    """The registered picture of BBBC007 A9: actin in the first colour, DNA in the second."""
    samples = Path(__file__).resolve().parents[1] / "apps/web/public/samples"
    actin, dna = (np.asarray(Image.open(samples / f"bbbc007-a9-{name}.webp").convert("L")) for name in ("actin", "dna"))
    tifffile.imwrite(root / "cells.tif", np.stack([actin, dna]), imagej=True, metadata={"axes": "CYX"})
    for name, plane in {"1_DAPI.tif": dna, "1_Cy5.tif": actin}.items():
        tifffile.imwrite(root / name, plane, metadata=None)
    read = Import(root, {"fields": [planned("1", ("1_DAPI.tif", {"colour": "DAPI", "stain": "DAPI"}), ("1_Cy5.tif", {"colour": "Cy5"}))]})
    cells = read.info("cells")
    assert cells.reading.nuclei == cells.channels[1].channel_id and np.array_equal(read.array(cells.reading.nuclei, "cells"), dna)
    assert read.info("1").reading.nuclei is None


def test_the_bits_of_a_detector_and_of_a_smaller_type_are_kept(root):
    """In the plane that is measured nothing shows them any more: 4,095 and 255 are no end of 16 bits (saturation.py)."""
    twelve = numbers(2, 30, 40, top=4000)
    twelve[0, 3, 3] = 4095
    tifffile.imwrite(root / "twelve.ome.tif", twelve, metadata={"axes": "CYX", "SignificantBits": 12})
    tifffile.imwrite(root / "stack.ome.tif", np.stack([twelve, twelve // 2]), metadata={"axes": "ZCYX", "SignificantBits": 12})
    tifffile.imwrite(root / "sixteen.tif", twelve, imagej=True, metadata={"axes": "CYX"})
    eight = numbers(20, 20, kind=np.uint8, top=250)
    eight[5, 5] = 255
    tifffile.imwrite(root / "two_a.tif", eight)
    tifffile.imwrite(root / "two_b.tif", numbers(20, 20))
    read = Import(root, {"fields": [planned("two", ("two_a.tif", {"colour": "a"}), ("two_b.tif", {"colour": "b"})),
                                    *(planned(name, (f"{name}{end}", {})) for name, end in (("twelve", ".ome.tif"), ("stack", ".ome.tif"), ("sixteen", ".tif")))]})
    bits = {name: [read.info(name).recorded_bits.get(channel.channel_id) for channel in read.info(name).channels] for name in read.fields}
    assert bits == {"two": [8, None], "twelve": [12, 12], "stack": [12, 12], "sixteen": [None, None]}
    assert "recorded_bits" not in read.info("sixteen").model_dump(mode="json")
    for name, cut_off in (("twelve", 4095), ("two", 255), ("stack", 4095)):
        info = read.info(name)
        channels = {channel.channel_id: read.array(channel.channel_id, name) for channel in info.channels}
        limit = limits_of(info, channels, {cid: read.array(cid, name, plane="outline") for cid in info.outline_arrays})[info.channels[0].channel_id]
        assert (limit.value, limit.record.found_by, limit.record.of_added_planes) == (cut_off, "recorded_bits", name == "stack")


def test_the_type_of_the_planes_is_recorded_before_they_are_added_and_widened(root):
    """A stack of whole numbers beside one of fractions is stored as fractions, and is one of whole numbers all the same."""
    from cytellect_analysis.acquisition_record import image_type
    from cytellect_analysis.experiment_comparison_brightness import stored_as

    whole = numbers(4, 20, 30, top=4000)
    values = {"w16": whole, "w32": whole.astype(np.uint32), "f32": (whole / 4000).astype(np.float32), "f64": whole / 4000}
    pairs = {**{name: (name,) for name in values}, "w16 beside f32": ("w16", "f32"), "w32 beside f32": ("w32", "f32")}
    fields = []
    for number, (name, colours) in enumerate(pairs.items()):
        for own in colours:
            tifffile.imwrite(root / f"{number}_{own}.ome.tif", values[own], metadata={"axes": "ZYX"})
        fields.append(planned(name, *((f"{number}_{own}.ome.tif", {"colour": own}) for own in colours)))
    read = Import(root, {"fields": fields})
    infos = {name: read.info(name) for name in pairs}
    assert {name: list(info.plane_types.values()) for name, info in infos.items()} == {
        "w16": ["uint16"], "w32": ["uint32"], "f32": ["float32"], "f64": ["float64"], "w16 beside f32": ["uint16", "float32"], "w32 beside f32": ["uint32", "float32"]}

    def types(place):
        fields = []
        for name, info in infos.items():
            channel = info.channels[min(place, len(info.channels) - 1)]
            fields.append({"field_id": name, "image_info": info.model_dump(mode="json"), "measured_channel_id": channel.channel_id, "channel_provenance": [
                {"channel": {**channel.model_dump(mode="json"), "channel_id": channel.channel_id}, "dtype": read.array(channel.channel_id, name).dtype.name}]})
        return stored_as(fields, "any")
    alone = {"w16": "uint16", "w32": "uint32", "f32": "fractions", "f64": "fractions"}
    assert read.array(infos["w16 beside f32"].channels[0].channel_id, "w16 beside f32").dtype == np.float64
    assert types(0) == {**alone, "w16 beside f32": "uint16", "w32 beside f32": "uint32"}
    assert types(1) == {**alone, "w16 beside f32": "fractions", "w32 beside f32": "fractions"}
    # One plane that was widened, too: a file of its own would hold the same numbers in the same type.
    for name, end in (("uint32", "uint32"), ("int16", "int16"), ("float64", "fractions")):
        info = {"plane_types": {"c": name}, "recorded_bits": {"c": 15} if name == "int16" else {}}
        assert image_type("float64", info, "c") == image_type(name, None, "c") == end


def test_one_file_for_each_height_and_moment(root):
    stack = numbers(2, 3, 2, 20, 20)  # moments, heights, colours
    files = []
    for t, z, c in np.ndindex(2, 3, 2):
        name = f"x_t{t}_z{z}_c{c}.tif"
        tifffile.imwrite(root / name, stack[t, z, c], metadata=None)
        files.append((name, {"colour": f"c{c}", "z": z, "t": t}))
    read = Import(root, {"fields": [planned("x", *files)]})
    assert list(read.fields) == ["x"] and np.array_equal(read.array("c1"), stack[0, :, 1].sum(axis=0))
    reading = read.info().reading
    assert (reading.heights.count, reading.times.count) == (3, 2) and len(reading.sources) == 6
    (root / "x_t0_z1_c1.tif").unlink()  # one that was not copied
    part = Import(root, {"fields": [planned("x", *(one for one in files if one[0] != "x_t0_z1_c1.tif"))]})
    assert np.array_equal(part.array("c1"), stack[0, [0, 2], 1].sum(axis=0))
    assert [one.model_dump() for one in part.info().reading.not_read] == [{"colour": "c1", "channel_id": "c1", "planes": [1]}]
    assert "ファイルから読めなかった面：c1 の Z 2 枚目" in reading_lines(part.info().reading.model_dump())


def test_a_colour_of_another_size_is_a_field_of_its_own_and_says_so(root):
    write_colours(root, ["a_DAPI.tif", "a_GFP.tif"])
    write_colours(root, ["a_Cy5.tif"], shape=(10, 10))
    read = Import(root, {"fields": [planned("a", *((f"a_{name}.tif", {"colour": name}) for name in ("DAPI", "GFP", "Cy5")))]})
    assert sorted(read.fields) == ["a", "a_Cy5"] and [channel.channel_id for channel in read.info("a").channels] == ["dapi", "gfp"]
    assert read.info("a").reading.other_size == ["a_Cy5.tif"] and read.info("a_Cy5").reading.other_size == ["a_DAPI.tif"]


def test_files_that_hold_more_than_the_plan_says_are_read_for_themselves(root):
    tifffile.imwrite(root / "a_c1.tif", numbers(2, 20, 20), imagej=True, metadata={"axes": "CYX"})
    write_colours(root, ["a_c2.tif"])
    read = Import(root, {"fields": [planned("a", ("a_c1.tif", {"colour": "c1"}), ("a_c2.tif", {"colour": "c2"}))]})
    assert {name: len(field["image_info"]["channels"]) for name, field in read.fields.items()} == {"a_c1": 2, "a_c2": 1}


def test_what_a_file_names_as_its_own_is_not_opened_again(root):
    """An OME set: each file holds one colour, and each names all."""
    planes = numbers(2, 16, 16)
    xml = ('<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:{own}"><Image ID="Image:0"><Pixels ID="Pixels:0" '
           'DimensionOrder="XYCZT" Type="uint16" SizeX="16" SizeY="16" SizeC="2" SizeZ="1" SizeT="1"><Channel ID="Channel:0:0" Name="DAPI"/>'
           '<Channel ID="Channel:0:1" Name="GFP"/><TiffData FirstC="0" IFD="0" PlaneCount="1"><UUID FileName="a_C0.ome.tif">urn:uuid:0</UUID></TiffData>'
           '<TiffData FirstC="1" IFD="0" PlaneCount="1"><UUID FileName="a_C1.ome.tif">urn:uuid:1</UUID></TiffData></Pixels></Image></OME>')
    for index in range(2):
        tifffile.imwrite(root / f"a_C{index}.ome.tif", planes[index], description=xml.format(own=index), metadata=None)
    read = Import(root)
    assert len(read.fields) == 1 and np.array_equal(read.array("gfp"), planes[1]) and len(read.info().reading.sources) == 2
    assert sum(event.get("read", 0) for event in read.events) == 2


def test_a_zip_is_read_like_a_folder(root):
    planes = numbers(2, 12, 12)
    content = []
    for index, plane in enumerate(planes):
        buffer = io.BytesIO()
        tifffile.imwrite(buffer, plane, metadata=None)
        content.append(buffer.getvalue())
    with zipfile.ZipFile(root / "inner.zip", "w") as inner:
        inner.writestr("deep.tif", content[1])
    with zipfile.ZipFile(root / "images.zip", "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("日 1/a_DAPI.tif", content[0])
        out.writestr("../../outside.tif", content[1])
        out.writestr("notes.txt", "a day")
        out.write(root / "inner.zip", "more/inner.zip")
    (root / "inner.zip").unlink()
    with zipfile.ZipFile(root / "table.xlsx", "w") as out:
        out.writestr("[Content_Types].xml", "<Types/>")
    with zipfile.ZipFile(root / "RoiSet.zip", "w") as out:
        out.writestr("0001-0001.roi", b"Iout")
    read = Import(root)
    sources = {field["image_info"]["reading"]["sources"][0]["path"] for field in read.fields.values()}
    assert sources == {"images.zip/日 1/a_DAPI.tif", "images.zip/../../outside.tif"}  # the third is the same picture as the second
    assert [one["why"] for one in read.aside] == ["copy"] and not (root.parent / "outside.tif").exists() and not list(root.parent.parent.glob("outside.tif"))
    assert read.without == {"images.zip/notes.txt": "not_an_image", "table.xlsx": "not_an_image", "RoiSet.zip": "not_an_image"}
    assert sum(event.get("read", 0) for event in read.events) == read.count
    broken = (root / "images.zip").read_bytes()
    (root / "images.zip").write_bytes(broken[:len(broken) // 2])
    assert Import(root).without["images.zip"] == "cut_off"


def test_a_picture_that_became_no_field_leaves_nothing_behind(root, monkeypatch):
    """Neither the names of its colours, nor itself as that of which another file would be a copy."""
    content = io.BytesIO()
    tifffile.imwrite(content, numbers(2, 12, 12), imagej=True, metadata={"axes": "CYX", "Labels": ["DAPI", "GFP"]})
    for name in ("a.tif", "b.tif"):
        (root / name).write_bytes(content.getvalue())
    write_colours(root, ["c.tif"])
    whole = Reading._image_info
    monkeypatch.setattr(Reading, "_image_info", lambda self, draft, *more: whole(self, draft, *more) if draft.name == "c" else 1 / 0)
    read = Import(root, strict=False)
    assert read.without == {"a.tif": "failed", "b.tif": "failed"} and not read.aside
    assert [channel.channel_id for channel in read.info("c").channels] == ["c1"] and [path.name for path in (read.folder / "out").iterdir()] == [
        read.fields["c"]["folder"]]


def test_colours_that_the_file_calls_the_same_can_be_told_apart(root):
    for name in ("a.tif", "b.tif"):
        tifffile.imwrite(root / name, numbers(2, 12, 12), ome=True, photometric="minisblack", metadata={"axes": "CYX", "Channel": {"Name": ["488/640 1x", "488/640 1x"]}})
    read = Import(root)
    channels = [[(channel.channel_id, channel.label) for channel in read.info(name).channels] for name in ("a", "b")]
    assert channels[0] == channels[1] and [label for _, label in channels[0]] == ["488/640 1x", "488/640 1x (2)"] and channels[0][0][0] != channels[0][1][0]


def test_long_work_on_a_file_shows_that_it_goes_on(root, monkeypatch):
    """Else a ZIP that takes minutes to unpack would be stopped like a file that hangs."""
    content = bytes(20 * 1024**2)
    with zipfile.ZipFile(root / "a.zip", "w") as out:
        out.writestr("a.bin", content)
    said = []
    look([File("a.zip", root / "a.zip", len(content))], root, lambda _bytes: True, lambda: said.append("unpacked"))
    assert len(said) == 2 + 1 + 3  # each file, and the one inside before it is unpacked, and its three pieces
    reading = Reading("i", [], root, root, lambda _event: None)
    monkeypatch.setattr(reading, "_alive", lambda: said.append("hashed"))
    assert reading._hash(File("a.zip", root / "a.zip", 1)) == hashlib.sha256((root / "a.zip").read_bytes()).hexdigest() and said.count("hashed") == 3


def test_names_in_a_zip_of_windows_in_japan(root):
    name = "画像/核.tif".encode("cp932").decode("cp437")
    entry = zipfile.ZipInfo(name)
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, numbers(8, 8), metadata=None)
    with zipfile.ZipFile(root / "a.zip", "w") as out:
        out.writestr(entry, buffer.getvalue())
    content = (root / "a.zip").read_bytes().replace(name.encode("utf-8"), name.encode("utf-8"))
    (root / "a.zip").write_bytes(content)
    found = look([File("a.zip", root / "a.zip", len(content))], root, lambda _bytes: True).files
    assert [file.path for file in found] in (["a.zip/画像/核.tif"], [f"a.zip/{name}"])


# --- what is set aside, and what gives no picture ---

def test_what_shows_the_same_once_more_is_set_aside_and_named(root):
    planes = write_colours(root, ["1_CH1.tif", "1_CH2.tif"], kind=np.uint8)
    merge = np.dstack([planes["1_CH1.tif"], planes["1_CH2.tif"], numbers(20, 20, kind=np.uint8, top=20)])
    tifffile.imwrite(root / "1_Overlay.tif", merge, metadata=None, photometric="rgb")
    regions = np.zeros((40, 40), np.uint16)
    for number in range(6):
        regions[5:15, 6 * number + 1:6 * number + 5] = number + 1
    tifffile.imwrite(root / "1_regions.tif", regions, metadata=None)
    shutil.copyfile(root / "1_CH1.tif", root / "again.tif")
    plan = {"fields": [planned("1", ("1_CH1.tif", {"colour": "CH1"}), ("1_CH2.tif", {"colour": "CH2"}), overlays=["1_Overlay.tif"])]}
    read = Import(root, plan)
    assert list(read.fields) == ["1"]
    assert {(one["path"], one["why"], one["of"]) for one in read.aside} == {
        ("1_Overlay.tif", "overlay", "1"), ("1_regions.tif", "regions", None), ("again.tif", "copy", "1")}  # one of its files once more
    # Whoever wants them gets them.
    wanted = Import(root, plan, use=frozenset(one["id"] for one in read.aside))
    assert set(wanted.fields) == {"1", "again", "1_Overlay", "1_regions"} and len(wanted.aside) == 3
    # Alone, an overlay is the picture that there is.
    for name in ("1_CH1.tif", "1_CH2.tif", "again.tif"):
        (root / name).unlink()
    assert list(Import(root).fields) == ["1_Overlay"]


def test_a_stain_that_no_cell_has_does_not_make_two_places_one(root):
    """The exported picture of it is the same empty one everywhere, byte for byte."""
    fields = []
    for name in ("A", "B", "C"):
        tifffile.imwrite(root / f"{name}_DAPI.tif", numbers(20, 20), metadata=None)
        tifffile.imwrite(root / f"{name}_GFP.tif", np.zeros((20, 20), np.uint8), metadata=None)
        fields.append(planned(name, (f"{name}_DAPI.tif", {"colour": "DAPI", "stain": "DAPI"}), (f"{name}_GFP.tif", {"colour": "GFP", "stain": "GFP"})))
    read = Import(root, {"fields": fields})
    assert sorted(read.fields) == ["A", "B", "C"] and not read.aside
    # What does show something is the same place, also beside another stain.
    gfp = numbers(20, 20)
    for name in ("A", "B", "C"):
        tifffile.imwrite(root / f"{name}_GFP.tif", gfp, metadata=None)
    again = Import(root, {"fields": fields})
    assert len(again.fields) == 1 and [one["why"] for one in again.aside] == ["instead", "instead"]


def test_the_same_file_twice_is_one_field_also_from_another_import(root):
    write_colours(root / "a", ["x.tif"])
    (root / "b").mkdir()
    shutil.copyfile(root / "a" / "x.tif", root / "b" / "y.tif")
    read = Import(root)
    assert list(read.fields) == ["x"] and [(one["path"], one["why"], one["of"]) for one in read.aside] == [("b/y.tif", "copy", "x")]
    other = Import(root, others=[{"id": "of another import", "name": "Day 1 x", "content": read.fields["x"]["made_of"]["content"], "bytes": [], "used": False}])
    assert not other.fields and [one["of"] for one in other.aside] == ["Day 1 x", "Day 1 x"]


def test_files_without_a_picture_say_why(root):
    write_colours(root, ["whole.tif"], shape=(80, 80))
    content = (root / "whole.tif").read_bytes()
    for name, bytes_ in {"notes.txt": b"stained on Monday", "メモ.txt": "月曜に染色".encode("cp932"), "table.csv": b"a,b\n1,2\n", "paper.pdf": b"%PDF-1.7", "empty.czi": b"", "撮影メモ.txt": b"", "empty.csv": b"", "metadata.txt": b"", "no ending": b"",
                         "part.tif": content[:len(content) // 2], "Image1.oif": "\ufeff[Version Info]".encode("utf-16-le"), ".DS_Store": b"\0\0\0\1Bud1", "._whole.tif": b"\0\5\x16\7",
                         "old.7z": b"7z\xbc\xaf'\x1c", "scan.zarr/0/.zarray": b"{}", "scan.zarr/.zgroup": b"{}", "slides/_Image_01_/stack1/frame_t_0.ets": b"SIS\0" + bytes(40)}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(bytes_)
    read = Import(root)
    assert list(read.fields) == ["whole"]
    assert read.without == {"notes.txt": "not_an_image", "メモ.txt": "not_an_image", "table.csv": "not_an_image", "paper.pdf": "not_an_image", "empty.czi": "empty",
                            "撮影メモ.txt": "not_an_image", "empty.csv": "not_an_image", "metadata.txt": "empty", "no ending": "empty",
                            "part.tif": "cut_off", "Image1.oif": "companions_missing", "old.7z": "archive", "scan.zarr": "format_not_read_yet",
                            "slides/_Image_01_/stack1/frame_t_0.ets": "part_of_another"}
    needs = {one["path"]: one["needs"] for event in read.events for one in event.get("without", ()) if one.get("needs")}
    assert needs == {"Image1.oif": ["Image1.oif.files"], "slides/_Image_01_/stack1/frame_t_0.ets": ["Image_01.vsi"]}
    assert sum(event.get("read", 0) for event in read.events) == read.count


def test_the_end_of_the_memory_ends_the_reading_and_not_the_file(root, monkeypatch):
    write_colours(root, ["a.tif", "b.tif"])
    whole = importing.open_images

    def short(path, within=None):
        if path.name == "b.tif":
            raise OutOfRoom("time")
        return whole(path, within)

    monkeypatch.setattr(importing, "open_images", short)
    read = Import(root)
    assert list(read.fields) == ["a"] and read.events[-1]["stopped"] == "time" and not read.without


# --- pictures of one file ---

def picture(name, series=0, size=(100, 100), z=1, place=None, um=0.5, channels=("DAPI",), **more):
    return Picture(name, {"C": len(channels), "Z": z, "T": 1, "Y": size[0], "X": size[1]}, np.dtype(np.uint16), tuple(Channel(name=one) for one in channels),
                   pixel_size_um=(um, um), place_um=place, series=series, **more)


def test_pictures_that_only_show_another_one_again():
    pictures = [
        picture("TileScan 1 (tile 1)", 0, turn={"M": 0}), picture("TileScan 1 (tile 2)", 0, turn={"M": 1}), picture("TileScan 1 Merged", 1, size=(100, 190)),
        picture("Cells", 2, z=9), picture("Cells_MaxProj", 3), picture("Cells / FLIM", 4, made_from="Cells"), picture("Cells / FLIM / Fast", 5, made_from="Cells / FLIM"),
        picture("SIM (phase 1)", 6, turn={"P": 0}), picture("SIM (phase 2)", 6, turn={"P": 1}), picture("SIM (phase 3)", 6, turn={"P": 2}),
        picture("label", 7, beside="label"), picture("small", 8, size=(10, 10), beside="thumbnail"), picture("Position 2", 9)]
    found, left = positions(pictures)
    assert [position.pictures[0].name for position in found] == ["TileScan 1 Merged", "Cells", "SIM (phase 1)", "Position 2"]
    assert {(group.why, len(group.positions), group.of) for group in left} == {
        ("tiles", 2, "TileScan 1 Merged"), ("projection", 1, "Cells"), ("computed", 2, "Cells"), ("repeats", 2, "SIM"), ("overview", 1, None)}
    tiles = next(group for group in left if group.why == "tiles")
    assert [(one.pictures[0].name, one.number) for one in tiles.positions] == [("TileScan 1 (tile 1)", 0), ("TileScan 1 (tile 2)", 1)]
    # Tiles that nobody joined are places of their own, and a file with nothing but its label gives that.
    assert len(positions(pictures[:2])[0]) == 2 and len(positions(pictures[10:11])[0]) == 1


def test_pictures_that_hold_one_colour_each_of_the_same_place_are_one_field():
    one = [picture("Image002", 0, place=(5, 9), channels=("Green",)), picture("Image008", 1, place=(7, 9), channels=("Green",)),
           picture("Image010", 2, place=(7, 9), channels=("Blue",)), picture("Image005", 3, place=(5, 9), channels=("Blue",))]
    found, _ = positions(one)
    assert [[member.name for member in position.pictures] for position in found] == [["Image002", "Image005"], ["Image008", "Image010"]]
    # Not the same colour twice, not another scale, and not where the stage was never moved by a motor.
    assert len(positions([one[0], picture("again", 4, place=(5, 9), channels=("Green",))])[0]) == 2
    assert len(positions([one[0], picture("zoom", 4, place=(5, 9), um=0.2, channels=("Blue",))])[0]) == 2
    assert len(positions([picture("a", place=(0.0, 0.0), channels=("Green",)), picture("b", 1, place=(0.0, 0.0), channels=("Blue",))])[0]) == 2


def test_fields_of_the_same_place_know_of_each_other():
    found, _ = positions([picture("a", 0, place=(100, 100)), picture("b", 1, place=(103, 100)), picture("c", 2, place=(160, 100)), picture("d", 3)])
    assert [[other.name for other in position.same_place] for position in found] == [["b"], ["a"], [], []]


def test_a_plate_with_thousands_of_places_takes_no_time():
    import time
    start = time.perf_counter()
    found, _ = positions([picture(f"Well {index // 9}, Field {index % 9}", index, place=(index * 500.0, 3.0)) for index in range(4000)])
    assert len(found) == 4000 and time.perf_counter() - start < 5


# --- reading again ---

def test_only_what_is_new_or_wanted_in_another_way_is_read_again(root):
    for name in ("a.tif", "b.tif"):
        tifffile.imwrite(root / name, numbers(4, 20, 20), imagej=True, metadata={"axes": "ZYX", "spacing": 1, "unit": "um"})
    write_colours(root, ["flat.tif"])
    first = Import(root)
    assert len(first.fields) == 3
    assert not Import(root, **first.done).fields
    write_colours(root, ["later.tif"])
    assert list(Import(root, **first.done).fields) == ["later"]
    (root / "later.tif").unlink()
    form = first.fields["a"]["form"]
    again = Import(root, forms={form: {"heights": {"mode": "plane", "first": 1}}}, **first.done)
    assert sorted(again.fields) == ["a", "b"] and again.fields["a"]["key"] == first.fields["a"]["key"] and again.fields["a"]["way"] != first.fields["a"]["way"]
    # One field in its own way, the others as the form.
    alone = Import(root, single={first.fields["b"]["key"]: {"heights": {"mode": "plane", "first": 2}}}, **first.done)
    assert list(alone.fields) == ["b"] and alone.info("b").reading.heights.first == 2


def test_a_field_that_is_read_in_another_way_keeps_its_colours(root):
    write_colours(root, ["1_a.tif"])
    tifffile.imwrite(root / "2.tif", numbers(3, 2, 20, 20), imagej=True, metadata={"axes": "ZCYX", "spacing": 1, "unit": "um"})
    first = Import(root)
    ids = [channel.channel_id for channel in first.info("2").channels]
    known = KnownColours()
    known.identify([importing.Colour(name="Cy3"), importing.Colour(name="Cy5")])  # another order that stands before it
    again = Import(root, forms={first.fields["2"]["form"]: {"heights": {"mode": "plane", "first": 0}}}, known=known, **first.done)
    assert [channel.channel_id for channel in again.info("2").channels] == ids


def ome_set(folder, files, positions, colours):
    """OME files that name each other: ``files`` says for each of them which position and colour it holds. Its planes, by both."""
    planes, folder = {place: numbers(20, 30) for place in files.values()}, Path(folder)
    marks = {place: (name, number) for number, (name, place) in enumerate(files.items())}
    images = "".join(
        f'<Image ID="Image:{position}" Name="Pos{position}"><Pixels ID="Pixels:{position}" DimensionOrder="XYCZT" Type="uint16" SizeX="30" SizeY="20" '
        f'SizeC="{len(colours)}" SizeZ="1" SizeT="1">' + "".join(f'<Channel ID="Channel:{position}:{index}" SamplesPerPixel="1" Name="{colour}"/>'
                                                               for index, colour in enumerate(colours))
        + "".join('<TiffData IFD="0" FirstC="{0}" FirstZ="0" FirstT="0" PlaneCount="1"><UUID FileName="{1}">urn:uuid:{2}</UUID></TiffData>'.format(index, *marks[position, index])
                  for index in range(len(colours))) + "</Pixels></Image>" for position in range(positions))
    for number, (name, place) in enumerate(files.items()):
        record = f'<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:{number}">{images}</OME>'
        tifffile.imwrite(folder / name, planes[place], description=record, metadata=None)
    return planes


def test_one_position_of_a_set_lacks_nothing_and_the_others_can_follow(root):
    planes = ome_set(root, {"s_p0.ome.tif": (0, 0), "s_p1.ome.tif": (1, 0)}, 2, ["DAPI"])
    (root / "s_p1.ome.tif").rename(root.parent / "later.tif")
    first = Import(root)
    assert np.array_equal(first.array("dapi"), planes[0, 0]) and list(first.fields) == ["s_p0"]
    assert not first.info().reading.absent and not reading_lines(first.info().reading.model_dump())
    assert not Import(root, **first.done).fields  # nothing new was chosen
    (root.parent / "later.tif").rename(root / "s_p1.ome.tif")
    again = Import(root, **first.done)
    assert np.array_equal(again.array("dapi"), planes[1, 0]) and len(again.fields) == 1
    assert len(again.there) == 2 and not again.gone


def test_a_file_whose_record_lies_in_another_one_says_so(root):
    """As from a plate: the TIFF holds the planes, and the names and the size are in a file that was not chosen."""
    record = ('<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:1">'
              '<BinaryOnly MetadataFile="plate.companion.ome" UUID="urn:uuid:2"/></OME>')
    tifffile.imwrite(root / "A01.ome.tif", numbers(12, 12), description=record, metadata=None)
    read = Import(root)
    assert reading_lines(read.info().reading.model_dump()) == [NAMELESS, "一緒に選ばれていないファイル：「plate.companion.ome」"]


def test_a_colour_whose_file_is_missing_is_named_and_can_follow(root):
    files = {"f_C0.ome.tif": (0, 0), "f_C1.ome.tif": (0, 1), "f_C2.ome.tif": (0, 2)}
    planes = ome_set(root, files, 1, ["DAPI", "GFP", "Cy5"])
    plan = {"fields": [planned("f", *((name, {"colour": f"C{index}"}) for index, name in enumerate(files)))]}
    whole = Import(root, plan)  # that the names speak of three colours, too, changes nothing
    assert len(whole.fields) == 1 and all(np.array_equal(whole.array(name), planes[0, index]) for index, name in enumerate(("dapi", "gfp", "cy5")))
    (root / "f_C1.ome.tif").rename(root.parent / "later.tif")
    first = Import(root)
    assert [channel.channel_id for channel in first.info().channels] == ["dapi", "cy5"] and np.array_equal(first.array("cy5"), planes[0, 2])
    assert reading_lines(first.info().reading.model_dump()) == ["ファイルから読めなかった面：GFP", "一緒に選ばれていないファイル：「f_C1.ome.tif」"]
    (root.parent / "later.tif").rename(root / "f_C1.ome.tif")
    again = Import(root, **first.done)
    assert np.array_equal(again.array("gfp"), planes[0, 1])
    # It holds all that the first one held, and takes its place.
    assert again.gone == {field["key"]: [new["key"] for new in again.fields.values()] for field in first.fields.values()} and len(again.there) == 1


# --- real files ---

def test_the_files_of_the_makers(root):
    for name in ("retina.lif", "spleen.oib", "septin.lsm"):
        shutil.copyfile(FORMATS / name, root / name)
    read = Import(root)
    assert {name: [(channel.channel_id, channel.stain) for channel in read.info(name).channels] for name in read.fields} == {
        "retina Image002": [("green", None), ("blue", None)], "retina Image008": [("green", None), ("blue", None)],
        "spleen": [("dapi", "DAPI"), ("alexa594", "Alexa Fluor 594")],
        "septin": [("dapi", "DAPI"), ("alexa488", "Alexa Fluor 488"), ("alexa546", "Alexa Fluor 546")]}
    assert read.info("retina Image002").reading.of == 4 and read.info("spleen").reading.reader == "oiffile"
    assert not read.aside and not read.without
    # What the comparison of the brightness needs of the files is saved with each field.
    record = read.fields["spleen"]["image_info"]["acquisition"]
    assert record["channels"] == {name: {"exposure_ms": None, "gain": gain, "binning": None, "detector": None, "digital_gain": 1, "light_power": light,
                                         "pinhole_um": 80, "scanned": True} for name, gain, light in (("dapi", 521, 10), ("alexa594", 708, 20))}
    assert record["objective_magnification"] == 20


def test_the_methods_say_how_the_images_were_read(root):
    tifffile.imwrite(root / "a.tif", numbers(3, 5, 20, 20), imagej=True, metadata={"axes": "TZYX", "spacing": 0.5, "unit": "um", "finterval": 30.0})
    part = Import(root, forms={"TIFF C1 Z T": {"heights": {"first": 1, "last": 3}, "time": 2}}).info().reading.model_dump()
    by = f"read with tifffile {tifffile.__version__} (TIFF)"
    projected = "pixel by pixel and without scaling, and outlines were detected on the largest value of the same planes"
    nameless = "the file does not name its one channel, which is taken as the same in all images of one channel without a name"
    assert methods_sentence(part) == f"{by}; the values are the sum of Z planes 2-4 of 5, 0.5 um apart, {projected}; time point 3 of 3 (60 s) was used; {nameless}."
    # Stacks of several sizes that were read in one way are one sentence; an image that no import read is only counted.
    (root / "a.tif").unlink()
    for name, count, step in (("b", 4, 0.5), ("c", 9, 0.3), ("d", 6, 0.5)):
        tifffile.imwrite(root / f"{name}.tif", numbers(count, 20, 20), imagej=True, metadata={"axes": "ZYX", "spacing": step, "unit": "um"})
    tifffile.imwrite(root / "flat.tif", numbers(20, 20), metadata=None)
    read = Import(root)
    assert methods_lines([*(read.info(name).reading.model_dump() for name in ("b", "c", "d", "flat")), None]) == [
        f"3 of 5 images: {by}; the values are the sum of all Z planes (4 to 9), 0.3 to 0.5 um apart, {projected}; {nameless}.", f"1 of 5 images: {by}; {nameless}."]


def test_a_set_of_a_microscope_may_come_in_a_zip(root):
    """An image of Olympus with its folder, packed on the computer of the microscope."""
    import oiffile
    oiffile.oib2oif(FORMATS / "spleen.oib", root.parent, verbose=0)
    with zipfile.ZipFile(root / "day 1.zip", "w") as out:
        for path in sorted(root.parent.rglob("*")):
            if path.is_file() and path.suffix in (".oif", ".tif", ".pty", ".lut", ".roi", ".bmp"):
                out.write(path, path.relative_to(root.parent))
    shutil.copyfile(FORMATS / "spleen.oib", root / "same.oib")
    read = Import(root)
    assert len(read.fields) == 2 and not read.without
    packed, plain = (next(name for name in read.fields if (name == "same") is same) for same in (False, True))
    assert read.info(packed).reading.format == "OIF" and np.array_equal(read.array("dapi", packed), read.array("dapi", plain))


# --- names, and the process ---

def test_names():
    assert [stem(name) for name in ("a.ome.tif", "b.czi", "50x.oif", "d.v2.TIFF", ".tif", "noending")] == ["a", "b", "50x", "d.v2", ".tif", "noending"]
    assert common_name(["A01_s1_w1.tif", "A01_s1_w2.tif"]) == "A01_s1" and common_name(["x_c001.tif", "x_c002.tif"]) == "x"
    assert common_name(["DAPI.tif", "GFP.tif"]) == "DAPI"
    long = named("x" * 200 + "end", "Position 7")
    assert len(long) <= 120 and long.endswith("end Position 7")
    assert named("  \n ") == "image"


def test_index_files_come_first_and_their_folders_with_them(root):
    names = ["b.tif", "Exp/Image1.oif", "Exp/Image1.oif.files/s_C001.tif", "Exp/Image1.oif.files/s_C001.pty", "Exp/other.tif"]
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(b"II*\0")
    sets = arranged([File(name, root / name, 4, index=name.endswith(".oif"), number=number) for number, name in enumerate(names)], {"fields": []}, {})
    assert [[file.path for file in one.files] for one in sets] == [names[1:4], ["b.tif"], ["Exp/other.tif"]]


def test_the_process_reads_one_import_and_ends(root):
    write_colours(root, ["a.tif"])
    for name in ("out", "scratch"):
        (root.parent / name).mkdir()
    job = {"import_id": "import-1", "files": [{"path": "a.tif", "place": str(root / "a.tif"), "bytes": (root / "a.tif").stat().st_size, "mark": "a.tif", "number": 0, "copy": 0}],
           "out": str(root.parent / "out"), "scratch": str(root.parent / "scratch"), "within": str(root), "plan": {"fields": []}, "use": [], "forms": {}, "single": {}, "known": [],
           "rows": [], "others": [], "former": [], "copies": [], "set_aside": [], "seen": {}, "again": "", "coming": {}, "later": [], "lost": {}, "keep_free": 0, "room": {"heap_mb": 512, "seconds": 30}}
    out = io.StringIO()
    main(io.StringIO(json.dumps(job) + "\n"), out)
    events = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [next(iter(event)) for event in events] == ["read", "now", "now", "field", "set", "end"]
    main(io.StringIO(""), out)  # the one who waits for it has gone


def test_the_type_of_the_numbers_of_a_colour_and_the_range_of_fractions(root):
    """What tells two images on different scales (acquisition_record.py): the type of the file, and not that of the plane they are stored
    in; and where fractions lie."""
    eight, sixteen = numbers(20, 20, kind=np.uint8, top=250), numbers(20, 20)
    tifffile.imwrite(root / "a.tif", eight)
    tifffile.imwrite(root / "b.tif", sixteen)
    tifffile.imwrite(root / "d.tif", sixteen[::-1])
    tifffile.imwrite(root / "c.tif", (sixteen / sixteen.max()).astype(np.float32))
    tifffile.imwrite(root / "stack.ome.tif", np.stack([eight, eight]), metadata={"axes": "ZYX"})
    read = Import(root, {"fields": [planned("two", ("a.tif", {"colour": "a"}), ("b.tif", {"colour": "b"})), planned("three", ("d.tif", {"colour": "d"}), ("c.tif", {"colour": "c"})),
                                    planned("stack", ("stack.ome.tif", {}))]})

    def types(name):
        info = read.info(name)
        return [image_type(read.array(channel.channel_id, name).dtype.name, info.model_dump(mode="json"), channel.channel_id) for channel in info.channels]
    assert (types("two"), types("three")) == (["uint8", "uint16"], ["uint16", "fractions"])
    assert types("stack") == [read.array(read.info("stack").channels[0].channel_id, "stack").dtype.name] == ["uint16"]
    ranges = read.info("three").value_ranges
    assert list(ranges) == [read.info("three").channels[1].channel_id] and "value_ranges" not in read.info("two").model_dump(mode="json")
    own = next(iter(ranges.values()))
    assert own.largest == 1 and 0 <= own.smallest <= own.background < 1


# --- images of regions, beside the images they were drawn on ---

BBBC039 = Path(__file__).parents[1] / "fixtures/public/bbbc039"


def beside(root, name="{}_mask"):
    """The five images of BBBC039 with their masks beside them. Nuclei that touch have 1, 2 and 3 there, all others have 1: a number is
    many pieces, and only its name and its place say what such a file is."""
    images, masks = (sorted((BBBC039 / folder).iterdir()) for folder in ("image", "mask"))
    for index, (image, mask) in enumerate(zip(images, masks, strict=True)):
        shutil.copyfile(image, root / f"a{index}.tif")
        shutil.copyfile(mask, root / f"{name.format(f'a{index}')}.png")


@pytest.mark.parametrize("name", ["{}_mask", "{}_cp_masks", "{}Mask"])
def test_the_masks_beside_the_images_of_a_public_set_are_set_aside(root, name):
    beside(root, name)
    read = Import(root)
    assert list(read.fields) == [f"a{index}" for index in range(5)] and [one["why"] for one in read.aside] == ["regions"] * 5
    assert len(Import(root, use=frozenset(one["id"] for one in read.aside)).fields) == 10  # one press takes them as images


def test_a_mask_of_few_values_without_its_image_or_its_name_is_an_image(root):
    """Which can be left out like any other. That a photograph is set aside would be the worse error."""
    beside(root, "{}_nuclei")
    assert len(Import(root).fields) == 10
    beside(root)
    for index in range(5):
        (root / f"a{index}.tif").unlink()
        (root / f"a{index}_nuclei.png").unlink()
    Image.fromarray(np.zeros((40, 40), np.uint8)).save(root / "a0.png")  # of another size
    assert len(Import(root).fields) == 6


def test_the_masks_of_several_colours_of_one_image_are_set_aside_together(root):
    regions = np.zeros((60, 60), np.uint16)
    for number in range(4):
        regions[5:25, 14 * number + 2:14 * number + 13] = number * 3 % 4 + 1
    for number, stain in enumerate(("DAPI", "GFP")):
        tifffile.imwrite(root / f"a1_{stain}.tif", numbers(60, 60), metadata=None)
        tifffile.imwrite(root / f"a1_{stain}_mask.tif", np.roll(regions, 9 * number, axis=0), metadata=None)
    colours = [(stain, {"colour": stain, "stain": stain}) for stain in ("DAPI", "GFP")]
    plan = {"fields": [planned("a1", *((f"a1_{stain}.tif", more) for stain, more in colours)), planned("a1_mask", *((f"a1_{stain}_mask.tif", more) for stain, more in colours))]}
    read = Import(root, plan)
    assert list(read.fields) == ["a1"] and [(one["why"], len(one["files"]) if "files" in one else 2) for one in read.aside] == [("regions", 2)]
    # An image that was put together with a mask stays an image, with all of its colours.
    plan = {"fields": [planned("a1", ("a1_DAPI.tif", {"colour": "DAPI"}), ("a1_GFP_mask.tif", {"colour": "GFP"}))]}
    (root / "a1_GFP.tif").unlink()
    (root / "a1_DAPI_mask.tif").unlink()
    read = Import(root, plan)
    assert len(read.info("a1").channels) == 2 and not read.aside
    assert np.array_equal(read.array("dapi", "a1"), tifffile.imread(root / "a1_DAPI.tif"))


def test_numbered_regions_are_known_by_their_pixels_with_crumbs_and_where_they_touch():
    drawn = np.zeros((200, 200), np.uint16)
    for number in range(16):  # squares that touch, in no order, as a program numbers them
        y, x = divmod(number, 4)
        drawn[20 + 40 * y:60 + 40 * y, 20 + 40 * x:60 + 40 * x] = 1 + number * 5 % 16
    drawn[0:8:2, 0:8:2] = np.arange(1, 17).reshape(4, 4)  # a crumb of each: twice as many pieces as numbers
    assert holds_regions(drawn) and holds_regions(drawn[10:110, 10:110]) and holds_regions(drawn + 7)
    assert not holds_regions((drawn > 0).astype(np.uint8)) and holds_regions((drawn > 0).astype(np.uint8), called=True)
    assert [mask_of(name) for name in ("a1_mask", "a1_cp_masks", "a1Mask", "img 3 MASK", "ROI1", "Cy3-labeled", "Mask_Tanaka", "unmask", "mask", "a1_seg")] == [
        "a1", "a1", "a1", "img 3", *[None] * 6]


@pytest.mark.parametrize("file", sorted((BBBC039 / "image").iterdir()), ids=lambda file: file.name[8:14])
def test_a_picture_is_never_taken_for_regions_however_few_steps_it_has(file):
    """Of a real image: dark, of few photons, with two values (a camera of one bit, or made black and white), saturated, and smoothed before."""
    from scipy.ndimage import gaussian_filter
    picture_ = tifffile.imread(file).astype(float)
    low, top = np.percentile(picture_, (1, 99.9))
    for shown in (picture_, gaussian_filter(picture_, 4)):
        part = (shown - low) / (top - low)
        for levels in (1, 2, 3, 6, 12, 40):
            for gain in (1, 8):
                assert not holds_regions(np.clip(part * levels * gain, 0, levels).astype(np.uint8)), (levels, gain)
        for photons in (0.03, 0.1, 0.3):
            counted = np.random.default_rng(1).poisson(np.clip(part, 0, 1) / np.clip(part, 0, 1).mean() * photons)
            assert not any(holds_regions(kind) for kind in (counted.astype(np.uint16), (counted > 0).astype(np.uint8)))


@pytest.mark.parametrize("place", ["ROI1/cell", "Cy3-labeled/cell", "EdU label/cell", "SEG2-KO/cell", "Mask_Tanaka/cell", "masks/cell", "GFP_contour", "a_foreground"])
def test_a_word_in_the_name_of_a_picture_or_its_folder_sets_nothing_aside(root, place):
    picture_ = tifffile.imread(sorted((BBBC039 / "image").iterdir())[0]).astype(float)
    dark = np.random.default_rng(2).poisson(picture_ / picture_.mean() * 0.1).astype(np.uint8)
    (root / place).parent.mkdir(exist_ok=True)
    tifffile.imwrite(root / f"{place}.tif", dark, metadata=None)
    assert len(Import(root).fields) == 1


def test_a_marker_and_its_dye_are_the_name_of_a_colour_together(root):
    """Of slides on which several markers have one dye, and one marker has another dye on each: these are not equally bright."""
    place = importlib.util.spec_from_file_location("flow_files", Path(__file__).parents[1] / "scripts/flow_files.py")
    files = importlib.util.module_from_spec(place)
    place.loader.exec_module(files)

    def slide(name, *colours):
        planes = [numbers(300, 320) for _ in colours]
        files.write_qptiff(root / name, planes, {"channels": [{"name": marker, "ms": 5, **({"dye": dye} if dye else {})} for marker, dye in colours], "um": 0.5})
    slide("1.qptiff", ("Nuclei", "DAPI"), ("PanCK", "Opal 690"), ("CD8", "Opal 520"))
    slide("2.qptiff", ("DAPI", None), ("CD68", "Opal 690"), ("CD8", "Opal 570"), ("PanCK", "Opal 690"))
    read = Import(root)
    said = {name: {channel.stain: channel.channel_id for channel in read.info(name).channels} for name in ("1", "2")}
    assert [[*said[name]] for name in ("1", "2")] == [["DAPI", "PanCK (Opal 690)", "CD8 (Opal 520)"], ["DAPI", "CD68 (Opal 690)", "CD8 (Opal 570)", "PanCK (Opal 690)"]]
    assert [channel.label for channel in read.info("1").channels] == [*said["1"]]
    assert said["1"]["DAPI"] == said["2"]["DAPI"] and said["1"]["PanCK (Opal 690)"] == said["2"]["PanCK (Opal 690)"]
    assert said["2"]["CD68 (Opal 690)"] not in said["1"].values()
    # In a comparison a marker with two dyes is two colours.
    images = [OneImage(name, [channel.model_dump(mode="json") for channel in read.info(name).channels], said[name]["DAPI"]) for name in ("1", "2")]
    assert sorted(sorted(colour.ids) for colour in colours_of(images)) == [["1"], ["1", "2"], ["1", "2"], ["2"], ["2"]]
    # A name beside a dye that no record calls a marker is that of a detector or a track, and says less.
    assert specification("x", said_of(Channel(name="Track 1", dye="Opal 520")), "ome_metadata", 0)["label"] == "Opal 520"
