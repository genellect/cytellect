"""Any file that a researcher brings: the pictures inside, what the file records about each, and their planes.

Nothing is judged here. What a file begins with, never its name, says which reader is tried first. When one cannot read it, the
next is tried, and only when none of them can is there no picture in the file. A plane keeps the values of the file, whatever
their type. What a file does not record is None: no stain, size or setting is guessed.
"""
from __future__ import annotations

import itertools
import json
import math
import os
import queue
import re
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

from .pixel_size import plausible_size, tiff_pixel_size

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


@dataclass(frozen=True)
class Channel:
    """One colour of a picture, as the file names it."""
    name: str | None = None
    dye: str | None = None
    excitation_nm: float | None = None
    emission_nm: float | None = None
    transmitted: bool = False  # light through the sample (bright field, DIC), not fluorescence
    exposure_ms: float | None = None
    gain: float | None = None
    laser_percent: float | None = None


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
    time_step_s: float | None = None
    magnification: float | None = None
    numerical_aperture: float | None = None
    acquired: str | None = None  # date and time as the file writes them, without a time zone conversion
    colours: bool = False  # the channels are the red, green and blue of one colour picture: a colour camera, or an export
    beside: str | None = None  # what a file holds beside its images: "label", "macro", "thumbnail", "reference"
    # The axis (C, Z or T) under which planes are given whose difference the file does not say. Up to four are given as
    # colours, more along Z: nobody knows that they are heights, so they are never to be put together.
    unnamed: str = ""
    place_um: tuple[float, float] | None = None  # of the stage, along X and Y
    series: int = 0  # of the image of the file that it comes from. Pictures of one image differ in their turn alone:
    turn: Mapping[str, int] = field(default_factory=dict)  # its place along the axes that only repeat the image (FURTHER)
    made_from: str | None = None  # the picture of the file that it was computed from
    samples: int = 1  # how many channels in a row are the red, green and blue of one colour: a colour camera behind each filter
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
    read: Callable[[dict[str, int]], np.ndarray]  # a plane by its place along those axes: Y and X, then the samples of a pixel
    sizes: Mapping[str, int]
    fixed: Mapping[str, int]  # the one place that this picture has along the other axes
    samples: int  # used of a pixel, 0 when a pixel is one value
    summed: int  # length of an axis whose planes make one image together (the lifetimes of a FLIM image), or 0


# Axes that only repeat the image, by what a file calls them. Each of their places is a picture of its own.
FURTHER = {"A": "angle", "P": "phase", "R": "position", "M": "tile", "V": "view", "I": "illumination", "L": "exposure", "B": "block", "H": "phase"}


def _arranged(picture: Picture, sizes: Mapping[str, int], read: Callable[[dict[str, int]], np.ndarray], *, alpha: bool = False,
              lifetimes: str = "") -> list[Picture]:
    """The pictures of one series of a file, whatever axes it has. Wavelengths (E) and the samples of a pixel (S) are channels,
    and of every further axis each place is a picture."""
    sizes = {axis: int(length) for axis, length in sizes.items()}
    samples = sizes.get("S", 1)
    colours = samples in (3, 4) and len(picture.channels) < 2
    # The last sample of two or four is how much of the pixel shows.
    used = 3 if colours else max(1, samples - 1) if alpha else samples
    waves, own = sizes.get("E", 1), sizes.get("C", 1)
    given = (picture.channels + (Channel(),) * own)[:own]
    channels = tuple(_named(channel, colours, wave if waves > 1 else None, sample if used > 1 else None)
                     for channel in given for wave in range(waves) for sample in range(used))
    kept = {axis: sizes.get(axis, 1) for axis in "ZTYX"}
    # A step belongs to a stack, and one of a millimetre or a picometre was never set.
    picture = replace(picture, z_step_um=picture.z_step_um if kept["Z"] > 1 and 1e-3 <= (picture.z_step_um or 0) < 1e3 else None,
                      time_step_s=picture.time_step_s if kept["T"] > 1 else None)
    further = [axis for axis, length in sizes.items() if length > 1 and axis not in "CEZTYXS" and axis not in lifetimes]
    found = []
    for places in itertools.product(*(range(sizes[axis]) for axis in further)):
        named = ", ".join(f"{FURTHER.get(axis, axis.lower())} {place + 1}" for axis, place in zip(further, places, strict=True))
        found.append(replace(
            picture, name=" ".join(filter(None, (picture.name, named and f"({named})"))), sizes={"C": len(channels), **kept}, channels=channels,
            colours=colours, samples=used if used == 3 else 1, turn=dict(zip(further, places, strict=True)),
            where=_Places(read, sizes, dict(zip(further, places, strict=True)), used if samples > 1 else 0,
                          sizes.get(lifetimes, 0) if lifetimes else 0)))
    return found


def _named(channel: Channel, colours: bool, wave: int | None, sample: int | None) -> Channel:
    parts = [channel.name, None if wave is None else str(wave + 1), None if sample is None else RED_GREEN_BLUE[sample] if colours else str(sample + 1)]
    return channel if wave is None and sample is None else replace(channel, name=" ".join(filter(None, parts)))


class ImageFile:
    """An open file. ``pictures`` lists all of them."""
    format = ""
    pictures: list[Picture]
    files: tuple[str, ...] = ()  # the further files that were read with it
    cut = False  # whether the file ends before all of its planes do
    absent: tuple[str, ...] = ()  # files or folders that belong to it, by the names it gives them, and do not lie beside it

    _kept: tuple[Any, dict[str, int], Any] = (None, {}, None)  # the pixels that were read last: the colours of a pixel lie together

    def plane(self, picture: Picture, *, c: int = 0, z: int = 0, t: int = 0) -> np.ndarray:
        """One plane with the values of the file. It is not to be written to."""
        for axis, index in zip("CZT", (c, z, t), strict=True):
            if not 0 <= index < picture.sizes[axis]:
                raise IndexError(axis)
        places: _Places = picture.where
        used = max(places.samples, 1)
        c, sample = divmod(c, used)
        c, wave = divmod(c, places.sizes.get("E", 1))
        at = {**places.fixed, "C": c, "Z": z, "T": t, "E": wave}
        at = {axis: index for axis, index in at.items() if axis in places.sizes}
        plane: np.ndarray
        if places.summed:
            plane = np.add.reduce([np.asarray(places.read({**at, "H": index}), dtype=np.uint32) for index in range(places.summed)])
        elif self._kept[0] is places.read and self._kept[1] == at:
            plane = self._kept[2]
        else:
            plane = np.asarray(places.read(at))
            self._kept = (places.read, at, plane)
        if plane.ndim == 3 and places.sizes.get("S", 1) == plane.shape[-1]:
            plane = plane[..., sample]
        if plane.shape != (picture.sizes["Y"], picture.sizes["X"]):
            raise ValueError("plane_does_not_match_its_record")
        return plane.astype(np.uint8 if plane.dtype == bool else plane.dtype.newbyteorder("="), copy=False)

    def close(self) -> None:
        raise NotImplementedError


