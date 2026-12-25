"""Any file that a researcher brings: the pictures inside, what the file records about each, and their planes.

Nothing is judged here. What a file begins with, never its name, says which reader is tried first. When one cannot read it, the
next is tried, and only when none of them can is there no picture in the file. A plane keeps the values of the file, whatever
their type. What a file does not record is None: no stain, size or setting is guessed. A file may name others; only those that
lie beside it are opened (``within``), and the names of the rest are told (``absent``).
"""
from __future__ import annotations

import glob
import io
import itertools
import json
import math
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cached_property, partial
from pathlib import Path
from typing import Any

import numpy as np

from .acquisition_record import channel_settings, light_on, scanned_by
from .pixel_size import plausible_size, tiff_pixel_size

Read = Callable[[dict[str, int]], np.ndarray]  # gives a plane by its place along the axes of the file
METRES_TO_UM = 1e6
AXES = "CZTYX"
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


class CutOff(ValueError):
    """The file ends before its first plane does, as after a copy that stopped. No reader has the rest; the general one would
    fill it with zeros."""


class Alone(ValueError):
    """The file only names those that have the pixels, and none of them lies beside it. ``absent``: their names."""

    def __init__(self, absent: Iterable[str]):
        super().__init__("nothing_that_it_names_is_there")
        self.absent = tuple(sorted(absent))


class Endless(ValueError):
    """The list of the pages leads back to where it was. No reader comes to an end of it, and the general one fills its memory."""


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


@dataclass(frozen=True)
class Picture:
    """One position, scene or series of a file."""
    name: str
    sizes: Mapping[str, int]  # of C, Z, T, Y and X
    dtype: np.dtype
    channels: tuple[Channel, ...]
    bits: int | None = None  # that the detector used
    pixel_size_um: tuple[float, float] | None = None  # along X and Y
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


def _arranged(picture: Picture, sizes: Mapping[str, int], read: Read, *, colours: bool = False,
              samples: Sequence[int] | None = None, lifetimes: str = "") -> list[Picture]:
    """The pictures of one series of a file, whatever axes it has. Wavelengths (E) and the samples of a pixel (S) are channels,
    and of every further axis each place is a picture. ``colours``: the first three samples are red, green and blue.
    ``samples``: those that are used, when one only says how much of the pixel shows."""
    sizes = {axis: int(length) for axis, length in sizes.items()}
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
    further = [axis for axis, length in sizes.items() if length > 1 and axis not in "CEZTYXS" and axis not in lifetimes]
    whole = colours and len(used) == 3
    found = []
    for places in itertools.product(*(range(sizes[axis]) for axis in further)):
        named = ", ".join(f"{FURTHER.get(axis, axis.lower())} {place + 1}" for axis, place in zip(further, places, strict=True))
        found.append(replace(
            picture, name=" ".join(filter(None, (picture.name, named and f"({named})"))), sizes={"C": len(channels), **kept}, channels=channels,
            colours=whole and own * waves == 1, samples=3 if whole else 1, turn=dict(zip(further, places, strict=True)),
            where=_Places(read, sizes, dict(zip(further, places, strict=True)), used if sizes.get("S", 1) > 1 else (),
                          sizes.get(lifetimes, 0) if lifetimes else 0)))
    return found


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
    cut = False  # whether the file ends before all that belongs to it does, as after a copy that stopped
    absent: tuple[str, ...] = ()  # files or folders that belong to it, by the names it gives them, and do not lie beside it

    _kept: tuple[Any, dict[str, int], Any] = NOTHING_READ  # the pixels that were read last: the colours of a pixel lie together
    _begins = False  # whether a plane is only to be begun: its first tile is unpacked, and the rest has no pixels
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
        """One plane with the values of the file. It is not to be written to, and it may be the file itself, mapped: what is to
        last longer than the file stays as it is has to be copied."""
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
            if places.summed:
                plane = np.add.reduce([np.asarray(places.read({**at, "H": index}), dtype=np.uint32) for index in range(places.summed)])
            elif self._kept[0] is places.read and self._kept[1] == at:
                plane = self._kept[2]
            else:
                plane = np.asarray(places.read(at))
                self._kept = (places.read, at, plane)
        if places.samples and plane.ndim == 3 and places.sizes["S"] == plane.shape[-1]:
            plane = plane[..., places.samples[sample]]
        if plane.shape != (picture.sizes["Y"], picture.sizes["X"]):
            raise ValueError("plane_does_not_match_its_record")
        return plane.astype(np.uint8 if plane.dtype == bool else plane.dtype.newbyteorder("="), copy=False)

    def opens(self, picture: Picture, *, c: int = 0, z: int = 0) -> bool:
        """Whether a plane comes out. One that is large is only begun: that of a slide would take more memory than there is."""
        with self._lock:
            self._begins = picture.sizes["Y"] * picture.sizes["X"] * max(len(picture.where.samples), 1) * picture.dtype.itemsize > self.LARGE
            try:
                self.plane(picture, c=c, z=z)
            finally:
                self._kept = NOTHING_READ if self._begins else self._kept
                self._begins = False
        return True

    def close(self) -> None:
        raise NotImplementedError


def _nothing(shape: Sequence[int], kind: np.dtype) -> np.ndarray:
    """A plane of which only the beginning was unpacked: its form, without memory for its pixels."""
    return np.broadcast_to(np.zeros((), kind), tuple(shape))


LENGTHS_UM = {"µm": 1.0, "\u03bcm": 1.0, "um": 1.0, "nm": 1e-3, "pm": 1e-6, "\u212b": 1e-4, "\u00c5": 1e-4, "mm": 1e3, "cm": 1e4, "m": 1e6}
TIMES_S = {"s": 1.0, "ms": 1e-3, "µs": 1e-6, "\u03bcs": 1e-6, "ns": 1e-9, "min": 60.0, "h": 3600.0, "d": 86400.0}
# How people write them into the field that ImageJ has for it.
IMAGEJ_TIMES = {"sec": "s", "second": "s", "seconds": "s", "msec": "ms", "millisecond": "ms", "milliseconds": "ms", "us": "µs", "usec": "µs", "m": "min",
                "mins": "min", "minute": "min", "minutes": "min", "hr": "h", "hrs": "h", "hour": "h", "hours": "h", "day": "d", "days": "d"}


def _measure(node: Any, name: str, units: Mapping[str, float], usual: str) -> float | None:
    """A positive number of an OME record in the unit that is used here."""
    factor = units.get(node.get(f"{name}Unit", usual))
    return _positive(node.get(name), factor) if factor is not None else None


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
        moment = next((node.text for name in ("AcquisitionDate", "CreationDate") for node in _inside(image, name)), None)
        stage = next((_pair(_placed(plane, "PositionX"), _placed(plane, "PositionY")) for plane in planes if plane.get("PositionX")), None)
        # The first schemas described the colours beside the pixels, in LogicalChannel.
        nodes = _inside(pixels, "Channel") or _inside(image, "LogicalChannel")
        channels = tuple(_ome_channel(node, exposures.get(index), models) for index, node in enumerate(nodes))
        old = {axis: _positive(image.get(f"PixelSize{axis}")) for axis in "XY"}
        records.append(Picture(
            name=_text(image.get("Name")) or "", sizes={}, dtype=np.dtype("u1"), channels=channels, bits=int(_positive(pixels.get("SignificantBits")) or 0) or None,
            pixel_size_um=plausible_size(*(_measure(pixels, f"PhysicalSize{axis}", LENGTHS_UM, "µm") or old[axis] for axis in "XY")),
            z_step_um=_measure(pixels, "PhysicalSizeZ", LENGTHS_UM, "µm"), place_um=stage, height_um=next((_placed(plane, "PositionZ") for plane in planes), None),
            time_step_s=_measure(pixels, "TimeIncrement", TIMES_S, "s"), moments_s=moments,
            magnification=(_positive(lens.get("NominalMagnification")) or _positive(lens.get("CalibratedMagnification"))) if lens is not None else None,
            numerical_aperture=_positive(lens.get("LensNA")) if lens is not None else None, acquired=_moment(moment)))
    return records


def _delay(plane: Any) -> float | None:
    """When a plane of an OME record was taken, from the start on."""
    number, factor = _number(plane.get("DeltaT")), TIMES_S.get(plane.get("DeltaTUnit", "s"))
    return number * factor if number is not None and factor is not None else None


