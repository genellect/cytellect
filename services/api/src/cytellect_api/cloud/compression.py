"""How a file is kept in object storage: as it is (`none`), or packed (`cyz`), which gives it back to the byte.

A file of any kind and size is packed in blocks of 4 MiB, each for itself, so that one of several gigabytes never lies in memory.
The values of an image have two, four or eight bytes, and the higher ones hardly change from one pixel to the next. So all first
bytes of a block are written first, then all second ones, and so on: zstd packs that better. How many bytes a value has (`width`)
is tried with each block, and neither the name nor the header of the file is asked:

    4 bytes   "CYZ1"
    8 bytes   the length of the file, the lowest byte first, as in all numbers here
    then for every 4 MiB of the file, and for what is left at its end:
    1 byte    the width: 1, 2, 4 or 8
    4 bytes   the length of what follows
    …         zstd, level 3, of the block. Bytes that are too few for a whole value stay at its end

zstd does not notice every byte that has changed. Whoever reads compares the SHA-256 of the file that comes out (restore).
"""

import hashlib
import struct
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

import imagecodecs
import numpy as np

from ..files import StoredFileDamaged

MAGIC, LEVEL = b"CYZ1", 3
BLOCK = 4 * 1024**2
WIDTHS = (1, 2, 4, 8)
SAMPLE = 64 * 1024
HEAD, PART = struct.Struct("<4sQ"), struct.Struct("<BI")
LARGEST_PART = BLOCK + BLOCK // 128  # zstd adds less than this to what it cannot make smaller.


def _together(block: bytes, width: int) -> bytes:
    """All first bytes of the values, then all second ones, and so on."""
    values = len(block) // width
    return block if width == 1 else np.frombuffer(block, np.uint8, values * width).reshape(-1, width).T.tobytes() + block[values * width:]


def _apart(block: bytes, width: int) -> bytes:
    values = len(block) // width
    return block if width == 1 else np.frombuffer(block, np.uint8, values * width).reshape(width, -1).T.tobytes() + block[values * width:]


def _width(block: bytes) -> int:
    """The width with which the beginning, the middle and the end of a block become smallest."""
    if len(block) > 3 * SAMPLE:
        last = (len(block) - SAMPLE) // 8 * 8
        block = b"".join(block[start:start + SAMPLE] for start in (0, last // 16 * 8, last))
    return min(WIDTHS, key=lambda width: len(imagecodecs.zstd_encode(_together(block, width), LEVEL)))


def _unpacked(part: bytes, width: int, length: int) -> bytes:
    """A block of at most so many bytes, from what follows its width and its length."""
    if width not in WIDTHS:
        raise StoredFileDamaged
    try:
        return _apart(imagecodecs.zstd_decode(part, out=length), width)
    except RuntimeError:  # What zstd does notice.
        raise StoredFileDamaged from None


def pack(source: Path, target: Path) -> dict[str, int | str]:
    """Write `target`, the packed form of `source`. Returns what is recorded of the two: the codec, the SHA-256 and the size of
    the file, and the size of what is kept. Each block is unpacked again and compared before it is written:
    ValueError("compression_failed") where it is another one, and then, as after any other error, there is no `target`."""
    length, digest, read = source.stat().st_size, hashlib.sha256(), 0
    try:
        with source.open("rb") as file, target.open("wb") as packed:
            packed.write(HEAD.pack(MAGIC, length))
            while block := file.read(BLOCK):
                digest.update(block)
                read += len(block)
                width = _width(block)
                part = imagecodecs.zstd_encode(_together(block, width), LEVEL)
                if _unpacked(part, width, len(block)) != block:
                    raise ValueError("compression_failed")
                packed.write(PART.pack(width, len(part)) + part)
            if read != length:  # The file was written to meanwhile.
                raise ValueError("compression_failed")
        return {"codec": "cyz", "sha256": digest.hexdigest(), "bytes": length, "stored_bytes": target.stat().st_size}
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def unpacked(source: Path) -> dict[str, int | str]:
    """The same record of a file that is kept as it is."""
    with source.open("rb") as file:
        digest, length = hashlib.file_digest(file, "sha256").hexdigest(), file.tell()
    return {"codec": "none", "sha256": digest, "bytes": length, "stored_bytes": length}


def _parts(pieces: Iterable[bytes], length: int) -> Iterator[bytes]:
    """The blocks of a packed file that is said to have `length` bytes."""
    rest, kept = iter(pieces), bytearray()

    def take(count: int) -> bytes:
        while len(kept) < count:
            piece = next(rest, None)
            if piece is None:
                raise StoredFileDamaged
            kept.extend(piece)
        taken = bytes(kept[:count])
        del kept[:count]
        return taken

    if HEAD.unpack(take(HEAD.size)) != (MAGIC, length):
        raise StoredFileDamaged
    for start in range(0, length, BLOCK):
        width, size = PART.unpack(take(PART.size))
        if size > LARGEST_PART:
            raise StoredFileDamaged
        yield _unpacked(take(size), width, min(BLOCK, length - start))
    if kept or any(rest):
        raise StoredFileDamaged


def unpacking(record: Mapping) -> int:
    """How many bytes of memory restore() takes at most: a block as it came, unpacked and put in its order, however large the file is."""
    return 5 * min(record["bytes"], BLOCK) + 4 * 1024**2


def restore(pieces: Iterable[bytes], record: Mapping, target: Path) -> None:
    """Write `target`, the file that is kept in `pieces` of any length and whose `codec`, `bytes` and `sha256` are recorded.
    StoredFileDamaged when anything else comes out, and then, as after any other error, there is no `target`. Never more than
    the recorded size is written."""
    digest, length, written = hashlib.sha256(), record["bytes"], 0
    try:
        if record["codec"] not in ("cyz", "none"):
            raise StoredFileDamaged
        with target.open("wb") as file:
            for part in _parts(pieces, length) if record["codec"] == "cyz" else pieces:
                written += len(part)
                if written > length:
                    raise StoredFileDamaged
                digest.update(part)
                file.write(part)
        if written != length or digest.hexdigest() != record["sha256"]:
            raise StoredFileDamaged
    except BaseException:
        target.unlink(missing_ok=True)
        raise
