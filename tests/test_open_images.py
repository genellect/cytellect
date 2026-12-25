"""Whatever a file is, its pictures come out with the values of the file. The planes made here hold numbers drawn at random:
they check the reading of a format, not of a biological image. The files of the makers are real ones (fixtures/public/formats)."""
import hashlib
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import open_images as reading
from cytellect_analysis.images import read_tiff
from cytellect_analysis.open_images import MissingPlane, NoPicture, open_images, storable, write_ome_tiff
from PIL import Image

FORMATS = Path(__file__).parents[1] / "fixtures/public/formats"
needs_fiji = pytest.mark.skipif(not os.environ.get("CYTELLECT_FIJI_EXECUTABLE"), reason="the general reader is part of Fiji")
RNG = np.random.default_rng(20261225)


def numbers(*shape, kind=np.uint16, top=4000):
    return RNG.integers(0, top, shape).astype(kind)


@pytest.fixture(autouse=True)
def without_the_general_reader(monkeypatch, request):
    """What the readers of this package do alone; the tests of the general reader ask for it."""
    if "general" not in request.fixturenames:
        monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)
        monkeypatch.setattr(reading, "_general", None)


@pytest.fixture(scope="module")
def general():
    yield
    reading.close_general_reader()


def sizes(picture):
    return tuple(picture.sizes[axis] for axis in "CZTYX")


def every_plane(file, picture):
    c, z, t, y, x = sizes(picture)
    return np.stack([file.plane(picture, c=i, z=j, t=k) for i in range(c) for j in range(z) for k in range(t)]).reshape(c, z, t, y, x)


# The real files: sizes, the colours as the file names them, the pixel size, and the first 16 digits of the hash of the first
# plane, which the reader used here and Bio-Formats agree on.
REAL = {
    "retina.lif": ((1, 1, 1, 512, 512), ["Green"], 1.51663),
    "spleen.oib": ((2, 1, 1, 640, 640), ["DAPI", "Alexa Fluor 594"], 0.994),
    "septin.lsm": ((3, 1, 1, 512, 512), ["DAPI", "Alexa Fluor 488", "Alexa Fluor 546"], 0.195684),
}


@pytest.mark.parametrize("name", REAL)
def test_a_file_of_a_microscope_maker(name):
    shape, colours, size = REAL[name]
    with open_images(FORMATS / name) as file:
        first = file.pictures[0]
        assert sizes(first) == shape and [channel.dye or channel.name for channel in first.channels] == colours
        assert first.pixel_size_um == pytest.approx((size, size), rel=1e-5)
        assert file.plane(first).max() > 0


@needs_fiji
@pytest.mark.parametrize(("name", "shape"), [("hippocampus.nd2", (2, 1, 1, 194, 194)), ("line-scan.czi", (1, 1, 150, 1, 512))])
def test_a_file_that_only_the_general_reader_knows(general, name, shape):
    with open_images(FORMATS / name) as file:
        first = file.pictures[0]
        assert isinstance(file, reading._General) and sizes(first) == shape and file.plane(first).max() > 0
        assert first.pixel_size_um and first.channels[0].name


@needs_fiji
@pytest.mark.parametrize("name", REAL)
def test_two_readers_see_the_same_values(general, name):
    with open_images(FORMATS / name) as file:
        other = reading._General(FORMATS / name)
        assert not isinstance(file, reading._General)
        for mine, theirs in zip([one for one in file.pictures if not one.beside], other.pictures, strict=True):
            assert np.array_equal(every_plane(file, mine), every_plane(other, theirs))


def test_the_real_files_are_the_published_ones():
    for one in json.loads((FORMATS / "sources.json").read_text(encoding="utf-8"))["files"]:
        content = (FORMATS / one["file"]).read_bytes()
        assert len(content) == one["bytes"] and hashlib.sha256(content).hexdigest() == one["sha256"] and one["licence"] in ("CC0 1.0", "CC BY 4.0")


