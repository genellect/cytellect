"""The files of an experiment of fixtures/public/flow/experiments.json, made from public images outside the checkout.

A file is a public file as it is, or planes and crops of public images written in the form a microscope or a researcher
would leave (`WRITERS`). Pixel values are kept; what a form changes (a coloured export, a longer exposure) is said in the
list. Only the bytes a crop needs are fetched, over one open connection, and kept as crops in the cache: some of the images
are hundreds of megabytes. The hash of the pixels of every file is in the list, so everybody measures the same images.
"""
import contextlib
import functools
import hashlib
import http.client
import io
import json
import os
import shutil
import ssl
import struct
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple
from xml.sax.saxutils import escape

import numpy as np
import tifffile
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
Take = list[Any]  # [source, {axis: index}, [y, x, height, width]]
ORDERS = {b"II": "<", b"MM": ">"}  # How a TIFF says the order of its bytes.
HOSTS: dict[str, http.client.HTTPSConnection] = {}


def connection(host: str) -> http.client.HTTPSConnection:
    """The open connection to a host. The EBI server refuses new connections that follow each other fast."""
    if host not in HOSTS:
        proxy, context = urllib.request.getproxies().get("https"), ssl.create_default_context()
        if proxy:
            parts = urllib.parse.urlsplit(proxy)
            HOSTS[host] = http.client.HTTPSConnection(parts.hostname or "", parts.port, timeout=90, context=context)
            HOSTS[host].set_tunnel(host, 443)
        else:
            HOSTS[host] = http.client.HTTPSConnection(host, timeout=90, context=context)
    return HOSTS[host]


def ask(url: str, span: tuple[int, int] | None = None) -> bytes:
    """A file on a server, or the bytes of a range of it, asked again when the server is busy or the connection breaks."""
    for wait in (3, 15, 30, 60, None):
        parts = urllib.parse.urlsplit(url)
        try:
            asked = connection(parts.netloc)
            asked.request("GET", parts.path + (f"?{parts.query}" if parts.query else ""), headers={
                "User-Agent": "image-fetch/1.0", "Accept-Encoding": "identity",
                **({"Range": f"bytes={span[0]}-{span[1] - 1}"} if span else {})})
            answer = asked.getresponse()
            data = answer.read()
            if answer.status in (301, 302, 303, 307, 308):
                url = urllib.parse.urljoin(url, answer.headers["Location"])
                continue
            if answer.status == (206 if span else 200) and (not span or len(data) == span[1] - span[0]):
                return data
            if answer.status not in (429, 500, 502, 503, 504):
                raise SystemExit(f"{answer.status} for {url}")
        except (OSError, http.client.HTTPException):
            HOSTS.pop(parts.netloc, None)
        if wait is not None:
            time.sleep(wait)
    raise SystemExit(f"No answer from {url}")


class Remote(io.RawIOBase):
    """A file on a server read by ranges: one member of an archive is taken without the rest."""

    def __init__(self, url: str, size: int):
        self.url, self.size, self.at = url, size, 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, offset, whence=io.SEEK_SET):
        self.at = offset + (0, self.at, self.size)[whence]
        return self.at

    def readinto(self, buffer):
        count = min(len(buffer), self.size - self.at)
        if count > 0:
            buffer[:count] = ask(self.url, (self.at, self.at + count))
            self.at += count
        return max(count, 0)


def address(source: dict, index: dict) -> tuple[str, str | None]:
    """Where an image lies, and its member when that is an archive: the pattern of the source, filled in by the take."""
    names = {key: urllib.parse.quote(value) for key, value in index.items() if isinstance(value, str)}
    member = source.get("member")
    return source["url"].format(**names), member and member.format(**index)


@functools.lru_cache(maxsize=2)
def archive(url: str, size: int) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BufferedReader(Remote(url, size), 1 << 18))


@functools.lru_cache(maxsize=8)
def stretch(url: str, start: int, stop: int) -> bytes:
    """A range, kept for a moment: several crops lie in the same rows."""
    return ask(url, (start, stop))


def bytes_of(source: dict, index: dict, start: int, stop: int) -> bytes:
    """Some bytes of an image. Of a packed member of an archive, what lies before them is unpacked too, and the rest is not
    fetched."""
    url, member = address(source, index)
    if not member:
        return stretch(url, start, stop)
    with archive(url, source["archive_bytes"][index[source["archive"]]]).open(member) as data:
        data.read(start)
        return data.read(stop - start)


