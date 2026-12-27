"""Pixel-exact ImageJ ROI interchange using integer, half-open rectangles.

Each object is encoded as row runs rather than a traced polygon. This intentionally
supports disconnected components and holes without rounding an approximate contour.
"""
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
from roifile import ROI_OPTIONS, ROI_TYPE, ImagejRoi

from .field_bands import band_rows, let_go
from .steps import step_done

FORMAT = "cytellect-pixel-runs/1"
# ImageJ keeps every run of a row as an object of its own in its ROI Manager: more than this many are of no use there.
MAX_RUNS = 1_000_000
# ImageJ reads a corner of a rectangle as a 16-bit number; one farther out is written as a rectangle of 32-bit floats.
SHORT_CORNER = 60_000


def _digest(labels):
    digest = hashlib.sha256()
    for rows in band_rows(labels.shape):
        digest.update(np.asarray(labels[rows], dtype="<u4").tobytes(order="C"))
        let_go(labels)
    return digest.hexdigest()


def _rectangle(name: str, left: int, right: int, y: int) -> ImagejRoi:
    roi = ImagejRoi(roitype=ROI_TYPE.RECT, left=left, right=right, top=y, bottom=y + 1, name=name)
    if max(right, y + 1) > SHORT_CORNER:
        roi.options |= ROI_OPTIONS.SUB_PIXEL_RESOLUTION
        roi.xd, roi.yd, roi.widthd, roi.heightd = float(left), float(y), float(right - left), 1.0
    return roi


def _corners(roi: ImagejRoi) -> tuple[float, float, float, float]:
    if roi.subpixelrect:
        return roi.xd, roi.xd + roi.widthd, roi.yd, roi.yd + roi.heightd
    return roi.left, roi.right, roi.top, roi.bottom


def run_count(labels) -> int:
    """How many runs of one label the rows of a plane have."""
    count = 0
    for rows in band_rows(labels.shape):
        band = labels[rows]
        count += int(np.count_nonzero(band[:, 0])) + int(np.count_nonzero((band[:, 1:] != band[:, :-1]) & (band[:, 1:] != 0)))
        let_go(labels)
    return count


def write_rois(labels, destination: Path) -> Path:
    """The regions of a field for ImageJ, or in their place a note where they would be too many for it."""
    if (runs := run_count(labels)) <= MAX_RUNS:
        return export_roi_zip(labels, destination)
    note = destination.with_suffix(".txt")
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(f"The regions of this field have {runs} runs of pixels. The ROI Manager of ImageJ would keep each of "
                    f"them as an object; from {MAX_RUNS} on no such file is written. labels.tif in this folder holds the "
                    "same regions, pixel by pixel, and opens in ImageJ as an image.\n", encoding="utf-8")
    return note


def export_roi_zip(labels, destination: Path):
    if labels.ndim != 2 or labels.dtype.kind not in "ui" or labels.min(initial=0) < 0 or labels.max(initial=0) > 2**32-1:
        raise ValueError("roi_requires_2d_unsigned_labels")
    if run_count(labels) > MAX_RUNS:
        raise ValueError("roi_complexity_exceeded")
    destination.parent.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for y, row in enumerate(labels):
            boundaries = np.flatnonzero(np.r_[True, row[1:] != row[:-1], True])
            for left, right in zip(boundaries[:-1], boundaries[1:], strict=True):
                label = int(row[left])
                if label == 0:
                    continue
                name = f"object-{label:010d}-run-{len(entries):07d}"
                archive.writestr(name + ".roi", _rectangle(name, int(left), int(right), y).tobytes())
                entries.append({"name": name + ".roi", "label": label})
            step_done()
        archive.writestr("cytellect-roi.json", json.dumps({
            "format": FORMAT, "shape": list(labels.shape), "labels_sha256": _digest(labels),
            "coordinate_rule": "left <= x < right; top <= y < bottom", "entries": entries
        }, sort_keys=True, separators=(",", ":")))
    return destination


def import_roi_zip(source):
    """Accept this exact exchange format only; arbitrary Fiji polygons are unsupported."""
    with zipfile.ZipFile(io.BytesIO(source) if isinstance(source, bytes) else source) as archive:
        infos = archive.infolist()
        if sum(info.file_size for info in infos) > 512 * 1024 * 1024 or len(infos) > MAX_RUNS + 1:
            raise ValueError("roi_archive_too_large")
        names = [info.filename for info in infos]
        if len(names) != len(set(names)) or "cytellect-roi.json" not in names:
            raise ValueError("unsupported_roi_format")
        metadata = json.loads(archive.read("cytellect-roi.json"))
        shape = metadata.get("shape", [])
        if (metadata.get("format") != FORMAT or len(shape) != 2
                or any(type(v) is not int or v < 1 for v in shape)):
            raise ValueError("unsupported_roi_format")
        entries = metadata.get("entries", [])
        if set(names) != {"cytellect-roi.json", *[entry["name"] for entry in entries]}:
            raise ValueError("unsupported_roi_format")
        labels = np.zeros(shape, dtype=np.uint32)
        for entry in entries:
            name, label = entry["name"], entry["label"]
            if not re.fullmatch(r"object-[0-9]{10}-run-[0-9]{7}\.roi", name) or type(label) is not int or not 0 < label < 2**32:
                raise ValueError("unsupported_roi_format")
            roi = ImagejRoi.frombytes(archive.read(name))
            left, right, top, bottom = _corners(roi)
            if (roi.roitype != ROI_TYPE.RECT or roi.rounded_rect_arc_size or roi.shape_roi_size
                    or roi.options & ROI_OPTIONS.SUB_PIXEL_RESOLUTION and not roi.subpixelrect
                    or roi.subpixel_coordinates is not None
                    or any(corner != int(corner) for corner in (left, right, top, bottom))
                    or not 0 <= left < right <= shape[1]
                    or not 0 <= top < bottom <= shape[0]):
                raise ValueError("unsupported_roi_geometry")
            region = labels[int(top):int(bottom), int(left):int(right)]
            if (region != 0).any():
                raise ValueError("roi_overlap")
            region[:] = label
        if _digest(labels) != metadata.get("labels_sha256"):
            raise ValueError("roi_pixel_set_changed")
    return labels