LENGTHS_UM = {"µm": 1.0, "\u03bcm": 1.0, "um": 1.0, "nm": 1e-3, "pm": 1e-6, "\u212b": 1e-4, "\u00c5": 1e-4, "mm": 1e3, "cm": 1e4, "m": 1e6}
TIMES_S = {"s": 1.0, "ms": 1e-3, "µs": 1e-6, "\u03bcs": 1e-6, "ns": 1e-9, "min": 60.0, "h": 3600.0, "d": 86400.0}


def _measure(node: Any, name: str, units: Mapping[str, float], usual: str) -> float | None:
    """A positive number of an OME record in the unit that is used here."""
    factor = units.get(node.get(f"{name}Unit", usual))
    return _positive(node.get(name), factor) if factor is not None else None


def _placed(node: Any, name: str) -> float | None:
    """A place of the stage. Its unit is often left as "reference frame": then two places are the same or not, and no more."""
    number = _number(node.get(name))
    return number * LENGTHS_UM.get(node.get(f"{name}Unit", "µm"), 1.0) if number is not None else None


def _ome_records(xml: str) -> list[Picture]:
    """What an OME record says about each of its images. Their sizes and types come from the reader of the planes."""
    from defusedxml import ElementTree
    root, records = ElementTree.fromstring(xml), []

    def inside(node: Any, name: str) -> list[Any]:
        return [child for child in node if child.tag.rsplit("}", 1)[-1] == name]

    lenses = {node.get("ID"): node for instrument in inside(root, "Instrument") for node in inside(instrument, "Objective")}
    for image in inside(root, "Image"):
        pixels = next(iter(inside(image, "Pixels")), None)
        if pixels is None:
            continue
        lens = lenses.get(next((node.get("ID") for name in ("ObjectiveSettings", "ObjectiveRef") for node in inside(image, name)), None))
        exposures = {int(plane.get("TheC", 0)): _measure(plane, "ExposureTime", TIMES_S, "s") for plane in inside(pixels, "Plane")
                     if plane.get("TheZ", "0") == "0" and plane.get("TheT", "0") == "0"}
        moment = next((node.text for name in ("AcquisitionDate", "CreationDate") for node in inside(image, name)), None)
        stage = next((_pair(_placed(plane, "PositionX"), _placed(plane, "PositionY")) for plane in inside(pixels, "Plane") if plane.get("PositionX")), None)
        # The first schemas described the colours beside the pixels, in LogicalChannel.
        nodes = inside(pixels, "Channel") or inside(image, "LogicalChannel")
        channels = tuple(_ome_channel(node, exposures.get(index), inside) for index, node in enumerate(nodes))
        old = {axis: _positive(image.get(f"PixelSize{axis}")) for axis in "XY"}
        records.append(Picture(
            name=_text(image.get("Name")) or "", sizes={}, dtype=np.dtype("u1"), channels=channels, bits=int(_positive(pixels.get("SignificantBits")) or 0) or None,
            pixel_size_um=plausible_size(*(_measure(pixels, f"PhysicalSize{axis}", LENGTHS_UM, "µm") or old[axis] for axis in "XY")),
            z_step_um=_measure(pixels, "PhysicalSizeZ", LENGTHS_UM, "µm"), time_step_s=_measure(pixels, "TimeIncrement", TIMES_S, "s"), place_um=stage,
            magnification=_positive(lens.get("NominalMagnification")) if lens is not None else None,
            numerical_aperture=_positive(lens.get("LensNA")) if lens is not None else None, acquired=_moment(moment)))
    return records


def _ome_channel(node: Any, exposure_s: float | None, inside: Callable[[Any, str], list[Any]]) -> Channel:
    light = " ".join(node.get(name) or "" for name in ("ContrastMethod", "AcquisitionMode", "IlluminationType", "Name"))
    detector = next(iter(inside(node, "DetectorSettings")), None)
    laser = next((_number(one.get("Attenuation")) for one in inside(node, "LightSourceSettings") if one.get("Attenuation")), None)
    return Channel(
        name=_text(node.get("Name")), dye=_text(node.get("Fluor")), excitation_nm=_measure(node, "ExcitationWavelength", {**LENGTHS_UM, "nm": 1.0}, "nm"),
        emission_nm=_measure(node, "EmissionWavelength", {**LENGTHS_UM, "nm": 1.0}, "nm"),
        transmitted=bool(re.search(r"Bright ?field|\bDIC\b|Phase|Transmitted|\bTL\b|\bBF\b", light, re.I)),
        exposure_ms=exposure_s * 1000 if exposure_s is not None else None,
        gain=_number(detector.get("Gain") or detector.get("Voltage")) if detector is not None else None,
        laser_percent=_positive(1 - laser, 100) if laser is not None and 0 <= laser < 1 else None)


