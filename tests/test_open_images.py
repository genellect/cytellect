"""Whatever a file is, its pictures come out with the values of the file. The planes made here hold numbers drawn at random:
they check the reading of a format, not of a biological image. The files of the makers are real ones (fixtures/public/formats)."""
import base64
import hashlib
import http.server
import json
import os
import shutil
import struct
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version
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
    "chchd10.czi": ((2, 1, 1, 512, 512), ["Alexa Fluor 555", "DAPI"], 0.131788),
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


def rewritten(path, target, *changes):
    """A CZI with another record: the text is appended to the file, and its header leads there."""
    content = bytearray(path.read_bytes())
    place = struct.unpack_from("<q", content, 32 + 60)[0]
    allocated, _, length = struct.unpack_from("<qqi", content, place + 16)
    head, text = bytes(content[place:place + 32 + 256]), bytes(content[place + 32 + 256:place + 32 + 256 + length]).decode()
    for old, new in changes:
        assert old in text, old
        text = text.replace(old, new)
    segment = bytearray(head) + text.encode()
    struct.pack_into("<qqi", segment, 16, len(segment) - 32, len(segment) - 32, len(text.encode()))
    struct.pack_into("<q", content, 32 + 60, len(content))
    target.write_bytes(content + segment)
    return target


def test_the_colours_of_a_czi_are_told_apart_by_their_place(tmp_path):
    source = FORMATS / "chchd10.czi"
    said = [("Ch3-T2", "Alexa Fluor 555", 561, 576.37), ("Ch1-T4", "DAPI", 405, 446.66)]

    def told(path):
        with open_images(path) as file:
            return [(one.name, one.dye, one.excitation_nm, one.emission_nm) for one in file.pictures[0].channels]
    assert told(source) == [tuple(one[:2]) + (pytest.approx(one[2]), pytest.approx(one[3], abs=.01)) for one in said]
    # Two detectors of one name, as after a colour was copied: each keeps its own dye.
    same = told(rewritten(source, tmp_path / "same.czi", ('"Ch1-T4"', '"Ch3-T2"')))
    assert [(name, dye, round(light)) for name, dye, light, _ in same] == [("Ch3-T2", "Alexa Fluor 555", 561), ("Ch3-T2", "DAPI", 405)]
    # A name that somebody typed for the display does not part a colour from its settings, and a numbered dye is none.
    typed = told(rewritten(source, tmp_path / "typed.czi", ("<Fluor>DAPI</Fluor>", ""), ("<DyeName>DAPI</DyeName>", "<DyeName>Dye2</DyeName>")))
    assert [(name, dye, round(light)) for name, dye, light, _ in typed] == [("Ch3-T2", "Alexa Fluor 555", 561), ("Ch1-T4", None, 405)]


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


@pytest.mark.parametrize(("name", "library"), [("chchd10.czi", "czifile"), ("retina.lif", "liffile"), ("spleen.oib", "oiffile"), ("septin.lsm", "tifffile")])
def test_a_file_names_what_read_it(name, library):
    with open_images(FORMATS / name) as file:
        assert file.version == f"{library} {version(library)}"


@needs_fiji
def test_the_general_reader_names_its_version(general):
    with open_images(FORMATS / "hippocampus.nd2") as file:
        jar = next(name for name in json.loads((Path(__file__).parents[1] / "engines/fiji/images.lock.json").read_text())["jars"] if "formats-api" in name)
        assert file.version == f"Bio-Formats {jar.removeprefix('jars/formats-api-').removesuffix('.jar')}"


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


def described(path, xml, planes):
    """A TIFF with an OME record of its own."""
    text = f'<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">{xml}</OME>'
    with tifffile.TiffWriter(path) as out:
        for index, plane in enumerate(planes):
            out.write(plane, contiguous=False, metadata=None, description=text.encode() if index == 0 else None)
    return path


def pixels(sizes, inside="", more=""):
    sizes = {**dict.fromkeys("CZT", 1), "X": 12, "Y": 10, **sizes}
    return (f'<Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYCZT" Type="uint16" {" ".join(f"Size{axis}=\"{length}\"" for axis, length in sizes.items())} {more}>'
            f'<Channel ID="Channel:0:0" SamplesPerPixel="1"/><TiffData/>{inside}</Pixels></Image>')


def test_where_the_focus_stood_for_a_file_of_one_plane(tmp_path):
    """One height of a stack that lies in a file for each: the import puts them in order."""
    plane = '<Plane TheC="0" TheZ="{}" TheT="0" PositionX="1" PositionY="2" PositionZ="{}" PositionZUnit="{}"/>'
    for text, planes, height in (((plane.format(0, 5.5, "µm")), 1, 5.5), (plane.format(0, 0.0055, "mm"), 1, 5.5), (plane.format(0, 1, "µm") + plane.format(1, 2, "µm"), 2, None), ("", 1, None)):
        with open_images(described(tmp_path / "a.ome.tif", pixels({"Z": planes}, text), numbers(planes, 10, 12))) as file:
            assert file.pictures[0].height_um == (pytest.approx(height) if height else None)
    text = "<MetaData><PlaneInfo>" + "".join(f'<prop id="{name}" type="float" value="{value}"/>' for name, value in (("z-position", 7.25), ("stage-position-x", 1), ("stage-position-y", 2))) + "</PlaneInfo></MetaData>"
    tifffile.imwrite(tmp_path / "b.tif", numbers(10, 12), description=text, software="MetaSeries", metadata=None)
    with open_images(tmp_path / "b.tif") as file:
        assert (file.pictures[0].height_um, file.pictures[0].place_um) == (7.25, (1, 2))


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