def test_a_hyperstack_of_imagej_keeps_its_axes_and_names(tmp_path):
    stack = numbers(3, 4, 2, 20, 30)  # T, Z, C
    tifffile.imwrite(tmp_path / "a.tif", stack, imagej=True, resolution=(5, 5),
                     metadata={"axes": "TZCYX", "unit": "um", "spacing": .5, "finterval": 2., "Labels": ["DAPI", "Ki67"] * 12})
    with open_images(tmp_path / "a.tif") as file:
        picture = file.pictures[0]
        assert sizes(picture) == (2, 4, 3, 20, 30) and np.array_equal(every_plane(file, picture), stack.transpose(2, 1, 0, 3, 4))
        assert [channel.name for channel in picture.channels] == ["DAPI", "Ki67"] and picture.pixel_size_um == (.2, .2)
        assert (picture.z_step_um, picture.time_step_s, picture.unnamed) == (.5, 2, "")


@pytest.mark.parametrize("kind", ["u1", "u2", "u4", "i1", "i2", "i4", "f2", "f4", "f8", "?"])
def test_every_type_of_value_is_kept(tmp_path, kind):
    plane = (RNG.normal(0, 50, (16, 16)) if np.dtype(kind).kind in "if" else RNG.integers(0, 200, (16, 16))).astype(kind)
    tifffile.imwrite(tmp_path / "a.tif", plane)
    with open_images(tmp_path / "a.tif") as file:
        read = file.plane(file.pictures[0])
        assert np.array_equal(read, plane) and (read.dtype == plane.dtype or kind == "?")
        # What is kept of it for the analysis holds the same values.
        write_ome_tiff(tmp_path / "b.ome.tif", [storable(read)], file.pictures[0], storable(read).dtype)
        assert np.array_equal(tifffile.imread(tmp_path / "b.ome.tif"), plane)


def test_values_outside_of_32_bits_go_into_a_fraction():
    assert storable(np.array([[1, 2 ** 40]])).dtype == np.float64 and storable(np.array([[1, 70000]])).dtype == np.uint32
    assert storable(np.array([[-1, 70000]])).dtype == np.int32


@pytest.mark.parametrize("planar", ["contig", "separate"])
def test_a_colour_picture_is_its_red_green_and_blue(tmp_path, planar):
    picture = numbers(16, 24, 3, kind=np.uint8, top=255)
    tifffile.imwrite(tmp_path / "a.tif", picture if planar == "contig" else np.moveaxis(picture, -1, 0), photometric="rgb", planarconfig=planar)
    with open_images(tmp_path / "a.tif") as file:
        first = file.pictures[0]
        assert first.colours and [channel.name for channel in first.channels] == ["Red", "Green", "Blue"]
        assert np.array_equal(every_plane(file, first)[:, 0, 0], np.moveaxis(picture, -1, 0))


def test_planes_that_the_file_does_not_name(tmp_path):
    for name, planes, expected in (("eight", numbers(8, 32, 32), (1, 8)), ("three", numbers(3, 32, 32), (3, 1))):
        with tifffile.TiffWriter(tmp_path / f"{name}.tif") as out:
            for plane in planes:
                out.write(plane, contiguous=False, metadata=None, photometric="minisblack")
        with open_images(tmp_path / f"{name}.tif") as file:
            picture = file.pictures[0]
            assert (picture.sizes["C"], picture.sizes["Z"]) == expected and picture.unnamed, name
            assert np.array_equal(every_plane(file, picture).reshape(planes.shape), planes)


def test_slices_of_imagej_are_heights_only_with_a_distance(tmp_path):
    for name, more, unnamed in (("film", {}, True), ("stack", {"spacing": .3, "unit": "um"}, False)):
        tifffile.imwrite(tmp_path / f"{name}.tif", numbers(6, 16, 16), imagej=True, metadata={"axes": "ZYX", "hyperstack": False, **more})
        with open_images(tmp_path / f"{name}.tif") as file:
            assert file.pictures[0].sizes["Z"] == 6 and bool(file.pictures[0].unnamed) is unnamed, name