class _Czi(ImageFile):
    format = "CZI"

    def __init__(self, path: Path):
        from czifile import CziFile
        self._file = CziFile(path)
        self.cut = self._ends_early(path.stat().st_size)
        document = self._file.metadata(asdict=True)
        record = document.get("ImageDocument", {}).get("Metadata", {}) if isinstance(document, Mapping) else {}
        image = record.get("Information", {}).get("Image", {}) or {}
        settings = [node for node in _nodes(image.get("Dimensions", {}).get("Channels", {}), "Channel") if isinstance(node, Mapping)]
        places = self._places(image)
        # The parts of a recording that was too large for one file: "x.czi", "x(1).czi", "x(2).czi".
        tiles = int(_positive(image.get("SizeM")) or 1)
        parts = 0 if self.cut else tiles - len({entry.mosaic_index for entry in self._file.filtered_subblock_directory})
        self.absent = tuple(name for number in range(1, parts + 1) if not (path.parent / (name := f"{path.stem}({number}).czi")).is_file())
        self.pictures = []
        for series, (key, scene) in enumerate(self._file.scenes.items()):
            size, scale = scene.mpp, scene.coord_scales
            channels = tuple(self._channel(name, more, next((node for node in settings if node.get("Name") == name), {}))
                             for name, more in scene.channels.items())
            objective = scene.objective or {}
            self.pictures += _arranged(Picture(
                name=_text(scene.name) or "", sizes={}, dtype=np.dtype(scene.dtype).newbyteorder("="), channels=channels, series=series,
                place_um=places.get(key), bits=int(_positive(image.get("ComponentBitCount")) or 0) or None,
                pixel_size_um=_pair(_positive(size[0]), _positive(size[1])) if size else None,
                z_step_um=_positive(abs(scale["Z"]), METRES_TO_UM) if "Z" in scale and scene.coord_units.get("Z") == "meter" else None,
                time_step_s=_positive(scale.get("T")) if scene.coord_units.get("T") == "second" else None,
                magnification=_positive(objective.get("NominalMagnification")), numerical_aperture=_positive(objective.get("LensNA")),
                acquired=_moment(image.get("AcquisitionDateAndTime")) or _moment(_first(record.get("Information", {}).get("Document"), "CreationDate")),
            ), scene.sizes, self._reader(scene, tiles if self.cut and len(self._file.scenes) == 1 else 0))

    def _ends_early(self, size: int) -> bool:
        """Whether the file was cut off, as when a copy over the network stopped. What it still holds whole is listed again:
        the library would fill the rest with zeros."""
        from czifile import CziSegment
        header = self._file.header
        ends = lambda entry: (part := CziSegment(self._file, entry.file_position)).data_offset + part.allocated_size  # noqa: E731
        if header.directory_position < size and all(entry.file_position < size for entry in self._file.subblock_directory):
            last = max(self._file.subblock_directory, key=lambda entry: entry.file_position, default=None)
            if last is None or ends(last) <= size:
                return False
        header.directory_position = header.directory_position if header.directory_position < size else 0
        header.metadata_position = header.metadata_position if header.metadata_position < size else 0
        whole = tuple(entry for entry in self._file.subblock_directory if entry.file_position < size and ends(entry) <= size)
        vars(self._file).update(subblock_directory=whole)
        vars(self._file).pop("filtered_subblock_directory", None)
        if not whole:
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

    @staticmethod
    def _channel(name: str, more: Mapping[str, Any], setting: Mapping[str, Any]) -> Channel:
        contrast = f"{more.get('ContrastMethod')} {more.get('AcquisitionMode')} {setting.get('IlluminationType')}"
        # A confocal microscope writes "Other" for the detector behind the sample, which has no dye and no emission.
        behind = more.get("ContrastMethod") == "Other" and not more.get("Fluor") and not more.get("EmissionWavelength")
        exposure = _positive(setting.get("ExposureTime"), 1e-6)  # nanoseconds
        kept = _number(_first(setting.get("LightSourcesSettings"), "Attenuation"))
        return Channel(name=_text(name), dye=_text(more.get("DyeName") or more.get("Fluor")), excitation_nm=_positive(more.get("ExcitationWavelength")),
                       emission_nm=_positive(more.get("EmissionWavelength")),
                       transmitted=behind or bool(re.search(r"Bright ?field|DIC|Phase|Transmitted", contrast, re.I)), exposure_ms=exposure,
                       gain=_number(_first(setting.get("DetectorSettings"), "Voltage", "Gain")),
                       laser_percent=_positive(1 - kept, 100) if kept is not None else None)

    def _reader(self, scene: Any, tiles: int) -> Callable[[dict[str, int]], np.ndarray]:
        first = dict(zip(scene.dims, scene.start, strict=True))  # a selection names the numbers of the file, not the place in the picture
        # A plane of a file that was cut off may lack some of its tiles. They would come out black.
        tiles = max(tiles, len({entry.mosaic_index for entry in scene.directory_entries})) if self.cut else 0

        def read(at: dict[str, int]) -> np.ndarray:
            try:
                plane = scene(**{axis: first[axis] + index for axis, index in at.items() if axis in first})
                if tiles and len({entry.mosaic_index for entry in plane.directory_entries}) < tiles:
                    raise MissingPlane("missing_tiles")
                return plane.asarray()
            except ValueError as problem:
                raise MissingPlane("missing_plane") if "no subblocks" in str(problem) else problem from None
        return read

    def close(self) -> None:
        self._file.close()


class _Lif(ImageFile):
    format = "LIF"

    def __init__(self, path: Path):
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
                recorded = [Channel()] * len(described)
            channels = tuple(self._channel(name, node, more) for name, node, more in zip(names, described, recorded, strict=False))
            if sizes.get("S", 1) == len(described) > 1:  # they describe the red, green and blue of each pixel
                channels = ()
            step = {axis: self._step(coords.get(axis)) for axis in "XYZT"}
            above, own = [], str(image.path)  # what stands above a picture in the tree of the file: a folder, or a picture
            while "/" in own:
                own = own.rpartition("/")[0]
                above.append(own)
            settings = attrs.get("HardwareSetting") or attrs.get("HardwareSettingList")
            picture = Picture(
                name=" / ".join(str(image.path).split("/")), sizes={}, dtype=np.dtype(image.dtype).newbyteorder("="), series=series,
                place_um=self._place(image.xml_element), made_from=next((one.replace("/", " / ") for one in above if one in paths), None),
                channels=channels, bits=max((int(_positive(node.get("Resolution")) or 0) for node in described), default=0) or None,
                pixel_size_um=_pair(_positive(step["X"], METRES_TO_UM), _positive(step["Y"], METRES_TO_UM)),
                z_step_um=_positive(abs(step["Z"] or 0), METRES_TO_UM), time_step_s=_positive(step["T"]),
                magnification=_positive(_first(settings, "Magnification")), numerical_aperture=_positive(_first(settings, "NumericalAperture")),
                acquired=_moment(next(iter(image.timestamps if image.timestamps is not None else ()), None)))
            self.pictures += _arranged(picture, sizes, self._reader(image), lifetimes="H" if isinstance(image, LifFlimImage) else "")

    @staticmethod
    def _place(image: Any) -> tuple[float, float] | None:
        """Where the stage stood, in the words of the newer files or of the older ones."""
        for node in image.iter():
            if "StagePosX" in node.attrib:
                return _pair(_number(node.get("StagePosX")), _number(node.get("StagePosY")), METRES_TO_UM)
        found = {node.get("Attribute"): _number(node.get("Variant")) for node in image.iter("FilterSettingRecord") if node.get("ClassName") == "CXYZStage"}
        return _pair(found.get("XPos"), found.get("YPos"), METRES_TO_UM)

    @staticmethod
    def _recorded(image: Any) -> list[Channel]:
        """The colours in the order in which the microscope took them: each step of a scan, and in it each detector that was on."""
        found = []
        for settings in (node for node in image.findall("./Data/Image/Attachment") if str(node.get("Name")).startswith("HardwareSetting")):
            steps = settings.findall(".//LDM_Block_Sequential_List/ATLConfocalSettingDefinition") or settings.findall(".//ATLConfocalSettingDefinition")[:1]
            for step in steps:
                bands = {band.get("Channel"): band for band in step.iter("MultiBand")}
                detectors = [node for node in step.iter("Detector") if node.get("IsActive") == "1"]
                detectors.sort(key=lambda node: int(node.get("Channel") or 0))
                lines = sorted({line for node in step.iter("LaserLineSetting") if _positive(node.get("IntensityDev")) and (line := _positive(node.get("LaserLine")))})
                for index, detector in enumerate(detectors):
                    line = lines[index] if len(lines) == len(detectors) else None
                    dye = _text(bands[detector.get("Channel")].get("DyeName")) if detector.get("Channel") in bands else None
                    number = re.search(r"\b[4-7]\d\d\b", dye or "")
                    # The name is what somebody chose once. "ALEXA 488" stays in the settings when the laser is changed to 561 nm.
                    if number and lines and min(abs(int(number[0]) - other) for other in lines) > 60:
                        dye = None
                    found.append(Channel(dye=dye and dye.removeprefix("Leica/"), excitation_nm=line, gain=_number(detector.get("Gain")),
                                         transmitted=detector.get("Channel") == "100" or "trans" in str(detector.get("Name")).lower()))
        return found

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
    def _reader(image: Any) -> Callable[[dict[str, int]], np.ndarray]:
        return lambda at: image.frame(**{axis: at["E" if axis in "\u03bb\u039b" else axis] for axis in image.sizes if axis not in "YXS"})

    def close(self) -> None:
        self._file.close()


