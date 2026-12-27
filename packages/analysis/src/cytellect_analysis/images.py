"""Bounded TIFF input and display-only rendering."""
import hashlib
import io
import math
import struct
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import tifffile
from defusedxml import ElementTree
from PIL import Image

from .display_contracts import PreviewDisplayMetadata, PreviewPlaneDisplay
from .pixel_values import is_plane
from .plane_pictures import (
    LONGEST_SIDE,
    drawn_as_before,
    gray_picture,
    means_of_squares,
    reduction,
)
from .steps import step_done

MAX_SIDE = 4096
# Far beyond what is written for one field: the pages of a file with those nested in them, their tags, and the bytes of the
# values that the library loads with each page.
MAX_PAGES, MAX_TAGS, MAX_VALUES = 10_000, 1_000_000, 16 * 1024 * 1024
# Tiles of one plane: 4,096 pixels a side in tiles of 16, the smallest that the format allows.
MAX_TILES = 65_536
# ImageJ keeps all that it was told about an experiment in the second one, as bytes: they may be as long as the file.
SUB_PAGES, IMAGEJ_METADATA = 330, 50839
LOADED = tifffile.TIFF.TAG_LOAD | tifffile.TIFF.TAG_ATTRIBUTES.keys()
VALUE_FORMS = {1: "B", 2: "B", 3: "H", 4: "I", 5: "2I", 6: "b", 7: "B", 8: "h", 9: "i", 10: "2i", 11: "f", 12: "d", 13: "I", 16: "Q",
               17: "q", 18: "Q"}


class ImageRefused(ValueError):
    """A sound file of a kind that is not read, with the numbers of the file its cause is about (`z=21`)."""

    def __init__(self, cause: str, **found: int):
        super().__init__(cause)
        self.found = found


