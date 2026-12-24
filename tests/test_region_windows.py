"""The part of the image a step reads for one region, on the earlier and on the new path."""
import numpy as np
import pytest
from cytellect_analysis.masks import region_boxes
from cytellect_analysis.region_windows import grown, inside, region_windows

BOTH = pytest.mark.parametrize("paths", [",", "measurement"])


@pytest.fixture
def labels():
    found = np.zeros((9, 12), np.uint32)
    found[0:3, 0:4] = 7  # touches two borders
    found[1:6, 5:9] = 2
    found[2:5, 6:8] = 0  # a hole
    found[3, 6] = 4_000_000_000  # one pixel, inside the box of another region
    found[7, 0] = found[8, 10] = 3  # two separate parts
    return found


@BOTH
def test_every_label_has_a_window_that_holds_all_of_it(paths, labels, monkeypatch):
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", paths)
    windows = region_windows(labels)
    assert list(windows) == [2, 3, 7, 4_000_000_000]
    image = np.arange(labels.size).reshape(labels.shape)
    for label, window in windows.items():
        np.testing.assert_array_equal(image[window][labels[window] == label], image[labels == label])
    assert region_windows(np.zeros((4, 4), np.uint32)) == {}


def test_only_the_new_path_reads_less_than_the_whole_image(labels, monkeypatch):
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", ",")
    assert set(map(str, region_windows(labels).values())) == {str((slice(0, 9), slice(0, 12)))}
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", "measurement")
    assert region_windows(labels) == region_boxes(labels)


@BOTH
@pytest.mark.parametrize("margin", [0, 1, 4, 50])
def test_a_window_grown_and_found_again_is_the_same_place(paths, margin, labels, monkeypatch):
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", paths)
    image = np.arange(labels.size).reshape(labels.shape)
    for window in region_windows(labels).values():
        outer = grown(window, margin, labels.shape)
        padded = np.pad(image, margin, constant_values=-1)[window[0].start:window[0].stop + 2 * margin,
                                                           window[1].start:window[1].stop + 2 * margin]
        np.testing.assert_array_equal(image[outer].ravel(), padded[padded >= 0])
        np.testing.assert_array_equal(image[outer][inside(window, outer)], image[window])