@pytest.mark.parametrize("extra", ["unassalpha", "assocalpha", "unspecified"])
def test_a_colour_picture_with_a_fourth_value(tmp_path, extra):
    values = numbers(12, 14, 4, kind=np.uint8, top=255)
    tifffile.imwrite(tmp_path / "a.tif", values, photometric="rgb", metadata=None, extrasamples=[extra])
    with open_images(tmp_path / "a.tif") as file:
        picture, kept = file.pictures[0], 4 if extra == "unspecified" else 3
        assert np.array_equal(every_plane(file, picture)[:, 0, 0], np.moveaxis(values[..., :kept], -1, 0)) and picture.colours is (kept == 3)
        assert [channel.name for channel in picture.channels] == ["Red", "Green", "Blue", "4"][:kept]


@pytest.mark.parametrize("kind", ["u1", "u2"])
@pytest.mark.parametrize("count", [2, 3, 4, 5, 6])
def test_colours_that_lie_together_in_a_pixel_are_all_kept(tmp_path, count, kind):
    """Stains that a program saved as the values of one pixel. Only what the file calls transparency is none of them."""
    values = numbers(12, 14, count, kind=np.dtype(kind).type, top=200)
    tifffile.imwrite(tmp_path / "stains.tif", values, photometric="minisblack", planarconfig="contig", metadata=None)
    with open_images(tmp_path / "stains.tif") as file:
        picture = file.pictures[0]
        assert picture.sizes["C"] == count and not picture.colours and picture.samples == 1
        assert np.array_equal(every_plane(file, picture)[:, 0, 0], np.moveaxis(values, -1, 0)) and "Red" not in [channel.name for channel in picture.channels]
    for extra, kept in (("unassalpha", count - 1), ("assocalpha", count - 1), ("unspecified", count)):
        tifffile.imwrite(tmp_path / "more.tif", values, photometric="minisblack", planarconfig="contig", metadata=None, extrasamples=["unspecified"] * (count - 2) + [extra])
        with open_images(tmp_path / "more.tif") as file:
            assert np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0], np.moveaxis(values[..., :kept], -1, 0)), extra


def test_a_picture_for_print_is_the_red_green_and_blue_that_it_shows(tmp_path):
    shown = numbers(12, 14, 3, kind=np.uint8, top=255)
    inks = Image.fromarray(shown).convert("CMYK")
    inks.save(tmp_path / "print.tif")
    deep = np.asarray(inks).astype(np.uint16) * 257
    tifffile.imwrite(tmp_path / "deep.tif", deep, photometric="separated", planarconfig="contig", metadata=None)
    with open_images(tmp_path / "print.tif") as file:
        assert file.pictures[0].colours and np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0], np.moveaxis(shown, -1, 0))
    with open_images(tmp_path / "deep.tif") as file:
        assert file.pictures[0].colours and np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0] // 257, np.moveaxis(shown, -1, 0))


def test_a_picture_that_shows_large_values_as_dark_says_so(tmp_path):
    values = numbers(12, 14)
    for name in ("miniswhite", "minisblack"):
        tifffile.imwrite(tmp_path / "a.tif", values, photometric=name, metadata=None)
        with open_images(tmp_path / "a.tif") as file:
            assert file.pictures[0].inverted is (name == "miniswhite") and np.array_equal(file.plane(file.pictures[0]), values)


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


def tables():
    """Colour tables as programs for microscopes have them: one colour, heat, ice, the rainbow, and steps of 16 colours."""
    ramp = np.arange(256)
    heat = np.stack([np.interp(ramp, (0, 64, 128, 255), one) for one in ((0, 160, 255, 255), (0, 0, 90, 255), (0, 200, 0, 255))])
    ice = np.stack([np.interp(ramp, (0, 60, 120, 200, 255), one) for one in ((0, 20, 90, 230, 140), (156, 200, 120, 40, 0), (140, 230, 255, 180, 60))])
    turn = ramp / 256 * 6
    rainbow = np.stack([np.clip(np.abs((turn - shift) % 6 - 3) - 1, 0, 1) * 255 for shift in (0, 2, 4)])
    return {"green": np.stack([ramp * 0, ramp, ramp * 0]), "turned round": np.stack([255 - ramp] * 3), "heat": heat, "ice": ice, "rainbow": rainbow}


