"""The five rules of the readers (the head of open_images.py), each over many files that are made for it: what is said to be missing
is, a name means one file, an axis keeps its meaning, a value stays what it is, and no number makes anybody count without end. The
planes hold numbers drawn at random or steps: they check the reading, not a biological image."""
import io
import random
import shutil
import struct
import zlib
from pathlib import Path

import imagecodecs
import numpy as np
import pytest
import tifffile
from cytellect_analysis import open_images as reading
from cytellect_analysis.open_images import CutOff, MissingPlane, NoPicture, open_images
from PIL import Image
from test_open_images import (  # noqa: F401 (the fixtures work by their names)
    FORMATS,
    described,
    every_plane,
    fluoview,
    general,
    micromanager,
    needs_fiji,
    nikon,
    numbers,
    pixels,
    rewritten,
    sizes,
    without_the_general_reader,
)
from test_open_tiff import page, tiff

IMAGEJ = "ImageJ=1.54p\nimages={0}\nchannels={1}\nslices={2}\nhyperstack=true\nspacing=0.5\nunit=um\n"


def smooth(*shape, kind=np.uint16):
    """A picture whose neighbours are alike, as those of anything real are: what is packed gets shorter."""
    return (np.add.outer(3 * np.arange(shape[0]), 7 * np.arange(shape[1])) % 251).astype(kind)


def refused(path):
    with pytest.raises(NoPicture) as said, open_images(path):
        pass
    return said.value.why


# --- 1. What is missing, and what only looks so ---

def strips(values, rows=25, pack=bytes, **changed):
    """A TIFF of one page in strips, whose list of tags says what ``changed`` has instead of what is right."""
    parts = [pack(values[top:top + rows].tobytes()) for top in range(0, len(values), rows)]
    lengths, count = changed.pop("lengths", None) or [len(part) for part in parts], len(parts)
    tags = {256: (4, 1, values.shape[1]), 257: (4, 1, values.shape[0]), 258: (3, 1, 16), 259: (3, 1, changed.pop("way", 1)), 262: (3, 1, 1), 277: (3, 1, 1), 278: (4, 1, rows)}
    at = 8 + 2 + 12 * (len(tags) + 2) + 4
    begin = at + 8 * count
    places = [begin + sum(map(len, parts[:index])) for index in range(count)]
    tags |= {273: (4, count, at if count > 1 else places[0]), 279: (4, count, at + 4 * count if count > 1 else lengths[0])}
    head = b"II*\0" + struct.pack("<IH", 8, len(tags)) + b"".join(struct.pack("<HHII", code, *tag) for code, tag in sorted(tags.items())) + bytes(4)
    return head + struct.pack(f"<{count}I", *places) + struct.pack(f"<{count}I", *lengths) + b"".join(parts)


@pytest.mark.parametrize(("name", "form"), {
    "one strip, said to be longer than the file": {"rows": 90, "lengths": [90 * 80 * 2 + 160]}, "one strip of 4 GB": {"rows": 90, "lengths": [0xFFFFFFFF]},
    "one strip without a length": {"rows": 90, "lengths": [0]}, "the last strip said to be full": {"lengths": [25 * 160] * 4}, "strips without a length": {"lengths": [0] * 4},
    "strips said to be shorter": {"lengths": [100] * 4},
    "LZW with the length before packing": {"pack": imagecodecs.lzw_encode, "way": 5, "lengths": [25 * 160] * 4}, "LZW without a length": {"pack": imagecodecs.lzw_encode, "way": 5, "lengths": [0] * 4},
    "zlib with two bytes more": {"pack": zlib.compress, "way": 8, "more": 2}, "PackBits with the length before packing": {"pack": imagecodecs.packbits_encode, "way": 32773, "lengths": [25 * 162] * 4},
}.items())
def test_what_a_file_says_of_its_length_is_no_proof(tmp_path, name, form):
    """Some programs write the length before packing, or that of a full strip for the last one, or none. Every pixel is there."""
    form, values = dict(form), smooth(90, 80)
    if more := form.pop("more", 0):
        form["lengths"] = [len(form["pack"](values[top:top + 25].tobytes())) for top in range(0, 90, 25)]
        form["lengths"][-1] += more
    (tmp_path / "a.tif").write_bytes(strips(values, **form))
    with open_images(tmp_path / "a.tif") as file:
        assert np.array_equal(file.plane(file.pictures[0]), values) and not file.cut
    if "without" not in name:  # but when the last pixel is not there, it says so
        (tmp_path / "b.tif").write_bytes(strips(values, **form)[:-90])
        assert refused(tmp_path / "b.tif") == "cut_off"