@contextlib.contextmanager
def complete(path: Path) -> Iterator[Path]:
    """A place to write a file that is in the cache as a whole or not at all: it gets its name when all of it is written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    try:
        yield part
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def whole(source: dict, index: dict, cache: Path) -> Path:
    """All of a file, kept in the cache."""
    url = address(source, index)[0]
    path = cache / "files" / hashlib.sha256(url.encode()).hexdigest()[:24]
    if not path.is_file():
        data = ask(url)
        with complete(path) as part:
            part.write_bytes(data)
    return path


def recorded(source: dict, index: dict, cache: Path, digest: str) -> Path:
    """All of a file, when it is the one whose hash is in the list. Another one is not kept: the next time it is fetched again."""
    path = whole(source, index, cache)
    if hashlib.sha256(path.read_bytes()).hexdigest()[:16] != digest:
        path.unlink()
        raise SystemExit(f"{address(source, index)[0]} is not the recorded file")
    return path


def decoded(source: dict, path: Path) -> np.ndarray:
    if source.get("picture"):
        return np.asarray(Image.open(path))
    with tifffile.TiffFile(path) as file:
        return file.series[0].asarray()


def kept(source: dict, take: Take, cache: Path) -> Path:
    """Where a crop is kept. The name holds how the list reads the source, too: when that is corrected, no crop from before is taken."""
    read = {key: source[key] for key in ("url", "member", "at", "shape", "axes", "dtype") if key in source}
    return cache / "crops" / f"{take[0]}-{hashlib.sha256(json.dumps([read, take], sort_keys=True).encode()).hexdigest()[:16]}.npz"


def crop(sources: dict, take: Take, cache: Path) -> np.ndarray:
    """One plane of a public image, cut out. The rows are read by a range when the file holds them uncompressed."""
    name, index, (top, left, height, width) = take
    source, axes, path = sources[name], sources[name]["axes"], kept(sources[name], take, cache)
    if path.is_file():
        with np.load(path) as held:
            return held["plane"]
    if "at" in source:
        # Files of one pattern may differ in size and in the length of the record before the pixels.
        shape, kind, rows = index.get("shape", source["shape"]), np.dtype(source["dtype"]), axes.index("Y")
        row, step = int(np.prod(shape[rows + 1:])) * kind.itemsize, kind.itemsize
        # Read with its bytes exchanged, an image still looks like one, and its hash is as good as any: the file itself is asked.
        order = ORDERS.get(bytes_of(source, index, 0, 2))
        if order and kind.newbyteorder(order) != kind:
            raise SystemExit(f"{take}: the list reads {source['dtype']}, and the file says that its bytes are in the other order")
        offset = index.get("at", source["at"])
        for position in reversed(range(len(axes))):
            if position < rows:
                offset += index.get(axes[position], 0) * step
            step *= shape[position]
        data = bytes_of(source, index, offset + top * row, offset + (top + height) * row)
        plane, axes, top = np.frombuffer(data, kind).reshape(height, *shape[rows + 1:]), axes[rows:], 0
    else:
        plane = decoded(source, whole(source, index, cache))
    for axis in [axis for axis in axes if axis in index]:
        plane, axes = plane.take(index[axis], axes.index(axis)), axes.replace(axis, "")
    plane = np.moveaxis(plane, (axes.index("Y"), axes.index("X")), (0, 1))[top:top + height, left:left + width]
    if plane.shape[:2] != (height, width):
        raise SystemExit(f"{take}: outside the image")
    plane = np.ascontiguousarray(plane, plane.dtype.newbyteorder("="))
    with complete(path) as part, part.open("wb") as out:
        np.savez_compressed(out, plane=plane)
    return plane


def pixels(planes: list[np.ndarray]) -> str:
    """The hash that says these are the recorded pixels."""
    digest = hashlib.sha256()
    for plane in planes:
        digest.update(f"{plane.dtype.name}{plane.shape}".encode() + plane.astype(plane.dtype.newbyteorder("<")).tobytes())
    return digest.hexdigest()[:16]


def value_hashes(planes: list[np.ndarray]) -> list[str]:
    """The hashes by which the API knows the values of each colour (`channel_arrays` of a field): those of the array as numpy saves
    it. They say which colour of which file an image of the product really holds."""
    found = []
    for plane in [part for plane in planes for part in (np.moveaxis(plane, -1, 0) if plane.ndim == 3 else [plane])]:
        saved = io.BytesIO()
        np.save(saved, np.ascontiguousarray(plane), allow_pickle=False)
        found.append(hashlib.sha256(saved.getvalue()).hexdigest())
    return found


def stacked(planes: list[np.ndarray], how: dict) -> np.ndarray:
    """The planes as Z, colour, Y, X: the list gives them colour by colour within each Z."""
    return np.stack(planes).reshape(-1, len(how.get("channels", [0])), *planes[0].shape)


def write_gray(path: Path, planes: list[np.ndarray], how: dict) -> None:
    tifffile.imwrite(path, planes[0], photometric="rgb" if planes[0].ndim == 3 else "minisblack")


def write_imagej(path: Path, planes: list[np.ndarray], how: dict) -> None:
    """As Fiji saves a hyperstack: the colours in one file, without their names."""
    data = stacked(planes, how)
    tifffile.imwrite(path, data if len(data) > 1 else data[0], imagej=True, metadata={
        "axes": "ZCYX" if len(data) > 1 else "CYX", "mode": "composite", "unit": "um",
        **({"spacing": how["step_um"]} if "step_um" in how else {})}, resolution=(1 / how["um"],) * 2)


def write_ome(path: Path, planes: list[np.ndarray], how: dict) -> None:
    """The OME-XML of the public files themselves, with the size of the crop and the time of this one."""
    height, width = planes[0].shape
    text = how["ome"].replace("{width}", str(width)).replace("{height}", str(height)).replace("{date}", how["date"])
    tifffile.imwrite(path, np.stack(planes), photometric="minisblack", description=text.encode(), metadata=None)


def coloured(planes: list[np.ndarray], how: dict) -> np.ndarray:
    """What an exported picture shows: each colour stretched to 8 bits in its own hue, and the scale bar drawn into it."""
    out = np.zeros((*planes[0].shape, 3))
    for plane, channel in zip(planes, how["channels"], strict=True):
        low, high = channel["range"]
        out += np.clip((plane.astype(float) - low) / (high - low), 0, 1)[..., None] * np.array(channel["rgb"]) * 255
    picture = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
    if "bar" in how:
        height, width = planes[0].shape
        draw, length = ImageDraw.Draw(picture), round(how["bar"]["um"] / how["um"])
        draw.rectangle((width - 20 - length, height - 28, width - 20, height - 22), fill=(255, 255, 255))
        draw.text((width - 20 - length, height - 46), f"{how['bar']['um']} um", fill=(255, 255, 255))
    return np.asarray(picture)


def write_rgb(path: Path, planes: list[np.ndarray], how: dict) -> None:
    tifffile.imwrite(path, coloured(planes, how), photometric="rgb")


def write_jpeg(path: Path, planes: list[np.ndarray], how: dict) -> None:
    Image.fromarray(coloured(planes, how)).save(path, "JPEG", quality=90)


def write_czi(path: Path, planes: list[np.ndarray], how: dict) -> None:
    """A CZI (ZISRAW) of one scene, uncompressed, with the names, the exposures and the pixel size ZEN records."""
    height, width = planes[0].shape
    kind, blocks, entries = {"uint8": 0, "uint16": 1}[planes[0].dtype.name], [], []

    def segment(name: bytes, body: bytes) -> bytes:
        size = -(-len(body) // 32) * 32
        return struct.pack("<16sqq", name, size, len(body)) + body.ljust(size, b"\0")

    position = 32 + 512
    for number, plane in enumerate(planes):
        entry = struct.pack("<2siqiiB5si", b"DV", kind, position, 0, 0, 0, b"", 3) + b"".join(
            struct.pack("<4siifi", axis, start, size, start, size)
            for axis, start, size in ((b"X", 0, width), (b"Y", 0, height), (b"C", number, 1)))
        head = (struct.pack("<iiq", 0, 0, plane.nbytes) + entry).ljust(256, b"\0")
        blocks.append(segment(b"ZISRAWSUBBLOCK", head + plane.astype(plane.dtype.newbyteorder("<")).tobytes()))
        entries.append(entry)
        position += len(blocks[-1])
    directory = segment(b"ZISRAWDIRECTORY", struct.pack("<i", len(entries)).ljust(128, b"\0") + b"".join(entries))
    channels = "".join(
        f'<Channel Id="Channel:{number}" Name="{escape(channel["name"])}"><Fluor>{escape(channel["name"])}</Fluor>'
        f'<ExposureTime>{round(channel["ms"] * 1e6)}</ExposureTime><PixelType>Gray{8 << kind}</PixelType></Channel>'
        for number, channel in enumerate(how["channels"]))
    scale = "".join(f'<Distance Id="{axis}"><Value>{how["um"] * 1e-6:.6g}</Value></Distance>' for axis in "XY")
    text = ('<?xml version="1.0" encoding="utf-8"?><ImageDocument><Metadata><Information><Image>'
            f'<PixelType>Gray{8 << kind}</PixelType><SizeX>{width}</SizeX><SizeY>{height}</SizeY><SizeC>{len(planes)}</SizeC>'
            f'<AcquisitionDateAndTime>{how["date"]}</AcquisitionDateAndTime><Dimensions><Channels>{channels}</Channels>'
            f'</Dimensions></Image></Information><Scaling><Items>{scale}</Items></Scaling></Metadata></ImageDocument>').encode()
    metadata = segment(b"ZISRAWMETADATA", struct.pack("<ii", len(text), 0).ljust(256, b"\0") + text)
    ident = hashlib.md5(path.name.encode()).digest()
    head = struct.pack("<iiii16s16siqqiq", 1, 0, 0, 0, ident, ident, 0, position, position + len(directory), 0, 0)
    path.write_bytes(segment(b"ZISRAWFILE", head.ljust(512, b"\0")) + b"".join(blocks) + directory + metadata)


def write_lif(path: Path, images: list[tuple[str, list[np.ndarray]]], how: dict) -> None:
    """A LIF of LAS X: every position of the experiment in one file, a series after the other."""
    names, memory = [], []
    for number, (name, planes) in enumerate(images):
        data = stacked(planes, how)
        depth, colours, height, width = data.shape
        item, plane = data.dtype.itemsize, data[0, 0].nbytes
        channels = "".join(
            f'<ChannelDescription DataType="0" ChannelTag="0" Resolution="{8 * item}" NameOfMeasuredQuantity="" Min="0" '
            f'Max="{(1 << 8 * item) - 1}" Unit="" LUTName="{channel["lut"]}" IsLUTInverted="0" BytesInc="{colour * plane}" '
            f'BitInc="0"/>' for colour, channel in enumerate(how["channels"]))
        axes = "".join(
            f'<DimensionDescription DimID="{axis}" NumberOfElements="{size}" Origin="0" Length="{(size - 1) * step * 1e-6:.6e}" '
            f'Unit="m" BitInc="0" BytesInc="{step_bytes}"/>' for axis, size, step, step_bytes in (
                (1, width, how["um"], item), (2, height, how["um"], item * width),
                (3, depth, how["step_um"], plane * colours)))
        names.append(f'<Element Name="{escape(name)}"><Data><Image TextDescription=""><ImageDescription><Channels>{channels}'
                     f'</Channels><Dimensions>{axes}</Dimensions></ImageDescription></Image></Data>'
                     f'<Memory Size="{data.nbytes}" MemoryBlockID="MemBlock_{number}"/></Element>')
        name_of_block = f"MemBlock_{number}".encode("utf-16-le")
        memory.append(struct.pack("<iiBqBi", 0x70, 14 + len(name_of_block), 0x2A, data.nbytes, 0x2A, len(name_of_block) // 2)
                      + name_of_block + data.astype(data.dtype.newbyteorder("<")).tobytes())
    text = (f'<LMSDataContainerHeader Version="2"><Element Name="{escape(path.name)}"><Data/><Memory Size="0" '
            f'MemoryBlockID="MemBlock_root"/><Children>{"".join(names)}</Children></Element></LMSDataContainerHeader>')
    head = text.encode("utf-16-le")
    with path.open("wb") as out:
        out.write(struct.pack("<iiBi", 0x70, 5 + len(head), 0x2A, len(head) // 2) + head)
        out.writelines(memory)


def write_qptiff(path: Path, planes: list[np.ndarray], how: dict) -> None:
    """A QPTIFF of a PhenoImager: a page for each colour of the whole slide, a thumbnail, and the same at half the size."""
    def about(kind: str, channel: dict | None) -> str:
        named = "" if channel is None else (
            f'<ExposureTime>{round(channel["ms"] * 1000)}</ExposureTime><Name>{escape(channel.get("dye", channel["name"]))}</Name>'
            + (f'<Biomarker>{escape(channel["name"])}</Biomarker>' if "dye" in channel else ""))
        return ('<?xml version="1.0" encoding="utf-16"?><PerkinElmer-QPI-ImageDescription><DescriptionVersion>2'
                f'</DescriptionVersion><ImageType>{kind}</ImageType><IsUnmixedComponent>False</IsUnmixedComponent>{named}'
                '</PerkinElmer-QPI-ImageDescription>')

    with tifffile.TiffWriter(path, bigtiff=True) as out:
        def write(page: np.ndarray, kind: str, channel: dict | None, um: float) -> None:
            out.write(page, photometric="rgb" if page.ndim == 3 else "minisblack", software="PerkinElmer-QPI", metadata=None,
                      tile=None if page.ndim == 3 else (256, 256), resolution=(1e4 / um,) * 2, resolutionunit="CENTIMETER",
                      description=about(kind, channel))

        for plane, channel in zip(planes, how["channels"], strict=True):
            write(plane, "FullResolution", channel, how["um"])
        small = np.clip(planes[0][::8, ::8].astype(float) / max(np.percentile(planes[0], 99.5), 1) * 255, 0, 255)
        write(np.repeat(small.astype(np.uint8)[..., None], 3, -1), "Thumbnail", None, how["um"] * 8)
        for plane, channel in zip(planes, how["channels"], strict=True):
            write(plane[::2, ::2], "ReducedResolution", channel, how["um"] * 2)


def write_ndpi(path: Path, planes: list[np.ndarray], how: dict) -> None:
    """An NDPI of a slide scanner: a TIFF whose offsets are 8 bytes long, one JPEG picture, and the maker's own tags."""
    picture = io.BytesIO()
    Image.fromarray(planes[0]).save(picture, "JPEG", quality=90, subsampling=0)
    data, (height, width) = picture.getvalue(), planes[0].shape[:2]
    make, at, extra = b"Hamamatsu\0", 12, b""
    entries: list[tuple[int, int, int, bytes]] = []
    count = 16
    after = at + len(data) + 2 + count * 12 + 8 + count * 4

    def long(tag: int, value: int, kind: int = 4) -> None:
        entries.append((tag, kind, 1, struct.pack("<I" if kind == 4 else "<Hxx", value)))

    def apart(tag: int, kind: int, number: int, value: bytes) -> None:
        nonlocal extra
        entries.append((tag, kind, number, struct.pack("<I", after + len(extra))))
        extra += value + b"\0" * (len(value) % 2)

    long(256, width)
    long(257, height)
    apart(258, 3, 3, struct.pack("<HHH", 8, 8, 8))
    long(259, 7, 3)
    long(262, 6, 3)
    apart(271, 2, len(make), make)
    long(273, at)
    long(277, 3, 3)
    long(278, height)
    long(279, len(data))
    apart(282, 5, 1, struct.pack("<II", round(1e4 / how["um"]), 1))
    apart(283, 5, 1, struct.pack("<II", round(1e4 / how["um"]), 1))
    long(296, 3, 3)
    long(65420, 1)
    entries.append((65421, 11, 1, struct.pack("<f", 20.0)))
    long(65427, 0)
    body = struct.pack("<H", len(entries)) + b"".join(struct.pack("<HHI", *entry[:3]) + entry[3] for entry in entries)
    path.write_bytes(struct.pack("<2sHQ", b"II", 42, at + len(data)) + data + body + struct.pack("<Q", 0)
                     + b"\0" * 4 * len(entries) + extra)