def _ome_channel(node: Any, exposure_s: float | None, models: Mapping[str, str | None]) -> Channel:
    light = " ".join(node.get(name) or "" for name in ("ContrastMethod", "AcquisitionMode", "IlluminationType", "Name"))
    taken = channel_settings(node, models)
    excited, emitted = (_measure(node, f"{name}Wavelength", LENGTHS_UM, "nm") for name in ("Excitation", "Emission"))
    return Channel(
        name=_text(node.get("Name")), dye=_dye(node.get("Fluor")), excitation_nm=_wavelength(excited, 1e3), emission_nm=_wavelength(emitted, 1e3),
        transmitted=bool(re.search(r"Bright ?field|\bDIC\b|Phase|Transmitted|\bTL\b|\bBF\b", light, re.I)),
        exposure_ms=exposure_s * 1000 if exposure_s is not None and not taken["scanned"] else None, **taken)


class _Czi(ImageFile):
    format, library = "CZI", "czifile"

    def __init__(self, path: Path, folder: Path | None = None):
        from czifile import CziFile
        self._file = CziFile(path)
        self.cut = self._ends_early(path.stat().st_size)
        document = self._file.metadata(asdict=True)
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
        parts = 0 if self.cut else tiles - len({entry.mosaic_index for entry in self._file.filtered_subblock_directory})
        self.absent = tuple(name for number in range(1, parts + 1) if not (path.parent / (name := f"{path.stem}({number}).czi")).is_file())
        self.pictures = []
        for series, (key, scene) in enumerate(self._file.scenes.items()):
            size, scale, objective, own = scene.mpp or (sides.get("X"), sides.get("Y")), scene.coord_scales, scene.objective or {}, channels
            if self.cut and len(channels) > (count := scene.sizes.get("C", 1)):  # the record also names those that are lost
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
            ), scene.sizes, self._reader(scene, tiles if self.cut and len(self._file.scenes) == 1 else 0),
                # The last of four values of a pixel is how much of it shows.
                colours=scene.sizes.get("S", 1) in (3, 4), samples=range(min(scene.sizes.get("S", 1), 3)))

    def _ends_early(self, size: int) -> bool:
        """Whether the file was cut off, as when a copy over the network stopped. What it still holds whole is listed again:
        the library would fill the rest with zeros."""
        from czifile import CziSegment
        file, header, known = self._file, self._file.header, vars(self._file)
        within = lambda place: place < size and (part := CziSegment(file, place)).data_offset + part.allocated_size <= size  # noqa: E731
        lost = [name for name in ("directory", "metadata", "attachment_directory") if (place := getattr(header, f"{name}_position")) and not within(place)]
        for name in lost:
            setattr(header, f"{name}_position", 0)
        if "metadata" in lost:
            known.update(xml_element=None, metadata_segment=None)
        if "attachment_directory" in lost:
            known.update(attachment_directory=())
        # The parts of the file follow each other: when the last one is whole, all of them are.
        places = [entry.file_position for entry in file.subblock_directory] + [entry.file_position for entry in file.attachment_directory]
        if not lost and within(max(places, default=0)):
            return False
        known.update({name: tuple(entry for entry in getattr(file, name) if within(entry.file_position)) for name in ("subblock_directory", "attachment_directory")})
        known.pop("filtered_subblock_directory", None)
        if not file.subblock_directory:
            raise CutOff("ends_before_its_first_plane")
        return True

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
        texts = [str(first[time][1].read_segment_data(self._file).metadata()) for time in sorted(first)]
        taken = [found[1] for text in texts if (found := re.search(r"<AcquisitionTime>([^<]+)<", text))]
        if len(taken) == count > 1:
            return tuple(datetime.fromisoformat(moment).timestamp() for moment in taken)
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
        contrast = " ".join(str(setting.get(name)) for name in ("ContrastMethod", "AcquisitionMode", "IlluminationType"))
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
        scanned = True if setting.get("LaserScanInfo") else scanned_by(str(setting.get("AcquisitionMode")))
        return Channel(name=_text(shown.get("Name") or setting.get("Name") or setting.get("Id")), dye=_dye(shown.get("DyeName")) or _dye(stain), excitation_nm=_wavelength(lit),
                       emission_nm=emitted, transmitted=behind or bool(re.search(r"Bright ?field|DIC|Phase|Transmitted", contrast, re.I)),
                       exposure_ms=None if scanned else _positive(setting.get("ExposureTime"), 1e-6),  # it counts in nanoseconds
                       gain=_number(_first(detector, "Voltage", "Gain")), digital_gain=_positive(_first(detector, "DigitalGain")),
                       binning=_binned(_first(detector, "Binning")), detector=devices.get(_first(detector, "Id")), light_power=light_on(lines, emitted),
                       pinhole_um=_positive(setting.get("PinholeSize")) or _positive(pinhole, METRES_TO_UM), scanned=scanned)

    def _reader(self, scene: Any, tiles: int) -> Read:
        first = dict(zip(scene.dims, scene.start, strict=True))  # a selection names the numbers of the file, not the place in the picture
        # A plane of a file that was cut off may lack some of its tiles. They would come out black.
        tiles = max(tiles, len({entry.mosaic_index for entry in scene.directory_entries})) if self.cut else 0
        # The library leaves out an axis of one place: the rows of a line that is scanned again and again.
        shape = (scene.sizes.get("Y", 1), scene.sizes.get("X", 1), *([scene.sizes["S"]] if "S" in scene.sizes else []))

        def read(at: dict[str, int]) -> np.ndarray:
            try:
                plane = scene(**{axis: first[axis] + index for axis, index in at.items() if axis in first})
                if tiles and len({entry.mosaic_index for entry in plane.directory_entries}) < tiles:
                    raise MissingPlane("missing_tiles")
                if self._begins:
                    plane.directory_entries[0].read_segment_data(self._file).data()
                    return _nothing(shape, np.dtype(plane.dtype))
                return plane.asarray().reshape(shape)
            except ValueError as problem:
                raise MissingPlane("missing_plane") if "no subblocks" in str(problem) else problem from None
        return read

    def close(self) -> None:
        self._file.close()


class _Lif(ImageFile):
    format, library = "LIF", "liffile"

    def __init__(self, path: Path, folder: Path | None = None):
        from liffile import LifFile, LifFileType, LifFlimImage
        self._file = LifFile(path)
        if self._file.type != LifFileType.LIF:  # the others name further files, which are never opened
            self._file.close()
            raise NotThisFormat
        blocks, end = self._file.memory_blocks, path.stat().st_size
        self.cut = any(block.offset + block.size > end for block in blocks.values()) or any(
            node.get("MemoryBlockID") not in blocks for image in self._file.images for node in image.xml_element.findall("./Memory") if node.get("Size") != "0")
        self.pictures, paths = [], {str(image.path) for image in self._file.images}
        for series, image in enumerate(self._file.images):
            # The wavelengths of a lambda scan, of the light sent in or of the light seen.
            waves = {axis: "E" for axis in image.sizes if axis in "\u03bb\u039b"}
            sizes, coords, attrs = {waves.get(axis, axis): length for axis, length in image.sizes.items()}, image.coords, image.attrs
            described = image.xml_element.findall("./Data/Image/ImageDescription/Channels/ChannelDescription")
            described.sort(key=lambda node: int(node.get("BytesInc", 0)))
            names = [str(name) for name in coords.get("C", ())] if "C" in sizes else [""] * len(described)
            recorded = self._recorded(image.xml_element)
            if len(recorded) != len(described):  # which detector made which colour is not known
                recorded = [Channel(scanned=self._scanned(image.xml_element))] * len(described)
            channels = tuple(self._channel(name, node, more) for name, node, more in zip(names, described, recorded, strict=False))
            # The three values of a pixel may be three stains, or red, green and blue: then each says so by a number.
            colours = sizes.get("S", 1) == 3 and {node.get("ChannelTag") for node in described} == {"1", "2", "3"}
            if colours:
                channels = ()
            step = {axis: self._step(coords.get(axis)) for axis in "XYZT"}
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
            self.pictures += _arranged(picture, sizes, self._reader(image), colours=colours, lifetimes="H" if isinstance(image, LifFlimImage) else "")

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
                                  binning=_binned(pixels.get("Binning")) if pixels is not None else None, scanned=False) for node in settings.iter("WideFieldChannelInfo")]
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
                                         light_power=light_on(powers, _number(windows.get(detector.get("Channel")))), pinhole_um=pinhole, scanned=True))
        return found or cls._recorded_before(image)

    @staticmethod
    def _recorded_before(image: Any) -> list[Channel]:
        """The same from the older files, which list the state of each part of the microscope: the detectors that were on."""
        parts: dict[str, dict[str, Any]] = {}
        for node in image.iter("FilterSettingRecord"):
            if node.get("ClassName") == "CDetectionUnit":
                parts.setdefault(str(node.get("ObjectName")), {})[str(node.get("Attribute"))] = node.get("Variant")
        pinhole = next((_positive(node.get("Variant"), METRES_TO_UM) for node in image.iter("ScannerSettingRecord") if node.get("Identifier") == "dblPinhole"), None)
        return [Channel(gain=_number(part.get("HighVoltage")), detector=_text(name), pinhole_um=pinhole, scanned=True)
                for name, part in parts.items() if part.get("State") == "Active"]

    @staticmethod
    def _channel(name: str, node: Any, more: Channel) -> Channel:
        dye = None if re.fullmatch(r"Ch\d+|Red|Green|Blue|", name) else _text(name)
        return replace(more, name=_text(node.get("LUTName")), dye=dye or more.dye,
                       transmitted=more.transmitted or bool(re.search(r"\bTLD|Transmi|Bright|\bBF\b|DIC|Phase", name, re.I)))

    @staticmethod
    def _step(places: Any) -> float | None:
        places = np.asarray(places if places is not None else [], dtype=object)
        return _number(places[1] - places[0]) if len(places) > 1 and isinstance(places[0], (int, float)) else None

    @staticmethod
    def _reader(image: Any) -> Read:
        if not hasattr(image, "frame"):  # the photons of a lifetime image one by one, in a way that only Leica may unpack
            return _lost

        def read(at: dict[str, int]) -> np.ndarray:
            try:
                return image.frame(**{axis: at["E" if axis in "\u03bb\u039b" else axis] for axis in image.sizes if axis not in "YXS"})
            except (KeyError, ValueError) as problem:  # its block of memory is not in the file, or not all of it
                raise MissingPlane("missing_plane") if "MemBlock" in str(problem) or "expected" in str(problem) else problem from None
        return read

    def close(self) -> None:
        self._file.close()