@pytest.mark.parametrize("form", ["colours of 8 bits", "grey of 16 bits", "colours of 16 bits", "grey of 12 bits"])
@pytest.mark.parametrize("ending", ["jp2", "j2k"])
def test_a_picture_in_jpeg_2000(tmp_path, form, ending):
    """No value is spread over more bits than it has, or cut down to fewer."""
    values = {"colours of 8 bits": numbers(40, 50, 3, kind=np.uint8, top=256), "grey of 16 bits": numbers(40, 50, top=65536), "colours of 16 bits": numbers(40, 50, 3, top=65536),
              "grey of 12 bits": numbers(40, 50, top=4096)}[form]
    more = {"bitspersample": 12} if "12" in form else {}
    whole = bytes(imagecodecs.jpeg2k_encode(values, level=0, codecformat=ending, reversible=True, **more))
    (tmp_path / f"a.{ending}").write_bytes(whole)
    with open_images(tmp_path / f"a.{ending}") as file:
        planes = every_plane(file, file.pictures[0])[:, 0, 0]
        assert np.array_equal(planes, np.moveaxis(np.atleast_3d(values), -1, 0)) and planes.dtype == values.dtype and not file.cut
    (tmp_path / f"b.{ending}").write_bytes(whole[:len(whole) // 2])
    assert refused(tmp_path / f"b.{ending}") == "cut_off"


def saved(kind, values):
    if kind == "PNG of 16 bits":
        return bytes(imagecodecs.png_encode(values.astype(np.uint16) * 200 + 7))
    into = io.BytesIO()
    Image.fromarray(values).save(into, kind.split()[0], **({"quality": 92, "progressive": "steps" in kind} if "JPEG" in kind else {}))
    return into.getvalue()


@pytest.mark.parametrize(("kind", "enough", "few"), [("PNG", 16, 40), ("PNG of 16 bits", 16, 40), ("JPEG", 2, 30), ("JPEG in steps", 2, 30)])
def test_an_end_that_no_pixel_needs(tmp_path, kind, enough, few):
    """Behind the pixels of a PNG stand sums and a mark, and behind those of a JPEG a mark. ``enough`` of these bytes can be
    lost; when ``few`` are, some pixels are lost, too."""
    whole, ending = saved(kind, numbers(60, 70, 3, kind=np.uint8, top=256)), "jpg" if "JPEG" in kind else "png"

    def planes(content):
        (tmp_path / f"a.{ending}").write_bytes(content)
        with open_images(tmp_path / f"a.{ending}") as file:
            assert not file.cut
            return every_plane(file, file.pictures[0])
    right = planes(whole)
    for lost in range(1, enough + 1):
        assert np.array_equal(planes(whole[:-lost]), right), lost
    assert np.array_equal(planes(whole + bytes(5000)), right)  # as when somebody puts notes behind it
    for length in (len(whole) - few, len(whole) // 2, len(whole) // 20, 700, 100, 30):
        (tmp_path / f"b.{ending}").write_bytes(whole[:length])
        assert refused(tmp_path / f"b.{ending}") == "cut_off", length


def stack_file(path, planes, form, pack=None, rows=None):
    """A stack of six heights in two colours, as three programs write it. Gives of each plane where its pixels end, and where all that leads to them does."""
    record = IMAGEJ.format(12, 2, 6).encode()
    more = {"photometric": "minisblack", "metadata": None, "compression": pack, "rowsperstrip": rows}
    if form == "in one piece":  # ImageJ: a page, all pixels, and then the other pages
        tifffile.imwrite(path, planes.reshape(6, 2, *planes.shape[1:]), imagej=True, metadata={"axes": "ZCYX", "spacing": .5, "unit": "um"})
    elif form == "OME":
        xml = pixels({"C": 2, "Z": 6, "X": planes.shape[2], "Y": planes.shape[1]}, more='PhysicalSizeZ="0.5"').replace('SamplesPerPixel="1"/>', 'SamplesPerPixel="1"/><Channel ID="Channel:0:1" SamplesPerPixel="1"/>')
        text = f'<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">{xml}</OME>'.encode()
        with tifffile.TiffWriter(path) as out:
            for index, plane in enumerate(planes):
                out.write(plane, contiguous=False, description=text if index == 0 else None, **more)
    else:
        with tifffile.TiffWriter(path) as out:
            for index, plane in enumerate(planes):
                out.write(plane, contiguous=False, description=record if index == 0 else None, **more)
    ends, reached = [], 0
    with tifffile.TiffFile(path) as tif:
        for one in tif.pages:
            lists = max([one.offset + 2 + 12 * len(one.tags), *(tag.valueoffset + tag.valuebytecount for tag in one.tags if tag.code in (258, 273, 339, 347))])
            reached = max(reached, lists)
            ends.append(max(reached, *(place + length for place, length in zip(one.dataoffsets, one.databytecounts, strict=True))))
        if len(ends) < len(planes):  # one page stands for all
            first = tif.pages[0]
            ends = [max(reached, first.dataoffsets[0] + (index + 1) * planes[0].nbytes) for index in range(len(planes))]
    return ends


def test_a_file_that_ends_anywhere_gives_every_plane_that_is_whole(tmp_path):
    """Random stacks, cut at random: what comes out is the plane that was written, at its own place; whatever lies before the end
    comes out; and that something is missing is said when it is, and only then."""
    draw, seen = random.Random(20261225), 0
    for turn in range(120):
        form, pack = draw.choice(["in one piece", "a page for each", "OME"]), draw.choice([None, "zlib", "lzw", "packbits", "zstd"])
        planes = np.stack([smooth(20, 30) + 1000 * index if draw.random() < .5 else numbers(20, 30, top=5000) for index in range(12)]).astype(np.uint16)
        ends = stack_file(tmp_path / "whole.tif", planes, form, pack, draw.choice([None, 7, 20]))
        whole = (tmp_path / "whole.tif").read_bytes()
        length = draw.choice([draw.randrange(200, len(whole)), len(whole) - draw.randrange(1, 60), draw.choice(ends) + draw.choice([-1, 0, 1, 5])])
        (tmp_path / "cut.tif").write_bytes(whole[:length])
        there = [end <= length for end in ends]
        if not there[0]:
            assert refused(tmp_path / "cut.tif") == "cut_off", (turn, form, pack, length)
            continue
        with open_images(tmp_path / "cut.tif") as file:
            picture, came = file.pictures[0], []
            assert picture.sizes["C"] == 2 and picture.sizes["Z"] == 6 and picture.z_step_um == .5, (turn, form, pack, length)
            for index, plane in enumerate(planes):
                try:
                    found = file.plane(picture, c=index % 2, z=index // 2)
                    came.append(True)
                    assert np.array_equal(found, plane), (turn, form, pack, length, index)
                except MissingPlane:
                    came.append(False)
            # What is packed may be whole although its last byte is not there.
            assert all(one or not lies for one, lies in zip(came, there, strict=True)), (turn, form, pack, length, came, there)
            assert file.cut is not all(came), (turn, form, pack, length)
            seen += 1
    assert seen > 60


def test_only_a_plane_that_the_file_has_can_be_missing(tmp_path):
    """A page behind all that the record speaks of, a record that was copied together with one plane, and a list of private notes
    that is lost: every plane is there."""
    planes, record = numbers(6, 40, 50), IMAGEJ.format(6, 2, 3)
    with tifffile.TiffWriter(tmp_path / "more.tif") as out:
        for index, plane in enumerate([*planes, planes[0]]):
            out.write(plane, contiguous=False, metadata=None, photometric="minisblack", description=record if index == 0 else None)
    whole = (tmp_path / "more.tif").read_bytes()
    (tmp_path / "more.tif").write_bytes(whole[:-1000])  # the last page has no part in the picture
    with open_images(tmp_path / "more.tif") as file:
        assert not file.cut and sizes(file.pictures[0]) == (2, 3, 1, 40, 50) and np.array_equal(every_plane(file, file.pictures[0]).swapaxes(0, 1).reshape(6, 40, 50), planes)
    for pack, rows in ((None, None), (None, 7), ("zlib", 7)):
        tifffile.imwrite(tmp_path / "copied.tif", planes[0], metadata=None, photometric="minisblack", description=IMAGEJ.format(120, 2, 60), compression=pack, rowsperstrip=rows)
        with open_images(tmp_path / "copied.tif") as file:
            assert not file.cut and file.pictures[0].planes == 1 and np.array_equal(file.plane(file.pictures[0]), planes[0]), (pack, rows)
    notes = [(65000, 4, 100, 10 ** 6)]  # they would stand behind the end
    (tmp_path / "notes.tif").write_bytes(tiff([[*page(), *notes]], [None], b"\7" * 4000))
    with open_images(tmp_path / "notes.tif") as file:
        assert not file.cut and file.pictures[0].planes == 1


def test_a_stack_of_metamorph_whose_settings_are_lost_keeps_its_planes(tmp_path):
    """They stand behind the pixels of all planes, and only how many of them there are is left at the front."""
    planes = numbers(5, 30, 40)
    tags = [(256, 4, 1, 40), (257, 4, 1, 30), (258, 3, 1, 16), (259, 3, 1, 1), (262, 3, 1, 1), (273, 4, 1, 200), (277, 3, 1, 1), (278, 4, 1, 30), (279, 4, 1, 2400),
            (33628, 4, 5, 200 + planes.nbytes), (33629, 5, 5, 200 + planes.nbytes + 40)]
    head = b"II*\0" + struct.pack("<IH", 8, len(tags)) + b"".join(struct.pack("<HHII", *tag) for tag in tags) + bytes(4)
    for length, came in ((planes.nbytes, 5), (planes.nbytes - 3000, 3)):
        (tmp_path / "a.stk").write_bytes(head.ljust(200, b"\0") + planes.tobytes()[:length])
        with open_images(tmp_path / "a.stk") as file:
            picture = file.pictures[0]
            assert picture.planes == 5 and picture.unnamed and file.cut is (came < 5)
            assert all(np.array_equal(file.plane(picture, **{picture.unnamed.lower(): index}), planes[index]) for index in range(came))
            for index in range(came, 5):
                with pytest.raises(CutOff):
                    file.plane(picture, **{picture.unnamed.lower(): index})


def test_strips_that_lie_in_another_order_are_found_where_they_are(tmp_path):
    """In the first page they follow each other, and in the second they do not."""
    planes = numbers(2, 60, 50)
    with tifffile.TiffWriter(tmp_path / "a.tif") as out:
        for plane in planes:
            out.write(plane, contiguous=False, metadata=None, rowsperstrip=20)
    content = bytearray((tmp_path / "a.tif").read_bytes())
    with tifffile.TiffFile(tmp_path / "a.tif") as tif:
        places, listed = tif.pages[1].dataoffsets, tif.pages[1].tags[273].valueoffset
    first, second = (bytes(content[place:place + 2000]) for place in places[:2])
    content[places[0]:places[0] + 2000], content[places[1]:places[1] + 2000] = second, first
    content[listed:listed + 8] = struct.pack("<2I", places[1], places[0])
    (tmp_path / "a.tif").write_bytes(content)
    with open_images(tmp_path / "a.tif") as file:
        assert np.array_equal(every_plane(file, file.pictures[0]).reshape(planes.shape), planes)


def oir(planes, settings=True):
    """A file of FV3000: blocks that follow each other, each with its length and its kind: names and pixels of the planes (colours,
    heights, rows, columns), the settings, and a list of them all at the end."""
    colours, heights, rows, columns = planes.shape
    guids = [f"0000000{9 - colour}-1111-2222-3333-444444444444" for colour in range(colours)]  # in no order

    def block(kind, content):
        return struct.pack("<II", len(content), kind) + content
    frame = (f'<?xml version="1.0"?><lsmframe:frameProperties xmlns:lsmframe="a" xmlns:commonframe="b" xmlns:base="c"><commonframe:imageDefinition><base:width>{columns}</base:width>'
             f"<base:height>{rows}</base:height><base:depth>2</base:depth><base:bitCounts>12</base:bitCounts><base:colorType>GrayScale</base:colorType>"
             "</commonframe:imageDefinition></lsmframe:frameProperties>").encode()
    channels = "".join(f'<commonphase:channel id="{guid}" order="{index + 1}"><commonphase:name>CH{index + 1}</commonphase:name></commonphase:channel>' for index, guid in enumerate(guids))
    axis = f'<commonparam:axis enable="true"><commonparam:axis>ZSTACK</commonparam:axis><commonparam:maxSize>{heights}</commonparam:maxSize></commonparam:axis>'
    more = (f'<?xml version="1.0"?><lsmimage:imageProperties xmlns:lsmimage="a" xmlns:commonphase="b" xmlns:commonparam="c">{channels}{axis}'
            "</lsmimage:imageProperties>").encode()
    blocks = []
    for height in range(heights):
        for colour, guid in enumerate(guids):
            pixels = planes[colour, height].astype("<u2").tobytes()
            for part in range(2):  # the pixels of a plane lie in two blocks
                name = f"z{height + 1:03}_0_1_{guid}_{part}".encode()
                blocks += [block(3, struct.pack("<III", 0, 0, len(name)) + name), block(4, pixels[part * len(pixels) // 2:(part + 1) * len(pixels) // 2])]
        blocks.append(block(1, frame))
        if height == 0 and settings:
            blocks.append(block(0, more))
    starts = [96 + sum(map(len, blocks[:index])) for index in range(len(blocks))]
    listed = b"\xff" * 4 + struct.pack(f"<{len(starts)}Q", *starts)
    end = 96 + sum(map(len, blocks))
    return b"OLYMPUSRAWFORMAT" + bytes(16) + struct.pack("<QQ", end + len(listed), end) + bytes(48) + b"".join(blocks) + listed


def test_an_olympus_file_that_ends_before_its_list_is_read_by_its_blocks(tmp_path):
    planes = numbers(2, 4, 16, 20)
    whole = oir(planes)
    each = 16 * 20 * 2
    for length in (len(whole), len(whole) - 10, len(whole) - 300, len(whole) - 2 * each, len(whole) // 2):
        (tmp_path / "a.oir").write_bytes(whole[:length])
        with open_images(tmp_path / "a.oir") as file:
            picture, came = file.pictures[0], 0
            assert file.format == "OIR" and [channel.name for channel in picture.channels] == ["CH1", "CH2"] and not picture.unnamed
            for c, z in np.ndindex(2, picture.sizes["Z"]):
                try:
                    assert np.array_equal(file.plane(picture, c=c, z=z), planes[c, z])
                    came += 1
                except MissingPlane:
                    pass
            lying = sum(whole.index(planes[c, z].astype("<u2").tobytes()[each // 2:]) + each // 2 <= length for c, z in np.ndindex(2, 4))
            assert came == lying and file.cut is (came < 8), length
    # When the settings are lost, nobody knows which colour is which.
    (tmp_path / "b.oir").write_bytes(oir(planes, settings=False)[:-10])
    with open_images(tmp_path / "b.oir") as file:
        assert file.pictures[0].unnamed == "C" and np.array_equal(every_plane(file, file.pictures[0])[:, :, 0], planes)


def test_a_picture_of_which_some_tiles_are_lost_is_not_whole(tmp_path):
    """The library would leave their place black. Which tiles there are stands in a list at the end, and how many in the settings."""
    whole = rewritten(FORMATS / "chchd10.czi", tmp_path / "a.czi", ("<SizeC>2</SizeC>", "<SizeC>2</SizeC><SizeM>3</SizeM>"))
    with open_images(whole) as file:
        assert file.plane(file.pictures[0]).any() and file.absent == ("a(1).czi", "a(2).czi")
    content = bytearray(whole.read_bytes())
    struct.pack_into("<q", content, 32 + 52, len(content) + 1000)  # the list lies behind the end
    whole.write_bytes(content)
    assert refused(whole) == "cut_off"


@needs_fiji
def test_the_general_reader_fills_no_strip_of_a_tiff(general, tmp_path):  # noqa: F811
    """What is not there of a strip it takes for zeros, and says nothing."""
    planes = numbers(3, 90, 80)
    for pack in (None, "zlib"):
        with tifffile.TiffWriter(tmp_path / "a.tif") as out:
            for plane in planes:
                out.write(plane, contiguous=False, metadata=None, rowsperstrip=30, compression=pack)
        with tifffile.TiffFile(tmp_path / "a.tif") as tif:
            end = tif.pages[2].dataoffsets[1] + 200
        (tmp_path / "a.tif").write_bytes((tmp_path / "a.tif").read_bytes()[:end])
        file = reading._opened(reading._General, tmp_path / "a.tif", tmp_path)
        try:
            picture, came = file.pictures[0], 0
            axis = picture.unnamed.lower()
            assert axis and file.cut
            for index in range(picture.planes):
                try:
                    assert np.array_equal(file.plane(picture, **{axis: index}), planes[index])
                    came += 1
                except CutOff:
                    pass
            assert came == 2
        finally:
            file.close()


# --- 2. A name means one file ---

def record(names, marks, own, colours=2):
    """An OME record of a set with a file for each plane, by the names that it gives them: heights, and for each its colours."""
    heights = len(names) // colours
    data = "".join(f'<TiffData IFD="0" FirstC="{index % colours}" FirstZ="{index // colours}" FirstT="0" PlaneCount="1"><UUID FileName="{name}">{mark}</UUID></TiffData>'
                   for index, (name, mark) in enumerate(zip(names, marks, strict=True)))
    channels = "".join(f'<Channel ID="Channel:0:{index}" SamplesPerPixel="1" Name="{name}"/>' for index, name in enumerate(("DAPI", "GFP", "Cy5")[:colours]))
    return (f'<?xml version="1.0" encoding="UTF-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"{f" UUID={chr(34)}{own}{chr(34)}" if own else ""}>'
            f'<Image ID="Image:0" Name="field"><Pixels ID="Pixels:0" DimensionOrder="XYCZT" Type="uint16" SizeX="14" SizeY="12" SizeC="{colours}" SizeZ="{heights}" SizeT="1">'
            f"{channels}{data}</Pixels></Image></OME>").encode()


def written(folder, places, names, marks, values, colours=2, **more):
    for index, place in enumerate(places):
        (folder / place).parent.mkdir(parents=True, exist_ok=True)
        tifffile.imwrite(folder / place, np.full((12, 14), values[index], np.uint16), metadata=None, description=record(names, marks, marks[index], colours), **more)


def came_out(path, within):
    """The value of each plane, by colour and height, and what is said to be missing."""
    with open_images(path, within=within) as file:
        picture, found = file.pictures[0], {}
        for c, z in np.ndindex(picture.sizes["C"], picture.sizes["Z"]):
            try:
                found[c, z] = int(file.plane(picture, c=c, z=z)[0, 0])
            except MissingPlane:
                found[c, z] = None
        return found, file.absent, picture.unnamed


@pytest.mark.parametrize("called", ["{}", "C:\\data\\2026-12-01\\{}", "/home/lab/set/{}"])
@pytest.mark.parametrize("marked", [True, False], ids=["with marks", "without marks"])
def test_files_of_the_same_name_in_two_folders(tmp_path, called, marked):
    """A folder for each colour, and in each of them the same names."""
    places = ["DAPI/z0.ome.tif", "GFP/z0.ome.tif", "DAPI/z1.ome.tif", "GFP/z1.ome.tif"]
    names = [called.format(place.replace("/", "\\") if "\\" in called else place) for place in places]
    marks = [f"urn:uuid:{index}" if marked else "" for index in range(4)]
    written(tmp_path / "set", places, names, marks, [100, 200, 101, 201])
    right = {(0, 0): 100, (1, 0): 200, (0, 1): 101, (1, 1): 201}
    for place in places:
        assert came_out(tmp_path / "set" / place, tmp_path / "set")[:2] == (right, ())
        # Only the folder of one colour was chosen: the other colour is missing, and it is said which files.
        found, absent, unnamed = came_out(tmp_path / "set" / place, (tmp_path / "set" / place).parent)
        colour = place.startswith("GFP")
        assert not unnamed and found == {key: value if key[0] == colour else None for key, value in right.items()}
        assert set(absent) == {name for name, other in zip(names, places, strict=True) if other.startswith("GFP") != colour}
    # The folder of the other colour has another name now: nothing says that it is the one that the record means, but its mark.
    (tmp_path / "set/GFP").rename(tmp_path / "set/green")
    assert came_out(tmp_path / "set/DAPI/z1.ome.tif", tmp_path / "set")[0] == {key: value if marked or key[0] == 0 else None for key, value in right.items()}


def test_files_that_were_all_put_into_one_folder(tmp_path):
    names = ["C:\\data\\DAPI\\a0.ome.tif", "C:\\data\\GFP\\b0.ome.tif", "C:\\data\\DAPI\\a1.ome.tif", "C:\\data\\GFP\\b1.ome.tif"]
    written(tmp_path / "all", [name.rpartition("\\")[2] for name in names], names, [""] * 4, [100, 200, 101, 201])
    assert came_out(tmp_path / "all/b1.ome.tif", tmp_path)[:2] == ({(0, 0): 100, (1, 0): 200, (0, 1): 101, (1, 1): 201}, ())


def test_a_file_whose_mark_is_another_one_is_another_file(tmp_path):
    """Also when it lies where the name says, and when it is the one that was opened."""
    names, marks = ["a.ome.tif", "b.ome.tif"], ["urn:uuid:A", "urn:uuid:B"]
    written(tmp_path, names, names, marks, [100, 200])
    tifffile.imwrite(tmp_path / "b.ome.tif", np.full((12, 14), 999, np.uint16), metadata=None, description=record(names, ["urn:uuid:C", "urn:uuid:D"], "urn:uuid:D"))
    assert came_out(tmp_path / "a.ome.tif", tmp_path)[:2] == ({(0, 0): 100, (1, 0): None}, ("b.ome.tif",))
    # A copy under another name is the right one.
    written(tmp_path / "copy", names, names, marks, [100, 200])
    (tmp_path / "copy/b.ome.tif").rename(tmp_path / "b of the other day.ome.tif")
    shutil.rmtree(tmp_path / "copy")
    assert came_out(tmp_path / "a.ome.tif", tmp_path)[:2] == ({(0, 0): 100, (1, 0): None}, ("b.ome.tif",))
    # The file that is opened has the name of another one of its set.
    tifffile.imwrite(tmp_path / "b.ome.tif", np.full((12, 14), 100, np.uint16), metadata=None, description=record(names, marks, "urn:uuid:A"))
    (tmp_path / "a.ome.tif").unlink()
    found, absent, _ = came_out(tmp_path / "b.ome.tif", tmp_path)
    assert 100 not in (found.get((1, 0)),) and absent


def test_files_of_one_name_that_are_packed_in_two_ways(tmp_path):
    """Each page is unpacked by what its own file says."""
    names, marks = ["DAPI/z.ome.tif", "GFP/z.ome.tif"], ["urn:uuid:0", "urn:uuid:1"]
    values = numbers(2, 12, 14)
    for index, (name, pack) in enumerate(zip(names, (None, "zlib"), strict=True)):
        (tmp_path / name).parent.mkdir()
        tifffile.imwrite(tmp_path / name, values[index], metadata=None, description=record(names, marks, marks[index]), compression=pack, byteorder="<" if index else ">")
    for name in names:
        with open_images(tmp_path / name, within=tmp_path) as file:
            assert np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0], values)


def test_names_lead_to_their_own_files_wherever_a_set_is_copied_to(tmp_path):
    """Random sets of files in folders, many of the same names, some of them lost, moved together or renamed, and others beside
    them that do not belong to the set: a plane that comes out is the one that was written for its colour and height."""
    draw, whole, partly = random.Random(20261225), 0, 0
    for turn in range(150):
        colours, heights = draw.choice([1, 2, 3]), draw.choice([1, 2, 3])
        folders = draw.sample(["", "DAPI", "GFP", "Pos0", "Pos1", "plate/A1", "plate/A2", "raw/DAPI"], 4)
        places = list(dict.fromkeys(f"{draw.choice(folders)}/{draw.choice(['z0', 'z1', 'img', 'z2'])}.ome.tif".lstrip("/") for _ in range(60)))[:colours * heights]
        if len(places) < colours * heights:
            continue
        marked, style = draw.choice([True, True, False]), draw.choice(["{}", "C:\\Users\\lab\\2026\\{}", "/data/lab/2026/{}", "beside"])
        values = draw.sample(range(1, 5000), len(places))
        marks = [f"urn:uuid:{turn}-{index}" if marked else "" for index in range(len(places))]
        folder = tmp_path / str(turn)

        def called(place, own):
            if style == "beside":  # as a name is written that starts at the file with the record
                return Path(reading.os.path.relpath(place, Path(own).parent)).as_posix()
            return style.format(place.replace("/", "\\") if "\\" in style else place)
        for index, own in enumerate(places):
            (folder / own).parent.mkdir(parents=True, exist_ok=True)
            tifffile.imwrite(folder / own, np.full((12, 14), values[index], np.uint16), metadata=None,
                             description=record([called(place, own) for place in places], marks, marks[index], colours))
        right = {(index % colours, index // colours): value for index, value in enumerate(values)}
        opened = draw.randrange(len(places))
        assert came_out(folder / places[opened], folder)[:2] == (right, ()), (turn, places, style, marked)
        whole += 1
        for index, place in enumerate(places):
            if index != opened and draw.random() < .5:
                way = draw.choice(["lost", "renamed", "moved", "another one instead"])
                if way in ("lost", "another one instead"):
                    (folder / place).unlink()
                if way == "another one instead":
                    tifffile.imwrite(folder / place, np.full((12, 14), 9999, np.uint16), metadata=None, description=record(["x.ome.tif"], ["urn:uuid:x"], "urn:uuid:other", 1))
                elif way in ("renamed", "moved"):
                    target = folder / (f"{place}.old.tif" if way == "renamed" else f"else/{index}/{Path(place).name}")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    (folder / place).rename(target)
        for name in ("z0", "z1", "img"):  # those of another day
            (folder / "other day").mkdir(exist_ok=True)
            tifffile.imwrite(folder / f"other day/{name}.ome.tif", np.full((12, 14), 7777, np.uint16), metadata=None,
                             description=record([f"{name}.ome.tif"], ["urn:uuid:y"], "urn:uuid:y", 1) if draw.random() < .5 else None)
        found, absent, _ = came_out(folder / places[opened], folder)
        if not marked:  # a file that lies in the place of another one is taken for it, and nothing can tell
            found = {key: value for key, value in found.items() if value != 9999}
            if len(absent) == len(places):  # nor which of several names is that of the file itself: then it is a plane without a name
                assert list(found.values()) == [values[opened]]
                continue
        assert all(value in (None, right[key]) for key, value in found.items()), (turn, places, style, marked, found, right)
        assert found[opened % colours, opened // colours] == values[opened] and bool(absent) == (None in found.values())
        partly += None in found.values()
    assert whole > 100 and partly > 30


def test_a_record_that_lies_in_another_file_of_the_set(tmp_path):
    """The files of a large set may only name the one that has the record for all. A record of another set means nothing."""
    names, marks = ["a.ome.tif", "b.ome.tif"], ["urn:uuid:A", "urn:uuid:B"]
    (tmp_path / "set.companion.ome").write_bytes(record(names, marks, "urn:uuid:S"))

    def only(own, name, mark):
        return (f'<?xml version="1.0" encoding="UTF-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="{own}">'
                f'<BinaryOnly MetadataFile="{name}" UUID="{mark}"/></OME>').encode()
    for index, name in enumerate(names):
        tifffile.imwrite(tmp_path / name, np.full((12, 14), 100 + index, np.uint16), metadata=None, description=only(marks[index], "set.companion.ome", "urn:uuid:S"))
    assert came_out(tmp_path / "b.ome.tif", tmp_path)[:2] == ({(0, 0): 100, (1, 0): 101}, ())
    tifffile.imwrite(tmp_path / "c.ome.tif", np.full((12, 14), 300, np.uint16), metadata=None, description=only("urn:uuid:C", "set.companion.ome", "urn:uuid:other"))
    with open_images(tmp_path / "c.ome.tif") as file:
        assert int(file.plane(file.pictures[0])[0, 0]) == 300 and file.absent == ("set.companion.ome",)
    # The record lies in a file that has pixels itself, and does not say of its own planes in which file they are.
    text = record(["x", "b.ome.tif"], marks, "urn:uuid:A").replace(b'<UUID FileName="x">urn:uuid:A</UUID>', b"")
    tifffile.imwrite(tmp_path / "a.ome.tif", np.full((12, 14), 100, np.uint16), metadata=None, description=text)
    tifffile.imwrite(tmp_path / "b.ome.tif", np.full((12, 14), 101, np.uint16), metadata=None, description=only("urn:uuid:B", "a.ome.tif", "urn:uuid:A"))
    for name in names:
        assert came_out(tmp_path / name, tmp_path)[:2] == ({(0, 0): 100, (1, 0): 101}, ())