class _Oib(ImageFile):
    """The files of FV1000: one file (OIB), or a text file and a folder of the same name (OIF)."""

    def __init__(self, path: Path):
        from oiffile import OifFile
        self._file, self._last, self.pictures = OifFile(path), ("", np.empty(0)), []
        folder = _folder_of(path)
        self.format, self.files = ("OIF", tuple(sorted(str(one) for one in folder.rglob("*") if one.is_file()))) if folder else ("OIB", ())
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

        def read(at: dict[str, int]) -> np.ndarray:
            page = self._read(files[tuple(at.get(axis, 0) for axis in series.axes)])
            return page if rows == "Y" else page[at.get(rows, 0)][None]

        return _arranged(Picture(
            name=_text(str(main.get("File Info", {}).get("DataName", "")).removesuffix(".oif").removesuffix(".oib")) or path.stem, sizes={},
            dtype=np.dtype(first.dtype).newbyteorder("="),
            channels=tuple(self._channel(main[key]) for key in sorted((key for key in main if re.fullmatch(r"Channel \d+ Parameters", key)),
                                                                     key=lambda key: int(key.split()[1]))),
            bits=int(_positive(reference.get("ValidBitCounts")) or 0) or None, series=number, beside=beside,
            pixel_size_um=_pair(_positive(reference.get("WidthConvertValue")) if reference.get("WidthUnit") in micro else None,
                                _positive(reference.get("HeightConvertValue")) if reference.get("HeightUnit") in micro else None),
            z_step_um=_positive(step["Z"].get("Interval"), 1e-3) if step["Z"].get("AxisCode") == "Z" else None,
            time_step_s=_positive(step["T"].get("Interval"), 1e-3) if step["T"].get("AxisCode") == "T" else None,
            magnification=_positive(common.get("Magnification")), numerical_aperture=_positive(common.get("ObjectiveLens NAValue")),
            acquired=_moment(common.get("ImageCaputreDate"))), sizes, read)

    @staticmethod
    def _channel(more: Mapping[str, Any]) -> Channel:
        name = _text(more.get("CH Name"))
        dye = _text(more.get("DyeName"))
        return Channel(name=name, dye=None if dye == "None" else dye, excitation_nm=_positive(more.get("ExcitationWavelength")),
                       emission_nm=_positive(more.get("EmissionWavelength")), transmitted=bool(name and name.upper().startswith("TD")),
                       gain=_number(more.get("AnalogPMTVoltage")))

    def _read(self, name: str) -> np.ndarray:
        import tifffile
        if self._last[0] != name:
            with self._file.open_file(name) as stream, tifffile.TiffFile(stream) as tif:
                self._last = name, tif.pages[0].asarray()
        return self._last[1]

    def close(self) -> None:
        self._file.close()


class _Oir(ImageFile):
    format = "OIR"

    def __init__(self, path: Path):
        from oirfile import OirFile
        self._file, self._pixels = OirFile(path), np.empty(0)
        scale, unit = self._file.coord_scales, self._file.coord_units
        size = [_positive(scale.get(axis)) if unit.get(axis) == "micrometer" else None for axis in "XYZ"]
        names = [str(name) for name in self._file.coords.get("C", ())]
        known = {channel.name: channel for channel in reversed(self._file.channels)}
        chosen, dyes = [known.get(name) for name in names] if names else list(self._file.channels[:1]), self._dyes(self._file.xml_metadata)
        self.pictures = _arranged(Picture(
            name=path.stem, sizes={}, dtype=np.dtype(self._file.dtype).newbyteorder("="),
            channels=tuple(replace(dyes.get(channel.id, Channel()), name=_text(channel.name), transmitted=str(channel.name).upper().startswith("TD"))
                           if channel else Channel() for channel in chosen),
            bits=self._file.bitspersample or None, pixel_size_um=_pair(size[0], size[1]), z_step_um=size[2],
            time_step_s=_positive(scale.get("T")) if unit.get("T") == "second" else None, acquired=_moment(self._file.datetime)),
            {"E" if axis == "L" else axis: length for axis, length in self._file.sizes.items()}, self._at)

    @classmethod
    def _dyes(cls, record: Any) -> dict[str, Channel]:
        """The dye of each colour, by the number of the colour: each has a text of its own in the file."""
        if isinstance(record, (Mapping, list, tuple)):
            return {key: dye for one in (record.values() if isinstance(record, Mapping) else record) for key, dye in cls._dyes(one).items()}
        text = record.decode("utf-8", "replace") if isinstance(record, bytes) else str(record)
        key = re.search(r'xsi:type="lsmimage:NormalChannel"[^>]*\bid="([^"]+)"', text[:2000])
        if not key:
            return {}
        said = {name: found[1] for name in ("dyeName", "excitationWavelength", "emissionWavelength") if (found := re.search(rf":{name}>([^<]*)<", text))}
        return {key[1]: Channel(dye=_text(said.get("dyeName")), excitation_nm=_positive(said.get("excitationWavelength")),
                                emission_nm=_positive(said.get("emissionWavelength")))}

    def _at(self, at: dict[str, int]) -> np.ndarray:
        if not self._pixels.size:
            self._pixels = self._file.asarray()
        return self._pixels[tuple(at.get("E" if axis == "L" else axis, slice(None)) for axis in self._file.sizes)]

    def close(self) -> None:
        self._file.close()