def _lost(at: dict[str, int]) -> np.ndarray:
    raise MissingPlane("no_reader_for_its_pixels")


class _Oib(ImageFile):
    """The files of FV1000: one file (OIB), or a text file and a folder of the same name (OIF)."""
    library = "oiffile"

    def __init__(self, path: Path, folder: Path | None = None):
        from oiffile import OifFile
        own = _folder_of(path)
        parts = sorted(one for one in own.rglob("*") if one.is_file()) if own else []
        if any(_beside(str(one.relative_to(path.parent)), path, folder or path.parent) is None for one in parts):
            raise ValueError("a_file_of_it_lies_elsewhere")
        self._file, self._last, self.pictures = OifFile(path), ("", np.empty(0)), []
        self.format, self.files = "OIF" if own else "OIB", tuple(map(str, parts))
        for number, series in enumerate(self._file.series):
            files = dict(zip(series.indices, series, strict=True))
            # The picture on which a line or a point was chosen lies beside the scan of it: "s_C001-R001.tif".
            beside = "reference" if len(self._file.series) > 1 and all(re.search(r"-R\d+\.tif$", name, re.I) for name in files.values()) else None
            self.pictures += self._series(path, series, files, number, beside)

    def _series(self, path: Path, series: Any, files: Mapping[Any, str], number: int, beside: str | None) -> list[Picture]:
        main, first = self._file.mainfile, self._read(next(iter(files.values())))
        # What the rows are: of a line that is scanned again and again they are moments, and of an upright section heights.
        order = str(main.get("Axis Parameter Common", {}).get("AxisOrder") or "XY")
        rows = order[1] if beside is None and order[1:2] in ("T", "Z") and order[1] not in series.axes else "Y"
        sizes = {**dict(zip(series.axes, series.shape, strict=True)), "Y": 1, rows: first.shape[0], "X": first.shape[1]}
        reference, common = main.get("Reference Image Parameter", {}), main.get("Acquisition Parameters Common", {})
        micro = {"um", "µm", "\u03bcm"}
        step = {axis: main.get(f"Axis {index} Parameters Common", {}) for index, axis in ((3, "Z"), (4, "T"))}
        step = {axis: one if one.get("AxisCode") == axis else {} for axis, one in step.items()}
        # Images that follow each other without a pause have no interval, only the time that all of them took.
        lasted = (_number(step["T"].get("EndPosition")) or 0) - (_number(step["T"].get("StartPosition")) or 0)
        lens = self._settings(next(iter(files.values())))
        numbers = sorted((key for key in main if re.fullmatch(r"Channel \d+ Parameters", key)), key=lambda key: int(key.split()[1]))
        place, planes = series.axes.find("C"), dict[int, str]()
        for at, name in files.items():  # the first plane of each colour
            planes.setdefault(at[place] if place >= 0 else 0, name)

        def read(at: dict[str, int]) -> np.ndarray:
            name = files.get(tuple(at.get(axis, 0) for axis in series.axes))
            if name is None:
                raise MissingPlane("missing_plane")
            page = self._read(name)
            return page if rows == "Y" else page[at.get(rows, 0)][None]

        return _arranged(Picture(
            name=_text(str(main.get("File Info", {}).get("DataName", "")).removesuffix(".oif").removesuffix(".oib")) or path.stem, sizes={},
            dtype=np.dtype(first.dtype).newbyteorder("="),
            channels=tuple(self._channel(main[key], self._settings(planes[number]) if number in planes else {}) for number, key in enumerate(numbers)),
            bits=int(_positive(reference.get("ValidBitCounts")) or 0) or None, series=number, beside=beside,
            pixel_size_um=_pair(_positive(reference.get("WidthConvertValue")) if reference.get("WidthUnit") in micro else None,
                                _positive(reference.get("HeightConvertValue")) if reference.get("HeightUnit") in micro else None),
            z_step_um=_positive(step["Z"].get("Interval"), 1e-3),
            time_step_s=_positive(step["T"].get("Interval"), 1e-3) or _positive(lasted, 1e-3 / (_positive(step["T"].get("MaxSize")) or 1)),
            magnification=_positive(lens.get("Magnification")), numerical_aperture=_positive(lens.get("ObjectiveLens NAValue")),
            acquired=_moment(common.get("ImageCaputreDate"))), sizes, read)

    def _settings(self, name: str) -> Mapping[str, Any]:
        """The settings of a plane, which lie in a text beside it: "s_C001.pty" beside "s_C001.tif"."""
        from oiffile import SettingsFile
        with _tolerant(), self._file.open_file(re.sub(r"\.tif$", ".pty", name, flags=re.I)) as stream:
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
                       pinhole_um=_positive(taken.get("PinholeDiameter"), 1e-3), scanned=True)

    def _read(self, name: str) -> np.ndarray:
        import tifffile
        if self._last[0] != name:
            with self._file.open_file(name) as stream, tifffile.TiffFile(stream) as tif:
                if not _is_whole(tif.pages.first, tif.filehandle.size):
                    raise MissingPlane("missing_plane")
                self._last = name, tif.pages.first.asarray()
        return self._last[1]

    def close(self) -> None:
        self._file.close()


class _Oir(ImageFile):
    format, library = "OIR", "oirfile"

    def __init__(self, path: Path, folder: Path | None = None):
        from oirfile import OirFile
        # A long recording goes on in "x_00001", "x_00002" and so on.
        further = [one.name for one in path.parent.iterdir() if re.fullmatch(re.escape(path.stem) + r"_\d{5}", one.name)]
        self.absent = tuple(sorted(name for name in further if _beside(name, path, folder or path.parent) is None))
        self._file = OirFile(path, multifile=not self.absent)
        self._block: tuple[Any, np.ndarray] = (None, np.empty(0))  # the plane that was put together last
        self.files = tuple(sorted(self._file.companion_files))
        scale, unit = self._file.coord_scales, self._file.coord_units
        size = [_positive(scale.get(axis)) if unit.get(axis) == "micrometer" else None for axis in "XYZ"]
        names = [str(name) for name in self._file.coords.get("C", ())]
        known = {channel.name: channel for channel in reversed(self._file.channels)}
        chosen, texts = [known.get(name) for name in names] if names else list(self._file.channels[:1]), self._texts(self._file.xml_metadata)
        dyes, (magnification, aperture) = self._dyes(texts, self._taken(texts)), self._optics(texts)
        self.pictures = _arranged(Picture(
            name=path.stem, sizes={}, dtype=np.dtype(self._file.dtype).newbyteorder("="),
            channels=tuple(replace(dyes.get(channel.id, Channel(scanned=True)), name=_text(channel.name), transmitted=str(channel.name).upper().startswith("TD"))
                           if channel else Channel(scanned=True) for channel in chosen),
            bits=self._file.bitspersample or None, pixel_size_um=_pair(size[0], size[1]), z_step_um=size[2],
            time_step_s=_positive(scale.get("T")) if unit.get("T") == "second" else None, acquired=_moment(self._file.datetime),
            magnification=magnification, numerical_aperture=aperture),
            {"E" if axis == "L" else axis: length for axis, length in self._file.sizes.items()}, self._at, colours=self._file.sizes.get("S") == 3)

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
                                        emission_nm=_wavelength(said.get("emissionWavelength")), scanned=True, **taken.get(key[1], {}))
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
        lines, colours = self._file.is_linescan, self._file._get_ordered_channel_guids()
        planes = [self._joined(at, lines, colour) for colour in (colours if "S" in self._file.sizes else colours[at.get("C", 0):][:1])]
        plane = np.stack(planes, axis=-1) if len(planes) > 1 else planes[0]
        return plane[at.get("T", 0)][None] if lines else plane

    def _joined(self, at: dict[str, int], lines: bool, colour: str) -> np.ndarray:
        """The blocks of one colour, put together. Of a line that is scanned again and again they hold all times."""
        file: Any = self._file
        (time, _), (wave, _), (height, _) = file._axis_extents
        key = (time + (0 if lines else at.get("T", 0)), wave + at.get("E", 0), height + at.get("Z", 0), colour)
        if self._block[0] != key:
            kind, shape = np.dtype(file.dtype), (file.sizes["T" if lines else "Y"], file.sizes["X"])
            pixels = b"".join(bytes(file._file_cache.read(file.companion_files[number - 1], place, length) if number else file._read_at(place, length))
                              for number, place, length in file._pixel_map.get(key, ()))
            if len(pixels) < math.prod(shape) * kind.itemsize:
                raise MissingPlane("missing_plane")
            self._block = key, np.frombuffer(pixels, dtype=kind, count=math.prod(shape)).reshape(shape)
        return self._block[1]

    def close(self) -> None:
        self._file.close()


