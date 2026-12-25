"""The files of microscope makers, read as they are: the pictures inside, what the file records about each, and their planes.

CZI and LSM (Zeiss), LIF (Leica), OIB and OIR (Olympus and Evident). A plane keeps the values of the file. What a file does not
record is None: no stain, size or setting is guessed.
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

METRES_TO_UM = 1e6
# A picture is a plane for each colour, height in the sample and time. Along any other axis (angle, wavelength, phase) a file
# holds pictures that this product cannot tell apart yet.
AXES = "CZTYX"


class NotAMicroscopeFile(ValueError):
    """The file is of no format that is read here."""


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
    # Why the picture cannot be used: "colour_camera", "axes" or "depth".
    refused: str | None = None
    where: Any = field(default=None, repr=False, compare=False)  # the reader's own handle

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


def _pair(x: float | None, y: float | None) -> tuple[float, float] | None:
    return (x, y) if x is not None and y is not None else None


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


def _judged(picture: Picture, sizes: Mapping[str, int]) -> Picture:
    """The picture with the axes used here, or the reason that it cannot be used."""
    refused = ("colour_camera" if sizes.get("S", 1) > 1 else "axes" if any(length > 1 for axis, length in sizes.items() if axis not in AXES + "S")
               else "depth" if picture.dtype not in (np.dtype("u1"), np.dtype("u2")) else None)
    kept = {axis: int(sizes.get(axis, 1)) for axis in AXES}
    channels = (picture.channels + (Channel(),) * kept["C"])[:kept["C"]]
    return replace(picture, sizes=kept, channels=channels, refused=picture.refused or refused)


class MicroscopeFile:
    """An open file. `pictures` lists all of them, also those that cannot be used."""
    format = ""
    pictures: list[Picture]

    def plane(self, picture: Picture, *, c: int = 0, z: int = 0, t: int = 0) -> np.ndarray:
        for axis, index in zip("CZT", (c, z, t), strict=True):
            if not 0 <= index < picture.sizes[axis]:
                raise IndexError(axis)
        if picture.refused:
            raise ValueError(picture.refused)
        plane = np.asarray(self._plane(picture, c, z, t))
        if plane.shape != (picture.sizes["Y"], picture.sizes["X"]) or plane.dtype.newbyteorder("=") != picture.dtype:
            raise ValueError("plane_does_not_match_its_record")
        return plane.astype(picture.dtype, copy=False)

    def _plane(self, picture: Picture, c: int, z: int, t: int) -> np.ndarray:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


class _Czi(MicroscopeFile):
    format = "CZI"

    def __init__(self, path: Path):
        from czifile import CziFile
        self._file = CziFile(path)
        document = self._file.metadata(asdict=True)
        record = document.get("ImageDocument", {}).get("Metadata", {}) if isinstance(document, Mapping) else {}
        image = record.get("Information", {}).get("Image", {}) or {}
        settings = [node for node in _nodes(image.get("Dimensions", {}).get("Channels", {}), "Channel") if isinstance(node, Mapping)]
        self.pictures = []
        for scene in self._file.scenes.values():
            size, scale = scene.mpp, scene.coord_scales
            channels = tuple(self._channel(name, more, next((node for node in settings if node.get("Name") == name), {}))
                             for name, more in scene.channels.items())
            objective = scene.objective or {}
            self.pictures.append(_judged(Picture(
                name=_text(scene.name) or "", sizes={}, dtype=np.dtype(scene.dtype).newbyteorder("="), channels=channels,
                bits=int(_positive(image.get("ComponentBitCount")) or 0) or None,
                pixel_size_um=_pair(*(_positive(value) for value in size)) if size else None,
                z_step_um=_positive(abs(scale["Z"]), METRES_TO_UM) if "Z" in scale and scene.coord_units.get("Z") == "meter" else None,
                time_step_s=_positive(scale.get("T")) if scene.coord_units.get("T") == "second" else None,
                magnification=_positive(objective.get("NominalMagnification")), numerical_aperture=_positive(objective.get("LensNA")),
                acquired=_moment(image.get("AcquisitionDateAndTime")) or _moment(_first(record.get("Information", {}).get("Document"), "CreationDate")),
                where=scene), scene.sizes))

    @staticmethod
    def _channel(name: str, more: Mapping[str, Any], setting: Mapping[str, Any]) -> Channel:
        contrast = f"{more.get('ContrastMethod')} {more.get('AcquisitionMode')} {more.get('IlluminationType')}"
        exposure = _positive(setting.get("ExposureTime"), 1e-6)  # nanoseconds
        kept = _number(_first(setting.get("LightSourcesSettings"), "Attenuation"))
        return Channel(name=_text(name), dye=_text(more.get("DyeName") or more.get("Fluor")), excitation_nm=_positive(more.get("ExcitationWavelength")),
                       emission_nm=_positive(more.get("EmissionWavelength")),
                       transmitted=bool(re.search(r"Bright ?field|DIC|Phase|Transmitted", contrast, re.I)), exposure_ms=exposure,
                       gain=_number(_first(setting.get("DetectorSettings"), "Voltage", "Gain")),
                       laser_percent=_positive(1 - kept, 100) if kept is not None else None)

    def _plane(self, picture: Picture, c: int, z: int, t: int) -> np.ndarray:
        scene = picture.where
        first = dict(zip(scene.dims, scene.start, strict=True))  # a selection names the numbers of the file, not the place in the picture
        return scene(**{axis: first[axis] + index for axis, index in zip("CZT", (c, z, t), strict=True) if axis in first}).asarray()

    def close(self) -> None:
        self._file.close()


class _Lif(MicroscopeFile):
    format = "LIF"

    def __init__(self, path: Path):
        from liffile import LifFile, LifFileType, LifFlimImage
        self._file = LifFile(path)
        if self._file.type != LifFileType.LIF:  # the others name further files, which are never opened
            self._file.close()
            raise NotAMicroscopeFile
        self.pictures = []
        for image in self._file.images:
            sizes, coords, attrs = dict(image.sizes), image.coords, image.attrs
            tiles = sizes.pop("M", 1)
            described = image.xml_element.findall("./Data/Image/ImageDescription/Channels/ChannelDescription")
            described.sort(key=lambda node: int(node.get("BytesInc", 0)))
            names = [str(name) for name in coords.get("C", ())] if "C" in sizes else [""] * len(described)
            recorded = self._recorded(image.xml_element)
            if len(recorded) != len(described):  # which detector made which colour is not known
                recorded = [Channel()] * len(described)
            channels = tuple(self._channel(name, node, more) for name, node, more in zip(names, described, recorded, strict=False))
            step = {axis: self._step(coords.get(axis)) for axis in "XYZT"}
            settings = attrs.get("HardwareSetting") or attrs.get("HardwareSettingList")
            picture = Picture(
                name=" / ".join(str(image.path).split("/")[1:]) or str(image.path), sizes={}, dtype=np.dtype(image.dtype).newbyteorder("="),
                channels=channels, bits=max((int(_positive(node.get("Resolution")) or 0) for node in described), default=0) or None,
                pixel_size_um=_pair(_positive(step["X"], METRES_TO_UM), _positive(step["Y"], METRES_TO_UM)),
                z_step_um=_positive(abs(step["Z"] or 0), METRES_TO_UM), time_step_s=_positive(step["T"]),
                magnification=_positive(_first(settings, "Magnification")), numerical_aperture=_positive(_first(settings, "NumericalAperture")),
                acquired=_moment(next(iter(image.timestamps), None)), refused="axes" if isinstance(image, LifFlimImage) else None)
            for tile in range(tiles):
                name = f"{picture.name} ({tile + 1})" if tiles > 1 else picture.name
                self.pictures.append(_judged(replace(picture, name=name, where=(image, {"M": tile} if tiles > 1 else {})), sizes))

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

    def _plane(self, picture: Picture, c: int, z: int, t: int) -> np.ndarray:
        image, tile = picture.where
        return image.frame(**{axis: index for axis, index in zip("CZT", (c, z, t), strict=True) if axis in image.sizes}, **tile)

    def close(self) -> None:
        self._file.close()


class _Oib(MicroscopeFile):
    format = "OIB"

    def __init__(self, path: Path):
        from oiffile import OifFile
        self._file = OifFile(path)
        main, series = self._file.mainfile, self._file.series[0]
        files = dict(zip(series.indices, series, strict=True))
        first = self._read(next(iter(files.values())))
        sizes = {**dict(zip(series.axes, series.shape, strict=True)), "Y": first.shape[0], "X": first.shape[1]}
        reference, common = main.get("Reference Image Parameter", {}), main.get("Acquisition Parameters Common", {})
        micro = {"um", "µm", "\u03bcm"}
        step = {axis: main.get(f"Axis {index} Parameters Common", {}) for index, axis in ((3, "Z"), (4, "T"))}
        self.pictures = [_judged(Picture(
            name=_text(str(main.get("File Info", {}).get("DataName", "")).removesuffix(".oif").removesuffix(".oib")) or path.stem, sizes={},
            dtype=np.dtype(first.dtype).newbyteorder("="),
            channels=tuple(self._channel(main[key]) for key in sorted((key for key in main if re.fullmatch(r"Channel \d+ Parameters", key)),
                                                                     key=lambda key: int(key.split()[1]))),
            bits=int(_positive(reference.get("ValidBitCounts")) or 0) or None,
            pixel_size_um=_pair(_positive(reference.get("WidthConvertValue")) if reference.get("WidthUnit") in micro else None,
                                _positive(reference.get("HeightConvertValue")) if reference.get("HeightUnit") in micro else None),
            z_step_um=_positive(step["Z"].get("Interval"), 1e-3) if step["Z"].get("AxisCode") == "Z" else None,
            time_step_s=_positive(step["T"].get("Interval"), 1e-3) if step["T"].get("AxisCode") == "T" else None,
            magnification=_positive(common.get("Magnification")), numerical_aperture=_positive(common.get("ObjectiveLens NAValue")),
            acquired=_moment(common.get("ImageCaputreDate")), where=(series.axes, files)), sizes)]

    @staticmethod
    def _channel(more: Mapping[str, Any]) -> Channel:
        name = _text(more.get("CH Name"))
        return Channel(name=name, dye=_text(more.get("DyeName")), excitation_nm=_positive(more.get("ExcitationWavelength")),
                       emission_nm=_positive(more.get("EmissionWavelength")), transmitted=bool(name and name.upper().startswith("TD")),
                       gain=_number(more.get("AnalogPMTVoltage")))

    def _read(self, name: str) -> np.ndarray:
        import tifffile
        with self._file.open_file(name) as stream, tifffile.TiffFile(stream) as tif:
            return tif.pages[0].asarray()

    def _plane(self, picture: Picture, c: int, z: int, t: int) -> np.ndarray:
        axes, files = picture.where
        return self._read(files[tuple({"C": c, "Z": z, "T": t}.get(axis, 0) for axis in axes)])

    def close(self) -> None:
        self._file.close()


class _Oir(MicroscopeFile):
    format = "OIR"

    def __init__(self, path: Path):
        from oirfile import OirFile
        self._file, self._pixels = OirFile(path), None
        scale, unit = self._file.coord_scales, self._file.coord_units
        size = [_positive(scale.get(axis)) if unit.get(axis) == "micrometer" else None for axis in "XYZ"]
        names = [str(name) for name in self._file.coords.get("C", ())]
        known = {channel.name: channel for channel in reversed(self._file.channels)}
        chosen = [known.get(name) for name in names] if names else list(self._file.channels[:1])
        self.pictures = [_judged(Picture(
            name=path.stem, sizes={}, dtype=np.dtype(self._file.dtype).newbyteorder("="),
            channels=tuple(Channel(name=_text(channel.name) if channel else None, transmitted=bool(channel and str(channel.name).upper().startswith("TD")))
                           for channel in chosen),
            bits=self._file.bitspersample or None, pixel_size_um=_pair(size[0], size[1]), z_step_um=size[2],
            time_step_s=_positive(scale.get("T")) if unit.get("T") == "second" else None, acquired=_moment(self._file.datetime)), self._file.sizes)]

    def _plane(self, picture: Picture, c: int, z: int, t: int) -> np.ndarray:
        if self._pixels is None:
            self._pixels = self._file.asarray()
        return self._pixels[tuple({"C": c, "Z": z, "T": t}.get(axis, slice(None)) if axis not in "YX" else slice(None) for axis in self._file.sizes)]

    def close(self) -> None:
        self._file.close()


class _Lsm(MicroscopeFile):
    format = "LSM"

    def __init__(self, path: Path):
        import tifffile
        self._file = tifffile.TiffFile(path)
        if not self._file.is_lsm:
            self._file.close()
            raise NotAMicroscopeFile
        series, record = self._file.series[0], self._file.lsm_metadata or {}
        sizes, scan = dict(zip(series.axes, series.shape, strict=True)), record.get("ScanInformation", {}) or {}
        names = (record.get("ChannelColors") or {}).get("ColorNames", [])
        tracks = [channel for track in scan.get("Tracks", []) for channel in track.get("DetectionChannels", []) if channel.get("Acquire", True)]
        dyes = {channel.get("ChannelName") or channel.get("Name"): channel for channel in tracks}
        size = [_positive(record.get(f"VoxelSize{axis}"), METRES_TO_UM) for axis in "XYZ"]
        self.pictures = [_judged(Picture(
            name=_text(scan.get("Name")) or path.stem, sizes={}, dtype=np.dtype(series.dtype).newbyteorder("="),
            channels=tuple(Channel(name=_text(name), dye=_text(dyes.get(name, {}).get("DyeName"))) for name in names),
            pixel_size_um=_pair(size[0], size[1]), z_step_um=size[2] if sizes.get("Z", 1) > 1 else None,
            time_step_s=_positive(record.get("TimeIntervall")) if sizes.get("T", 1) > 1 else None, where=series), sizes)]

    def _plane(self, picture: Picture, c: int, z: int, t: int) -> np.ndarray:
        # The planes of all colours at one height and time are one page of the file.
        series = picture.where
        outer = [axis for axis in series.axes if axis not in "CYX"]
        place = [{"Z": z, "T": t}.get(axis, 0) for axis in outer]
        shape = [series.shape[series.axes.index(axis)] for axis in outer]
        page = series.pages[int(np.ravel_multi_index(place, shape)) if outer else 0].asarray()
        return page if page.ndim == 2 else page[c]

    def close(self) -> None:
        self._file.close()


def _reader(path: Path) -> type[MicroscopeFile]:
    """By what the file begins with, never by its name."""
    with path.open("rb") as stream:
        head = stream.read(16)
    if head.startswith(b"ZISRAWFILE"):
        return _Czi
    if head[:4] == b"\x70\x00\x00\x00" and head[8:9] == b"\x2a":
        return _Lif
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return _Oib
    if head.startswith(b"OLYMPUSRAWFORMAT"):
        return _Oir
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return _Lsm
    raise NotAMicroscopeFile


@contextmanager
def open_microscope_file(path: Path) -> Iterator[MicroscopeFile]:
    file = _reader(Path(path))(Path(path))
    try:
        yield file
    finally:
        file.close()


def write_ome_tiff(path: Path, file: MicroscopeFile, picture: Picture, *, z: int = 0, t: int = 0) -> None:
    """One plane of each colour, with the values of the file, and what the file records about them, as an OME-TIFF."""
    import tifffile
    sizes = {**picture.sizes, "Z": 1, "T": 1}
    planes = (file.plane(picture, c=c, z=z, t=t) for c in range(sizes["C"]))
    tifffile.imwrite(path, planes, shape=(sizes["C"], sizes["Y"], sizes["X"]), dtype=picture.dtype, photometric="minisblack", compression="zlib",
                     predictor=True, description=_document(picture, sizes), metadata=None, software="Cytellect")


def _document(picture: Picture, sizes: Mapping[str, int]) -> bytes:
    from xml.etree import ElementTree
    given = lambda **values: {key: str(value) for key, value in values.items() if value is not None}  # noqa: E731
    root = ElementTree.Element("OME", xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06")
    lens = picture.magnification is not None or picture.numerical_aperture is not None
    gains = [index for index, channel in enumerate(picture.channels) if channel.gain is not None]
    if lens or gains:
        instrument = ElementTree.SubElement(root, "Instrument", ID="Instrument:0")
        for index in gains:
            ElementTree.SubElement(instrument, "Detector", ID=f"Detector:0:{index}")
        if lens:
            ElementTree.SubElement(instrument, "Objective", ID="Objective:0:0", **given(NominalMagnification=picture.magnification, LensNA=picture.numerical_aperture))
    image = ElementTree.SubElement(root, "Image", ID="Image:0", Name=picture.name)
    if picture.acquired:
        ElementTree.SubElement(image, "AcquisitionDate").text = picture.acquired
    if lens or gains:
        ElementTree.SubElement(image, "InstrumentRef", ID="Instrument:0")
    if lens:
        ElementTree.SubElement(image, "ObjectiveSettings", ID="Objective:0:0")
    size = dict(zip("XY", picture.pixel_size_um or (None, None), strict=True))
    pixels = ElementTree.SubElement(image, "Pixels", ID="Pixels:0", DimensionOrder="XYCZT", Type=picture.dtype.name, BigEndian="false", **given(
        SignificantBits=picture.bits, **{f"Size{axis}": sizes[axis] for axis in "XYCZT"}, **{f"PhysicalSize{axis}": value for axis, value in size.items()},
        **{f"PhysicalSize{axis}Unit": "µm" for axis, value in size.items() if value is not None}))
    for index, channel in enumerate(picture.channels):
        node = ElementTree.SubElement(pixels, "Channel", ID=f"Channel:0:{index}", SamplesPerPixel="1", **given(
            Name=channel.dye or channel.name, Fluor=channel.dye, ExcitationWavelength=channel.excitation_nm, EmissionWavelength=channel.emission_nm,
            ContrastMethod="Brightfield" if channel.transmitted else None))
        if index in gains:
            ElementTree.SubElement(node, "DetectorSettings", ID=f"Detector:0:{index}", Gain=str(channel.gain))
    ElementTree.SubElement(pixels, "TiffData", FirstC="0", FirstZ="0", FirstT="0", IFD="0", PlaneCount=str(sizes["C"]))
    for index, channel in enumerate(picture.channels):
        if channel.exposure_ms is not None:
            ElementTree.SubElement(pixels, "Plane", TheC=str(index), TheZ="0", TheT="0", ExposureTime=str(channel.exposure_ms), ExposureTimeUnit="ms")
    return b'<?xml version="1.0" encoding="UTF-8"?>' + ElementTree.tostring(root, encoding="utf-8")


def projected(file: MicroscopeFile, picture: Picture, c: int, t: int = 0, heights: Iterable[int] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """The largest value along Z, and the mean, plane by plane: a stack never has to fit into memory."""
    heights = list(range(picture.sizes["Z"]) if heights is None else heights)
    largest = file.plane(picture, c=c, z=heights[0], t=t).copy()
    total = largest.astype(np.float64)
    for z in heights[1:]:
        plane = file.plane(picture, c=c, z=z, t=t)
        np.maximum(largest, plane, out=largest)
        total += plane
    return largest, total / len(heights)
