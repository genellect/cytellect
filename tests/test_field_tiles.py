"""Detection in tiles: the copy, its normalization and the joining of nuclei at the borders of tiles.

Real Fiji is not needed here: components above a level stand in for the detector, because what is found in a tile then does
not depend on the tile. How the real detector compares is in docs/validation.md.
"""
import ctypes
import json
from math import ceil as math_ceil
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from cytellect_analysis import engine, field_bands, field_tiles
from cytellect_analysis.field_tiles import (
    JoinedNuclei,
    Tile,
    copy_window,
    detector_levels,
    normalized,
    restored,
    tiles,
)
from cytellect_analysis.region_contracts import NuclearDetectorSpec
from cytellect_analysis.regions import _array_hash
from scipy import ndimage as ndi
from skimage.transform import resize

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"
NUCLEI = next((PUBLIC / "bbbc039/image").glob("IXMtest_A09*.tif"))


def components(plane: np.ndarray, level: float) -> np.ndarray:
    return ndi.label(plane > level, np.ones((3, 3), bool))[0].astype(np.uint32)


def same_regions(one: np.ndarray, other: np.ndarray) -> bool:
    """Whether two label images divide the plane in the same way, whatever numbers they use."""
    pairs = np.unique(np.stack([one.ravel(), other.ravel()]), axis=1)
    return len(pairs[0]) == len(np.unique(pairs[0])) == len(np.unique(pairs[1])) and bool(pairs[:, 0].sum() == 0)


@pytest.mark.parametrize("shape", [(1152, 1152), (1153, 4000), (300, 9001), (64, 10)])
def test_every_pixel_lies_in_one_core_and_every_window_around_its_core(shape):
    seen = np.zeros(shape, np.uint8)
    for tile in tiles(shape):
        seen[tile.core] += 1
        for core, window, length in zip(tile.core, tile.window, shape, strict=True):
            assert window.start == max(0, core.start - 128) and window.stop == min(length, core.stop + 128)
            assert core.start % 64 == 0 and window.stop - window.start <= 1408 + 64
    assert (seen == 1).all()
    with pytest.raises(ValueError, match="tile_size_invalid"):
        tiles(shape, core=100)


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
@pytest.mark.parametrize("shape", [(150, 211), (77, 90), (411, 600), (301, 423)])  # smaller, much smaller, larger, as it is
def test_a_window_of_the_copy_is_that_part_of_the_whole_copy(dtype, shape, monkeypatch):
    image = np.random.default_rng(4).integers(0, np.iinfo(dtype).max, (301, 423), dtype, endpoint=True)
    whole = np.rint(resize(image, shape, order=1, mode="reflect", clip=True, preserve_range=True, anti_aliasing=True)).astype(dtype)
    monkeypatch.setattr(field_tiles, "BAND_PIXELS", 20_000)  # several bands to a window
    differ = looked_at = 0
    for tile in tiles(shape, core=64, margin=64):
        seen = copy_window(image, shape, tile.window)
        assert seen.dtype == dtype and seen.shape == whole[tile.window].shape
        apart = np.abs(seen.astype(np.int64) - whole[tile.window])
        assert apart.max() <= 1  # a value halfway between two steps can be rounded either way
        differ, looked_at = differ + np.count_nonzero(apart), looked_at + seen.size
    assert differ <= looked_at * 1e-3 if shape[0] > image.shape[0] else differ == 0


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
def test_levels_are_those_of_a_run_on_the_whole_plane(dtype):
    values = np.random.default_rng(5).integers(3, 251, (143, 211), dtype)
    ordered, last = np.sort(values.ravel()), values.size - 1
    counts = np.bincount(values.ravel(), minlength=256)
    for percentiles in ((1.0, 99.8), (0.0, 100.0), (50.0, 75.0)):
        ranks = [int(np.floor(np.float32(last) * np.float32(p) / np.float32(100) + np.float32(0.5))) for p in percentiles]
        assert detector_levels(counts, percentiles) == tuple(float(ordered[rank]) for rank in ranks)
    plane = normalized(values, 10.0, 210.0)
    assert plane.dtype == np.float32 and plane.min() == 0 and plane.max() == pytest.approx((250 - 10) / 200)
    assert (normalized(values, 7.0, 7.0) == np.maximum(values.astype(np.float32) - 7, 0)).all()


