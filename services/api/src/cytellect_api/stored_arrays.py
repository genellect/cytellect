"""The files of a registered image in the Web service: which of them are kept, and how the others are made again
(docs/drafts/cloud-migration/contracts.md, section 5.1). A PC keeps them all.

An image that was registered from TIFF files has arrays with the values of these files (`channel-<id>.npy`, `labels.npy`). The Web
service keeps the files, and makes an array again when it is asked for: with the reader that read the image when it was registered
(READERS), and only as the file whose hash was recorded then.

The planes of an import were taken out of files of any form (docs/generic-regions.md, "Imports"). They are kept, and none is made
again. Another version of a reader may read a file otherwise, and the planes on which the outlines of a stack are detected are in
no TIFF. `ome.tif` has the values that are measured, but those of all colours in one file: whoever wants one of them would fetch
them all, and there is no highest number of colours or of pixels.
"""

import hashlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import numpy as np

from .files import ReaderChanged
from .region_inputs import RegionReadError, read_label_tiff, read_region_channel
from .region_ome import read_region_ome_channels

LABELS = "labels.npy"


def _place(info: Mapping[str, Any], channel: str) -> int:
    return [one["channel_id"] for one in info["channels"]].index(channel)


def _colour(name: str) -> str:
    """The id of the colour in the name of its array, "channel-c1.npy" or "outline-c1.npy"."""
    return name.partition("-")[2].removesuffix(".npy")


def kept_files(info: Mapping[str, Any]) -> dict[str, str]:
    """The files of an image that have to be kept, by the names that they have on a PC, and what their objects are called after
    (cloud/objects.py, field_key). A colour is there its place among those of the image, for its id can hold the names of a stain
    and a protein."""
    originals = {f"{slot}.tif": f"{slot}.tif" for slot in info["inputs"]}
    if not info.get("reading"):
        return originals
    return {**originals, **{f"channel-{colour}.npy": f"array{_place(info, colour)}.npy" for colour in info["channel_arrays"]},
            **{f"outline-{colour}.npy": f"outline{_place(info, colour)}.npy" for colour in info.get("outline_arrays") or ()}}


def original_of(info: Mapping[str, Any], name: str) -> str | None:
    """The file from which an array is made again. None for one that is not, and for what is no array of the image."""
    if info.get("kind") != "region-2d" or info.get("reading"):
        return None
    if name == LABELS:
        return "labels.tif" if info.get("labels_array") else None
    if name != f"channel-{_colour(name)}.npy" or _colour(name) not in info["channel_arrays"]:
        return None
    return "ome.tif" if "ome" in info["inputs"] else f"ch{_place(info, _colour(name))}.tif"


def recorded_array(info: Mapping[str, Any], name: str) -> dict[str, Any]:
    """The size and the hash that an array had when the image was registered."""
    return dict(info["labels_array"] if name == LABELS else info["channel_arrays"][_colour(name)])


def _read(info: Mapping[str, Any], name: str, original: Path) -> np.ndarray:
    if name == LABELS:
        return read_label_tiff(original, info["shape"])
    if "ome" in info["inputs"]:
        return read_region_ome_channels(original)[0][_place(info, _colour(name))]
    return read_region_channel(original, info.get("input_mode", "native"))


# The readers that have read the images of the Web service, by the number that is recorded with their originals (`reader`,
# contracts.md, section 5.1). What a number stands for never changes, or those images could not be opened any more. A reader that
# gives other values for any file, or that refuses one that the last one here has read, gets the next number, and the last one stays.
READERS: dict[int | None, Callable[[Mapping[str, Any], str, Path], np.ndarray]] = {1: _read}
READER = 1  # of an image that is registered now


def rebuild_array(info: Mapping[str, Any], name: str, original: Path, target: Path, reader: int | None) -> None:
    """Write `target`, an array of an image, from its original, whose hash was compared when it was fetched. ReaderChanged when that
    does not give the file that was recorded, and then, as after any other error, there is no `target`."""
    if reader not in READERS:
        raise ReaderChanged
    try:
        plane = READERS[reader](info, name, original)
    except (RegionReadError, ValueError) as refused:
        if isinstance(refused.__context__, (OSError, MemoryError)):  # These say nothing about the file.
            raise refused.__context__ from None
        raise ReaderChanged from None
    try:
        with target.open("wb") as file:  # By its path, np.save would add an ending to the name.
            np.save(file, plane, allow_pickle=False)
        with target.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        if {"sha256": digest, "bytes": target.stat().st_size} != recorded_array(info, name):
            raise ReaderChanged
    except BaseException:
        target.unlink(missing_ok=True)
        raise
