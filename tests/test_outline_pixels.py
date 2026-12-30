"""A drawn outline holds the pixels that skimage.draw.polygon gives it, whatever its form, and a long one is filled at once.

Most outlines are made (合成): numbers that try the rounding. The others are those of registered public images."""
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from cytellect_analysis import outline_pixels as module
from cytellect_analysis.masks import contours, polygon_window
from cytellect_analysis.outline_pixels import outline_pixels
from skimage import draw

OUTLINES = Path(__file__).resolve().parents[1] / "fixtures/public/baseline/outlines.npz"


def assert_same(corners, shape):
    """`corners`: x and y, with whole numbers at the centres of the pixels."""
    corners = np.asarray(corners, float)
    expected, found = np.zeros(shape, bool), np.zeros(shape, bool)
    expected[draw.polygon(corners[:, 1], corners[:, 0], shape)] = True
    (top, left), mask = outline_pixels(corners[:, 1], corners[:, 0], shape)
    found[top:top + mask.shape[0], left:left + mask.shape[1]] = mask
    np.testing.assert_array_equal(found, expected, err_msg=repr((corners.tolist(), shape)))


NEAR = [0, 1e-13, -1e-13, 9.9e-13, 1.01e-12, -1.01e-12, 1e-9]
KINDS = {
    "anywhere": lambda random, p: p,
    "on the centres": lambda random, p: np.rint(p),
    "on the borders between pixels": lambda random, p: np.rint(p) + 0.5,
    "on halves and quarters": lambda random, p: np.rint(p * 4) / 4,
    "on tenths, which are no binary numbers": lambda random, p: np.rint(p * 10) / 10,
    "beside the centres": lambda random, p: np.rint(p) + random.choice(NEAR, p.shape),
    "with corners twice": lambda random, p: p[np.sort(random.integers(0, len(p), 2 * len(p)))],
    "back and forth along the rows": lambda random, p: np.column_stack([p[:, 0], np.rint(p[:, 1] / 5) * 5]),
    "on one line through centres": lambda random, p: np.outer(random.integers(0, 20, len(p)) * random.choice([1, 1 / 3, 0.1]), random.integers(1, 9, 2)),
    "outside of the image": lambda random, p: p * 3 - 40,
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("block", [None, 200])
def test_any_outline_has_the_pixels_of_skimage(kind, block, monkeypatch):
    if block:  # as an image of many bands, and an outline of very many crossings
        monkeypatch.setattr(module, "BLOCK_PIXELS", block)
        monkeypatch.setattr(module, "CROSSINGS_AT_ONCE", 7)
    random = np.random.default_rng([*KINDS].index(kind))
    for _ in range(300 if block is None else 60):  # mostly crossing themselves
        height, width = random.integers(1, 60, 2)
        corners = random.uniform(0, 1, (random.choice([3, 4, 5, 9, 40]), 2)) * (width, height)
        assert_same(KINDS[kind](random, corners), (height, width))


def test_the_outlines_of_public_images_have_the_pixels_of_skimage():
    with np.load(OUTLINES) as saved:
        for name in ("bbbc013/A06/nuclei", "actd/40x_1.4_Rep3_ActD1_20211201_01_171/nucleoli", "plk1/CP-CC9-R1-01_A23_F005/nuclei"):
            labels, drawn = saved[name], 0
            for item in contours(labels)[::4]:
                corners = np.array(item["points"])
                for points in (corners, np.round(corners, 2), corners[::3]):  # of the file, as sent by a page, with a corner every 3 pixels
                    if len(points) > 2:
                        assert_same(points - 0.5, labels.shape)
                        drawn += 1
            assert drawn > 25


def test_the_part_of_the_image_is_as_large_as_the_pixels():
    window, inside = polygon_window((150, 200), [[3.5, 7.5], [90.5, 7.5], [90.5, 60.5], [3.5, 60.5]])
    assert window == (slice(7, 61), slice(3, 91)) and inside.all() and inside.shape == (54, 88)
    with pytest.raises(ValueError, match="empty_polygon"):
        polygon_window((150, 200), [[10.1, 0], [10.2, 0], [10.2, 150], [10.1, 150]])


def test_the_longest_outline_does_not_stop_the_other_threads():
    """10,000 corners back and forth across a field of 2,304 pixels: skimage takes minutes, and nothing else runs meanwhile."""
    side, corners = 2304, 10_000
    drawing = np.column_stack([np.linspace(0, side, corners), np.where(np.arange(corners) % 2, side, 0)])
    drawing[-1] = side, side / 3
    ended, longest = threading.Event(), [0.0]

    def another():
        last = time.monotonic()
        while not ended.is_set():
            time.sleep(0.005)
            now = time.monotonic()
            longest[0], last = max(longest[0], now - last), now

    thread = threading.Thread(target=another)
    thread.start()
    try:
        polygon_window((side, side), drawing)
    finally:
        ended.set()
        thread.join()
    assert longest[0] < 5  # 0.02 here; the rest is for a slow computer