class _Tiff(ImageFile):
    """TIFF and all that is built on it: OME, ImageJ, MetaMorph, LSM, the slide scanners."""
    format = "TIFF"
    # What a slide scanner stores beside the slide, by the name that the library gives it.
    BESIDE = {"thumbnail": "thumbnail", "label": "label", "macro": "macro", "overview": "macro"}
    SCANNERS = ("svs", "ndpi", "scn", "bif", "philips", "qpi", "indica")

    def __init__(self, path: Path):
        import tifffile
        with path.open("rb") as stream:
            head = stream.read(16)
        order: Any = "little" if head[:1] == b"I" else "big"
        if int.from_bytes(head[8:] if head[2:4] in (b"+\x00", b"\x00+") else head[4:8], order) >= path.stat().st_size:
            raise CutOff("ends_before_its_first_plane")
        self._file = tifffile.TiffFile(path, _multifile=self._others_beside(path))
        try:
            series = self._file.series
            whole = sum(len(one.pages) for one in series) >= len(self._file.pages) or not self._file.is_shaped
        except Exception:
            whole = False
        if not whole:  # the record does not fit the pages: the pages alone are read
            self._file.close()
            self._file = tifffile.TiffFile(path, _multifile=False, is_ome=False, is_imagej=False, is_shaped=False)
            series = self._file.series
        self.format = "LSM" if self._file.is_lsm else "OME-TIFF" if self._file.is_ome else "TIFF"
        self.files, self.absent = self._set(path, series)
        self.cut = self._ends_early()
        self.pictures = []
        records = self._records(len(series))
        for index, (one, record) in enumerate(zip(series, records, strict=True)):
            if any(_page(one, place) is not None for place in range(len(one.pages))):
                self.pictures += self._pictures(one, replace(record, series=index), path)

    @staticmethod
    def _others_beside(path: Path) -> bool:
        """Whether an OME file may name the other files of its set: only by plain names, which lie in the same folder."""
        with path.open("rb") as stream:
            names = re.findall(rb'FileName="([^"]*)"', stream.read(4 * 1024 * 1024))
        return not any(b"/" in name or b"\\" in name or name.startswith(b".") for name in names)

    def _set(self, path: Path, series: Sequence[Any]) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """The other files of the OME set that this one names: those that lie beside it and were read with it, and the names
        of those that do not."""
        from html import unescape
        text = str(self._file.pages.first.description) if self._file.is_ome else ""
        # A file keeps the name that it had when it was written. One that names only itself is no set.
        own = {unescape(name) for name in re.findall(r'FileName="([^"]+)"', text)}
        index = {unescape(name) for name in re.findall(r'MetadataFile="([^"]+)"', text)}
        named = {Path(name.replace("\\", "/")).name: name for name in (own if len(own) > 1 else set()) | index}
        beside = {name for name in named if (path.parent / name).is_file()}
        complete = "BinaryOnly" not in text and all(_page(one, place) is not None for one in series for place in range(len(one.pages)))
        read = {str(path.parent / name) for name in beside} if self._file._multifile else set()
        return tuple(sorted(read - {str(path)})), () if complete else tuple(sorted(named[name] for name in named.keys() - beside))

    def _ends_early(self) -> bool:
        """Whether the file was cut off, as when a copy over the network stopped: a page, or the list of them, lies behind its
        end. The library would fill a plane with zeros."""
        pages, stream = self._file.pages, self._file.filehandle
        if not _whole(pages.first):
            raise CutOff("ends_before_its_first_plane")
        try:
            last = pages[len(pages) - 1]
            stream.seek(pages.next_page_offset or 0)
            following = int.from_bytes(stream.read(self._file.tiff.offsetsize), "little" if self._file.byteorder == "<" else "big")
            return following >= stream.size or not _whole(last)
        except Exception:
            return True

    def _records(self, count: int) -> list[Picture]:
        if self._file.is_lsm:
            return [self._lsm()] * count
        if self._file.is_ome and self._file.ome_metadata:
            with suppress(Exception):
                records = _ome_records(self._file.ome_metadata)
                if len(records) == count:
                    return records
        empty = Picture(name="", sizes={}, dtype=np.dtype("u1"), channels=())
        size = tiff_pixel_size(self._file)
        if size:
            empty = replace(empty, pixel_size_um=(size["pixel_size_x_um"], size["pixel_size_y_um"]))
        if self._file.is_imagej:
            return [self._imagej(empty)] * count
        if self._file.is_metaseries:
            return [self._metaseries(empty)] * count
        if self._file.is_stk:
            return [self._metamorph(empty)] * count
        return [empty] * count

    def _imagej(self, picture: Picture) -> Picture:
        record = self._file.imagej_metadata or {}
        unit = LENGTHS_UM.get(str(record.get("unit", "")).replace("\\u00B5", "µ").replace("micron", "µm").replace("µms", "µm"))
        labels, channels = [str(label or "") for label in record.get("Labels", [])], int(record.get("channels", 1) or 1)
        # Every plane has a label, the colours in the fastest turn. A name is what one colour has at every height and time.
        names = [set(labels[index::channels]) for index in range(channels)] if channels > 1 and len(labels) >= channels else []
        # What the Bio-Formats importer of Fiji writes there is a count and the name of the file: "c:1/2 - cells.nd2 (series 1)".
        known = [label if len(name) == 1 and not re.match(r"[czt]:\d+/\d+", label := next(iter(name))) else "" for name in names]
        return replace(
            picture, channels=tuple(Channel(name=_text(name)) for name in known) if len(set(known) - {""}) == len(known) else (),
            z_step_um=_positive(record.get("spacing"), unit) if unit else None,
            time_step_s=_positive(record.get("finterval")) or (1 / fps if (fps := _positive(record.get("fps"))) else None))

    def _metaseries(self, picture: Picture) -> Picture:
        record = self._file.metaseries_metadata or {}
        plane = record.get("PlaneInfo", {}) or {}
        exposure = re.search(r"Exposure:\s*([\d.,]+)\s*(m?s)\b", str(plane.get("Description") or record.get("Description") or ""))
        channel = Channel(name=_text(plane.get("_IllumSetting_") or plane.get("image-name")), emission_nm=_positive(plane.get("wavelength")),
                          exposure_ms=_positive(exposure[1], 1.0 if exposure[2] == "ms" else 1000.0) if exposure else None)
        return replace(picture, channels=(channel,), magnification=_positive(plane.get("_MagSetting_")) or None,
                       numerical_aperture=_positive(plane.get("_MagNA_")) or None, acquired=_moment(plane.get("acquisition-time-local")),
                       place_um=_pair(_number(plane.get("stage-position-x")), _number(plane.get("stage-position-y"))))

    def _metamorph(self, picture: Picture) -> Picture:
        """The record of the older files of MetaMorph: what it says about the first plane holds for all."""
        record = self._file.stk_metadata or {}
        said = [one for one in record.get("PlaneProperty") or [] if isinstance(one, Mapping)]
        plane = {one.get("name"): one.get("value") for one in reversed(said)}
        exposure = re.search(r"Exposure:\s*([\d.,]+)\s*(m?s)\b", str(self._file.pages.first.description or ""))
        stage, light = np.asarray(record.get("StagePosition", []), dtype=np.float64), _number(record.get("wavelength"))
        channel = Channel(name=_text(plane.get("_IllumSetting_")) or _text(record.get("Name")), emission_nm=light if light and 300 < light < 900 else None,
                          exposure_ms=_positive(exposure[1], 1.0 if exposure[2] == "ms" else 1000.0) if exposure else None)
        return replace(picture, channels=(channel,), magnification=_positive(plane.get("_MagSetting_")), numerical_aperture=_positive(plane.get("_MagNA_")),
                       acquired=_moment(record.get("CreateTime")), place_um=(float(stage[0, 0]), float(stage[0, 1])) if stage.shape == (1, 2) else None)

    def _lsm(self) -> Picture:
        record = self._file.lsm_metadata or {}
        scan = record.get("ScanInformation", {}) or {}
        names, colours = (record.get("ChannelColors") or {}).get("ColorNames", []), dict[str, Channel]()
        for number, track in enumerate(scan.get("Tracks", []), 1):
            lines = [line for one in track.get("IlluminationChannels", []) if (line := _positive(one.get("Wavelength")))]
            for one in track.get("DetectionChannels", []) if track.get("Acquire", 1) else []:
                if one.get("Acquire", 1):
                    name = str(one.get("ChannelName") or one.get("Name"))
                    colour = Channel(dye=_text(one.get("DyeName")), excitation_nm=lines[0] if len(lines) == 1 else None)
                    # Two tracks may use one detector: then the names of the colours count the tracks, "Ch2-T1" and "Ch2-T2".
                    colours |= {name: colour, f"{name}-T{number}": colour}
        x, y, z = (_positive(record.get(f"VoxelSize{axis}"), METRES_TO_UM) for axis in "XYZ")
        return Picture(name=_text(scan.get("Name")) or "", sizes={}, dtype=np.dtype("u1"),
                       channels=tuple(replace(colours.get(str(name), Channel()), name=_text(name)) for name in names),
                       pixel_size_um=_pair(x, y), z_step_um=z, time_step_s=_positive(record.get("TimeIntervall")))

    def _pictures(self, series: Any, record: Picture, path: Path) -> list[Picture]:
        axes, shape = str(series.axes), tuple(int(length) for length in series.shape)
        # Axes without a name, and a second one of the same name, are counted together as one.
        loose = [index for index, axis in enumerate(axes) if axis in "QI" or axes.index(axis) < index]
        sizes = {axis: length for index, (axis, length) in enumerate(zip(axes, shape, strict=True)) if index not in loose}
        turns = tuple(shape[index] for index in loose)
        if loose:
            sizes["Q"] = math.prod(turns)
        if str(series.kind) == "stk" and "T" in sizes and self._places():
            axes, sizes = axes.replace("T", "R"), {"R" if axis == "T" else axis: length for axis, length in sizes.items()}
        whole = self._mapped(series, path)

        def read(at: dict[str, int]) -> np.ndarray:
            turned = dict(zip(loose, np.unravel_index(at.get("Q", 0), turns), strict=True)) if loose else {}
            place = [int(turned[index]) if index in turned else slice(None) if axis in "YXS" else at.get(axis, 0) for index, axis in enumerate(axes)]
            if whole is not None:
                plane, names = whole[tuple(place)], axes
            else:
                inner = series.keyframe.ndim
                outer = [turn if isinstance(turn, int) else 0 for turn in place[:-inner]]
                page = _page(series, int(np.ravel_multi_index(outer, shape[:-inner])) if outer else 0)
                if page is None or not _whole(page):
                    raise MissingPlane("missing_plane")
                plane, names = page.asarray()[tuple(place[-inner:])], axes[-inner:]
            return np.moveaxis(plane, 0, -1) if plane.ndim == 3 and "S" in names and names.index("S") < names.index("Y") else plane

        kind = str(series.kind).lower()
        beside = (self.BESIDE.get(str(series.name).lower()) if kind in self.SCANNERS
                  else "thumbnail" if self._file.is_lsm and series is not self._file.series[0] else None)
        if kind in self.SCANNERS and record.pixel_size_um is None and series.mpp:
            record = replace(record, pixel_size_um=_pair(_positive(series.mpp[0]), _positive(series.mpp[1])))
        page = series.keyframe
        picture = replace(record, name=record.name or ("" if series.name in (None, "", "Generic", "uniform") else _text(series.name) or ""), dtype=np.dtype(series.dtype), beside=beside,
                          bits=record.bits or None)
        if loose:
            axis = next((free for free in ("CZT" if sizes["Q"] < 5 else "ZTC") if free not in sizes), None)
            if axis:
                sizes, inner_read = {axis: sizes.pop("Q"), **sizes}, read
                read = lambda at: inner_read({**at, "Q": at.get(axis, 0)})  # noqa: E731
                picture = replace(picture, unnamed=axis, channels=picture.channels if axis != "C" else ())
        elif sizes.get("S", 1) == 1 and page.photometric == 3 and page.colormap is not None and not _is_scale(np.asarray(page.colormap).T):
            table, flat = np.asarray(page.colormap).T, read
            table = (table // 257 if table.max() > 255 else table).astype(np.uint8)
            read = lambda at: table[flat(at)]  # noqa: E731
            sizes = {**sizes, "S": 3}
        elif kind == "imagej" and sizes.get("Z", 1) > 1:
            # ImageJ calls the planes of any stack slices, also the times of a film. A stack of heights has a distance.
            known = self._file.imagej_metadata or {}
            picture = replace(picture, unnamed="" if "spacing" in known or known.get("hyperstack") else "Z")
        return _arranged(picture, sizes, read, alpha=bool(page.extrasamples))

    def _places(self) -> bool:
        """Whether the planes of a MetaMorph stack were taken at different places of the sample."""
        stage = np.asarray((self._file.stk_metadata or {}).get("StagePosition", []), dtype=np.float64)
        return stage.ndim == 2 and len(np.unique(np.round(stage), axis=0)) > max(1, len(stage) // 2)

    def _mapped(self, series: Any, path: Path) -> np.ndarray | None:
        """The pixels of a series that lies in the file in one piece. ImageJ writes the pages of such a stack only once."""
        if series.dataoffset is None or series.keyframe.parent is not self._file:
            return None
        try:
            return np.memmap(path, dtype=np.dtype(series.dtype).newbyteorder(self._file.byteorder), mode="r", offset=series.dataoffset, shape=tuple(series.shape))
        except (ValueError, OSError):  # the file ends before the last plane
            return None

    def close(self) -> None:
        self._file.close()


def _page(series: Any, index: int) -> Any:
    """A page of a series, or None where the file does not have it, or ends before it."""
    try:
        return series.pages[index]
    except IndexError:
        return None


def _whole(page: Any) -> bool:
    """Whether the file holds all pixels of a page. A tile of zeros may have been left out of it, without a place or a size."""
    end = page.parent.filehandle.size
    return all(offset + count <= end for offset, count in zip(page.dataoffsets, page.databytecounts, strict=False))


class MissingPlane(ValueError):
    """The file says that it has this plane, and does not hold it."""


def _is_scale(table: np.ndarray) -> bool:
    """Whether a colour table only shows the values as colours, from dark to bright or the other way round. Then the values
    are what was measured; otherwise the table holds the picture."""
    light = np.asarray(table, dtype=np.float64)[:, :3] @ (0.299, 0.587, 0.114)
    steps = np.diff(light)
    return len(light) > 1 and bool(max((steps >= -1e-6).mean(), (steps <= 1e-6).mean()) >= 0.95 and abs(light[-1] - light[0]) > 0)


class _Raster(ImageFile):
    """PNG, JPEG and the other formats of pictures for a screen."""

    def __init__(self, path: Path):
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = None  # its size is no reason to refuse a picture; the process that reads has its own limits
        with path.open("rb") as stream:
            head = stream.read(26)
            stream.seek(max(0, path.stat().st_size - 4096))
            if head.startswith(b"\x89PNG") and b"IEND" not in stream.read():
                raise CutOff("ends_before_its_first_plane")
        self.format, self._deep, self._turned = "", None, False
        if head.startswith(b"\x89PNG") and head[24] == 16 and head[25] in (2, 4, 6):  # Pillow would keep 8 of the 16 bits
            import imagecodecs
            self._deep = np.asarray(imagecodecs.png_decode(path.read_bytes()))
        self._image = Image.open(path)
        self._turn = ImageOps.exif_transpose
        self.format = str(self._image.format)
        table = np.asarray(self._image.getpalette("RGB") or [], dtype=np.uint8).reshape(-1, 3) if self._image.mode == "P" else None
        self._mode = ("L" if self._image.mode in ("L", "LA", "1") else None if self._image.mode in ("I", "F") or self._image.mode.startswith("I;")
                      or table is not None and _is_scale(table) else "RGB")
        try:
            first = self._read({"T": 0})
        except OSError as problem:
            raise CutOff("ends_before_its_first_plane") if "truncated" in str(problem) else problem from None
        sizes = {"T": int(getattr(self._image, "n_frames", 1)) if self._deep is None else 1, "Y": first.shape[0], "X": first.shape[1],
                 **({"S": first.shape[2]} if first.ndim == 3 else {})}
        self.pictures = _arranged(Picture(name="", sizes={}, dtype=first.dtype, channels=()), sizes, self._read, alpha=first.ndim == 3 and first.shape[2] == 2)

    def _read(self, at: dict[str, int]) -> np.ndarray:
        if self._deep is not None:
            return self._deep
        if at.get("T", 0) != self._image.tell():
            self._image.seek(at.get("T", 0))
        frame = self._image.convert(self._mode) if self._mode and self._image.mode != self._mode else self._image
        return np.asarray(self._turn(frame) or frame)

    def close(self) -> None:
        self._image.close()


class ReaderUnavailable(RuntimeError):
    """The general reader cannot be started here: the product was installed without its Fiji."""


@dataclass
class Room:
    """What the general reader may use. Whoever reads a file again with more changes it before."""
    heap_mb: int = 2048
    seconds: float = 300.0  # for one answer


ROOM = Room()


class _GeneralReader:
    """One JVM with Bio-Formats (engines/fiji/CytellectImages.java) that opens one file after the other for this process."""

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
             f"-Duser.home={self.scratch}", *(["-Dcytellect.packaged=true"] if (runtime.parent / "store-package.json").is_file() else []),
             "-cp", os.pathsep.join(map(str, [compiled.parent, *jars])), program],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", cwd=self.scratch,
            env=pinned_java_environment(dict(os.environ)))
        self.opened: _General | None = None  # it holds one file at a time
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
            line = self._answers.get(timeout=ROOM.seconds)
        except queue.Empty:
            self.close()
            raise OutOfRoom("time") from None
        except OSError:
            pass
        if not line:
            self.close()
            raise ValueError("general_reader_ended")
        answer = json.loads(line)
        if "error" in answer:
            if "OutOfMemoryError" in answer["error"]:
                self.close()  # what is left of its memory is of no use
                raise OutOfRoom("memory")
            raise ValueError(str(answer["error"])[:300])
        return answer

    def close(self) -> None:
        self._process.kill()
        self._process.wait()
        self._folder.cleanup()


