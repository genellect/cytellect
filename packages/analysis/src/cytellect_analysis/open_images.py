"""Any file that a researcher brings: the pictures inside, what the file records about each, and their planes.

Nothing is judged here. What a file begins with, never its name, says which reader is tried first. When one cannot read it, the
next is tried, and only when none of them can is there no picture in the file. What a file does not record is None: no stain,
size or setting is guessed. Whatever the format, five rules hold, and each has its place:

1. That something is missing is said when it is proven (``_proven``; ``region`` in CytellectImages.java): bytes that a pixel needs
   are not there, or cannot be unpacked. What a file says of its own length, an end mark or any other number, is only a reason to
   look. What is whole is read. A plane that is not is named (``MissingPlane``), and never filled in.
2. A name in a record means one file (``_Chosen``): the one that lies where the record says, or that has the mark which the record
   gives it. When there is none, the name is told as missing (``absent``), and no other file is taken for it. Only files below the
   folder ``within`` are opened.
3. An axis keeps its meaning (``_arranged``). Rows that are moments are times, rows that are heights belong to one picture that
   stands upright (``upright``), and planes whose difference the file does not say are marked (``unnamed``).
4. A plane keeps the values of the file, whatever their type (``_colours``), also when the file is changed or deleted later
   (``_values``). Red, green and blue are only made of what is no measurement: luminance, inks, and numbers that are proven to
   be the names of colours.
5. A number in a file counts as far as the file can bear it out (``_borne_out``): nothing here is counted further than that.
"""
from __future__ import annotations

import bisect
import filecmp
import glob
import io
import itertools
import json
import math
import os
import queue
import re
import struct
import subprocess
import sys
import tempfile
import threading
import unicodedata
import zlib
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cached_property, partial
from pathlib import Path
from typing import Any

import numpy as np
import tifffile

from .acquisition_record import channel_settings, light_on, scanned_by
from .import_files import folder_of
from .pixel_size import MAX_TEXT, beside_the_size, plausible_size, tiff_pixel_size

Read = Callable[[dict[str, int]], np.ndarray]  # gives a plane by its place along the axes of the file
METRES_TO_UM = 1e6
RED_GREEN_BLUE = ("Red", "Green", "Blue")


class NoPicture(ValueError):
    """No reader finds a picture in the file. ``tried`` says what each of them said, ``absent`` what belongs to the file and
    does not lie beside it. ``why``: "unknown" (no reader knows the format), "damaged" (one knows it and reads no plane),
    "cut_off" (the file ends before its first plane does), "companions_missing", "reader_missing" (no Fiji here), "empty"."""

    def __init__(self, tried: Mapping[str, str] | None = None, absent: tuple[str, ...] = (), why: str = "unknown"):
        super().__init__("no_picture")
        self.tried, self.absent, self.why = dict(tried or {}), absent, why