@pytest.mark.parametrize("core", [64, 192])
def test_nuclei_of_a_public_image_are_whole_and_counted_once(core):
    image = tifffile.imread(NUCLEI)
    level = np.percentile(image, 80)
    whole = components(image, level)
    joined = JoinedNuclei(np.zeros(image.shape, np.uint32), 0.3)
    for tile in tiles(image.shape, core=core, margin=64):
        joined.add(tile, components(image[tile.window], level))
    joined.finish()
    assert same_regions(joined.labels, whole)
    areas = dict(zip(*(part.tolist() for part in np.unique(joined.labels, return_counts=True)), strict=True))
    assert joined.areas == {number: count for number, count in areas.items() if number}
    assert len(joined.areas) == whole.max()


# Rectangles of labels, to check the rules at a border: no picture of anything.
LEFT = Tile((slice(0, 64), slice(0, 64)), (slice(0, 64), slice(0, 80)))
RIGHT = Tile((slice(0, 64), slice(64, 128)), (slice(0, 64), slice(48, 128)))


def join(first: np.ndarray, second: np.ndarray, overlap: float = 0.3) -> JoinedNuclei:
    joined = JoinedNuclei(np.zeros((64, 128), np.uint32), overlap)
    joined.add(LEFT, first)
    joined.add(RIGHT, second)
    joined.finish()
    return joined


def rectangle(rows: slice, columns: slice, offset: int = 0) -> np.ndarray:
    labels = np.zeros((64, 80), np.uint32)
    labels[rows, slice(max(0, columns.start - offset), max(0, columns.stop - offset))] = 1
    return labels


def test_one_nucleus_that_two_tiles_saw_differently_is_kept_once_as_the_larger():
    # Its centre lies in the core of each tile, as each tile sees it.
    joined = join(rectangle(slice(10, 30), slice(50, 76)), rectangle(slice(10, 31), slice(54, 79), 48))
    assert joined.areas == {1: 20 * 26, 2: 21 * 25} or list(joined.areas.values()) == [21 * 25]
    assert np.unique(joined.labels).size == 2 and joined.dropped == 1
    assert np.count_nonzero(joined.labels) == 21 * 25


def test_a_nucleus_that_each_tile_leaves_to_the_other_is_taken_from_one_of_them():
    joined = join(rectangle(slice(10, 30), slice(56, 74)), rectangle(slice(10, 30), slice(54, 73), 48))
    assert np.count_nonzero(joined.labels) == 20 * 18 and joined.beside == 1 and joined.dropped == 0


def test_pieces_of_an_object_wider_than_a_tile_are_put_together():
    joined = join(rectangle(slice(5, 25), slice(8, 80)), rectangle(slice(5, 25), slice(48, 120), 48))
    assert np.unique(joined.labels).tolist() == [0, 1] and joined.joined == 1
    assert np.count_nonzero(joined.labels) == 20 * 112 == joined.areas[1]


def test_neighbours_that_share_little_both_stay():
    joined = join(rectangle(slice(10, 30), slice(40, 66)), rectangle(slice(10, 30), slice(62, 90), 48))
    assert sorted(np.unique(joined.labels, return_counts=True)[1].tolist())[:2] == [20 * 24, 20 * 26]


def test_labels_return_to_the_pixels_of_the_image():
    coarse = np.array([[7, 0, 9], [7, 9, 9]], np.uint32)
    target, numbers = np.zeros((5, 7), np.uint32), np.arange(10, dtype=np.uint32) * 100_000
    restored(coarse, (5, 7), target, numbers)
    np.testing.assert_array_equal(target, engine._nuclear_labels_to_original(coarse, (5, 7)) * 100_000)


@pytest.fixture
def standing_in(tmp_path, monkeypatch):
    """The components of a plane above a level in place of Fiji. Returns the requests."""
    requests = []
    monkeypatch.setattr(engine, "runtime_info", lambda executable: (tmp_path, tmp_path, {"model": {"sha256": "a" * 64}, "plugins": []}))
    monkeypatch.setattr(engine, "_sha", lambda path: "b" * 64)

    def execute(output, runtime, java, scratch):
        request = json.loads((output / "request.json").read_text())
        plane = tifffile.imread(output / "nuclear.tif")
        requests.append((request, plane))
        assert plane.dtype == np.float32 and request["normalized"] is True
        tifffile.imwrite(output / "nuclei.tif", components(plane, 0.4).astype(np.float32), photometric="minisblack")
        (output / "engine-result.json").write_text(json.dumps({
            "operation": "nuclear-only", "model": "Versatile (fluorescent nuclei)", "parameters": request["detector"]}))
        return engine._assets()

    monkeypatch.setattr(engine, "_execute_bridge", execute)
    return requests