@pytest.mark.parametrize("name", tables())
def test_a_colour_table_only_shows_the_values(tmp_path, name):
    table, values, film = tables()[name].astype(np.uint8), numbers(16, 16, kind=np.uint8, top=255), numbers(4, 16, 16, kind=np.uint8, top=255)
    tifffile.imwrite(tmp_path / "a.tif", values, colormap=table.astype(np.uint16) * 257, photometric="palette")
    picture = Image.fromarray(values, "P")
    picture.putpalette(table.T.tobytes())
    films = [Image.fromarray(plane, "P") for plane in film]
    for one in films:
        one.putpalette(table.T.tobytes())
    picture.save(tmp_path / "a.png")
    films[0].save(tmp_path / "a.gif", save_all=True, append_images=films[1:], optimize=False)
    for ending in ("tif", "png"):
        with open_images(tmp_path / f"a.{ending}") as file:
            assert not file.pictures[0].colours and np.array_equal(file.plane(file.pictures[0]), values), ending
    with open_images(tmp_path / "a.gif") as file:
        assert np.array_equal(every_plane(file, file.pictures[0])[0, 0], film)


def test_a_colour_table_that_holds_the_picture(tmp_path):
    values = numbers(16, 16, kind=np.uint8, top=255)
    table = numbers(3, 256, top=65535)  # no order from one colour to the next: the table is the picture
    tifffile.imwrite(tmp_path / "picture.tif", values, colormap=table, photometric="palette")
    with open_images(tmp_path / "picture.tif") as file:
        assert file.pictures[0].colours and np.array_equal(file.plane(file.pictures[0], c=1), (table[1] // 257)[values])
    # But a program that measures says that its numbers are the image: those of areas, for example, with a colour for each.
    tifffile.imwrite(tmp_path / "areas.tif", values, colormap=table, photometric="palette", description="ImageJ=1.54p\nloop=false\n", metadata=None)
    with open_images(tmp_path / "areas.tif") as file:
        assert not file.pictures[0].colours and np.array_equal(file.plane(file.pictures[0]), values)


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


def nrrd(path, planes, more=""):
    """A format that only the general reader knows: a text, and behind it the numbers, or the name of the file that has them."""
    kind = {"u1": "uint8", "u2": "uint16"}[planes.dtype.str[1:]]
    head = f"NRRD0004\ntype: {kind}\ndimension: 3\nsizes: {planes.shape[2]} {planes.shape[1]} {planes.shape[0]}\nendian: little\nencoding: raw\n{more}\n"
    path.write_bytes(head.encode() + (b"" if more else planes.tobytes()))
    return path


@needs_fiji
def test_every_open_file_of_the_general_reader_gives_its_own_planes(general, tmp_path):
    """More files than it keeps open, planes asked for in any order, and a reader that ends in between."""
    values = {nrrd(tmp_path / f"{number}.nrrd", one): one for number, one in enumerate(numbers(7, 3, 10, 40))}
    opened = {path: open_images(path) for path in values}
    try:
        files = {path: one.__enter__() for path, one in opened.items()}
        for turn in range(3):
            for path, file in files.items():
                picture = file.pictures[0]
                assert isinstance(file, reading._General) and np.array_equal(every_plane(file, picture).reshape(3, 10, 40), values[path]), (turn, path)
            if turn == 1:
                reading.close_general_reader()
        assert len(reading._general.held) <= reading._General.HELD
    finally:
        for one in opened.values():
            one.__exit__(None, None, None)
    assert reading._general.held == []  # nothing keeps a file that is closed: on Windows nobody could delete it


@needs_fiji
def test_threads_get_the_planes_of_their_own_files(general, tmp_path):
    values = {nrrd(tmp_path / f"{number}.nrrd", one): one for number, one in enumerate(numbers(4, 6, 20, 20))}
    tifffile.imwrite(tmp_path / "shared.tif", stack := numbers(40, 64, 64), compression="zlib", metadata={"axes": "ZYX"})

    def read(path):
        for _ in range(5):
            with open_images(path) as file:
                assert np.array_equal(every_plane(file, file.pictures[0]).reshape(values[path].shape), values[path])
        return True

    with ThreadPoolExecutor(4) as pool:
        assert all(pool.map(read, values))
        with open_images(tmp_path / "shared.tif") as file:  # one file, asked by several threads
            picture = file.pictures[0]
            order = RNG.integers(0, 40, 400).tolist()
            assert all(pool.map(lambda z: np.array_equal(file.plane(picture, z=z), stack[z]), order))


def ome(files, own, shape=(20, 30), colours=("DAPI", "GFP", "Cy5"), quote='"', more="", size='PhysicalSizeX="0.2" PhysicalSizeY="0.2"'):
    """An OME record in which each colour lies in a file of its own: ``files`` by the names that the record gives them."""
    data = "".join(f'<TiffData IFD="0" FirstC="{index}" FirstZ="0" FirstT="0" PlaneCount="1"><UUID FileName={quote}{name}{quote}>urn:uuid:{index}</UUID></TiffData>'
                   for index, name in enumerate(files))
    channels = "".join(f'<Channel ID="Channel:0:{index}" SamplesPerPixel="1" Name="{name}" Fluor="{name}"/>' for index, name in enumerate(colours[:len(files)]))
    return (f'<?xml version="1.0" encoding="UTF-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:{own}">{more}'
            f'<Image ID="Image:0" Name="field"><Pixels ID="Pixels:0" DimensionOrder="XYCZT" Type="uint16" SizeX="{shape[1]}" SizeY="{shape[0]}" '
            f'SizeC="{len(files)}" SizeZ="1" SizeT="1" {size}>{channels}{data}</Pixels></Image></OME>').encode()


def colour_files(folder, names, called=None, **more):
    """A set of OME files, one for each colour, with 100, 200 and 300 for their values."""
    folder.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(names):
        tifffile.imwrite(folder / name, np.full((20, 30), 100 * (index + 1), np.uint16), description=ome(called or names, index, **more), metadata=None)
    return [folder / name for name in names]


def seen(file, picture):
    """The first value of each colour, by its name. None where the plane is missing."""
    found = {}
    for index, channel in enumerate(picture.channels):
        try:
            found[channel.name] = int(file.plane(picture, c=index)[0, 0])
        except MissingPlane:
            found[channel.name] = None
    return found


@pytest.mark.parametrize("called", ["{}", "raw/{}", "C:\\data\\raw\\{}", "/home/lab/raw/{}"])
def test_a_set_with_a_file_for_each_colour(tmp_path, called):
    """Whichever of them is opened, and also when the set was moved from the folder that its record speaks of."""
    names = ["f_C0.ome.tif", "f_C1.ome.tif", "f_C2.ome.tif"]
    for path in colour_files(tmp_path, names, [called.format(name) for name in names]):
        with open_images(path) as file:
            assert len(file.pictures) == 1 and seen(file, file.pictures[0]) == {"DAPI": 100, "GFP": 200, "Cy5": 300}
            assert sorted(Path(name).name for name in file.files) == [name for name in names if name != path.name] and not file.absent
            assert file.pictures[0].pixel_size_um == (.2, .2) and len(file.pictures[0].files) == 3
    alone = tmp_path / "alone" / names[1]
    alone.parent.mkdir()
    shutil.copy(tmp_path / names[1], alone)
    with open_images(alone) as file:
        assert seen(file, file.pictures[0]) == {"DAPI": None, "GFP": 200, "Cy5": None}
        assert file.absent == (called.format(names[0]), called.format(names[2])) and not file.files


def test_one_position_of_a_set_keeps_its_names_and_its_size(tmp_path):
    """As from Micro-Manager: each file has the record of all positions, and only one of them was brought."""
    names = ["s_MMStack_Pos0.ome.tif", "s_MMStack_Pos1.ome.tif"]
    images = "".join(
        f'<Image ID="Image:{image}" Name="Pos{image}"><Pixels ID="Pixels:{image}" DimensionOrder="XYCZT" Type="uint16" SizeX="30" SizeY="20" SizeC="2" SizeZ="1" SizeT="1" '
        f'PhysicalSizeX="0.2" PhysicalSizeY="0.2">' + "".join(f'<Channel ID="Channel:{image}:{index}" SamplesPerPixel="1" Name="{colour}{image}"/>' for index, colour in enumerate("AB"))
        + "".join(f'<TiffData IFD="{index}" FirstC="{index}" FirstZ="0" FirstT="0" PlaneCount="1"><UUID FileName="{name}">urn:uuid:{image}</UUID></TiffData>' for index in range(2))
        + "</Pixels></Image>" for image, name in enumerate(names))
    for image, name in enumerate(names):
        record = f'<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:{image}">{images}</OME>'
        with tifffile.TiffWriter(tmp_path / name) as out:
            for index in range(2):
                out.write(np.full((20, 30), 10 * image + index, np.uint16), contiguous=False, metadata=None, description=record if index == 0 else None)
    with open_images(tmp_path / names[1]) as file:
        assert [(one.name, seen(file, one)) for one in file.pictures] == [("Pos0", {"A0": 0, "B0": 1}), ("Pos1", {"A1": 10, "B1": 11})]
    (tmp_path / names[0]).unlink()
    with open_images(tmp_path / names[1]) as file:
        picture, = file.pictures
        assert picture.name == "Pos1" and seen(file, picture) == {"A1": 10, "B1": 11} and picture.pixel_size_um == (.2, .2)
        assert file.absent == (names[0],)


SECRET = 31337


@pytest.fixture
def elsewhere(tmp_path):
    """Two folders: ``mine``, with the files that somebody chose, and one of somebody else."""
    (tmp_path / "mine").mkdir()
    (tmp_path / "other").mkdir()
    tifffile.imwrite(tmp_path / "other/secret.tif", np.full((20, 30), SECRET, np.uint16), metadata=None)
    np.full((3, 20, 30), SECRET, np.uint16).tofile(tmp_path / "other/secret.raw")
    return tmp_path


def values_of(file):
    """Every value that comes out of a file."""
    found = set[int]()
    for picture in file.pictures:
        for c, z, t in np.ndindex(*(picture.sizes[axis] for axis in "CZT")):
            try:
                found |= set(np.unique(file.plane(picture, c=c, z=z, t=t)).tolist())
            except MissingPlane:
                pass
    return found


@pytest.mark.parametrize("name", ["../other/secret.tif", "..&#47;other&#47;secret.tif", "{}/other/secret.tif", "linked.tif", "inner/linked.tif", "//host/share/secret.tif"])
@pytest.mark.parametrize("quote", ["'", '"'])
def test_names_in_an_ome_record_lead_to_no_other_folder(elsewhere, name, quote):
    mine, name = elsewhere / "mine", name.format(elsewhere)
    (mine / "inner").mkdir()
    for link in ("linked.tif", "inner/linked.tif"):
        (mine / link).symlink_to(elsewhere / "other/secret.tif")
    # Also behind the first megabytes, where Bio-Formats and Fiji write the record.
    for size in ((20, 30), (1600, 1600)):
        path = mine / f"own-{size[0]}.ome.tif"
        tifffile.imwrite(path, np.ones(size, np.uint16), description="x", metadata=None)
        record, content = ome([path.name, name], 0, size, quote=quote) + b"\0", bytearray(path.read_bytes())
        with tifffile.TiffFile(path) as tif:
            entry = tif.pages.first.tags["ImageDescription"].offset
        content[entry:entry + 12] = struct.pack("<HHII", 270, 2, len(record), len(content))
        path.write_bytes(content + record)
        with open_images(path) as file:
            assert values_of(file) == {1} and seen(file, file.pictures[0]) == {"DAPI": 1, "GFP": None}
            assert file.absent == (name.replace("&#47;", "/"),) and not file.files
    # Within a folder that holds both, the same name is one of the set.
    if name == "../other/secret.tif":
        with open_images(mine / "own-20.ome.tif", elsewhere) as file:
            assert seen(file, file.pictures[0]) == {"DAPI": 1, "GFP": SECRET} and not file.absent


# Four small HDF5 files as BigDataViewer writes them (h5py, compressed): the planes hold 7, 8, 9 and 10, or lie in another file.
HDF5 = {
    "right": ('c-rgqaB<`1lHy_j0S*oZ76t(ZWbhvf7}U}DP>=wn8KHCslwQFE6K4d=NkGK~q2{Bj3kh;{1*!gz24MDZutR7ChEXsQfrqPO0Emu&@-?9J2_{r^#RdjoIzHaTF~l)GBr?D?I6j_%p~L_L5b4x_NP8I>'
        'SRr~CVSI?qj7*Fu>7E%aA27pd39y);f;|HVSj2(Bgqy+SKU4uLP!uH3!~`*r1DaEq84Xw<DkRWcR51u*<AXgqjVqrQKz%WRjktUsz=7S@qhMs`^9^jM>WWf}^K(i|GV}9_A^E;EDJ8Qkvlu2oYCaG4'
        '^LJqc=2lqkw}lHeKi`4!|L{QTBba+xP}QNQcUXN@!i%bI4wS!#e|W_oBpjLG;iJHeUp*|J&)^(Q`_!#>1i)efz=&W$N{P7Zn-$O$&V%NXhCvY?azHG?0Pzd1x&}RuLh2d@oOR787_DoN>l#>@CBuuJ'
        '7olwvs^x9$=@-3DAk<d+B82MhQ82R8FRblyhaY>N2$qgLXq0|qpbn@JA};;@5gSdvqv;nj{mv0WRcC-!4pW+bA#GGfc)BwYKs6sd9ghOi%7GLS2){*)xN;ywa<m*6Ee9~mfhA(7>XK7)a*AnK4%mpG'
        'mILVNcog6&2iVa1sumEM86p535@8TQ>dWC1NA9~aA*Bd--<28CcjX55X+aD|xV;?U5-BA$Ehn)g6>dHUwC~Hz#4<+;VYLX<N~95F2P%$%Akvk~=wK#U090=<VyQP&h}3^a4V8~8y)lgj^(YtxqhJ(_'
        'f>AIEM!_f;1w$TG#JxS_&db2S!?NI?)gSJ4ecl`;rVcHP92*%F`4o;YudDIj2mnM1=Su'),
    "link": ('c-rgqaB<`1lHy_j0S*oZ76t(ZWbhvf)<~f8Ve$!3nh{EOK<O1sFmXn(98^1lAk=(xbs<5nt{~O_(E!XI4t5Bwz%U9%BJgl^3;@v)P`(C~KEZ^luGqi;OvlH&IEFaJheQUr2FJ%UFq9a803w|l5NR(X'
        '11m%iBa9ERnURSRCEYWl<pX9oEddr2RIq2@0E;*<m~b<g{D&%F1&V^?nV293azJwmGot|uM1=&Jiz)^|Y<#dsr*Y-;0;n%0uo0Kf130kzdK8T8e7=DVRb5ePaehu|NoIatF(luYCZ%MSWfsE(NX_TL'
        'e*P|uz}yO}{kCwS=I1+5{vRG_eFSqa3#vNw^bV`9N_bJ#&4Kdw@DH!}gM=d!JbV<G@vDdB^BJ6@X`j0FjsRFp02mQ0NGTC_eX|0Z!g<hK(l98(Lk@^V7$APZRo9^BQAl0GfU~X{1*3Hha$N%}vt)SD'
        '^CGluLbbe&J^iBB35428UxZNIJqkv4`h~S!?(k#p6T#B42aVEi4AcQNLd2!tKVqZlcQpNCrr$Y2sOk*R%3(^=FQkpi2v2t=0;uMrr{ht8s~liKDF+0gG3Wvn$Y2<4hm8XA+hI$@Xxk1$F9&QyQ0+;9'
        '@>|44;|L#Mf|mf;b2t~Y&j|x;&=Q@I!+|w9H7BQ7m4QJ|Pd~pTBeh7sIJHDC!<0cEGGMC@Y`f?i=z~=;004uE+r<'),
    "inside": ('c-rgqaB<`1lHy_j0S*oZ76t(ZWbhvf)<~f8Ve$!3nh{EOK<O1sFmXn(98^1lAk=(xbs<5nt{~O_(E!XI4t5Bwz%U9%BJgl^3;@v)P`(C~KEZ^luGqi;OvlH&IEFaJheQUr2FJ%UFq9a803w|l5NR(X'
        '11m%iBa9ERnURSRCEYWl<pX9oEddr2RIq2@0E;*<m~b<g{D&%F1&V^?nV293azJwmGot|uM1=&Jiz)^|Y<#dsr*Y-;0;n%0uo0Kf130kzdK8T8e7=DVRb5ePaehu|NoIatF(luYCZ%MSWfsE(NX_TL'
        'e*P|uz}yO}{kCwS=I1+5{vRG_eFSqa3#vNw^bV`9N_bJ#&4Kdw@DH!}gM=d!JbV<G@vDdB^BJ6@X`j0FjsRFp02mQ0NGTC_eX|0Z!g<hK(l98(Lk@^V7$APZRo9^BQAl0GfU~X{1*3Hha$N%}vt)SD'
        '^CGluLbbe&J^iBB35428UxZNIJqkv4`h~S!?(k#p6T#B42aVEi4AcQNLd2!tKVqZlcQpNCrr$Y2sOk*R%3(^=FQkpi2v2t=0;uMrr{ht8s~liKDF+0gG3Wvn$Y2<4hm8XA+hI$@Xxk1$F9&QyQ0+;9'
        '@>|44;|L#Mf|mf;b2t~Y&j|x;&=Q@I!+|w9H7BPS*tsjpOwTCM%P?iohm6$f0~;;+2Kr!Wm_7h_ciFT'),
    "external": ('c-rgqaB<`1lHy_j0S*oZ76t(ZWbhvf?nt5XVe$!3nh{EOK<O1sFmXn(oCH){5NbZUx{x4OSCH!eXaHsp2RnpTU>F4>5qP*d27u@YC|?6gpI|~&S8QMarsLyX977!ALm~rQgX7~F7)lI40Fh1&h_siH'
        'ffb^M5ypqu%*e!ulJ1$&@&PlPmH>+hD%dk{fJGb_Ot=|L{zDb80!2acOiU01IiNX(nbCj+qCx`AMHPb}Ha^&+)41|^0n`^0*oe#L0UX$UJqkv4KHtEGs;(%tI6tSfBr`v+7?STxlTtFvGK*mXq~`Nr'
        'KYtfSU~Yxgep|Ru^Ya}j{|^teK7zTI1yvn-dWY3lCA_HW=0N#-_=i{gLBf#<9zF`p_|?Pm`3%m{v`^i7M*u7)0E`G0q?CxezF7fH;XG(AX&4mYAqT`F3=qHIs%y~mD5S1oz**Ofg3-DLxvqhgSu(un'
        'c@f$+p<3R?o_^8m1VU}4FG8s99t9&i{leNVclfdQiD2p2gGT8$2I_zsA>z{SAF<K&JDPqm)9)N1RCNYu<uIk`7t%&$gr_?b0aWwR)A1-EtsF=Zf$&?zh${!CNRE~RqvZf*Ij}?wRb6swPEIim%K;k^'
        ')N%kl9ghNB<p3L6U)2IaGeZQRLm~_!NPRhc;>dkhCZrUB-gjjO_K6vx)`H?O1V=dnD{l~eU6{xLv=ZKds_9t)t==k;L{+D!r=MSvky@l*oSIyeTB28!SdKMax{MBnk_7-2hu<C'),
}


@needs_fiji
def test_the_general_reader_follows_no_name_in_hdf5(general, elsewhere):
    """It is read by a library in C, and such a file may take parts of its tree or its numbers from other files."""
    for folder, name in (("mine", "right"), ("mine", "link"), ("mine", "inside"), ("mine", "external"), ("other", "right")):
        (elsewhere / folder / f"{'set' if folder == 'other' else name}.h5").write_bytes(zlib.decompress(base64.b85decode(HDF5[name])))
        (elsewhere / folder / f"{name}.xml").write_text(f"""<?xml version="1.0"?><SpimData version="0.2"><SequenceDescription><ImageLoader format="bdv.hdf5">
            <hdf5 type="relative">{name}.h5</hdf5></ImageLoader><ViewSetups><ViewSetup><id>0</id><size>30 20 4</size><voxelSize><unit>um</unit>
            <size>0.2 0.2 1.0</size></voxelSize><attributes><channel>0</channel></attributes></ViewSetup></ViewSetups><Timepoints type="range">
            <first>0</first><last>0</last></Timepoints></SequenceDescription></SpimData>""")
    for name in ("right", "inside"):
        with open_images(elsewhere / f"mine/{name}.xml") as file:
            assert [int(file.plane(file.pictures[0], z=z)[0, 0]) for z in range(4)] == [7, 8, 9, 10], name
    for name in ("link", "external"):
        with pytest.raises(NoPicture), open_images(elsewhere / f"mine/{name}.xml"):
            pass
    with open_images(elsewhere / "mine/link.xml", elsewhere) as file:
        assert int(file.plane(file.pictures[0])[0, 0]) == 7


@needs_fiji
def test_the_general_reader_follows_no_name_to_another_folder(general, elsewhere):
    mine, own = elsewhere / "mine", numbers(3, 20, 30)
    (mine / "linked.raw").symlink_to(elsewhere / "other/secret.raw")
    own.tofile(mine / "own.raw")
    asked = []

    class Web(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)

    server = http.server.HTTPServer(("127.0.0.1", 0), Web)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_address[1]}/secret.raw"
    with open_images(nrrd(mine / "right.nrrd", own, "data file: own.raw\n")) as file:
        assert np.array_equal(every_plane(file, file.pictures[0]).reshape(own.shape), own) and [Path(name).name for name in file.files] == ["own.raw"]
    for number, name in enumerate(("../other/secret.raw", str(elsewhere / "other/secret.raw"), "linked.raw", address)):
        with pytest.raises(NoPicture), open_images(nrrd(mine / f"{number}.nrrd", own, f"data file: {name}\n")):
            pass
    for number, name in enumerate(("../other/secret.tif", str(elsewhere / "other/secret.tif"), address)):
        (mine / f"{number}.pattern").write_text(name)
        with pytest.raises(NoPicture), open_images(mine / f"{number}.pattern"):
            pass
    server.shutdown()
    assert asked == []
    # A TIFF that the general reader is asked about, because it does not say what its four pages are.
    record = ome(["four.ome.tif", "../other/secret.tif"], 0).replace(b'SizeZ="1"', b'SizeZ="2"')
    with tifffile.TiffWriter(mine / "four.ome.tif") as out:
        for index in range(4):
            out.write(np.full((20, 30), index, np.uint16), contiguous=False, metadata=None, description=record if index == 0 else None)
    with open_images(mine / "four.ome.tif") as file:
        assert SECRET not in values_of(file) and 0 in values_of(file)


def micromanager(path, stack, position, positions, record=b"", listed=False):
    """A stack as Micro-Manager writes it: a summary behind the header, pages of one length, and the list of them at the end,
    or in a file beside it (``listed``). ``stack``: colours, heights, times, rows and columns. Gives the places of the pixels."""
    summary = json.dumps({"MicroManagerVersion": "2.0.1", "Channels": stack.shape[0], "Slices": stack.shape[1], "Frames": stack.shape[2], "Positions": positions,
                          "ChNames": ["DAPI", "Cy5"], "PixelSize_um": .325, "z-step_um": .5, "Interval_ms": 2000, "TimeFirst": False, "SlicesFirst": True,
                          "Prefix": path.name.split("_MMStack")[0], "Width": stack.shape[4], "Height": stack.shape[3]}).encode()
    content, index, starts = bytearray(24 if listed else 40) + summary + bytes(-len(summary) % 2), [], []
    content[:8] = struct.pack("<HHI", 0x4949, 42, len(content))
    order = [(c, z, t) for t in range(stack.shape[2]) for z in range(stack.shape[1]) for c in range(stack.shape[0])]
    for number, (c, z, t) in enumerate(order):
        start, pixels, more = len(content), stack[c, z, t].astype("<u2").tobytes(), record if number == 0 else b""
        index.append((c, z, t, position, start))
        behind = start + 162 + (12 + len(more) if more else 0)  # the pixels follow the page at once
        starts.append(behind)
        note = json.dumps({"ChannelIndex": c}).encode()
        tags = [(256, 3, 1, stack.shape[4]), (257, 3, 1, stack.shape[3]), (258, 3, 1, 16), (259, 3, 1, 1), (262, 3, 1, 1),
                *([(270, 2, len(more), start + 174)] if more else []), (273, 4, 1, behind), (277, 3, 1, 1), (278, 3, 1, stack.shape[3]), (279, 4, 1, len(pixels)),
                (282, 5, 1, behind + len(pixels)), (283, 5, 1, behind + len(pixels) + 8), (296, 3, 1, 1), (51123, 2, len(note), behind + len(pixels) + 16)]
        end = behind + len(pixels) + 16 + len(note)
        content += struct.pack("<H", len(tags)) + b"".join(struct.pack("<HHII", *tag) for tag in tags)
        content += struct.pack("<I", end + end % 2 if number + 1 < len(order) else 0) + more + pixels + struct.pack("<4I", 1, 1, 1, 1) + note
        content += bytes(len(content) % 2)
    if listed:
        content[8:24] = struct.pack("<4I", 483729, 2, 2355492, len(summary))
    else:
        content[8:40] = struct.pack("<8I", 54773648, len(content), 0, 0, 0, 0, 2355492, len(summary))
        content += struct.pack("<2I", 3453623, len(index)) + b"".join(struct.pack("<5I", *one) for one in index)
    path.write_bytes(content)
    return starts


def test_the_stacks_of_micromanager(elsewhere):
    """Each position in a file of its own, as it writes them by default, with a record of OME or without one."""
    mine, stacks = elsewhere / "mine", numbers(2, 2, 3, 4, 20, 30)
    for position, stack in enumerate(stacks):
        micromanager(mine / f"run_MMStack_Pos{position}.ome.tif", stack, position, 2)
    with open_images(mine / "run_MMStack_Pos1.ome.tif") as file:
        assert [sizes(picture) for picture in file.pictures] == [(2, 3, 4, 20, 30)] * 2 and [Path(name).name for name in file.files] == ["run_MMStack_Pos0.ome.tif"]
        for picture, stack in zip(file.pictures, stacks, strict=True):
            assert np.array_equal(every_plane(file, picture), stack) and [channel.name for channel in picture.channels] == ["DAPI", "Cy5"]
            assert (picture.pixel_size_um, picture.z_step_um, picture.time_step_s, picture.unnamed) == ((.325, .325), .5, 2, "")
    (mine / "run_MMStack_Pos0.ome.tif").unlink()
    with open_images(mine / "run_MMStack_Pos1.ome.tif") as file:
        assert np.array_equal(every_plane(file, file.pictures[0]), stacks[1]) and len(file.pictures) == 1 and not file.files
    # The record of OME in the first page has the name of each position.
    images = "".join(f'<Image ID="Image:{image}" Name="well {image}"><Pixels ID="Pixels:{image}" DimensionOrder="XYCZT" Type="uint16" SizeX="30" SizeY="20" SizeC="2" SizeZ="3" '
                     f'SizeT="4" PhysicalSizeX="0.325" PhysicalSizeY="0.325"><Channel ID="Channel:{image}:0" Name="Hoechst"/><Channel ID="Channel:{image}:1" Name="Cy5"/>'
                     f'<TiffData IFD="0" PlaneCount="24"><UUID FileName="run_MMStack_Pos{image}.ome.tif">urn:uuid:{image}</UUID></TiffData></Pixels></Image>' for image in range(2))
    for position, stack in enumerate(stacks):
        record = f'<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:{position}">{images}</OME>'.encode()
        micromanager(mine / f"run_MMStack_Pos{position}.ome.tif", stack, position, 2, record + bytes(1 + len(record) % 2))
    with open_images(mine / "run_MMStack_Pos0.ome.tif") as file:
        assert [(picture.name, picture.channels[0].name, picture.series) for picture in file.pictures] == [("well 0", "Hoechst", 0), ("well 1", "Hoechst", 1)]
        assert all(np.array_equal(every_plane(file, picture), stack) for picture, stack in zip(file.pictures, stacks, strict=True))
    (mine / "run_MMStack_Pos0.ome.tif").unlink()
    with open_images(mine / "run_MMStack_Pos1.ome.tif") as file:
        picture, = file.pictures
        assert picture.name == "well 1" and np.array_equal(every_plane(file, picture), stacks[1]) and file.absent == ("run_MMStack_Pos0.ome.tif",)
    # A stack beside it that is only a link to one of somebody else.
    micromanager(elsewhere / "other/run_MMStack_Pos0.ome.tif", np.full(stacks[0].shape, SECRET), 0, 2)
    (mine / "run_MMStack_Pos0.ome.tif").symlink_to(elsewhere / "other/run_MMStack_Pos0.ome.tif")
    with open_images(mine / "run_MMStack_Pos1.ome.tif") as file:
        assert SECRET not in values_of(file) and set(np.unique(stacks[1])) <= values_of(file) and file.absent == ("run_MMStack_Pos0.ome.tif",)


def test_the_list_of_an_ndtiff_leads_to_no_other_folder(elsewhere):
    """The other way in which Micro-Manager writes: the names of the files stand in a list beside them."""
    mine, stack = elsewhere / "mine", numbers(2, 3, 4, 20, 30)
    starts = micromanager(mine / "NDTiffStack.tif", stack, 0, 1, listed=True)
    micromanager(elsewhere / "other/NDTiffStack.tif", np.full(stack.shape, SECRET), 0, 1, listed=True)

    def entry(place, name, start):
        axes = json.dumps(dict(zip(("channel", "z", "time"), map(int, place), strict=True))).encode()
        return struct.pack("<I", len(axes)) + axes + struct.pack("<I", len(name)) + name.encode() + struct.pack("<IiiiiIii", start, 30, 20, 1, 0, 0, 0, 0)

    order = [(c, z, t) for t in range(4) for z in range(3) for c in range(2)]
    (mine / "NDTiff.index").write_bytes(b"".join(entry(place, "NDTiffStack.tif", start) for place, start in zip(order, starts, strict=True)))
    with open_images(mine / "NDTiffStack.tif") as file:
        picture, = file.pictures
        assert np.array_equal(every_plane(file, picture), stack) and picture.pixel_size_um == (.325, .325) and picture.channels[1].name == "Cy5"
    (mine / "NDTiff.index").write_bytes(b"".join(entry(place, "../other/NDTiffStack.tif", start) for place, start in zip(order, starts, strict=True)))
    with open_images(mine / "NDTiffStack.tif") as file:
        assert values_of(file) == set(np.unique(stack).tolist()) and file.absent == ("../other/NDTiffStack.tif",)


def test_a_folder_of_olympus_follows_no_link(elsewhere):
    mine = elsewhere / "mine"
    shutil.copy(FORMATS / "spleen.oib", mine / "a.oif")
    (mine / "a.oif.files").mkdir()
    (mine / "a.oif.files/s_C001.tif").symlink_to(elsewhere / "other/secret.tif")
    with pytest.raises(NoPicture), open_images(mine / "a.oif"):
        pass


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