def test_a_colour_table_that_only_shows_the_values(tmp_path):
    values, ramp = numbers(16, 16, kind=np.uint8, top=255), np.zeros((3, 256), np.uint16)
    ramp[1] = np.arange(256) * 257  # green
    tifffile.imwrite(tmp_path / "shown.tif", values, colormap=ramp, photometric="palette")
    table = numbers(3, 256, top=65535)  # no order from dark to bright: the table is the picture
    tifffile.imwrite(tmp_path / "picture.tif", values, colormap=table, photometric="palette")
    with open_images(tmp_path / "shown.tif") as file:
        assert not file.pictures[0].colours and np.array_equal(file.plane(file.pictures[0]), values)
    with open_images(tmp_path / "picture.tif") as file:
        assert file.pictures[0].colours and np.array_equal(file.plane(file.pictures[0], c=1), (table[1] // 257)[values])


def test_more_colours_and_pixels_than_the_analysis_takes_today(tmp_path):
    many = numbers(9, 12, 14)
    tifffile.imwrite(tmp_path / "many.ome.tif", many, metadata={"axes": "CYX", "Channel": {"Name": [f"stain {i}" for i in range(9)]}}, photometric="minisblack")
    wide = numbers(1, 9000, kind=np.uint8, top=255)
    tifffile.imwrite(tmp_path / "wide.tif", wide)
    with open_images(tmp_path / "many.ome.tif") as file:
        assert sizes(file.pictures[0]) == (9, 1, 1, 12, 14) and file.pictures[0].channels[8].name == "stain 8"
        assert np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0], many)
    with open_images(tmp_path / "wide.tif") as file:
        assert np.array_equal(file.plane(file.pictures[0]), wide)


def test_screen_pictures(tmp_path):
    deep = numbers(10, 12, 3, top=65535)
    import imagecodecs
    (tmp_path / "deep.png").write_bytes(imagecodecs.png_encode(deep))
    grey = numbers(10, 12, top=65535)
    Image.fromarray(grey).save(tmp_path / "grey.png")
    clear = np.dstack([deep.astype(np.uint8), np.full((10, 12), 99, np.uint8)])
    Image.fromarray(clear, "RGBA").save(tmp_path / "clear.png")
    frames = [Image.fromarray(numbers(8, 8, kind=np.uint8, top=255), "L") for _ in range(4)]
    frames[0].save(tmp_path / "moving.gif", save_all=True, append_images=frames[1:])
    Image.fromarray(deep.astype(np.uint8)).save(tmp_path / "small.jpg", quality=95)
    with open_images(tmp_path / "deep.png") as file:  # 16 bits of each colour
        assert np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0], np.moveaxis(deep, -1, 0))
    with open_images(tmp_path / "grey.png") as file:
        assert sizes(file.pictures[0]) == (1, 1, 1, 10, 12) and np.array_equal(file.plane(file.pictures[0]), grey)
    with open_images(tmp_path / "clear.png") as file:
        assert sizes(file.pictures[0]) == (3, 1, 1, 10, 12) and np.array_equal(file.plane(file.pictures[0], c=2), clear[..., 2])
    with open_images(tmp_path / "moving.gif") as file:
        assert file.pictures[0].sizes["T"] == 4
    with open_images(tmp_path / "small.jpg") as file:
        assert file.pictures[0].colours and file.format == "JPEG"


def test_the_name_of_a_file_says_nothing(tmp_path):
    plane = numbers(8, 8)
    tifffile.imwrite(tmp_path / "saved again.oir", plane)
    Image.fromarray(plane).save(tmp_path / "exported.png")
    (tmp_path / "exported.png").rename(tmp_path / "renamed.tif")
    shutil.copyfile(FORMATS / "spleen.oib", tmp_path / "no ending")
    for name, format in (("saved again.oir", "TIFF"), ("renamed.tif", "PNG"), ("no ending", "OIB")):
        with open_images(tmp_path / name) as file:
            assert file.format == format


