"""A sign after every finished step of long work: a run of a model, a band of rows, the values of a region, a piece of a file.

The worker takes an analysis to hang when nothing has been finished for a long time. How long the whole of it may take is not
limited: that follows the fields, their pixels, nuclei and colours, and most of these are not known when it starts.
"""
from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import IO

PIECE_BYTES = 1024 * 1024
_sign: Path | None = None  # a process runs one job at a time
_given = 0.0


@contextmanager
def signs_go_to(file: Path) -> Iterator[None]:
    """Within this, every step touches the file, but not more than once a second."""
    global _sign, _given
    _sign, _given = file, 0.0
    try:
        yield
    finally:
        _sign = None
        with suppress(OSError):
            file.unlink(missing_ok=True)


def step_done() -> None:
    global _given
    if _sign is not None and (now := time.monotonic()) - _given >= 1:
        _given = now
        with suppress(OSError):
            _sign.touch()


def copy_stream(source: IO[bytes], target: IO[bytes]) -> None:
    """Every piece is a step: the images of an export can take hours, most of all into its ZIP."""
    while piece := source.read(PIECE_BYTES):
        target.write(piece)
        step_done()


def copy_file(source: Path, target: Path) -> None:
    with source.open("rb") as opened, target.open("wb") as written:
        copy_stream(opened, written)
