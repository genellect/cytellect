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
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import numpy as np
from cytellect_analysis.images import beside_pixels, open_tiff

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


def arrays_of(info: Mapping[str, Any], original: str) -> list[str]:
    """The arrays that are made from an original: from one with several colours that of each, in their order."""
    names = [*(f"channel-{one['channel_id']}.npy" for one in info.get("channels", ())), LABELS]
    return [name for name in names if original_of(info, name) == original]


def recorded_array(info: Mapping[str, Any], name: str) -> dict[str, Any]:
    """The size and the hash that an array had when the image was registered."""
    return dict(info["labels_array"] if name == LABELS else info["channel_arrays"][_colour(name)])


def _read(info: Mapping[str, Any], original: str, source: Path) -> Iterable[np.ndarray]:
    if original == "labels.tif":
        return [read_label_tiff(source, info["shape"])]
    if original == "ome.tif":
        return read_region_ome_channels(source)[0]
    return [read_region_channel(source, info.get("input_mode", "native"))]


# The readers that have read the images of the Web service, by the number that is recorded with their originals (`reader`,
# contracts.md, section 5.1): each gives what arrays_of() names, from the file. What a number stands for never changes, or those
# images could not be opened any more. A reader that gives other values for any file, or that refuses one that the last one here has
# read, gets the next number, and the last one stays.
READERS: dict[int | None, Callable[[Mapping[str, Any], str, Path], Iterable[np.ndarray]]] = {1: _read}
READER = 1  # of an image that is registered now


def rebuilding(info: Mapping[str, Any], original: str, source: Path) -> int:
    """How many bytes of memory rebuild_arrays() takes at most (tests/test_stored_arrays.py measures it). The reader has the pixels of
    a file up to three times, and unpacks them besides: most where they cannot be packed well, and lie in a single strip. Tiles can be larger than the image."""
    try:
        with open_tiff(source) as tif:
            beside = sum(map(beside_pixels, tif.series))
    except Exception:
        beside = 0  # Nothing of it is unpacked, and rebuild_arrays() says why.
    times = 3 if original == "labels.tif" else 14 if info.get("input_mode") == "display-rgb" else 4
    return times * sum(recorded_array(info, name)["bytes"] for name in arrays_of(info, original)) + beside + 1024**2


def rebuild_arrays(info: Mapping[str, Any], original: str, source: Path, targets: Mapping[str, Path], reader: int | None) -> None:
    """Write arrays of an image, each to its place in `targets`, from their original, whose hash was compared when it was fetched.
    ReaderChanged when that does not give the files that were recorded, and then, as after any other error, none of them is there."""
    if reader not in READERS:
        raise ReaderChanged
    try:
        planes = dict(zip(arrays_of(info, original), READERS[reader](info, original, source), strict=True))
    except (RegionReadError, ValueError) as refused:
        if isinstance(refused.__context__, (OSError, MemoryError)):  # These say nothing about the file.
            raise refused.__context__ from None
        raise ReaderChanged from None
    try:
        for name, target in targets.items():
            with target.open("wb") as file:  # By its path, np.save would add an ending to the name.
                np.save(file, planes[name], allow_pickle=False)
            with target.open("rb") as file:
                digest = hashlib.file_digest(file, "sha256").hexdigest()
            if {"sha256": digest, "bytes": target.stat().st_size} != recorded_array(info, name):
                raise ReaderChanged
    except BaseException:
        for target in targets.values():
            target.unlink(missing_ok=True)
        raise
