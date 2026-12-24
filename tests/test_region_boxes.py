"""Reading a region inside its bounding box gives exactly what reading the whole field gives (#317)."""
import numpy as np
import pytest
from cytellect_analysis.masks import region_boxes


def _labels(dtype):
    labels = np.zeros((9, 12), dtype=dtype)
    labels[0:3, 0:4] = 7  # touches two borders
    labels[1:6, 5:9] = 2
    labels[2:5, 6:8] = 0  # a hole: the box holds pixels that are not the region
    labels[3, 6] = 4_000_000_000 if dtype == np.uint32 else 60_000  # a sparse label inside another region's box
    labels[8, 11] = 1  # one pixel in the corner
    labels[7, 0] = labels[8, 10] = 3  # two separate parts
    return labels


@pytest.mark.parametrize("dtype", [np.uint16, np.uint32])
def test_the_same_pixels_in_the_same_order(dtype):
    labels = _labels(dtype)
    image = np.arange(labels.size, dtype=np.uint16).reshape(labels.shape)
    boxes = region_boxes(labels)
    assert list(boxes) == [int(value) for value in np.unique(labels) if value]
    for label, box in boxes.items():
        np.testing.assert_array_equal(image[box][labels[box] == label], image[labels == label])
        whole = labels == label
        touches = whole[0].any() or whole[-1].any() or whole[:, 0].any() or whole[:, -1].any()
        assert touches == (box[0].start == 0 or box[1].start == 0 or box[0].stop == 9 or box[1].stop == 12)


def test_an_empty_field_has_no_box():
    assert region_boxes(np.zeros((4, 4), np.uint32)) == {}