_general: _GeneralReader | None = None


def general_reader() -> _GeneralReader:
    """The general reader of this process, started when the first file needs it."""
    global _general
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

    def __init__(self, path: Path):
        self._reader = general_reader()
        record = self._reader.scratch / "record.xml"
        opened = self._reader.ask(open=str(path), record=str(record))
        self._reader.opened = self
        self.format = opened["format"]
        self.files = tuple(name for name in opened["files"] if Path(name) != path)
        try:
            records = _ome_records(record.read_text(encoding="utf-8"))
        except Exception:
            records = []
        self.pictures, self._opened = [], path
        for series, one in enumerate(opened["pictures"]):
            known = records[series] if len(records) == len(opened["pictures"]) else Picture(name="", sizes={}, dtype=np.dtype("u1"), channels=())
            kind = np.dtype(self.TYPES[one["type"]]).newbyteorder("<" if one["little"] else ">")
            sizes, folded = {axis: int(one[axis]) for axis in "ZTYX"} | {"C": int(one["C"])}, {}
            for parent, axis in one["further"].items():
                name = self.FOLDED.get(axis["type"], "L")
                sizes[parent] //= axis["length"]
                sizes[name], folded[parent] = axis["length"], (name, axis["length"])
            samples = int(one["samples"])
            if samples > 1:
                sizes["C"], sizes["S"] = sizes["C"] // samples, samples
            channels = known.channels[:sizes["C"]] if samples == 1 or sizes["C"] > 1 else ()
            read = self._plane_of(series, (sizes["Y"], sizes["X"]), kind, samples, folded)
            if self.format == "Nikon ND2" and (components := _nikon_components(path)) not in (None, sizes["C"] * samples):
                if components != 3 * sizes["C"] or series or sizes["Z"] * sizes["T"] > 1:
                    raise ValueError("colours_do_not_fit_the_file")
                sizes["S"], read = 3, _nikon_frame(path)
            # An Olympus file holds the picture on which a line was drawn beside the scan of that line.
            beside = "thumbnail" if one["thumbnail"] and series else "reference" if series and self.format == "Olympus FV1000" else None
            if beside is None and len(opened["pictures"]) > 1:
                beside = next((what for what in ("label", "macro", "overview") if re.search(rf"\b{what}\b", known.name, re.I)), None)
            self.pictures += _arranged(replace(
                known, dtype=kind.newbyteorder("="), channels=channels, bits=one["bits"], series=series, beside="macro" if beside == "overview" else beside,
                files=tuple(opened["files"][index] for index in one.get("files", ()))), sizes, read, lifetimes="H" if sizes.get("H", 1) > 1 else "")

    def _plane_of(self, series: int, shape: tuple[int, int], kind: np.dtype, samples: int, folded: Mapping[str, tuple[str, int]]) -> Callable[[dict[str, int]], np.ndarray]:
        def read(at: dict[str, int]) -> np.ndarray:
            place = {axis: at.get(axis, 0) for axis in "CZT"}
            for parent, (name, length) in folded.items():
                place[parent] = place[parent] * length + at.get(name, 0)
            planes = [self._plane(series, {**place, "C": place["C"] * samples + sample}, shape, kind) for sample in range(samples)]
            return planes[0] if samples == 1 else np.stack(planes, axis=-1)
        return read

    def _plane(self, series: int, place: Mapping[str, int], shape: tuple[int, int], kind: np.dtype) -> np.ndarray:
        if self._reader is not _general or not self._reader.running or self._reader.opened is not self:
            raise ValueError("general_reader_has_gone_on")
        target = self._reader.scratch / "plane.raw"
        try:
            self._reader.ask(plane=str(target), series=series, c=place["C"], z=place["Z"], t=place["T"])
            return np.fromfile(target, dtype=kind).reshape(shape)
        finally:
            target.unlink(missing_ok=True)

    def close(self) -> None:
        pass  # the reader stays for the next file


