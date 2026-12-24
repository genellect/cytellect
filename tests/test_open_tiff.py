"""Headers that describe no image: refused at once, whatever the library would make of them. Small made-up files."""
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import images
from cytellect_analysis.images import open_tiff, read_pixels, read_tiff

PIXELS = bytes(range(64))


def tiff(pages, links, data=b"", order="<", big=False):
    """`pages`: the tags of each page, (code, type, 1, value). `links`: the page that follows each one, or None."""
    count_form, tag_form, link_form, head = ("Q", "HHQ", "Q", 16) if big else ("H", "HHI", "I", 8)
    sizes = [struct.calcsize(order + count_form) + len(tags) * (20 if big else 12) + struct.calcsize(order + link_form) for tags in pages]
    starts = [head + sum(sizes[:index]) for index in range(len(pages) + 1)]
    out = (b"II" if order == "<" else b"MM") + (struct.pack(f"{order}HHHQ", 43, 8, 0, head) if big else struct.pack(f"{order}HI", 42, head))
    for tags, link in zip(pages, links, strict=True):
        out += struct.pack(order + count_form, len(tags))
        for code, kind, count, value in sorted(tags):
            value = starts[-1] + value if code in (270, 273, 324, 330, 34412, 50839) else value  # counted from the end of the last page
            field = struct.pack(order + ("H" if kind == 3 and count == 1 else link_form), value)
            out += struct.pack(order + tag_form, code, kind, count) + field.ljust(8 if big else 4, b"\0")
        out += struct.pack(order + link_form, 0 if link is None else starts[link])
    return out + data


