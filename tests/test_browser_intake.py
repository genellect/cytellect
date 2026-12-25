"""The browser's judgement of a chosen TIFF (apps/web/src/lib/workspace/tiff-header.ts) against registration's own.

Both judge the same files. Role, reason code with its numbers, shape and channel names are the same, and the thumbnails
differ by at most 1 per pixel. A change of the readers behind `inspect_region_file`, or of the tifffile library, that the browser does not
follow fails here. Files that the browser leaves to registration are named in each test (`left`): such a file waits in the
list as an image without a size or picture, and is never refused.

The files are the registered public images, other containers written from their pixels, and small synthetic arrays. What
is compared is how a header is read; that does not depend on what the pixels show.

It needs Node.js 24, which runs the TypeScript file as it is, and jsdom for the XML parser a browser has. The web job of
CI and `scripts/dev.py check web` name this file: there it fails without them. In a run of the whole suite it is skipped
without them, because the Python jobs do not install them.
"""
import base64
import io
import json
import logging
import shutil
import struct
import subprocess
from pathlib import Path

import imagecodecs
import numpy as np
import pytest
import tifffile
from cytellect_api.intake import inspect_region_file
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps/web"
BBBC013 = ROOT / "fixtures/public/bbbc013"
PUBLIC = sorted([*(ROOT / "fixtures/public").rglob("*.tif"),
                 *(ROOT / "packages/analysis/src/cytellect_analysis/assets/install-check").glob("*.tif")])
KINDS = ("native", "display-rgb", "ome")
IMAGE, OME = "unsupported_or_invalid_region_image", "unsupported_or_invalid_region_ome"
LABELS, SAMPLE_TYPE, NOT_2D, COLOUR, CHANNELS, PAGES, IMAGES, MANY_CHANNELS, SIDE, ELSEWHERE = (f"region_image_{name}" for name in (
    "bit_depth_unsupported", "sample_type_unsupported", "not_2d", "colour", "multichannel_requires_ome", "pages_unnamed",
    "several_images", "channel_limit", "side_limit", "in_other_files"))
JUDGE = """
import {openAsBlob, readFileSync} from "node:fs";
import {createRequire} from "node:module";
import {pathToFileURL} from "node:url";
const web = process.argv[1], load = name => import(pathToFileURL(`${web}/src/lib/workspace/${name}.ts`));
globalThis.DOMParser = new (createRequire(`${web}/package.json`)("jsdom").JSDOM)("").window.DOMParser;
const {inspectInBrowser} = await load("tiff-header"), {tiffHasOmeMetadata, tiffInputMode} = await load("tiff-intake");
const found = {};
for (const [name, path, given] of JSON.parse(readFileSync(0, "utf8"))) {
  const file = await openAsBlob(path);
  const kind = given ?? (await tiffHasOmeMetadata(file) ? "ome" : await tiffInputMode(file));
  found[name] = {kind, ...await inspectInBrowser(file, kind)};
}
process.stdout.write(JSON.stringify(found));
"""


@pytest.fixture(scope="module")
def node(request):
    executable = shutil.which("node")
    version = "0"
    if executable:
        version = subprocess.run([executable, "-p", "process.versions.node"], capture_output=True, text=True).stdout
    missing = None
    if int(version.split(".")[0]) < 24:
        missing = "Node.js 24"
    elif not (WEB / "node_modules/jsdom/package.json").is_file():
        missing = "jsdom (pnpm install --frozen-lockfile)"
    if missing:
        message = f"{missing} is not installed: the browser's judgement was NOT compared"
        if any(Path(__file__).name in str(argument) for argument in request.config.args):
            pytest.fail(message)
        pytest.skip(message)
    return executable