def _check_pages(path: Path) -> None:
    """Refuse pages that lead back, and more pages, tags or values than a field can have, before the library reads them."""
    with path.open("rb") as file:
        size, head = path.stat().st_size, file.read(16)
        order = {b"II": "<", b"EP": "<", b"MM": ">"}.get(head[:2])
        if order is None or len(head) < 16:
            return  # not a TIFF, or one without a page: the library says so
        big = struct.unpack_from(f"{order}H", head, 2)[0] == 43
        count_form, tag_form, link_form = (f"{order}Q", f"{order}HHQ8s", f"{order}Q") if big else (f"{order}H", f"{order}HHI4s", f"{order}I")
        count_bytes, tag_bytes, link_bytes = map(struct.calcsize, (count_form, tag_form, link_form))
        pages = tags = values = metadata = 0

        def add(page: int, nested: bool) -> int | None:
            """Counts what the library loads with a page and those nested in it. Says where the tags of the page end."""
            nonlocal pages, tags, values, metadata
            file.seek(page)
            head = file.read(count_bytes)
            count = struct.unpack(count_form, head)[0] if len(head) == count_bytes else None
            if count is None or count > 4096:
                return None  # broken here: the library takes it for the end of the chain
            directory = file.read(count * tag_bytes)
            pages, tags, inside = pages + (not nested), tags + count, list[tuple[str, int, bytes]]()
            for code, kind, number, field in struct.iter_unpack(tag_form, directory[:len(directory) // tag_bytes * tag_bytes]):
                form = VALUE_FORMS.get(kind)
                if code not in LOADED or form is None:
                    continue
                length = number * struct.calcsize(form)
                if length > link_bytes:  # elsewhere in the file, or the tag is broken and the library leaves it out
                    place = struct.unpack(link_form, field)[0]
                    if place < 8 or place + length > size:
                        continue
                    if code == IMAGEJ_METADATA and kind == 1:
                        metadata += length
                    else:
                        values += length
                if code == SUB_PAGES and not nested:
                    # Every number is one for the library, also of a pair, and wherever it leads.
                    pages += length // struct.calcsize(form[-1])
                    inside.append((form[-1], length, field))
            if pages > MAX_PAGES or tags > MAX_TAGS or values > MAX_VALUES or metadata > max(MAX_VALUES, size):
                raise ValueError("invalid_pages")
            for form, length, field in inside:
                if length > link_bytes:
                    file.seek(struct.unpack(link_form, field)[0])
                    field = file.read(length)
                for (place,) in struct.iter_unpack(order + form, field[:length]):
                    if 8 <= place < size:
                        add(int(place), nested=True)
            return page + count_bytes + count * tag_bytes

        link, page, seen = struct.unpack_from(link_form, head, 8 if big else 4)[0], 0, set[int]()
        while 0 < link < size:
            if link in seen:
                # The library, too, ends the chain at a page that names itself. Any other loop it follows up to the 100th
                # page, and how many pages it then keeps depends on the length of the loop.
                if link == page and len(seen) < 100:
                    return
                raise ValueError("invalid_pages")
            seen.add(page := link)
            end = add(page, nested=False)
            # Where the file ends within the tags, the library takes its last bytes for the link.
            if end is None or (at := min(end, size - link_bytes)) < page + count_bytes:
                return
            file.seek(at)
            link = struct.unpack(link_form, file.read(link_bytes))[0]


@contextmanager
def open_tiff(path: Path) -> Iterator[tifffile.TiffFile]:
    """A TIFF with a known, limited number of pages. References to other files are never followed."""
    _check_pages(Path(path))
    # In a file that calls itself one of these, the library would change its pages after it has read them, or make up more.
    with tifffile.TiffFile(path, _multifile=False, is_lsm=False, is_ndpi=False, is_scanimage=False) as tif:
        len(tif.pages)  # only a question about all pages makes the library end a chain at a page that names itself
        yield tif


def read_pixels(series: tifffile.TiffPageSeries) -> np.ndarray:
    """The pixels of a series. What the library would return without pixels of the file behind it, or would unpack to far
    more than the image, is refused first."""
    page = series.keyframe
    if page.samplesperpixel > 1 and page.planarconfig not in (1, 2):
        raise ValueError("invalid_planes")  # neither together nor apart: it fills one plane and leaves the others as they were
    if page.is_tiled and (max(page.tilelength, page.tilewidth) > MAX_SIDE or page.tiledepth > 1
                          or math.prod(page.chunked) > MAX_TILES * max(page.samplesperpixel, 1)):
        raise ValueError("invalid_tiles")
    # One page in one piece is read whole or not at all. Of strips, tiles or several pages the library makes an array of its
    # own, and leaves in it what the memory held before wherever it reads nothing.
    whole = len(series.pages) == 1 and page.is_contiguous
    return series.asarray(out=None if whole else np.zeros(series.shape, series.dtype))


def beside_pixels(series: tifffile.TiffPageSeries) -> int:
    """How many bytes of memory read_pixels takes for what is not the image, beyond what a multiple of its own size covers. A tile
    is unpacked as a whole, however little of it belongs to the image, and what is packed can be longer than the pixels."""
    page, image = series.keyframe, math.prod(series.shape) * series.dtype.itemsize
    unpacked = math.prod(page.chunks) * math.prod(page.chunked) * series.dtype.itemsize * len(series.pages) if page.is_tiled else 0
    packed = sum(sum(one.databytecounts) for one in series.pages if one is not None)
    return 3 * max(unpacked - image, 0) + max(packed - image, 0)


def described_channels(image, pixel) -> list:
    """The channels an OME file describes: in Pixels, or beside it as LogicalChannel, as was done until 2009. They need
    not be as many as SizeC, which alone says how many there are: OME lets channels go undescribed."""
    def named(parent, name):
        return [node for node in parent if node.tag.rsplit("}", 1)[-1] == name]
    return named(pixel, "Channel") or named(image, "LogicalChannel")


def channel_names(image, pixel, count: int) -> list[str | None]:
    """The names of the `count` channels, in the order of the planes. Where the descriptions are not one for each channel, or
    state another order of their own (ChannelComponent, until 2009), a name could stand at the wrong image: none is given."""
    channels = described_channels(image, pixel)
    places = [[part.get("Index") for part in channel if part.tag.rsplit("}", 1)[-1] == "ChannelComponent"] for channel in channels]
    if len(channels) != count or any(places) and places != [[str(index)] for index in range(count)]:
        return [None] * count
    return [channel.get("Name", "").strip() or None for channel in channels]


def _validate_ome_planes(tif, root, *, max_channels=3):
    """Reject incomplete acquisitions before tifffile can synthesize zero planes.

    This deliberately supports only one grayscale 2D image, with one IFD per
    acquired channel. OME's optional TiffData defaults are resolved explicitly.
    """
    images = [node for node in root if node.tag.rsplit("}", 1)[-1] == "Image"]
    pixels = [node for image in images for node in image if node.tag.rsplit("}", 1)[-1] == "Pixels"]
    if len(images) > 1:
        raise ImageRefused("single_series_required", images=len(images))
    if not images and any(node.tag.rsplit("}", 1)[-1] == "BinaryOnly" for node in root):
        raise ValueError("external_ome_files_unsupported")  # Its description is in a companion file.
    if len(pixels) != 1:
        raise ValueError("invalid_ome_metadata")
    pixel = pixels[0]
    try:
        dims = {axis: int(pixel.attrib[f"Size{axis}"]) for axis in "XYZTC"}
    except (KeyError, ValueError) as exc:
        raise ValueError("invalid_ome_metadata") from exc
    if min(dims.values()) < 1:
        raise ValueError("invalid_dimensions")
    if dims["Z"] > 1 or dims["T"] > 1:
        raise ImageRefused("only_2d_supported", z=dims["Z"], t=dims["T"])
    if dims["C"] > max_channels:
        raise ImageRefused("channel_limit", channels=dims["C"])
    if max(dims["X"], dims["Y"]) > MAX_SIDE:
        raise ImageRefused("side_limit", width=dims["X"], height=dims["Y"])
    kind = pixel.attrib.get("Type") or pixel.attrib.get("PixelType", "").lower()  # PixelType: until 2009.
    if not kind:
        raise ValueError("invalid_ome_metadata")
    if kind not in ("uint8", "uint16"):
        raise ValueError("uint8_or_uint16_required")
    order = pixel.attrib.get("DimensionOrder", "")
    if not order.startswith("XY") or set(order) != set("XYZTC") or len(order) != 5:
        raise ValueError("invalid_ome_metadata")
    channels = described_channels(images[0], pixel)
    records = [node for node in pixel if node.tag.rsplit("}", 1)[-1] == "TiffData"]
    try:
        if any(int(channel.get("SamplesPerPixel", "1")) != 1 for channel in channels):
            raise ValueError("grayscale_axes_required")
        if not records or len(tif.pages) != dims["C"]:
            raise ValueError("ome_plane_coverage_invalid")
        mapping: dict[int, int] = {}
        for record in records:
            attrs = record.attrib
            if int(attrs.get("FirstZ", "0")) != 0 or int(attrs.get("FirstT", "0")) != 0:
                raise ValueError("ome_plane_coverage_invalid")
            first = int(attrs.get("FirstC", "0"))
            ifd = int(attrs.get("IFD", "0"))
            count = int(attrs.get("PlaneCount", attrs.get("NumPlanes", "1" if "IFD" in attrs else str(len(tif.pages)))))  # NumPlanes: until 2009.
            if first < 0 or ifd < 0 or count < 1 or first + count > dims["C"] or ifd + count > len(tif.pages):
                raise ValueError("ome_plane_coverage_invalid")
            for offset in range(count):
                if first + offset in mapping or ifd + offset in mapping.values():
                    raise ValueError("ome_plane_coverage_invalid")
                mapping[first + offset] = ifd + offset
        if set(mapping) != set(range(dims["C"])):
            raise ValueError("ome_plane_coverage_invalid")
    except (TypeError, OverflowError) as exc:
        raise ValueError("invalid_ome_metadata") from exc
    for index in mapping.values():
        page = tif.pages[index]
        if (page.shape != (dims["Y"], dims["X"]) or page.dtype != np.dtype(kind)
                or page.samplesperpixel != 1):
            raise ValueError("ome_plane_metadata_mismatch")
        # Empty or out-of-file strips may otherwise decode as missing pixels.
        if not page.dataoffsets or len(page.dataoffsets) != len(page.databytecounts):
            raise ValueError("ome_plane_data_incomplete")
        if any(offset <= 0 or size <= 0 or offset + size > tif.filehandle.size
               for offset, size in zip(page.dataoffsets, page.databytecounts, strict=True)):
            raise ValueError("ome_plane_data_incomplete")
    return mapping


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
            step_done()
    return h.hexdigest()

def read_tiff(path: Path, *, legacy=False, channel_indices=None, every_channel=False, max_channels=3) -> np.ndarray:
    """One plane, or with `channel_indices` (or `every_channel`, as the file orders them) a stack of planes."""
    with open_tiff(path) as tif:
        if tif.is_ome:
            xml = tif.ome_metadata
            if not xml or len(xml) > 4 * 1024 * 1024:
                raise ValueError("invalid_ome_metadata")
            root = ElementTree.fromstring(xml)
            root_uuid = root.attrib.get("UUID", "").strip()
            for reference in root.iter():
                if reference.tag.rsplit("}", 1)[-1] != "UUID":
                    continue
                referenced_uuid = (reference.text or "").strip()
                if (reference.attrib.get("FileName") or referenced_uuid) and (
                        not root_uuid or referenced_uuid != root_uuid):
                    raise ValueError("external_ome_files_unsupported")
            # OME may name its own original file. Exact UUID identity, never
            # the user-supplied FileName, establishes this self reference.
            # _multifile=False still prohibits resolving another filesystem path.
            ome_mapping = _validate_ome_planes(tif, root, max_channels=max_channels)
        if len(tif.series) > 1:
            raise ImageRefused("single_series_required", images=len(tif.series))
        if not tif.series:
            raise ValueError("image_required")
        series = tif.series[0]
        shape, axes = series.shape, series.axes
        if series.dtype in (np.dtype("uint32"), np.dtype("int32")):
            raise ValueError("label_image_type")  # what label images are saved as
        if series.dtype not in (np.dtype("uint8"), np.dtype("uint16")):
            raise ValueError("uint8_or_uint16_required")
        named = [axis for axis in axes if axis in "TCZYXS"]
        # A description made by another program can hold any numbers, also fractions, and name an axis twice.
        if len(axes) != len(shape) or any(n != int(n) or n < 1 for n in shape) or len(set(named)) != len(named):
            raise ValueError("invalid_dimensions")
        pages = int(math.prod(length for axis, length in zip(axes, shape, strict=True) if axis not in "TCZYXS"))
        if pages > 1:
            raise ImageRefused("pages_without_a_meaning", pages=pages)
        dims = dict(zip(axes, shape, strict=True))
        if any(dims.get(axis, 1) != 1 for axis in "ZT"):
            raise ImageRefused("only_2d_supported", z=dims.get("Z", 1), t=dims.get("T", 1))
        if len(dims) != len(axes) or "Y" not in dims or "X" not in dims:
            raise ValueError("invalid_dimensions")
        if max(dims["Y"], dims["X"]) > MAX_SIDE:
            raise ImageRefused("side_limit", width=dims["X"], height=dims["Y"])
        if legacy and axes in ("YXS", "SYX") and dims["S"] in (3, 4) and series.dtype == np.uint8:
            if channel_indices is not None:
                raise ValueError("rgb_channel_mapping_unsupported")
            return np.take(read_pixels(series), [0, 1, 2], axis=axes.index("S")).max(axis=axes.index("S"))
        if "S" in dims:
            raise ValueError("grayscale_axes_required")
        if any(axis not in "TCZYX" for axis in axes):
            raise ValueError("invalid_dimensions")
        if every_channel and tif.is_ome and dims.get("C", 1) > 1:
            channel_indices = list(range(dims["C"]))
        if channel_indices is None and dims.get("C", 1) > 1:
            raise ImageRefused("explicit_channels_required", channels=dims["C"])
        if channel_indices is not None:
            count = dims.get("C", 0)
            if (not tif.is_ome or count not in range(2, max_channels + 1) or
                    not isinstance(channel_indices, (tuple, list)) or
                    any(type(i) is not int for i in channel_indices) or
                    sorted(channel_indices) != list(range(count))):
                raise ValueError("explicit_two_or_three_channel_ome_mapping_required")
        if "".join(axis for axis in axes if axis not in "TCZ") != "YX":
            raise ValueError("yx_required")
        if tif.is_ome:
            # Verify the library resolved every declared plane to the exact IFD;
            # never accept its warning-and-zero-fill recovery for damaged OME.
            resolved = list(series.pages)
            if (len(resolved) != len(ome_mapping)
                    or any(page is None or page.offset != tif.pages[ome_mapping[i]].offset
                           for i, page in enumerate(resolved))):
                raise ValueError("ome_plane_coverage_invalid")
        array = read_pixels(series)
        for axis in "TZ":
            if axis in axes:
                index = axes.index(axis)
                array = np.take(array, 0, axis=index)
                axes = axes.replace(axis, "")
        if "C" in axes:
            if channel_indices is None:
                array = np.take(array, 0, axis=axes.index("C"))
                axes = axes.replace("C", "")
            else:
                return np.stack([np.take(array, i, axis=axes.index("C")) for i in channel_indices])
        if axes != "YX" or array.ndim != 2:
            raise ValueError("yx_required")
        return array


def _between(counts: np.ndarray, first: int, percent: float) -> float:
    """np.percentile of whole numbers, from how often each of them occurs: the same arithmetic between two values."""
    until, last = np.cumsum(counts), int(counts.sum()) - 1
    place = percent / 100 * last
    below = math.floor(place)
    a, b = (float(first + int(np.searchsorted(until, min(index, last), side="right"))) for index in (below, below + 1))
    part = place - below
    return b - (b - a) * (1 - part) if part >= .5 else a + (b - a) * part


def _gray(plane: np.ndarray, low: float, high: float, gain: float) -> tuple[np.ndarray, float, float]:
    """One plane as 8-bit gray, and the two values at its percentiles. The values of a camera are whole numbers and are
    looked up in a table: the same picture as calculating every pixel, several times faster."""
    first, last = (int(plane.min()), int(plane.max())) if plane.dtype.kind in "ui" else (0, 2**16)
    whole = last - first < 2**16
    if whole:
        if plane.dtype.kind == "i":
            places = plane.astype(np.int64)
            places -= first  # In place: not every computer reuses the memory of the array before.
        else:
            places = plane - plane.dtype.type(first)
        counts = np.bincount(places.ravel())
        lo, hi = (_between(counts, first, percent) for percent in (low, high))
        values = np.arange(first, last + 1, dtype=float)
    else:
        lo, hi = (float(value) for value in np.percentile(plane, [low, high]))
        values = plane.astype(float)
    shown = (np.clip((values - lo) / max(hi - lo, 1) * gain, 0, 1) * 255).astype(np.uint8)
    return shown[places] if whole else shown, lo, hi


# The longest side of a small picture: for a list of images, and for one that is open while its full size is on its way.
# The range of a list's picture: a few very bright or dark pixels (a scale bar, a defect of the camera) do not hide the rest of it.
LIST_RANGE = (0.2, 99.8)
REDUCED_SIDES = {"small": 256, "reduced": 1024}


def reduced_picture(picture: np.ndarray, side: int) -> np.ndarray:
    """An 8-bit gray picture made smaller by a whole number: every pixel is the mean of a square of pixels, at the edge of
    those that exist. For the screen only; nothing is measured on it."""
    by = reduction(picture.shape, side)
    return picture if by == 1 else means_of_squares(picture, by)


def render_preview_with_display(
    channels: dict[str, np.ndarray], channel="merge", low=0., high=100., gain=1.,
    *, field_id: str = "", legacy: bool = False, composite: bool | None = None, side: int | None = None,
) -> tuple[bytes, PreviewDisplayMetadata]:
    """Return pixels and their display transform together, without mutating inputs. With ``side`` a gray picture is made
    smaller; its brightness follows from all pixels all the same."""
    if not 0 <= low < high <= 100 or not 0.1 <= gain <= 10:
        raise ValueError("invalid_display_settings")
    merge = channel == "merge" if composite is None else composite
    ids = [c for c in ("ncl", "gfp", "dapi") if c in channels] if merge else [channel]
    if not ids or any(c not in channels for c in ids):
        raise ValueError("invalid_display_channels")
    if any(not drawn_as_before(channels[c]) for c in ids):
        return _any_picture(channels, ids, channel, merge, low, high, gain, field_id, legacy, side or LONGEST_SIDE)
    planes: list[PreviewPlaneDisplay] = []

    def scale(c):
        a = channels[c]
        if a.ndim != 2 or not a.size or a.dtype.kind not in "uif" or not np.isfinite(a).all():
            raise ValueError("invalid_display_pixels")
        shown, lo, hi = _gray(a, low, high, gain)
        span = max(hi - lo, 1)
        minimum, maximum = float(a.min()), float(a.max())
        planes.append(PreviewPlaneDisplay(
            channel_id=c, dtype=str(a.dtype),
            value_basis="legacy-imported" if legacy else "native-grayscale",
            source_min=minimum, source_max=maximum,
            percentile_low_value=lo, percentile_high_value=hi,
            normalization_span=float(span), display_black_value=lo,
            display_white_value=float(lo + span / gain), constant_plane=minimum == maximum,
        ))
        return shown
    if merge:
        zero = np.zeros_like(next(iter(channels.values())), dtype=np.uint8)
        image = Image.fromarray(np.stack([scale(c) if c in channels else zero for c in ("ncl", "gfp", "dapi")], axis=-1))
    else:
        # One gray plane: the same display values as three equal RGB planes, a third of the data to encode
        # (#317 A7). A browser draws a grayscale PNG with R = G = B.
        gray = scale(channel)
        image = Image.fromarray(gray if side is None else reduced_picture(gray, side), mode="L")
    stream = io.BytesIO()
    # Fast compression: previews travel over loopback or a LAN; encoding time, not size, made opening slow.
    image.save(stream, format="PNG", compress_level=1)
    return stream.getvalue(), PreviewDisplayMetadata(
        field_id=field_id, requested_channel=channel, composite=merge,
        low_percentile=low, high_percentile=high, gain=gain, planes=planes,
    )


def _any_picture(channels, ids, channel, merge, low, high, gain, field_id, legacy, side) -> tuple[bytes, PreviewDisplayMetadata]:
    """The picture of planes of other types than 8 and 16 bits, or beyond 4,096 px, which it shows smaller."""
    if any(not is_plane(channels[c]) or not channels[c].size for c in ids):
        raise ValueError("invalid_display_pixels")
    grays, planes = {}, []
    for c in ids:
        grays[c], shown = gray_picture(channels[c], low, high, gain, side)
        planes.append(PreviewPlaneDisplay(channel_id=c, dtype=str(channels[c].dtype),
                                          value_basis="legacy-imported" if legacy else "native-grayscale", **shown))
    black = np.zeros_like(grays[ids[0]])
    image = (Image.fromarray(np.stack([grays.get(c, black) for c in ("ncl", "gfp", "dapi")], axis=-1)) if merge
             else Image.fromarray(grays[channel], mode="L"))
    stream = io.BytesIO()
    image.save(stream, format="PNG", compress_level=1)
    return stream.getvalue(), PreviewDisplayMetadata(
        field_id=field_id, requested_channel=channel, composite=merge,
        low_percentile=low, high_percentile=high, gain=gain, planes=planes,
    )


def render_preview(channels: dict[str, np.ndarray], channel="merge", low=0., high=100., gain=1.) -> bytes:
    return render_preview_with_display(channels, channel, low, high, gain)[0]