class OutOfRoom(MemoryError):
    """The memory or the time that the general reader has ended while a file was read. It says nothing about what the file
    holds. ``why``: "memory" or "time"."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


class NotThisFormat(ValueError):
    """The file is not of the format that this reader is for."""


class MissingPlane(ValueError):
    """The file says that it has this plane, and does not hold it, or not all of it."""


class CutOff(MissingPlane):
    """The file ends before a plane does, as after a copy that stopped: bytes that its pixels need are not there. A reader that
    says it when it opens a file found that so of all planes."""


class Alone(ValueError):
    """The file only names those that have the pixels, and none of them lies beside it. ``absent``: their names."""

    def __init__(self, absent: Iterable[str]):
        super().__init__("nothing_that_it_names_is_there")
        self.absent = tuple(sorted(absent))


class Endless(ValueError):
    """The parts of a file follow each other in a ring: whoever reads them does not come to an end."""


@dataclass(frozen=True)
class Channel:
    """One colour of a picture, as the file names it."""
    name: str | None = None
    dye: str | None = None
    excitation_nm: float | None = None
    emission_nm: float | None = None
    transmitted: bool = False  # light through the sample (bright field, DIC), not fluorescence
    # How it was taken, for the acquisition record (ChannelAcquisition says what each of them is).
    exposure_ms: float | None = None
    gain: float | None = None
    digital_gain: float | None = None
    binning: str | None = None
    detector: str | None = None
    light_power: float | None = None
    pinhole_um: float | None = None
    scanned: bool | None = None
    # The exposure and the gain that were read here before 2026-12-25, where that is something else.
    before: tuple[float | None, float | None] | None = None
    marker: bool = False  # the file says what the colour shows (``name``) apart from its dye (import_planes.said_of)


@dataclass(frozen=True)
class Picture:
    """One position, scene or series of a file."""
    name: str
    sizes: Mapping[str, int]  # of C, Z, T, Y and X
    dtype: np.dtype
    channels: tuple[Channel, ...]
    bits: int | None = None  # that the detector used
    pixel_size_um: tuple[float, float] | None = None  # along X and Y
    # What the resolution of a TIFF amounts to for a pixel, and its unit, where nothing says that this is the size (beside_the_size).
    resolution: tuple[float, str | None] | None = None
    z_step_um: float | None = None
    time_step_s: float | None = None  # None also when it changes, as for a pause in the middle: then the moments differ from it
    moments_s: tuple[float, ...] = ()  # when each image along T was taken, from the first one on, where the file records it
    magnification: float | None = None
    numerical_aperture: float | None = None
    acquired: str | None = None  # date and time as the file writes them, without a time zone conversion
    colours: bool = False  # the channels are the red, green and blue of one colour picture: a colour camera, or an export
    beside: str | None = None  # what a file holds beside its images: "label", "macro", "thumbnail", "reference"
    # The axis (C, Z or T) under which planes are given whose difference the file does not say. Up to four are given as
    # colours, more along Z: nobody knows that they are heights, so they are never to be put together.
    unnamed: str = ""
    place_um: tuple[float, float] | None = None  # of the stage, along X and Y
    height_um: float | None = None  # where the focus stood for a picture of one plane: the other heights may lie in other files
    series: int = 0  # of the image of the file that it comes from. Pictures of one image differ in their turn alone:
    turn: Mapping[str, int] = field(default_factory=dict)  # its place along the axes that only repeat the image (FURTHER)
    made_from: str | None = None  # the picture of the file that it was computed from
    upright: bool = False  # its rows are heights, one below the other: a section that stands upright, with the size of its pixels along X and Z
    samples: int = 1  # how many channels in a row are the red, green and blue of one colour: a colour camera behind each filter
    inverted: bool = False  # the file shows its large values as dark
    files: tuple[str, ...] = ()  # where a file names others: those that hold this picture, when it is known
    where: Any = field(default=None, repr=False, compare=False)  # how its planes are found

    @property
    def planes(self) -> int:
        return math.prod(self.sizes[axis] for axis in "CZT")


def _number(value: Any) -> float | None:
    """A finite number, also when the file writes it with a decimal comma."""
    if isinstance(value, str):
        # "0,207" from a computer set to a decimal comma reaches us as "0,207.0".
        value = re.sub(r"^(-?\d+),(\d+)(?:\.0)?$", r"\1.\2", value.strip())
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _positive(value: Any, factor: float = 1.0) -> float | None:
    number = _number(value)
    return number * factor if number is not None and number > 0 else None


def _pair(x: float | None, y: float | None, factor: float = 1.0) -> tuple[float, float] | None:
    return (x * factor, y * factor) if x is not None and y is not None else None


def _text(value: Any) -> str | None:
    text = " ".join(str(value).split()) if value is not None else ""
    return text[:80] or None


def _binned(value: Any) -> str | None:
    """How many pixels of the camera became one, as OME writes it: "2x2", also from "2.0x2.0", "2" or two numbers."""
    sides = [f"{float(side):g}" for side in re.findall(r"\d+(?:\.\d+)?", str(value if value is not None else ""))]
    return "x".join((sides * 2)[:2]) if len(sides) in (1, 2) else None


def _dye(value: Any) -> str | None:
    """The name of a stain. Where none is known, some programs write "None", or number them for their own use: "Dye2"."""
    name = _text(value)
    return None if name and re.fullmatch(r"Dye ?\d+|None", name) else name


def _lens(name: Any) -> tuple[float | None, float | None]:
    """The magnification and the aperture in the name of a lens: "Plan-Apochromat 63x/1.40 Oil DIC M27", "HCX PL APO CS 20.0x0.70 DRY"."""
    found = re.search(r"(\d+(?:[.,]\d+)?) ?x ?/? ?(\d[.,]\d+)", str(name or ""), re.I)
    return (_positive(found[1]), _positive(found[2])) if found else (None, None)


def _times(name: Any) -> float | None:
    """The magnification alone in the name of a lens: "Apo TIRF 100x Oil DIC N2"."""
    found = re.search(r"(?<![\w.,])(\d+(?:[.,]\d+)?) ?x(?![a-z]{2}|\d)", str(name or ""), re.I)
    return _positive(found[1]) if found else None


# Light through the sample, as microscopes and researchers name it: "TD" and "TLD" are detectors behind the sample. "S-phase" is
# none, and neither are "TDP-43" and "TLD1". Of several words each has a line of its own.
TRANSMITTED = re.compile(r"(?<![a-z0-9])(?:(?:td\d?|tl\d?|bf|dic|dpc|esid)(?![a-z])|tld(?![a-z0-9]))|nomarski|hoffman|(?<![a-z])t[ -]?pmt|bright[ -]?field|tr?ansmi(?:tted|ssion)"
                         r"|^trans\.?$|phase[ -]?contrast|^phase$", re.I | re.M)


def _wavelength(value: Any, nm: float = 1.0) -> float | None:
    """A number of nanometres, when light has such a wavelength: some programs write 1 or 10 where nothing was set."""
    number = _positive(value, nm)
    return round(number, 6) if number is not None and 200 <= number <= 2000 else None


def _step(moments: Sequence[float]) -> float | None:
    """The time from one image to the next. None when it changes so much that, counted with it, an image would come to lie
    nearer to the moment of another one."""
    if len(moments) < 2:
        return None
    turns = np.arange(len(moments))
    step, start = np.polyfit(turns, moments, 1)
    return float(step) if step > 0 and np.abs(np.asarray(moments) - start - step * turns).max() < step / 2 else None


@contextmanager
def _tolerant() -> Iterator[None]:
    """A broken record is no reason to lose the picture. The end of the memory is not the fault of the record."""
    try:
        yield
    except MemoryError:
        raise
    except Exception:  # noqa: S110
        pass


def _moment(value: Any) -> str | None:
    found = re.match(r"(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])[T ]([01]\d|2[0-3]):([0-5]\d):([0-5]\d)", str(value if value is not None else ""))
    if not found or found[1] < "1980":  # a clock that was never set
        return None
    return "{}-{}-{}T{}:{}:{}".format(*found.groups())


def _nodes(record: Any, name: str) -> Iterator[Any]:
    """Every value of this name in a record read from XML, however deep. A list gives each of its members."""
    if isinstance(record, Mapping):
        for key, value in record.items():
            if key == name:
                yield from value if isinstance(value, list) else [value]
            yield from _nodes(value, name)
    elif isinstance(record, list):
        for value in record:
            yield from _nodes(value, name)


def _first(record: Any, *names: str) -> Any:
    return next((value for name in names for value in _nodes(record, name) if value not in (None, "")), None)


# --- What is missing (rule 1), and how far numbers are believed (rule 5) ---

class _Ending(io.BufferedReader):
    """An open file that does not say where it lies, so that no library looks for others beside it, and that knows when more was
    wanted than it has (``short``). ``other``: bytes that it gives in place of its own, by their places. ``reach``: up to where
    it gives zeros behind its end, for a library that would not even begin otherwise."""
    MOST = 1 << 24  # bytes that it goes on with behind its end: whoever reads until a file ends has to come to an end

    def __init__(self, path: Path | str, other: Mapping[int, bytes] | None = None, size: int | None = None):
        super().__init__(io.FileIO(path))
        self.size, self._other, self.short = Path(path).stat().st_size if size is None else size, dict(other or {}), False
        self.reach = max([self.size, *(place + len(content) for place, content in self._other.items())])
        self._follows, self._given = b"", 0

    def fileno(self) -> int:
        raise OSError("without_a_place")

    def ends_with_zeros(self, path: Path) -> None:
        """Something that should lie in the file does not: then it ends where it was written (``_written``)."""
        self.size = self.reach = _written(path)

    def read(self, size: int | None = -1, /) -> bytes:
        at = self.tell()
        wanted = max(self.size - at, 0) if size is None or size < 0 else size
        there = max(min(wanted, self.reach - at), 0)
        content = super().read(there).ljust(there, b"\0")
        for place, other in self._other.items():
            start, stop = max(place, at), min(place + len(other), at + there)
            if start < stop:
                content = content[:start - at] + other[start - place:stop - place] + content[stop - at:]
        if wanted > there:
            self.short = True
            more = min(wanted - there, self.MOST - self._given) if self._follows else 0
            self._given += more
            content += (self._follows * (more // len(self._follows or b" ") + 1))[:more]
        return content

    def readinto(self, buffer: Any, /) -> int:
        target = np.frombuffer(buffer, np.uint8)
        if not self._other and len(target) <= self.size - self.tell():
            return super().readinto(buffer)
        content = self.read(len(target))
        target[:len(content)] = np.frombuffer(content, np.uint8)
        return len(content)

    def whole(self, read: Callable[[], Any]) -> Any:
        """What ``read`` takes out of the file, when all that it needs is there: ``CutOff`` when the file ends before that."""
        self.short = False
        try:
            found = read()
            if not self.short:
                return found
        except MemoryError:
            raise
        except Exception:
            if not self.short:
                raise

        def look(follows: bytes) -> Any:
            self._follows, self._given = follows, 0
            try:
                return read()
            finally:
                self._follows = b""
        self.seek(max(self.size - 1, 0))
        return _proven(look, super().read(1))


def _written(path: Path) -> int:
    """Where a file ends, but for zeros. A copy that stopped may leave them for what it did not bring, and nothing that is packed
    ends with many of them: so what is packed ends there. A few may belong to what stands before them."""
    end = size = path.stat().st_size
    with path.open("rb") as stream:
        while end > 0:
            start = max(0, end - (1 << 20))
            stream.seek(start)
            if part := stream.read(end - start).rstrip(b"\0"):
                end = start + len(part)
                break
            end = start
    return end if size - end >= 64 else size


def _values(stream: Any, place: int, kind: np.dtype, shape: tuple[int, ...], first: bool = False) -> np.ndarray:
    """The values that lie at a place of a file as they are, in a plane of their own, and there is never a second one of it:
    they are read into it, and turned round in it when the file has their bytes the other way round. ``first``: only as many
    rows as make a few megabytes."""
    if first:
        shape = min(math.prod(shape[:-1]), max(1, (1 << 22) // (shape[-1] * kind.itemsize))), shape[-1]
    plane = np.empty(shape, kind)
    room, there = plane.reshape(-1).view(np.uint8), 0
    stream.seek(place)
    while there < len(room):  # in pieces: no system gives more than 2 GB at once, and a stream may have to put one together
        if not (more := stream.readinto(room[there:there + (1 << 26)])):
            raise CutOff("ends_before_this_plane")
        there += more
    return plane if kind.isnative else plane.byteswap(inplace=True).view(kind.newbyteorder("="))


def _proven(look: Callable[[bytes], Any], last: bytes) -> Any:
    """What ``look`` finds in bytes whose end is not there. It gets others to go on with, and looks three times. Where it finds
    the same each time, nothing that it needs is missing; where it does not, or can make nothing of them, the end is needed, and
    nobody has it: ``CutOff``. ``last``: the last byte that is there."""
    after = b"\0" if last == b"\xff" else b""  # in a JPEG only that may follow it, or the mark of the end
    ways = (b"\xd9" * len(after) + b"\xff\xd9" * 2048, *(after + other * 4096 + b"\xff\xd9" for other in (b"\xaa", b"\x55")))
    try:
        found = [np.asarray(look(way)) for way in ways]
    except MemoryError:
        raise
    except Exception:
        raise CutOff("ends_before_this_plane") from None
    if any(one.shape != found[0].shape or one.tobytes() != found[0].tobytes() for one in found[1:]):
        raise CutOff("ends_before_this_plane")
    return found[0]


def _all_begun(content: bytes) -> bool:
    """Whether all that belongs to a JPEG has at least begun. Its colours may lie one behind the other, or come in ever finer
    steps, and whoever unpacks it shows what there is, without a word about the rest."""
    coarse, at = dict[int, np.ndarray](), 2
    with suppress(IndexError, KeyError, ValueError):  # it ends within one of its lists
        while (at := content.find(b"\xff", at)) >= 0:
            mark = content[at + 1]
            if mark in (0, 1, 0xff) or 0xd0 <= mark <= 0xd7:  # pixels
                at += 1 if mark == 0xff else 2
                continue
            if mark == 0xd9:
                break
            length = content[at + 2] << 8 | content[at + 3]
            part, at = content[at + 4:at + 2 + length], at + 2 + length
            if 0xc0 <= mark <= 0xcf and mark not in (0xc4, 0xc8, 0xcc):  # its size and its colours
                coarse = {part[6 + 3 * index]: np.full(64, 99) for index in range(part[5])}
            elif mark == 0xda and content[at] is not None:  # a scan, of some of the colours and some of their steps
                first, last, step = part[2 * part[0] + 1:][:3]
                for index in range(part[0]):
                    coarse[part[1 + 2 * index]][first:last + 1] = step & 15
    return bool(coarse) and not any(steps.any() for steps in coarse.values())


def _borne_out(planes: int, held: int) -> bool:
    """Whether a file may speak of so many planes. ``held``: how many it lists, or has room for. After a copy that stopped it may
    speak of many more; a damaged number speaks of millions."""
    return planes <= min(10_000 * max(held, 1), 10_000_000)


@dataclass(frozen=True)
class _Places:
    """Where the colours, heights and times of a picture lie along the axes of its file."""
    read: Read  # a plane by its place along those axes: Y and X, then the samples of a pixel
    sizes: Mapping[str, int]
    fixed: Mapping[str, int]  # the one place that this picture has along the other axes
    samples: tuple[int, ...]  # the values of a pixel that are colours, in the order of the channels. Empty when it has only one value
    summed: int  # length of an axis whose planes make one image together (the lifetimes of a FLIM image), or 0


# Axes that only repeat the image, by what a file calls them. Each of their places is a picture of its own.
FURTHER = {"A": "angle", "P": "phase", "R": "position", "M": "tile", "V": "view", "I": "illumination", "L": "exposure", "B": "block", "H": "phase"}


def _arranged(picture: Picture, sizes: Mapping[str, int], read: Read, held: int, *, places: Iterable[Mapping[str, int]] | None = None,
              colours: bool = False, samples: Sequence[int] | None = None, lifetimes: str = "") -> list[Picture]:
    """The pictures of one series of a file, whatever axes it has. Wavelengths (E) and the samples of a pixel (S) are channels,
    and of every further axis each place is a picture. ``held``: how many planes the file lists, or has room for; ``places``:
    those of the further axes of which it has one, when it is known. ``colours``: the first three samples are red, green and blue.
    ``samples``: those that are used, when one only says how much of the pixel shows."""
    sizes = {axis: int(length) for axis, length in sizes.items()}
    further = [axis for axis, length in sizes.items() if length > 1 and axis not in "CEZTYXS" and axis not in lifetimes]
    if not _borne_out(math.prod(length for axis, length in sizes.items() if axis not in ("YXS" if places is None else ["Y", "X", "S", *further])), held):
        raise ValueError("more_planes_than_the_file_holds")
    if sizes.get("Y", 1) == 1 < sizes.get("Z", 1) and not picture.unnamed:
        # The rows of an upright section are heights of one picture, and no stack whose planes belong together.
        read, sizes = partial(_upright, read, sizes["Z"]), {**sizes, "Y": sizes["Z"], "Z": 1}
        across, down = (picture.pixel_size_um or (None,))[0], picture.z_step_um
        picture = replace(picture, upright=True, height_um=None, pixel_size_um=plausible_size(across, down))
    used = tuple(range(sizes.get("S", 1)) if samples is None else samples)
    waves, own, channels = sizes.get("E", 1), sizes.get("C", 1), picture.channels
    if colours or len(channels) != own * waves * len(used):
        # When the file describes more or fewer colours than it has, nobody knows which of them is which.
        given = channels if len(channels) == own else (Channel(),) * own
        channels = tuple(_named(channel, colours, wave if waves > 1 else None, sample if len(used) > 1 else None)
                         for channel in given for wave in range(waves) for sample in range(len(used)))
    kept = {axis: sizes.get(axis, 1) for axis in "ZTYX"}
    if kept["T"] > 1 and len(picture.moments_s) == kept["T"]:
        first = picture.moments_s[0]
        picture = replace(picture, moments_s=tuple(round(moment - first, 6) for moment in picture.moments_s), time_step_s=_step(picture.moments_s))
    else:
        picture = replace(picture, moments_s=())
    # A step belongs to a stack, and one of a millimetre or a picometre was never set.
    picture = replace(picture, z_step_um=picture.z_step_um if kept["Z"] > 1 and 1e-3 <= (picture.z_step_um or 0) < 1e3 else None,
                      time_step_s=picture.time_step_s if kept["T"] > 1 else None, height_um=picture.height_um if kept["Z"] == 1 else None)
    whole = colours and len(used) == 3
    # Of each picture the file holds at least one plane.
    turns = itertools.islice(itertools.product(*(range(sizes[axis]) for axis in further)), max(held, 1)) if places is None else sorted(
        {tuple(place.get(axis, 0) for axis in further) for place in places})
    found = []
    for turn in turns:
        named = ", ".join(f"{FURTHER.get(axis, axis.lower())} {place + 1}" for axis, place in zip(further, turn, strict=True))
        found.append(replace(
            picture, name=" ".join(filter(None, (picture.name, named and f"({named})"))), sizes={"C": len(channels), **kept}, channels=channels,
            colours=whole and own * waves == 1, samples=3 if whole else 1, turn=dict(zip(further, turn, strict=True)),
            where=_Places(read, sizes, dict(zip(further, turn, strict=True)), used if sizes.get("S", 1) > 1 else (),
                          sizes.get(lifetimes, 0) if lifetimes else 0)))
    return found


def _upright(read: Read, rows: int, at: dict[str, int]) -> np.ndarray:
    """A section that stands upright, of a file that gives its rows one by one, as heights."""
    return np.concatenate([read({**at, "Z": row}) for row in range(rows)])


def _named(channel: Channel, colours: bool, wave: int | None, sample: int | None) -> Channel:
    parts = [channel.name, None if wave is None else str(wave + 1),
             None if sample is None else RED_GREEN_BLUE[sample] if colours and sample < 3 else str(sample + 1)]
    return channel if wave is None and sample is None else replace(channel, name=" ".join(filter(None, parts)))


NOTHING_READ: tuple[Any, dict[str, int], Any] = (None, {}, None)


class ImageFile:
    """An open file. ``pictures`` lists all of them. Several threads may ask for planes; they get them one after the other."""
    format = ""
    library = ""  # that reads it
    pictures: list[Picture]
    files: tuple[str, ...] = ()  # the further files that were read with it
    cut = False  # whether the file ends before one of its planes does, as after a copy that stopped. It may also turn out when that is read
    absent: tuple[str, ...] = ()  # files or folders that belong to it, by the names it gives them, and do not lie beside it

    _kept: tuple[Any, dict[str, int], Any] = NOTHING_READ  # the pixels that were read last: the colours of a pixel lie together
    _begins = False  # whether a plane is only to be begun: then its first piece is what is read of it
    LARGE = 64 * 1024 * 1024  # bytes of a plane

    @cached_property
    def _lock(self) -> threading.RLock:
        return threading.RLock()

    @property
    def version(self) -> str | None:
        """The library with its version: "tifffile 2026.9.20", "Bio-Formats 8.5.0"."""
        from importlib.metadata import PackageNotFoundError, version
        try:
            return f"{self.library} {version(self.library)}"
        except PackageNotFoundError:
            return self.library or None

    def plane(self, picture: Picture, *, c: int = 0, z: int = 0, t: int = 0) -> np.ndarray:
        """One plane with the values of the file, or ``MissingPlane``. It lies in memory and never is the file itself, mapped: so
        the file can be moved or deleted as soon as it is closed, also on Windows, and the plane stays what it was. Whoever asks
        for it again may get the same one, so it cannot be written to."""
        c, z, t = int(c), int(z), int(t)  # also when somebody counts with numpy
        for axis, index in zip("CZT", (c, z, t), strict=True):
            if not 0 <= index < picture.sizes[axis]:
                raise IndexError(axis)
        places: _Places = picture.where
        c, sample = divmod(c, max(len(places.samples), 1))
        c, wave = divmod(c, places.sizes.get("E", 1))
        at = {**places.fixed, "C": c, "Z": z, "T": t, "E": wave}
        at = {axis: index for axis, index in at.items() if axis in places.sizes}
        plane: np.ndarray
        with self._lock:
            try:
                if places.summed:
                    plane = np.add.reduce([np.asarray(places.read({**at, "H": index}), dtype=np.uint32) for index in range(places.summed)])
                elif self._kept[0] is places.read and self._kept[1] == at:
                    plane = self._kept[2]
                else:
                    self._kept = NOTHING_READ  # before the next one is read, or both would lie in memory
                    plane = np.asarray(places.read(at))
                    self._kept = (places.read, at, plane)
            except CutOff:
                self.cut = True
                raise
            except OutOfRoom:
                raise
            except MemoryError:
                # A damaged number asks for more than any computer has. Then there is still room for the plane itself.
                np.empty((3, picture.sizes["Y"], picture.sizes["X"], max(len(places.samples), 1)), picture.dtype)
                raise MissingPlane("cannot_be_unpacked") from None
            if self._begins:
                return plane
        if places.samples and plane.ndim == 3 and places.sizes["S"] == plane.shape[-1]:
            plane = plane[..., places.samples[sample]]
        if plane.shape != (picture.sizes["Y"], picture.sizes["X"]):
            raise ValueError("plane_does_not_match_its_record")
        plane = plane.astype(np.uint8 if plane.dtype == bool else plane.dtype.newbyteorder("="), copy=False)
        plane.flags.writeable = False
        return plane

    def opens(self, picture: Picture, *, c: int = 0, z: int = 0, t: int = 0) -> bool:
        """Whether a plane comes out. One that is large is only begun: that of a slide would take more memory than there is."""
        with self._lock:
            self._begins = picture.sizes["Y"] * picture.sizes["X"] * max(len(picture.where.samples), 1) * picture.dtype.itemsize > self.LARGE
            try:
                self.plane(picture, c=c, z=z, t=t)
            finally:
                self._kept = NOTHING_READ if self._begins else self._kept
                self._begins = False
        return True

    def close(self) -> None:
        raise NotImplementedError


LENGTHS_UM = {"µm": 1.0, "\u03bcm": 1.0, "um": 1.0, "nm": 1e-3, "pm": 1e-6, "\u212b": 1e-4, "\u00c5": 1e-4, "mm": 1e3, "cm": 1e4, "m": 1e6}
TIMES_S = {"s": 1.0, "ms": 1e-3, "µs": 1e-6, "\u03bcs": 1e-6, "ns": 1e-9, "min": 60.0, "h": 3600.0, "d": 86400.0}
# How people write them into the field that ImageJ has for it.
IMAGEJ_TIMES = {"sec": "s", "second": "s", "seconds": "s", "msec": "ms", "millisecond": "ms", "milliseconds": "ms", "us": "µs", "usec": "µs", "m": "min",
                "mins": "min", "minute": "min", "minutes": "min", "hr": "h", "hrs": "h", "hour": "h", "hours": "h", "day": "d", "days": "d"}


def _measure(node: Any, name: str, units: Mapping[str, float], usual: str, *, any_sign: bool = False) -> float | None:
    """A number of an OME record in the unit that is used here: a positive one, as sizes and times are, or any."""
    factor, number = units.get(node.get(f"{name}Unit", usual)), _number(node.get(name))
    return number * factor if factor is not None and number is not None and (any_sign or number > 0) else None


def _between(depths: Sequence[float | None]) -> float | None:
    """The distance of the heights at which the focus stood, when it is one for all of them."""
    steps = [abs(after - before) for before, after in itertools.pairwise(depths) if before is not None and after is not None]
    middle = sorted(steps)[len(steps) // 2] if steps and len(steps) == len(depths) - 1 else 0.0
    return round(middle, 6) if middle > 0 and all(math.isclose(step, middle, rel_tol=0.1) for step in steps) else None


def _placed(node: Any, name: str) -> float | None:
    """A place of the stage. Its unit is often left as "reference frame": then two places are the same or not, and no more."""
    number = _number(node.get(name))
    return number * LENGTHS_UM.get(node.get(f"{name}Unit", "µm"), 1.0) if number is not None else None


def _kind(node: Any) -> str:
    """What an element is called, without its namespace."""
    return node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""


def _inside(node: Any, name: str) -> list[Any]:
    return [child for child in node if _kind(child) == name]


def _ome_images(root: Any) -> list[tuple[Any, Any]]:
    """The images of an OME record that have pixels, and their pixels."""
    return [(image, pixels[0]) for image in _inside(root, "Image") if (pixels := _inside(image, "Pixels"))]


def _ome_records(root: Any) -> list[Picture]:
    """What an OME record says about each of its images. Their sizes and types come from the reader of the planes."""
    records = []
    lenses, detectors = ({node.get("ID"): node for instrument in _inside(root, "Instrument") for node in _inside(instrument, kind)} for kind in ("Objective", "Detector"))
    models = {name: _text(node.get("Model")) for name, node in detectors.items()}
    for image, pixels in _ome_images(root):
        lens = lenses.get(next((node.get("ID") for name in ("ObjectiveSettings", "ObjectiveRef") for node in _inside(image, name)), None))
        planes = _inside(pixels, "Plane")
        first = [plane for plane in planes if plane.get("TheZ", "0") == "0"]
        exposures = {int(plane.get("TheC", 0)): _measure(plane, "ExposureTime", TIMES_S, "s") for plane in first if plane.get("TheT", "0") == "0"}
        delays = {int(plane.get("TheT", 0)): _delay(plane) for plane in first if plane.get("TheC", "0") == "0"}
        moments = tuple(delay for _, delay in sorted(delays.items()) if delay is not None)
        # Some programs write one moment for all images, where none was recorded.
        moments = moments if len(set(moments)) > 1 else ()
        # Without a unit they are places of some frame, and nobody knows how far apart.
        depths = {int(plane.get("TheZ", 0)): _measure(plane, "PositionZ", LENGTHS_UM, "", any_sign=True) for plane in planes
                  if plane.get("TheC", "0") == plane.get("TheT", "0") == "0"}
        moment = next((node.text for name in ("AcquisitionDate", "CreationDate") for node in _inside(image, name)), None)
        stage = next((_pair(_placed(plane, "PositionX"), _placed(plane, "PositionY")) for plane in planes if plane.get("PositionX")), None)
        # The first schemas described the colours beside the pixels, in LogicalChannel.
        nodes = _inside(pixels, "Channel") or _inside(image, "LogicalChannel")
        channels = tuple(_ome_channel(node, exposures.get(index), models) for index, node in enumerate(nodes))
        old = {axis: _positive(image.get(f"PixelSize{axis}")) for axis in "XY"}
        records.append(Picture(
            name=_text(image.get("Name")) or "", sizes={}, dtype=np.dtype("u1"), channels=channels, bits=int(_positive(pixels.get("SignificantBits")) or 0) or None,
            pixel_size_um=plausible_size(*(_measure(pixels, f"PhysicalSize{axis}", LENGTHS_UM, "µm") or old[axis] for axis in "XY")),
            z_step_um=_measure(pixels, "PhysicalSizeZ", LENGTHS_UM, "µm") or _between([depth for _, depth in sorted(depths.items())]),
            place_um=stage, height_um=next((_placed(plane, "PositionZ") for plane in planes), None),
            time_step_s=_measure(pixels, "TimeIncrement", TIMES_S, "s"), moments_s=moments,
            magnification=(_positive(lens.get("NominalMagnification")) or _positive(lens.get("CalibratedMagnification")) or _times(lens.get("Model")))
            if lens is not None else None,
            numerical_aperture=_positive(lens.get("LensNA")) if lens is not None else None, acquired=_moment(moment)))
    return records


def _delay(plane: Any) -> float | None:
    """When a plane of an OME record was taken, from the start on."""
    number, factor = _number(plane.get("DeltaT")), TIMES_S.get(plane.get("DeltaTUnit", "s"))
    return number * factor if number is not None and factor is not None else None


def _ome_channel(node: Any, exposure_s: float | None, models: Mapping[str, str | None]) -> Channel:
    light = "\n".join(node.get(name) or "" for name in ("ContrastMethod", "AcquisitionMode", "IlluminationType", "Name"))
    taken, detector = channel_settings(node, models), next(iter(_inside(node, "DetectorSettings")), None)
    exposure_ms = exposure_s * 1000 if exposure_s is not None else None
    excited, emitted = (_measure(node, f"{name}Wavelength", LENGTHS_UM, "nm") for name in ("Excitation", "Emission"))
    return Channel(
        name=_text(node.get("Name")), dye=_dye(node.get("Fluor")), excitation_nm=_wavelength(excited, 1e3), emission_nm=_wavelength(emitted, 1e3),
        transmitted=bool(TRANSMITTED.search(light)),
        exposure_ms=exposure_ms if not taken["scanned"] else None, **taken,
        before=(exposure_ms, _number(detector.get("Gain") or detector.get("Voltage")) if detector is not None else None))


class _Czi(ImageFile):
    format, library = "CZI", "czifile"

    def __init__(self, path: Path, folder: Path | None = None):
        from czifile import CziFile
        self._stream = _Ending(path)
        self._file = CziFile(self._stream)
        listed = self._list(path)
        document: Any = None
        with _tolerant():
            document = self._file.metadata(asdict=True)
        if document is None:  # the library would look for its settings again and again
            vars(self._file).update(xml_element=None, metadata_segment=None)
        record = document.get("ImageDocument", {}).get("Metadata", {}) if isinstance(document, Mapping) else {}
        image = record.get("Information", {}).get("Image", {}) or {}
        # Each colour has its number and may share its name with another one. How it is shown stands apart, under the same number.
        settings, shown = ([node for node in _nodes((where.get("Channels") or {}), "Channel") if isinstance(node, Mapping)]
                           for where in (image.get("Dimensions") or {}, record.get("DisplaySetting") or {}))
        looks = {node.get("Id"): node for node in shown}
        devices = {node.get("Id"): _text(_first(node, "Model") or node.get("Name"))
                   for node in _nodes(record.get("Information", {}).get("Instrument"), "Detector") if isinstance(node, Mapping)}
        channels = tuple(self._channel(node, looks.get(node.get("Id"), {}), devices, pinhole)
                         for node, pinhole in zip(settings or shown, self._pinholes(record, settings or shown), strict=True))
        places, step = self._places(image), _positive(_first((image.get("Dimensions") or {}).get("T"), "Increment"))
        sides = {node.get("Id"): _positive(node.get("Value"), METRES_TO_UM) for node in _nodes(record.get("Scaling") or {}, "Distance") if isinstance(node, Mapping)}
        # The parts of a recording that was too large for one file: "x.czi", "x(1).czi", "x(2).czi".
        tiles = int(_positive(image.get("SizeM")) or 1)
        parts = min(tiles - len({entry.mosaic_index for entry in self._file.filtered_subblock_directory}), 99) if listed else 0
        self.absent = tuple(name for number in range(1, parts + 1) if not (path.parent / (name := f"{path.stem}({number}).czi")).is_file())
        # When the list is lost, tiles may be. Each scene may have another number of them: the settings say what the largest one is.
        most = 0 if listed else max(tiles, *(len({entry.mosaic_index for entry in scene.directory_entries}) for scene in self._file.scenes.values()))
        self.pictures = []
        for series, (key, scene) in enumerate(self._file.scenes.items()):
            size, scale, objective, own = scene.mpp or (sides.get("X"), sides.get("Y")), scene.coord_scales, scene.objective or {}, channels
            if not listed and len(channels) > (count := scene.sizes.get("C", 1)):  # the record also names those that are lost
                start = min(dict(zip(entry.dims, entry.start, strict=False)).get("C", 0) for entry in scene.directory_entries)
                own = channels[start:start + count]
            self.pictures += _arranged(Picture(
                name=_text(scene.name) or "", sizes={}, dtype=np.dtype(scene.dtype).newbyteorder("="), channels=own, series=series,
                place_um=places.get(key), bits=int(_positive(image.get("ComponentBitCount")) or 0) or None,
                pixel_size_um=_pair(_positive(size[0]), _positive(size[1])),
                z_step_um=_positive(abs(scale["Z"]), METRES_TO_UM) if "Z" in scale and scene.coord_units.get("Z") == "meter" else None,
                time_step_s=step, moments_s=self._moments(scene),  # the library would give the step that was planned
                magnification=_positive(objective.get("NominalMagnification")), numerical_aperture=_positive(objective.get("LensNA")),
                acquired=_moment(image.get("AcquisitionDateAndTime")) or _moment(_first(record.get("Information", {}).get("Document"), "CreationDate")),
            ), scene.sizes, self._reader(scene, most, len(self._file.scenes) == 1), len(scene.directory_entries),
                # The last of four values of a pixel is how much of it shows.
                colours=scene.sizes.get("S", 1) in (3, 4), samples=range(min(scene.sizes.get("S", 1), 3)))

    def _list(self, path: Path) -> bool:
        """The list of the images, by the file. When the file ends before it, each image is found by its own head, which says
        what it is of; whether that is all, nobody knows then."""
        from czifile import CziSegment
        file, known, size = self._file, vars(self._file), self._stream.size
        header, listed = file.header, False
        if header.directory_position:
            with _tolerant():
                listed = CziSegment(file, header.directory_position).sid == "ZISRAWDIRECTORY" and bool(file.subblock_directory) and all(
                    entry.file_position and all(entry.dims) and all(entry.shape) for entry in file.subblock_directory)
        if not listed:
            found, place = [], 0
            with _tolerant():  # the last part may break off anywhere
                while place < size:
                    segment = CziSegment(file, place)
                    if segment.sid == "ZISRAWSUBBLOCK":
                        found.append(entry := segment.data().directory_entry)  # type: ignore[attr-defined]
                        entry.file_position = place
                    place = segment.data_offset + segment.allocated_size
            if header.directory_position < size:  # the list is not where the head says
                self._stream.ends_with_zeros(path)
                size = self._stream.size
            if not found:
                raise CutOff("ends_before_its_first_plane") if header.directory_position >= size else NotThisFormat("no_images")
            known.update(subblock_directory=tuple(found))
        if header.attachment_directory_position >= size:
            known.update(attachment_directory=())
        # The image that lies last in the file: when that is whole, all of them are.
        last = max(file.filtered_subblock_directory, key=lambda entry: entry.file_position)
        self._last = last.file_position
        # Nothing that is packed ends with zeros, and where the head of an image should be there are none.
        if int(last.compression) or last.file_position < size and CziSegment(file, last.file_position).sid != "ZISRAWSUBBLOCK":
            self._stream.ends_with_zeros(path)
            size = self._stream.size
        self.cut = not listed and header.directory_position >= size or last.file_position + 48 > size
        if not self.cut:
            try:
                part: Any = last.read_segment_data(file)
                if part.data_offset + part.data_size + part.attachment_size > size:
                    self._stream.whole(part.data)
            except CutOff:
                self.cut = True
            except Exception:  # noqa: S110 (that it cannot be unpacked says nothing about the end)
                pass
        return listed

    @staticmethod
    def _places(image: Mapping[str, Any]) -> dict[int, tuple[float, float]]:
        """Where the stage stood for each scene, by its number."""
        found = {}
        for scene in _nodes(image.get("Dimensions", {}).get("S", {}) or {}, "Scene"):
            if isinstance(scene, Mapping):
                centre, place = scene.get("CenterPosition"), _first(scene.get("Positions"), "Position") or {}
                x, y = centre if isinstance(centre, (list, tuple)) and len(centre) == 2 else (place.get("X"), place.get("Y"))
                found[int(_number(scene.get("Index")) or 0)] = _pair(_number(x), _number(y))
        return {index: place for index, place in found.items() if place}

    def _moments(self, scene: Any) -> tuple[float, ...]:
        """When the first plane of each time was taken: by the text that lies with its pixels, or by the list of the file."""
        count, first = scene.sizes.get("T", 1), dict[int, tuple[list[int], Any]]()
        for entry in scene.directory_entries if count > 1 else ():
            place = dict(zip(entry.dims, entry.start, strict=False))
            order = [place.get("Z", 0), place.get("C", 0), entry.mosaic_index]
            if place.get("T", 0) not in first or order < first[place.get("T", 0)][0]:
                first[place.get("T", 0)] = order, entry
        taken, stamps = list[float](), list[float]()
        with _tolerant():  # the file may end before one of them
            for time in sorted(first):
                if found := re.search(r"<AcquisitionTime>([^<]+)<", str(first[time][1].read_segment_data(self._file).metadata())):
                    taken.append(datetime.fromisoformat(found[1]).timestamp())
        if len(taken) == count > 1:
            return tuple(taken)
        with _tolerant():
            stamps = [float(stamp) for stamp in self._file.timestamps] if count > 1 and self._file.timestamps is not None else []
        # They are seconds, or, from some programs, days since 1900: then the first one says some year from 2000 on.
        return tuple(stamps) if len(stamps) == count and not 36526 <= stamps[0] < 73050 else ()

    @staticmethod
    def _pinholes(record: Mapping[str, Any], settings: Sequence[Mapping[str, Any]]) -> list[Any]:
        """The pinhole of each colour, in metres. The older confocal files say it only where the tracks are set up, for one
        detector after the other."""
        found = [one for track in _nodes(record.get("Experiment"), "TrackSetup") for one in _nodes(track, "Detector") if isinstance(one, Mapping)]
        fits = len(found) == len(settings) and all(str(setting.get("Name")).startswith(str(one.get("ImageChannelName"))) for setting, one in zip(settings, found, strict=True))
        return [one.get("PinholeDiameter") for one in found] if fits else [None] * len(settings)

    @staticmethod
    def _channel(setting: Mapping[str, Any], shown: Mapping[str, Any], devices: Mapping[Any, str | None], pinhole: Any) -> Channel:
        contrast = "\n".join(str(setting.get(name)) for name in ("ContrastMethod", "AcquisitionMode", "IlluminationType"))
        stain = _text(setting.get("Fluor"))
        # A confocal microscope writes "Other" for the detector behind the sample, which has no dye and no emission.
        behind = setting.get("ContrastMethod") == "Other" and not stain and not setting.get("EmissionWavelength")
        lit = setting.get("ExcitationWavelength") or _first(setting.get("LightSourcesSettings"), "Wavelength")
        emitted, lines, detector = _wavelength(setting.get("EmissionWavelength")), {}, setting.get("DetectorSettings")
        for number, light in enumerate(one for one in _nodes(setting.get("LightSourcesSettings"), "LightSourceSettings") if isinstance(one, Mapping)):
            kept = _number(light.get("Attenuation"))
            # A laser is weakened by a part of its light, a lamp is set to so much of its power: "58.32 %".
            power = _positive(1 - kept, 100) if kept is not None else _positive(str(light.get("Intensity") or "").rstrip(" %"))
            if power is not None:
                lines[_positive(light.get("Wavelength")) or float(number)] = power
        exposure_ms, gain = _positive(setting.get("ExposureTime"), 1e-6), _number(_first(detector, "Voltage", "Gain"))  # it counts in nanoseconds
        scanned = True if setting.get("LaserScanInfo") else scanned_by(str(setting.get("AcquisitionMode")))
        return Channel(name=_text(shown.get("Name") or setting.get("Name") or setting.get("Id")), dye=_dye(shown.get("DyeName")) or _dye(stain), excitation_nm=_wavelength(lit),
                       emission_nm=emitted, transmitted=behind or bool(TRANSMITTED.search(contrast)),
                       exposure_ms=None if scanned else exposure_ms, before=(exposure_ms, gain), gain=gain, digital_gain=_positive(_first(detector, "DigitalGain")),
                       binning=_binned(_first(detector, "Binning")), detector=devices.get(_first(detector, "Id")), light_power=light_on(lines, emitted),
                       pinhole_um=_positive(setting.get("PinholeSize")) or _positive(pinhole, METRES_TO_UM), scanned=scanned)

    def _reader(self, scene: Any, tiles: int, alone: bool) -> Read:
        """``tiles``: of how many the picture consists, when the file ends before the list of them: then those that are lost
        would come out black. ``alone``: there is no other scene. Else it is only asked where the file breaks off, because each
        scene may have fewer: then nobody knows whether that one is whole."""
        first = dict(zip(scene.dims, scene.start, strict=True))  # a selection names the numbers of the file, not the place in the picture
        lost = CutOff if tiles else MissingPlane
        # The library leaves out an axis of one place: the rows of a line that is scanned again and again.
        shape = (scene.sizes.get("Y", 1), scene.sizes.get("X", 1), *([scene.sizes["S"]] if "S" in scene.sizes else []))

        def unpacked(at: dict[str, int]) -> np.ndarray:
            try:
                plane = scene(**{axis: first[axis] + index for axis, index in at.items() if axis in first})
                entries = plane.directory_entries
                if len({entry.mosaic_index for entry in entries}) < tiles and (alone or any(entry.file_position == self._last for entry in entries)):
                    raise lost("missing_tiles")
                parts = [entry.read_segment_data(self._file) for entry in (entries[:1] if self._begins else entries)]
                if any(part.SID != "ZISRAWSUBBLOCK" for part in parts):  # the library would leave its place black
                    raise MissingPlane("missing_tiles")
                return parts[0].data() if self._begins else plane.asarray().reshape(shape)
            except ValueError as problem:
                raise lost("missing_plane") if "no subblocks" in str(problem) else problem from None
        return lambda at: self._stream.whole(partial(unpacked, at))

    def close(self) -> None:
        self._stream.close()


class _Lif(ImageFile):
    format, library = "LIF", "liffile"

    def __init__(self, path: Path, folder: Path | None = None):
        from liffile import LifFile, LifFileType, LifFlimImage
        self._stream = _Ending(path)
        self._file = LifFile(self._stream)
        if self._file.type != LifFileType.LIF:  # the others name further files, which are never opened
            raise NotThisFormat
        self.pictures, paths, blocks = [], {str(image.path) for image in self._file.images}, self._file.memory_blocks
        reached = max((block.offset + block.size for block in blocks.values()), default=0)
        if any(int(node.get("Size") or 0) and node.get("MemoryBlockID") not in blocks for node in self._file.xml_element.iter("Memory")):
            self._stream.ends_with_zeros(path)
        for series, image in enumerate(self._file.images):
            # The pixels of an image lie unpacked in a block of their own. The blocks follow each other, each behind its name.
            node = image.xml_element.find("./Memory")
            said, block = (int(node.get("Size") or 0), blocks.get(name := node.get("MemoryBlockID", ""))) if node is not None else (0, None)
            behind = block.offset + min(block.size, image.nbytes) if block is not None else reached + 17 + 2 * len(name) if said else 0
            self.cut = self.cut or behind > self._stream.size
            plane = math.prod(image.sizes.get(axis, 1) for axis in "YXS") * image.dtype.itemsize
            held = max(1, (block.size if block is not None else said) // max(plane, 1))
            if max(image.sizes.values()) > 10_000_000 or not _borne_out(math.prod(length for axis, length in image.sizes.items() if axis not in "YXSH"), held):
                raise ValueError("more_planes_than_the_file_holds")  # before the library lists the place of each of them
            # The wavelengths of a lambda scan, of the light sent in or of the light seen. A second list of heights gets a number.
            called = {axis: "E" if axis in "\u03bb\u039b" else axis if axis[0] in image.sizes else axis[0] for axis in image.sizes}
            if "Y" in called and self._rows(image) not in ("Y", None):
                called["Y"] = "R"  # upright sections one behind the other, or lines at several places: each is a picture of its own
            sizes, coords, attrs = {called[axis]: length for axis, length in image.sizes.items()}, image.coords, image.attrs
            described = image.xml_element.findall("./Data/Image/ImageDescription/Channels/ChannelDescription")
            described.sort(key=lambda node: int(node.get("BytesInc", 0)))
            names = [str(name) for name in coords.get("C", ())] if "C" in sizes else [""] * len(described)
            recorded = self._recorded(image.xml_element)
            if len(recorded) != len(described):  # which detector made which colour is not known
                recorded = [Channel(scanned=self._scanned(image.xml_element), before=(None, None))] * len(described)
            channels = tuple(self._channel(name, node, more) for name, node, more in zip(names, described, recorded, strict=False))
            # The three values of a pixel may be three stains, or red, green and blue: then each says so by a number.
            colours = sizes.get("S", 1) == 3 and {node.get("ChannelTag") for node in described} == {"1", "2", "3"}
            if colours:
                channels = ()
            step = {axis: self._step(coords.get(next((name for name in called if called[name] == axis), axis))) for axis in "XYZT"}
            step["Y"] = step["Y"] if "Y" in sizes else step["X"]  # what the rows are otherwise is told by the heights or times
            above, own = [], str(image.path)  # what stands above a picture in the tree of the file: a folder, or a picture
            while "/" in own:
                own = own.rpartition("/")[0]
                above.append(own)
            settings = attrs.get("HardwareSetting") or attrs.get("HardwareSettingList")
            # The older files keep the lens with the other parts of the stand.
            stand = {node.get("Attribute"): node.get("Variant") for node in image.xml_element.iter("FilterSettingRecord") if "Turret" in str(node.get("ObjectName"))}
            magnification, aperture = _lens(stand.get("Objective"))
            picture = Picture(
                name=" / ".join(str(image.path).split("/")), sizes={}, dtype=np.dtype(image.dtype).newbyteorder("="), series=series,
                place_um=self._place(image.xml_element), made_from=next((one.replace("/", " / ") for one in above if one in paths), None),
                channels=channels, bits=max((int(_positive(node.get("Resolution")) or 0) for node in described), default=0) or None,
                pixel_size_um=plausible_size(_positive(step["X"], METRES_TO_UM), _positive(step["Y"], METRES_TO_UM)),
                z_step_um=_positive(abs(step["Z"] or 0), METRES_TO_UM), time_step_s=_positive(step["T"]),
                magnification=_positive(_first(settings, "Magnification")) or magnification,
                numerical_aperture=_positive(_first(settings, "NumericalAperture")) or _positive(stand.get("NumericalAperture")) or aperture,
                acquired=_moment(next(iter(image.timestamps if image.timestamps is not None else ()), None)))
            self.pictures += _arranged(picture, sizes, self._reader(image, called, block is None and behind > self._stream.size), held,
                                       colours=colours, lifetimes="H" if isinstance(image, LifFlimImage) else "")

    @staticmethod
    def _place(image: Any) -> tuple[float, float] | None:
        """Where the stage stood, in the words of the newer files or of the older ones."""
        for node in image.iter():
            if "StagePosX" in node.attrib:
                return _pair(_number(node.get("StagePosX")), _number(node.get("StagePosY")), METRES_TO_UM)
        found = {node.get("Attribute"): _number(node.get("Variant")) for node in image.iter("FilterSettingRecord") if node.get("ClassName") == "CXYZStage"}
        return _pair(found.get("XPos"), found.get("YPos"), METRES_TO_UM)

    @staticmethod
    def _scanned(image: Any) -> bool | None:
        """Whether the image was scanned: it has the settings of a scanner, as the newer files or the older ones write them, or
        those of a camera."""
        kinds = {node.get("Identifier") if node.tag == "ScannerSettingRecord" else node.tag for node in image.iter()}
        return True if kinds & {"ATLConfocalSettingDefinition", "dblPinhole"} else False if "ATLCameraSettingDefinition" in kinds else None

    @classmethod
    def _recorded(cls, image: Any) -> list[Channel]:
        """The colours in the order in which the microscope took them: each step of a scan, and in it each detector that was on."""
        found = []
        for settings in (node for node in image.findall("./Data/Image/Attachment") if str(node.get("Name")).startswith("HardwareSetting")):
            if cls._scanned(settings) is False:
                pixels = next(settings.iter("CameraFormat"), None)
                found += [Channel(exposure_ms=_positive(node.get("ExposureTime"), 1000), gain=_number(node.get("Gain")), light_power=_positive(node.get("Intensity")),
                                  binning=_binned(pixels.get("Binning")) if pixels is not None else None, scanned=False, before=(None, None)) for node in settings.iter("WideFieldChannelInfo")]
                continue
            every = settings.findall(".//ATLConfocalSettingDefinition")
            steps = settings.findall(".//LDM_Block_Sequential_List/ATLConfocalSettingDefinition") or every[:1]
            # What a step does not say is as in the settings that all of them share.
            shared = (settings.findall(".//LDM_Block_Sequential_Master/ATLConfocalSettingDefinition") or every)[:1]
            for step in steps:
                bands = {band.get("Channel"): band for band in step.iter("MultiBand")}
                detectors = [node for node in step.iter("Detector") if node.get("IsActive") == "1"]
                detectors.sort(key=lambda node: int(node.get("Channel") or 0))
                powers = {line: power for node in step.iter("LaserLineSetting") if (power := _positive(node.get("IntensityDev"))) and (line := _positive(node.get("LaserLine")))}
                lines = sorted(powers)
                gains, windows = ({node.get("Channel"): node.get(name) for whole in (*shared, step) for node in whole.iter(kind) if node.get(name)}
                                  for kind, name in (("Detector", "Gain"), ("MultiBand", "LeftWorld")))
                pinhole = next((size for whole in (step, *shared) if (size := _positive(whole.get("Pinhole"), METRES_TO_UM))), None)
                for index, detector in enumerate(detectors):
                    line = lines[index] if len(lines) == len(detectors) else None
                    dye = _text(bands[detector.get("Channel")].get("DyeName")) if detector.get("Channel") in bands else None
                    number = re.search(r"\b[4-7]\d\d\b", dye or "")
                    # The name is what somebody chose once. "ALEXA 488" stays in the settings when the laser is changed to 561 nm.
                    if number and lines and min(abs(int(number[0]) - other) for other in lines) > 60:
                        dye = None
                    found.append(Channel(dye=dye and dye.removeprefix("Leica/"), excitation_nm=line, gain=_number(gains.get(detector.get("Channel"))),
                                         transmitted=detector.get("Channel") == "100" or "trans" in str(detector.get("Name")).lower(), detector=_text(detector.get("Name")),
                                         light_power=light_on(powers, _number(windows.get(detector.get("Channel")))), pinhole_um=pinhole, scanned=True, before=(None, _number(detector.get("Gain")))))
        return found or cls._recorded_before(image)

    @staticmethod
    def _recorded_before(image: Any) -> list[Channel]:
        """The same from the older files, which list the state of each part of the microscope: the detectors that were on."""
        parts: dict[str, dict[str, Any]] = {}
        for node in image.iter("FilterSettingRecord"):
            if node.get("ClassName") == "CDetectionUnit":
                parts.setdefault(str(node.get("ObjectName")), {})[str(node.get("Attribute"))] = node.get("Variant")
        pinhole = next((_positive(node.get("Variant"), METRES_TO_UM) for node in image.iter("ScannerSettingRecord") if node.get("Identifier") == "dblPinhole"), None)
        return [Channel(gain=_number(part.get("HighVoltage")), detector=_text(name), pinhole_um=pinhole, scanned=True, before=(None, None))
                for name, part in parts.items() if part.get("State") == "Active"]

    @staticmethod
    def _channel(name: str, node: Any, more: Channel) -> Channel:
        dye = None if re.fullmatch(r"Ch\d+|Red|Green|Blue|", name) else _text(name)
        return replace(more, name=_text(node.get("LUTName")), dye=dye or more.dye,
                       transmitted=more.transmitted or bool(TRANSMITTED.search(name)))

    @staticmethod
    def _step(places: Any) -> float | None:
        places = np.asarray(places if places is not None else [], dtype=object)
        return _number(places[1] - places[0]) if len(places) > 1 and isinstance(places[0], (int, float)) else None

    @staticmethod
    def _rows(image: Any) -> str | None:
        """What the rows are that lie together in the file: Y, the heights of an upright section, or the moments of a line. None when
        they do not lie together, as when the colours take turns line by line."""
        if not hasattr(image, "frame"):
            return "Y"
        inner = sorted((axis for axis in image._dimensions if axis.label in image.sizes), key=lambda axis: axis.bytes_inc)[:2]
        return inner[1].label if len(inner) == 2 and inner[0].label == "X" and inner[1].bytes_inc == inner[0].bytes_inc * inner[0].number_elements else None

    def _reader(self, image: Any, called: Mapping[str, str], ended: bool = False) -> Read:
        """``called``: what its axes are called here. ``ended``: its block of memory is not there, because the file ends before it."""
        if not hasattr(image, "frame"):  # the photons of a lifetime image one by one, in a way that only Leica may unpack
            return _lost
        rows, steps = self._rows(image), {one.label: one.bytes_inc for one in image._dimensions}
        shape = 1, image.sizes.get("X", 1), *([image.sizes["S"]] if "S" in image.sizes else [])

        def row(at: Mapping[str, int]) -> np.ndarray:
            place = sum(at.get(called[axis], 0) * steps[axis] for axis in called if axis in steps and axis != "X")
            values = image.memory_block.read_array(shape, image.dtype, offset=place + (image._channels[at.get("C", 0)].bytes_inc if "C" in called else 0))
            return values[..., ::-1] if image._is_bgr else values

        def unpacked(at: dict[str, int]) -> np.ndarray:
            try:
                if rows != "Y":  # the library would give the whole section, or a line of a plane
                    return np.concatenate([row({**at, "Y": index}) for index in range(image.sizes["Y"])]) if called.get("Y") == "Y" else row(at)
                return image.frame(**{axis: at[called[axis]] for axis in image.sizes if axis not in "YXS"})
            except (KeyError, ValueError) as problem:  # no such block, or a shorter one than the image needs
                if "MemBlock" in str(problem) or "memory block" in str(problem):
                    raise (CutOff if ended else MissingPlane)("missing_plane") from None
                raise
        return lambda at: self._stream.whole(partial(unpacked, at))

    def close(self) -> None:
        self._stream.close()


def _lost(at: dict[str, int]) -> np.ndarray:
    raise MissingPlane("no_reader_for_its_pixels")


class _Streams:
    """The files within an OIB, which is an OLE file: sectors, tables that say which one follows each, and a list of the streams. Of
    each stream as much is read as is there. ``names``: what a text of its own calls them: "a.oif.files/s_C001.tif"."""

    def __init__(self, file: _Ending):
        self.file, self.all, self.names, self._under = file, dict[str, tuple[int, int]](), dict[str, str](), list[int]()
        head = file.read(512)
        self._side, self._each = 1 << head[30], 1 << head[32]
        self._follows, self._small = _following(file, head)
        listed, self._least = struct.unpack_from("<I4xI", head, 48)
        content = b"".join(self._read(self._side * (1 + number), self._side, b"\0") for number in self._chain(self._follows, listed))
        for at in range(0, len(content), 128):
            length, kind, start, size = struct.unpack_from("<HB49xII", content, at + 64)
            if kind == 5:  # the sectors in which the small ones lie
                self._under = self._chain(self._follows, start)
            elif kind == 2:
                self.all[content[at:at + max(min(length, 64) - 2, 0)].decode("utf-16-le", "replace")] = start, min(size, file.size)  # one that is longer has lost its end

    @staticmethod
    def _chain(table: np.ndarray, number: int) -> list[int]:
        found = []
        while number < len(table):
            found.append(number)
            number = int(table[number])
        return found

    def _read(self, place: int, length: int, gap: bytes) -> bytes:
        self.file.seek(place)
        part = self.file.read(length)
        return part.ljust(length, gap) if gap else part

    def read(self, stream: str, gap: bytes = b"") -> bytes:
        """What is there of it. ``gap``: stands for each byte that is not."""
        start, size = self.all[stream]
        each, places = self._side, [self._side * (1 + number) for number in self._chain(self._follows, start)]
        if size < self._least:
            each, over = self._each, self._side // self._each
            places = [self._side * (1 + self._under[number // over]) + number % over * each if number // over < len(self._under) else self.file.size
                      for number in self._chain(self._small, start)]
        content = b"".join(self._read(place, min(each, size - index * each), gap) for index, place in enumerate(places) if index * each < size)
        return content.ljust(size, gap) if gap else content

    def files(self) -> Iterator[str]:
        return iter(self.names)

    def open_file(self, name: str) -> io.BytesIO:
        return io.BytesIO(self.read(self.names[name]))

    def close(self) -> None:
        self.file.close()


class _Oib(ImageFile):
    """The files of FV1000: one file (OIB), or a text file and a folder of the same name (OIF)."""
    library = "oiffile"

    def __init__(self, path: Path, folder: Path | None = None):
        from oiffile import OifFile
        own = folder_of(path)
        parts = sorted(one for one in own.rglob("*") if one.is_file()) if own else []
        if any(_beside(str(one.relative_to(path.parent)), path, folder or path.parent) is None for one in parts):
            raise ValueError("a_file_of_it_lies_elsewhere")
        self._last, self.pictures = ("", np.empty(0)), []
        self.format, self.files = "OIF" if own else "OIB", tuple(map(str, parts))
        self._nameless = self._unnamed = False  # whether some of the names of its planes are lost, or all of them
        self._stream = None if own else _Ending(path)
        self._streams = None if self._stream is None else _Streams(self._stream)
        self._file: Any = OifFile(path) if self._streams is None else self._by_streams(path, self._streams, object.__new__(OifFile))
        planes = [name for series in self._file.series for name in series]
        # Its planes are files of about one length. The one that lies last, or the shortest one, tells whether one breaks off.
        for name in ([min(planes, key=self._length)] if own else reversed(planes) if _ends_short(path) else ()):
            try:
                self._read(name)
            except CutOff:
                self.cut = True
                break
            except Exception:  # noqa: S112 (that it cannot be unpacked says nothing about the end)
                continue
        for number, series in enumerate(self._file.series):
            files = dict(zip(series.indices, series, strict=True))
            # The picture on which a line or a point was chosen lies beside the scan of it: "s_C001-R001.tif".
            beside = "reference" if len(self._file.series) > 1 and all(re.search(r"-R\d+\.tif$", name, re.I) for name in files.values()) else None
            self.pictures += self._series(path, series, files, number, beside)

    def _by_streams(self, path: Path, streams: _Streams, file: Any) -> Any:
        """An OIB as the library shows one. By itself it does not begin when a part of the file is lost, as the settings and the names
        are first: they lie behind the planes."""
        said, self._nameless = self._told(streams, "OibInfo.txt", "OibSaveInfo")
        said = said.get("OibSaveInfo", {})
        streams.names = {str(name): stream for stream, name in said.items() if stream in streams.all}
        file._series, file.filesystem = None, streams
        file.mainfile, self.cut = self._told(streams, streams.names.get(said.get(said.get("MainFileName")), ""))
        if self._nameless or self.cut:
            streams.file.ends_with_zeros(path)
        if self._nameless and not any(name.lower().endswith(".tif") for name in streams.names):
            forms = list[Any]()
            for stream in sorted(streams.all):
                with suppress(Exception), tifffile.TiffFile(io.BytesIO(streams.read(stream))) as tif:
                    forms.append((tif.pages.first.shape, tif.pages.first.dtype))
                    streams.names[f"s{'x' * forms.index(forms[-1])}_Z{forms.count(forms[-1]):03}.tif"] = stream
            self._unnamed = bool(forms)
        file._files_flat = {name.rpartition("/")[2]: name for name in streams.names}
        return file

    @staticmethod
    def _told(streams: _Streams, stream: str, only: str = "") -> tuple[Mapping[str, Any], bool]:
        """The settings in a text of an OIB, by the lines that are there, and whether some are lost. ``only``: the one part that it has.
        What follows a gap may belong to any part, up to where the next one begins."""
        from oiffile import SettingsFile
        if stream not in streams.all:
            return {}, True
        content, whole = streams.read(stream, b"\xff"), len(streams.read(stream)) >= streams.all[stream][1]
        text = content.decode("utf-16" if content.startswith(b"\xff\xfe") else "utf-8" if content.startswith(b"[") else "utf-16-le", "replace")
        if whole and "\0\0" not in text:  # what is there, and somebody has written
            return SettingsFile(io.BytesIO(content), stream), False
        kept, known = [f"[{only}]"] if only else [], bool(only)
        for line in text.splitlines():
            broken = re.search("[\0\uffff\ufffd]", line)
            known = bool(only) or not broken and (known or line.startswith("["))
            if known and not broken:
                kept.append(line)
        return SettingsFile(io.BytesIO("\r\n".join(kept).encode("utf-16")), stream) if kept else {}, True

    def _series(self, path: Path, series: Any, files: Mapping[Any, str], number: int, beside: str | None) -> list[Picture]:
        main, first = self._file.mainfile, self._any(files.values())
        # What the rows are: of a line that is scanned again and again they are moments, and of an upright section heights.
        order = str(main.get("Axis Parameter Common", {}).get("AxisOrder") or "XY")
        rows = order[1] if beside is None and order[1:2] in ("T", "Z") and order[1] not in series.axes else "Y"
        axes, sizes = str(series.axes), dict(zip(series.axes, series.shape, strict=True))
        if self._nameless and beside is None:
            # The settings say how many planes there are, and the names that are left which of them these are: "s_C001Z002.tif".
            meant = [(one.get("AxisCode"), int(_positive(one.get("MaxSize")) or 0)) for index in range(2, 9)
                     if not self._unnamed and (one := main.get(f"Axis {index} Parameters Common"))]
            called = {name: {axis: int(place) - 1 for axis, place in re.findall(r"([A-Z])(\d{3,})", name.rpartition("/")[2])} for name in files.values()}
            sizes = {axis: length for axis, length in meant if length and axis != rows}
            for places in called.values():
                sizes |= {axis: max(sizes.get(axis, 1), place + 1) for axis, place in places.items()}
            axes, files = "".join(sizes), {tuple(places.get(axis, 0) for axis in sizes): name for name, places in called.items()}
            self.cut = self.cut or not meant or len(files) < math.prod(sizes.values())
        sizes = {**sizes, "Y": 1, rows: first.shape[0], "X": first.shape[1]}
        reference, common = main.get("Reference Image Parameter", {}), main.get("Acquisition Parameters Common", {})
        micro = {"um", "µm", "\u03bcm"}
        step = {axis: main.get(f"Axis {index} Parameters Common", {}) for index, axis in ((3, "Z"), (4, "T"))}
        step = {axis: one if one.get("AxisCode") == axis and not self._unnamed else {} for axis, one in step.items()}
        # Images that follow each other without a pause have no interval, only the time that all of them took.
        lasted = (_number(step["T"].get("EndPosition")) or 0) - (_number(step["T"].get("StartPosition")) or 0)
        lens = self._settings(next(iter(files.values())))
        numbers = sorted((key for key in main if re.fullmatch(r"Channel \d+ Parameters", key)), key=lambda key: int(key.split()[1]))
        place, planes = series.axes.find("C"), dict[int, str]()
        for at, name in files.items():  # the first plane of each colour
            planes.setdefault(at[place] if place >= 0 else 0, name)

        def read(at: dict[str, int]) -> np.ndarray:
            name = files.get(tuple(at.get(axis, 0) for axis in axes))
            if name is None:
                raise (CutOff if self._nameless else MissingPlane)("missing_plane")
            page = self._read(name)
            return page if rows == "Y" else page[at.get(rows, 0)][None]

        return _arranged(Picture(
            name=_text(str(main.get("File Info", {}).get("DataName", "")).removesuffix(".oif").removesuffix(".oib")) or path.stem, sizes={},
            dtype=np.dtype(first.dtype).newbyteorder("="),
            channels=() if self._unnamed else tuple(self._channel(main[key], self._settings(planes[number]) if number in planes else {}) for number, key in enumerate(numbers)),
            unnamed="Z" if self._unnamed and len(files) > 1 else "",
            bits=int(_positive(reference.get("ValidBitCounts")) or 0) or None, series=number, beside=beside,
            pixel_size_um=_pair(_positive(reference.get("WidthConvertValue")) if reference.get("WidthUnit") in micro else None,
                                _positive(reference.get("HeightConvertValue")) if reference.get("HeightUnit") in micro else None),
            z_step_um=_positive(step["Z"].get("Interval"), 1e-3),
            time_step_s=_positive(step["T"].get("Interval"), 1e-3) or _positive(lasted, 1e-3 / (_positive(step["T"].get("MaxSize")) or 1)),
            magnification=_positive(lens.get("Magnification")), numerical_aperture=_positive(lens.get("ObjectiveLens NAValue")),
            acquired=_moment(common.get("ImageCaputreDate"))), sizes, read, len(files) * (1 if rows == "Y" else first.shape[0]))

    def _any(self, names: Iterable[str]) -> np.ndarray:
        """The first plane that is there: all of them have one form."""
        problem: Exception = MissingPlane("missing_plane")
        for name in names:
            try:
                return self._read(name)
            except MissingPlane as one:
                problem = one
        raise problem

    def _length(self, name: str) -> int:
        with suppress(OSError), self._file.open_file(name) as stream:
            return stream.seek(0, os.SEEK_END)
        return 0

    def _settings(self, name: str) -> Mapping[str, Any]:
        """The settings of a plane, which lie in a text beside it: "s_C001.pty" beside "s_C001.tif"."""
        from oiffile import SettingsFile
        beside = re.sub(r"\.tif$", ".pty", name, flags=re.I)
        with _tolerant():
            if self._streams is not None:
                settings, less = self._told(self._streams, self._streams.names[beside])
                self.cut = self.cut or less
                return settings.get("Acquisition Parameters Common", {})
            with self._file.open_file(beside) as stream:
                return SettingsFile(stream, name=name).get("Acquisition Parameters Common", {})
        return {}

    @staticmethod
    def _channel(more: Mapping[str, Any], taken: Mapping[str, Any]) -> Channel:
        """``taken``: the settings of its first plane."""
        name, counts = _text(more.get("CH Name")), taken.get("PMTDetectingMode") == "PhotonCount"
        voltage = taken.get("CountingPMTVoltage") if counts else taken.get("PMTVoltage", more.get("AnalogPMTVoltage"))
        return Channel(name=name, dye=_dye(more.get("DyeName")), excitation_nm=_wavelength(more.get("ExcitationWavelength")),
                       emission_nm=_wavelength(more.get("EmissionWavelength")), transmitted=bool(name and name.upper().startswith("TD")),
                       gain=_number(voltage), digital_gain=None if counts else _positive(taken.get("AnalogPMTGain")), light_power=_positive(taken.get("ExcitationOutPutLevel")),
                       pinhole_um=_positive(taken.get("PinholeDiameter"), 1e-3), scanned=True, before=(None, _number(more.get("AnalogPMTVoltage"))))

    def _read(self, name: str) -> np.ndarray:
        def unpacked() -> np.ndarray:
            with self._file.open_file(name) as stream:
                size = stream.seek(0, os.SEEK_END)
                stream.seek(0)
                if size < 16:
                    raise CutOff("ends_before_this_plane")
                with tifffile.TiffFile(stream) as tif:
                    if not tif.pages:
                        raise CutOff("ends_before_this_plane")
                    return _Plane(tif.pages.first, size).read()
        if self._last[0] != name:
            self._last = name, unpacked() if self._streams is None else self._streams.file.whole(unpacked)
        return self._last[1]

    def close(self) -> None:
        with suppress(AttributeError):
            (self._stream or self._file).close()


class _Oir(ImageFile):
    format, library = "OIR", "oirfile"

    def __init__(self, path: Path, folder: Path | None = None):
        from oirfile import OirFile
        # A long recording goes on in "x_00001", "x_00002" and so on.
        further = [one.name for one in path.parent.iterdir() if re.fullmatch(re.escape(path.stem) + r"_\d{5}", one.name)]
        self.absent = tuple(sorted(name for name in further if _beside(name, path, folder or path.parent) is None))
        listed, every, until = _oir_list(path)
        self._stream, self._lost = _Ending(path, listed, until), bool(listed)
        self._file = OirFile(self._stream, multifile=not self.absent)
        self._block: tuple[Any, np.ndarray] = (None, np.empty(0))  # the plane that was put together last
        # The colours in the order of the settings. They lie in the same order in the file, when those are lost.
        held = dict.fromkeys(key[3] for key in self._file._pixel_map)
        self._guids = [*(channel.id for channel in self._file.channels if held.pop(channel.id, "") is None), *held]
        self.files = tuple(sorted(self._file.companion_files))
        scale, unit = self._file.coord_scales, self._file.coord_units
        size = [_positive(scale.get(axis)) if unit.get(axis) == "micrometer" else None for axis in "XYZ"]
        names = [str(name) for name in self._file.coords.get("C", ())]
        known = {channel.name: channel for channel in reversed(self._file.channels)}
        chosen, texts = [known.get(name) for name in names] if names else list(self._file.channels[:1]), self._texts(self._file.xml_metadata)
        dyes, (magnification, aperture) = self._dyes(texts, self._taken(texts)), self._optics(texts)
        if self._lost and not every:  # its settings say how many planes there were to be, when they are not lost, too
            spread = [length for _, length in self._file._axis_extents]
            meant = [int(self._file._axis_info.get(name, {}).get("maxSize", 1)) for name in ("TIMELAPSE", "LAMBDA", "ZSTACK")]
            self.cut = not self._file.channels or len(self._file._pixel_map) < math.prod(spread) * len(self._guids) or spread != meant and not self._file.is_linescan
        self.pictures = _arranged(Picture(
            name=path.stem, sizes={}, dtype=np.dtype(self._file.dtype).newbyteorder("="), unnamed="" if self._file.channels or len(self._guids) < 2 else "C",
            channels=tuple(replace(dyes.get(channel.id, Channel(scanned=True)), name=_text(channel.name), transmitted=str(channel.name).upper().startswith("TD"))
                           if channel else Channel(scanned=True) for channel in chosen),
            bits=self._file.bitspersample or None, pixel_size_um=_pair(size[0], size[1]), z_step_um=size[2],
            time_step_s=_positive(scale.get("T")) if unit.get("T") == "second" else None, acquired=_moment(self._file.datetime),
            magnification=magnification, numerical_aperture=aperture),
            {"E" if axis == "L" else axis: length for axis, length in self._file.sizes.items()}, self._at,
            len(self._file._pixel_map) * (self._file.sizes.get("T", 1) if self._file.is_linescan else 1), colours=self._file.sizes.get("S") == 3)
        if self._lost and not every and not self.cut:  # the blocks of the last plane lie last
            with _tolerant():
                try:
                    self._joined({}, self._file.is_linescan, "", next(reversed(self._file._pixel_map)))
                except CutOff:
                    self.cut = True

    @classmethod
    def _texts(cls, record: Any) -> list[str]:
        """The texts of a file, in which it describes itself, however the library groups them."""
        if isinstance(record, (Mapping, list, tuple)):
            return [text for one in (record.values() if isinstance(record, Mapping) else record) for text in cls._texts(one)]
        return [record.decode("utf-8", "replace") if isinstance(record, bytes) else str(record)]

    @staticmethod
    def _taken(texts: Iterable[str]) -> dict[str, dict[str, Any]]:
        """How each colour was taken, by the number of the colour: the voltage of its detector, its pinhole, and how much came
        through of the laser that lit it. One text says it for all of them."""
        text = next((one for one in texts if "<lsmimage:imageProperties" in one[:2000]), "")

        def parts(kind: str, key: str) -> list[tuple[str, str]]:
            return re.findall(rf'<\w+:{kind}\b[^>]*\b{key}="([^"]+)"[^>]*>(.*?)</\w+:{kind}>', text, re.S)

        def value(name: str, inside: str) -> float | None:
            return _positive(one[1]) if (one := re.search(rf":{name}>([^<]*)<", inside)) else None

        powers = {laser: value("transmissivity", inside) for laser, inside in parts("mainLaser", "laserDataId")}
        # The silicon detectors of the newer microscopes have no voltage: it is written as 0.
        found = {name: {"gain": value("voltage", inside), "digital_gain": value("gain", inside)} for name, inside in parts("pmt", "channelId")}
        for name, inside in parts("channel", "id"):
            lasers = set(re.findall(r":laserDataId>([^<]*)<", inside))
            own = {"light_power": powers.get(next(iter(lasers))) if len(lasers) == 1 else None, "pinhole_um": value("pinholeDiameter", inside)}
            found.setdefault(name, {}).update({key: one for key, one in own.items() if one is not None})
        return found

    @staticmethod
    def _dyes(texts: Iterable[str], taken: Mapping[str, Mapping[str, Any]]) -> dict[str, Channel]:
        """The dye of each colour, by the number of the colour: each has a text of its own."""
        found = {}
        for text in texts:
            if key := re.search(r'xsi:type="lsmimage:NormalChannel"[^>]*\bid="([^"]+)"', text[:2000]):
                said = {name: one[1] for name in ("dyeName", "excitationWavelength", "emissionWavelength") if (one := re.search(rf":{name}>([^<]*)<", text))}
                found[key[1]] = Channel(dye=_dye(said.get("dyeName")), excitation_nm=_wavelength(said.get("excitationWavelength")),
                                        emission_nm=_wavelength(said.get("emissionWavelength")), scanned=True, before=(None, None), **taken.get(key[1], {}))
        return found

    @staticmethod
    def _optics(texts: Iterable[str]) -> tuple[float | None, float | None]:
        """The magnification and the aperture of the lens."""
        for text in texts:
            if lens := re.search(r":objectiveLens\b(.*?)</\w+:objectiveLens>", text, re.S):
                said = [re.search(rf":{name}>([^<]*)<", lens[1]) for name in ("magnification", "naValue")]
                return _positive(said[0][1]) if said[0] else None, _positive(said[1][1]) if said[1] else None
        return None, None

    def _at(self, at: dict[str, int]) -> np.ndarray:
        """One plane. The library itself gives all planes at once, and zeros for whatever the file does not hold."""
        lines, colours = self._file.is_linescan, self._guids
        planes = [self._joined(at, lines, colour) for colour in (colours if "S" in self._file.sizes else colours[at.get("C", 0):][:1])]
        plane = np.stack(planes, axis=-1) if len(planes) > 1 else planes[0]
        return plane[at.get("T", 0)][None] if lines else plane

    def _joined(self, at: dict[str, int], lines: bool, colour: str, key: Any = None) -> np.ndarray:
        """The blocks of one colour, put together. Of a line that is scanned again and again they hold all times."""
        file: Any = self._file
        (time, _), (wave, _), (height, _) = file._axis_extents
        key = key or (time + (0 if lines else at.get("T", 0)), wave + at.get("E", 0), height + at.get("Z", 0), colour)
        if self._block[0] != key:
            kind, shape = np.dtype(file.dtype), (file.sizes["T" if lines else "Y"], file.sizes["X"])

            def joined() -> np.ndarray:
                parts = [bytes(file._file_cache.read(file.companion_files[number - 1], place, length) if number else file._read_at(place, length))
                         for number, place, length in file._pixel_map.get(key, ())]
                if any(len(part) < length for part, (_, _, length) in zip(parts, file._pixel_map.get(key, ()), strict=True)) or (
                        sum(map(len, parts)) < math.prod(shape) * kind.itemsize):
                    raise (CutOff if self._lost else MissingPlane)("missing_plane")
                return np.frombuffer(b"".join(parts), dtype=kind, count=math.prod(shape)).reshape(shape)
            self._block = key, self._stream.whole(joined)
        return self._block[1]

    def close(self) -> None:
        with suppress(AttributeError):
            self._file.close()
        self._stream.close()


def _oir_list(path: Path) -> tuple[dict[int, bytes], bool, int]:
    """What to tell the library when an OIR file ends before the list of its blocks: a list of those that are there, as it
    would stand behind them (``_Ending``). Each block begins with its length, and the next one follows. Whether these are all:
    its head says where the list begins. And up to where the file was written."""
    size = path.stat().st_size
    with path.open("rb") as stream:
        head = stream.read(96)
        if len(head) < 96:
            return {}, True, size
        ends, begins = struct.unpack_from("<QQ", head, 32)
        if ends <= size:
            if (until := _written(path)) > ends - 64:
                return {}, True, size
            size = until  # the list, which lies last, is not all there
        blocks, place = list[int](), 96
        while place + 8 <= size:
            stream.seek(place)
            behind, kind = struct.unpack("<II", stream.read(8))
            # An empty block may lie among the others. One without a kind is where nothing was written any more. Of pixels it is known
            # how many are missing.
            if not behind and not kind or place + 8 + behind > size and kind != 4:
                break
            blocks.append(place)
            place += 8 + behind
    return {32: struct.pack("<QQ", size + 4 + 8 * len(blocks), size), size: b"\xff" * 4 + struct.pack(f"<{len(blocks)}Q", *blocks)}, begins <= place <= size, size


def _beside(name: str, path: Path, folder: Path) -> Path | None:
    """The file that ``path`` calls by this name. None when it is not there, or lies outside of ``folder``, also by way of a
    link. That is said by the name alone, before the disk is asked: a name may be the address of another computer."""
    folder, place = folder.resolve(), Path(os.path.abspath(path.parent.resolve() / name.replace("\\", "/")))
    return place if place.is_relative_to(folder) and place.is_file() and place.resolve().is_relative_to(folder) else None


# --- The files of a set (rule 2) ---

def _parts(name: str) -> list[str]:
    """A path by its parts, however the computer that wrote it writes paths, and without the letter of a drive."""
    path = os.path.normpath(re.sub(r"^[A-Za-z]:", "", unicodedata.normalize("NFC", name).replace("\\", "/"))).replace("\\", "/")
    return [part for part in path.split("/") if part not in ("", ".")]


def _mark(text: Any) -> str:
    """The mark of a file (UUID), as it can be compared."""
    return str(text or "").strip().lower().removeprefix("urn:uuid:")


Said = tuple[str, str]  # a file in a record: its name, and its mark, or nothing


class _Chosen:
    """The files below a folder, for the names in the record of one of them.

    A name means the file that lies where the record says: seen from the file with the record, from where that had been when the set
    was copied as a whole (``_moved``), or as it is written. When none lies there, it means the one that has the mark which the
    record gives it. Nothing else is taken for it, however much its name is like that: other days and plates have files of the same
    names. A file with another mark is another file, wherever it lies (``_fits``), and two names never mean the same one."""
    MOST = 100_000  # files among which one is looked for: when there are more, nobody knows whether it is the only one

    def __init__(self, path: Path, folder: Path):
        self._path, self._folder, self._marks = path.resolve(), folder.resolve(), dict[Path, str]()
        self._here, self._holds = _parts(self._path.parent.as_posix()), False
        self._names = dict[str, str]()  # by the mark that only one of them has

    @cached_property
    def _by_name(self) -> dict[str, list[Path]]:
        found, count = dict[str, list[Path]](), 0
        for above, _, names in os.walk(self._folder):
            count += len(names)
            if count > self.MOST:
                return {}
            for name in names:
                found.setdefault(unicodedata.normalize("NFC", name).casefold(), []).append(Path(above, name))
        return found

    @cached_property
    def _by_mark(self) -> dict[str, list[Path]]:
        """The TIFFs beside the file with the record, by their own marks: one that was renamed still has its mark."""
        beside, found = [one for one in self._path.parent.iterdir() if re.search(r"\.(tiff?|tf[28]|btf)$", one.name, re.I)], dict[str, list[Path]]()
        for one in sorted(beside) if len(beside) <= 2000 else ():
            found.setdefault(self.mark(one), []).append(one)
        return found

    def mark(self, place: Path) -> str:
        """The mark that a file has for itself. Nothing when it has none."""
        if place not in self._marks:
            self._marks[place] = ""
            with _tolerant():
                self._marks[place] = _own_mark(place)
        return self._marks[place]

    def find(self, said: Iterable[Said], own: str | None = None, others: bool = False) -> dict[Said, Path]:
        """The files that a record means, by what it says of each. ``own``: the mark of the file with the record, when that has
        pixels itself and may be one of them. None when it only holds the record. ``others``: it also has planes without a name,
        which lie in the file with the record, so that the names are those of others."""
        names, self._holds = list(dict.fromkeys(said)), own is not None
        if own is not None:
            self._marks[self._path] = own
            if not others and len({name for name, _ in names}) == 1 and len({mark for _, mark in names if mark}) < 2:
                return {one: self._path for one in names}  # it speaks of one file, whatever it calls this one
        shared = Counter(mark for _, mark in {(tuple(_parts(name)), mark) for name, mark in names})  # a mark of several files says nothing
        marks = {one: one[1] if shared[one[1]] == 1 else "" for one in names}
        self._names = {mark: name for (name, _), mark in marks.items() if mark}
        moved, by_place = self._moved(marks), dict[Path, dict[Said, tuple[int, int]]]()
        for one, mark in marks.items():
            if best := self._best(one[0], mark, moved):
                by_place.setdefault(best[1], {})[one] = best[0]
        kept = dict[Said, Path]()
        for place, ranks in by_place.items():
            nearest = {tuple(_parts(name)) for (name, _), rank in ranks.items() if rank == max(ranks.values())}
            if len(nearest) == 1:
                kept |= {one: place for one in ranks if tuple(_parts(one[0])) in nearest}
        return kept

    def _moved(self, marks: Mapping[Said, str]) -> tuple[str, ...] | None:
        """What the record calls the folder in which its file lies now: the one with which all of its names lead to files, each to
        another one, or else most of them, when its path also ends most like that of the folder. None when that may be several."""
        named, alike = {one: _parts(one[0]) for one in marks}, dict[tuple[str, ...], int]()
        if self._holds:
            own, here = self.mark(self._path), [*self._here, _parts(self._path.name)[-1]]
            alike = {tuple(parts[:-1]): _ends_alike(parts, here) for one, parts in named.items()
                     if parts and (own and marks[one] == own or parts[-1].casefold() == here[-1].casefold())}
        else:  # the folder of the files, or one above them
            above = os.path.commonprefix([parts[:-1] for one, parts in named.items() if _is_whole_path(one[0])])
            alike = {tuple(above[:length]): 0 for length in range(len(above) + 1)}
        if len(alike) * len(named) > self.MOST * 10:
            return None
        led = {folder: len({self._at(one[0], marks[one], folder) for one in named} - {None}) for folder in alike}
        best = [folder for folder in led if led[folder] == len({*map(tuple, named.values())})] or [
            folder for folder in led if led[folder] == max(led.values()) > 0 and alike[folder] == max(alike.values())]
        return best[0] if len(best) == 1 else None

    def _best(self, name: str, mark: str, moved: tuple[str, ...] | None) -> tuple[tuple[int, int], Path] | None:
        """The file that one name means, and how much speaks for it: a mark that is the same, and that it lies in its place."""
        parts = _parts(name)
        for folder, much in (*([(moved, 2)] if moved is not None else []), (None, 1)):
            if parts and (place := self._at(name, mark, folder)) is not None:
                return (1 + bool(mark and self.mark(place) == mark), much), place
        if not mark:
            return None
        called = {found[-1].casefold() for one in self._names.values() if (found := _parts(one))}  # a file with such a name is that one, or none
        there = [place for place in (self._by_name.get(parts[-1].casefold(), ()) if parts else ()) if self.mark(place) == mark] or [
            place for place in self._by_mark.get(mark, ()) if _parts(place.name)[-1].casefold() not in called]
        there = [place for place in there if self._fits(place, mark, None)]
        # There may be copies of it.
        return ((2, 0), max(there, key=lambda place: (_ends_alike(_parts(place.as_posix()), parts), place == self._path, place.parent == self._path.parent, str(place)))) if there else None

    def _at(self, name: str, mark: str, moved: tuple[str, ...] | None) -> Path | None:
        """The file where a name leads from the folder that the record calls ``moved``, or as it is written (None)."""
        parts, above = _parts(name), "/-" * 64  # a name may begin with the way up
        if not parts:
            return None
        if moved is not None:
            way = os.path.relpath("/".join([above, *parts]), "/".join([above, *moved])).replace("\\", "/")
            parts = _parts("/" + "/".join([*self._here, way]))
        elif not _is_whole_path(name):
            parts = _parts("/" + "/".join([*self._here, name.replace("\\", "/")]))
        place: Path | None = Path(self._path.anchor, *parts)
        if parts and place is not None and not place.is_file():  # its letters may be written in another way: by a Mac, or in capitals
            same = [one for one in self._by_name.get(parts[-1].casefold(), ()) if [*map(str.casefold, _parts(one.as_posix()))] == [*map(str.casefold, parts)]]
            place = same[0] if len(same) == 1 else None
        return place if parts and place is not None and self._fits(place, mark, moved) else None

    def _fits(self, place: Path, mark: str, moved: tuple[str, ...] | None) -> bool:
        """Whether a file can be the one that has this mark in the record: it lies in the folder, and has no other mark itself. Some
        programs write one text into all files of a set: then the mark in it is that of the set, or of one of the files, and says
        nothing about the others. But when one is the same as that file, it is a copy of it."""
        if not (place.is_relative_to(self._folder) and (self._holds or place != self._path) and place.is_file() and place.resolve().is_relative_to(self._folder)):
            return False
        own = self.mark(place)
        if not mark or own in ("", mark):
            return True
        if not self._holds or own != self.mark(self._path):
            return False
        first = self._at(self._names[own], own, moved) if own in self._names else None
        return own not in self._names or first is not None and first != place and not filecmp.cmp(first, place, shallow=False)


def _is_whole_path(name: str) -> bool:
    """Whether a name starts at a drive, or at the root of a computer."""
    return bool(re.match(r"[A-Za-z]:|[/\\]", name))


def _ends_alike(one: Sequence[str], other: Sequence[str]) -> int:
    """How many of their last parts two paths share."""
    return sum(1 for _ in itertools.takewhile(lambda pair: pair[0].casefold() == pair[1].casefold(), zip(reversed(one), reversed(other), strict=False)))


# --- TIFF ---

TIFFS = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")
# How many bytes a value of a TIFF has, by the number of its type.
VALUES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4, 16: 8, 17: 8, 18: 8}
WHOLE = frozenset({1, 3, 4, 6, 8, 9, 13, 16, 17, 18})  # those of whole numbers
# What a page has to say so that anybody can read its pixels, as far as it may lie outside of its list of tags: how many bits a
# value has and what they mean, where the strips or tiles lie, and the tables that they share.
NEEDED = (258, 273, 324, 339, 347)


class _Skeleton:
    """How a TIFF writes down where its parts lie."""

    def __init__(self, stream: Any, path: Path):
        self._stream, self.size = stream, path.stat().st_size
        head = stream.read(16)
        self._order: Any = "little" if head[:1] == b"I" else "big"
        big = head[2:4] in (b"+\x00", b"\x00+")
        self._counted, self._value, self._tag = (8, 8, struct.Struct("<HHQ8s" if head[:1] == b"I" else ">HHQ8s")) if big else (
            2, 4, struct.Struct("<HHI4s" if head[:1] == b"I" else ">HHI4s"))
        # Hamamatsu writes the places of the pages with eight bytes into a file of the smaller kind.
        self.named = 8 if big or path.suffix.lower() == ".ndpi" else 4
        self.start = 8 if big else 4  # where the place of the first page stands
        self.entries = dict[int, int]()  # where each tag of the page stands that was read last
        self.is_page = False  # and whether that is a list of tags, and no pixels that are read as one

    def number(self, place: int, length: int) -> int | None:
        """A number of the file, when all of it is there."""
        self._stream.seek(place)
        content = self._stream.read(length)
        return int.from_bytes(content, self._order) if len(content) == length else None

    def numbers(self, place: int, length: int, count: int) -> list[int]:
        """The numbers of a tag, but for zeros, as far as they are there."""
        self._stream.seek(place)
        content, each = self._stream.read(min(length, self.size)), length // max(count, 1)
        kind = {4: "u4", 8: "u8"}.get(each, "u1")
        found = np.frombuffer(content[:len(content) // int(kind[1]) * int(kind[1])], kind if self._order == "little" else f">{kind}")
        return found[found > 0].tolist()

    def tags(self, page: int) -> tuple[dict[int, tuple[int, int, int]], int] | None:
        """What a page says: of each tag where its values lie, how many bytes they have and how many there are. And where the
        place of the next page stands. None when its list of tags is not all there."""
        count = self.number(page, self._counted)
        if count is None:
            return None
        if not 0 < count <= 4096:  # no page has so many; the library believes it neither
            raise ValueError("no_page_at_the_place_of_one")
        content = self._stream.read(count * self._tag.size)
        if len(content) < count * self._tag.size:
            return None
        said, self.entries, entry, sides, good, before = {}, {}, page + self._counted, dict[int, list[bool]](), 0, -1
        for code, kind, values, place in self._tag.iter_unpack(content):
            length, self.entries[code] = VALUES.get(kind, 1) * values, entry
            entry += self._tag.size
            said[code] = (entry - self._value if length <= self._value else int.from_bytes(place, self._order), length, values)
            if code in (256, 257):
                sides.setdefault(code, []).append(kind in WHOLE and values == 1 and any(place[:VALUES[kind]]))
            good, before = good + (kind in VALUES and code > before), code
        # A page says how wide and how high it is, each in one number, and its tags stand in their order, with types that there are.
        # Pixels may hold the marks of both sides by chance, or lead into the list of a page that lies behind them.
        self.is_page = len(sides) == 2 and all(map(all, sides.values())) and 2 * good > count
        return said, entry


class _Pages:
    """The list of the pages of a TIFF, each of which names the place of the next one, as far as the file has it. ``broken``: it
    goes on behind the end of the file, or where there is no page; ``open``: right at its end, where some programs leave it.
    ``back``: it leads back to a page that it had already, as when the last one names itself. It ends there, and the general
    reader does not notice."""

    def __init__(self, path: Path):
        self.starts, self.broken, self.open, self.back = list[int](), False, False, False
        self.planes, self.uses = 1, tuple[int, ...]()  # of the first page: how many planes of MetaMorph lie in one piece behind it, and where its values lie
        self.reach, self.values = 0, set[tuple[int, int]]()  # where the last of the lists ends, and where the values lie that they name, but for the pixels
        # What the library is told instead of a name that leads nowhere, so that its list ends there, too (``_Ending``).
        self.other = dict[int, bytes]()
        with path.open("rb") as stream:
            form = _Skeleton(stream, path)
            named, pages, nested = form.start, list[tuple[int, int, bool]](), set[int]()
            seen = set[int]()
            while following := form.number(named, form.named):
                if following in seen:
                    self.back = True
                    break
                if following >= form.size:
                    self.open, self.broken = following == form.size, following > form.size or not pages
                    break
                try:
                    page = form.tags(following)
                except ValueError:
                    if not pages:
                        raise
                    self.broken = True
                    break
                if page is None or pages and not form.is_page:
                    self.broken = True
                    break
                said, named = page
                self.reach = max(self.reach, named + form.named)
                self.values |= {(place, length) for place, length, _ in said.values() if not following <= place < named and place + length <= form.size}
                seen.add(following)
                pages.append((following, named, all(place + length <= form.size for code in NEEDED if code in said for place, length, _ in [said[code]])))
                if len(pages) == 1:
                    self.planes, self.uses = said.get(33629, (0, 0, 1))[2], (following, *(place for place, _, _ in said.values()))
                if 330 in said:  # pages within the page
                    inner = form.numbers(*said[330])
                    if len(set(inner)) < len(inner) or nested & set(inner):  # and they are always the same
                        self.back, self.other[form.entries[330]] = True, b"\xff\xff"  # a tag that nobody knows
                    nested |= set(inner)
            else:
                self.broken = following is None
        while pages and not pages[-1][2]:  # where its pixels lie stood behind them, and is lost with them
            pages.pop()
            self.broken = True
        if not pages:
            raise CutOff("ends_before_its_first_plane") if self.broken else ValueError("no_pages")
        self.starts, self.size = [start for start, _, _ in pages], form.size
        if self.broken or following:
            self.other[pages[-1][1]] = bytes(form.named)


def _record_in(path: Path, most: int | None = None) -> bytes:
    """What a file says about itself: the text of the first page of a TIFF, or the file as it is. ``most``: bytes of it."""
    most = min(most or 1 << 40, path.stat().st_size)
    with path.open("rb") as stream:
        if stream.read(4) in TIFFS:
            stream.seek(0)
            form = _Skeleton(stream, path)
            said = form.tags(form.number(form.start, form.named) or 0)
            place, length, _ = said[0].get(270, (0, 0, 0)) if said else (0, 0, 0)
            stream.seek(place)
            return stream.read(min(length, most)).rstrip(b"\0")
        stream.seek(0)
        return stream.read(most)


def _own_mark(path: Path) -> str:
    """The mark that a file has for itself in its OME record."""
    found = re.search(rb"<(?:\w+:)?OME\s[^>]*?\bUUID\s*=\s*[\"']([^\"']*)", _record_in(path, 1 << 16))
    return _mark(found[1].decode("utf-8", "replace")) if found else ""


class _Place:
    """A file of a set, which is only open while it is read: a set may have thousands."""
    mode = "rb"

    def __init__(self, path: Path, other: Mapping[int, bytes]):
        self.path, self._other = str(path), other

    def open(self) -> _Ending:
        return _Ending(self.path, self._other)


class _Library(tifffile.TiffFile):  # type: ignore[misc]
    """The library, which has the further files of a set as ``members``, and opens none by a name that it finds in a record."""
    members: Mapping[str, tifffile.TiffFile] = {}

    @property
    def _files(self) -> dict[str | None, tifffile.TiffFile]:  # type: ignore[override]
        return self._named

    @_files.setter
    def _files(self, named: dict[str | None, tifffile.TiffFile]) -> None:
        self._named = dict(named)
        self._named.update(self.members)


class _Set:
    """An OME record, and the files that it means. ``text`` is the record as tifffile gets it: each image has its number for a
    name, and each file the mark under which ``members`` has it, "own" for the one that is opened. One that is not there has a
    mark that nobody has. ``path``: the file with the record. ``opened``: how many pages it has, when it is the one that is opened."""

    def __init__(self, root: Any, path: Path, folder: Path, opened: int | None = None):
        from xml.etree import ElementTree
        self.path, self.members, self.broken = path.resolve(), dict[str, tifffile.TiffFile](), False
        with path.open("rb") as stream:
            holds = stream.read(4) in TIFFS  # and is no file of text beside those with the pixels
        for data in [node for node in root.iter() if _kind(node) == "TiffData"] if holds and opened is None else ():
            if not _inside(data, "UUID"):  # it means the file with the record, and not the one that is opened
                ElementTree.SubElement(data, "UUID", FileName=path.name).text = root.get("UUID")
        named = [node for node in root.iter() if _kind(node) == "UUID"]
        said = [(node.get("FileName") or "", _mark(node.text)) for node in named]
        others = any(not _inside(node, "UUID") for node in root.iter() if _kind(node) == "TiffData")
        meant = _Chosen(path, folder).find(said, _mark(root.get("UUID")) if holds else None, others)
        absent, held = dict[str, None](), opened or 0
        for place in dict.fromkeys(meant.values()):
            if opened is None or place != self.path:
                with _tolerant():
                    held += self._open(place)
        for node, one in zip(named, said, strict=True):
            found = str(meant.get(one, ""))
            if found in self.members:
                node.text = node.attrib["FileName"] = found
            elif found == str(self.path) and opened is not None:
                node.text, node.attrib["FileName"] = "own", path.name
            else:
                absent[one[0] or one[1]] = None
                node.text = f"absent {one[0]}"
                node.attrib.setdefault("FileName", "absent")
        self.absent, images = tuple(filter(None, absent)), _ome_images(root)
        root.set("UUID", "own")
        most = max((math.prod(int(pixels.get(f"Size{axis}", 1)) for axis in "CZT") for _, pixels in images), default=0)
        if not _borne_out(most, held):
            raise ValueError("more_planes_than_the_file_holds")
        self.own = 0  # how many planes it looks for in the file that is opened
        for _, pixels in images:
            for data in _inside(pixels, "TiffData"):
                # How many planes lie there, when it says so. Of a file that is not there nobody can count them.
                count = data.get("PlaneCount", data.get("NumPlanes", "1" if any((one.text or "").startswith("absent ") for one in _inside(data, "UUID")) else None))
                if count is not None:
                    data.set("PlaneCount", str(min(int(count), most)))
                if opened is not None and all(one.text == "own" for one in _inside(data, "UUID")):
                    self.own = max(self.own, int(data.get("IFD", 0)) + int(data.get("PlaneCount", 1)))
        for node in list(root.iter()):  # an axis that lies within another one, with more places than can be, or none
            for along in [one for one in node if _kind(one).startswith("ModuloAlong")]:
                first, last, step = (_number(along.get(name, "1")) for name in ("Start", "End", "Step"))
                if not 1 <= ((last or 0) - (first or 0)) / (step or 1) + 1 <= most if "Start" in along.attrib else not _inside(along, "Label"):
                    node.remove(along)
        self.records = _ome_records(root)
        # The images of which at least one plane lies in a file that is there.
        self.present = [number for number, (_, pixels) in enumerate(images) if any(
            all(mark.text == "own" or mark.text in self.members for mark in _inside(data, "UUID")) for data in _inside(pixels, "TiffData") if holds or _inside(data, "UUID"))]
        for number, (image, _) in enumerate(images):
            image.set("Name", str(number))
        self.text = ElementTree.tostring(root, encoding="unicode")

    def _open(self, place: Path) -> int:
        """Reads the list of the pages of another file. One that ends before its first page is as good as absent."""
        listed = _Pages(place)
        member = tifffile.TiffFile(_Place(place, listed.other), name=str(place))  # type: ignore[arg-type]
        try:
            member.pages.cache = member.pages.useframes = True
            member.pages.set_keyframe(0)
            member.pages._load(None)
        finally:
            member.filehandle.close()
        self.members[str(place)], self.broken = member, self.broken or listed.broken
        return len(listed.starts)


# What the pixels of a TIFF mean (PhotometricInterpretation), as far as it matters here.
WHITE_IS_ZERO, RGB, TABLE, INKS, LUMINANCE = 0, 2, 3, 5, 6
JPEG = (7, 34892, 33007, 6)  # ways to pack that turn luminance into red, green and blue by themselves; the last one is from before 1995
JPEG2000_LUMINANCE = 33003  # a way of Aperio to pack luminance as it is, whatever the file says of its colours
ZLIB, PACKBITS = (8, 32946), 32773


class _Plane:
    """The pixels of one page of a TIFF, by the strips or tiles in which they lie. ``size``: how long its file is, or, when they
    are packed, up to where it was written (``_written``)."""

    def __init__(self, page: Any, size: int):
        self._page, self._form, self._size = page, page.keyframe, size
        form = self._form
        if 0 in form.shaped or form._dtype is None:
            raise MissingPlane("no_pixels")
        _, depth, self._height, self._width, self._together = form.shaped
        # Of luminance several pixels may share their colour: then a block of them has the light of each, and two values for all.
        self._shared = (1, 1)
        if form.photometric == LUMINANCE and form.compression not in tifffile.TIFF.IMAGE_COMPRESSIONS and self._together == 3:
            self._shared = tuple(form.subsampling or ((1, 1) if form.compression == 1 and sum(page.databytecounts) >= form.nbytes else (2, 2)))
        self._rows, self._columns = (form.tilelength * form.tiledepth, form.tilewidth) if form.is_tiled else (form.rowsperstrip, self._width)
        self._longest = self._needs(self._rows)
        # Whether its pixels lie there row by row, as they are.
        self._plain = (form.compression == form.predictor == form.fillorder == 1 and form.sampleformat != 5 and form.bitspersample in (8, 16, 32, 64, 128)
                       and self._shared == (1, 1) and (not form.is_tiled or depth == 1 and form.tilewidth == self._width and not self._height % form.tilelength))

    def _needs(self, rows: int) -> int:
        """How many bytes the pixels of so many rows of a strip or tile take when they are not packed."""
        if self._shared != (1, 1):
            across, down = self._shared
            return math.ceil(rows / down) * math.ceil(self._columns / across) * (across * down + 2)
        bits = self._form.bitspersample
        return rows * math.ceil(self._columns * (sum(bits) if isinstance(bits, tuple) else bits * self._together) / 8)

    def _need(self, index: int) -> int:
        """The same for one of them: the last strip may be shorter than the others."""
        strips = math.ceil(self._height / self._rows)
        return self._longest if self._form.is_tiled else self._needs(min(self._rows, self._height - index % strips * self._rows))

    @cached_property
    def pieces(self) -> list[tuple[int, int]]:
        """Where each strip or tile begins, and how many bytes its pixels need from there on. What is not packed is as long as its
        pixels are, whatever the file says of its length. What is packed is as long as the file says; when that is nothing, it
        reaches at most to what comes next. (0, 0) for one that was left out because there is nothing on it."""
        form, places, lengths = self._form, list(self._page.dataoffsets), list(self._page.databytecounts)
        count, packed = math.prod(form.chunked), form.compression != 1
        if places and not packed and (len(places) == 1 < count or form.is_stk or form.is_lsm):  # they follow each other
            if places[0] + form.nbytes > self._size:
                raise CutOff("ends_before_this_plane")
            needs = [self._need(index) for index in range(count)]
            places, lengths = list(itertools.accumulate(needs[:-1], initial=places[0])) if places[0] else [0] * count, needs
        if len(places) < count or not any(places[:count]):  # it does not say where they are
            raise MissingPlane("missing_plane")
        lengths += [0] * (count - len(lengths))
        known, often, pieces = sorted({*places, self._page.offset, self._size}), Counter(places), []
        for index in range(count):
            place, length = places[index], lengths[index]
            if not length and often[place] > 1:  # what is there belongs to another one
                place = 0
            if not place:
                if length:
                    raise MissingPlane("missing_tiles")
            elif not packed:
                length = length if form.is_tiled and 0 < length < self._longest else self._need(index)  # a tile at the edge may be shorter
            elif not length:
                following = known[min(bisect.bisect_right(known, place), len(known) - 1)]
                length = min(max(following - place, 0), 2 * self._longest + (1 << 16))
            pieces.append((place, length))
        return pieces

    @property
    def ended(self) -> bool:
        """Whether the file ends before all these pixels do. What is packed is unpacked to know that."""
        places = self._page.dataoffsets
        if len(places) and max(places) + max([self._longest, self._form.nbytes if len(places) == 1 else 0, *self._page.databytecounts]) <= self._size:
            return False
        try:
            late = [index for index, (place, length) in enumerate(self.pieces) if place + length > self._size]
            if late and self._form.compression == 1 or any(self.pieces[index][0] >= self._size for index in late):
                return True
            with self._stream() as stream:
                for index in late:
                    stream.seek(self.pieces[index][0])
                    self._unpacked(stream.read(self._there(index)), index)
        except CutOff:
            return True
        except MemoryError:
            raise
        except Exception:  # noqa: S110 (what cannot be unpacked is no sign that the file ends)
            pass
        return False

    def _there(self, index: int) -> int:
        """How many bytes of a strip or tile are there."""
        place, length = self.pieces[index]
        return min(length, max(self._size - place, 0))

    @contextmanager
    def _stream(self) -> Iterator[Any]:
        stream = self._page.parent.filehandle
        closed = stream.closed  # that of another file of a set is only open while it is read
        try:
            stream.open()
            yield stream
        finally:
            if closed:
                stream.close()

    def read(self, first: bool = False) -> np.ndarray:
        """All pixels, or some to begin with (``first``). ``MissingPlane`` when one of them is not there or cannot be unpacked."""
        form, pieces = self._form, self.pieces
        late = any(place + length > self._size for place, length in pieces)
        if late and form.compression == 1 or any(place >= self._size for place, _ in pieces):
            raise CutOff("ends_before_this_plane")
        with self._stream() as stream:
            if self._plain and sum(length for _, length in pieces) == form.nbytes and all(
                    place + length == following for (place, length), (following, _) in itertools.pairwise(pieces)):
                return _values(stream, pieces[0][0], np.dtype(form._dtype.char).newbyteorder(form.parent.byteorder), form.shape, first)
            if first:
                index = next(index for index, (place, _) in enumerate(pieces) if place)
                stream.seek(pieces[index][0])
                return self._unpacked(stream.read(self._there(index)), index)[0]
            if form.jpegheader is not None and not late:  # one JPEG with marks where each tile begins: as a whole it has no seams
                return self._page.asarray()
            plane = np.full(form.shaped, form.nodata, form._dtype)

            def put(piece: tuple[bytes | None, int]) -> None:
                data, index = piece
                if data is not None:
                    pixels, (sample, depth, row, column, _), (depths, rows, columns, _) = self._unpacked(data, index)
                    target = plane[sample, depth:depth + depths, row:row + rows, column:column + columns]
                    target[...] = pixels[:target.shape[0], :target.shape[1], :target.shape[2]]
            asked = [place for place, _ in pieces], [self._there(index) for index in range(len(pieces))]
            if form.maxworkers > 1:
                with ThreadPoolExecutor(form.maxworkers) as pool:
                    for some in stream.read_segments(*asked, flat=False, buffersize=1 << 24):
                        list(pool.map(put, some))
            else:
                for piece in stream.read_segments(*asked, buffersize=1 << 24):
                    put(piece)
        return plane.reshape(form.shape)

    def _unpacked(self, data: bytes, index: int) -> tuple[np.ndarray, Any, Any]:
        """The pixels of a strip or tile, with the place where they belong, when they do not need what is not there of it."""
        jpeg = self._form.compression in JPEG[:3] and self._form.jpegheader is None
        ended = len(data) < self.pieces[index][1]
        # Whoever unpacks a JPEG fills up what is missing without a word: one without its mark of the end is looked at more closely.
        if not ended and not (jpeg and data.rstrip(b"\0\xff")[-2:] != b"\xff\xd9"):
            return self._loosely(data, index)
        try:
            if jpeg and not _all_begun(data):
                raise CutOff("ends_before_this_plane")
            pixels = _proven(lambda follows: self._loosely(data + follows, index, ended)[0], data[-1:])
        except CutOff:
            if ended:
                raise
            raise MissingPlane("cannot_be_unpacked") from None
        return pixels, *self._decoded(None, index)[1:]

    def _loosely(self, data: bytes, index: int, ended: bool = False) -> tuple[Any, Any, Any]:
        """The same, when the library stumbles over what no pixel needs: something may follow what was packed by zlib, and PackBits
        does not end at all. The sum at the end of zlib tells whether the pixels are right: only when the file ends there
        (``ended``) are they taken without it. What cannot be unpacked is a plane that the file lacks."""
        way = self._form.compression
        try:
            return self._decoded(data, index)
        except MemoryError:
            raise
        except Exception as problem:
            with _tolerant():
                if way in ZLIB and self._form.fillorder == 1:
                    stream = zlib.decompressobj()
                    pixels = stream.decompress(data, self._longest)
                    while not (stream.eof or ended) and stream.decompress(stream.unconsumed_tail, 1 << 20):
                        pass  # on to the sum
                    if stream.eof or ended:
                        return self._decoded(zlib.compress(pixels, 0), index)
                elif way == PACKBITS and (length := _packed_length(data, self._need(index))) < len(data):
                    return self._decoded(data[:length], index)
            raise MissingPlane("cannot_be_unpacked") from problem

    def _decoded(self, data: bytes | None, index: int) -> tuple[Any, Any, Any]:
        form = self._form
        if self._shared == (1, 1):
            tables = {"jpegtables": self._page.jpegtables, "jpegheader": form.jpegheader} if form.compression in JPEG else {}
            return form.decode(data, index, **tables, _fullsize=False)
        row, column = divmod(index, math.ceil(self._width / self._columns))
        rows, columns = self._rows if form.is_tiled else min(self._rows, self._height - row * self._rows), self._columns
        where = (0, 0, row * self._rows, column * columns, 0), (1, rows, columns, 3)
        if data is None:
            return None, *where
        across, down = self._shared
        needed = self._needs(rows)
        if form.compression != 1:
            data = tifffile.TIFF.DECOMPRESSORS[form.compression](data, out=needed)
        blocks = np.frombuffer(data, np.uint8, needed).reshape(math.ceil(rows / down), math.ceil(columns / across), -1)
        light = blocks[..., :-2].reshape(*blocks.shape[:2], down, across).swapaxes(1, 2).reshape(blocks.shape[0] * down, -1)
        return np.dstack([light, blocks[..., -2:].repeat(down, 0).repeat(across, 1)])[None, :rows, :columns], *where


def _packed_length(data: bytes, needed: int) -> int:
    """How much of something that is packed by PackBits makes so many bytes."""
    at = made = 0
    while made < needed and at < len(data):
        head = data[at]
        made, at = (made + head + 1, at + head + 2) if head < 128 else (made + 257 - head, at + 2) if head > 128 else (made, at + 1)
    return at


class _Tiff(ImageFile):
    """TIFF and all that is built on it: OME, ImageJ, MetaMorph, Micro-Manager, LSM, the slide scanners."""
    format, library = "TIFF", "tifffile"
    _file: Any = None
    # What a slide scanner stores beside the slide, by the name that the library gives it.
    BESIDE = {"thumbnail": "thumbnail", "label": "label", "macro": "macro", "overview": "macro"}
    SCANNERS = ("svs", "ndpi", "scn", "bif", "philips", "qpi", "indica")
    # Records that say how many planes there are. Without one the pages are all that anybody knows.
    COUNTED = ("ome", "imagej", "shaped", "lsm", "stk", "mmstack", "ndtiff", "fluoview")

    def __init__(self, path: Path, folder: Path | None = None, known: _Set | None = None):
        self._path, self._size, self._list = path, path.stat().st_size, _Pages(path)
        self._set = known  # the OME record that tells what the pages are, also when it lies in another file
        self._told = dict[str, Any]()  # what the library is told about the file
        self._end = self._size  # before which a stack in one piece has to end
        self._last: tuple[Any, Any] = (None, None)  # the page that was read last, and its pixels
        self._until = dict[Path, int]()  # up to where the files with packed pixels were written
        self._stream, self._by_place = _Ending(path, self._list.other), False
        self._open()
        self._find_set(folder or path.parent)
        self._find_stack()
        if self._told or self._set is not None or self._by_place:
            self._open()
        series = self._series()
        if self.files:
            used = {str(self._file_of(page)) for one in series for page in one.pages if page is not None}
            self.files = tuple(sorted((used | {name for name in self.files if name in self._records_of_it}) - {str(path.resolve())}))
        self.format = "LSM" if self._file.is_lsm else "OME-TIFF" if self._file.is_ome else "TIFF"
        self.pictures = []
        for index, (one, record) in enumerate(zip(series, self._records(series), strict=True)):
            if 0 not in one.shape and any(_page(one, place) is not None for place in range(len(one.pages))):
                found = self._pictures(one, replace(record, series=index))
                self.pictures += found
                self.cut = self.cut or not found[0].beside and self._ends_in(one)
        if any(one.pixel_size_um is None for one in self.pictures) and (beside := beside_the_size(self._file)):
            self.pictures = [replace(one, resolution=beside) if one.pixel_size_um is None else one for one in self.pictures]

    def _open(self) -> None:
        """Opens the file, as far as it is known. By its place only when the library has to look for the files of its set itself."""
        if self._file is not None:
            self._file.close()
        self._stream.seek(0)
        try:
            self._file = _Library(self._path if self._by_place else self._stream, **self._told)
        except IndexError:  # an LSM file that ends before its second page
            self._told["is_lsm"] = False
            self._stream.seek(0)
            self._file = _Library(self._stream, **self._told)
        self._file.members = self._set.members if self._set is not None else {}

    def _find_set(self, folder: Path) -> None:
        """Where the other files of its set lie. None is opened before this is known of all of them."""
        found, absent, self._records_of_it = set[str](), set[str](), set[str]()
        if self._file.is_ome and self._set is None:
            self._told["is_ome"] = False  # unless the record can be read
            with _tolerant():
                from defusedxml import ElementTree
                root = ElementTree.fromstring(str(self._file.ome_metadata))
                # The files of a large set only name the one that has the record for all of them.
                index = next(((node.get("MetadataFile"), _mark(node.get("UUID"))) for node in _inside(root, "BinaryOnly") if node.get("MetadataFile")), None)
                place = _Chosen(self._path, folder).find([index]).get(index) if index else None
                if place is not None:
                    other = _Set(ElementTree.fromstring(_record_in(place)), place, folder)
                    if str(self._path.resolve()) in other.members:  # and is no record of another set
                        self._set, self._records_of_it = other, {str(place)}
                if self._set is None:
                    self._set, absent = _Set(root, self._path, folder, len(self._list.starts)), {index[0]} if index else set()
        if self._set is not None:
            found, absent = self._records_of_it | {*self._set.members}, absent | {*self._set.absent}
            self._told |= {"is_ome": True, "omexml": self._set.text}
        if self._file.is_micromanager:
            others = dict[str, Path | None](unknown=None)
            with _tolerant():
                others = {name: _beside(name, self._path, folder) for name in self._stack()}
                absent |= {name for name, place in others.items() if place is None}
            if None in others.values() or glob.has_magic(str(self._path.parent)):  # for the library a pattern of other folders
                self._told |= {"is_mmstack": False, "is_ndtiff": False}
            else:
                self._by_place = bool(others)
                found |= {str(place) for place in others.values()}
                self._records_of_it |= {name for name in found if Path(name).name == "NDTiff.index"}
        self.files, self.absent = tuple(sorted(found - {str(self._path.resolve())})), tuple(sorted(absent))

    def _stack(self) -> set[str]:
        """The files that the library may open for one of Micro-Manager by itself: all stacks that lie beside it, or those that
        the list beside it names. None when their numbers of planes are more than there can be: it makes a list for all of them."""
        record, index = self._file.micromanager_metadata or {}, self._path.with_name("NDTiff.index")
        if record.get("MajorVersion", 0) < 2:
            names = {one.name for one in self._path.parent.iterdir() if "_MMStack" in one.name}
            listed, said = np.asarray(record.get("IndexMap", np.zeros((1, 5)))), record.get("Summary") or {}
            most = [max(int(listed[:, axis].max(initial=0)) + 1, int(said.get(name) or 1)) for axis, name in enumerate(("Channels", "Slices", "Frames", "Positions"))]
            if not _borne_out(math.prod(most), len(listed) * max(len(names), 1)):
                self._told["is_mmstack"] = False
                return set()
            return names
        if not index.is_file():
            return set()
        if index.is_symlink():
            return {index.name}
        entries = list(tifffile.read_ndtiff_index(index))
        places = [[value for value in entry[0].values()] for entry in entries]
        spread = [len({*axis}) if any(isinstance(value, str) for value in axis) else max(axis) - min(axis) + 1 for axis in zip(*places, strict=False)]
        if not _borne_out(math.prod(spread), len(entries)):
            self._told["is_ndtiff"] = False
            return set()
        return {index.name, *(str(entry[1]) for entry in entries)}

    def _find_stack(self) -> None:
        """How the record of a stack fits the pages, where it only counts its planes. They may lie in one piece behind the first
        page, as ImageJ, MetaMorph and tifffile write them, or each has a page. When the file ends before them the library drops
        the stack, so it is told how long the file should be; which planes are there is seen when they are read. But when nothing
        breaks off and there are fewer than the record says, it was only copied together with some of them (``_copied``), and
        says nothing about these."""
        page, self._copied = self._file.pages.first, False
        start = page.dataoffsets[0] if page.is_final and page.dataoffsets else 0
        if start:
            self._end = min([self._size, *(place for place in (*self._list.uses, *self._list.starts) if place >= start + page.nbytes)])
        if self._by_place:
            return
        pages, planes, named = len(self._list.starts), self._list.planes, self._file.is_imagej or self._file.is_shaped
        with _tolerant():
            if self._set is not None:
                planes = self._set.own if pages == 1 else 1
            elif self._file.is_imagej:
                said = {name: int((self._file.imagej_metadata or {}).get(name, 1)) for name in ("frames", "slices", "channels")}
                planes = math.prod(said.values()) // (said["channels"] if said["channels"] == page.samplesperpixel else 1)
            elif self._file.is_shaped and pages == 1:
                planes = math.prod(tifffile.tifffile.shaped_description_metadata(str(page.shaped_description))["shape"]) // math.prod(page.shape)
        # In one piece: then hardly anything follows a single plane when the record was only copied with it.
        piece = self._set is None and start and self._end - start > page.nbytes + page.nbytes // page.imagelength and (pages == 1 or self._end == self._list.starts[1])
        if planes <= pages or piece and start + planes * page.nbytes <= self._end:
            return
        if pages > 1 and not piece and self._goes_on():
            self._list.broken = True
        breaks = self._list.broken or self._list.open
        if (breaks or piece) and _borne_out(planes, max(pages, (self._end - start) // page.nbytes if start else 1)):
            if self._file.is_imagej and start and start + planes * page.nbytes > self._size:
                self._told["size"] = self._stream.reach = start + planes * page.nbytes
        else:
            self._copied = pages == 1 or named

    def _goes_on(self) -> bool:
        """Whether there lies more behind the lists and the pixels of all pages than one of them takes, but for what the lists name
        there, such as the text of the file: then the name of the next page is lost, and with it all that follow."""
        reach, most = self._list.reach, 4096

        def left(end: int) -> int:
            return end - reach - sum(place + length - max(place, reach) for place, length in self._list.values if place + length > reach)

        for page in self._file.pages:
            reach = max([reach, *(place + length for place, length in zip(page.dataoffsets, page.databytecounts, strict=False) if place)])
            most = max(most, sum(page.databytecounts))
        if left(self._size) <= most:
            return False
        for page in self._file.pages:  # by what the pixels need, whatever the pages say of their length
            with _tolerant():
                pieces = self._plane(page).pieces
                reach, most = max([reach, *(place + length for place, length in pieces)]), max(most, sum(length for _, length in pieces))
        return left(_written(self._path)) > most

    def _series(self) -> Sequence[Any]:
        """The pages by what the file says of them, as long as that fits."""
        page = self._file.pages.first
        if self._copied:
            return self._file.series(kind="generic")
        if self._list.planes > 1 and not (self._file.is_stk and 33629 in page.tags):  # its settings lay behind the pixels, and are lost
            return [tifffile.TiffPageSeries([page], (self._list.planes, *page.shape), page.dtype, f"I{page.axes}", kind="stk")]
        with _tolerant():
            series = self._file.series
            fits = sum(len(one.pages) for one in series) >= len(self._file.pages) or not self._file.is_shaped
            if fits and all(_borne_out(self._planes(one), (self._end - start) // page.nbytes if (start := self._start(one)) is not None else len(one.pages)) for one in series):
                return series
        self._set, self.files, self._by_place = None, (), False
        self._told = {f"is_{kind}": False for kind in ("ome", "imagej", "shaped", "lsm", "stk", "mmstack", "ndtiff", "fluoview")}
        self._open()
        return self._file.series

    @staticmethod
    def _planes(series: Any) -> int:
        return max(1, math.prod(series.shape) // max(1, math.prod(series.keyframe.shape)))

    def _start(self, series: Any) -> int | None:
        """Where the planes of a series begin when they lie in one piece behind the only page that the library names for it."""
        page = series.keyframe
        return page.dataoffsets[0] if len(series._pages) == 1 < self._planes(series) and page.parent is self._file and page.is_final else None

    def _file_of(self, page: Any) -> Path:
        return self._path.resolve() if page.parent is self._file else Path(page.parent.filehandle.path)

    def _plane(self, page: Any) -> _Plane:
        path = self._file_of(page)
        if page.keyframe.compression == 1:
            return _Plane(page, self._size if page.parent is self._file else page.parent.filehandle.size)
        if path not in self._until:
            self._until[path] = _written(path)
        return _Plane(page, self._until[path])

    def _ends_in(self, series: Any) -> bool:
        """Whether the file, or one of its set, ends before a plane of a series does. When the list of the pages breaks off and no
        record says how many there are, nobody knows whether these are all."""
        planes, start = self._planes(series), self._start(series)
        if start is not None:
            return self._end == self._size < start + planes * series.keyframe.nbytes
        pages = [_page(series, place) for place in range(min(planes, len(series.pages) + 1))]
        broken, counted = self._list.broken or self._set is not None and self._set.broken, str(series.kind) in self.COUNTED
        if not counted and (broken or self._goes_on()) or (broken or self._list.open) and None in pages:
            return True
        return any(page is not None and self._ended(page) for page in pages)

    def _ended(self, page: Any) -> bool:
        with _tolerant():
            return self._plane(page).ended or page.is_virtual and not page.dataoffsets[0]
        return False

    def _records(self, series: Sequence[Any]) -> list[Picture]:
        """What the file says about each series, but the sizes and types."""
        if self._file.is_lsm:
            with _tolerant():
                return [self._lsm()] * len(series)
        known = self._set.records if self._set is not None else []
        if known and all(one.kind == "ome" for one in series):
            return [known[int(one.name)] for one in series]
        empty = Picture(name="", sizes={}, dtype=np.dtype("u1"), channels=())
        size = tiff_pixel_size(self._file)
        if size:
            empty = replace(empty, pixel_size_um=(size["pixel_size_x_um"], size["pixel_size_y_um"]))
        if len(known) == 1:  # which plane is which it does not say, or not so that it fits
            empty = replace(known[0], channels=(), z_step_um=None, time_step_s=None)
        kinds = (("is_micromanager", self._micromanager), ("is_imagej", self._imagej), ("is_metaseries", self._metaseries), ("is_stk", self._metamorph),
                 ("is_qpi", self._qpi))
        reading = next((reading for kind, reading in kinds if getattr(self._file, kind) and self._told.get(kind, True)), None)
        with _tolerant():
            return [reading(empty)] * len(series) if reading else [empty] * len(series)
        return [empty] * len(series)

    def _micromanager(self, picture: Picture) -> Picture:
        """The summary that Micro-Manager writes before the first page."""
        record = (self._file.micromanager_metadata or {}).get("Summary") or {}
        size, names = _positive(record.get("PixelSize_um")), record.get("ChNames")
        return replace(
            picture, channels=tuple(Channel(name=_text(name)) for name in names) if isinstance(names, list) else (),
            pixel_size_um=plausible_size(size, size) or picture.pixel_size_um, z_step_um=_positive(abs(_number(record.get("z-step_um")) or 0)),
            time_step_s=_positive(record.get("Interval_ms"), 1e-3))

    def _imagej(self, picture: Picture) -> Picture:
        record = self._file.imagej_metadata or {}
        unit = LENGTHS_UM.get(str(record.get("unit", "")).replace("\\u00B5", "µ").replace("micron", "µm").replace("µms", "µm"))
        labels, channels = [str(label or "") for label in record.get("Labels", [])], int(record.get("channels", 1) or 1)
        # Every plane has a label, the colours in the fastest turn. A name is what one colour has at every height and time.
        names = [set(labels[index::channels]) for index in range(channels)] if channels > 1 and len(labels) >= channels else []
        # What the Bio-Formats importer of Fiji writes there is a count and the name of the file: "c:1/2 - cells.nd2 (series 1)".
        known = [label if len(name) == 1 and not re.match(r"[czt]:\d+/\d+", label := next(iter(name))) else "" for name in names]
        # Its times are seconds unless it names another unit. "fps" is no time: it is how fast the film was last played.
        second = TIMES_S.get(IMAGEJ_TIMES.get(tunit := str(record.get("tunit") or "s").strip().lower(), tunit))
        return replace(
            picture, channels=tuple(Channel(name=_text(name)) for name in known) if len(set(known) - {""}) == len(known) else (),
            z_step_um=_positive(record.get("spacing"), unit) if unit else None,
            time_step_s=_positive(record.get("finterval"), second) if second else None)

    def _metaseries(self, picture: Picture) -> Picture:
        record = self._file.metaseries_metadata or {}
        plane = record.get("PlaneInfo", {}) or {}
        exposure = re.search(r"Exposure:\s*([\d.,]+)\s*(m?s)\b", str(plane.get("Description") or record.get("Description") or ""))
        # MetaMorph takes its images with cameras.
        channel = Channel(name=_text(plane.get("_IllumSetting_") or plane.get("image-name")), emission_nm=_wavelength(plane.get("wavelength")), scanned=False if exposure else None,
                          exposure_ms=_positive(exposure[1], 1.0 if exposure[2] == "ms" else 1000.0) if exposure else None)
        return replace(picture, channels=(channel,), magnification=_positive(plane.get("_MagSetting_")) or None,
                       numerical_aperture=_positive(plane.get("_MagNA_")) or None, acquired=_moment(plane.get("acquisition-time-local")),
                       place_um=_pair(_number(plane.get("stage-position-x")), _number(plane.get("stage-position-y"))), height_um=_number(plane.get("z-position")))

    def _metamorph(self, picture: Picture) -> Picture:
        """The record of the older files of MetaMorph: what it says about the first plane holds for all."""
        record = self._file.stk_metadata or {}
        said = [one for one in record.get("PlaneProperty") or [] if isinstance(one, Mapping)]
        plane = {one.get("name"): one.get("value") for one in reversed(said)}
        exposure = re.search(r"Exposure:\s*([\d.,]+)\s*(m?s)\b", str(self._file.pages.first.description or ""))
        stage = np.asarray(record.get("StagePosition", []), dtype=np.float64)
        channel = Channel(name=_text(plane.get("_IllumSetting_")) or _text(record.get("Name")), emission_nm=_wavelength(record.get("wavelength")), scanned=False if exposure else None,
                          exposure_ms=_positive(exposure[1], 1.0 if exposure[2] == "ms" else 1000.0) if exposure else None)
        return replace(picture, channels=(channel,), magnification=_positive(plane.get("_MagSetting_")), numerical_aperture=_positive(plane.get("_MagNA_")),
                       acquired=_moment(record.get("CreateTime")), place_um=(_below_zero(stage[0, 0]), _below_zero(stage[0, 1])) if stage.shape == (1, 2) else None)

    def _qpi(self, picture: Picture) -> Picture:
        """The slides of PerkinElmer and Akoya: each colour is a page, whose text names the fluorophore or the filter (``Name``), mostly what it
        shows as well (``Biomarker``), and the exposure in microseconds."""
        from defusedxml import ElementTree
        colours = list[Channel]()
        for page in self._file.series[0].pages:
            colour = Channel()
            with _tolerant():  # a damaged record costs the name of its own page
                text = str(page.description or "")
                root = ElementTree.fromstring(text if 0 < len(text) <= MAX_TEXT else "<none/>")
                shows, name, exposure = _text(root.findtext("Biomarker")), _text(root.findtext("Name")), _positive(root.findtext("ExposureTime"), 1e-3)
                colour = Channel(name=shows or name, dye=name if shows and name != shows else None, marker=bool(shows), exposure_ms=exposure, scanned=False if exposure else None)
            colours.append(colour)
        return replace(picture, channels=tuple(colours) if any(one.name for one in colours) else ())

    def _lsm(self) -> Picture:
        record = self._file.lsm_metadata or {}
        scan = record.get("ScanInformation", {}) or {}
        names, colours = (record.get("ChannelColors") or {}).get("ColorNames", []), dict[str, Channel]()
        for number, track in enumerate(scan.get("Tracks", []), 1):
            lit = {line: _positive(one.get("Power")) for one in track.get("IlluminationChannels", []) if (line := _positive(one.get("Wavelength")))}
            lines, powers = list(lit), {line: power for line, power in lit.items() if power is not None}
            for one in track.get("DetectionChannels", []) if track.get("Acquire", 1) else []:
                if one.get("Acquire", 1):
                    name = str(one.get("ChannelName") or one.get("Name"))
                    colour = Channel(dye=_text(one.get("DyeName")), excitation_nm=lines[0] if len(lines) == 1 else None, gain=_number(_first(one, "DetectorGainFirst", "DetectorGain")),
                                     digital_gain=_positive(_first(one, "AmplifierGainFirst", "AmplifierGain")), light_power=light_on(powers, _positive(one.get("SpiWavelengthStart"))),
                                     pinhole_um=_positive(one.get("PinholeDiameter")), scanned=True, before=(None, None))
                    # Two tracks may use one detector: then the names of the colours count the tracks, "Ch2-T1" and "Ch2-T2".
                    colours |= {name: colour, f"{name}-T{number}": colour}
        x, y, z = (_positive(record.get(f"VoxelSize{axis}"), METRES_TO_UM) for axis in "XYZ")
        magnification, aperture = _lens(scan.get("Objective"))
        stamps = record.get("TimeStamps")
        return Picture(name=_text(scan.get("Name")) or "", sizes={}, dtype=np.dtype("u1"),
                       channels=tuple(replace(colours.get(str(name), Channel(scanned=True)), name=_text(name)) for name in names),
                       pixel_size_um=_pair(x, y), z_step_um=z, time_step_s=_positive(record.get("TimeIntervall")), magnification=magnification, numerical_aperture=aperture,
                       moments_s=tuple(float(stamp) for stamp in stamps) if stamps is not None else ())

    def _pictures(self, series: Any, record: Picture) -> list[Picture]:
        axes, shape = str(series.axes), tuple(int(length) for length in series.shape)
        # Axes without a name, and a second one of the same name, are counted together as one.
        loose = [index for index, axis in enumerate(axes) if axis in "QI" or axes.index(axis) < index]
        sizes = {axis: length for index, (axis, length) in enumerate(zip(axes, shape, strict=True)) if index not in loose}
        turns = tuple(shape[index] for index in loose)
        if loose:
            sizes["Q"] = math.prod(turns)
        if str(series.kind) == "stk" and "T" in sizes and self._places():
            axes, sizes = axes.replace("T", "R"), {"R" if axis == "T" else axis: length for axis, length in sizes.items()}
        # How many of the last axes lie together in a page. A line that was scanned at several heights or times has no Y among them.
        start, inner = self._start(series), series.keyframe.ndim

        def read(at: dict[str, int]) -> np.ndarray:
            turned = dict(zip(loose, np.unravel_index(at.get("Q", 0), turns), strict=True)) if loose else {}
            place = [int(turned[index]) if index in turned else slice(None) if axis in "YXS" else at.get(axis, 0) for index, axis in enumerate(axes)]
            outer = [turn if isinstance(turn, int) else 0 for turn in place[:-inner]]
            number = int(np.ravel_multi_index(outer, shape[:-inner])) if outer else 0
            if start is not None:
                pixels = self._in_one_piece(series, start, number, shape[-inner:])
            elif (page := _page(series, number)) is None or page.is_virtual and not page.dataoffsets[0]:
                # A list of Micro-Manager also names the planes behind the end of the file.
                raise (CutOff if self.cut or page is not None else MissingPlane)("missing_plane")
            elif self._last[0] is page:  # its rows are asked for one by one
                pixels = self._last[1]
            else:
                self._last = (None, None)
                pixels = self._plane(page).read(first=self._begins)
                self._last = (None, None) if self._begins else (page, pixels)
            if self._begins:
                return pixels
            plane, names = pixels[tuple(place[-inner:])], axes[-inner:]
            if "Y" not in names:
                return plane[None]
            return np.moveaxis(plane, 0, -1) if plane.ndim == 3 and "S" in names and names.index("S") < names.index("Y") else plane

        def look() -> np.ndarray:
            """Pixels of the first plane, but not more than a few of a large one."""
            self._begins = page.nbytes > self.LARGE
            try:
                return read({})
            finally:
                self._begins = False

        kind, page = str(series.kind).lower(), series.keyframe
        beside = (self.BESIDE.get(str(series.name).lower()) if kind in self.SCANNERS
                  else "thumbnail" if self._file.is_lsm and series is not self._file.series[0] else None)
        if kind in self.SCANNERS and record.pixel_size_um is None and series.mpp:
            record = replace(record, pixel_size_um=_pair(_positive(series.mpp[0]), _positive(series.mpp[1])))
        name = "" if kind == "ome" or series.name in (None, "", "Generic", "uniform") else _text(series.name) or ""
        used = {str(self._file_of(one)) for one in series.pages if one is not None} if self.files else set()
        picture = replace(record, name=record.name or name, dtype=np.dtype(series.dtype), beside=beside, files=tuple(sorted(used)))
        sizes["S"], samples, colours, shown = _colours(page, sizes.get("S", 1), read, None if self._file.is_imagej else look)
        picture = replace(picture, inverted=shown is read and _shows_dark(page), dtype=np.dtype(np.uint8) if colours and page.photometric == TABLE else picture.dtype)
        written = (self._file.imagej_metadata or {}) if self._file.is_imagej else {}
        if picture.dtype == np.uint16 and [written.get(name) for name in ("cf", "c0", "c1")] == [0, -32768, 1]:
            shown, picture = partial(_signed, shown), replace(picture, dtype=np.dtype(np.int16))
        held = len(series.pages) if start is None else self._planes(series)
        if loose and (axis := next((free for free in ("CZT" if sizes["Q"] < 5 else "ZTC") if free not in sizes), None)):
            sizes[axis], shown = sizes.pop("Q"), partial(_along, shown, axis)
            picture = replace(picture, unnamed=axis, channels=picture.channels if axis != "C" else ())
        elif kind == "imagej" and sizes.get("Z", 1) > 1:
            # ImageJ calls the planes of any stack slices, also the times of a film. A stack of heights has a distance.
            picture = replace(picture, unnamed="" if "spacing" in written or written.get("hyperstack") else "Z")
        if kind == "mmstack" and self._set is not None and len(self._set.present) == sizes.get("R", 1):
            # Each position of the stack is an image of the OME record, which says more about it than the summary.
            single, found = {axis: length for axis, length in sizes.items() if axis != "R"}, list[Picture]()
            for turn, image in enumerate(self._set.present):
                said = {name: value for name, value in vars(self._set.records[image]).items() if value and name != "dtype"}
                found += _arranged(replace(picture, **{**said, "series": turn}), single, partial(_at_position, shown, turn), held, colours=colours, samples=samples)
            return found
        return _arranged(picture, sizes, shown, held, colours=colours, samples=samples)

    def _places(self) -> bool:
        """Whether the planes of a MetaMorph stack were taken at different places of the sample."""
        stage = np.asarray((self._file.stk_metadata or {}).get("StagePosition", []), dtype=np.float64)
        return stage.ndim == 2 and len(np.unique(np.round(stage), axis=0)) > max(1, len(stage) // 2)

    def _in_one_piece(self, series: Any, start: int, number: int, shape: tuple[int, ...]) -> np.ndarray:
        """The pixels of one plane of a stack that lies in one piece."""
        kind = np.dtype(series.dtype).newbyteorder(self._file.byteorder)
        length = math.prod(shape) * kind.itemsize
        if start + (number + 1) * length > self._end:
            raise (CutOff if self._end == self._size else MissingPlane)("missing_plane")
        return _values(self._stream, start + number * length, kind, shape, self._begins)

    def close(self) -> None:
        self._last = (None, None)
        with suppress(AttributeError):
            self._file.close()
        self._stream.close()


class _Companion(_Tiff):
    """An OME record in a file of its own, "plate.companion.ome", which names the files with the pixels."""

    def __init__(self, path: Path, folder: Path | None = None):
        from defusedxml import ElementTree
        folder = folder or path.parent
        known = _Set(ElementTree.fromstring(path.read_bytes()), path, folder)
        if not known.members:
            raise Alone(known.absent) if known.absent else NotThisFormat("pixels_in_the_text")
        first = min(known.members)
        super().__init__(Path(first), folder, known)
        self.files = tuple(sorted({first, *self.files} - {str(path.resolve())}))


def _below_zero(place: float) -> float:
    """A place of the stage in an older file of MetaMorph. The library reads its fractions without a sign: what lies below
    zero comes out as many metres."""
    return next((float(place - 2 ** 32 / unit) for unit in (1, 10, 100, 1000) if abs(place - 2 ** 32 / unit) < 1e6), float(place))


def _at_position(read: Read, turn: int, at: dict[str, int]) -> np.ndarray:
    return read({**at, "R": turn})


def _along(read: Read, axis: str, at: dict[str, int]) -> np.ndarray:
    """A plane of a file that does not say what its planes are: they are given along ``axis``."""
    return read({**at, "Q": at.get(axis, 0)})


def _as_times(read: Read, axis: str, at: dict[str, int]) -> np.ndarray:
    """The same for a reader that calls them times."""
    return read({**at, "T": at.get(axis, 0), axis: 0})


def _signed(read: Read, at: dict[str, int]) -> np.ndarray:
    """Numbers with a sign, which ImageJ keeps as numbers without one and says so by an offset of 32,768."""
    return (read(at).astype(np.uint16, copy=False) ^ 0x8000).view(np.int16)


def _page(series: Any, index: int) -> Any:
    """A page of a series, or None where the file does not have it, or ends before it."""
    try:
        return series.pages[index]
    except IndexError:
        return None


# --- What the values of a pixel are (rule 4) ---

LIGHT = (0.299, 0.587, 0.114)  # how bright red, green and blue look


def _colours(page: Any, count: int, read: Read, look: Callable[[], np.ndarray] | None) -> tuple[int, tuple[int, ...], bool, Read]:
    """How a plane is read so that it holds what was measured, or the red, green and blue that are seen: the number of values
    of a pixel, those of them that are used, whether the first three are red, green and blue, and the way to read them.
    ``look``: gives some pixels. None when the program that wrote the file measures the values, whatever table shows them."""
    kind, extra = int(page.photometric), [int(one) for one in page.extrasamples]
    own = count - len(extra)
    used = tuple(index for index in range(count) if index < own or extra[index - own] not in (1, 2))  # 1 and 2: how much of the pixel shows
    if kind == TABLE and count == 1 and page.colormap is not None and look is not None:
        table = np.asarray(page.colormap).T
        table = (table >> 8 if table.max() > 255 else table).astype(np.uint8)  # some write 256 times the colour, some 257 times
        if _are_names(look, table):
            return 3, (0, 1, 2), True, lambda at: table[read(at)]
        if _are_greys(look, table):
            return 1, (0,), False, lambda at: table[read(at), 0]
    if kind == INKS and own == 4:
        return 3, (0, 1, 2), True, lambda at: _printed(read(at))
    if own == 3 and (page.compression == JPEG2000_LUMINANCE or kind == LUMINANCE and page.compression not in JPEG):
        weights = tuple(_ratios(page, 529)) or LIGHT
        reference = tuple(_ratios(page, 532)) or (0, 255, 128, 255, 128, 255)
        return count, used, True, lambda at: _lit(read(at), weights, reference)
    return count, used, kind in (RGB, LUMINANCE) and own == 3, read


def _ratios(page: Any, code: int) -> list[float]:
    """The numbers of a tag that writes them as fractions."""
    value = page.tags.valueof(code) or ()
    return [above / below for above, below in itertools.batched(value, 2)] if len(value) % 2 == 0 and all(value[1::2]) else []


def _lit(pixels: np.ndarray, weights: Sequence[float], reference: Sequence[float]) -> np.ndarray:
    """The red, green and blue of pixels that are written as their luminance and two differences of colour. ``weights``: of the
    three in the luminance; ``reference``: the numbers for black and white, and for no and full colour."""
    seen = np.empty((*pixels.shape[:-1], 3), np.uint8)
    for rows in np.ndindex(pixels.shape[:-2]):  # row by row, because of the large ones
        light, blue, red = ((pixels[rows][:, index].astype(np.float64) - none) * span / ((full - none) or 1)
                            for index, (none, full, span) in enumerate(zip(reference[::2], reference[1::2], (255, 127, 127), strict=True)))
        red, blue = light + red * (2 - 2 * weights[0]), light + blue * (2 - 2 * weights[2])
        seen[rows] = np.clip(np.rint(np.stack([red, (light - weights[0] * red - weights[2] * blue) / weights[1], blue], axis=-1)), 0, 255)
    return seen


def _shows_dark(page: Any) -> bool:
    """Whether the file shows its large values as dark: by what it says of all its pixels, or by a table that runs so."""
    if int(page.photometric) != TABLE or page.colormap is None:
        return int(page.photometric) == WHITE_IS_ZERO
    light = np.asarray(page.colormap, dtype=np.float64).T @ LIGHT
    return bool((np.diff(light) <= 0).mean() >= 0.95 and light[-1] < light[0])


def _printed(inks: np.ndarray) -> np.ndarray:
    """The red, green and blue that cyan, magenta, yellow and black show on paper, as Pillow turns them."""
    full = np.iinfo(inks.dtype).max
    light = (full - inks[..., :4]).astype(np.uint64)
    return ((light[..., :3] * light[..., 3:] + full // 2) // full).astype(inks.dtype)


def _are_names(look: Callable[[], np.ndarray], table: np.ndarray) -> bool:
    """Whether the numbers of a picture are the names of the colours in its table, as in a photograph that was saved with 256
    colours of its own. Any other table only shows what was measured, however odd it is. The pixels prove it: most neighbours in
    a picture are alike, so they are nearer to each other by what is real. How near two of them are is counted by how many
    pixels of the picture lie between. In doubt the numbers stay what they are: with real measured pictures and any table the
    colours came to 0.9 of the numbers at least, and with 40 of 45 photographs to less than 0.8."""
    size, numbers = len(table), np.zeros(0)
    # Red, green and blue in six steps each are the colours that all browsers had, and show no measurement.
    if size <= 256 and not (table % 51).any() and len(np.unique(table, axis=0)) == 216:
        return True
    with _tolerant():
        numbers = np.squeeze(look()) if size <= 256 else numbers
    if numbers.ndim != 2 or numbers.max() >= size:
        return False
    if (table.min(axis=1) != table.max(axis=1)).any() and _is_made_for(int(numbers.max()), table):
        return True
    if _is_scale(table):
        return False
    step = max(1, numbers.size // 2_000_000)
    rows, columns, pairs = numbers[::step].astype(np.intp), numbers[:, ::step].astype(np.intp), np.zeros((size, size))
    for one, other in ((rows[:, :-1], rows[:, 1:]), (columns[:-1], columns[1:])):
        pairs += np.bincount((one * size + other).ravel(), minlength=size * size).reshape(size, size)
    pairs += pairs.T
    np.fill_diagonal(pairs, 0)
    often, colours, names = np.bincount(rows.ravel(), minlength=size) / rows.size, table.astype(np.int64), np.arange(size)

    def between(distance: np.ndarray) -> float:
        """The share of the pixels that are nearer to a pixel than its neighbour is, over all neighbours that differ."""
        found = 0.0
        for number in np.flatnonzero(pairs.any(axis=1)):
            _, place = np.unique(distance[number], return_inverse=True)
            share = np.bincount(place, often)
            found += float(pairs[number] @ (np.cumsum(share) - share / 2)[place])
        return found
    return between(np.abs(colours[:, None] - colours).sum(axis=-1)) < 0.8 * between(np.abs(names[:, None] - names))


def _is_made_for(largest: int, table: np.ndarray) -> bool:
    """Whether a table was made for one picture, by a program that keeps only the colours that occur in it. One that shows what was
    measured is as long as the numbers can be, and goes on behind the largest of them."""
    return len(table) < 256 or largest < 254 and not table[largest + 1:].any()


def _are_greys(look: Callable[[], np.ndarray], table: np.ndarray) -> bool:
    """Whether the numbers of a picture are the names of the greys in a table that was made for it (``_is_made_for``), or that has all
    of them in an order of its own. One of full length that runs down shows large values as dark."""
    greys, numbers = table[:, 0].astype(np.int64), np.zeros(0, np.int64)
    if (table.min(axis=1) != table.max(axis=1)).any() or not 1 < len(table) <= 256 or len(table) == 256 and (np.diff(greys) <= 0).all():
        return False
    with _tolerant():
        numbers = np.unique(look()).astype(np.int64)
    if not len(numbers) or numbers[-1] >= len(table) or len(np.unique(greys[numbers])) < len(numbers):
        return False
    return len(np.unique(greys)) == 256 or _is_made_for(int(numbers[-1]), table)


def _is_scale(table: np.ndarray) -> bool:
    """Whether a colour table goes from dark to bright or the other way round, or evenly from one colour to the next, as those for
    heat and the rainbow."""
    colours = np.asarray(table, dtype=np.float64)[:, :3]
    if len(colours) < 2:
        return False
    light = colours @ LIGHT
    steps = np.diff(light)
    if max((steps >= -1e-6).mean(), (steps <= 1e-6).mean()) >= 0.95 and light[-1] != light[0]:
        return True
    return len(colours) > 16 and bool(np.abs(colours[1:-1] - (colours[:-2] + colours[2:]) / 2).sum(axis=1).mean() < 8)


PNG, SCREEN = b"\x89PNG\r\n\x1a\n", (b"\xff\xd8\xff", b"GIF8", b"BM")
JPEG2000 = (b"\x00\x00\x00\x0cjP  \r\n\x87\n", b"\xff\x4f\xff\x51")  # with boxes around it, and without


class _Raster(ImageFile):
    """PNG, JPEG, JPEG 2000 and the other formats of pictures for a screen."""
    library = "pillow"
    _image: Any = None
    _mode: str | None = None  # the form in which every frame is read. None for the one that it has: the values

    def __init__(self, path: Path, folder: Path | None = None):
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None  # its size is no reason to refuse a picture; the process that reads has its own limits
        Image.init()
        with path.open("rb") as stream:
            head = stream.read(4096)
        source: Path | io.BytesIO = path
        if head.startswith((PNG, *JPEG2000, b"\xff\xd8\xff", b"GIF8", b"RIFF")):  # packed: without its end nobody says what is missing
            content = path.read_bytes()
            ended, self.cut = _with_end(content)
            source = path if ended is content else io.BytesIO(ended)
        # Every frame, where Pillow does not give the values: it keeps 8 bits of a colour, and spreads 12 over 16.
        self._known: np.ndarray | None = None
        if head.startswith(PNG) and head[24:26] in (b"\x10\x02", b"\x10\x04", b"\x10\x06"):
            import imagecodecs
            self.format, self._known = "PNG", np.asarray(imagecodecs.png_decode(ended))[None]
        elif head.startswith(JPEG2000) and b"colr\x01\0\0\0\0\0\x12" not in head:  # those of luminance Pillow turns into colours
            import imagecodecs
            self.format, self.library, self._known = "JPEG2000", "imagecodecs", np.asarray(imagecodecs.jpeg2k_decode(ended))[None]
        elif numbers := re.match(rb"P([2356])" + rb"(?:\s|#[^\n]*\n)+(\d+)" * 3 + rb"\s", head):
            self.format, self._known = "PPM", _portable(path.read_bytes(), numbers)[None]
        if self._known is None:
            try:
                self._look(source)
            except OSError as problem:
                self.close()
                raise CutOff("ends_before_its_first_plane") if "truncated" in str(problem) else problem from None
        frames = int(getattr(self._image, "n_frames", 1)) if self._known is None else len(self._known)
        first = self._read({"T": 0})
        sizes = {"T": frames, "Y": first.shape[0], "X": first.shape[1], **({"S": first.shape[2]} if first.ndim == 3 else {})}
        # The last of two or four values of a pixel is how much of it shows. JPEG 2000 says so when it is that, and not one more stain.
        many = sizes.get("S", 1)
        used = range(many - 1 if many in (2, 4) and (self.format != "JPEG2000" or b"cdef" in head) else many)
        if frames > 1:  # the last one tells whether a film breaks off
            with _tolerant():
                try:
                    self._read({"T": frames - 1})
                except CutOff:
                    self.cut = True
        self.pictures = _arranged(Picture(name="", sizes={}, dtype=first.dtype, channels=()), sizes, self._read, frames, colours=len(used) == 3, samples=used)

    def _look(self, source: Path | io.BytesIO) -> None:
        """Opens the picture, and reads its first frame."""
        from PIL import Image
        self._image = Image.open(source, formats=[one for one in Image.OPEN if one != "EPS"])  # for that it would start another program
        self.format, self._mode = str(self._image.format), None
        self._mode = self._shown(source, int(getattr(self._image, "n_frames", 1)))
        self._read({"T": 0})

    def _shown(self, source: Path | io.BytesIO, frames: int) -> str | None:
        """How the frames are read, see ``_mode``."""
        mode = self._image.mode
        if mode == "P":
            table = np.zeros((256, 3), dtype=np.uint8)
            given = np.asarray(self._image.getpalette("RGB") or [], dtype=np.uint8).reshape(-1, 3)
            table[:len(given)] = given
            if _are_names(lambda: np.asarray(self._image), given):
                return "RGB"
            if _are_greys(lambda: np.asarray(self._image), given) and all(self._is_grey(number) for number in range(frames)):
                return "L"
            if frames > 1:  # of a film it gives the frames behind the first one only as they look
                import imagecodecs
                self._known = imagecodecs.gif_decode(source.read_bytes() if isinstance(source, Path) else source.getvalue(), asrgb=False)
                for number, values in enumerate(self._known):
                    self._image.seek(number)
                    if not np.array_equal(table[values], np.asarray(self._image.convert("RGB"))):  # it only holds what has changed
                        self._known = None
                        return "RGB"
            return None
        if mode in ("I", "F") or mode.startswith("I;"):
            return None
        return "L" if mode in ("L", "LA", "1") else "RGB"

    def _is_grey(self, number: int) -> bool:
        self._image.seek(number)
        seen = np.asarray(self._image.convert("RGB"))
        return bool((seen[..., :1] == seen).all())

    def _read(self, at: dict[str, int]) -> np.ndarray:
        from PIL import ImageOps
        if self._known is not None:
            return self._known[at.get("T", 0)]
        try:
            if at.get("T", 0) != self._image.tell():
                self._image.seek(at.get("T", 0))
            frame = self._image.convert(self._mode) if self._mode and self._image.mode != self._mode else self._image
            return np.asarray(ImageOps.exif_transpose(frame) or frame)
        except OSError as problem:
            raise CutOff("ends_before_this_plane") if "truncated" in str(problem) else problem from None

    def close(self) -> None:
        if self._image is not None:
            self._image.close()


def _portable(content: bytes, head: re.Match[bytes]) -> np.ndarray:
    """The numbers of a PGM or PPM. Whoever shows them spreads them over all that fits into a value."""
    kind, (width, height, most) = int(head[1]), (int(head[index]) for index in (2, 3, 4))
    shape, value = (height, width, 3) if kind in (3, 6) else (height, width), np.dtype(np.uint8 if most < 256 else ">u2")
    needed = math.prod(shape)
    if kind > 3:
        numbers = np.frombuffer(content, value, min(needed, (len(content) - head.end()) // value.itemsize), head.end())
    else:
        numbers = np.array(re.sub(rb"#[^\n]*", b"", content[head.end():]).split()[:needed], dtype=np.uint32).astype(value)
    if len(numbers) < needed:
        raise CutOff("ends_before_its_first_plane")
    return numbers.reshape(shape).astype(value.newbyteorder("="))


def _with_end(content: bytes) -> tuple[bytes, bool]:
    """A packed picture as whoever unpacks it needs it, and whether some of it is lost: as it is, when it has come to its end; with
    an end, when only that is missing, and nothing that a pixel needs (``_proven``); of a film the frames that are whole. ``CutOff``
    when there is none. Zeros behind it are no pixels: a copy that stopped may leave them for what it did not bring."""
    body = content.rstrip(b"\0")
    if content.startswith(PNG):
        return _png_with_end(content), False
    if content.startswith(b"GIF8"):
        return (content, False) if body.endswith(b";") else _gif_with_end(body)
    if content.startswith(b"RIFF"):  # WebP says how long it is. A few zeros at its end may be its own
        needed = 8 + int.from_bytes(content[4:8], "little")
        if len(content) >= needed and needed - len(body) < 16:
            return content, False
        _proven(lambda follows: _pixels(body + follows * (1 + max(needed - len(body), 0) // len(follows))), body[-1:])
        return body.ljust(needed, b"\xaa"), False
    if body.endswith(b"\xff\xd9"):
        return content, False
    if content.startswith(JPEG2000):
        import imagecodecs
        _proven(lambda follows: imagecodecs.jpeg2k_decode(body + follows), body[-1:])
    elif not _all_begun(body):
        raise CutOff("ends_before_its_first_plane")
    else:
        _proven(lambda follows: _pixels(body + follows), body[-1:])
    return body + (b"\xd9" if body.endswith(b"\xff") else b"") + b"\xff\xd9" * 2048, False


def _pixels(content: bytes) -> np.ndarray:
    """The last frame of a picture, and how many it has."""
    from PIL import Image
    with Image.open(io.BytesIO(content), formats=["GIF", "WEBP", "JPEG", "MPO"]) as image:
        frames = int(getattr(image, "n_frames", 1))
        if frames > 1 and image.format != "MPO":
            image.seek(frames - 1)
        return np.append(np.asarray(image.convert("RGBA") if image.format in ("GIF", "WEBP") else image).ravel(), [frames % 256, frames // 256])


def _gif_with_end(body: bytes) -> tuple[bytes, bool]:
    """The same for a GIF. It is a list of parts, and the pixels of each frame lie in pieces that say how long they are."""
    try:
        _proven(lambda follows: _pixels(body + follows), body[-1:])
        return body + b"\0;", False
    except CutOff:
        at, ends = 13 + (6 << (body[10] & 7) if body[10] & 0x80 else 0), 0
        with suppress(IndexError):
            while (kind := body[at]) in (0x21, 0x2C):
                at += 2 if kind == 0x21 else 11 + (6 << (body[at + 9] & 7) if body[at + 9] & 0x80 else 0)
                while length := body[at]:
                    at += length + 1
                at += 1
                ends = at if kind == 0x2C else ends
        if not ends:
            raise
        return body[:ends] + b";", True


def _png_with_end(content: bytes) -> bytes:
    """A PNG as it is, when it is whole: then the sums of the parts with its pixels are right. When only its end is missing, but no
    row, with an end."""
    parts, rows, at, damaged, body = [content[:8]], list[bytes](), 8, False, content.rstrip(b"\0")
    while at + 8 <= len(body):
        length, kind = struct.unpack_from(">I4s", body, at)
        part, total = body[at + 8:at + 8 + length], body[at + 8 + length:at + 12 + length]
        if kind == b"IDAT":
            damaged = damaged or len(total) == 4 and zlib.crc32(kind + part) != int.from_bytes(total, "big")
            rows.append(part)
        elif kind == b"IEND" and not damaged:
            return content
        elif not rows:
            parts.append(_chunk(kind, part))
        at += 12 + length
    # How many bytes its rows have, each with one that says how it was packed. They may come in seven turns, ever finer ones.
    width, height, bits, kind, _, _, turns = struct.unpack_from(">IIBBBBB", body.ljust(29, b"\0"), 16)
    bits *= {2: 3, 4: 2, 6: 4}.get(kind, 1)
    spread = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)) if turns else ((0, 0, 1, 1),)
    needed = sum(-(-(height - top) // down) * (1 + -(-(-(-(width - left) // across) * bits) // 8)) for left, top, across, down in spread if width > left and height > top)
    stream = zlib.decompressobj()
    try:
        pixels = stream.decompress(b"".join(rows), needed)
    except zlib.error as problem:
        raise MissingPlane("cannot_be_unpacked") if damaged else CutOff("ends_before_its_first_plane") from problem
    if damaged and not stream.eof:
        raise MissingPlane("cannot_be_unpacked")
    if len(pixels) < needed or not rows:
        raise CutOff("ends_before_its_first_plane")
    return b"".join([*parts, _chunk(b"IDAT", zlib.compress(pixels, 1)), _chunk(b"IEND", b"")])


def _chunk(kind: bytes, part: bytes) -> bytes:
    return struct.pack(">I", len(part)) + kind + part + struct.pack(">I", zlib.crc32(kind + part))


class ReaderUnavailable(RuntimeError):
    """The general reader cannot be started here: the product was installed without its Fiji, or with another one."""


@dataclass
class Room:
    """What the general reader may use. Whoever reads a file again with more changes it before."""
    heap_mb: int = 2048
    seconds: float = 300.0  # for one answer


ROOM = Room()


class _GeneralReader:
    """One JVM with Bio-Formats (engines/fiji/CytellectImages.java) for this process. It answers one question at a time: who
    asks holds ``_TURN``."""

    def __init__(self) -> None:
        from .engine_diagnostics import pinned_java_environment
        executable = os.environ.get("CYTELLECT_FIJI_EXECUTABLE", "")
        location = Path(executable).resolve() if executable else Path()
        runtime = location if location.is_dir() else location.parent
        java = next(iter(sorted((runtime / "java").glob("**/bin/" + ("java.exe" if os.name == "nt" else "java")))), None) if executable else None
        assets = Path(os.environ.get("CYTELLECT_ENGINE_ASSETS") or Path(__file__).resolve().parents[4] / "engines" / "fiji")
        if java is None or not (assets / "images.lock.json").is_file():
            raise ReaderUnavailable("fiji_not_configured")
        jars = [runtime / name for name in json.loads((assets / "images.lock.json").read_text(encoding="utf-8"))["jars"]]
        compiled = runtime / "cytellect-classes" / "CytellectImages.class"
        program = "CytellectImages" if compiled.is_file() else str(assets / "CytellectImages.java")
        self._folder = tempfile.TemporaryDirectory(prefix="images-", ignore_cleanup_errors=True)
        self.scratch = Path(self._folder.name)
        self._process = subprocess.Popen(
            [str(java), "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC", f"-Xmx{ROOM.heap_mb}m", "-Djava.awt.headless=true", f"-Djava.io.tmpdir={self.scratch}",
             f"-Duser.home={self.scratch}", "-Djava.security.manager=allow", *(["-Dcytellect.packaged=true"] if (runtime.parent / "store-package.json").is_file() else []),
             "-cp", os.pathsep.join(map(str, [compiled.parent, *jars])), program],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", cwd=self.scratch,
            # Without this Java opens no file with a Japanese name on a Linux that was set to no language, as in a container.
            env={**pinned_java_environment(dict(os.environ)), **({"LC_ALL": "C.UTF-8"} if sys.platform == "linux" else {})})
        self._started = False
        self.held: list[int] = []  # the files that it has open, by their numbers; the one that was asked for last stands last
        self._answers: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        for line in self._process.stdout or ():
            self._answers.put(line)
        self._answers.put("")

    @property
    def running(self) -> bool:
        return self._process.poll() is None

    def ask(self, **request: Any) -> dict[str, Any]:
        """Its answer: ``MissingPlane`` or ``CutOff`` for a plane that it has proven not to be there. Without an answer the next
        question gets a new reader, and ``ReaderEnded`` says so."""
        line = ""
        try:
            assert self._process.stdin is not None
            self._process.stdin.write(json.dumps(request) + "\n")
            self._process.stdin.flush()
            self._started = self._started or bool(self._answers.get(timeout=ROOM.seconds))
            line = self._answers.get(timeout=ROOM.seconds) if self._started else ""
        except queue.Empty:
            self.close()
            raise OutOfRoom("time") from None
        except OSError:
            pass
        if not line:
            with suppress(subprocess.TimeoutExpired):
                self._process.wait(5)
            killed = self._process.poll() == -9  # by the system, which does so when the memory of the computer ends
            self.close()
            if not self._started and not killed:  # that is no fault of the file
                raise ReaderUnavailable("general_reader_does_not_start")
            raise ReaderEnded(killed)
        answer = json.loads(line)
        if "error" in answer:
            if "OutOfMemoryError" in answer["error"]:
                self.close()  # what is left of its memory is of no use
                raise OutOfRoom("memory")
            raise ValueError(str(answer["error"])[:300])
        if answer.get("missing"):
            raise CutOff("ends_before_this_plane") if answer["ended"] else MissingPlane("missing_plane")
        return answer

    def close(self) -> None:
        self._process.kill()
        self._process.wait()
        self._folder.cleanup()


class ReaderEnded(ValueError):
    """The general reader ended in the middle of a question, by itself or because somebody stopped it (``killed``)."""

    def __init__(self, killed: bool):
        super().__init__("general_reader_ended")
        self.killed = killed


_TURN = threading.RLock()  # whose question the general reader answers
_NUMBERS = itertools.count(1)  # of the files that it opens
_general: _GeneralReader | None = None


def general_reader() -> _GeneralReader:
    """The general reader of this process, started when the first file needs it."""
    global _general
    with _TURN:
        if _general is not None and not _general.running:
            close_general_reader()  # and what it had unpacked
        if _general is None:
            _general = _GeneralReader()
        return _general


def close_general_reader() -> None:
    global _general
    reader, _general = _general, None
    if reader is not None:
        reader.close()


class _General(ImageFile):
    """Every other format, and any file that the readers above cannot read: Bio-Formats, which the product ships with Fiji."""
    TYPES = {"int8": "i1", "uint8": "u1", "int16": "i2", "uint16": "u2", "int32": "i4", "uint32": "u4", "float": "f4", "double": "f8"}
    # What it calls an axis that a file folds into C, Z or T.
    FOLDED = {"lambda": "E", "lifetime": "H", "angle": "A", "phase": "P", "rotation": "V", "illumination": "I", "tile": "R"}
    HELD = 4  # files that the reader keeps open for this process

    def __init__(self, path: Path, folder: Path | None = None):
        self._path, self._folder, self._number = path, folder or path.parent, next(_NUMBERS)
        nikon, short = _nikon_parts(path), _ends_short(path)
        with path.open("rb") as stream:
            # Of a file that ends early the reader takes the planes that are left for others than they are, unless each part
            # says by itself which plane it is of, or the head how many there were to be.
            head = stream.read(98)
            if short and not head.startswith((b"OLYMPUSRAWFORMAT", b"ZISRAWFILE", COMPOUND, *TIFFS)) and head[96:] not in DELTAVISION:
                raise CutOff("ends_before_the_place_that_it_names")
        self._how: dict[str, Any] = {"looped": not nikon or b"ImageMetadataLV!" in nikon}
        for magic, (ending, kind) in BY_NAME.items():  # the name of the file may have lost its ending, or got another one
            if head.startswith(magic) and path.suffix.lower() not in ending:
                self._how["kind"] = kind
        if short:
            self._how["cut"] = True
        if head[:4] in TIFFS:  # it fills a strip or tile that is not there with zeros, and says nothing
            self._how["doubted"] = True
        with _TURN:
            opened = self._said = self._open()
            text = (general_reader().scratch / "record.xml").read_text(encoding="utf-8")
        # When the list of its contents is lost, nobody knows whether these are all.
        self.format, self.pictures, self.cut = opened["format"], [], opened["cut"] or short
        self.files = tuple(name for name in opened["files"] if Path(name) != path)
        self.absent = tuple(_as_named(name, path) for name in opened["refused"])
        records: list[Picture] = []
        with _tolerant():
            from defusedxml import ElementTree
            records = _ome_records(ElementTree.fromstring(text))
        self._taken: list[dict[str, Any]] = []
        with _tolerant():
            self._taken = _nikon_taken(path) if nikon else []
        if self.format == "Leica Image File Format":  # it gives the stains of a scan in steps to other colours than the file does
            records = [replace(one, channels=(Channel(),) * len(one.channels)) for one in records]
        for series, one in enumerate(opened["pictures"]):
            known = records[series] if len(records) == len(opened["pictures"]) else Picture(name="", sizes={}, dtype=np.dtype("u1"), channels=())
            self.pictures += self._pictures(series, one, known, nikon)

    @property
    def version(self) -> str:
        return f"Bio-Formats {self._said['version']}"

    def _pictures(self, series: int, one: Mapping[str, Any], known: Picture, nikon: Mapping[bytes, int]) -> list[Picture]:
        kind = np.dtype(self.TYPES[one["type"]]).newbyteorder("<" if one["little"] else ">")
        sizes, folded = {axis: int(one[axis]) for axis in "ZTYX"} | {"C": int(one["C"])}, {}
        for parent, axis in one["further"].items():
            name = self.FOLDED.get(axis["type"], "L")
            sizes[parent] //= axis["length"]
            sizes[name], folded[parent] = axis["length"], (name, axis["length"])
        order = list(range(int(one["samples"])))  # in which the values of a pixel stand in the file
        behind = _nikon_settings(self._path, "uiCompCount", b"ImageMetadataSeqLV|0")[1:] if nikon else []  # how many values each colour has
        if len(order) == 1 and behind and behind == [3] * (sizes["C"] // 3 or 1):
            order = [2, 1, 0]  # a colour camera, which writes blue first
        sizes["C"], sizes["S"] = sizes["C"] // len(order), len(order)
        channels = known.channels[:sizes["C"]] if len(order) == 1 or sizes["C"] > 1 else ()
        read, unnamed = self._reader(series, (sizes["Y"], sizes["X"]), kind, order, folded), ""
        components = _nikon_settings(self._path, "uiComp") if nikon else []  # how many values a pixel has
        frames = _nikon_places(self._path) if components else []
        nameless = len(frames) > 1 and not self._how["looped"]  # no part of the file says what they are, and the general reader guesses
        if components and (nameless or components != [sizes["C"] * len(order)]):
            # Behind four filters a colour camera gives twelve values for a pixel, and the general reader takes them for four: stripes.
            place: Callable[[Mapping[str, int]], int] = partial(self._frame, series)
            sizes["S"] = 3 if set(behind) == {3} and not components[0] % 3 else 1
            if nameless or components != [sizes["S"] * sizes["C"]]:  # then all frames come as the file counts them
                if series:
                    return []
                sizes = {"C": components[0] // sizes["S"], "Z": len(frames), "T": 1, "Y": sizes["Y"], "X": sizes["X"], "S": sizes["S"]}
                place, unnamed = partial(_nikon_place, frames), "Z" if len(frames) > 1 else ""
                channels = known.channels if len(known.channels) == sizes["C"] > 1 else ()
            read = _nikon_frames(self._path, kind, sizes["S"], place)
        if len(self._taken) == len(channels):
            channels = tuple(replace(channel, **own, before=(channel.exposure_ms, channel.gain)) for channel, own in zip(channels, self._taken, strict=True))
        # An Olympus file holds the picture on which a line was drawn beside the scan of that line.
        beside = "thumbnail" if one["thumbnail"] and series else "reference" if series and self.format == "Olympus FV1000" else None
        if beside is None and len(self._said["pictures"]) > 1:
            beside = next((what for what in ("label", "macro", "overview") if re.search(rf"\b{what}\b", known.name, re.I)), None)
        picture = replace(
            known, dtype=kind.newbyteorder("="), channels=channels, bits=one["bits"], series=series, beside="macro" if beside == "overview" else beside, unnamed=unnamed,
            files=tuple(self._said["files"][index] for index in one.get("files", ())))
        if self.format == "Tagged Image File Format" and sizes["T"] > 1 == sizes["C"] * sizes["Z"] and b"\nframes=" not in _record_in(self._path):
            # It calls the pages of any TIFF times, when nothing in the file says what they are.
            axis = "C" if sizes["T"] < 5 and sizes["S"] == 1 else "Z"
            picture, sizes, read = replace(picture, unnamed=axis, channels=()), {**sizes, "T": 1, axis: sizes["T"]}, partial(_as_times, read, axis)
        planes = math.prod(length for name, length in sizes.items() if name not in "YXS")
        return _arranged(picture, sizes, read, planes, colours=sizes["S"] == 3, lifetimes="H" if sizes.get("H", 1) > 1 else "")

    def _frame(self, series: int, at: Mapping[str, int]) -> int:
        """Where a frame of a Nikon file begins."""
        with _TURN:
            return int(self._ask(place=True, series=series, z=at.get("Z", 0), t=at.get("T", 0))["place"])

    def _reader(self, series: int, shape: tuple[int, int], kind: np.dtype, order: Sequence[int], folded: Mapping[str, tuple[str, int]]) -> Read:
        def read(at: dict[str, int]) -> np.ndarray:
            place = {axis: at.get(axis, 0) for axis in "CZT"}
            for parent, (name, length) in folded.items():
                place[parent] = place[parent] * length + at.get(name, 0)
            planes = [self._plane(series, {**place, "C": place["C"] * len(order) + sample}, shape, kind) for sample in order]
            return planes[0] if len(order) == 1 else np.stack(planes, axis=-1)
        return read

    def _open(self) -> dict[str, Any]:
        """What the reader says about the file. The one that nobody asked for the longest time makes room for it."""
        def opened() -> dict[str, Any]:
            reader = general_reader()
            while len(reader.held) >= self.HELD:
                reader.ask(file=reader.held.pop(0), close=True)
            said = reader.ask(file=self._number, open=str(self._path), folder=str(self._folder), **self._how)
            reader.held.append(self._number)
            return said
        return self._twice(opened)

    def _ask(self, **request: Any) -> dict[str, Any]:
        """An answer about this file. It is opened again when it had to make room, or when the reader has ended in between."""
        def asked() -> dict[str, Any]:
            if self._number not in general_reader().held and self._open()["pictures"] != self._said["pictures"]:
                raise ValueError("the_file_has_changed")
            held = general_reader().held
            held.append(held.pop(held.index(self._number)))
            return general_reader().ask(file=self._number, **request)
        return self._twice(asked)

    @staticmethod
    def _twice(ask: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        """The answer of a new reader, when one ends in the middle of a question. When that ends, too, it is this file."""
        with suppress(ReaderEnded):
            return ask()
        try:
            return ask()
        except ReaderEnded as problem:
            raise OutOfRoom("memory") if problem.killed else problem from None

    def _plane(self, series: int, place: Mapping[str, int], shape: tuple[int, int], kind: np.dtype) -> np.ndarray:
        asked = {"series": series, "c": place["C"], "z": place["Z"], "t": place["T"]}
        with _TURN:
            if self._begins:
                self._ask(**asked)
                return np.zeros((0, 0), kind.newbyteorder("="))
            self._ask(plane=True, **asked)
            target = general_reader().scratch / "plane.raw"
            try:
                return np.fromfile(target, dtype=kind).reshape(shape)
            finally:
                target.unlink(missing_ok=True)

    def close(self) -> None:
        """The reader stays for other files. This one it lets go: on Windows nobody could replace or delete it."""
        with _TURN:
            if _general is not None and _general.running and self._number in _general.held:
                _general.held.remove(self._number)
                with suppress(ValueError, MemoryError):
                    _general.ask(file=self._number, close=True)


NIKON, COMPOUND, HDF5 = b"\xda\xce\xbe\x0a", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"\x89HDF\r\n\x1a\n"
# Formats that Bio-Formats knows by the name of a file alone: the endings, and its reader. Files of others begin like these of Imaris.
BY_NAME = {NIKON: ((".nd2",), "ND2Reader"), HDF5: ((".ims", ".h5", ".ch5"), "ImarisHDFReader")}
DELTAVISION = (b"\xa0\xc0", b"\xc0\xa0")  # behind the first 96 bytes


def _ends_short(path: Path) -> bool:
    """Whether a file ends before the place where it says that it does, as after a copy that stopped. Each of these formats
    has the list of its contents there, or says how long it is. That is a reason to look, and no proof that anything is missing."""
    size = path.stat().st_size
    with _tolerant(), path.open("rb") as stream:
        head = stream.read(512)
        number = lambda at, length=8: int.from_bytes(head[at:at + length], "little")  # noqa: E731
        if head.startswith(NIKON):
            return not _nikon_parts(path)
        if head.startswith(b"ZISRAWFILE"):  # its lists of images and of attachments, and its settings
            return max(number(84), number(92), number(104)) >= size
        if head.startswith(b"OLYMPUSRAWFORMAT"):
            return number(32) > size
        if head[:4] == b"\x70\0\0\0" and head[8:9] == b"\x2a":  # the list of what is in a LIF, and each block that it names
            if 8 + number(4, 4) > size:
                return True
            from liffile import LifFile
            with LifFile(path) as lif:
                said, blocks = [node.get("MemoryBlockID") for node in lif.xml_element.iter("Memory") if int(node.get("Size") or 0)], lif.memory_blocks
                return any(name not in blocks or blocks[name].offset + blocks[name].size > size for name in said)
        if head.startswith(HDF5):
            wide = head[13 if head[8] < 2 else 9]
            return number({0: 24, 1: 28}.get(head[8], 12) + 2 * wide, wide) > size
        if head.startswith(COMPOUND) and head[30] in (9, 12):
            return _last_sector(stream, head) >= size
        if head[96:98] in DELTAVISION:  # its head, what was set for each plane, and then the planes
            order = "<" if head[96] == 0xa0 else ">"
            width, height, planes, kind = np.frombuffer(head, f"{order}i4", 4)
            return 1024 + int(np.frombuffer(head, f"{order}i4", 1, 92)[0]) + math.prod(map(int, (width, height, planes))) * {0: 1, 2: 4, 3: 4, 4: 8}.get(int(kind), 2) > size
        if head[:4] in TIFFS:
            return _Pages(path).broken
    return False


def _following(stream: Any, head: bytes) -> tuple[np.ndarray, np.ndarray]:
    """Which sector of an OLE file follows each of them, and the same for the small ones. ``Endless`` when some of them follow each
    other in a ring: whoever reads those would not come to an end."""
    free, sector = 0xFFFFFFFA, 1 << head[30]

    def row(number: int) -> np.ndarray:
        """What a sector of a table says. One that is not there names no other, and none is followed by the first one: a zero was
        left where nobody has written."""
        stream.seek((number + 1) * sector)
        part, entries = stream.read(sector), np.full(sector // 4, 0xFFFFFFFE, "<u4")
        entries[:len(part) // 4] = np.frombuffer(part, "<u4", len(part) // 4)
        return np.where(entries == 0, 0xFFFFFFFF, entries)
    named, following, seen = [np.frombuffer(head, "<u4", 109, 76)], int.from_bytes(head[68:72], "little"), set[int]()
    while following < free:  # a long file has more tables than its head can name
        if following in seen:
            raise Endless("sectors_lead_back")
        seen.add(following)
        entries = row(following)
        named, following = [*named, entries[:-1]], int(entries[-1])
    tables = np.concatenate(named)
    tables = tables[tables < free][:stream.seek(0, os.SEEK_END) // sector + 1]  # each of them is a sector itself
    follows = _ending(np.concatenate([row(int(table)) for table in tables] or [np.zeros(0, "<u4")]))
    # The same for the small sectors, which have a table of their own.
    table, small = int.from_bytes(head[60:64], "little"), list[np.ndarray]()
    while table < min(free, len(follows)):
        small.append(row(table))
        table = int(follows[table])
    return follows, _ending(np.concatenate(small or [np.zeros(0, "<u4")]))


def _last_sector(stream: Any, head: bytes) -> int:
    """Where the last sector of an OLE file begins that is in use."""
    following, _ = _following(stream, head)
    used = np.flatnonzero(following != 0xFFFFFFFF)
    return (int(used[-1]) + 1 << head[30]) if len(used) else 0


def _ending(following: np.ndarray) -> np.ndarray:
    """What follows each sector, when all of them come to an end."""
    ends = np.append(np.minimum(following.astype(np.int64), len(following)), len(following))
    for _ in range(len(following).bit_length()):  # twice as far each time
        ends = ends[ends]
    if (ends != len(following)).any():
        raise Endless("sectors_lead_back")
    return following


def _as_named(name: str, path: Path) -> str:
    """A file by the name that ``path`` gives it, when it was looked for beside it."""
    with suppress(ValueError):
        return Path(name).relative_to(path.parent).as_posix()
    return name


def _nikon_parts(path: Path) -> dict[bytes, int]:
    """Where the parts of a Nikon file lie, by the list at its end. Empty for any other file, and for one that was cut off."""
    with path.open("rb") as stream:
        if stream.read(4) != NIKON:
            return {}
        stream.seek(max(0, path.stat().st_size - (1 << 20)))
        end = stream.read()
        end = end[max(0, end.rfind(b"ND2 CHUNK MAP SIGNATURE")):]
        if not end.startswith(b"ND2 CHUNK MAP SIGNATURE") or end[40:].strip(b"\0"):  # some copies have zeros behind it
            return {}
        stream.seek(min(int.from_bytes(end[32:40], "little"), path.stat().st_size))
        listed = _nikon_part(stream)
    return {name: int.from_bytes(place, "little") for name, place in re.findall(rb"([^!]{3,60}!)(.{8}).{8}", listed, re.S) if not name.startswith(b"ND2 CHUNK")}


def _nikon_part(stream: Any) -> bytes:
    head = stream.read(16)
    stream.seek(int.from_bytes(head[4:8], "little"), 1)
    return stream.read(min(int.from_bytes(head[8:], "little"), os.fstat(stream.fileno()).st_size))  # a damaged file may name any length


def _nikon_settings(path: Path, name: str, part: bytes = b"ImageAttributes") -> list[int]:
    """The numbers that a part of a Nikon file has under this name. "uiComp": how many values a pixel has; "uiCompCount": the
    same, and then for each colour."""
    place = next((place for one, place in _nikon_parts(path).items() if one.startswith(part)), None)
    if place is None:
        return []
    with path.open("rb") as stream:
        stream.seek(place)
        found = re.findall(re.escape(f"{name}\0".encode("utf-16-le")) + rb"(.{4})", _nikon_part(stream), re.S)
    return [int.from_bytes(one, "little") for one in found]


def _nikon_taken(path: Path) -> list[dict[str, Any]]:
    """How each colour of a Nikon file was taken, by the text about it that the microscope wrote. What the general reader takes
    from other places is not that: the time of the whole image for the exposure, and 1 or -1 for the voltage of a detector.
    The names in braces and those of a camera are the same in every language of the program; "Plane #1:" and "Modality:" are not.
    A scanning microscope lists all its detectors under each colour. They belong to the colours in their order, when there are
    as many."""
    place = next((place for name, place in _nikon_parts(path).items() if name.startswith(b"ImageTextInfo")), None)
    if place is None:
        return []
    with path.open("rb") as stream:
        stream.seek(place)
        text = _nikon_part(stream).decode("utf-16-le", "ignore").partition("TextInfoItem_5\0")[2].partition("\0")[0]
    head, *planes = re.split(r"^\S[^\n]*#\d+:[ \t]*\r?$", text, flags=re.M)
    planes, camera = planes or [head], re.search(r"^Camera Name: *([^\r\n]+)", text, re.M)
    return [{"detector": _text(camera[1]) if camera else None, **_nikon_plane(plane, number, len(planes), head)} for number, plane in enumerate(planes)]


def _nikon_plane(text: str, number: int, count: int, head: str = "") -> dict[str, Any]:
    """How one of the colours was taken, by the lines about it (``head``: those before all colours): "Exposure: 800 ms", or "CH1<tab>{Laser Wavelength}: 404.1<tab>
    {Laser Power}: 100.0" and below it "<tab>{PMT HV}: 103"."""
    def said(name: str) -> str:
        found = re.search(rf"(?:^|: +|\{{)[ \t]*{re.escape(name)}\}}?: *([^\t\r\n]*)", text, re.M)
        return found[1] if found else ""

    parts, label = dict[str, dict[str, str]](), ""
    for line in text.splitlines():
        before, tab, rest = line.partition("\t")
        if tab:
            label = before.strip() or label
            parts.setdefault(label, {}).update(re.findall(r"\{([^}]+)\}: *([^\t]*)", rest))
    detectors = [part for part in parts.values() if part.keys() & {"PMT HV", "Gain"}]
    kind = re.search(r"Modality:((?:[^\n]*,\s*\n)*[^\n]*)", text)
    scanned = True if detectors else scanned_by(kind[1]) if kind else None
    if scanned:
        own = detectors[number] if len(detectors) == count else {}
        return {"scanned": True, "gain": _number(own.get("PMT HV") or own.get("Gain")), "light_power": _positive(own.get("Laser Power")),
                "pinhole_um": _positive(said("Pinhole Size(um)")), "exposure_ms": None}
    exposure = re.match(r"([\d.,]+) *(\w+)", said("Exposure"))
    lamps = {float(line): float(power) for line, power in re.findall(r"ExW:(\d+); Power: *(\d+(?:\.\d+)?); On", text)}
    # Only a camera has a binning, but the settings of one can stand beside those of a laser and a pinhole. "Camera Name" can be a scanner.
    if scanned is None and said("Binning") and not re.search(r"\{(?:Laser|Pinhole)|Pinhole Size", head + text):
        scanned = False
    return {"scanned": scanned, "gain": _number((said("Multiplier") or said("Gain")).rstrip("x ")), "light_power": light_on(lamps), "binning": _binned(said("Binning")),
            **({"exposure_ms": _positive(exposure[1], TIMES_S[exposure[2]] * 1000)} if exposure and exposure[2] in TIMES_S else {})}