@pytest.fixture
def judge(node, tmp_path, monkeypatch):
    """Both answers for each file: its bytes or its path, with the kind when the browser is not to choose it."""
    monkeypatch.setattr(logging.getLogger("tifffile"), "disabled", True)  # It reports every odd tag.

    def run(files):
        jobs = []
        for index, (name, file) in enumerate(files.items()):
            content, kind = file if isinstance(file, tuple) else (file, None)
            path = content if isinstance(content, Path) else tmp_path / f"{index}.tif"
            if path is not content:
                path.write_bytes(content)
            jobs.append((name, str(path), kind))
        done = subprocess.run([node, "--no-warnings", "--input-type=module", "--eval", JUDGE, str(WEB)],
                              input=json.dumps(jobs), capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stderr[-4000:]
        browser = json.loads(done.stdout)
        return {name: (inspect_region_file(Path(path), browser[name]["kind"]), browser[name]) for name, path, _ in jobs}
    return run


def every_kind(files):
    return {f"{name} as {kind}": (content, kind) for name, content in files.items() for kind in KINDS}


def pixels(png):
    image = Image.open(io.BytesIO(png))
    assert image.format == "PNG" and image.mode == "L"
    return np.asarray(image).astype(int)


LEFT = {"role": "image", "code": None, "found": None, "shape": None, "channel_names": None, "thumbnail_png": None}


def compared(answers, thumbnails=True, left=()):
    """What differs, by file. `thumbnails`: False when the browser leaves the pictures of these files out. `left`: the files
    it leaves to registration, these and no others."""
    different = {}
    for name, (registration, browser) in answers.items():
        expected = {key: registration.get(key) for key in ("role", "code", "found", "shape", "channel_names")}
        found = {key: browser[key] for key in expected}
        mine, theirs = browser["thumbnail_png"], registration.get("thumbnail")
        if name in left:
            if {key: browser[key] for key in LEFT} != LEFT:
                different[name] = "judged, and not left to registration"
        elif expected != found:
            different[name] = {"registration": expected, "browser": found}
        elif not thumbnails:
            if mine or not theirs:
                different[name] = "a thumbnail that was not expected, or none in registration"
        elif bool(mine) != bool(theirs):
            different[name] = f"thumbnail: registration {bool(theirs)}, browser {bool(mine)}"
        elif mine:
            a, b = pixels(theirs), pixels(base64.b64decode(mine))
            if a.shape != b.shape or abs(a - b).max() > 1:
                different[name] = f"thumbnail: {a.shape} and {b.shape}, or pixels more than 1 apart"
    return different


def roles(answers):
    return {name: registration["role"] for name, (registration, _) in answers.items()}


def codes(answers):
    return {registration["code"] for registration, _ in answers.values()}


# Synthetic planes of 90 x 70 numbers: not square, and larger than the smallest tile.
WORDS = (np.add.outer(np.arange(90), np.arange(70)) * 37).astype(np.uint16)
BYTES = (WORDS // 40).astype(np.uint8)
COLORS = np.dstack([BYTES, BYTES[::-1], BYTES[:, ::-1]])


def written(data=WORDS, **options):
    """One image written by tifffile, as most Python programs write theirs."""
    file = {key: options.pop(key) for key in ("byteorder", "bigtiff", "imagej", "ome") if key in options}
    stream = io.BytesIO()
    photometric = "rgb" if data.shape[-1] in (3, 4) else "minisblack"
    tifffile.imwrite(stream, data, **file, **{"photometric": photometric, **options})
    return stream.getvalue()


FORMATS = {1: "B", 2: "B", 3: "H", 4: "I", 5: "I", 7: "B", 9: "i", 11: "f", 16: "Q"}


def short(*values):
    return 3, list(values)


def long(*values):
    return 4, list(values)


class Page:
    """A directory whose every tag can be odd: `tags` maps a code to (type, values), or to None to leave it out.
    `link`: the page after it, or a place in the file."""

    def __init__(self, data=WORDS, rows=None, strips=None, tags=None, link=None):
        height, width = data.shape[:2]
        samples = data.shape[2] if data.ndim == 3 else 1
        rows = rows or height
        self.strips = [data[y:y + rows].tobytes() for y in range(0, height, rows)] if strips is None else strips
        kind = {"u": 1, "i": 2, "f": 3}[data.dtype.kind]
        self.tags = {256: long(width), 257: long(height), 258: short(*[data.dtype.itemsize * 8] * samples), 259: short(1),
                     262: short(2 if samples > 2 else 1), 273: "offsets", 277: short(samples), 278: long(rows),
                     279: "counts", 339: short(*[kind] * samples), **(tags or {})}
        self.link = link


def tiff(*pages, order="<", big=False, head=b""):
    """Pages one after another, each behind its strips."""
    word, size, places = ("Q", 8, 16) if big else ("I", 4, 4)
    out = bytearray(b"II" if order == "<" else b"MM")
    out += struct.pack(order + "HHHQ", 43, 8, 0, 0) if big else struct.pack(order + "HI", 42, 0)
    out[:len(head)] = head

    def put(data):
        out.extend(bytes(len(out) % 2) + data)
        return len(out) - len(data)

    link, directories = size, []
    for page in pages:
        own = {"offsets": (places, [put(strip) for strip in page.strips]), "counts": (places, [*map(len, page.strips)])}
        entries = []
        for code, value in sorted(page.tags.items()):
            if value is None:
                continue
            kind, values = own[value] if isinstance(value, str) else value
            data = values if isinstance(values, bytes) else struct.pack(f"{order}{len(values)}{FORMATS[kind]}", *values)
            field = data.ljust(size, b"\0") if len(data) <= size else struct.pack(order + word, put(data))
            entries.append(struct.pack(order + "HH" + word, code, kind, len(values) // (2 if kind == 5 else 1)) + field)
        directory = struct.pack(order + ("Q" if big else "H"), len(entries)) + b"".join(entries) + bytes(size)
        directories.append(put(directory))
        struct.pack_into(order + word, out, link, directories[-1])
        link = len(out) - size
        if page.link is not None:
            after = directories[page.link] if page.link < len(directories) else page.link
            struct.pack_into(order + word, out, link, after)
    return bytes(out)


def test_the_registered_public_images(judge):
    files = {str(path.relative_to(ROOT)): path for path in PUBLIC}
    assert len(files) >= 13
    answers = judge(files)
    assert compared(answers) == {} and set(roles(answers).values()) == {"image"}
    assert compared(judge(every_kind(files))) == {}


def test_other_containers_of_public_pixels(judge):
    dapi, gfp = (tifffile.imread(BBBC013 / f"A01-{name}.tif") for name in ("dapi", "gfp"))
    color = np.dstack([dapi, gfp, np.zeros_like(dapi)])
    planes = {"8 bits": dapi, "16 bits": dapi.astype(np.uint16) * 257 - gfp, "32 bits": gfp.astype(np.uint32) * 70001,
              "rgb": color}
    files = {}
    for compression in ("lzw", "zlib"):
        for predictor in (False, True):
            for rows in (7, 640):
                for order in "<>":
                    options = dict(compression=compression, predictor=predictor, rowsperstrip=rows, byteorder=order)
                    files |= {f"{name} {options}": written(data, **options) for name, data in planes.items()}
    apart = dict(photometric="rgb", planarconfig="separate")
    for rows in (1, 7, 640):
        files |= {
            f"bigtiff {rows}": written(dapi, bigtiff=True, rowsperstrip=rows),
            f"rgb {rows}": written(color, rowsperstrip=rows),
            f"rgb and transparency {rows}": written(np.dstack([color, dapi]), extrasamples=["unassalpha"], rowsperstrip=rows),
            f"rgb in planes {rows}": written(np.moveaxis(color, -1, 0), rowsperstrip=rows, **apart),
            f"rgb in lzw planes {rows}": written(np.moveaxis(color, -1, 0), rowsperstrip=rows, compression="lzw",
                                                 predictor=True, **apart)}
    names = {"axes": "CYX", "Channel": {"Name": ["DAPI", "GFP"]}}
    channels = {f"ome {order} {compression}": written(np.stack([dapi, gfp]), ome=True, metadata=names, byteorder=order,
                                                      compression=compression)
                for order in "<>" for compression in (None, "lzw", "zlib")}
    answers = judge(files | channels)
    assert compared(answers) == {}
    assert roles(answers) == {name: "label" if name.startswith("32") else "image" for name in files | channels}
    assert {name: answers[name][1]["channel_names"] for name in channels} == dict.fromkeys(channels, ["DAPI", "GFP"])


def test_sample_types_byte_orders_and_layouts(judge):
    types = {kind: WORDS.astype(kind) for kind in ("u2", "u4", "u8", "i2", "i4", "f2", "f4", "f8")}
    types |= {"u1": BYTES, "i1": BYTES.astype("i1"), "1 bit": BYTES > 60}
    files = {}
    for order in "<>":
        for big in (False, True):
            for name, data in types.items():
                for compression in (None, "zlib"):
                    files[f"{name} {order} {big} {compression}"] = written(
                        data, byteorder=order, bigtiff=big, compression=compression)
            for data in (BYTES, WORDS, WORDS.astype("u4"), COLORS):
                for rows in (1, 30, 90):
                    page = Page(data.astype(data.dtype.newbyteorder(order)), rows)
                    files[f"by hand {data.dtype} {data.ndim} {rows} {order} {big}"] = tiff(page, order=order, big=big)
    answers = judge(files)
    assert compared(answers) == {}
    assert roles(answers)["u4 > True zlib"] == roles(answers)["i4 < False None"] == "label"
    assert compared(judge(every_kind({
        "rgb": tiff(Page(COLORS)), "16-bit rgb": written(COLORS.astype("u2")), "32-bit rgb": written(COLORS.astype("u4")),
        "two samples": written(COLORS[..., :2], planarconfig="contig"),
        "five samples": written(np.dstack([COLORS, COLORS])[..., :5], planarconfig="contig")}))) == {}


ODD = {
    254: [long(0), long(1), long(4)],
    256: [None, short(70), long(0), long(69), long(71), long(5000), (9, [-70]), (16, [70])],
    257: [None, short(90), long(0), long(89), long(91), long(1)],
    258: [None, short(8), short(1), short(0), short(33), short(64), short(16, 16), short(16, 8), long(16)],
    259: [None, short(0), short(999)],
    262: [None, short(0), short(2), short(6), short(99)],
    273: [None, long(), long(9), long(8, 8), long(10**6), short(8)],
    277: [None, short(0), short(3), long(1), (9, [-1])],
    278: [None, long(0), long(1), long(30), long(2**32 - 1), short(30, 30)],
    279: [None, long(), long(5), long(12600, 5), long(6000, 6600), long(10**6), short(12600)],
    284: [short(1), short(2), short(0)],
    317: [short(1), short(0), short(4)],
    322: [long(0), long(64), long(70)],
    338: [short(0)],
    339: [None, short(2), short(3), short(4), short(5), short(0), short(1, 1), short(1, 2)],
    530: [short(1, 1), short(2, 2)],
    33560: [long(0)],
    33628: [long(0, 0)],
    37701: [(7, b"123456789")],
}


# Several numbers where one belongs, or none; a volume.
ODD_AND_LEFT = {256: [long(70, 70), long()], 257: [long(90, 90)], 258: [short()], 259: [short(1, 1)], 277: [short(1, 1)],
                339: [short()], 32997: [long(1), long(2)]}


def test_missing_and_odd_tags(judge):
    files = {f"{code} {value} {rows}": tiff(Page(rows=rows, tags={code: value}))
             for code, values in ODD.items() for value in values for rows in (90, 30)}
    files |= {f"text {text}": tiff(Page(tags={270: text})) for text in (
        (2, b""), (2, b"\xff\x81 ends"), (2, "µm ImageJ=1".encode("cp1252")), (7, b"ImageJ=1\nslices=2\0"))}
    # Differences between neighbours are undone in strips that stand apart, not in one uncompressed piece.
    apart = [WORDS[y:y + 30].tobytes() + b"--" for y in (0, 30, 60)]
    files |= {"differences": tiff(Page(tags={317: short(2)})),
              "differences apart": tiff(Page(rows=30, strips=apart, tags={317: short(2)})),
              "one piece of no bytes": tiff(Page(tags={279: long(0)})),
              "a colour of no samples": tiff(Page(tags={262: short(2), 277: short(0)})),
              # Its three strips are taken off both lists, which leaves two places and no size.
              "planes of samples below 0": tiff(Page(rows=30, tags={273: long(8, 4208, 8408, 8, 8), 277: (9, [-1]), 284: short(2)}))}

    def packed(bits, fewer=0, **tags):
        """Rows of packed samples fill whole bytes; with one byte fewer it is not an image."""
        return tiff(Page(strips=[bytes(90 * -(-70 * bits // 8) - fewer)], tags={258: short(bits), **tags}))
    files |= {f"{bits} bits, one byte fewer": packed(bits, 1) for bits in (4, 12, 14)}
    left = {f"{code} {value}, left": tiff(Page(tags={code: value})) for code, values in ODD_AND_LEFT.items() for value in values}
    answers = judge(files | left)
    assert compared(answers, left=left) == {}
    assert set(roles(answers).values()) == {"image", "unreadable"}
    # The browser shows no picture of these.
    files = {f"{bits} bits": packed(bits) for bits in (4, 12, 14)}
    files |= {f"tile {tile} {compression}": written(np.tile(WORDS, (4, 4)), tile=tile, compression=compression)
              for tile in ((16, 16), (128, 256)) for compression in (None, "lzw")}
    files |= {compression: written(BYTES, compression=compression)
              for compression in ("zstd", "packbits", "lzma", "jpeg", "png")}
    files |= {"mirrored bits": tiff(Page(tags={266: short(2)})),
              "a strip with a place and no bytes": tiff(Page(rows=30, tags={279: long(4200, 0, 4200)}))}
    assert compared(judge(files), thumbnails=False) == {}


def test_strips_of_uneven_length_and_files_cut_short(judge):
    first, second, third = (WORDS[y:y + 30].tobytes() for y in (0, 30, 60))
    strips = {"longer": [first + b"--", second + b"----", third], "one shorter": [first + b"--", second[:-2], third + b"--"],
              "uneven, in one piece": [WORDS[:20].tobytes(), WORDS[20:70].tobytes(), WORDS[70:].tobytes()],
              "one more": [first, second, third, b"----"], "one fewer": [first, second]}
    files = {f"strips: {name}": tiff(Page(rows=30, strips=parts)) for name, parts in strips.items()}
    files["strips: reversed"] = tiff(Page(rows=30, strips=[third, second, first], tags={273: long(8408, 4208, 8)}))
    for name, data in {"one strip": tiff(Page()), "strips of 30": tiff(Page(rows=30)), "big": tiff(Page(rows=30), big=True),
                       "public": (BBBC013 / "A01-dapi.tif").read_bytes()}.items():
        files |= {f"{name} without the last {cut}": data[:-cut] for cut in (1, 2, 5, 20, 100, 200, 5000)}
        files |= {f"{name}, first {length}": data[:length] for length in (0, 1, 2, 4, 7, 8, 9, 15, 16, 32, 200)}

    answers = judge(files)
    assert compared(answers) == {}
    assert set(roles(answers).values()) == {"image", "unreadable"}


def test_compressed_strips_that_run_past_the_end(judge):
    """Registration takes them when what is there is complete. To tell, the browser would have to open the whole strip."""
    def at_the_end(code, packed, sizes):
        """The compressed strip behind its directory, so that the file can end within it."""
        head = tiff(Page(strips=[], tags={259: short(code), 273: long(0), 279: sizes}))
        place = struct.pack("<HHII", 273, 4, 1, len(head))
        return head.replace(struct.pack("<HHII", 273, 4, 1, 0), place) + packed
    files, left = {}, {}
    for name, code, packed in (("lzw", 5, imagecodecs.lzw_encode(WORDS.tobytes())),
                               ("deflate", 8, imagecodecs.zlib_encode(WORDS.tobytes()))):
        whole = at_the_end(code, packed, long(len(packed)))
        files |= {f"{name}: whole": whole, f"{name}: nothing": at_the_end(code, b"", long(9))}
        left |= {f"{name}: {more} more announced": at_the_end(code, packed, long(len(packed) + more)) for more in (1, 1000)}
        left |= {f"{name}: {cut} missing": whole[:-cut] for cut in (1, 50)}
        left[f"{name}: no size"] = at_the_end(code, packed, None)
    answers = judge(files | left)
    assert compared(answers, left=left) == {}
    assert {name for name, role in roles(answers).items() if role == "image"} == {
        "lzw: whole", "lzw: 1 more announced", "lzw: 1000 more announced", "lzw: 1 missing", "lzw: no size",
        "deflate: whole", "deflate: 1 more announced", "deflate: 1000 more announced", "deflate: no size"}


def test_a_last_page_that_is_cut_off(judge):
    """The library looks at a following page's tags one by one, and only at some of them."""
    files = {}
    for name, text in {"imagej": b"ImageJ=1\nimages=2\nslices=2\0", "tifffile": b'{"shape": [2, 90, 70]}\0', "plain": b""}.items():
        for rows in (90, 30):
            whole = tiff(Page(rows=rows, tags={270: (2, text)} if text else {}), Page(rows=rows))
            files |= {f"{name} {rows} without the last {cut}": whole[:-cut] for cut in (4, 5, 15, 17, 27, 39, 60, 100, 130)}
    # Cut within the second page's size or behind the first page, tifffile's own description no longer fits the pages.
    left = {f"tifffile {rows} without the last {cut}" for rows in (90, 30) for cut in (5, 100, 130)}
    answers = judge(files)
    assert compared(answers, left=left) == {}
    assert codes(answers) >= {IMAGE, NOT_2D, PAGES}


def test_several_pages(judge):
    """Equal pages are a stack. Pages of different kinds are left to registration: it takes exact smaller copies of the
    first page for a part of the image, and other pages for images of their own."""
    def sizes(*shapes, kind="u2"):
        return tiff(*(Page(WORDS[:height, :width].astype(kind)) for height, width in shapes))
    full, half, quarter, small = (90, 70), (45, 35), (23, 18), BYTES[:4, :4]
    files = {f"{count} equal pages of {kind}": sizes(*[full] * count, kind=kind)
             for count in (2, 3, 7, 8, 9) for kind in ("u2", "u4")}
    files |= {"120 pages": tiff(*[Page(small) for _ in range(120)]), "no page": tiff(),
              "a first page past the end": b"II*\0\xff\xff\xff\x7f", "a next page past the end": tiff(Page(link=10**8)),
              "a next page in the pixels": tiff(Page(link=4000))}
    left = {f"{shapes} {kind}": sizes(*shapes, kind=kind) for kind in ("u2", "u4") for shapes in (
        (full, half), (full, half, quarter), (full, (50, 40)), (half, full), (full, full, half))}
    left |= {f"a loop of {count} to {back}": tiff(*[Page(small) for _ in range(count - 1)], Page(small, link=back))
             for count, back in ((1, 0), (2, 0), (9, 0), (5, 3), (12, 4))}
    others = {"in other strips": Page(rows=30), "of bytes": Page(BYTES), "without bits": Page(tags={258: short()}),
              "of no width": Page(tags={256: None}), "without tags": Page(strips=[], tags=dict.fromkeys(Page().tags))}
    left |= {f"nine pages, the {place + 1}th {name}": tiff(*[Page()] * place, other, *[Page()] * (8 - place))
             for name, other in others.items() for place in (1, 4, 8)}
    left["a next page in the header"] = tiff(Page(link=10))
    left |= {f"the fifth of nine pages with {code} {value}": tiff(*[Page()] * 4, Page(tags={code: value}), *[Page()] * 4)
             for code, value in ((273, long(8, 8)), (339, short(5)))}
    for nested in (None, {}):
        stream = io.BytesIO()
        with tifffile.TiffWriter(stream) as writer:
            writer.write(WORDS, metadata=None)
            writer.write(WORDS[::2, ::2], subfiletype=1, metadata=nested)
        left[f"a smaller copy, described {nested}"] = stream.getvalue()
    stream = io.BytesIO()
    with tifffile.TiffWriter(stream) as writer:
        writer.write(WORDS, subifds=1, metadata=None)
        writer.write(WORDS[::2, ::2], subfiletype=1, metadata=None)
    left["a smaller copy inside"] = stream.getvalue()
    answers = judge(files | left)
    assert compared(answers, left=left) == {}
    found = roles(answers)
    assert found["((90, 70), (45, 35)) u2"] == found["a smaller copy inside"] == found["a loop of 1 to 0"] == "image"
    assert found["((90, 70), (50, 40)) u2"] == found["nine pages, the 2th of bytes"] == "unreadable"


def test_sizes_and_headers(judge):
    huge = {256: long(4096), 257: long(4096)}
    files = {f"{height} x {width} {kind}": tiff(Page(np.zeros((height, width), kind)))
             for height, width, kind in ((3, 4096, "u1"), (3, 4097, "u1"), (4096, 2, "u2"), (4097, 2, "u2"),
                                         (3, 4097, "f4"), (3, 4097, "u4"))}
    files["four pages of 4096 x 4096"] = tiff(*[Page(tags=huge) for _ in range(4)])
    files |= {f"version {head!r}": tiff(Page(), order=">" if head[:2] == b"MM" else "<", head=head)
              for head in (b"EP", b"II\x2b\0", b"II\x29\0", b"II\x55\0", b"MM\x4e\x31", b"PK\x03\x04")}
    files |= {f"bigtiff {head!r}": tiff(Page(), big=True, head=head)
              for head in (b"II\x2b\0\x08\0\0\0", b"II\x2b\0\x04\0\0\0", b"II\x2b\0\x08\0\x01\0")}
    answers = judge(files)
    assert compared(answers) == {}
    assert codes(answers) == {None, IMAGE, SIDE, PAGES, LABELS, SAMPLE_TYPE}
    assert answers["3 x 4097 u1"][0]["found"] == {"width": 4097, "height": 3}
    assert {name for name, role in roles(answers).items() if role == "image" and " x " in name} == {"3 x 4096 u1", "4096 x 2 u2"}


def test_dimensions_named_in_the_description(judge):
    files = {}
    for shape, letters in {(3, 90, 70): ("ZYX", "TYX", "CYX", "QYX", None), (1, 90, 70): ("ZYX", "CYX", None),
                           (2, 5, 90, 70): ("TCYX", None), (90, 70): ("YX", "XY", None), (9, 90, 70): ("ZYX", None)}.items():
        data = np.broadcast_to(WORDS, shape)
        for axes in letters:
            named = {"axes": axes} if axes else {}
            for compression in (None, "lzw"):
                name = f"{shape} {axes} {compression}"
                files[f"tifffile {name}"] = written(data, metadata=named, compression=compression)
                files[f"plain {name}"] = written(data, metadata=None, compression=compression)
            if axes and set(axes) <= set("TZCYX") and axes != "XY":
                files[f"imagej {shape} {axes}"] = written(data, metadata=named, imagej=True)
    stack = np.broadcast_to(WORDS, (3, 90, 70))
    files |= {"tifffile rgb": written(COLORS), "tifffile labels": written(stack.astype("u4")),
              # Python writes a missing number as NaN, which is no JSON.
              "tifffile not a number": written(stack, metadata={"axes": "ZYX", "spacing": float("nan")})}
    # Each description with the numbers of pages that it fits. With others, and where it is broken, the library falls back on
    # the pages alone: left to registration.
    every, left = (1, 3, 9), {"tifffile 90 x 70 x 1": written(WORDS[..., None])}
    for text, fits in {
            '{"shape": [90, 70]}': (1,), '{"shape": [90, 70], "axes": "ZY"}': (1,), "shape=(90, 70)": (1,), "shape=(1, 90, 70)": (1,),
            '{"shape": [3, 90, 70], "truncated": true}': (), '{"shape": [90, 71]}': (), '{"shape": [45, 140]}': (),
            '{"shape": [2, 90, 70]}': (), '{"shape": [0, 70]}': (), '{"shape": [2.5, 90, 70]}': (), '{"shape": [2.0, 90, 70]}': (), '{"shape": [1e30, 90, 70]}': (),
            '{"shape": [3, 1, 90, 70], "axes": "ZZYX"}': (3,), '{"shape": [3, 1, 90, 70], "axes": "ZCYX"}': (3,), '{"shape": [90, 70': (), '{"a": {"shape": [1]}}': (),
            "ImageJ=1.53t\nunit=um\nmin=0.0": every, "ImageJ=1\nimages=3\nslices=3": (3, 9),
            "ImageJ=1\nimages=2\nframes=2\norder=zct": (3, 9), "ImageJ=1\nimages=2\nchannels=2": (3, 9),
            "SCIFIO=1\nslices=2": (3, 9), "ImageJ=1\nslices=many": every, "ImageJ=1\nslices=0x2": every,
            "ImageJ=1\nframes=1.0\nslices=true": every, "ImageJ=1\nimages=0": (), "ImageJ=1\nimages=900\nslices=900": (),
            "any text": every, "OME>": ()}.items():
        for pages, rows in ((1, 90), (3, 90), (3, 30), (9, 90)):
            first = Page(rows=rows, tags={270: (2, text.encode() + b"\0")})
            name, file = f"{pages} pages of {rows}, {text}", tiff(first, *[Page(rows=rows) for _ in range(pages - 1)])
            (files if pages in fits else left)[name] = file
    # A second description under the same code. It names two slices, and the file has room for one.
    two = tiff(Page(tags={270: (2, b"any text\0"), 271: (2, b"ImageJ=1\nslices=2\0")}))
    left["imagej in the second description"] = two.replace(struct.pack("<HH", 271, 2), struct.pack("<HH", 270, 2))
    answers = judge(files | left)
    assert compared(answers, left=left) == {}
    assert codes(answers) == {None, IMAGE, NOT_2D, PAGES, CHANNELS, LABELS}
    assert answers["imagej (2, 5, 90, 70) TCYX"][0]["found"] == {"z": 1, "t": 2}
    assert answers["tifffile (2, 5, 90, 70) None None"][0]["found"] == {"pages": 10}
    # A first dimension of length 1 stays when it has no name, and registration refuses it.
    assert answers["tifffile (1, 90, 70) None None"][1]["code"] == IMAGE
    assert answers["tifffile (1, 90, 70) ZYX None"][1]["role"] == "image"


ID = "urn:uuid:00000000-0000-0000-0000-000000000001"
DECLARATION = '<?xml version="1.0"?>'
SCHEMA = "http://www.openmicroscopy.org/Schemas/OME/2016-06"


def described(count, *, records="<TiffData/>", names=(), head=DECLARATION, schema=SCHEMA, root="", before="", inside="",
              after="", samples=1, channels=None, **changes):
    """An OME description of `count` planes, with other `channels` in the place of its own."""
    pixel = {"DimensionOrder": "XYCZT", "Type": "uint16", "SizeX": 70, "SizeY": 90, "SizeC": count, "SizeZ": 1, "SizeT": 1}
    sizes = " ".join(f'{key}="{value}"' for key, value in {**pixel, **changes}.items() if value is not None)
    channels = channels if channels is not None else "".join(f'<Channel ID="Channel:0:{index}" SamplesPerPixel="{samples}"'
                       + (f' Name="{names[index]}"' if index < len(names) else "") + "/>" for index in range(count))
    return (f'{head}<OME xmlns="{schema}"{root}>{before}<Image ID="Image:0">{inside}'
            f'<Pixels ID="Pixels:0" {sizes}>{channels}{records}</Pixels></Image>{after}</OME>').encode()


def beside(count, places=None):
    """The channels as they were described until 2009, beside the pixels, with the `places` they may state of their own."""
    return "".join(f'<LogicalChannel ID="LogicalChannel:{index}" Name="Dye {index}" SamplesPerPixel="1">'
                   + "".join(f'<ChannelComponent Index="{place}" Pixels="Pixels:0"/>' for place in (places[index] if places else ())) + "</LogicalChannel>"
                   for index in range(count))


def each(count, inside):
    """One record per plane."""
    return "".join(f'<TiffData IFD="{index}" FirstC="{index}" PlaneCount="1">{inside}</TiffData>' for index in range(count))


def ome(text, *pages, **options):
    pages[0].tags[270] = (2, text)
    return tiff(*pages, **options)


def descriptions(count):
    own = f' UUID="{ID}"'
    delay = '<Plane TheZ="0" TheT="{}" TheC="0" DeltaT="1.5"/>'
    return {
        "plain": described(count), "names": described(count, names=["DAPI", " GFP ", "", "&lt;Cy5&gt;", "x"]),
        "z": described(count, SizeZ=2), "t": described(count, SizeT=3), "no z": described(count, SizeZ=None),
        "one channel more": described(count, SizeC=count + 1), "wider": described(count, SizeX=71),
        "4097": described(count, SizeX=4097), "spaces in numbers": described(count, SizeX=" 70 "),
        "8 bits": described(count, Type="uint8"), "16 signed bits": described(count, Type="int16"),
        "fractions": described(count, Type="float"), "whole 32 bits": described(count, Type="uint32"), "order ZCT": described(count, DimensionOrder="XYZCT"),
        "order YX": described(count, DimensionOrder="YXCZT"), "order twice": described(count, DimensionOrder="XYCCT"),
        "three samples": described(count, samples=3), "odd samples": described(count, samples="x"),
        # Which planes are its own.
        "no planes": described(count, records=""),
        "own planes": described(count, records=each(count, f'<UUID FileName="a.ome.tif">{ID}</UUID>'), root=own),
        "own planes, with spaces": described(count, records=each(count, f"<UUID> {ID} </UUID>"), root=own),
        "own planes, with a comment": described(count, records=each(count, f"<UUID><!-- a -->{ID}</UUID>"), root=own),
        "planes of another file": described(count, records=each(count, f"<UUID>{ID[:-1]}2</UUID>"), root=own),
        "planes of a file without a name": described(count, records=each(count, f"<UUID>{ID}</UUID>")),
        "an empty name": described(count, records=each(count, "<UUID/>"), root=' UUID=""'),
        "a part of another file": described(count, before='<BinaryOnly MetadataFile="a.companion.ome"/>'),
        "described in another file": f'{DECLARATION}<OME xmlns="{SCHEMA}"><BinaryOnly MetadataFile="a.companion.ome"/></OME>'.encode(),
        # Until 2009: another name of the type, and the channels beside the pixels. They may also go undescribed.
        "no channels": described(count, channels=""), "the type of 2008": described(count, Type=None, PixelType="Uint16"),
        "no type": described(count, Type=None), "an empty type": described(count, Type="", PixelType="uint16"),
        "signed in 2008": described(count, Type=None, PixelType="int16"), "both types": described(count, PixelType="float"),
        "the schema of 2008": described(count, Type=None, PixelType="uint16", channels="", inside=beside(count)),
        "places of 2008": described(count, channels="", inside=beside(count, [[index] for index in range(count)])),
        "places in another order": described(count, channels="", inside=beside(count, [[index] for index in range(count - 1, -1, -1)])),
        "all places in one": described(count, channels="", inside=beside(count, [range(count), *[()] * (count - 1)])),
        "one channel beside less": described(count, channels="", inside=beside(count - 1)),
        "one channel beside more": described(count, channels="", inside=beside(count + 1)),
        "channels beside and inside": described(count, names=["DAPI"], inside=beside(count)),
        "one channel of two": described(count, channels='<Channel ID="Channel:0:0"/>'),
        "colours of 2008": described(count, Type=None, PixelType="uint8", channels="", inside='<LogicalChannel ID="L:0" SamplesPerPixel="3"/>'),
        # What only the library reads.
        "times": described(count, records="<TiffData/>" + delay.format(0)),
        "an odd time": described(count, records="<TiffData/>" + delay.format("x")),
        "a note": described(count, inside='<AnnotationRef ID="Annotation:0"/>'),
        "a note without a name": described(count, inside="<AnnotationRef/>"),
        # The XML itself.
        "two images": described(count, after='<Image ID="Image:1"/>'), "no declaration": described(count, head=""),
        "a comment": described(count, head=DECLARATION + "<!-- c -->"), "an instruction": described(count, head="<?a b?>"),
        "another encoding": described(count, head='<?xml version="1.0" encoding="utf-16"?>'),
        "a schema that is no address": described(count, schema="my schema"),
        "not closed": described(count).replace(b"</Pixels>", b""), "an unknown entity": described(count, SizeX="&a;"),
        "a zero byte in the schema": described(count, schema="my\0schema"),
        "spaces after": described(count) + b" \n" * 3 + b"\0", "text after": described(count) + b"  " * 9 + b".\0",
    }


# What no parser takes. The browser's is stricter than Python's, so it refuses nothing for this reason.
BROKEN = ("not closed", "an unknown entity", "a zero byte in the schema")
# What only the library reads, in a way of its own.
UNUSUAL = ("own planes, with spaces", "an empty name", "a part of another file", "loop")


def test_ome_descriptions(judge):
    files = {}
    lzw = [imagecodecs.lzw_encode(WORDS.tobytes())]
    for count in (1, 2, 4, 5):
        def pages(**options):
            return [Page(**options) for _ in range(count)]  # noqa: B023
        plain = described(count)
        files |= {f"{count} {name}": ome(text, *pages()) for name, text in descriptions(count).items()}
        files |= {
            f"{count} and a page more": ome(plain, *pages(), Page()), f"{count} strips": ome(plain, *pages(rows=30)),
            f"{count} lzw": ome(plain, *pages(strips=lzw, tags={259: short(5)})),
            f"{count} differences": ome(plain, *pages(tags={317: short(2)})),
            f"{count} cut": ome(plain, *pages(tags={279: long(13000)}))[:-60],
            f"{count} big": ome(plain, *pages(data=WORDS.astype(">u2")), order=">", big=True)}
        if count <= 2:  # Too many channels the browser refuses before it follows the pages, which registration does first.
            files[f"{count} loop"] = ome(plain, *pages()[1:], Page(link=0))
    for records in ('<TiffData IFD="1" FirstC="0"/><TiffData IFD="0" FirstC="1"/>', '<TiffData IFD="0" PlaneCount="2"/>',
                    '<TiffData IFD="0" PlaneCount="3"/>', '<TiffData IFD="0"/><TiffData IFD="0" FirstC="1"/>',
                    '<TiffData IFD="0"/>', '<TiffData IFD="0" FirstZ="1" PlaneCount="2"/>', '<TiffData IFD="x"/>',
                    '<TiffData IFD="-1" PlaneCount="2"/>', '<TiffData PlaneCount="0"/>', '<TiffData NumPlanes="2"/>', '<TiffData IFD="0" NumPlanes="2"/>',
                    '<TiffData IFD="0" NumPlanes="3"/>', '<TiffData IFD="0" NumPlanes="1" PlaneCount="2"/>', '<TiffData IFD="0" NumPlanes="x" PlaneCount="2"/>',
                    '<TiffData IFD="1" FirstC="0" NumPlanes="1"/><TiffData IFD="0" FirstC="1" NumPlanes="1"/>'):
        files[records] = ome(described(2, records=records), Page(), Page(WORDS[::-1]))
    # Registration takes channel names of up to 120 characters without control characters.
    files |= {f"a name of {len(name)} {name[:4]!r}": ome(described(2, names=[name, "GFP"]), Page(), Page())
              for name in ("x" * 120, "x" * 121, "\U0001f52c" * 120, "a&#9;b", "µm")}
    files |= {"unequal strips": ome(described(2), Page(), Page(rows=30)),
              "bytes for a text": tiff(Page(tags={270: (7, described(1))}))}

    def left(kind):
        """More planes than are taken are refused before the browser looks at what is unusual."""
        most = 4 if kind == "ome" else 3
        return {f"{count} {name}" for count in (1, 2, 4, 5) for name in (*BROKEN, *(UNUSUAL if count <= most else ()))}
    assert compared(judge(files), left=left("ome")) == {}
    answers = judge(every_kind(files))
    assert compared(answers, left={f"{name} as {kind}" for kind in KINDS for name in left(kind)}) == {}
    assert codes(answers) == {None, IMAGE, OME, NOT_2D, SAMPLE_TYPE, COLOUR, CHANNELS, PAGES, IMAGES, MANY_CHANNELS, SIDE, ELSEWHERE}
    # An OME file of other numbers is an image that is missing, never a mask, whichever way it is sent.
    assert {(answers[f"1 {name} as {kind}"][0]["role"], answers[f"1 {name} as {kind}"][0]["code"])
            for name in ("fractions", "whole 32 bits", "16 signed bits") for kind in KINDS} == {("unreadable", SAMPLE_TYPE)}
    assert roles(answers)["2 described in another file as ome"] == "unreadable"
    # Files of 2008 are read with the names that stand beside the pixels; without any, the channels have none.
    # Descriptions that are not one for each channel name none.
    names = {name: answers[f"2 {name} as ome"][0]["channel_names"] for name in (
        "the schema of 2008", "places of 2008", "places in another order", "all places in one", "no channels", "one channel beside less", "one channel beside more", "one channel of two", "channels beside and inside")}
    none = [None, None]
    assert names == {"the schema of 2008": ["Dye 0", "Dye 1"], "places of 2008": ["Dye 0", "Dye 1"], "places in another order": none, "all places in one": none, "no channels": none, "one channel beside less": none, "one channel beside more": none,
                     "one channel of two": none, "channels beside and inside": ["DAPI", None]}
    assert answers["2 colours of 2008 as ome"][0]["code"] == COLOUR
    assert {answers[f'<TiffData IFD="0" {name}="2"/> as ome'][0]["code"] for name in ("NumPlanes", "PlaneCount")} == {None}
    assert answers["2 two images as ome"][0]["found"] == {"images": 2}
    assert answers["5 plain as ome"][0]["found"] == {"channels": 5}
    readable = {name for name in descriptions(2) if roles(answers)[f"2 {name} as ome"] == "image"}
    assert readable >= {"plain", "own planes", "another encoding", "a schema that is no address"}


def test_a_file_the_browser_cannot_tell_is_left_to_registration(judge):
    """It stays in the list as an image without a size or picture, and registration's own check decides: no refusal."""
    lzma, jpeg = imagecodecs.lzma_encode(WORDS.tobytes()), imagecodecs.jpeg8_encode(BYTES)
    files = {
        "a maker's tag": tiff(Page(tags={34735: short(1, 1, 0, 0)})), "a maker's text": tiff(Page(tags={305: (2, b"SI.LSM\0")})),
        "a second maker's tag": tiff(Page(tags={33445: long(2)})), "a width with a fraction": tiff(Page(tags={256: (11, [70.0])})),
        "a stack counted by the maker": tiff(Page(tags={33628: long(0, 0), 33629: (5, [1, 1, 2454000, 1, 2454000, 1] * 3)})),
        "a document type": (ome(described(1, head=DECLARATION + "<!DOCTYPE OME>"), Page()), "native"),
        "another version of XML": (ome(described(1, head='<?xml version="2.0"?>'), Page()), "ome"),
        "a long text": tiff(Page(tags={270: (2, b"x" * (2 * 1024**2 + 1))})),
        "a fax without sizes": (ome(described(1), Page(strips=[bytes(99)], tags={259: short(3), 279: None})), "native"),
        "other data cut short": tiff(Page(strips=[lzma], tags={259: long(34925), 279: long(len(lzma) + 5000)})),
        "a picture without a size": tiff(Page(BYTES, strips=[jpeg], tags={256: None, 257: None, 259: short(7)}))}
    answers = judge(files)
    left = {"role": "image", "code": None, "shape": None, "channel_names": None, "thumbnail_png": None}
    assert {name: {key: browser[key] for key in left} for name, (_, browser) in answers.items()} == dict.fromkeys(files, left)
    assert set(roles(answers).values()) == {"image", "unreadable"}


def test_planes_and_tiles_that_are_no_image_are_refused_by_registration(judge):
    """Refused before a pixel is read (`read_pixels` in cytellect_analysis/images.py). The browser leaves them to it."""
    def grid(side, size):
        return tiff(Page(strips=[], tags={256: long(size), 257: long(size), 273: None, 278: None, 279: None,
                                          322: long(side), 323: long(side), 324: long(0), 325: long(0)}))
    files = {f"rgb, planes {value} {kind}": (tiff(Page(COLORS, tags={284: short(value)})), kind) for value in (0, 3) for kind in KINDS}
    files |= {"tiles of 2": grid(2, 4096), "tiles of 8": grid(8, 2056), "a tile of 4112": grid(4112, 64)}
    answers = judge(files)
    assert compared(answers, left=files) == {}
    assert set(roles(answers).values()) == {"unreadable"}
    # One sample has nothing to tell apart, and the smallest tiles of the format are read up to the largest image.
    one, smallest = judge({"one sample": tiff(Page(tags={284: short(3)}))}), written(np.zeros((4096, 4096), np.uint8), tile=(16, 16))
    assert compared(one) == {} == compared(judge({"tiles of 16": smallest}), thumbnails=False)
    assert set(roles(one).values()) == {"image"}


def test_broken_compressed_pixels_are_found_by_registration(judge):
    """The one thing only registration sees: the header is right, and the compressed data inside the file is not."""
    files = {}
    for name, code, packed in (("lzw", 5, imagecodecs.lzw_encode(WORDS.tobytes())),
                               ("deflate", 8, imagecodecs.zlib_encode(WORDS.tobytes()))):
        for fault, data in (("broken", packed[:40] + bytes(200) + packed[240:]), ("too short", packed[:-50])):
            files[f"{name} {fault}"] = tiff(Page(strips=[data], tags={259: short(code)}))
    answers = judge(files)
    assert {name: (registration["role"], registration["code"]) for name, (registration, _) in answers.items()} == \
        dict.fromkeys(files, ("unreadable", IMAGE))
    assert {name: (browser["role"], browser["shape"], browser["thumbnail_png"]) for name, (_, browser) in answers.items()} == \
        dict.fromkeys(files, ("image", [90, 70], None))
