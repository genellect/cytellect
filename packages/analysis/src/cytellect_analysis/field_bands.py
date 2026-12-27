"""Fields of any size without the whole of them in memory: work on bands of rows, and on what lies on disk.

Up to 4,096 x 4,096 pixels, the largest field that was accepted before, a field is one band: it is worked on as it was.
"""
from __future__ import annotations

import ctypes
import math
import mmap
import sys
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np

from .steps import step_done

BAND_PIXELS = 2 ** 24


def band_rows(shape: tuple[int, ...], pixels: int | None = None, multiple: int = 1) -> Iterator[slice]:
    """The rows of a field in bands of about ``pixels`` pixels (``BAND_PIXELS``), each of them a ``multiple`` of rows high
    but the last."""
    height = max(1, (pixels or BAND_PIXELS) // max(1, math.prod(shape[1:])) // multiple) * multiple
    for start in range(0, shape[0], height):
        yield slice(start, min(shape[0], start + height))
        step_done()


def in_bands(shape: tuple[int, ...]) -> bool:
    """Whether a field is too large to be worked on in one piece."""
    return math.prod(shape) > BAND_PIXELS


def let_go(*arrays: np.ndarray) -> None:
    """Take what was read or written of arrays that lie on disk out of this process. It stays in their files.

    A worker is stopped at a limit of its memory, and the pages of a file that it has looked at count, too.
    """
    for array in arrays:
        if (memory := _file_of(array)) is not None:
            _unload(memory)


def on_disk(array: np.ndarray) -> bool:
    """Whether an array lies in a file, which stays open as long as the array is there."""
    return _file_of(array) is not None


@contextmanager
def closing_files() -> Iterator[None]:
    """For a function that reads planes from their files, as its decorator: when it ends with an error, the files are closed.

    An array keeps its file open, and the frames of an error keep the arrays of every function that it came through. An error that
    one of these holds itself (to raise it later) stays with them until Python looks for such circles, and until then Windows
    neither deletes nor replaces the file. So the frames, which have all ended by now, let go of what they held. Around a part of a
    function this would do nothing for that function: its own frame still runs.
    """
    try:
        yield
    except BaseException as error:
        told, waiting = set[int](), list[BaseException | None]([error])
        while waiting:
            one = waiting.pop()
            if one is not None and id(one) not in told:
                told.add(id(one))
                traceback.clear_frames(one.__traceback__)
                waiting += [one.__cause__, one.__context__]
        raise


def _file_of(array: np.ndarray) -> mmap.mmap | None:
    view: Any = array
    while view is not None:  # a view of the array has the file through its base
        if (memory := getattr(view, "_mmap", None)) is not None:
            return memory
        view = getattr(view, "base", None)
    return None


def _unload(memory: mmap.mmap) -> None:
    if sys.platform == "win32":
        # Of pages that are not locked the call says so, and takes them out of the working set.
        pages = np.frombuffer(memory, np.uint8)
        ctypes.windll.kernel32.VirtualUnlock(ctypes.c_void_p(pages.ctypes.data), ctypes.c_size_t(pages.nbytes))
    elif (advice := getattr(mmap, "MADV_DONTNEED", None)) is not None:  # not in the public demo's browser
        memory.madvise(advice)


def label_areas(labels: np.ndarray) -> dict[int, int]:
    """How many pixels every nonzero label has, in label order."""
    areas: dict[int, int] = {}
    for rows in band_rows(labels.shape):
        for label, count in zip(*(part.tolist() for part in np.unique(labels[rows], return_counts=True)), strict=True):
            areas[label] = areas.get(label, 0) + count
        let_go(labels)
    areas.pop(0, None)
    return dict(sorted(areas.items()))


def save_plane(path: Path, plane: np.ndarray, dtype: type[np.generic]) -> None:
    """``np.save`` of a plane in this type, band by band where it is large: the file is the same."""
    if not in_bands(plane.shape):
        np.save(path, np.asarray(plane, dtype=dtype), allow_pickle=False)
        return
    saved = np.lib.format.open_memmap(path, mode="w+", dtype=dtype, shape=plane.shape)
    for rows in band_rows(plane.shape):
        saved[rows] = plane[rows]
        let_go(plane, saved)


def scratch_plane(shape: tuple[int, ...], dtype: type[np.generic], file: Path | None) -> np.ndarray:
    """An empty plane to write to: in memory, or in ``file`` where the field is large."""
    if file is None or not in_bands(shape):
        return np.zeros(shape, dtype)
    return np.lib.format.open_memmap(file, mode="w+", dtype=dtype, shape=shape)