def _nikon_places(path: Path) -> list[int]:
    """Where the pixels of each frame begin, behind its moment, in the order in which the file counts them."""
    parts = {int(found[1]): place for name, place in _nikon_parts(path).items() if (found := re.fullmatch(rb"ImageDataSeq\|(\d+)!", name))}
    with path.open("rb") as stream:
        for number, place in parts.items():
            stream.seek(place)
            parts[number] = place + 16 + int.from_bytes(stream.read(8)[4:], "little") + 8
    return [parts[number] for number in sorted(parts)]


def _nikon_place(frames: Sequence[int], at: Mapping[str, int]) -> int:
    return frames[at.get("Z", 0)]


def _nikon_frames(path: Path, kind: np.dtype, together: int, place: Callable[[Mapping[str, int]], int]) -> Read:
    """The planes of frames in which all colours of a pixel lie together: behind each filter one value, or blue, green and red of
    a colour camera (``together`` 3). ``place``: tells where a frame begins."""
    width, height, row, values = (next(iter(_nikon_settings(path, name)), 0) for name in ("uiWidth", "uiHeight", "uiWidthBytes", "uiComp"))
    packed = _nikon_settings(path, "eCompression")  # 0: by zlib, 1: in a way that changes the values, 2: not at all
    if packed not in ([0], [2]) or _nikon_settings(path, "uiBpcInMemory") != [8 * kind.itemsize] or not 0 < width * values * kind.itemsize <= row:
        raise ValueError("colours_do_not_fit_the_file")

    def read(at: dict[str, int]) -> np.ndarray:
        with path.open("rb") as stream:
            if packed == [0]:
                stream.seek(place(at))
                content = zlib.decompressobj().decompress(stream.read(height * row + (1 << 16)), height * row)
                if len(content) < height * row:
                    raise CutOff("ends_before_this_plane")
                pixels = np.frombuffer(content, np.uint8).reshape(height, row)
            else:
                pixels = _values(stream, place(at), np.dtype(np.uint8), (height, row))
        pixels, first = pixels[:, :width * values * kind.itemsize], together * at.get("C", 0)
        colours = np.ascontiguousarray(pixels).view(kind).reshape(height, width, values)[..., first:first + together]
        return colours[..., ::-1] if together > 1 else colours[..., 0]
    return read


