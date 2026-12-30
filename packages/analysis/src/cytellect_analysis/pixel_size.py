"""The pixel size a TIFF file records, in µm.

Read only where the program that wrote the file says that it is one: OME (PhysicalSizeX/Y), ImageJ and Fiji (their unit with
the resolution), MetaMorph and MetaXpress (their own tags or description). The resolution of a TIFF alone is not: it is mostly
the 72 dpi of a screen. A record that is incomplete, not positive or in another unit is none.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from pathlib import Path

import tifffile
from defusedxml import ElementTree

from .acquisition_record import PIXEL_SIZE_TOLERANCE
from .images import open_tiff

MAX_TEXT = 4 * 1024 * 1024
# A value outside of these is a scale that was never set, or one in another unit, not a light microscope's.
MIN_UM, MAX_UM = 1e-3, 100.0
# Resolutions of screens and prints, in pixels per inch. Fiji turns them into a pixel size when it saves such a file as OME-TIFF.
PRINT_DPI = (72, 96, 100, 150, 200, 300, 400, 600, 1200, 2400)
# ImageJ writes µ as an escape in its own text.
UNITS_UM = {"µm": 1.0, "\u03bcm": 1.0, "\\u00b5m": 1.0, "um": 1.0, "micron": 1.0, "microns": 1.0, "micrometer": 1.0,
            "nm": 1e-3, "mm": 1e3}
CENTIMETRE = 3  # ResolutionUnit of TIFF
PER_UM = {2: 25400, CENTIMETRE: 10000, 4: 1000, 5: 1}  # what each of them counts on


def plausible_size(x_um: float | None, y_um: float | None) -> tuple[float, float] | None:
    """The size, or None when it is none of a light microscope, or the resolution of a screen or a print."""
    if x_um is None or y_um is None or not all(math.isfinite(value) and MIN_UM <= value < MAX_UM for value in (x_um, y_um)):
        return None
    return None if any(math.isclose(x_um * dpi, 25400, rel_tol=1e-4) for dpi in PRINT_DPI) else (x_um, y_um)


def _size(x: tuple, y: tuple, source: str) -> dict | None:
    """Two pairs of a value and its unit."""
    if any(str(unit).strip().lower() not in UNITS_UM for _, unit in (x, y)):
        return None
    size = plausible_size(*(float(value) * UNITS_UM[str(unit).strip().lower()] for value, unit in (x, y)))
    return {"pixel_size_x_um": size[0], "pixel_size_y_um": size[1], "source": source} if size else None


def _ome(xml: str) -> dict | None:
    root = ElementTree.fromstring(xml)
    pixels = [(image.attrib, node.attrib) for image in root if image.tag.rsplit("}", 1)[-1] == "Image"
              for node in image if node.tag.rsplit("}", 1)[-1] == "Pixels"]
    if len(pixels) != 1:
        return None
    image, record = pixels[0]
    if "PhysicalSizeX" not in record:  # the first schemas had it in the image, always in µm
        return _size((image["PixelSizeX"], "µm"), (image["PixelSizeY"], "µm"), "ome_metadata")
    x, y = ((record[f"PhysicalSize{axis}"], record.get(f"PhysicalSize{axis}Unit", "µm")) for axis in "XY")
    return _size(x, y, "ome_metadata")


def _imagej(tif: tifffile.TiffFile) -> dict | None:
    record, tags = tif.imagej_metadata or {}, tif.pages.first.tags
    per = int(tags["ResolutionUnit"].value) if "ResolutionUnit" in tags else 1
    units = [str(unit).strip().lower() for unit in (record["unit"], record.get("yunit", record["unit"]))]
    scale = 1.0
    if per == CENTIMETRE and all(UNITS_UM.get(unit) == 1 for unit in units):
        scale = 1e4  # ImageJ2 names the unit µm and counts the pixels per centimetre; ImageJ reads this so, too.
    elif per != 1:
        return None  # The resolution of a print: ImageJ itself then names the unit cm or inch.
    x, y = (tags[name].value for name in ("XResolution", "YResolution"))  # pixels per unit, as a fraction
    return _size((scale * x[1] / x[0], units[0]), (scale * y[1] / y[0], units[1]), "imagej_metadata")


def _metamorph(tif: tifffile.TiffFile) -> dict | None:
    if tif.is_metaseries:
        text = str(tif.pages.first.description)
        if len(text) > MAX_TEXT:
            return None
        plane = {node.get("id"): node.get("value") for node in ElementTree.fromstring(text).iterfind("PlaneInfo/prop")}
        if plane["spatial-calibration-state"] != "on":
            return None
        unit = plane["spatial-calibration-units"]
        return _size((plane["spatial-calibration-x"], unit), (plane["spatial-calibration-y"], unit), "metamorph_metadata")
    record = tif.stk_metadata or {}
    if not record.get("SpatialCalibration"):
        return None
    unit = record["CalibrationUnits"]
    return _size((record["XCalibration"], unit), (record["YCalibration"], unit), "metamorph_metadata")


def tiff_pixel_size(tif: tifffile.TiffFile) -> dict | None:
    """The same for a file that is open. A broken record is none."""
    try:
        if tif.is_ome:
            xml = tif.ome_metadata
            return _ome(xml) if xml and len(xml) <= MAX_TEXT else None
        if tif.is_imagej:
            return _imagej(tif)
        if tif.is_metaseries or tif.is_stk:
            return _metamorph(tif)
    except Exception:
        pass
    return None


def beside_the_size(tif: tifffile.TiffFile) -> tuple[float, str | None] | None:
    """What the resolution of a file amounts to for one pixel, and in which unit, for a file that records no size of a pixel. It is never
    used: it may be the size, that of a pixel of the camera, or none. It is only told. None where it is nothing to tell: no resolution, one
    pixel for one, that of a screen or a print, or two that differ. The unit is None where the file has none."""
    try:
        tags, record = tif.pages.first.tags, (tif.imagej_metadata or {}) if tif.is_imagej else {}
        per = int(tags["ResolutionUnit"].value) if "ResolutionUnit" in tags else 2  # an inch, says TIFF
        (x, below_x), (y, below_y) = (tags[name].value for name in ("XResolution", "YResolution"))
        if not math.isclose(x * below_y, y * below_x, rel_tol=PIXEL_SIZE_TOLERANCE):
            return None
        size = below_x / x
        if per in PER_UM:
            size *= PER_UM[per]
            # A whole number of dots per inch or per centimetre, as 700 and 236 (which is 600 per inch), is that of a print, too.
            print_ = 25400 / size <= max(PRINT_DPI) and any(math.isclose(whole / size, round(whole / size), rel_tol=1e-4) for whole in (25400, 10000))
            return (size, "µm") if plausible_size(size, size) and not print_ else None
        unit = str(record.get("unit") or "").strip()
        if not math.isfinite(size) or size <= 0 or size == 1 or any(math.isclose(1 / size, dpi, rel_tol=1e-4) for dpi in PRINT_DPI) or unit.lower() in UNITS_UM:
            return None  # with a unit that is known here it was looked at, and is no size of a microscope
        return size, unit[:20] if unit and unit.isprintable() and unit.lower() not in ("pixel", "pixels") else None
    except Exception:
        return None


def recorded_pixel_size(path: Path) -> dict | None:
    """``pixel_size_x_um``, ``pixel_size_y_um`` and the ``source`` of the record, or None. Never raises: whether the image can
    be read is not judged here."""
    try:
        with open_tiff(path) as tif:
            return tiff_pixel_size(tif)
    except Exception:
        return None


def field_pixel_size(paths: Iterable[Path]) -> dict | None:
    """The size that the files of one field record: one image per stain, so they have to agree. A file without a record says
    nothing against the others."""
    known = [size for path in paths if (size := recorded_pixel_size(path))]
    axes = ("pixel_size_x_um", "pixel_size_y_um")
    if any(not math.isclose(size[axis], known[0][axis], rel_tol=PIXEL_SIZE_TOLERANCE) for size in known for axis in axes):
        return None
    return known[0] if known else None