def _beside(name: str, path: Path, folder: Path, *, moved: bool = False) -> Path | None:
    """The file that ``path`` calls by this name. None when it is not there, or lies outside of ``folder``, also by way of a
    link. That is said by the name alone, before the disk is asked: a name may be the address of another computer.
    ``moved``: it may lie next to ``path``, whatever folder the name speaks of, as after a set was moved."""
    folder, name = folder.resolve(), name.replace("\\", "/")
    for tried in (name, name.rpartition("/")[2]) if moved else (name,):
        place = Path(os.path.abspath(path.parent.resolve() / tried))
        if place.is_relative_to(folder) and place.is_file() and place.resolve().is_relative_to(folder):
            return place
    return None


class _Alone(io.BufferedReader):
    """An open file that does not say where it lies. tifffile opens further files only beside one whose place it knows."""

    def __init__(self, path: Path):
        super().__init__(io.FileIO(path))

    def fileno(self) -> int:
        raise OSError("without_a_place")


def _pages_end(path: Path) -> bool:
    """Whether the list of the pages of a TIFF comes to an end. Some programs let the last page name itself: tifffile stops
    there, and the general reader does not. ``Endless`` when it leads back to an earlier page, which neither would notice."""
    with path.open("rb") as stream:
        head, size = stream.read(16), path.stat().st_size
        order: Any = "little" if head[:1] == b"I" else "big"
        number = lambda content: int.from_bytes(content, order)  # noqa: E731
        big = head[2:4] in (b"+\x00", b"\x00+")
        # Hamamatsu writes the places of the pages with eight bytes into a file of the smaller kind.
        counted, tag, link = (8, 20, 8) if big else (2, 12, 8 if path.suffix.lower() == ".ndpi" else 4)
        value = 8 if big else 4
        following, page, seen, nested = number(head[8 if big else 4:][:link]), 0, set[int](), list[int]()
        while 0 < following < size and following != page:  # one that names itself is the last one, for the libraries, too
            if following in seen:
                raise Endless("pages_lead_back")
            seen.add(page := following)
            stream.seek(page)
            count = number(stream.read(counted))
            tags = stream.read(min(count, 4096) * tag)
            for at in range(0, len(tags) - tag + 1, tag):
                if number(tags[at:at + 2]) == 330:  # pages within the page
                    length = 8 if number(tags[at + 2:at + 4]) in (16, 18) else 4
                    whole = number(tags[at + 4:at + 4 + value]) * length
                    if whole > value:
                        stream.seek(min(number(tags[at + 4 + value:at + tag]), size))
                        inner = stream.read(min(whole, size))
                        nested += [number(inner[start:start + length]) for start in range(0, len(inner) - length + 1, length)]
                        if len(set(nested)) < len(nested):
                            raise Endless("pages_lead_back")
            stream.seek(min(page + counted + count * tag, size))
            following = number(stream.read(link))
        return not page or following != page


class _Set:
    """An OME record, and where the files of its set lie. ``text`` is the record as tifffile gets it: each image has its number
    for a name, each file the place where it was found, and one that is not there or lies elsewhere a place where nothing is.
    ``path``: the file with the record. ``holds``: whether it has pixels itself."""

    def __init__(self, root: Any, path: Path, folder: Path, *, holds: bool = True):
        from xml.etree import ElementTree
        named = [node for node in root.iter() if _kind(node) == "UUID"]
        used, own = dict[str, set[str]](), (root.get("UUID") or "").strip()
        for node in named:
            used.setdefault((node.text or "").strip(), set()).add(node.get("FileName") or "")
        names, places = {name for names in used.values() for name in names}, dict[str, Path | None]()
        self.found, self.absent = set[str](), dict[str, None]()
        for node in named:
            name, mark = node.get("FileName") or "", (node.text or "").strip()
            # A file keeps the name that it had when it was written. Its mark tells it, unless several names share that mark.
            if holds and (name in ("", path.name) or own and mark == own and len(used[mark]) == 1 or not own and len(names) == 1):
                node.text, node.attrib["FileName"] = "own", path.name
                continue
            if name not in places:
                places[name] = self._place(name, path, folder)
            if place := places[name]:
                self.found.add(str(place))
                node.text = node.attrib["FileName"] = str(place)
            else:
                self.absent[name] = None
                node.text, node.attrib["FileName"] = f"absent {name}", f"{path.name}/absent"
        root.set("UUID", "own")
        images = _ome_images(root)
        self.records = _ome_records(root)
        # The images of which at least one plane lies in a file that is there.
        self.present = [number for number, (_, pixels) in enumerate(images) if any(
            all(mark.text in {"own", *self.found} for mark in _inside(data, "UUID")) for data in _inside(pixels, "TiffData") if holds or _inside(data, "UUID"))]
        for number, (image, _) in enumerate(images):
            image.set("Name", str(number))
        self.text = ElementTree.tostring(root, encoding="unicode")

    @staticmethod
    def _place(name: str, path: Path, folder: Path) -> Path | None:
        """Where a file of the set lies. One whose list of pages leads back is as good as absent."""
        place = _beside(name, path, folder, moved=True)
        with suppress(Endless):
            if place is not None:
                _pages_end(place)
            return place
        return None


