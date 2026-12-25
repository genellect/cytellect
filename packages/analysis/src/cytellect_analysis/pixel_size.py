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
# A larger value of these programs is a scale that was never set, not a microscope's.
MAX_UM = 100.0
# ImageJ writes µ as an escape in its own text.
UNITS_UM = {"µm": 1.0, "\u03bcm": 1.0, "\\u00b5m": 1.0, "um": 1.0, "micron": 1.0, "microns": 1.0, "micrometer": 1.0,
            "nm": 1e-3, "mm": 1e3, "cm": 1e4}


def _size(x: tuple, y: tuple, source: str, most: float = MAX_UM) -> dict | None:
    """Two pairs of a value and its unit."""
    if any(str(unit).strip().lower() not in UNITS_UM for _, unit in (x, y)):
        return None
    sizes = [float(value) * UNITS_UM[str(unit).strip().lower()] for value, unit in (x, y)]
    if not all(math.isfinite(value) and 0 < value < most for value in sizes):
        return None
    return {"pixel_size_x_um": sizes[0], "pixel_size_y_um": sizes[1], "source": source}


def _ome(xml: str) -> dict | None:
    root = ElementTree.fromstring(xml)
    pixels = [(image.attrib, node.attrib) for image in root if image.tag.rsplit("}", 1)[-1] == "Image"
              for node in image if node.tag.rsplit("}", 1)[-1] == "Pixels"]
    if len(pixels) != 1:
        return None
    image, record = pixels[0]
    if "PhysicalSizeX" not in record:  # the first schemas had it in the image, always in µm
        return _size((image["PixelSizeX"], "µm"), (image["PixelSizeY"], "µm"), "ome_metadata", 1e6)
    x, y = ((record[f"PhysicalSize{axis}"], record.get(f"PhysicalSize{axis}Unit", "µm")) for axis in "XY")
    return _size(x, y, "ome_metadata", 1e6)


def _imagej(tif: tifffile.TiffFile) -> dict | None:
    record, tags = tif.imagej_metadata or {}, tif.pages.first.tags
    x, y = (tags[name].value for name in ("XResolution", "YResolution"))  # pixels per unit, as a fraction
    return _size((x[1] / x[0], record["unit"]), (y[1] / y[0], record.get("yunit", record["unit"])), "imagej_metadata")


def _metamorph(tif: tifffile.TiffFile) -> dict | None:
    if tif.is_metaseries:
        plane = (tif.metaseries_metadata or {})["PlaneInfo"]
        if not plane["spatial-calibration-state"]:
            return None
        unit = plane["spatial-calibration-units"]
        return _size((plane["spatial-calibration-x"], unit), (plane["spatial-calibration-y"], unit), "metamorph_metadata")
    record = tif.stk_metadata or {}
    if not record.get("SpatialCalibration"):
        return None
    unit = record["CalibrationUnits"]
    return _size((record["XCalibration"], unit), (record["YCalibration"], unit), "metamorph_metadata")


def recorded_pixel_size(path: Path) -> dict | None:
    """``pixel_size_x_um``, ``pixel_size_y_um`` and the ``source`` of the record, or None. Never raises: a broken record is
    none, and whether the image can be read is not judged here."""
    try:
        with open_tiff(path) as tif:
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


def field_pixel_size(paths: Iterable[Path]) -> dict | None:
    """The size that the files of one field record: one image per stain, so they have to agree. A file without a record says
    nothing against the others."""
    known = [size for path in paths if (size := recorded_pixel_size(path))]
    axes = ("pixel_size_x_um", "pixel_size_y_um")
    if any(not math.isclose(size[axis], known[0][axis], rel_tol=PIXEL_SIZE_TOLERANCE) for size in known for axis in axes):
        return None
    return known[0] if known else None