def _around(path: Path) -> Path:
    """The folder in which a file lies with all that belongs to it: for a part of a set the one of its main file."""
    for folder in path.parents:
        for name in (folder.name.removesuffix(".files"), f"{folder.name[1:-1]}.vsi", f"{folder.name}.mrxs"):
            if name and folder_of(owner := folder.parent / name) == folder and owner.is_file():
                return folder.parent
    return path.parent


def _readers(path: Path) -> list[Callable[[Path, Path], ImageFile]]:
    """The readers to try, by what the file begins with. The general one is always among them, unless it would not come back."""
    with path.open("rb") as stream:
        head = stream.read(4096)
    general: list[Any] = [_General]
    if head[:4] in TIFFS:
        with suppress(ValueError):  # what is wrong with it its reader says
            general = [] if _Pages(path).back else general
    if folder_of(path) is not None:
        return [_Oib, *general] if path.suffix.lower() == ".oif" else general
    if head[:4] in TIFFS:
        return [_Tiff, *general]
    if head.startswith(b"ZISRAWFILE"):
        return [_Czi, *general]
    if head[:4] == b"\x70\x00\x00\x00" and head[8:9] == b"\x2a":
        return [_Lif, *general]
    if head.startswith(COMPOUND):
        with _tolerant(), path.open("rb") as stream:
            _following(stream, stream.read(512))
            return [_Oib, *general]
        return [_Oib]
    if head.startswith(b"OLYMPUSRAWFORMAT"):
        return [_Oir, *general]
    if b"<OME" in head or b":OME" in head:
        return [_Companion, *general]
    if head.startswith(PNG):  # the general one does not come back from one with damaged pixels
        return [_Raster]
    if head.startswith((*SCREEN, *JPEG2000)) or head[:4] == b"RIFF" and head[8:12] == b"WEBP" or re.match(rb"P[1-6]\s|\x0a[\x00\x02-\x05]\x01[\x01\x02\x04\x08]", head):
        return [_Raster, *general]
    return [*general, _Raster]


