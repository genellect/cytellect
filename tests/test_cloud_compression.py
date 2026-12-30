"""The form in which the Web service keeps files in object storage (cytellect_api/cloud/compression.py): every file comes back to
the byte, whatever it is and however large, or it is refused."""

import hashlib
import json
import struct
import tracemalloc
from pathlib import Path

import imagecodecs
import numpy as np
import pytest
import tifffile
from cytellect_api.cloud import compression
from cytellect_api.cloud.compression import BLOCK, pack, restore, unpacking
from cytellect_api.files import StoredFileDamaged
from traced_memory import start_tracing

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"
EIGHT = PUBLIC / "bbbc013/A01-gfp.tif"
SIXTEEN = PUBLIC / "bbbc039/image/IXMtest_A09_s1_w1CE70AD49-290D-4312-82E6-CDC717F32637.tif"
PACKED_TIFF = PUBLIC / "nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif"


def in_pieces(data, size=1024**2):
    return (data[start:start + size] for start in range(0, len(data), size))


@pytest.fixture
def kept(tmp_path):
    """Packs bytes, or a file. What is recorded, and what is kept."""
    def run(content):
        source = content
        if not isinstance(content, Path):
            source = tmp_path / "source"
            source.write_bytes(content)
        target = tmp_path / "kept.cyz"
        return pack(source, target), target.read_bytes()
    return run


@pytest.fixture
def back(tmp_path):
    """The file that comes out; none may be left where it was refused."""
    def run(stored, record, size=1024**2):
        target = tmp_path / "back"
        try:
            restore(in_pieces(stored, size), record, target)
        except BaseException:
            assert not target.exists()
            raise
        return target.read_bytes()
    return run


def saved_array(folder, plane):
    np.save(folder / "plane.npy", plane, allow_pickle=False)
    return folder / "plane.npy"


# Every type that the plane of an image can have, from the values of a registered public image.
TYPES = ("uint8", "int8", "uint16", "int16", "uint32", "int32", "uint64", "int64", "float16", "float32", "float64", "bool")


