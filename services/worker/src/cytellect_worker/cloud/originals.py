"""Packs the files that were chosen for an import, once it has ended (cytellect_api.cloud.originals). Nobody waits for it, and nothing
depends on it: what cannot be packed now stays as it was sent. So nothing is tried for long here, and no error goes further.
"""

import hashlib
import shutil
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Any

from cytellect_api.capacity import RESERVE_BYTES
from cytellect_api.cloud.compression import pack
from cytellect_api.cloud.originals import MOST
from cytellect_api.files import StorageError

from .bundle_store import _pieces

SECONDS = 120.0  # for all files of an import
BYTES_PER_SECOND = 40_000_000  # that are packed, sent and read again, at the least. A file that would take longer than what is left is not begun
TOGETHER = 256 * 1024**2  # bytes of files after which the service hears of them
AT_ONCE = 4  # files
WAITS = (1.0,)  # until a request is made for the second and last time


@dataclass(frozen=True)
class Original:
    number: int  # its place in the list of the import
    copy: int
    path: Path
    bytes: int


def _portions(files: Sequence[Original]) -> Iterator[list[Original]]:
    some: list[Original] = []
    for file in files:
        if some and (len(some) == MOST or sum(one.bytes for one in some) + file.bytes > TOGETHER):
            yield some
            some = []
        some.append(file)
    if some:
        yield some


def _packed(file: Original, place: Mapping[str, Any], target: Path) -> dict[str, Any] | None:
    """One file in its new object, which holds what was packed here: that is unpacked and compared while it is written (compression.pack)."""
    from .runner import send

    try:
        record = pack(file.path, target)
        send({"url": place["put"], "headers": place["headers"]}, target, WAITS)
        with target.open("rb") as packed:
            here = hashlib.file_digest(packed, "sha256").digest()
        there = hashlib.sha256()
        for piece in _pieces(place["get"]):
            there.update(piece)
        if there.digest() != here:
            return None
        return {"number": file.number, "copy": file.copy, **{name: record[name] for name in ("sha256", "bytes", "stored_bytes")}}
    except (StorageError, OSError, ValueError):
        return None
    finally:
        target.unlink(missing_ok=True)


def pack_originals(service: Any, files: Sequence[Original], folder: Path, worked: Callable[[], float], stopped: Event) -> None:
    """`worked`: for how many seconds this container has worked for the import by now. `stopped`: this container has to end."""
    from .runner import Refused

    end = time.monotonic() + SECONDS
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)

    def fits(file: Original) -> bool:
        """Whether there is the time, and room beside what may lie there already."""
        return file.bytes / BYTES_PER_SECOND <= end - time.monotonic() and 2 * file.bytes + RESERVE_BYTES <= shutil.disk_usage(folder).free

    try:
        for some in _portions(files):
            some = [file for file in some if fits(file)]
            if stopped.is_set() or sum(file.bytes for file in some) / BYTES_PER_SECOND > end - time.monotonic():
                return
            if not some:
                continue
            places = {one["number"]: one for one in service.ask("reading", {"pack": [{"number": file.number, "copy": file.copy} for file in some]}, waits=WAITS)["files"]}
            if not places:
                return  # Switched off, or somebody reads the import again by now.
            with ThreadPoolExecutor(AT_ONCE) as threads:
                done = [one for one in threads.map(lambda file: _packed(file, places[file.number], folder / str(file.number)),
                                                   [file for file in some if file.number in places]) if one is not None]
            service.ask("reading", {"packed": {"files": done, "seconds": round(worked(), 1)}}, waits=WAITS)
    except (Refused, StorageError):
        pass
    finally:
        shutil.rmtree(folder, ignore_errors=True)