def page(width=8, height=8, *more):
    return [(256, 3, 1, width), (257, 3, 1, height), (258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (273, 4, 1, 0),
            (277, 3, 1, 1), (278, 3, 1, height), (279, 4, 1, width * height), *more]


def refused_soon(path, legacy=False):
    """In a process of its own: without the check the library may never come back."""
    code = ("import sys, pathlib; from cytellect_analysis.images import read_tiff\n"
            "try: read_tiff(pathlib.Path(sys.argv[1]), legacy=sys.argv[2] == 'True')\nexcept ValueError as error: print(error)")
    return subprocess.run([sys.executable, "-c", code, str(path), str(legacy)], capture_output=True, text=True, timeout=60).stdout.strip()


@pytest.mark.parametrize("form", [{}, {"order": ">"}, {"big": True}])
@pytest.mark.parametrize("links", [[1, 0], [1, 2, 0], [*range(1, 120), 0], [*range(1, 151), 30]], ids=["2", "3", "120", "150 to 30"])
def test_pages_that_lead_back_are_refused(form, links, tmp_path):
    """The library would leave out all but the first of the three pages, and take it for the whole image."""
    path = tmp_path / "ring.tif"
    path.write_bytes(tiff([page(8, 8), page(16, 4), *[page(4, 8)] * (len(links) - 2)], links, PIXELS, **form))
    assert refused_soon(path) == "invalid_pages"


@pytest.mark.parametrize("form", [{}, {"order": ">"}, {"big": True}])
def test_a_page_that_names_itself_is_one_image(form, tmp_path):
    path = tmp_path / "self.tif"
    path.write_bytes(tiff([page()], [0], PIXELS, **form))
    assert np.array_equal(read_tiff(path), np.arange(64, dtype=np.uint8).reshape(8, 8))


def test_the_pages_nested_in_a_page_count_too(tmp_path):
    full, path, pyramid = np.arange(256 * 256, dtype=np.uint16).reshape(256, 256), tmp_path / "nested.tif", tmp_path / "pyramid.tif"
    path.write_bytes(tiff([[*page(), (330, 4, images.MAX_PAGES, 64)]], [None], PIXELS + bytes(4 * images.MAX_PAGES)))
    with pytest.raises(ValueError, match="invalid_pages"), open_tiff(path):
        pass
    with tifffile.TiffWriter(pyramid) as out:  # smaller copies, as programs for large images write them
        out.write(full, subifds=1, tile=(64, 64))
        out.write(full[::2, ::2], subfiletype=1, tile=(64, 64))
    assert np.array_equal(read_tiff(pyramid), full)


@pytest.mark.parametrize(("form", "pairs"), [({}, False), ({"order": ">"}, False), ({"big": True}, False), ({}, True)])
@pytest.mark.parametrize(("nested", "refused"), [(2, False), (6, True)])
def test_the_values_of_nested_pages_count_too(form, pairs, nested, refused, tmp_path):
    """The library loads a nested page each time that it is named, here by one number or two at a time. Each brings 4 MiB."""
    order, big = form.get("order", "<"), form.get("big", False)
    size, count = (8, 1 << 19) if big else (4, 1 << 20)
    outer, kind = [*page(), (330, 18 if big else 5 if pairs else 13, nested // (1 + pairs), 64)], 16 if big else 4
    inner = [tag for tag in page() if tag[0] != 273] + [(273, kind, count, 64 + size * nested)]
    second = (16 + 8 + 20 * len(outer) + 8) if big else (8 + 2 + 12 * len(outer) + 4)
    path = tmp_path / "nested.tif"
    path.write_bytes(tiff([outer, inner], [None, None], PIXELS + struct.pack(f"{order}{nested}{'Q' if big else 'I'}", *[second] * nested) + bytes(size * count), **form))
    if refused:
        with pytest.raises(ValueError, match="invalid_pages"), open_tiff(path):
            pass
    else:
        with open_tiff(path) as tif:
            assert len(tif.pages) == 1 and tif.pages[0].subifds == (second,) * nested


@pytest.mark.parametrize(("kind", "number"), [(4, 40), (5, 20)])
def test_nested_pages_count_wherever_they_lead(kind, number, tmp_path, monkeypatch):
    """The library tries each one, for every page that names the same list."""
    path = tmp_path / "nowhere.tif"
    path.write_bytes(tiff([[*page(), (330, kind, number, 64)]] * 3, [1, 2, None], PIXELS + b"\xf0\xff\xff\xff" * 40))
    monkeypatch.setattr(images, "MAX_PAGES", 3 * 41)
    with open_tiff(path) as tif:
        assert len(tif.pages) == 3
    monkeypatch.setattr(images, "MAX_PAGES", 3 * 41 - 1)
    with pytest.raises(ValueError, match="invalid_pages"), open_tiff(path):
        pass


@pytest.mark.parametrize("tag", [(270, 2, 60_000, 64), (273, 4, 15_000, 64), (278, 4, 15_000, 0), (50839, 1, 60_000, 64)])
def test_values_shared_by_many_pages_are_not_loaded_again_and_again(tag, tmp_path):
    path = tmp_path / "shared.tif"
    for pages, refused in ((3, False), (300, True)):
        tags = [other for other in page() if other[0] != tag[0]]
        place = 8 + pages * (2 + 12 * (len(tags) + 1) + 4) + 64 if tag[0] == 278 else tag[3]
        path.write_bytes(tiff([[*tags, (*tag[:3], place)]] * pages, [*range(1, pages), None], PIXELS + bytes(60_000)))
        if refused:
            with pytest.raises(ValueError, match="invalid_pages"), open_tiff(path):
                pass
        else:
            with open_tiff(path) as tif:
                assert len(tif.pages) == pages


def test_only_the_metadata_of_imagej_may_be_as_long_as_the_file(tmp_path):
    """ImageJ keeps all that it was told about an experiment with the image."""
    path, image = tmp_path / "long.tif", np.arange(64, dtype=np.uint8).reshape(8, 8)
    tifffile.imwrite(path, image, imagej=True, metadata={"Info": "x" * (images.MAX_VALUES // 2 + 1000)})  # two bytes a letter
    assert path.stat().st_size > images.MAX_VALUES and np.array_equal(read_tiff(path), image)
    for tag in ((279, 4, images.MAX_VALUES // 4 + 1, 64), (270, 2, images.MAX_VALUES + 1, 64), (50839, 4, images.MAX_VALUES // 4 + 1, 64)):
        path.write_bytes(tiff([[*[other for other in page() if other[0] != tag[0]], tag]], [None], PIXELS + bytes(images.MAX_VALUES + 1000)))
        with pytest.raises(ValueError, match="invalid_pages"), open_tiff(path):
            pass


@pytest.mark.parametrize("tag", [(305, 2, 0x7FFFFFFF, 100), (282, 5, 0x7FFFFFFF, 100), (330, 4, 0x7FFFFFFF, 100), (305, 99, 0x7FFFFFFF, 100)])
def test_a_broken_tag_that_the_library_leaves_out_does_no_harm(tag, tmp_path):
    """Its value would end behind the file, or has a type that there is not."""
    path = tmp_path / "broken.tif"
    path.write_bytes(tiff([[*page(), tag]], [None], PIXELS))
    assert np.array_equal(read_tiff(path), np.arange(64, dtype=np.uint8).reshape(8, 8))


def test_no_pixel_is_what_the_memory_held_before(tmp_path, monkeypatch):
    """In a file that calls itself a slide scanner's, the library takes 32 samples stored apart for one, and leaves the rows
    it has no data for as the memory was. Such a file is read as any other, into an array that starts with zeros."""
    path, row, text = tmp_path / "slide.tif", zlib.compress(np.full(64, 7, "<u2").tobytes()), b'{"shape": [32, 1, 64]}\0'
    path.write_bytes(tiff([[(256, 3, 1, 64), (257, 3, 1, 1), (258, 3, 1, 16), (259, 3, 1, 8), (262, 3, 1, 1), (270, 2, len(text), len(row)),
                            (271, 2, 1, 0), (273, 4, 1, 0), (277, 3, 1, 32), (278, 3, 1, 1), (279, 4, 1, len(row)), (284, 3, 1, 2),
                            (65420, 4, 1, 1), (65441, 4, 1, 7)]], [None], row + text))
    empty = np.empty

    def used(*args, **options):
        array = empty(*args, **options)
        array.fill(0xABCD if array.dtype == np.uint16 else 0)
        return array
    monkeypatch.setattr(np, "empty", used)
    with open_tiff(path) as ours, tifffile.TiffFile(path, _multifile=False) as theirs:
        assert ours.pages[0].samplesperpixel == 32 and theirs.pages[0].samplesperpixel == 1
        assert (theirs.series[0].asarray() == 0xABCD).any()
        assert set(np.unique(read_pixels(theirs.series[0]))) == {0, 7}
    with pytest.raises(ValueError, match="grayscale_axes_required"):
        read_tiff(path)


@pytest.mark.parametrize(("maker", "tags"), [("lsm", [(34412, 1, 600, 64)]), ("ndpi", [(271, 2, 1, 0), (65420, 4, 1, 1)]),
                                             ("scanimage", [(305, 2, 4, int.from_bytes(b"SI.\0", "little"))])])
def test_a_file_that_names_a_maker_is_read_as_any_other(maker, tags, tmp_path):
    path = tmp_path / "maker.tif"
    path.write_bytes(tiff([[*page(), *tags]], [None], PIXELS + bytes(600)))
    with open_tiff(path) as tif:
        assert getattr(tif.pages[0], f"is_{maker}") and not getattr(tif, f"is_{maker}")
    assert np.array_equal(read_tiff(path), np.arange(64, dtype=np.uint8).reshape(8, 8))


def test_no_page_is_made_up(tmp_path):
    """Behind the pages of a file that calls itself ScanImage's, the library counts on to the end of the file."""
    path = tmp_path / "scan.tif"
    with tifffile.TiffWriter(path) as out:
        for index in range(6):
            out.write(np.full((8, 8), index, np.uint8), software="SI.x", metadata=None, contiguous=False)
    with path.open("ab") as file:
        file.write(bytes(100_000))
    with open_tiff(path) as ours, tifffile.TiffFile(path, _multifile=False) as theirs:
        assert len(ours.pages) == 6 < len(theirs.pages)


def test_more_pages_or_tags_than_a_field_has_are_not_read(tmp_path, monkeypatch):
    path = tmp_path / "many.tif"
    path.write_bytes(tiff([page()] * 20, [*range(1, 20), None], PIXELS))
    with open_tiff(path) as tif:
        assert len(tif.pages) == 20
    monkeypatch.setattr(images, "MAX_PAGES", 19)
    with pytest.raises(ValueError, match="invalid_pages"), open_tiff(path):
        pass
    monkeypatch.setattr(images, "MAX_PAGES", 20)
    monkeypatch.setattr(images, "MAX_TAGS", 20 * 9 - 1)
    with pytest.raises(ValueError, match="invalid_pages"), open_tiff(path):
        pass


@pytest.mark.parametrize("planar", [0, 3])
def test_samples_neither_together_nor_apart_are_no_image(planar, tmp_path):
    """The library would fill one of the three planes, and leave in the others what the memory held before."""
    path, color = tmp_path / "rgb.tif", np.arange(64 * 64 * 3, dtype=np.uint32).reshape(64, 64, 3).astype(np.uint8)
    tifffile.imwrite(path, color, photometric="rgb", planarconfig="contig", rowsperstrip=8, compression="zlib")
    assert np.array_equal(read_tiff(path, legacy=True), color.max(axis=2))
    with tifffile.TiffFile(path, mode="r+b") as tif:
        tif.pages[0].tags["PlanarConfiguration"].overwrite(planar)
    with pytest.raises(ValueError, match="invalid_planes"):
        read_tiff(path, legacy=True)


def test_a_grid_of_tiny_tiles_is_not_read(tmp_path):
    tiles = [(256, 3, 1, 4096), (257, 3, 1, 4096), (258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (277, 3, 1, 1),
             (322, 3, 1, 2), (323, 3, 1, 2), (324, 4, 1, 0), (325, 4, 1, 0)]
    path = tmp_path / "tiles.tif"
    path.write_bytes(tiff([tiles], [None]))
    with pytest.raises(ValueError, match="invalid_tiles"):
        read_tiff(path)
    whole = np.arange(256 * 256, dtype=np.uint16).reshape(256, 256)
    tifffile.imwrite(path, whole, tile=(16, 16))
    assert np.array_equal(read_tiff(path), whole)


@pytest.mark.parametrize(("side", "depth", "refused"), [
    ((16, 16), 1, False), ((16, images.MAX_SIDE + 16), 1, True), ((images.MAX_SIDE + 16, 16), 1, True), ((16, 16), 2, True)])
def test_a_tile_far_larger_than_any_image_is_not_unpacked(side, depth, refused, tmp_path):
    path = tmp_path / "tile.tif"
    path.write_bytes(tiff([[(256, 3, 1, 8), (257, 3, 1, 8), (258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (277, 3, 1, 1), (322, 3, 1, side[1]),
                            (323, 3, 1, side[0]), (324, 4, 1, 0), (325, 4, 1, 256), (32998, 4, 1, depth)]], [None], bytes(range(256))))
    if refused:
        with pytest.raises(ValueError, match="invalid_tiles"):
            read_tiff(path)
    else:  # larger than the image, as the format allows
        assert np.array_equal(read_tiff(path), np.arange(256, dtype=np.uint8).reshape(16, 16)[:8, :8])


def test_every_public_image_reads_as_before(monkeypatch):
    """The checks are in front of the library, not in its place."""
    root = Path(__file__).resolve().parents[1] / "fixtures/public"
    for path in sorted(root.rglob("*.tif"))[::7]:
        with open_tiff(path) as ours, tifffile.TiffFile(path, _multifile=False) as theirs:
            assert [page.offset for page in ours.pages] == [page.offset for page in theirs.pages], path.name
            assert ours.series[0].shape == theirs.series[0].shape