def _opened(reader: Callable[..., ImageFile], path: Path, folder: Path) -> ImageFile:
    """The file, opened by a reader. When it cannot, it holds the file no longer: on Windows nobody could replace it."""
    if not isinstance(reader, type):
        return reader(path, folder)
    file: Any = object.__new__(reader)
    try:
        file.__init__(path, folder)
    except BaseException:
        with suppress(Exception):
            file.close()
        raise
    return file


def _needs_a_plane(file: ImageFile) -> None:
    """A file may open and still hold nothing: one plane has to come out. Of a set that is there in part it may be any.
    ``CutOff`` when the file ends before every one of them."""
    ended, tried, damaged = True, 0, 0
    problem: Exception = ValueError("no_pictures")
    for picture in [one for one in file.pictures if not one.beside][:8] or file.pictures[:1]:
        sizes = [picture.sizes[axis] for axis in "TZC"]
        few = [dict.fromkeys((0, size // 2, *range(1, min(size, 4)), size - 1)) for size in sizes]
        for t, z, c in itertools.chain(itertools.product(*few), itertools.product(*map(range, sizes))):
            tried += 1
            try:
                file.opens(picture, c=c, z=z, t=t)
                return
            except MemoryError:
                raise
            except Exception as one:
                problem, ended = one, ended and isinstance(one, CutOff)
                damaged += not isinstance(one, MissingPlane) or str(one) == "cannot_be_unpacked"
            if tried > 20_000 or damaged > 100:  # when so many planes, from all over the file, cannot be unpacked, the others cannot either
                break
    raise CutOff("ends_before_its_first_plane") if ended and tried else ValueError(f"no plane could be read: {type(problem).__name__}: {problem}")


def _better_named(path: Path, folder: Path, file: ImageFile) -> ImageFile:
    """The file as the general reader sees it, when only that one can say what differs between its planes. When it has not
    enough room for that, the planes are there all the same, and still nobody knows what they are."""
    first = file.pictures[0]
    if not first.unnamed or file.cut or isinstance(file, _General):
        return file
    with _tolerant(), suppress(OutOfRoom):
        other = _opened(_General, path, folder)
        named = other.pictures[0]
        # What it does not know either, it calls times. Red, green and blue are no axis that somebody recorded.
        known = [axis for axis in "CZT" if named.sizes[axis] > (named.samples if axis == "C" else 1)]
        try:
            if len(other.pictures) != len(file.pictures) or named.planes != first.planes or len(known) < 2:
                raise ValueError("it_does_not_know_either")
            _needs_a_plane(other)
        except BaseException:
            other.close()
            raise
        other.absent = tuple(sorted({*file.absent, *other.absent}))
        file.close()
        return other
    return file


@contextmanager
def open_images(path: Path, within: Path | None = None) -> Iterator[ImageFile]:
    """The open file, by the first reader that takes a picture out of it. ``NoPicture`` when none does.

    A file may name others by any path. They are only opened below the folder ``within``, or, without it, below the one in
    which the file lies; a file whose names lead elsewhere gives what it holds itself, and those names as ``absent``."""
    path, tried = Path(path).absolute(), dict[str, str]()  # the general reader works in a folder of its own
    within = Path(within).absolute() if within is not None else _around(path)
    folder = folder_of(path)
    if folder is not None and not (folder.is_dir() and any(one.is_file() for one in folder.rglob("*"))):
        raise NoPicture(absent=(folder.name,), why="companions_missing")
    if not path.stat().st_size:
        raise NoPicture(why="empty")
    readers = _readers(path)
    why, ended, absent = "damaged" if readers[:1] != [_General] or folder is not None else "unknown", False, tuple[str, ...]()
    file: ImageFile | None = None
    for reader in readers:
        name = getattr(reader, "__name__", "").strip("_")
        try:
            file = _opened(reader, path, within)
            if not all(Path(name).resolve().is_relative_to(within.resolve()) for name in file.files):  # what no reader may have done
                raise ValueError("names files outside of the folder")
            _needs_a_plane(file)
            file = _better_named(path, within, file) if _General in readers else file
            break
        except BaseException as problem:
            if file is not None:
                ended = ended or file.cut
                file.close()
                file, why = None, "damaged"
            if isinstance(problem, MemoryError) or not isinstance(problem, Exception):
                raise
            tried[name] = f"{type(problem).__name__}: {problem}"[:200]
            if isinstance(problem, CutOff):
                ended = True
                if reader is not _General:  # which only says so of files whose list of contents is lost: no other reader has what is not there
                    break
            elif isinstance(problem, Alone):
                absent = problem.absent
            elif isinstance(problem, ReaderUnavailable):
                why = "reader_missing"
            elif why == "unknown" and not re.search("UnknownFormat|UnidentifiedImage", tried[name]):
                why = "damaged"
    if file is None:
        # Only now, when nobody reads it, is it told why. That it ends early explains more than what a reader stumbled over.
        ended = ended or why == "damaged" and (_ends_short(path) or path.stat().st_size - _written(path) > 4096)
        raise NoPicture(tried, absent, "companions_missing" if absent else "cut_off" if ended else why)
    try:
        yield file
    finally:
        file.close()
        file._kept = NOTHING_READ  # whoever still has the file does not need its pixels


# The names that OME has for the types of values.
OME_TYPES = {"i1": "int8", "i2": "int16", "i4": "int32", "u1": "uint8", "u2": "uint16", "u4": "uint32", "f4": "float", "f8": "double"}


def storable(plane: np.ndarray) -> np.ndarray:
    """The same values in a type that OME-TIFF can hold."""
    if plane.dtype.kind == "c":
        return np.abs(plane).astype(np.float32)
    if f"{plane.dtype.kind}{plane.dtype.itemsize}" in OME_TYPES:
        return plane
    if plane.dtype.kind == "f":
        return plane.astype(np.float32 if plane.dtype.itemsize < 4 else np.float64)
    small = next((kind for kind in (np.uint32, np.int32) if plane.min(initial=0) >= np.iinfo(kind).min and plane.max(initial=0) <= np.iinfo(kind).max), np.float64)
    return plane.astype(small)


def _document(picture: Picture, sizes: Mapping[str, int], dtype: np.dtype) -> bytes:
    from xml.etree import ElementTree

    def given(**values: Any) -> dict[str, str]:
        return {key: str(value) for key, value in values.items() if value is not None}

    root = ElementTree.Element("OME", xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06")
    lens = picture.magnification is not None or picture.numerical_aperture is not None
    gains = [index for index, channel in enumerate(picture.channels) if channel.gain is not None]
    if lens or gains:
        instrument = ElementTree.SubElement(root, "Instrument", ID="Instrument:0")
        for index in gains:
            ElementTree.SubElement(instrument, "Detector", ID=f"Detector:0:{index}")
        if lens:
            ElementTree.SubElement(instrument, "Objective", given(
                ID="Objective:0:0", NominalMagnification=picture.magnification, LensNA=picture.numerical_aperture))
    image = ElementTree.SubElement(root, "Image", ID="Image:0", Name=picture.name)
    if picture.acquired:
        ElementTree.SubElement(image, "AcquisitionDate").text = picture.acquired
    if lens or gains:
        ElementTree.SubElement(image, "InstrumentRef", ID="Instrument:0")
    if lens:
        ElementTree.SubElement(image, "ObjectiveSettings", ID="Objective:0:0")
    size = dict(zip("XY", picture.pixel_size_um or (None, None), strict=True))
    pixels = ElementTree.SubElement(image, "Pixels", given(
        ID="Pixels:0", DimensionOrder="XYCZT", Type=OME_TYPES[f"{dtype.kind}{dtype.itemsize}"], BigEndian="false", SignificantBits=picture.bits, **{f"Size{axis}": sizes[axis] for axis in "XYCZT"}, **{f"PhysicalSize{axis}": value for axis, value in size.items()},
        **{f"PhysicalSize{axis}Unit": "µm" for axis, value in size.items() if value is not None}))
    for index, channel in enumerate(picture.channels):
        node = ElementTree.SubElement(pixels, "Channel", given(
            ID=f"Channel:0:{index}", SamplesPerPixel=1, Name=channel.dye or channel.name, Fluor=channel.dye, ExcitationWavelength=channel.excitation_nm, EmissionWavelength=channel.emission_nm,
            ContrastMethod="Brightfield" if channel.transmitted else None))
        if index in gains:
            ElementTree.SubElement(node, "DetectorSettings", ID=f"Detector:0:{index}", Gain=str(channel.gain))
    ElementTree.SubElement(pixels, "TiffData", FirstC="0", FirstZ="0", FirstT="0", IFD="0", PlaneCount=str(sizes["C"]))
    for index, channel in enumerate(picture.channels):
        if channel.exposure_ms is not None:
            ElementTree.SubElement(pixels, "Plane", TheC=str(index), TheZ="0", TheT="0", ExposureTime=str(channel.exposure_ms), ExposureTimeUnit="ms")
    return b'<?xml version="1.0" encoding="UTF-8"?>' + ElementTree.tostring(root, encoding="utf-8")