class _Tiff(ImageFile):
    """TIFF and all that is built on it: OME, ImageJ, MetaMorph, Micro-Manager, LSM, the slide scanners."""
    format, library = "TIFF", "tifffile"
    # What a slide scanner stores beside the slide, by the name that the library gives it.
    BESIDE = {"thumbnail": "thumbnail", "label": "label", "macro": "macro", "overview": "macro"}
    SCANNERS = ("svs", "ndpi", "scn", "bif", "philips", "qpi", "indica")

    def __init__(self, path: Path, folder: Path | None = None, known: _Set | None = None):
        import tifffile
        with path.open("rb") as stream:
            head = stream.read(16)
        order: Any = "little" if head[:1] == b"I" else "big"
        self._path, self._size = path, path.stat().st_size
        if int.from_bytes(head[8:] if head[2:4] in (b"+\x00", b"\x00+") else head[4:8], order) >= self._size:
            raise CutOff("ends_before_its_first_plane")
        self._set = known  # the OME record that tells what the pages are, also when it lies in another file
        self._told = dict[str, Any]()  # what the library is told about the file
        self._stream = _Alone(path)
        try:
            self._file = tifffile.TiffFile(self._stream)
            self.cut = self._ends_early()
            self._leave_out()
            if self.cut and (needed := self._needed()) > self._size:
                # A stack in one piece has one page for all of its planes, and the library drops it when the file is too short.
                # So it is told the length that the record speaks of. Which planes are there is seen when they are read.
                self._told["size"] = needed
            self._find_set(folder or path.parent)
            if self._told or self.files:
                self._open()
            series = self._series()
            if self.files:
                used = {str(page.parent.filehandle.path) for one in series for page in one.pages if page is not None}
                used |= {name for name in self.files if name.endswith(("NDTiff.index", ".ome", ".xml"))}
                self.files = tuple(sorted(used - {str(self._path.resolve())}))
            self.format = "LSM" if self._file.is_lsm else "OME-TIFF" if self._file.is_ome else "TIFF"
            self.pictures = []
            for index, (one, record) in enumerate(zip(series, self._records(series), strict=True)):
                # The last page of the file may be a small one that was written early, as the thumbnails of an LSM file are.
                self.cut = self.cut or (last := _page(one, len(one.pages) - 1)) is not None and not self._whole(last)
                if any(_page(one, place) is not None for place in range(len(one.pages))):
                    self.pictures += self._pictures(one, replace(record, series=index))
        except BaseException:
            self.close()
            raise

    def _open(self) -> None:
        """Opens the file again, as it is now known. By its place only with the files of its set: then the library opens them."""
        import tifffile
        self._file.close()
        self._stream.seek(0)
        self._file = tifffile.TiffFile(self._path if self.files else self._stream, **self._told)
        self._leave_out()

    def _leave_out(self) -> None:
        """Takes away the page in which the file ends, when the list of its strips stood behind them. It has no pixels, and
        for the library it does not go together with the others. (It does the same with a page whose tags are lost.)"""
        pages = self._file.pages
        if self.cut and len(pages) > 1 and not len(pages[len(pages) - 1].dataoffsets):
            pages._offsets.pop()
            pages._loaded.pop(len(pages), None)

    def _find_set(self, folder: Path) -> None:
        """Where the other files of its set lie. None is opened before this is known of all of them."""
        found, absent = set[str](), set[str]()
        if self._file.is_ome and self._set is None:
            self._told["is_ome"] = False  # unless the record can be read
            with _tolerant():
                from defusedxml import ElementTree
                root = ElementTree.fromstring(str(self._file.ome_metadata))
                # The files of a large set only name the one that has the record for all of them.
                index = next((name for node in _inside(root, "BinaryOnly") if (name := node.get("MetadataFile"))), None)
                place = _beside(index, self._path, folder, moved=True) if index else None
                if place is not None and place != self._path.resolve():
                    self._set, found = _Set(ElementTree.fromstring(place.read_bytes()), place, folder, holds=False), {str(place)}
                else:
                    self._set, absent = _Set(root, self._path, folder), {index} if index else set()
        if self._set is not None:
            found, absent = found | self._set.found, absent | set(self._set.absent)
            self._told |= {"is_ome": True, "omexml": self._set.text}
        if self._file.is_micromanager:
            others = {name: _beside(name, self._path, folder) for name in self._stack()}
            absent |= {name for name, place in others.items() if place is None}
            if None in others.values() or glob.has_magic(str(self._path.parent)):  # for the library a pattern of other folders
                self._told |= {"is_mmstack": False, "is_ndtiff": False}
            else:
                found |= {str(place) for place in others.values()}
        self.files, self.absent = tuple(sorted(found - {str(self._path.resolve())})), tuple(sorted(absent))

    def _stack(self) -> set[str]:
        """The files that the library may open for one of Micro-Manager by itself: all stacks that lie beside it, or those that
        the list beside it names."""
        import tifffile
        index = self._path.with_name("NDTiff.index")
        if (self._file.micromanager_metadata or {}).get("MajorVersion", 0) < 2:
            return {one.name for one in self._path.parent.iterdir() if "_MMStack" in one.name}
        if not index.is_file():
            return set()
        return {index.name} | (set() if index.is_symlink() else {str(entry[1]) for entry in tifffile.read_ndtiff_index(index)})

    def _series(self) -> Sequence[Any]:
        with _tolerant():
            series = self._file.series
            if sum(len(one.pages) for one in series) >= len(self._file.pages) or not self._file.is_shaped:
                return series
        # The record does not fit the pages: the pages alone are read.
        self._set, self._told = None, {"is_ome": False, "is_imagej": False, "is_shaped": False}
        self._open()
        return self._file.series

    def _needed(self) -> int:
        """How long the file has to be, by its record, when all planes of a stack lie in one piece behind the first page."""
        page, planes = self._file.pages.first, 1
        with _tolerant():
            if self._file.is_imagej:
                record = {name: int((self._file.imagej_metadata or {}).get(name, 1)) for name in ("frames", "slices", "channels")}
                planes = math.prod(record.values()) // (record["channels"] if record["channels"] == page.samplesperpixel else 1)
            elif self._file.is_stk:
                planes = int((self._file.stk_metadata or {}).get("NumberPlanes", 1))
        return page.dataoffsets[0] + planes * page.nbytes if page.is_final and planes > 1 and len(self._file.pages) == 1 else 0

    def _ends_early(self) -> bool:
        """Whether the file was cut off, as when a copy over the network stopped: a page, or the list of them, lies behind its
        end. The library would fill a plane with zeros."""
        pages, stream = self._file.pages, self._file.filehandle
        if not self._whole(pages.first) and self._set is None:
            raise CutOff("ends_before_its_first_plane")
        with _tolerant():
            last = pages[len(pages) - 1]
            stream.seek(pages.next_page_offset or 0)
            following = int.from_bytes(stream.read(self._file.tiff.offsetsize), "little" if self._file.byteorder == "<" else "big")
            return following >= self._size or not self._whole(last) or self._needed() > self._size
        return True

    def _whole(self, page: Any) -> bool:
        return _is_whole(page, self._size if page.parent is self._file else page.parent.filehandle.size)

    def _records(self, series: Sequence[Any]) -> list[Picture]:
        """What the file says about each series, but the sizes and types."""
        if self._file.is_lsm:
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
        kinds = (("is_micromanager", self._micromanager), ("is_imagej", self._imagej), ("is_metaseries", self._metaseries), ("is_stk", self._metamorph))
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
        channel = Channel(name=_text(plane.get("_IllumSetting_") or plane.get("image-name")), emission_nm=_wavelength(plane.get("wavelength")),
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
        channel = Channel(name=_text(plane.get("_IllumSetting_")) or _text(record.get("Name")), emission_nm=_wavelength(record.get("wavelength")),
                          exposure_ms=_positive(exposure[1], 1.0 if exposure[2] == "ms" else 1000.0) if exposure else None)
        return replace(picture, channels=(channel,), magnification=_positive(plane.get("_MagSetting_")), numerical_aperture=_positive(plane.get("_MagNA_")),
                       acquired=_moment(record.get("CreateTime")), place_um=(_below_zero(stage[0, 0]), _below_zero(stage[0, 1])) if stage.shape == (1, 2) else None)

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
                                     pinhole_um=_positive(one.get("PinholeDiameter")), scanned=True)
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
        # A series that lies in the file in one piece: ImageJ writes the page of such a stack only once.
        start = series.dataoffset if series.keyframe.parent is self._file else None
        # How many of the last axes lie together, with Y and X among them.
        inner = len(axes) - len(axes.rstrip("YXS")) if start is not None else series.keyframe.ndim

        def read(at: dict[str, int]) -> np.ndarray:
            turned = dict(zip(loose, np.unravel_index(at.get("Q", 0), turns), strict=True)) if loose else {}
            place = [int(turned[index]) if index in turned else slice(None) if axis in "YXS" else at.get(axis, 0) for index, axis in enumerate(axes)]
            outer = [turn if isinstance(turn, int) else 0 for turn in place[:-inner]]
            number = int(np.ravel_multi_index(outer, shape[:-inner])) if outer else 0
            if start is not None:
                pixels = self._mapped(series, start, number, shape[-inner:])
            else:
                page = _page(series, number)
                if page is None or not self._whole(page):
                    raise MissingPlane("missing_plane")
                pixels = self._unpacked(page)
            plane, names = pixels[tuple(place[-inner:])], axes[-inner:]
            return np.moveaxis(plane, 0, -1) if plane.ndim == 3 and "S" in names and names.index("S") < names.index("Y") else plane

        kind, page = str(series.kind).lower(), series.keyframe
        beside = (self.BESIDE.get(str(series.name).lower()) if kind in self.SCANNERS
                  else "thumbnail" if self._file.is_lsm and series is not self._file.series[0] else None)
        if kind in self.SCANNERS and record.pixel_size_um is None and series.mpp:
            record = replace(record, pixel_size_um=_pair(_positive(series.mpp[0]), _positive(series.mpp[1])))
        name = "" if kind == "ome" or series.name in (None, "", "Generic", "uniform") else _text(series.name) or ""
        used = {str(one.parent.filehandle.path) for one in series.pages if one is not None} if self.files else set()
        picture = replace(record, name=record.name or name, dtype=np.dtype(series.dtype), beside=beside, files=tuple(sorted(used)))
        sizes["S"], samples, colours, shown = _colours(page, sizes.get("S", 1), read, self._file.is_imagej)
        picture = replace(picture, inverted=_shows_dark(page), dtype=np.dtype(np.uint8) if colours and page.photometric == TABLE else picture.dtype)
        written = (self._file.imagej_metadata or {}) if self._file.is_imagej else {}
        if picture.dtype == np.uint16 and [written.get(name) for name in ("cf", "c0", "c1")] == [0, -32768, 1]:
            shown, picture = partial(_signed, shown), replace(picture, dtype=np.dtype(np.int16))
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
                found += _arranged(replace(picture, **{**said, "series": turn}), single, partial(_at_position, shown, turn), colours=colours, samples=samples)
            return found
        return _arranged(picture, sizes, shown, colours=colours, samples=samples)

    def _unpacked(self, page: Any) -> np.ndarray:
        stream = page.parent.filehandle
        closed = stream.closed  # that of another file of the set is only open while it is read
        try:
            stream.open()
            if not self._begins:
                return page.asarray()
            next((tile for tile, *_ in page.segments(maxworkers=1, buffersize=1) if tile is not None), None)
            return _nothing(page.shape, page.dtype)
        finally:
            if closed:
                stream.close()

    def _places(self) -> bool:
        """Whether the planes of a MetaMorph stack were taken at different places of the sample."""
        stage = np.asarray((self._file.stk_metadata or {}).get("StagePosition", []), dtype=np.float64)
        return stage.ndim == 2 and len(np.unique(np.round(stage), axis=0)) > max(1, len(stage) // 2)

    def _mapped(self, series: Any, start: int, number: int, shape: tuple[int, ...]) -> np.ndarray:
        """The pixels of one plane of a series that lies in the file in one piece."""
        kind = np.dtype(series.dtype).newbyteorder(self._file.byteorder)
        length = math.prod(shape) * kind.itemsize
        if start + (number + 1) * length > self._size:
            raise MissingPlane("missing_plane")
        if self._begins:
            return _nothing(shape, kind.newbyteorder("="))
        return np.memmap(self._path, dtype=kind, mode="r", offset=start + number * length, shape=shape)

    def close(self) -> None:
        with suppress(AttributeError):
            self._file.close()
        self._stream.close()


class _Companion(_Tiff):
    """An OME record in a file of its own, "plate.companion.ome", which names the files with the pixels."""

    def __init__(self, path: Path, folder: Path | None = None):
        from defusedxml import ElementTree
        folder = folder or path.parent
        known = _Set(ElementTree.fromstring(path.read_bytes()), path, folder, holds=False)
        if not known.found:
            raise Alone(known.absent) if known.absent else NotThisFormat("pixels_in_the_text")
        first = min(known.found)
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


def _signed(read: Read, at: dict[str, int]) -> np.ndarray:
    """Numbers with a sign, which ImageJ keeps as numbers without one and says so by an offset of 32,768."""
    return (read(at).astype(np.uint16) ^ 0x8000).view(np.int16)


def _is_whole(page: Any, size: int) -> bool:
    """Whether a TIFF of this size holds all pixels of a page. A tile of zeros may have been left out of it: then it has no place
    and no size. When no tile has a place, the list of them was cut off; and a page that would need many thousands more than it
    names has a damaged size. The library would count them all, whatever memory that takes."""
    named = len(page.dataoffsets)
    return 0 < named > math.prod(page.keyframe.chunked) - 10_000 and all(
        offset + count <= size for offset, count in zip(page.dataoffsets, page.databytecounts, strict=False))


def _page(series: Any, index: int) -> Any:
    """A page of a series, or None where the file does not have it, or ends before it."""
    try:
        return series.pages[index]
    except IndexError:
        return None


class MissingPlane(ValueError):
    """The file says that it has this plane, and does not hold it."""


# What the pixels of a TIFF mean (PhotometricInterpretation), as far as it matters here.
WHITE_IS_ZERO, RGB, TABLE, INKS, LUMINANCE = 0, 2, 3, 5, 6
JPEG = (6, 7, 34892, 33007)  # ways to pack that turn luminance into red, green and blue by themselves
LIGHT = (0.299, 0.587, 0.114)  # how bright red, green and blue look


def _colours(page: Any, count: int, read: Read, measured: bool) -> tuple[int, tuple[int, ...], bool, Read]:
    """How a plane is read so that it holds what was measured, or the red, green and blue that are seen: the number of values
    of a pixel, those of them that are used, whether the first three are red, green and blue, and the way to read them.
    ``measured``: the program that wrote the file measures the values, whatever table shows them."""
    kind, extra = int(page.photometric), [int(one) for one in page.extrasamples]
    own = count - len(extra)
    used = tuple(index for index in range(count) if index < own or extra[index - own] not in (1, 2))  # 1 and 2: how much of the pixel shows
    if kind == TABLE and count == 1 and page.colormap is not None:
        table = np.asarray(page.colormap).T
        table = (table // 257 if table.max() > 255 else table).astype(np.uint8)
        if not measured and not _is_scale(table):
            return 3, (0, 1, 2), True, lambda at: table[read(at)]
    if kind == INKS and own == 4:
        return 3, (0, 1, 2), True, lambda at: _printed(read(at))
    if kind == LUMINANCE and page.compression not in JPEG:
        raise ValueError("colours_as_luminance")  # the next reader turns them
    return count, used, kind in (RGB, LUMINANCE) and own == 3, read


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


def _is_scale(table: np.ndarray) -> bool:
    """Whether a colour table only shows the values as colours: from dark to bright or the other way round, or evenly from one
    colour to the next, as those for heat and the rainbow. Then the values are what was measured; otherwise the table holds
    the picture, as in a photograph with 256 colours of its own."""
    colours = np.asarray(table, dtype=np.float64)[:, :3]
    if len(colours) < 2:
        return False
    light = colours @ LIGHT
    steps = np.diff(light)
    if max((steps >= -1e-6).mean(), (steps <= 1e-6).mean()) >= 0.95 and light[-1] != light[0]:
        return True
    return len(colours) > 16 and bool(np.abs(colours[1:-1] - (colours[:-2] + colours[2:]) / 2).sum(axis=1).mean() < 8)


class _Raster(ImageFile):
    """PNG, JPEG and the other formats of pictures for a screen."""
    library = "pillow"

    def __init__(self, path: Path, folder: Path | None = None):
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = None  # its size is no reason to refuse a picture; the process that reads has its own limits
        with path.open("rb") as stream:
            head = stream.read(26)
            stream.seek(max(0, path.stat().st_size - 4096))
            if head.startswith(b"\x89PNG") and b"IEND" not in stream.read():
                raise CutOff("ends_before_its_first_plane")
        self._known: np.ndarray | None = None  # every frame, where Pillow does not give the values
        if head.startswith(b"\x89PNG") and head[24] == 16 and head[25] in (2, 4, 6):  # it would keep 8 of the 16 bits
            import imagecodecs
            self._known = np.asarray(imagecodecs.png_decode(path.read_bytes()))[None]
        Image.init()
        self._image = Image.open(path, formats=[one for one in Image.OPEN if one != "EPS"])  # for that it would start another program
        self._turn = ImageOps.exif_transpose
        self.format = str(self._image.format)
        frames = int(getattr(self._image, "n_frames", 1)) if self._known is None else 1
        self._mode = self._shown(path, frames)
        try:
            first = self._read({"T": 0})
        except OSError as problem:
            raise CutOff("ends_before_its_first_plane") if "truncated" in str(problem) else problem from None
        sizes = {"T": frames, "Y": first.shape[0], "X": first.shape[1], **({"S": first.shape[2]} if first.ndim == 3 else {})}
        # The last of two or four values of a pixel is how much of it shows.
        used = range({2: 1, 4: 3}.get(sizes.get("S", 1), sizes.get("S", 1)))
        self.pictures = _arranged(Picture(name="", sizes={}, dtype=first.dtype, channels=()), sizes, self._read, colours=len(used) == 3, samples=used)

    def _shown(self, path: Path, frames: int) -> str | None:
        """The form in which every frame is read. None for the one that it has: the values."""
        mode = self._image.mode
        if mode == "P":
            table = np.zeros((256, 3), dtype=np.uint8)
            given = np.asarray(self._image.getpalette("RGB") or [], dtype=np.uint8).reshape(-1, 3)
            table[:len(given)] = given
            if not _is_scale(given):
                return "RGB"
            if frames > 1:  # of a film it gives the frames behind the first one only as they look
                import imagecodecs
                self._known = imagecodecs.gif_decode(path.read_bytes(), asrgb=False)
                for number, values in enumerate(self._known):
                    self._image.seek(number)
                    if not np.array_equal(table[values], np.asarray(self._image.convert("RGB"))):  # it only holds what has changed
                        self._known = None
                        return "RGB"
            return None
        if mode in ("I", "F") or mode.startswith("I;"):
            return None
        return "L" if mode in ("L", "LA", "1") else "RGB"

    def _read(self, at: dict[str, int]) -> np.ndarray:
        if self._known is not None:
            return self._known[at.get("T", 0)]
        if at.get("T", 0) != self._image.tell():
            self._image.seek(at.get("T", 0))
        frame = self._image.convert(self._mode) if self._mode and self._image.mode != self._mode else self._image
        return np.asarray(self._turn(frame) or frame)

    def close(self) -> None:
        self._image.close()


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
        """Its answer. Without one the next file gets a new reader."""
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
            self.close()
            if not self._started:  # that is no fault of the file
                raise ReaderUnavailable("general_reader_does_not_start")
            raise ValueError("general_reader_ended")
        answer = json.loads(line)
        if "error" in answer:
            if "OutOfMemoryError" in answer["error"]:
                self.close()  # what is left of its memory is of no use
                raise OutOfRoom("memory")
            if answer["error"].startswith("EOFException") and "open" not in request:
                raise MissingPlane("missing_plane")
            raise ValueError(str(answer["error"])[:300])
        return answer

    def close(self) -> None:
        self._process.kill()
        self._process.wait()
        self._folder.cleanup()


_TURN = threading.RLock()  # whose question the general reader answers
_NUMBERS = itertools.count(1)  # of the files that it opens
_general: _GeneralReader | None = None


def general_reader() -> _GeneralReader:
    """The general reader of this process, started when the first file needs it."""
    global _general
    with _TURN:
        if _general is None or not _general.running:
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
            if short and not head.startswith((b"OLYMPUSRAWFORMAT", b"ZISRAWFILE", COMPOUND)) and head[96:] not in DELTAVISION:
                raise CutOff("ends_before_the_place_that_it_names")
        self._looped = not nikon or b"ImageMetadataLV!" in nikon
        with _TURN:
            opened = self._said = self._open()
            text = (general_reader().scratch / "record.xml").read_text(encoding="utf-8")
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
        try:
            for series, one in enumerate(opened["pictures"]):
                known = records[series] if len(records) == len(opened["pictures"]) else Picture(name="", sizes={}, dtype=np.dtype("u1"), channels=())
                self.pictures += self._pictures(series, one, known, nikon)
        except BaseException:
            self.close()
            raise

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
        if len(order) == 1 and nikon and _nikon_settings(self._path, "uiCompCount", b"ImageMetadataSeqLV|0")[1:] == [3] * (sizes["C"] // 3 or 1):
            order = [2, 1, 0]  # a colour camera, which writes blue first
        sizes["C"], sizes["S"] = sizes["C"] // len(order), len(order)
        channels = known.channels[:sizes["C"]] if len(order) == 1 or sizes["C"] > 1 else ()
        if len(self._taken) == len(channels):
            channels = tuple(replace(channel, **own) for channel, own in zip(channels, self._taken, strict=True))
        read = self._reader(series, (sizes["Y"], sizes["X"]), kind, order, folded)
        if nikon and (components := _nikon_settings(self._path, "uiComp")) not in ([], [sizes["C"] * len(order)]):
            # Behind four filters it has twelve values for a pixel, and the general reader takes them for four: stripes.
            if components != [3 * sizes["C"]] or series or sizes["Z"] * sizes["T"] > 1:
                raise ValueError("colours_do_not_fit_the_file")
            sizes["S"], read = 3, _nikon_frame(self._path)
        # An Olympus file holds the picture on which a line was drawn beside the scan of that line.
        beside = "thumbnail" if one["thumbnail"] and series else "reference" if series and self.format == "Olympus FV1000" else None
        if beside is None and len(self._said["pictures"]) > 1:
            beside = next((what for what in ("label", "macro", "overview") if re.search(rf"\b{what}\b", known.name, re.I)), None)
        return _arranged(replace(
            known, dtype=kind.newbyteorder("="), channels=channels, bits=one["bits"], series=series, beside="macro" if beside == "overview" else beside,
            files=tuple(self._said["files"][index] for index in one.get("files", ()))),
            sizes, read, colours=sizes["S"] == 3, lifetimes="H" if sizes.get("H", 1) > 1 else "")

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
        reader = general_reader()
        while len(reader.held) >= self.HELD:
            reader.ask(file=reader.held.pop(0), close=True)
        said = reader.ask(file=self._number, open=str(self._path), folder=str(self._folder), looped=self._looped)
        reader.held.append(self._number)
        return said

    def _ask(self, **request: Any) -> dict[str, Any]:
        """An answer about this file. It is opened again when it had to make room, or when the reader has ended in between."""
        if self._number not in general_reader().held and self._open()["pictures"] != self._said["pictures"]:
            raise ValueError("the_file_has_changed")
        held = general_reader().held
        held.append(held.pop(held.index(self._number)))
        return general_reader().ask(file=self._number, **request)

    def _plane(self, series: int, place: Mapping[str, int], shape: tuple[int, int], kind: np.dtype) -> np.ndarray:
        asked = {"series": series, "c": place["C"], "z": place["Z"], "t": place["T"], **({"cut": True} if self.cut else {})}
        with _TURN:
            if self._begins:
                self._ask(**asked)
                return _nothing(shape, kind.newbyteorder("="))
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
DELTAVISION = (b"\xa0\xc0", b"\xc0\xa0")  # behind the first 96 bytes


def _ends_short(path: Path) -> bool:
    """Whether a file ends before the place where it says that it does, as after a copy that stopped. Each of these formats
    has the list of its contents there, or says how long it is. One that says nothing sensible is left to its reader."""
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
        if head.startswith(HDF5):
            wide = head[13 if head[8] < 2 else 9]
            return number({0: 24, 1: 28}.get(head[8], 12) + 2 * wide, wide) > size
        if head.startswith(COMPOUND) and head[30] in (9, 12):
            return _last_sector(stream, head) >= size
        if head[96:98] in DELTAVISION:  # its head, what was set for each plane, and then the planes
            order = "<" if head[96] == 0xa0 else ">"
            width, height, planes, kind = np.frombuffer(head, f"{order}i4", 4)
            return 1024 + int(np.frombuffer(head, f"{order}i4", 1, 92)[0]) + math.prod(map(int, (width, height, planes))) * {0: 1, 2: 4, 3: 4, 4: 8}.get(int(kind), 2) > size
        if head[:4] in TIFFS:  # what its first page says stands behind the pixels in many files, sometimes without its last zero
            return _named_end(stream, head, size) > size + 1
    return False


# How many bytes a value of a TIFF has, by the number of its type.
VALUES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4, 16: 8, 17: 8, 18: 8}


def _named_end(stream: Any, head: bytes, size: int) -> int:
    """Where the last of the values ends that the first page of a TIFF names."""
    order: Any = "little" if head[:1] == b"I" else "big"
    number = lambda content: int.from_bytes(content, order)  # noqa: E731
    big = head[2:4] in (b"+\x00", b"\x00+")
    counted, tag, value = (8, 20, 8) if big else (2, 12, 4)
    stream.seek(min(number(head[8:16] if big else head[4:8]), size))
    entries = stream.read(min(number(stream.read(counted)), 4096) * tag)
    ends = [0]
    for at in range(0, len(entries) - tag + 1, tag):
        length = VALUES.get(number(entries[at + 2:at + 4]), 0) * number(entries[at + 4:at + 4 + value])
        ends.append(number(entries[at + 4 + value:at + tag]) + length if length > value else 0)
    return max(ends)


def _last_sector(stream: Any, head: bytes) -> int:
    """Where the last sector of an OLE file begins that is in use, by the tables that say what follows each of them."""
    free, sector = 0xFFFFFFFA, 1 << head[30]
    row = lambda number: np.frombuffer((part := stream.read(sector) if stream.seek((number + 1) * sector) else b"")[:len(part) // 4 * 4], "<u4")  # noqa: E731
    named, following, seen = [np.frombuffer(head, "<u4", 109, 76)], int.from_bytes(head[68:72], "little"), set[int]()
    while following < free and following not in seen and len(entries := row(following)):  # a long file has more tables than its head can name
        seen.add(following)
        named, following = [*named, entries[:-1]], int(entries[-1])
    tables = np.concatenate(named)
    tables = tables[tables < free]
    last = int(tables.max(initial=0))
    for place in range(len(tables) - 1, max(-1, len(tables) - 100), -1):
        entries = row(int(tables[place]))
        if len(used := np.flatnonzero((entries != 0xFFFFFFFF) & (entries != 0))):  # nothing follows, or nobody has written it
            last = max(last, place * sector // 4 + int(used[-1]))
            break
    return (last + 1) * sector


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
    return [{"detector": _text(camera[1]) if camera else None, **_nikon_plane(plane, number, len(planes))} for number, plane in enumerate(planes)]


def _nikon_plane(text: str, number: int, count: int) -> dict[str, Any]:
    """How one of the colours was taken, by the lines about it: "Exposure: 800 ms", or "CH1<tab>{Laser Wavelength}: 404.1<tab>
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
    return {"scanned": scanned, "gain": _number((said("Multiplier") or said("Gain")).rstrip("x ")), "light_power": light_on(lamps), "binning": _binned(said("Binning")),
            **({"exposure_ms": _positive(exposure[1], TIMES_S[exposure[2]] * 1000)} if exposure and exposure[2] in TIMES_S else {})}


def _nikon_frame(path: Path) -> Read:
    """The planes of a Nikon file with one frame: blue, green and red of each colour lie together."""
    width, height, row, values = (next(iter(_nikon_settings(path, name)), 0) for name in ("uiWidth", "uiHeight", "uiWidthBytes", "uiComp"))
    if [_nikon_settings(path, name) for name in ("eCompression", "uiBpcInMemory", "uiSequenceCount")] != [[2], [8], [1]]:
        raise ValueError("colours_do_not_fit_the_file")

    def read(at: dict[str, int]) -> np.ndarray:
        with path.open("rb") as stream:
            stream.seek(_nikon_parts(path)[b"ImageDataSeq|0!"])
            frame = np.frombuffer(_nikon_part(stream), np.uint8, height * row, 8).reshape(height, row)  # after the time
        first = 3 * at["C"]
        return frame[:, :width * values].reshape(height, width, values)[..., first:first + 3][..., ::-1]
    return read


# Files that hold little themselves: their images lie in a folder beside them, and only the general reader finds it.
BESIDE_FOLDER = {".vsi": "_{stem}_", ".oif": "{name}.files", ".mrxs": "{stem}"}


def _folder_of(path: Path) -> Path | None:
    name = BESIDE_FOLDER.get(path.suffix.lower())
    return path.parent / name.format(stem=path.stem, name=path.name) if name else None


def _around(path: Path) -> Path:
    """The folder in which a file lies with all that belongs to it: for a part of a set the one of its main file."""
    for folder in path.parents:
        for name in (folder.name.removesuffix(".files"), f"{folder.name[1:-1]}.vsi", f"{folder.name}.mrxs"):
            if name and _folder_of(owner := folder.parent / name) == folder and owner.is_file():
                return folder.parent
    return path.parent


TIFFS = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")


def _readers(path: Path) -> list[Callable[[Path, Path], ImageFile]]:
    """The readers to try, by what the file begins with. The general one is always among them, unless it would not come back."""
    with path.open("rb") as stream:
        head = stream.read(4096)
    general = [_General] if head[:4] not in TIFFS or _pages_end(path) else []
    if _folder_of(path) is not None:
        return [_Oib, *general] if path.suffix.lower() == ".oif" else [*general]
    if head.startswith(b"ZISRAWFILE"):
        return [_Czi, *general]
    if head[:4] == b"\x70\x00\x00\x00" and head[8:9] == b"\x2a":
        return [_Lif, *general]
    if head.startswith(COMPOUND):
        return [_Oib, *general]
    if head.startswith(b"OLYMPUSRAWFORMAT"):
        return [_Oir, *general]
    if head[:4] in TIFFS:
        return [_Tiff, *general]
    if b"<OME" in head or b":OME" in head:
        return [_Companion, *general]
    if head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"BM")) or head[:4] == b"RIFF" and head[8:12] == b"WEBP" or re.match(rb"P[1-6]\s", head):
        return [_Raster, *general]
    return [*general, _Raster]


def _holds_a_plane(file: ImageFile) -> bool:
    """A file may open and still hold nothing: one plane has to come out."""
    for picture in [one for one in file.pictures if not one.beside][:8] or file.pictures[:1]:
        for c, z in itertools.product(range(min(picture.sizes["C"], 4)), dict.fromkeys((0, picture.sizes["Z"] // 2))):
            with _tolerant():
                return file.opens(picture, c=c, z=z)
    return False


def _better_named(path: Path, folder: Path, file: ImageFile) -> ImageFile:
    """The file as the general reader sees it, when only that one can say what differs between its planes. When it has not
    enough room for that, the planes are there all the same, and still nobody knows what they are."""
    first = file.pictures[0]
    if not first.unnamed or isinstance(file, _General):
        return file
    with _tolerant(), suppress(OutOfRoom):
        other = _General(path, folder)
        named = other.pictures[0]
        # What it does not know either, it calls times. Red, green and blue are no axis that somebody recorded.
        known = [axis for axis in "CZT" if named.sizes[axis] > (named.samples if axis == "C" else 1)]
        if len(other.pictures) == len(file.pictures) and named.planes == first.planes and len(known) > 1 and _holds_a_plane(other):
            other.absent = tuple(sorted({*file.absent, *other.absent}))
            file.close()
            return other
        other.close()
    return file


@contextmanager
def open_images(path: Path, within: Path | None = None) -> Iterator[ImageFile]:
    """The open file, by the first reader that takes a picture out of it. ``NoPicture`` when none does.

    A file may name others by any path. They are only opened below the folder ``within``, or, without it, below the one in
    which the file lies; a file whose names lead elsewhere gives what it holds itself, and those names as ``absent``."""
    path, tried = Path(path).absolute(), dict[str, str]()  # the general reader works in a folder of its own
    within = Path(within).absolute() if within is not None else _around(path)
    folder = _folder_of(path)
    if folder is not None and not (folder.is_dir() and any(one.is_file() for one in folder.rglob("*"))):
        raise NoPicture(absent=(folder.name,), why="companions_missing")
    if not path.stat().st_size:
        raise NoPicture(why="empty")
    try:
        readers = _readers(path)
    except Endless as problem:
        raise NoPicture({"Tiff": str(problem)}, why="damaged") from None
    why, short = "damaged" if readers[:1] != [_General] or folder is not None else "unknown", _ends_short(path)
    for reader in readers:
        name = getattr(reader, "__name__", "").strip("_")
        try:
            file = reader(path, within)
        except MemoryError:
            raise
        except CutOff as problem:
            raise NoPicture({**tried, name: str(problem)}, why="cut_off") from None
        except Alone as problem:
            raise NoPicture({**tried, name: str(problem)}, problem.absent, "companions_missing") from None
        except Exception as problem:
            tried[name] = f"{type(problem).__name__}: {problem}"[:200]
            if isinstance(problem, ReaderUnavailable):
                why = "reader_missing"
            elif why == "unknown" and not re.search("UnknownFormat|UnidentifiedImage", tried[name]):
                why = "damaged"
            continue
        if not all(Path(name).resolve().is_relative_to(within.resolve()) for name in file.files):  # what no reader may have done
            file.close()
            tried[name] = "names files outside of the folder"
            continue
        if _holds_a_plane(file):
            file = _better_named(path, within, file) if _General in readers else file
            break
        file.close()
        tried[name], why = "no plane could be read", "damaged"
        if file.cut:
            raise NoPicture(tried, why="cut_off")
    else:
        raise NoPicture(tried, why="cut_off" if short and why == "damaged" else why)
    file.cut = file.cut or short
    try:
        yield file
    finally:
        file.close()
        file._kept = NOTHING_READ  # it may be the file itself, mapped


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


def write_ome_tiff(path: Path, planes: Iterable[np.ndarray], picture: Picture, dtype: np.dtype) -> None:
    """One plane of each colour, with the values given, and what the file records about them, as an OME-TIFF."""
    import tifffile
    sizes, dtype = {**picture.sizes, "Z": 1, "T": 1}, np.dtype(dtype)

    def fitting(plane: np.ndarray) -> np.ndarray:
        kept = plane.astype(dtype, copy=False)
        if not np.array_equal(kept, plane, equal_nan=dtype.kind == "f"):
            raise ValueError("values_do_not_fit_their_type")  # they would come out as others
        return kept

    tifffile.imwrite(path, map(fitting, planes), shape=(sizes["C"], sizes["Y"], sizes["X"]), dtype=dtype, photometric="minisblack", compression="zlib",
                     predictor=dtype.kind != "f", description=_document(picture, sizes, dtype), metadata=None, software="Cytellect",
                     bigtiff=math.prod(sizes[axis] for axis in "CYX") * dtype.itemsize > 2 ** 31)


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


def projected(file: ImageFile, picture: Picture, c: int, t: int = 0, heights: Iterable[int] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """The largest value along Z, and the mean, plane by plane: a stack never has to fit into memory."""
    heights = list(range(picture.sizes["Z"]) if heights is None else heights)
    largest = file.plane(picture, c=c, z=heights[0], t=t).copy()
    total = largest.astype(np.float64)
    for z in heights[1:]:
        plane = file.plane(picture, c=c, z=z, t=t)
        np.maximum(largest, plane, out=largest)
        total += plane
    return largest, total / len(heights)