@pytest.mark.parametrize("name", TYPES)
def test_a_plane_of_any_type_comes_back_byte_for_byte(kept, back, tmp_path, name):
    plane = (tifffile.imread(SIXTEEN) // 16).astype(name)
    if np.dtype(name).kind == "f":
        plane[0, :3] = np.nan, np.inf, -np.inf
    path = saved_array(tmp_path, plane)
    record, stored = kept(path)
    content = path.read_bytes()
    assert record == {"codec": "cyz", "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content), "stored_bytes": len(stored)}
    assert back(stored, record) == content


@pytest.mark.parametrize("path", [EIGHT, SIXTEEN, PACKED_TIFF, Path(__file__), PUBLIC / "allowlist.json"], ids=lambda path: path.name)
def test_a_file_of_any_kind_comes_back_byte_for_byte(kept, back, path):
    record, stored = kept(path)
    assert back(stored, record) == path.read_bytes()
    assert record["bytes"] == path.stat().st_size and record["stored_bytes"] <= record["bytes"] * 1.01


@pytest.mark.parametrize("length", [0, 1, 7, 8, 9, 3 * compression.SAMPLE, 3 * compression.SAMPLE + 1, BLOCK - 1, BLOCK, BLOCK + 1, 2 * BLOCK + 3])
def test_a_file_of_any_length_comes_back_however_its_pieces_arrive(kept, back, length):
    content = (SIXTEEN.read_bytes() * (length // SIXTEEN.stat().st_size + 1))[:length]
    record, stored = kept(content)
    for size in (1024**2, 65_537, len(stored)) if length > 100 else (1, 5, 1024):
        assert back(stored, record, size) == content


def test_a_block_that_cannot_be_made_smaller_comes_back(kept, back):
    """As those of a large JPEG: what is kept of it is longer than the block."""
    noise = np.random.default_rng(1).bytes(BLOCK + 1000)
    record, stored = kept(noise)
    assert len(stored) > len(noise) and back(stored, record) == noise


def test_the_bytes_of_a_value_are_packed_together(kept, tmp_path):
    """No rule by names has to know which files hold pixels, and of how many bytes: a TIFF can hold any of them."""
    plane = tifffile.imread(SIXTEEN)
    for name, width, gain in (("uint8", 1, 1), ("uint16", 2, 1.1), ("float32", 4, 1.2), ("uint32", 4, 1.3), ("float64", 8, 1.7)):
        path = saved_array(tmp_path, (plane // 16 if width == 1 else plane).astype(name))
        record, stored = kept(path)
        plain = len(imagecodecs.zstd_encode(path.read_bytes(), compression.LEVEL)) + compression.HEAD.size + compression.PART.size
        assert stored[12] == width and record["stored_bytes"] * gain <= plain, name
    # The files of microscopes begin with long texts, which say nothing about the pixels behind them.
    text = (PUBLIC.parents[1] / "packages/contracts/openapi.json").read_bytes()[:100_001]
    assert kept(text + SIXTEEN.read_bytes() * 3)[1][12] == 2
    # Each block has its own width: here one of single bytes and one of values of eight.
    mixed = EIGHT.read_bytes()[:BLOCK // 16] * 16 + (plane.astype(np.float64).tobytes() * 2)[:BLOCK]
    first, second = kept(mixed[:BLOCK])[0]["stored_bytes"], kept(mixed[BLOCK:])[0]["stored_bytes"]
    assert kept(mixed)[0]["stored_bytes"] == first + second - compression.HEAD.size


def by_hand(stored):
    """Unpacks as contracts.md §5.2 describes the form, without the code that packs."""
    assert stored[:4] == b"CYZ1"
    length, place, found = int.from_bytes(stored[4:12], "little"), 12, bytearray()
    while place < len(stored):
        width, size = stored[place], int.from_bytes(stored[place + 1:place + 5], "little")
        block = imagecodecs.zstd_decode(stored[place + 5:place + 5 + size])
        values, place, apart = len(block) // width, place + 5 + size, bytearray(block)
        for byte in range(width):
            apart[byte:values * width:width] = block[byte * values:(byte + 1) * values]
        found += apart
        assert len(block) == 4 * 1024**2 or place == len(stored)
    assert len(found) == length
    return bytes(found)


def test_the_form_is_the_one_that_is_written_down(kept):
    for content in (tifffile.imread(SIXTEEN)[:40, :40].tobytes() + b"abc", b"text", b"", SIXTEEN.read_bytes() * 6):
        assert by_hand(kept(content)[1]) == content


def test_the_widths_are_tried_with_a_part_of_a_large_block(kept, monkeypatch):
    encode, given = imagecodecs.zstd_encode, []
    monkeypatch.setattr(compression.imagecodecs, "zstd_encode", lambda data, level: given.append(len(data)) or encode(data, level))
    kept((SIXTEEN.read_bytes() * 6)[:BLOCK])
    assert max(given) == BLOCK and sum(given) < 1.25 * BLOCK


# Packed by the first version: thirty values of one, two, four and eight bytes, and three bytes that are left over.
FIRST_VERSION = {
    1: "43595a312100000000000000012a00000028b52ffd202109010000050a0f141901060b10151a02070c11161b03080d12171c04090e131800656e64",
    2: "43595a313f00000000000000023200000028b52ffd203f4d0100240200050a0f141901060b10151a02070c11161b03080d12171c04090e13180065026e64"
       "0100b8c113",
    4: "43595a317b00000000000000043600000028b52ffd207b6d0100440200050a0f141901060b10151a02070c11161b03080d12171c04090e131800020304656e"
       "640314001a727702",
    8: "43595a31f300000000000000083c00000028b52ffd20f39d0100840200050a0f141901060b10151a02070c11161b03080d12171c04090e1318000203040506"
       "0708656e640714001a724c8e9d07",
}


@pytest.mark.parametrize("width", FIRST_VERSION)
def test_what_the_first_version_kept_can_still_be_read(back, width):
    values = np.arange(30, dtype=np.uint64) * 5 % 29 + np.uint64(0x0807060504030200 % 256**width)
    content, stored = values.astype(f"<u{width}").tobytes() + b"end", bytes.fromhex(FIRST_VERSION[width])
    assert stored[12] == width
    assert back(stored, {"codec": "cyz", "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}) == content


@pytest.mark.parametrize("codec", ["cyz", "none"])
def test_a_changed_byte_is_found(kept, back, codec):
    """Also in the numbers before a block, and in what zstd takes as it is. Some bits of zstd mean nothing: then it is the file all
    the same, and never another one."""
    content = tifffile.imread(EIGHT)[300:310, 300:330].tobytes()
    record, stored = kept(content)
    if codec == "none":
        record, stored = {**record, "codec": "none"}, content
    assert back(stored, record) == content
    meaningless = []
    for place in range(len(stored)):
        for change in (1, 128):
            changed = bytearray(stored)
            changed[place] ^= change
            try:
                assert back(bytes(changed), record) == content
            except StoredFileDamaged as damaged:
                assert str(damaged) == "stored_file_damaged"
            else:
                meaningless.append((place, change))
    assert len(meaningless) <= (3 if codec == "cyz" else 0)
    for other in (*(stored[:length] for length in range(len(stored))), stored + b"\0", stored + stored):
        with pytest.raises(StoredFileDamaged):
            back(other, record)


def test_another_file_than_the_recorded_one_is_refused(kept, back):
    record, stored = kept(b"what was saved")
    for other in ({"sha256": hashlib.sha256(b"what was sent").hexdigest()}, {"bytes": 13}, {"bytes": 15}, {"codec": "none"}, {"codec": "gzip"}):
        with pytest.raises(StoredFileDamaged):
            back(stored, {**record, **other})


def packed_by_hand(length, *parts):
    return b"CYZ1" + struct.pack("<Q", length) + b"".join(struct.pack("<BI", width, len(part)) + part for width, part in parts)


@pytest.mark.parametrize("stored", [
    pytest.param(packed_by_hand(2**62), id="a-length-that-no-disk-has"),
    pytest.param(packed_by_hand(1000, (1, imagecodecs.zstd_encode(bytes(64 * BLOCK), 1))), id="a-block-that-unpacks-to-256-MiB"),
    pytest.param(packed_by_hand(1000, (3, imagecodecs.zstd_encode(bytes(1000), 1))), id="a-width-that-there-is-not"),
    pytest.param(packed_by_hand(1000, (0, imagecodecs.zstd_encode(bytes(1000), 1))), id="no-width"),
    pytest.param(b"CYZ2" + packed_by_hand(1000, (1, imagecodecs.zstd_encode(bytes(1000), 1)))[4:], id="another-form"),
])
def test_what_another_program_wrote_takes_no_memory(back, stored):
    """The containers of the analysis write objects with an address alone, so a length in one is only what it says."""
    record = {"codec": "cyz", "sha256": hashlib.sha256(bytes(1000)).hexdigest(), "bytes": 1000}
    start_tracing()
    try:
        for size in (record["bytes"], int.from_bytes(stored[4:12], "little")):
            with pytest.raises(StoredFileDamaged):
                back(stored, {**record, "bytes": size})
        assert tracemalloc.get_traced_memory()[1] < 4 * BLOCK
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("length", [0, 1000, BLOCK // 3, BLOCK, 3 * BLOCK + 5])
def test_unpacking_takes_no_more_memory_than_is_counted_for_it(tmp_path, length):
    """In a container it waits until so much is free (cytellect_api/cloud/cache.py). Half a block of noise is as large as it was."""
    noise = np.random.default_rng(1).bytes(length // 2)
    (tmp_path / "source").write_bytes((noise + bytes(length - len(noise)))[::-1])
    record = pack(tmp_path / "source", tmp_path / "kept")
    start_tracing()
    try:
        restore(in_pieces((tmp_path / "kept").read_bytes()), record, tmp_path / "back")
        taken = tracemalloc.get_traced_memory()[1] - record["stored_bytes"]  # What the storage would send is in memory here.
    finally:
        tracemalloc.stop()
    assert taken <= unpacking(record) <= 5 * BLOCK + 4 * 1024**2


def test_a_large_file_is_never_in_memory(tmp_path):
    source, stored, target = tmp_path / "source", tmp_path / "kept.cyz", tmp_path / "back"
    with source.open("wb") as file:
        file.truncate(40 * BLOCK)

    def pieces():
        with stored.open("rb") as file:
            while piece := file.read(1024**2):
                yield piece

    start_tracing()
    try:
        record = pack(source, stored)
        restore(pieces(), record, target)
        assert tracemalloc.get_traced_memory()[1] < 6 * BLOCK
    finally:
        tracemalloc.stop()
    assert target.stat().st_size == record["bytes"] == 40 * BLOCK and record["stored_bytes"] < BLOCK


@pytest.mark.parametrize("codec", ["cyz", "none"])
def test_an_answer_that_does_not_end_fills_neither_the_memory_nor_the_disk(tmp_path, codec):
    taken = 0

    def endless():
        nonlocal taken
        if codec == "cyz":  # One block, of 4 GiB.
            yield b"CYZ1" + struct.pack("<QBI", 5000, 1, 2**32 - 1)
        while taken < 1000:
            taken += 1
            yield bytes(1000)

    with pytest.raises(StoredFileDamaged):
        restore(endless(), {"codec": codec, "sha256": hashlib.sha256(bytes(5000)).hexdigest(), "bytes": 5000}, tmp_path / "back")
    assert taken <= 6 and list(tmp_path.iterdir()) == []


def test_what_does_not_come_back_is_not_kept(tmp_path, monkeypatch):
    source, target, encode = tmp_path / "source", tmp_path / "kept.cyz", imagecodecs.zstd_encode
    source.write_bytes(EIGHT.read_bytes())
    with monkeypatch.context() as patch:
        patch.setattr(compression.imagecodecs, "zstd_encode", lambda data, level: encode(bytes(data[:-1]) + b"\7", level))
        with pytest.raises(ValueError, match="^compression_failed$"):
            pack(source, target)
    assert not target.exists()

    class Growing(type(source)):
        """A file that another program still writes to: longer than it was when it was asked."""

        def stat(self, **options):
            return type("Status", (), {"st_size": source.stat(**options).st_size - 1})()

    with pytest.raises(ValueError, match="^compression_failed$"):
        pack(Growing(source), target)
    with pytest.raises(FileNotFoundError):
        pack(tmp_path / "absent", target)
    assert not target.exists()


def test_the_record_can_be_saved_in_the_database(kept):
    record, _ = kept(b"text")
    assert json.loads(json.dumps(record)) == record