def _nikon_parts(path: Path) -> dict[bytes, int]:
    """Where the parts of a Nikon file lie, by the list at its end. Empty for the oldest files, which have none."""
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 40))
        if not (end := stream.read(40)).startswith(b"ND2 CHUNK MAP SIGNATURE"):
            return {}
        stream.seek(int.from_bytes(end[32:], "little"))
        listed = _nikon_part(stream)
    return {name: int.from_bytes(place, "little") for name, place in re.findall(rb"([^!]{3,60}!)(.{8}).{8}", listed, re.S) if not name.startswith(b"ND2 CHUNK")}


def _nikon_part(stream: Any) -> bytes:
    head = stream.read(16)
    stream.seek(int.from_bytes(head[4:8], "little"), 1)
    return stream.read(int.from_bytes(head[8:], "little"))


def _nikon_setting(path: Path, name: str) -> int | None:
    place = next((place for part, place in _nikon_parts(path).items() if part.startswith(b"ImageAttributes")), None)
    if place is None:
        return None
    with path.open("rb") as stream:
        stream.seek(place)
        found = re.search(re.escape(f"{name}\0".encode("utf-16-le")) + rb"(.{4})", _nikon_part(stream), re.S)
    return int.from_bytes(found[1], "little") if found else None


def _nikon_components(path: Path) -> int | None:
    """How many values each pixel of a Nikon file has. A colour camera behind four filters gives twelve, and the general reader
    takes them for four: its planes would be stripes."""
    try:
        return _nikon_setting(path, "uiComp")
    except (OSError, ValueError):
        return None