def test_a_file_that_ends_too_early_gives_what_it_holds(tmp_path):
    stack = numbers(6, 200, 200)
    tifffile.imwrite(tmp_path / "whole.tif", stack, compression="zlib", metadata={"axes": "ZYX"})
    with tifffile.TiffFile(tmp_path / "whole.tif") as whole:
        end = whole.pages[3].dataoffsets[0] + 10
    # As when a copy over the network stopped: the record speaks of six planes, and the fourth breaks off.
    (tmp_path / "part.tif").write_bytes((tmp_path / "whole.tif").read_bytes()[:end])
    with open_images(tmp_path / "part.tif") as file:
        picture = file.pictures[0]
        axis = next(axis for axis in "ZC" if picture.sizes[axis] > 1)
        for index in range(3):
            assert np.array_equal(file.plane(picture, **{axis.lower(): index}), stack[index])
        with pytest.raises((ValueError, IndexError, RuntimeError)):
            file.plane(picture, **{axis.lower(): 3})


def cut(path, target, share=0.6):
    content = path.read_bytes()
    target.write_bytes(content[:int(len(content) * share)])
    return target


def test_a_file_that_was_cut_off_never_gives_planes_of_zeros(general, tmp_path):
    """As after a copy that stopped. The libraries fill what is not there with zeros, and Bio-Formats does so in silence."""
    values = numbers(300, 300)
    tifffile.imwrite(tmp_path / "one.tif", values, metadata=None)
    tifffile.imwrite(tmp_path / "tiles.tif", values, metadata=None, tile=(64, 64), compression="zlib")
    Image.fromarray(values.astype(np.uint8)).save(tmp_path / "a.png")
    Image.fromarray(values.astype(np.uint8)).save(tmp_path / "a.jpg")
    for whole in (*(tmp_path / name for name in ("one.tif", "tiles.tif", "a.png", "a.jpg")), FORMATS / "septin.lsm"):
        with pytest.raises(NoPicture) as said, open_images(cut(whole, tmp_path / f"cut{whole.suffix}")):
            pass
        assert said.value.why == "cut_off", whole.name
    # The pages that are there are used, and the file says that there were more.
    stack = numbers(6, 100, 100)
    with tifffile.TiffWriter(tmp_path / "pages.tif") as out:
        for plane in stack:
            out.write(plane, contiguous=False, metadata=None)
    with open_images(cut(tmp_path / "pages.tif", tmp_path / "cut.tif")) as file:
        picture = file.pictures[0]
        assert file.cut and all(np.array_equal(file.plane(picture, c=index), stack[index]) for index in range(3))
        with pytest.raises(MissingPlane):
            file.plane(picture, c=3)
    with open_images(tmp_path / "pages.tif") as file:
        assert not file.cut
    with open_images(FORMATS / "retina.lif") as whole, open_images(cut(FORMATS / "retina.lif", tmp_path / "cut.lif")) as part:
        assert part.cut and not whole.cut and np.array_equal(part.plane(part.pictures[0]), whole.plane(whole.pictures[0]))
        with pytest.raises(Exception):  # noqa: B017
            part.plane(part.pictures[-1])


def test_files_of_a_set_say_what_is_missing(tmp_path):
    (tmp_path / "Image_01.vsi").write_bytes(b"II*\0")
    with pytest.raises(NoPicture) as alone, open_images(tmp_path / "Image_01.vsi"):
        pass
    assert alone.value.absent == ("_Image_01_",) and alone.value.why == "companions_missing"
    companion = ('<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:1">'
                 '<BinaryOnly MetadataFile="plate.companion.ome" UUID="urn:uuid:2"/></OME>')
    tifffile.imwrite(tmp_path / "one.ome.tif", numbers(8, 8), description=companion, metadata=None)
    with open_images(tmp_path / "one.ome.tif") as file:
        assert file.absent == ("plate.companion.ome",) and file.plane(file.pictures[0]).shape == (8, 8)