def test_a_field_beyond_4096_pixels_is_detected_in_tiles(tmp_path, standing_in):
    tile = tifffile.imread(NUCLEI)
    image = np.tile(tile, (3, math_ceil(4200 / tile.shape[1])))[:1300, :4200]  # a public image beside itself
    np.save(tmp_path / "plane.npy", image)
    plane = np.load(tmp_path / "plane.npy", mmap_mode="r")
    labels, info = engine.detect_nuclei(plane, NuclearDetectorSpec(), tmp_path / "out", "fixed")
    low, high = detector_levels(np.bincount(image.ravel()), (1.0, 99.8))
    assert same_regions(np.asarray(labels), components(normalized(image, low, high), 0.4))
    assert isinstance(labels, np.memmap) and labels.dtype == np.uint32
    assert np.array_equal(np.unique(labels), np.arange(labels.max() + 1))
    assert len(standing_in) == len(tiles(image.shape)) == 8 == info["detection_tiles"]["count"]
    assert info["nuclear_detector_protocol_version"] == "1.3.0" and info["detection_resize_applied"] is False
    assert info["input_sha256"] == info["detection_input_sha256"] == _array_hash(image, "<u2")
    assert info["canonical_labels_sha256"] == _array_hash(np.asarray(labels), "<u4")
    assert sorted(path.name for path in (tmp_path / "out").iterdir()) == ["engine-result.json", engine.LARGE_LABELS, "request.json"]
    assert "requested_detection_max_side_px" not in info


def test_a_small_image_is_enlarged_only_when_asked_for_tiles(tmp_path, standing_in):
    image = tifffile.imread(NUCLEI)
    side = 4 * max(image.shape)
    shape = engine.nuclear_detection_shape(image.shape, detection_max_side=side, in_tiles=True)
    assert max(shape) == side and engine.nuclear_detection_shape(image.shape, detection_max_side=side) == image.shape
    labels, info = engine.detect_nuclei(image, NuclearDetectorSpec(), tmp_path / "out", "fixed", detection_max_side=side, in_tiles=True)
    assert labels.shape == image.shape and not isinstance(labels, np.memmap) and labels.any()
    assert info["coordinate_transform"]["detection_shape_yx"] == list(shape)
    assert info["requested_detection_max_side_px"] == side and info["detection_tiles"]["count"] == len(standing_in) > 1
    assert not (tmp_path / "out" / engine.LARGE_LABELS).exists()


def test_the_copy_of_a_huge_field_keeps_the_work_within_a_run():
    shape = engine.nuclear_detection_shape((60_000, 50_000))
    assert shape[0] * shape[1] <= 1.0001 * engine.MAX_COPY_PIXELS and shape[0] / shape[1] == pytest.approx(1.2, rel=1e-3)
    assert engine.nuclear_detection_shape((10_000, 9_000)) == (10_000, 9_000)
    assert engine.nuclear_detection_shape((10_000, 9_000), detection_max_side=5_000) == (5_000, 4_500)


def test_bands_cover_a_plane_and_let_go_keeps_its_values(tmp_path, monkeypatch):
    monkeypatch.setattr(field_bands, "BAND_PIXELS", 1000)
    values = np.random.default_rng(6).integers(0, 90, (77, 40), np.uint32)
    field_bands.save_plane(tmp_path / "bands.npy", values, np.uint32)
    monkeypatch.undo()
    field_bands.save_plane(tmp_path / "whole.npy", values, np.uint32)
    assert (tmp_path / "bands.npy").read_bytes() == (tmp_path / "whole.npy").read_bytes()
    saved = np.load(tmp_path / "bands.npy", mmap_mode="r")
    assert [rows for rows in field_bands.band_rows(saved.shape, 1000, 8)] == [slice(start, min(77, start + 24)) for start in range(0, 77, 24)]
    field_bands.let_go(saved, np.asarray(saved)[3:], values)
    np.testing.assert_array_equal(saved, values)
    ids, counts = np.unique(values, return_counts=True)
    assert field_bands.label_areas(saved) == {int(number): int(count) for number, count in zip(ids, counts, strict=True) if number}


def test_windows_takes_the_pages_of_a_file_out_by_unlocking_all_of_them(tmp_path, monkeypatch):
    np.save(tmp_path / "plane.npy", np.arange(12_000).reshape(100, 120))
    plane, calls = np.load(tmp_path / "plane.npy", mmap_mode="r"), []
    kernel = SimpleNamespace(VirtualUnlock=lambda address, size: calls.append((address.value, size.value)))
    monkeypatch.setattr(field_bands, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(field_bands, "ctypes", SimpleNamespace(windll=SimpleNamespace(kernel32=kernel), c_void_p=ctypes.c_void_p,
                                                               c_size_t=ctypes.c_size_t))
    field_bands.let_go(plane[10:20, 5:])
    (start, size), = calls
    assert start <= plane.ctypes.data and plane.ctypes.data + plane.nbytes <= start + size