WRITERS: dict[str, Callable[[Path, list[np.ndarray], dict], None]] = {
    "gray": write_gray, "imagej": write_imagej, "ome": write_ome, "rgb": write_rgb, "jpeg": write_jpeg, "czi": write_czi,
    "qptiff": write_qptiff, "ndpi": write_ndpi}
FORMS = {*WRITERS, "whole", "copy", "lif", "inside"}


class Made(NamedTuple):
    """A file of an experiment, and the hashes of the values of its colours; none where it holds a stack, or packs them with loss."""
    path: Path
    values: list[str]


def slide(sources: dict, parts: list[dict], cache: Path, how: dict) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """The tissue of several animals on one slide: the crops side by side, with the bare glass between them."""
    taken = [[crop(sources, take, cache) for take in part["of"]] for part in parts]
    height, width = taken[0][0].shape
    columns, gap = how["columns"], how["gap"]
    rows = -(-len(taken) // columns)
    planes = []
    for colour in range(len(taken[0])):
        plane = np.full((rows * (height + gap) + gap, columns * (width + gap) + gap), how["glass"], taken[0][colour].dtype)
        for number, part in enumerate(taken):
            top, left = gap + number // columns * (height + gap), gap + number % columns * (width + gap)
            plane[top:top + height, left:left + width] = part[colour]
        planes.append(plane)
    return planes, [plane for part in taken for plane in part]


def exposed(planes: list[np.ndarray], times: list[float]) -> list[np.ndarray]:
    """The same field with other exposures: the values of a colour multiplied, and cut off where the camera is full."""
    return [np.minimum(np.round(plane.astype(float) * by), np.iinfo(plane.dtype).max).astype(plane.dtype)
            for plane, by in zip(planes, times, strict=True)]


def written(planes: list[np.ndarray], file: dict, how: dict) -> list[np.ndarray]:
    """The colours of a file as they stand in it, where every colour is one plane without loss."""
    if file["as"] in ("lif", "ndpi", "jpeg") or len(planes) > len(how.get("channels", planes)):
        return []
    return [coloured(planes, how)] if file["as"] == "rgb" else planes


def build(listed: dict, experiment: dict, folder: Path, cache: Path) -> list[Made]:
    """Writes the files of an experiment below `folder`, under the names a researcher would choose. What stands there already is
    written anew."""
    sources, made = listed["sources"], []
    for file in experiment["files"]:
        path, how = folder / file["path"], {**experiment.get("forms", {}).get(file["as"], {}), **file.get("how", {})}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        if file["as"] in ("whole", "copy"):
            name, index = file["of"][0][:2]
            fetched = recorded(sources[name], index, cache, file["pixels"])
            if file["as"] == "copy":  # One public file stands for several: its name behind its end makes each a file of its own.
                shutil.copyfile(fetched, path)
                with path.open("ab") as out:
                    out.write(file["path"].encode())
            else:
                os.link(fetched, path)  # The same bytes: they take no room twice.
            made.append(Made(path, value_hashes([decoded(sources[name], fetched)]) if path.suffix == ".tif" else []))
            continue
        if file["as"] == "lif":
            images = [(part["name"], [crop(sources, take, cache) for take in part["of"]]) for part in file["parts"]]
            planes = taken = [plane for _, planes in images for plane in planes]
        elif file["as"] == "qptiff":
            planes, taken = slide(sources, file["parts"], cache, how)
        else:
            planes = taken = [crop(sources, take, cache) for take in file["of"]]
        if (found := pixels(taken)) != file["pixels"]:
            raise SystemExit(f"{experiment['id']} {file['path']}: not the recorded pixels ({found})")
        if "times" in how:
            planes = exposed(planes, how["times"])
        if file["as"] == "lif":
            write_lif(path, images, how)
        elif file["as"] == "inside":  # The public file itself with the pixels of another field of the same study.
            base = sources[how["base"]]
            data = bytearray(recorded(base, how, cache, how["file"]).read_bytes())
            put = np.stack(planes, -1)
            if put.shape != tuple(base["shape"]) or put.dtype != np.dtype(base["dtype"]):
                raise SystemExit(f"{file['path']}: the pixels do not fit into {how['base']}")
            data[base["at"]:base["at"] + put.nbytes] = put.tobytes()
            path.write_bytes(data)
        else:
            WRITERS[file["as"]](path, planes, how)
        made.append(Made(path, value_hashes(written(planes, file, how))))
    return made


if __name__ == "__main__":
    sys.exit("Use scripts/flow_yardsticks.py build")
