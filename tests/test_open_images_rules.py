"""The five rules of the readers (the head of open_images.py), each over many files that are made for it: what is said to be missing
is, a name means one file, an axis keeps its meaning, a value stays what it is, and no number makes anybody count without end. The
planes hold numbers drawn at random or steps: they check the reading, not a biological image."""
import io
import itertools
import json
import math
import os
import random
import re
import shutil
import struct
import time
import tracemalloc
import zlib
from collections import Counter
from contextlib import suppress
from pathlib import Path

import imagecodecs
import numpy as np
import pytest
import tifffile
from cytellect_analysis import open_images as reading
from cytellect_analysis.import_planes import heights_of, viewed
from cytellect_analysis.open_images import CutOff, MissingPlane, NoPicture, open_images
from cytellect_analysis.reading_contracts import ReadingChoice
from PIL import Image
from test_open_images import (  # noqa: F401 (the fixtures work by their names)
    FORMATS,
    RNG,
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
from traced_memory import start_tracing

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


def stack_file(path, planes, form, order="<", big=False, **more):
    """A stack of six heights in two colours, as three programs write it. Gives of each plane where its pixels end, and where all that leads to them does."""
    record = IMAGEJ.format(12, 2, 6).encode()
    more = {"photometric": "minisblack", "metadata": None, **more}
    if form == "in one piece":  # ImageJ: a page, all pixels, and then the other pages
        tifffile.imwrite(path, planes.reshape(6, 2, *planes.shape[1:]), imagej=True, byteorder=order, metadata={"axes": "ZCYX", "spacing": .5, "unit": "um"})
    elif form == "OME":
        xml = pixels({"C": 2, "Z": 6, "X": planes.shape[2], "Y": planes.shape[1]}, more='PhysicalSizeZ="0.5"').replace('SamplesPerPixel="1"/>', 'SamplesPerPixel="1"/><Channel ID="Channel:0:1" SamplesPerPixel="1"/>')
        text = f'<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">{xml}</OME>'.encode()
        with tifffile.TiffWriter(path, byteorder=order, bigtiff=big) as out:
            for index, plane in enumerate(planes):
                out.write(plane, contiguous=False, description=text if index == 0 else None, **more)
    else:
        with tifffile.TiffWriter(path, byteorder=order, bigtiff=big) as out:
            for index, plane in enumerate(planes):
                out.write(plane, contiguous=False, description=record if index == 0 else None, **more)
    ends, reached = [], 0
    with tifffile.TiffFile(path) as tif:
        for one in tif.pages:
            head = (8, 20) if big and form != "in one piece" else (2, 12)
            lists = max([one.offset + head[0] + head[1] * len(one.tags), *(tag.valueoffset + tag.valuebytecount for tag in one.tags if tag.code in (258, 273, 324, 339, 347))])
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
        lie = draw.choice([{}, {"rowsperstrip": 7}, {"rowsperstrip": 20}, {"tile": (16, 16)}])
        ends = stack_file(tmp_path / "whole.tif", planes, form, draw.choice("<>"), draw.random() < .3, compression=pack, predictor=draw.random() < .3 if pack else None, **lie)
        whole = (tmp_path / "whole.tif").read_bytes()
        length = draw.choice([draw.randrange(200, len(whole)), len(whole) - draw.randrange(1, 60), draw.choice(ends) + draw.choice([-1, 0, 1, 5])])
        (tmp_path / "cut.tif").write_bytes(whole[:length])
        there = [end <= length for end in ends]
        try:
            with open_images(tmp_path / "cut.tif"):
                pass
        except NoPicture as said:
            assert said.why == "cut_off" and not there[0], (turn, form, pack, length)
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


@pytest.mark.parametrize("damaged", [0, 3])
@pytest.mark.parametrize("form", [{"compression": "zlib"}, {"compression": "zlib", "rowsperstrip": 9, "predictor": True}, {"compression": "zlib", "tile": (32, 32)}, {"compression": "packbits"}],
                         ids=["zlib", "zlib in strips, by differences", "zlib in tiles", "PackBits"])
def test_damage_inside_of_packed_pixels_costs_one_plane(tmp_path, form, damaged):
    """As by a bad block of a disk. What was packed by zlib has a sum at its end, by which it is noticed. The other planes are used,
    also when the damaged one is the first."""
    planes, draw = np.stack([smooth(90, 80) + 1000 * index for index in range(12)]).astype(np.uint16), random.Random(20261225)
    stack_file(tmp_path / "whole.tif", planes, "a page for each", **form)
    with tifffile.TiffFile(tmp_path / "whole.tif") as tif:
        strips = [(place, length) for place, length in zip(tif.pages[damaged].dataoffsets, tif.pages[damaged].databytecounts, strict=True) if length > 40]
    for turn in range(12):
        content, (place, length) = bytearray((tmp_path / "whole.tif").read_bytes()), draw.choice(strips)
        start = place + draw.randrange(2, length - 20)
        content[start:start + 16] = bytes(16) if turn % 2 else bytes(draw.randrange(256) for _ in range(16))
        if form["compression"] == "packbits":  # which has no sum: a run that is much too long is noticed
            content[place:place + length] = b"\x81\x07" * (length // 2) + b"\x07" * (length % 2)
        (tmp_path / "a.tif").write_bytes(content)
        with open_images(tmp_path / "a.tif") as file:
            picture = file.pictures[0]
            assert sizes(picture)[:2] == (2, 6)
            for index in range(12):
                if index == damaged:
                    with pytest.raises(MissingPlane):
                        file.plane(picture, c=index % 2, z=index // 2)
                else:
                    assert np.array_equal(file.plane(picture, c=index % 2, z=index // 2), planes[index])
            assert not file.cut


def in_a_file(folder, kind):
    """A picture that is packed, or that has a list at its end, and is not black there."""
    grey, colours = smooth(150, 160, kind=np.uint8) // 2 + 60, np.stack([smooth(150, 160, kind=np.uint8) // 2 + 60 + 20 * index for index in range(3)], -1)
    if kind in ("chchd10.czi", "retina.lif"):
        return shutil.copyfile(FORMATS / kind, folder / kind)
    if kind.startswith("TIFF"):
        way = kind.split()[1]
        tifffile.imwrite(folder / "a.tif", grey, metadata=None, compression=way, rowsperstrip=30)
        return folder / "a.tif"
    if kind == "JPEG 2000":
        (path := folder / "a.jp2").write_bytes(bytes(imagecodecs.jpeg2k_encode(colours, level=0, reversible=True)))
    elif kind in ("GIF", "WEBP"):
        Image.fromarray(colours).save(path := folder / f"a.{kind.lower()}", **({"lossless": True} if kind == "WEBP" else {}))
    elif kind == "a film as GIF":
        frames = [Image.fromarray(grey + 10 * index) for index in range(4)]
        frames[0].save(path := folder / "a.gif", save_all=True, append_images=frames[1:])
    else:
        (path := folder / f"a.{kind[:4].strip().lower()}").write_bytes(saved(kind, colours))
    return path


@pytest.mark.parametrize("kind", ["PNG", "PNG of 16 bits", "JPEG", "JPEG in steps", "JPEG 2000", "GIF", "a film as GIF", "WEBP", "TIFF zlib", "TIFF lzw", "TIFF jpeg", "chchd10.czi", "retina.lif"])
def test_zeros_behind_a_copy_that_stopped_are_no_pixels(tmp_path, kind):
    """The file has its full length, and nothing but zeros at its end. A plane that comes out is that of the whole file, and that
    others are lost is said."""
    path, draw = in_a_file(tmp_path, kind), random.Random(20261225)
    content = path.read_bytes()
    with open_images(path) as file:
        whole = [every_plane(file, picture) for picture in file.pictures]
        assert not file.cut
    said = 0
    for turn in range(14):
        lost = draw.randrange(100, len(content) * 9 // 10) if turn < 10 else draw.randrange(30, 400)
        if kind == "retina.lif":  # whose pixels are not packed: only that a picture is not there tells that the one before it breaks off
            lost = draw.randrange(512 * 512 + 60, len(content) * 8 // 10)
        path.write_bytes(content[:-lost] + bytes(lost))
        try:
            with open_images(path) as file:
                missing = 0
                for picture, planes in zip(file.pictures, whole, strict=True):
                    assert sizes(picture)[3:] == planes.shape[3:] and len(planes) == picture.sizes["C"]
                    for c, z, t in np.ndindex(*sizes(picture)[:3]):
                        try:
                            assert np.array_equal(file.plane(picture, c=c, z=z, t=t), planes[c, z, t]), (turn, lost)
                        except MissingPlane:
                            missing += 1
                assert file.cut or not missing and content[-lost:].count(0) > lost // 2 or lost < 400, (turn, lost)
                said += file.cut or missing > 0
        except NoPicture as problem:
            assert problem.why == "cut_off", (turn, lost, problem.tried)
            said += 1
    assert said >= 8
    path.write_bytes(content + bytes(5000))  # zeros behind a whole file cost nothing
    with open_images(path) as file:
        assert not file.cut and all(np.array_equal(every_plane(file, picture), planes) for picture, planes in zip(file.pictures, whole, strict=True))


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


@pytest.mark.parametrize("damage", ["no entries", "more entries than can be", "no next page", "a next page where there is none", "zeros over a list"])
@pytest.mark.parametrize("record", ["ImageJ", "none", "a text at the end of the file"])
def test_a_list_of_pages_that_is_damaged_breaks_off_there(tmp_path, damage, record):
    """The planes before it are the ones of their colours and heights, those behind it are missing, and it is said."""
    planes, text = numbers(12, 40, 50), IMAGEJ.format(12, 2, 6)
    with tifffile.TiffWriter(tmp_path / "a.tif") as out:
        for index, plane in enumerate(planes):
            out.write(plane, contiguous=False, metadata=None, photometric="minisblack", description=text if index == 0 and record == "ImageJ" else "of a sample" if index == 0 else None)
    content = bytearray((tmp_path / "a.tif").read_bytes())
    with tifffile.TiffFile(tmp_path / "a.tif") as tif:
        start, entries, pixels, said = tif.pages[5].offset, len(tif.pages[5].tags), tif.pages[2].dataoffsets[0], tif.pages[0].tags[270].offset
    if record == "a text at the end of the file":
        content[said + 4:said + 12] = struct.pack("<II", 9000, len(content))
        content += b"notes of the sample, " * 428 + b"end of them\0"
    link, there = start + 2 + 12 * entries, 6 if "next page" in damage else 5
    if "next page" in damage:
        content[link:link + 4] = struct.pack("<I", 0 if damage == "no next page" else pixels)
    elif damage == "zeros over a list":
        content[start:link + 4] = bytes(link + 4 - start)
    else:
        content[start:start + 2] = b"\0\0" if damage == "no entries" else b"\xff\xff"
    (tmp_path / "a.tif").write_bytes(content)
    with open_images(tmp_path / "a.tif") as file:
        picture = file.pictures[0]
        assert file.cut and (picture.sizes["C"], picture.sizes["Z"], picture.unnamed) == ((2, 6, "") if record == "ImageJ" else (1, there, "Z"))
        for index in range(12 if record == "ImageJ" else there):
            at = {"c": index % 2, "z": index // 2} if record == "ImageJ" else {"z": index}
            if index < there:
                assert np.array_equal(file.plane(picture, **at), planes[index]), index
            else:
                with pytest.raises(MissingPlane):
                    file.plane(picture, **at)


@pytest.mark.parametrize("held", ["both sides of a page", "a page that lies behind them"])
def test_pixels_that_read_like_a_list_of_pages_are_none(tmp_path, held):
    """Pixels may hold the marks of a width and a height by chance, or lead into the list of a later page: never another plane."""
    planes = numbers(12, 40, 50) + np.uint16(400)  # no other marks by chance
    entries, first = planes[2].reshape(-1), 2 if held == "a page that lies behind them" else 0
    entries[first] = 345 if first else 200  # so many entries reach over all tags of the next page
    if held == "both sides of a page":
        for at, (code, kind) in enumerate(((256, 1031), (257, 2164), (273, 4))):
            entries[1 + 6 * at:7 + 6 * at] = (code, kind, 1, 0, 304, 0)
    with tifffile.TiffWriter(tmp_path / "a.tif") as out:
        for index, plane in enumerate(planes):
            out.write(plane, contiguous=False, metadata=None, photometric="minisblack", description=IMAGEJ.format(12, 2, 6) if index == 0 else None)
    with tifffile.TiffFile(tmp_path / "a.tif") as tif:
        link, pixels = tif.pages[5].offset + 2 + 12 * len(tif.pages[5].tags), tif.pages[2].dataoffsets[0] + 2 * first
        assert not first or (tif.pages[3].offset - pixels) % 12 == 0  # the entries of both stand in one row
    content = bytearray((tmp_path / "a.tif").read_bytes())
    content[link:link + 4] = struct.pack("<I", pixels)
    (tmp_path / "a.tif").write_bytes(content)
    with open_images(tmp_path / "a.tif") as file:
        for index in range(12):
            if index < 6:
                assert np.array_equal(file.plane(file.pictures[0], c=index % 2, z=index // 2), planes[index]), index
            else:
                with pytest.raises(MissingPlane):
                    file.plane(file.pictures[0], c=index % 2, z=index // 2)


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


def oir(planes, settings=True, meant=None):
    """A file of FV3000: blocks that follow each other, each with its length and its kind: names and pixels of the planes (colours,
    heights, rows, columns), the settings, and a list of them all at the end. An empty block lies behind the first planes, as in
    the real files. ``meant``: how many heights the settings speak of."""
    colours, heights, rows, columns = planes.shape
    guids = [f"0000000{9 - colour}-1111-2222-3333-444444444444" for colour in range(colours)]  # in no order

    def block(kind, content):
        return struct.pack("<II", len(content), kind) + content
    frame = (f'<?xml version="1.0"?><lsmframe:frameProperties xmlns:lsmframe="a" xmlns:commonframe="b" xmlns:base="c"><commonframe:imageDefinition><base:width>{columns}</base:width>'
             f"<base:height>{rows}</base:height><base:depth>2</base:depth><base:bitCounts>12</base:bitCounts><base:colorType>GrayScale</base:colorType>"
             "</commonframe:imageDefinition></lsmframe:frameProperties>").encode()
    channels = "".join(f'<commonphase:channel id="{guid}" order="{index + 1}"><commonphase:name>CH{index + 1}</commonphase:name></commonphase:channel>' for index, guid in enumerate(guids))
    axis = f'<commonparam:axis enable="true"><commonparam:axis>ZSTACK</commonparam:axis><commonparam:maxSize>{meant or heights}</commonparam:maxSize></commonparam:axis>'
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
        if height == 0:
            blocks += [block(0, more)] if settings else []
            blocks.append(block(5, b""))
    starts = [96 + sum(map(len, blocks[:index])) for index in range(len(blocks))]
    listed = b"\xff" * 4 + struct.pack(f"<{len(starts)}Q", *starts)
    end = 96 + sum(map(len, blocks))
    return b"OLYMPUSRAWFORMAT" + bytes(16) + struct.pack("<QQ", end + len(listed), end) + bytes(48) + b"".join(blocks) + listed


def test_an_olympus_file_that_ends_before_its_list_is_read_by_its_blocks(tmp_path):
    planes = numbers(2, 4, 16, 20)
    whole = oir(planes)
    each = 16 * 20 * 2
    for length, zeros in itertools.product((len(whole), len(whole) - 10, len(whole) - 300, len(whole) - 2 * each, len(whole) // 2), (False, True)):
        (tmp_path / "a.oir").write_bytes(whole[:length] + bytes(len(whole) - length if zeros else 0))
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
    # That more heights were set than taken is no sign that any is lost, when only the list at the end breaks off.
    (tmp_path / "c.oir").write_bytes(oir(planes, meant=21)[:-1])
    with open_images(tmp_path / "c.oir") as file:
        assert not file.cut and np.array_equal(every_plane(file, file.pictures[0])[:, :, 0], planes)
    # When the settings are lost, nobody knows which colour is which.
    (tmp_path / "b.oir").write_bytes(oir(planes, settings=False)[:-10])
    with open_images(tmp_path / "b.oir") as file:
        assert file.pictures[0].unnamed == "C" and np.array_equal(every_plane(file, file.pictures[0])[:, :, 0], planes)


def olympus(path, planes, turned=False):
    """An OIB of FV1000: an OLE file in which each plane, the settings and the text that names them are streams of sectors, in this
    order. ``turned``: a sector from the middle of the text lies at the end of the file. Else the lines with the names lie far from
    each other, so that each sector that is lost takes one or none."""
    colours, heights, rows, columns = planes.shape
    names = [f"s_C00{c + 1}Z0{z + 1:02}.tif" for c in range(colours) for z in range(heights)]
    space = "; " + "-" * 420 + "\r\n"
    settings = ('[Version Info]\r\nFileVersion="2.1.2.3"\r\n[Axis Parameter Common]\r\nAxisOrder="XYCZ"\r\n' + "".join(
        f'[Axis {index} Parameters Common]\r\nAxisCode="{code}"\r\nMaxSize={size}\r\n' for index, (code, size) in enumerate(
            [("X", columns), ("Y", rows), ("C", colours), ("Z", heights), ("T", 0), ("A", 0), ("L", 0), ("P", 0)])) + "".join(
        f'[Channel {index + 1} Parameters]\r\nCH Name="CHS{index + 1}"\r\nDyeName="{dye}"\r\n' for index, dye in enumerate(("DAPI", "EGFP", "Cy5")[:colours])) + space * 10)
    text = "[OibSaveInfo]\r\nVersion=2.0.0.0\r\nName=COFAImages\r\nMainFileName=Stream00000\r\nStream00000=a.oif\r\nStorage00001=a.oif.files\r\n" + space * (6 if turned else 1) + "".join(
        f"Stream{index + 1:05}=Storage00001/{name}\r\n{'' if turned else space}" for index, name in enumerate(names))
    streams = []
    for index, plane in enumerate(planes.reshape(-1, rows, columns)):
        tifffile.imwrite(into := io.BytesIO(), plane, metadata=None)
        streams.append((f"Stream{index + 1:05}", into.getvalue()))
    streams += [("Stream00000", settings.encode("utf-16")), ("OibInfo.txt", text.encode("utf-16"))]
    free, ends, side = 0xFFFFFFFF, 0xFFFFFFFE, 512
    listed = -(-(len(streams) + 1) // 4)  # sectors of the list of the streams
    body = listed + sum(-(-len(content) // side) for _, content in streams)
    tables = next(count for count in range(1, 100) if (count + body) <= count * side // 4)  # that say what follows each sector
    follows, sectors, starts = [0xFFFFFFFD] * tables + [*range(tables + 1, tables + listed), ends], [], []
    for name, content in streams:
        assert len(content) >= 4096, name
        count, first = -(-len(content) // side), len(follows)
        order = list(range(count))
        if name == "OibInfo.txt" and turned:
            middle = content.index(names[len(names) // 2].encode("utf-16-le")) // side
            order[middle], order[-1] = order[-1], order[middle]
        follows += [0] * count
        for index in range(count):
            follows[first + order[index]] = first + order[index + 1] if index + 1 < count else ends
        sectors += [content[order.index(place) * side:(order.index(place) + 1) * side].ljust(side, b"\0") for place in range(count)]
        starts.append(first + order[0])

    def entry(name, kind, start, size, right=free, child=free):
        written = name.encode("utf-16-le")
        return struct.pack("<64sHBB3I16sIQQIQ", written, len(written) + 2, kind, 1, free, right, child, bytes(16), 0, 0, 0, start, size)
    entries = entry("Root Entry", 5, ends, 0, child=1) + b"".join(
        entry(name, 2, starts[index], len(content), right=index + 2 if index + 1 < len(streams) else free) for index, (name, content) in enumerate(streams))
    head = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + struct.pack("<16sHHHHHHIIIIIIIIII", bytes(16), 0x3E, 3, 0xFFFE, 9, 6, 0, 0, 0, tables, tables, 0, 4096, ends, 0, ends, 0)
    path.write_bytes(head + struct.pack("<109I", *range(tables), *[free] * (109 - tables)) + struct.pack(f"<{tables * side // 4}I", *follows, *[free] * (tables * side // 4 - len(follows)))
                     + entries.ljust(listed * side, b"\0") + b"".join(sectors))


@pytest.mark.parametrize("ending", ["taken away", "zeros"])
@pytest.mark.parametrize("form", ["the end of the text", "a part in the middle"])
def test_an_olympus_file_that_lost_some_names_says_how_many_planes_it_had(tmp_path, form, ending):
    """The text that names its planes lies last. Those that it names are of their own colour and height, and the settings say how many
    there are of each. When a part in its middle is lost, the begin of one line and the end of another are no name."""
    turned = form == "a part in the middle"
    planes = numbers(2, 12 if turned else 3, 50, 60)
    olympus(tmp_path / "a.oib", planes, turned)
    whole, many = (tmp_path / "a.oib").read_bytes(), planes.shape[0] * planes.shape[1]
    with open_images(tmp_path / "a.oib") as file:
        assert not file.cut and np.array_equal(every_plane(file, file.pictures[0])[:, :, 0], planes)
    for sectors in (1,) if turned else (1, 2, 4, 6, 8):
        lost = 512 * sectors
        (tmp_path / "b.oib").write_bytes(whole[:-lost] + (bytes(lost) if ending == "zeros" else b""))
        with open_images(tmp_path / "b.oib") as file:
            picture, came = file.pictures[0], 0
            assert len(file.pictures) == 1 and sizes(picture) == (2, planes.shape[1], 1, 50, 60) and [channel.dye for channel in picture.channels] == ["DAPI", "EGFP"]
            for c, z in np.ndindex(*planes.shape[:2]):
                try:
                    assert np.array_equal(file.plane(picture, c=c, z=z), planes[c, z]), (sectors, c, z)
                    came += 1
                except CutOff:
                    pass
            assert 0 < came <= many and file.cut is (came < many), sectors
    assert came < many


def test_an_olympus_file_that_ends_anywhere_gives_every_plane_that_is_whole(tmp_path):
    """Its names are lost first, then its settings, and then plane after plane. A plane whose name alone is lost is missing at its
    place. When all of them are, the planes come in their order, and nobody says what they are."""
    draw, planes, seen = random.Random(20261226), numbers(2, 5, 50, 60), Counter()
    olympus(tmp_path / "a.oib", planes)
    whole, flat = (tmp_path / "a.oib").read_bytes(), planes.reshape(-1, 50, 60)
    ends, name = [whole.index(plane.tobytes()) + plane.nbytes for plane in flat], "s_C001Z001.tif\r".encode("utf-16-le")
    names = whole.index(name) + len(name)
    for turn in range(90):
        left = whole[:draw.choice([draw.randrange(4000, len(whole)), draw.randrange(ends[-1], len(whole)), draw.choice(ends) + draw.choice([-1, 0, 1])])]
        zeros = turn % 3 == 0
        (tmp_path / "b.oib").write_bytes(left.ljust(len(whole), b"\0") if zeros else left)
        there = [end <= len(left.rstrip(b"\0") if zeros else left) for end in ends]
        if not any(there):
            assert refused(tmp_path / "b.oib") == "cut_off"
            continue
        with open_images(tmp_path / "b.oib") as file:
            picture = file.pictures[0]
            named, stains = not picture.unnamed and picture.planes > 1, {channel.dye for channel in picture.channels}
            assert len(file.pictures) == 1 and stains <= {"DAPI", "EGFP", None} and (named or stains == {None})
            came = 0
            for c, z in np.ndindex(picture.sizes["C"], picture.sizes["Z"]):
                index = c * 5 + z if named else z
                with suppress(CutOff):
                    assert np.array_equal(file.plane(picture, c=c, z=z), flat[index]), (turn, c, z)
                    assert there[index]
                    came += 1
            assert named is (len(left) >= names) or sum(there) == 1, turn
            assert 0 < came <= 10 and stains == {"DAPI", "EGFP"} and file.cut is (came < 10) if named else came == sum(there) and file.cut, turn
            seen[named, came == 10] += 1
    assert min(seen.values()) > 2 and len(seen) == 4, seen


def test_a_damaged_length_in_an_olympus_file_takes_no_memory(tmp_path):
    planes = numbers(2, 3, 50, 60)
    olympus(tmp_path / "a.oib", planes)
    content = bytearray((tmp_path / "a.oib").read_bytes())
    struct.pack_into("<I", content, content.index("OibInfo.txt".encode("utf-16-le")) + 120, 2_000_000_000)
    (tmp_path / "a.oib").write_bytes(content)
    start_tracing()
    try:
        with open_images(tmp_path / "a.oib") as file:
            assert np.array_equal(every_plane(file, file.pictures[0])[:, :, 0], planes)
        assert tracemalloc.get_traced_memory()[1] < 100_000_000
    finally:
        tracemalloc.stop()


def test_an_olympus_file_whose_small_sectors_follow_themselves_is_told_at_once(general, tmp_path):  # noqa: F811
    """They hold the names of the planes. When the table that says what follows them was never written, the planes are there without."""
    whole = (FORMATS / "spleen.oib").read_bytes()
    table = (1 + struct.unpack_from("<I", whole, 60)[0]) * (1 << whole[30])
    for name, entries in (("ring", range(128)), ("unwritten", [0] * 128)):
        (tmp_path / f"{name}.oib").write_bytes(whole[:table] + struct.pack("<128I", *entries) + whole[table + 512:])
    begun = time.monotonic()
    with pytest.raises(NoPicture) as said, open_images(tmp_path / "ring.oib"):
        pass
    assert said.value.why == "damaged" and still_held(tmp_path) == []
    with open_images(FORMATS / "spleen.oib") as right, open_images(tmp_path / "unwritten.oib") as file:
        assert file.cut and file.pictures[0].unnamed == "Z" and [channel.dye for channel in file.pictures[0].channels] == [None]
        assert all(np.array_equal(file.plane(file.pictures[0], z=index), right.plane(right.pictures[0], c=index)) for index in range(2))
    assert time.monotonic() - begun < 10


def test_a_picture_of_which_some_tiles_are_lost_is_not_whole(tmp_path):
    """The library would leave their place black. Which tiles there are stands in a list at the end, and how many in the settings."""
    whole = rewritten(FORMATS / "chchd10.czi", tmp_path / "a.czi", ("<SizeC>2</SizeC>", "<SizeC>2</SizeC><SizeM>3</SizeM>"))
    with open_images(whole) as file:
        assert file.plane(file.pictures[0]).any() and file.absent == ("a(1).czi", "a(2).czi")
    content = bytearray(whole.read_bytes())
    struct.pack_into("<q", content, 32 + 52, len(content) + 1000)  # the list lies behind the end
    whole.write_bytes(content)
    assert refused(whole) == "cut_off"
    # Of several scenes only the one in which the file breaks off is doubtful: here the second colour becomes a scene of its own.
    with open_images(FORMATS / "chchd10.czi") as file:
        places, planes = sorted(entry.file_position for entry in file._file.filtered_subblock_directory), every_plane(file, file.pictures[0])[:, 0, 0]
    for scene, place in enumerate(places):
        view, colour = (content.index(axis + bytes(3), place + 80, place + 400) for axis in (b"V", b"C"))  # behind the head of the image
        content[view:view + 8], content[colour + 4:colour + 8] = struct.pack("<4si", b"S", scene), struct.pack("<i", 0)
    whole.write_bytes(content)
    with open_images(whole) as file:
        assert file.cut and len(file.pictures) == 2 and any(np.array_equal(file.plane(file.pictures[0]), plane) for plane in planes)
        with pytest.raises(CutOff):
            file.plane(file.pictures[1])


@needs_fiji
@pytest.mark.parametrize("ending", ["jp2", "j2k"])
def test_what_one_reader_cannot_unpack_is_left_to_the_next(general, tmp_path, ending):  # noqa: F811
    """The general one knows JPEG 2000, and lacks the part that unpacks it: that says nothing about the end of the file."""
    values = numbers(40, 50, top=65536)
    (tmp_path / f"a.{ending}").write_bytes(imagecodecs.jpeg2k_encode(values, level=0, codecformat=ending, reversible=True))
    with open_images(tmp_path / f"a.{ending}") as file:
        assert np.array_equal(file.plane(file.pictures[0]), values) and not file.cut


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
        file = reading._General(tmp_path / "a.tif", tmp_path)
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


@pytest.mark.parametrize("marked", [True, False], ids=["with marks", "without marks"])
def test_files_that_were_all_put_into_one_folder(tmp_path, marked):
    """By their marks they are found. Without marks nothing tells them from files of another day that somebody put there."""
    names = ["C:\\data\\DAPI\\a0.ome.tif", "C:\\data\\GFP\\b0.ome.tif", "C:\\data\\DAPI\\a1.ome.tif", "C:\\data\\GFP\\b1.ome.tif"]
    written(tmp_path / "all", [name.rpartition("\\")[2] for name in names], names, [f"urn:uuid:{index}" if marked else "" for index in range(4)], [100, 200, 101, 201])
    right = {(0, 0): 100, (1, 0): 200, (0, 1): 101, (1, 1): 201}
    found, absent, _ = came_out(tmp_path / "all/b1.ome.tif", tmp_path)
    assert (found, absent) == ((right, ()) if marked else ({**dict.fromkeys(right), (1, 0): 200, (1, 1): 201}, tuple(sorted(name for name in names if "DAPI" in name))))


@pytest.mark.parametrize("marked", ["by nobody", "only in the record", "everywhere"])
@pytest.mark.parametrize("form", ["a record beside plain files", "files with the record"])
def test_a_missing_file_is_not_replaced_by_that_of_another_plate(tmp_path, form, marked):
    """Two plates of the same folders and names, of which one lacks a file, or all but its record."""
    if form == "a record beside plain files":
        for plate, value in (("plate1", 1000), ("plate2", 2000)):
            texts = []
            for well, more in (("A1", 0), ("A2", 100)):
                (tmp_path / plate / well).mkdir(parents=True)
                names = [f"{well}/a_C{colour}.tif" for colour in range(2)]
                for colour, name in enumerate(names):
                    tifffile.imwrite(tmp_path / plate / name, np.full((12, 14), value + more + colour, np.uint16), metadata=None)
                texts.append(record(names, [f"urn:uuid:{plate}{well}{colour}" if marked != "by nobody" else "" for colour in range(2)], f"urn:uuid:{plate}").decode())
            images = [text[text.index("<Image"):text.index("</OME>")].replace(":0", f":{number}") for number, text in enumerate(texts)]
            (tmp_path / plate / "set.companion.ome").write_text(texts[0][:texts[0].index("<Image")] + "".join(images) + "</OME>")
        (tmp_path / "plate1/A2/a_C1.tif").unlink()

        def values(plate):
            with open_images(tmp_path / plate / "set.companion.ome", within=tmp_path) as file:
                found = []
                for picture in file.pictures:
                    for colour in range(2):
                        try:
                            found.append(int(file.plane(picture, c=colour)[0, 0]))
                        except MissingPlane:
                            found.append(None)
                return found, file.absent
        assert values("plate1") == ([1000, 1001, 1100, None], ("A2/a_C1.tif",)) and values("plate2") == ([2000, 2001, 2100, 2101], ())
        for well in ("A1", "A2"):
            shutil.rmtree(tmp_path / "plate1" / well)
        with pytest.raises(NoPicture) as said, open_images(tmp_path / "plate1/set.companion.ome", within=tmp_path):
            pass
        assert said.value.why == "companions_missing" and len(said.value.absent) == 4
    else:
        names = ["a_C0.ome.tif", "a_C1.ome.tif"]
        for day, value in (("day1", 100), ("day2", 200)):
            marks = [f"urn:uuid:{day}{colour}" if marked != "by nobody" else "" for colour in range(2)]
            for colour, name in enumerate(names):
                (tmp_path / day / "Pos0").mkdir(parents=True, exist_ok=True)
                tifffile.imwrite(tmp_path / day / "Pos0" / name, np.full((12, 14), value + colour, np.uint16), metadata=None,
                                 description=record(names, marks, marks[colour] if marked == "everywhere" else ""))
        (tmp_path / "day1/Pos0/a_C1.ome.tif").unlink()
        assert came_out(tmp_path / "day1/Pos0/a_C0.ome.tif", tmp_path)[:2] == ({(0, 0): 100, (1, 0): None}, ("a_C1.ome.tif",))


@pytest.mark.parametrize("own", ["that of the first", "one of the whole set"])
def test_a_text_that_all_files_of_a_set_hold(tmp_path, own):
    """Some programs write the same text into each file. The mark in it is then none of the file."""
    names, marks = [f"DAPI/z{index}.ome.tif" for index in range(3)], [f"urn:uuid:{index}" for index in range(3)]
    for index, name in enumerate(names):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        tifffile.imwrite(tmp_path / name, np.full((12, 14), 100 + index, np.uint16), metadata=None,
                         description=record(names, marks, marks[0] if own == "that of the first" else "urn:uuid:set", 3))
    for name in names:
        assert came_out(tmp_path / name, tmp_path)[:2] == ({(0, 0): 100, (1, 0): 101, (2, 0): 102}, ())
    if own == "that of the first":  # but a copy of the first one in the place of another is no other colour
        shutil.copyfile(tmp_path / names[0], tmp_path / names[2])
        assert came_out(tmp_path / names[1], tmp_path)[:2] == ({(0, 0): 100, (1, 0): 101, (2, 0): None}, (names[2],))
        (tmp_path / names[0]).unlink()  # and without the first one nobody can tell
        found, absent, _ = came_out(tmp_path / names[1], tmp_path)
        assert names[0] in absent and set(found.values()) <= {101, None}


def test_a_single_file_is_what_its_record_speaks_of(tmp_path):
    """Whatever name and mark it has for it: some programs give the file a new mark and leave the old one in the record."""
    number = iter(range(6))  # its planes lie one behind the other
    text = re.sub(r'IFD="0"', lambda _: f'IFD="{next(number)}"', record(["cells.ome.tif"] * 6, ["urn:uuid:B"] * 6, "urn:uuid:A").decode())
    for name in ("cells.ome.tif", "WT.ome.tif"):
        with tifffile.TiffWriter(tmp_path / name) as out:
            for number in range(6):
                out.write(np.full((12, 14), number, np.uint16), contiguous=False, metadata=None, photometric="minisblack", description=text if number == 0 else None)
        assert came_out(tmp_path / name, tmp_path) == ({(number % 2, number // 2): number for number in range(6)}, (), "")


def test_a_file_whose_mark_is_another_one_is_another_file(tmp_path):
    """Also when it lies where the name says, and when it is the one that was opened."""
    names, marks = ["a.ome.tif", "b.ome.tif"], ["urn:uuid:A", "urn:uuid:B"]
    written(tmp_path, names, names, marks, [100, 200])
    tifffile.imwrite(tmp_path / "b.ome.tif", np.full((12, 14), 999, np.uint16), metadata=None, description=record(names, ["urn:uuid:C", "urn:uuid:D"], "urn:uuid:D"))
    assert came_out(tmp_path / "a.ome.tif", tmp_path)[:2] == ({(0, 0): 100, (1, 0): None}, ("b.ome.tif",))
    # The right one lies in another folder.
    written(tmp_path / "copy", names, names, marks, [100, 200])
    assert came_out(tmp_path / "a.ome.tif", tmp_path)[:2] == ({(0, 0): 100, (1, 0): 200}, ())
    # The record of a renamed copy means the first one as long as that is there, and then the copy: it has the mark.
    (tmp_path / "copy/a.ome.tif").unlink()
    for name in ("a.ome.tif", "a - Copy.ome.tif"):
        if name != "a.ome.tif":
            shutil.copyfile(tmp_path / "a.ome.tif", tmp_path / name)
        with open_images(tmp_path / name) as file:
            others = {Path(one).relative_to(tmp_path).as_posix() for one in file.files}
            assert others == {"copy/b.ome.tif", *({"a.ome.tif"} if name != "a.ome.tif" else ())} and not file.absent
    (tmp_path / "a.ome.tif").rename(tmp_path / "kept")
    for name in ("a - Copy.ome.tif", "copy/b.ome.tif"):
        expected = {(0, 0): 100, (1, 0): 200} if name[0] == "a" else {(0, 0): None, (1, 0): 200}  # which looks for renamed files only beside it
        assert came_out(tmp_path / name, tmp_path)[0] == expected
    (tmp_path / "kept").rename(tmp_path / "a.ome.tif")
    (tmp_path / "a - Copy.ome.tif").unlink()
    shutil.rmtree(tmp_path / "copy")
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


# --- 3. An axis keeps its meaning ---

HEIGHTS = '\r\n[Axis 3 Parameters Common]\r\nAxisCode="Z"\r\nInterval=500'


@pytest.mark.parametrize("form", ["OIF", "LSM", "OME"])
def test_the_rows_of_an_upright_section_are_the_heights_of_one_picture(tmp_path, form):
    """They are no stack, whose planes would be put together: each of them is a row of the picture that a researcher sees."""
    if form == "OIF":
        right = numbers(2, 30, 16)
        path, size = fluoview(tmp_path / "section.oif", "XZC", {f"s_C00{index + 1}.tif": one for index, one in enumerate(right)}, HEIGHTS), (.05, .5)
    elif form == "LSM":  # its head says how a line was moved, and how many of them there are along each axis
        with open_images(FORMATS / "septin.lsm") as file:
            right, size = every_plane(file, file.pictures[0])[:, 0, 0], (pytest.approx(.195684, rel=1e-5), .5)
        path, content = tmp_path / "section.lsm", bytearray((FORMATS / "septin.lsm").read_bytes())
        with tifffile.TiffFile(FORMATS / "septin.lsm") as tif:
            head = tif.pages[0].tags[34412].valueoffset
        struct.pack_into("<2i", content, head + 12, 1, 512)  # of Y and Z
        struct.pack_into("<d", content, head + 56, .5e-6)
        struct.pack_into("<H", content, head + 88, 1)
        path.write_bytes(content)
    else:
        right, size = numbers(1, 30, 12), (.2, .5)
        path = described(tmp_path / "a.ome.tif", pixels({"Z": 30, "Y": 1}, more='PhysicalSizeX="0.2" PhysicalSizeY="0.2" PhysicalSizeZ="0.5"'), right[0][:, None])
    with open_images(path) as file:
        picture = file.pictures[0]
        assert sizes(picture) == (len(right), 1, 1, *right.shape[1:]) and picture.upright and picture.pixel_size_um == size and picture.z_step_um is None
        assert np.array_equal(every_plane(file, picture)[:, 0, 0], right)
        seen = viewed(lambda c, z, t: file.plane(picture, c=c, z=z, t=t), picture, ReadingChoice())
        assert not seen.lines and heights_of(seen, None)[1] == [0] and np.array_equal(seen.plane(0, 0, 0), right[0])


def test_the_lines_of_an_lsm_file_are_times(tmp_path):
    """The library puts them all into one page."""
    with open_images(FORMATS / "septin.lsm") as file:
        right = every_plane(file, file.pictures[0])[:, 0, 0]
    content = bytearray((FORMATS / "septin.lsm").read_bytes())
    with tifffile.TiffFile(FORMATS / "septin.lsm") as tif:
        head = tif.pages[0].tags[34412].valueoffset
    struct.pack_into("<i", content, head + 12, 1)
    struct.pack_into("<i", content, head + 24, 512)
    struct.pack_into("<H", content, head + 88, 2)
    (tmp_path / "lines.lsm").write_bytes(content)
    with open_images(tmp_path / "lines.lsm") as file:
        picture = file.pictures[0]
        assert sizes(picture) == (3, 1, 512, 1, 512) and not picture.upright
        assert np.array_equal(np.stack([file.plane(picture, c=1, t=time)[0] for time in range(0, 512, 37)]), right[1][::37])


def leica(path, pixels, axes, colours):
    """The real Leica file whose first picture has other axes: ``axes`` by their numbers (1 X, 2 Y, 3 Z, 4 T, from the inside to the
    outside), each with its length and the way from its first to its last place, and ``colours`` with the bytes at which each begins."""
    content = (FORMATS / "retina.lif").read_bytes()
    length, step = struct.unpack_from("<I", content, 9)[0], 1
    text, described, whole = content[13:13 + 2 * length].decode("utf-16-le"), "", math.prod(count for _, count, _ in axes)
    begins = sorted(place for _, place in colours)
    for number, count, way in axes:
        if len(begins) > 1 and begins[1] == step and begins[1] < whole:  # the colours take turns within this axis
            step *= len(begins)
        described += (f'<DimensionDescription DimID="{number}" NumberOfElements="{count}" Origin="0" Length="{way}" Unit="{"s" if number == 4 else "m"}" BitInc="0" '
                      f'BytesInc="{step}"></DimensionDescription>')
        step *= count
    channels = "".join(f'<ChannelDescription DataType="0" ChannelTag="0" Resolution="8" NameOfMeasuredQuantity="" Min="0" Max="255" Unit="" LUTName="{name[0]}" IsLUTInverted="0" '
                       f'BytesInc="{place}" BitInc="0"><ChannelProperty><Key>DyeName</Key><Value>Leica/{name}</Value></ChannelProperty></ChannelDescription>' for name, place in colours)
    text = re.sub(r"<ImageDescription>.*?</ImageDescription>", f"<ImageDescription><Channels>{channels}</Channels><Dimensions>{described}</Dimensions></ImageDescription>",
                  text, count=1, flags=re.S)
    block = reading._Lif(FORMATS / "retina.lif")
    place = next(iter(block._file.images)).memory_block.offset
    block.close()
    content = content[:place] + pixels.tobytes() + content[place + pixels.nbytes:]
    text = text.encode("utf-16-le")
    path.write_bytes(content[:4] + struct.pack("<IBI", len(text) + 5, 0x2A, len(text) // 2) + text + content[13 + 2 * length:])


@pytest.mark.parametrize("form", ["heights", "heights beside a list of one", "heights at several places", "heights at several times", "moments", "colours line by line"])
def test_the_rows_of_a_leica_scan_are_what_the_file_says(tmp_path, form):
    """Each colour keeps the name of its own stain, a section stands upright with the size of its pixels, and a line that is scanned
    again and again is lines over time."""
    wide, micro = (1, 512, 511 * 2e-7), 1e-6
    axes, colours = {"heights": ([wide, (3, 256, 255 * .5 * micro)], 2), "heights beside a list of one": ([wide, (3, 1, 0), (3, 256, 255 * .5 * micro)], 2),
                     "heights at several places": ([wide, (3, 64, -63 * .5 * micro), (2, 2, 5 * micro)], 2),
                     "heights at several times": ([wide, (3, 64, 63 * .5 * micro), (4, 2, 7)], 2), "moments": ([wide, (4, 256, 255 * .01)], 2),
                     "colours line by line": ([wide, (2, 256, 255 * 2e-7)], 2)}[form]
    shape = [count for _, count, _ in reversed(axes) if count > 1]
    values = numbers(colours, *shape, kind=np.uint8, top=256)
    line = form == "colours line by line"
    leica(tmp_path / "a.lif", values.swapaxes(0, 1) if line else values, axes, [(name, index * (512 if line else values[0].size)) for index, name in enumerate(("DAPI", "EGFP"))])
    with open_images(tmp_path / "a.lif") as file:
        assert isinstance(file, reading._Lif)
        several = 2 if form == "heights at several places" else 1
        pictures, found = file.pictures[:several], []
        for picture in pictures:
            assert [channel.dye for channel in picture.channels] == ["DAPI", "EGFP"] and picture.upright is ("heights" in form)
            if form == "moments":
                assert sizes(picture) == (2, 1, 256, 1, 512) and picture.time_step_s == pytest.approx(.01) and picture.pixel_size_um == pytest.approx((.2, .2))
                view = viewed(lambda c, z, t, picture=picture: file.plane(picture, c=c, z=z, t=t), picture, ReadingChoice())
                assert view.lines and view.sizes["Y"] == 256
                found.append(np.stack([view.plane(c, 0, 0) for c in range(2)]))
            else:
                assert sizes(picture) == (2, 1, 2 if "times" in form else 1, shape[-2], 512) and picture.z_step_um is None
                assert picture.pixel_size_um == pytest.approx((.2, .5) if "heights" in form else (.2, .2))
                found.append(every_plane(file, picture)[:, 0])
    if form == "heights at several places":
        assert np.array_equal(np.stack(found, 1)[:, :, 0], values)
    else:
        assert np.array_equal(found[0].reshape(values.shape), values)


@needs_fiji
def test_the_stains_of_a_leica_file_are_only_told_by_the_file(general, tmp_path):  # noqa: F811
    """The general reader gives them to other colours."""
    file = reading._General(FORMATS / "retina.lif", tmp_path)
    try:
        assert all(channel.dye is None and channel.name in (None, "") for picture in file.pictures for channel in picture.channels)
    finally:
        file.close()
    # What the file no longer has it would paint black.
    content, block = (FORMATS / "retina.lif").read_bytes(), 512 * 512
    for length in (len(content) - 1, len(content) - block, len(content) - block - 60, len(content) - 2 * block, 300_000):
        (tmp_path / "a.lif").write_bytes(content[:length])
        with pytest.raises(CutOff):
            reading._General(tmp_path / "a.lif", tmp_path)


# --- 4. A value stays what it is ---

def luminance(path, light, blue, red, shared, rows=None, side=None, way=1, reference=None):
    """A TIFF of luminance and two differences of colour, of which a block of pixels has one pair."""
    across, down = shared
    high, wide = side or rows or light.shape[0], side or light.shape[1]
    parts = []
    for top in range(0, light.shape[0], high):
        for left in range(0, light.shape[1], wide):
            part = light[top:top + high, left:left + wide]
            part = np.pad(part, ((0, (side or -(-len(part) // down) * down) - len(part)), (0, (side or -(-part.shape[1] // across) * across) - part.shape[1])))
            blocks = part.reshape(len(part) // down, down, -1, across).swapaxes(1, 2)
            pairs = np.zeros((*blocks.shape[:2], 2), np.uint8)
            there = np.stack([blue, red], -1)[top // down:, left // across:][:blocks.shape[0], :blocks.shape[1]]
            pairs[:there.shape[0], :there.shape[1]] = there
            parts.append(np.concatenate([blocks.reshape(*blocks.shape[:2], -1), pairs], -1).tobytes())
    if way == 5:
        parts = [imagecodecs.lzw_encode(part) for part in parts]
    at = 400 + 8 * len(parts)
    places = [at + 48 + 8 + sum(map(len, parts[:index])) for index in range(len(parts))]
    where, long = (324, 325) if side else (273, 279)
    tags = {256: (4, 1, light.shape[1]), 257: (4, 1, light.shape[0]), 258: (3, 3, at + 48), 259: (3, 1, way), 262: (3, 1, 6), 277: (3, 1, 3), 530: (3, 2, across | down << 16),
            where: (4, len(parts), 400 if len(parts) > 1 else places[0]), long: (4, len(parts), 400 + 4 * len(parts) if len(parts) > 1 else len(parts[0])),
            **({322: (4, 1, side), 323: (4, 1, side)} if side else {278: (4, 1, high)}), **({532: (5, 6, at)} if reference else {})}
    head = b"II*\0" + struct.pack("<IH", 8, len(tags)) + b"".join(struct.pack("<HHII", code, *tag) for code, tag in sorted(tags.items())) + bytes(4)
    lists = struct.pack(f"<{len(parts)}I", *places) + struct.pack(f"<{len(parts)}I", *map(len, parts))
    more = b"".join(struct.pack("<2I", one, 1) for one in reference or [0] * 6)
    path.write_bytes(head.ljust(400, b"\0") + lists + more + struct.pack("<4H", 8, 8, 8, 0) + b"".join(parts))
    return path


@pytest.mark.parametrize("shared", [(1, 1), (2, 1), (2, 2), (4, 2)])
@pytest.mark.parametrize("form", [{}, {"rows": 16, "way": 5}, {"side": 32}, {"reference": (16, 235, 128, 240, 128, 240)}], ids=["one strip", "packed strips", "tiles", "with a reference"])
def test_colours_that_are_written_as_luminance(tmp_path, shared, form):
    """They become the red, green and blue that are meant, and what would be less than none or more than all stays at the end."""
    across, down = shared
    light = numbers(50, 70, kind=np.uint8, top=256)
    blue, red = (numbers(-(-50 // down), -(-70 // across), kind=np.uint8, top=256) for _ in range(2))
    luminance(tmp_path / "a.tif", light, blue, red, shared, **form)
    none, full, middle, most = (16, 235, 128, 240) if "reference" in form else (0, 255, 128, 255)
    y = (light.astype(float) - none) * 255 / (full - none)
    cb, cr = ((one.repeat(down, 0).repeat(across, 1)[:50, :70].astype(float) - middle) * 127 / (most - middle) for one in (blue, red))
    r, b = y + 1.402 * cr, y + 1.772 * cb
    right = np.clip(np.stack([r, (y - .299 * r - .114 * b) / .587, b]), 0, 255)
    with open_images(tmp_path / "a.tif") as file:
        picture = file.pictures[0]
        planes = every_plane(file, picture)[:, 0, 0]
        assert picture.colours and np.abs(planes - right).max() <= 1 and planes.dtype == np.uint8


@pytest.mark.parametrize("levels", [(0, 10, 200), range(60, 188), range(200, 3, -2), (200, 7, 90, 13)], ids=["three", "60 to 187", "from bright to dark", "in no order"])
@pytest.mark.parametrize("kind", ["GIF", "PNG", "TIFF"])
def test_greys_that_a_file_only_counts_are_the_values(tmp_path, kind, levels):
    """Many programs keep a table of only those greys that occur, and write for each pixel where in it the grey stands."""
    numbers_, table = RNG.integers(0, len(levels), (50, 60)).astype(np.uint8), np.array(levels, np.uint8)
    numbers_[0, :min(len(levels), 60)], numbers_[1, 0] = range(min(len(levels), 60)), len(levels) - 1
    picture = Image.fromarray(numbers_)
    picture.putpalette(np.repeat(table, 3).tobytes())
    picture.save(path := tmp_path / f"a.{kind.lower()}", **({"optimize": False} if kind == "GIF" else {}))
    with open_images(path) as file:
        first = file.pictures[0]
        assert sizes(first) == (1, 1, 1, 50, 60)
        # The table of a TIFF always has its full length. One that runs down may be there to show large values as dark: that is said.
        doubt = kind == "TIFF" and levels[0] > levels[1] > levels[-1]
        assert np.array_equal(file.plane(first), numbers_ if doubt else table[numbers_]) and first.inverted is doubt


@pytest.mark.parametrize("kind", ["PNG", "TIFF"])
@pytest.mark.parametrize("form", ["more contrast", "a curve", "large values are dark", "large values are dark, and more contrast"])
def test_a_table_of_greys_that_shows_measured_values_leaves_them(tmp_path, kind, form):
    """It is as long as the numbers can be, whatever the largest one is."""
    steps = np.arange(256)
    table = {"more contrast": np.clip(steps * 3 - 40, 0, 255), "a curve": 255 * (steps / 255) ** .5, "large values are dark": 255 - steps,
             "large values are dark, and more contrast": np.clip(255 - steps * 2, 0, 255)}[form].astype(np.uint8)
    values = numbers(50, 60, kind=np.uint8, top=140)
    picture = Image.fromarray(values)
    picture.putpalette(np.repeat(table, 3).tobytes())
    picture.save(path := tmp_path / f"a.{kind.lower()}")
    with open_images(path) as file:
        assert np.array_equal(file.plane(file.pictures[0]), values)


@pytest.mark.parametrize("kind", ["GIF", "PNG", "TIFF"])
def test_the_fixed_colours_of_the_web_are_colours(tmp_path, kind):
    """The numbers of these 216 say nothing about how bright they are."""
    levels = np.array([(red, green, blue) for red in range(0, 256, 51) for green in range(0, 256, 51) for blue in range(0, 256, 51)], np.uint8)
    seen = levels[(np.add.outer(np.arange(60) * 5, np.arange(70) * 3) % 216).astype(np.uint8)]
    Image.fromarray(seen).convert("P", palette=Image.Palette.WEB, dither=Image.Dither.NONE).save(path := tmp_path / f"a.{kind.lower()}")
    with open_images(path) as file:
        assert file.pictures[0].colours and np.array_equal(np.moveaxis(every_plane(file, file.pictures[0])[:, 0, 0], 0, -1), seen)


@pytest.mark.parametrize(("kind", "most", "colours"), [(5, 4095, False), (2, 4095, False), (6, 65535, True), (3, 1000, True), (5, 100, False)])
def test_the_numbers_of_a_plain_map_are_the_values(tmp_path, kind, most, colours):
    """Others spread them over all that fits into a value, or keep 8 bits of 16."""
    values = numbers(30, 40, *([3] if colours else []), top=most + 1)
    body = values.astype(">u2" if most > 255 else "u1").tobytes() if kind > 3 else b"\n".join(b" ".join(str(one).encode() for one in row) for row in values.reshape(30, -1)) + b"\n"
    (tmp_path / "a.pgm").write_bytes(b"P%d\n# made by a camera\n40 30\n%d\n" % (kind, most) + body)
    with open_images(tmp_path / "a.pgm") as file:
        assert np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0], np.moveaxis(np.atleast_3d(values), -1, 0))
    (tmp_path / "b.pgm").write_bytes((tmp_path / "a.pgm").read_bytes()[:-200])
    assert refused(tmp_path / "b.pgm") == "cut_off"


def test_what_a_record_says_of_the_lens_the_steps_and_the_light(tmp_path):
    """As Bio-Formats hands on what Nikon writes: the lens only by its name, and the heights only as places of the focus."""
    planes = "".join(f'<Plane TheC="0" TheZ="{index}" TheT="0" PositionZ="{height}" PositionZUnit="µm" DeltaT="0" DeltaTUnit="s"/>' for index, height in enumerate((3.36, .18, -3.0)))
    xml = pixels({"Z": 3}, planes).replace('SamplesPerPixel="1"/>', 'SamplesPerPixel="1" Name="{}"/>').replace("<Pixels", '<ObjectiveSettings ID="Objective:0"/><Pixels')

    def told(light="DAPI", lens="Apo TIRF 100x Oil DIC N2"):
        text = f'<Instrument ID="Instrument:0"><Objective ID="Objective:0" Model="{lens}"/></Instrument>' + xml.format(light)
        with open_images(described(tmp_path / "a.ome.tif", text, numbers(3, 10, 12))) as file:
            return file.pictures[0]
    assert (told().magnification, told().z_step_um, told().moments_s) == (100, 3.18, ())
    assert told(lens="Apo LWD 25x DIC N2").magnification == 25 and told(lens="C2 CF 160").magnification is None
    names = {"TD": True, "TD1": True, "TLD": True, "T-PMT": True, "ESID": True, "HoffmanModulation": True, "Phase": True, "Phase contrast": True, "Transmitted light": True,
             "S-phase": False, "DAPI": False, "TDP-43": False, "TLD1": False, "BFP": False, "Dicer": False, "at PMT 2": False}
    assert {light: told(light).channels[0].transmitted for light in names} == names


def test_a_record_without_moments_keeps_its_interval(tmp_path):
    """Some programs write 0 for all of them."""
    planes = "".join(f'<Plane TheC="0" TheZ="0" TheT="{index}" DeltaT="0" DeltaTUnit="s"/>' for index in range(5))
    with open_images(described(tmp_path / "a.ome.tif", pixels({"T": 5}, planes, 'TimeIncrement="10" TimeIncrementUnit="s"'), numbers(5, 10, 12))) as file:
        assert (file.pictures[0].time_step_s, file.pictures[0].moments_s) == (10, ())


def still_held(folder):
    """The files below a folder that this process or the general reader has open, or mapped into its memory. Only Linux tells."""
    found, where = set(), str(folder.resolve())
    for number in (os.getpid(), *([reading._general._process.pid] if reading._general else [])):
        process = Path(f"/proc/{number}")
        if process.is_dir():
            found |= {line.split(maxsplit=5)[5] for line in (process / "maps").read_text().splitlines() if where in line}
            for one in (process / "fd").iterdir():
                with suppress(OSError):  # that of the listing itself is gone
                    found.add(os.readlink(one))
    return sorted(name for name in found if where in name)


def is_free_when_closed(folder, path):
    """Windows lets nobody write, move or delete a file that somebody has mapped, and a plane that is a part of its file changes
    with it. ``folder``: holds nothing but the file and those that belong to it."""
    planes = []
    with open_images(path, within=folder) as file:
        for picture in file.pictures:
            for c, z, t in np.ndindex(*(picture.sizes[axis] for axis in "CZT")):
                with suppress(MissingPlane):
                    planes.append(file.plane(picture, c=c, z=z, t=t))
    right = [plane.copy() for plane in planes]
    assert planes
    assert still_held(folder) == []
    assert not any(plane.flags.writeable for plane in planes)
    said, content = [], path.read_bytes()  # what is said about a file that breaks off keeps all that was open then
    for share in (.7, .3, .02):
        (part := folder / f"part{path.suffix}").write_bytes(content[:int(len(content) * share)])
        try:
            with open_images(part, within=folder) as file:
                planes.append(file.plane(file.pictures[0]))
                right.append(planes[-1].copy())
        except (NoPicture, MissingPlane) as problem:
            said.append(problem)
        assert still_held(folder) == [], share
    for one in [one for one in folder.rglob("*") if one.is_file()]:
        one.write_bytes(b"\xa5" * one.stat().st_size)
    assert all(np.array_equal(plane, was) for plane, was in zip(planes, right, strict=True))
    shutil.rmtree(folder)
    assert not folder.exists()


def of_every_kind(folder, kind):
    """A file that is read in a way of its own, by the readers of this package."""
    values, path = numbers(4, 60, 50), folder / "a.tif"
    if kind == "a page for each plane":
        with tifffile.TiffWriter(path, byteorder=">", bigtiff=True) as out:
            for plane in values:
                out.write(plane, contiguous=False, metadata=None, photometric="minisblack")
    elif kind == "all planes in one piece":
        tifffile.imwrite(path, values, imagej=True, metadata={"axes": "ZYX", "spacing": .5, "unit": "um"})
    elif kind == "red, green and blue":
        tifffile.imwrite(path, numbers(60, 50, 3, kind=np.uint8, top=256), metadata=None, photometric="rgb")
    elif kind == "packed tiles":
        tifffile.imwrite(path, values[0], metadata=None, tile=(16, 16), compression="zlib")
    elif kind == "a page that breaks off":
        with tifffile.TiffWriter(path) as out:
            for plane in values:
                out.write(plane, contiguous=False, metadata=None, photometric="minisblack")
        path.write_bytes(path.read_bytes()[:-4000])
    elif kind == "a set":
        names = ["DAPI/z.ome.tif", "GFP/z.ome.tif"]
        written(folder, names, names, ["urn:uuid:0", "urn:uuid:1"], [100, 200])
        path = folder / names[0]
    elif kind == "Micro-Manager":
        for position in (0, 1):
            path = folder / f"run_MMStack_Pos{position}.ome.tif"
            micromanager(path, values.reshape(2, 2, 1, 60, 50), position, 2)
    elif kind == "Olympus, in a folder":
        path = fluoview(folder / "stack.oif", "XYZC", {f"s_C00{c + 1}Z00{z + 1}.tif": numbers(24, 30) for c in range(2) for z in range(2)})
    elif kind in ("BMP", "GIF", "WebP", "TGA"):
        Image.fromarray(numbers(60, 50, kind=np.uint8, top=256)).save(path := folder / f"a.{kind.lower()}")
    elif kind == "JPEG 2000":
        (path := folder / "a.jp2").write_bytes(bytes(imagecodecs.jpeg2k_encode(values[0], level=0, reversible=True)))
    elif kind == "PGM":
        (path := folder / "a.pgm").write_bytes(b"P5\n50 60\n4000\n" + values[0].astype(">u2").tobytes())
    elif kind in ("PNG", "PNG of 16 bits", "JPEG"):
        (path := folder / f"a.{kind[:4].strip().lower()}").write_bytes(saved(kind, numbers(60, 50, kind=np.uint8, top=256)))
    else:
        shutil.copyfile(FORMATS / kind, path := folder / kind)
    return path


@pytest.mark.parametrize("kind", [
    "a page for each plane", "all planes in one piece", "red, green and blue", "packed tiles", "a page that breaks off", "a set", "Micro-Manager", "Olympus, in a folder",
    "septin.lsm", "spleen.oib", "chchd10.czi", "line-scan.czi", "retina.lif", "PNG", "PNG of 16 bits", "JPEG", "JPEG 2000", "PGM", "BMP", "GIF", "WebP", "TGA"])
def test_a_file_is_free_when_it_is_closed(tmp_path, kind):
    """It can be moved, written anew and deleted while its planes are in use, and they stay what they were."""
    (tmp_path / "files").mkdir()
    is_free_when_closed(tmp_path / "files", of_every_kind(tmp_path / "files", kind))


@needs_fiji
def test_a_file_of_the_general_reader_is_free_when_it_is_closed(general, tmp_path):  # noqa: F811
    """Its process goes on, and holds neither the file nor what it had written for this one."""
    (tmp_path / "files").mkdir()
    shutil.copyfile(FORMATS / "hippocampus.nd2", tmp_path / "files/a.nd2")
    is_free_when_closed(tmp_path / "files", tmp_path / "files/a.nd2")


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize("form", ["a page for each plane", "all planes in one piece", "red, green and blue", "packed"])
def test_a_large_plane_lies_in_memory_once(tmp_path, monkeypatch, form, order):
    """Also when the file has its bytes the other way round, and when the next one is read. Before that it is only begun."""
    shape = (2, 3000, 2000, *([3] if form == "red, green and blue" else []))
    planes = np.broadcast_to(smooth(3000, 2000).reshape(3000, 2000, *[1] * (len(shape) - 3)), shape)
    if form == "all planes in one piece":
        tifffile.imwrite(tmp_path / "a.tif", planes, imagej=True, byteorder=order, metadata={"axes": "ZYX", "spacing": .5, "unit": "um"})
    else:
        with tifffile.TiffWriter(tmp_path / "a.tif", byteorder=order) as out:
            for plane in planes:
                out.write(plane, contiguous=False, metadata=None, photometric="rgb" if len(shape) > 3 else "minisblack", compression="zlib" if form == "packed" else None)
    monkeypatch.setattr(reading.ImageFile, "LARGE", 5_000_000)  # bytes; each of these planes has more
    size = planes[0].nbytes
    start_tracing()
    try:
        with open_images(tmp_path / "a.tif") as file:
            picture = file.pictures[0]
            assert tracemalloc.get_traced_memory()[1] < 5_500_000 < size
            for index in (0, 1, 0):
                assert int(file.plane(picture, **{"z" if picture.sizes["Z"] > 1 else "c": index})[-1, -1]) == planes[index].flat[-1]
            assert size < tracemalloc.get_traced_memory()[1] < 1.3 * size
    finally:
        tracemalloc.stop()


@needs_fiji
def test_planes_that_nobody_has_named_are_marked_by_the_general_reader(general, tmp_path):  # noqa: F811
    """It calls the pages of any TIFF times. A record of ImageJ may say that they are."""
    for name, text, unnamed in (("six", None, "Z"), ("film", "ImageJ=1.54p\nimages=6\nframes=6\nfinterval=2\n", "")):
        with tifffile.TiffWriter(tmp_path / f"{name}.tif") as out:
            for index, plane in enumerate(planes := numbers(6, 40, 50, 3, kind=np.uint8, top=256)):
                out.write(plane, contiguous=False, metadata=None, photometric="rgb", description=text if index == 0 else None)
        file = reading._General(tmp_path / f"{name}.tif", tmp_path)
        try:
            picture = file.pictures[0]
            assert picture.unnamed == unnamed and picture.sizes["Z" if unnamed else "T"] == 6
            assert np.array_equal(file.plane(picture, c=2, **{"z" if unnamed else "t": 4}), planes[4, ..., 2])
        finally:
            file.close()


# --- 5. A number counts as far as the file bears it out ---

def turning(content):
    """An OLE file in which a sector of a plane follows itself, by the table that says what follows each of them."""
    sector, table = 1 << content[30], struct.unpack_from("<I", content, 76)[0]
    following = np.frombuffer(bytes(content), "<u4", sector // 4, (table + 1) * sector)
    used = next(index for index in range(100, len(following)) if following[index] == index + 1)
    struct.pack_into("<I", content, (table + 1) * sector + 4 * used, used)
    return content


def hostile(folder, form):
    """Files that hold a plane or a few, and speak of as many as a number can say."""
    path, planes, huge = folder / "a.tif", numbers(3, 10, 12), 10 ** 12
    if form == "ImageJ":
        tifffile.imwrite(path, planes, metadata=None, contiguous=False, photometric="minisblack", description=f"ImageJ=1.54p\nimages={huge}\nslices={huge}\nframes=100000\n")
    elif form == "OME":
        described(path, pixels({"T": huge}).replace("<TiffData/>", f'<TiffData IFD="0" PlaneCount="{huge}"/>'), planes)
    elif form == "OME, an axis within another one":
        more = (f'<StructuredAnnotations><XMLAnnotation ID="A:0" Namespace="openmicroscopy.org/omero/dimension/modulo"><Value><Modulo><ModuloAlongT Type="phase" Start="0" End="{huge}" Step="1"/>'
                "</Modulo></Value></XMLAnnotation></StructuredAnnotations>")
        described(path, pixels({"T": 3}).replace("</Pixels>", '</Pixels><AnnotationRef ID="A:0"/>') + more, planes)
    elif form == "MetaMorph":
        path.write_bytes(tiff([[*page(), (33628, 4, 1, 64), (33629, 5, 2 ** 32 - 1, 64)]], [None], b"\7" * 4000))
    elif form == "pages within a page":
        path.write_bytes(tiff([[*page(), (330, 4, 2 ** 32 - 1, 64)]], [None], struct.pack("<1000I", *range(10 ** 6, 10 ** 6 + 1000)) + b"\7" * 4000))
    elif form == "Micro-Manager":
        path = folder / "run_MMStack_Pos0.ome.tif"
        micromanager(path, planes[None, :, None], 0, 10 ** 9)
    elif form == "NDTiff":
        path = folder / "NDTiffStack.tif"
        starts = micromanager(path, planes[None, :, None], 0, 1, listed=True)
        axes = [json.dumps({"z": place, "time": place}).encode() for place in (0, 1, 2 ** 31 - 2)]
        (folder / "NDTiff.index").write_bytes(b"".join(
            struct.pack("<I", len(one)) + one + struct.pack("<I", len(path.name)) + path.name.encode() + struct.pack("<IiiiiIii", start, 12, 10, 1, 0, 0, 0, 0)
            for one, start in zip(axes, starts, strict=True)))
    elif form == "LSM":
        path, content = folder / "a.lsm", bytearray((FORMATS / "septin.lsm").read_bytes())
        with tifffile.TiffFile(FORMATS / "septin.lsm") as tif:
            struct.pack_into("<i", content, tif.pages[0].tags[34412].valueoffset + 24, 2 ** 31 - 1)  # of times
        path.write_bytes(content)
    elif form == "CZI":
        path = rewritten(FORMATS / "chchd10.czi", folder / "a.czi", ("<SizeC>2</SizeC>", f"<SizeC>2</SizeC><SizeM>{huge}</SizeM>"))
    elif form == "LIF":
        path, content = folder / "a.lif", (FORMATS / "retina.lif").read_bytes()
        length = struct.unpack_from("<I", content, 9)[0]
        text = content[13:13 + 2 * length].decode("utf-16-le")
        text = re.sub(r'(DimID="1" NumberOfElements=")\d+', rf"\g<1>{huge}", text, count=1).encode("utf-16-le")
        path.write_bytes(content[:4] + struct.pack("<IBI", len(text) + 5, 0x2A, len(text) // 2) + text + content[13 + 2 * length:])
    else:
        path = folder / "a.oib"
        path.write_bytes(turning(bytearray((FORMATS / "spleen.oib").read_bytes())))
    return path


@pytest.mark.parametrize("form", ["ImageJ", "OME", "OME, an axis within another one", "MetaMorph", "pages within a page", "Micro-Manager", "NDTiff", "LSM", "CZI", "LIF", "OIB"])
def test_a_number_makes_nobody_count_without_end(tmp_path, form):
    path, begun = hostile(tmp_path, form), time.monotonic()
    start_tracing()
    try:
        if form == "OIB":  # without its table nobody knows which sectors a plane has
            assert refused(path) in ("reader_missing", "damaged")
        elif form == "LIF":
            assert refused(path) == "reader_missing"
        else:
            with open_images(path) as file:
                assert len(file.pictures) < 5 and file.plane(file.pictures[0]).any() and len(file.absent) < 100
                assert form in ("CZI", "LSM") or file.pictures[0].planes < 100_000
        assert tracemalloc.get_traced_memory()[1] < 200_000_000
    finally:
        tracemalloc.stop()
    assert time.monotonic() - begun < 30


@needs_fiji
def test_a_reader_that_is_stopped_is_asked_once_more(general, tmp_path):  # noqa: F811
    """As by a system whose memory ends: the plane is there all the same, and nothing of the reader is left."""
    values = numbers(300, 400, 6, kind=np.uint8, top=256)
    nikon(tmp_path / "a.nd2", values)
    with open_images(tmp_path / "a.nd2") as file:
        first = file.plane(file.pictures[0]).copy()
        for _ in range(2):
            stopped = reading.general_reader()
            (stopped.scratch / "library").mkdir()
            (stopped.scratch / "library/unpacked.so").write_bytes(b"part of a library")
            asked = stopped.ask

            def ask(stopped=stopped, asked=asked, **request):
                stopped._process.kill()  # in the middle of the question
                return asked(**request)
            stopped.ask = ask
            file._kept = reading.NOTHING_READ
            assert np.array_equal(file.plane(file.pictures[0]), first)
            assert reading.general_reader() is not stopped and not stopped.scratch.exists()