def _nikon_frame(path: Path) -> Callable[[dict[str, int]], np.ndarray]:
    """The planes of a Nikon file with one frame: blue, green and red of each colour lie together."""
    width, height, row, values = (_nikon_setting(path, name) or 0 for name in ("uiWidth", "uiHeight", "uiWidthBytes", "uiComp"))
    if _nikon_setting(path, "eCompression") != 2 or _nikon_setting(path, "uiBpcInMemory") != 8 or _nikon_setting(path, "uiSequenceCount") != 1:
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


def _readers(path: Path) -> list[Callable[[Path], ImageFile]]:
    """The readers to try, by what the file begins with. The general one is always among them."""
    if _folder_of(path) is not None:
        return [_Oib, _General] if path.suffix.lower() == ".oif" else [_General]
    with path.open("rb") as stream:
        head = stream.read(32)
    if head.startswith(b"ZISRAWFILE"):
        return [_Czi, _General]
    if head[:4] == b"\x70\x00\x00\x00" and head[8:9] == b"\x2a":
        return [_Lif, _General]
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return [_Oib, _General]
    if head.startswith(b"OLYMPUSRAWFORMAT"):
        return [_Oir, _General]
    if head[:4] in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        return [_Tiff, _General]
    if head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"BM")) or head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return [_Raster, _General]
    return [_General, _Raster]


def _holds_a_plane(file: ImageFile) -> bool:
    """A file may open and still hold nothing: one plane has to come out."""
    for picture in [one for one in file.pictures if not one.beside][:8] or file.pictures[:1]:
        for c, z in itertools.product(range(min(picture.sizes["C"], 4)), dict.fromkeys((0, picture.sizes["Z"] // 2))):
            try:
                file.plane(picture, c=c, z=z)
                return True
            except MemoryError:
                raise
            except Exception:  # noqa: S112
                continue
    return False


def _better_named(path: Path, file: ImageFile) -> ImageFile:
    """The file as the general reader sees it, when only that one can say what differs between its planes."""
    first = file.pictures[0]
    if not first.unnamed or isinstance(file, _General):
        return file
    try:
        other = _General(path)
    except MemoryError:
        raise
    except Exception:
        return file
    named = other.pictures[0]
    if len(other.pictures) != len(file.pictures) or named.planes != first.planes or sum(named.sizes[axis] > 1 for axis in "CZT") < 2 or not _holds_a_plane(other):
        return file
    other.absent = file.absent
    file.close()
    return other


@contextmanager
def open_images(path: Path, within: Path | None = None) -> Iterator[ImageFile]:
    """The open file, by the first reader that takes a picture out of it. ``NoPicture`` when none does. A file may name others
    by any path: one that uses a file outside of the folder ``within`` gives nothing."""
    path, tried = Path(path).absolute(), dict[str, str]()  # the general reader works in a folder of its own
    folder = _folder_of(path)
    if folder is not None and not folder.is_dir():
        raise NoPicture(absent=(folder.name,), why="companions_missing")
    if not path.stat().st_size:
        raise NoPicture(why="empty")
    readers = _readers(path)
    why = "damaged" if readers[0] is not _General or folder is not None else "unknown"
    for reader in readers:
        name = getattr(reader, "__name__", "").strip("_")
        try:
            file = reader(path)
        except MemoryError:
            raise
        except CutOff as problem:
            raise NoPicture({**tried, name: str(problem)}, why="cut_off") from None
        except Exception as problem:
            tried[name] = f"{type(problem).__name__}: {problem}"[:200]
            if isinstance(problem, ReaderUnavailable):
                why = "reader_missing"
            elif why == "unknown" and not re.search("UnknownFormat|UnidentifiedImage", tried[name]):
                why = "damaged"
            continue
        if within is not None and not all(Path(name).resolve().is_relative_to(within.resolve()) for name in file.files):
            file.close()
            tried[name] = "names files outside of the import"
            continue
        if _holds_a_plane(file):
            file = _better_named(path, file)
            break
        file.close()
        tried[name], why = "no plane could be read", "damaged"
        if file.cut:
            raise NoPicture(tried, why="cut_off")
    else:
        raise NoPicture(tried, why=why)
    try:
        yield file
    finally:
        file.close()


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
    tifffile.imwrite(path, iter(planes), shape=(sizes["C"], sizes["Y"], sizes["X"]), dtype=dtype, photometric="minisblack", compression="zlib",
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