def test_a_missing_plane_is_not_made_up(tmp_path):
    tifffile.imwrite(tmp_path / "a.ome.tif", numbers(3, 8, 8), metadata={"axes": "ZYX"}, photometric="minisblack")
    with open_images(tmp_path / "a.ome.tif") as file:
        file.pictures[0].where.read({"Z": 0})
        with pytest.raises(IndexError):
            file.plane(file.pictures[0], z=3)
    assert issubclass(MissingPlane, ValueError)


# Without the general reader a file of an unknown format may still be one that it knows; that is said, too.
@pytest.mark.parametrize(("content", "why"), [
    (b"", "empty"), (b"OIB ", "reader_missing"), (b"a,b\n1,2\n", "reader_missing"), (bytes(500), "reader_missing"),
    (b"\x89PNG\r\n\x1a\n broken", "cut_off"), (b"II*\0" + bytes(200), "reader_missing"), (b"II*\0\x08\0\0\0", "cut_off")], ids=range(7))
def test_a_file_without_a_picture_says_why(tmp_path, content, why):
    (tmp_path / "x.tif").write_bytes(content)
    with pytest.raises(NoPicture) as said, open_images(tmp_path / "x.tif"):
        pass
    assert said.value.why == why, said.value.tried


@needs_fiji
def test_only_a_reader_that_knows_the_format_calls_a_file_damaged(general, tmp_path):
    for name, content, why in (("notes.docx", b"PK\x03\x04 text", "unknown"), ("x.bin", bytes(range(256)) * 20, "unknown"),
                               ("a.oib", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(900), "damaged"), ("x.fake", b"", "empty"),
                               ("x&sizeX=8&sizeY=8.fake", b"8", "unknown")):  # a name that makes a picture up
        (tmp_path / name).write_bytes(content)
        with pytest.raises(NoPicture) as said, open_images(tmp_path / name):
            pass
        assert said.value.why == why, (name, said.value.tried)


@needs_fiji
def test_the_general_reader_holds_one_file_at_a_time(general):
    """A plane that is asked for after another file was opened would be one of that file."""
    with open_images(FORMATS / "hippocampus.nd2") as first, open_images(FORMATS / "line-scan.czi"):
        first._kept = (None, {}, None)
        with pytest.raises(ValueError, match="gone_on"):
            first.plane(first.pictures[0], c=1)


@needs_fiji
def test_the_end_of_the_memory_is_not_said_of_the_file(general, monkeypatch):
    reading.close_general_reader()
    monkeypatch.setattr(reading, "ROOM", reading.Room(heap_mb=2048, seconds=0.001))
    with pytest.raises(reading.OutOfRoom) as said, open_images(FORMATS / "hippocampus.nd2"):
        pass
    assert said.value.why == "time"


@needs_fiji
def test_the_general_reader_goes_on_after_a_broken_file(general, tmp_path):
    (tmp_path / "broken.nd2").write_bytes((FORMATS / "hippocampus.nd2").read_bytes()[:3000])
    with pytest.raises(NoPicture), open_images(tmp_path / "broken.nd2"):
        pass
    with open_images(FORMATS / "hippocampus.nd2") as file:
        assert file.plane(file.pictures[0]).shape == (194, 194)


def test_what_is_kept_for_the_analysis_is_read_by_the_rest_of_the_product(tmp_path):
    with open_images(FORMATS / "spleen.oib") as file:
        picture = file.pictures[0]
        planes = [file.plane(picture, c=index) for index in range(2)]
        write_ome_tiff(tmp_path / "ome.tif", planes, picture, planes[0].dtype)
    assert np.array_equal(read_tiff(tmp_path / "ome.tif", channel_indices=[0, 1]), np.stack(planes))
    with open_images(tmp_path / "ome.tif") as file:
        again = file.pictures[0]
        assert [channel.dye for channel in again.channels] == ["DAPI", "Alexa Fluor 594"]
        assert (again.pixel_size_um, again.acquired, again.bits) == (picture.pixel_size_um, picture.acquired, picture.bits)
        assert again.channels[0].emission_nm == 461
