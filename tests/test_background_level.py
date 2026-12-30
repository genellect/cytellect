"""Background level 2.0.0 (background_level.py) on registered public images: calculated again by hand, on pieces of them in
which protocol 1.0.0 finds nothing, and with a border, fractions and missing pixels."""
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import background_level as module
from cytellect_analysis.background_candidate import Occupied, automatic_background
from cytellect_analysis.background_level import BLOCK_PX, DARK, NO_FREE_BLOCK, background_levels
from test_background_candidate import FIELDS

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"


def fields():
    """Every stain of the registered fields with the nuclei that were saved for them."""
    with np.load(PUBLIC / "baseline/outlines.npz") as saved:
        for name, files in FIELDS.items():
            for file in files:
                yield file, tifffile.imread(PUBLIC / file), saved[f"{name}/nuclei"]


def background_level(image, regions):
    return background_levels({"colour": image}, regions)["colour"]


def by_hand(image, labels):
    """The definition of docs/methods.md, block by block and pixel by pixel."""
    rows, columns = np.nonzero(labels)
    levels = []
    for top in range(0, image.shape[0] - 15, 16):
        for left in range(0, image.shape[1] - 15, 16):
            y, x = np.mgrid[top:top + 16, left:left + 16]
            around = (rows > top - 9) & (rows < top + 24) & (columns > left - 9) & (columns < left + 24)
            far = np.full((16, 16), np.inf)
            for r, c in zip(rows[around], columns[around], strict=True):
                far = np.minimum(far, (y - r) ** 2 + (x - c) ** 2)
            free = image[top:top + 16, left:left + 16][far > 64]
            if free.size >= 128 and free.min() < free.max():
                levels.append(sorted(free.tolist())[(free.size - 1) // 2] / 2 + sorted(free.tolist())[free.size // 2] / 2)
    levels.sort()
    place = .05 * (len(levels) - 1)
    low = int(place)
    return levels[low] + (place - low) * (levels[min(low + 1, len(levels) - 1)] - levels[low]), len(levels)


def test_the_level_is_the_definition_calculated_again():
    for file, image, labels in fields():
        piece = image[:320, :320], labels[:320, :320]
        found = background_level(*piece)
        level, blocks = by_hand(*piece)
        assert found.level == pytest.approx(level, abs=1e-9), file
        assert (found.blocks, found.of, found.reason) == (blocks, 400, None)
    assert (BLOCK_PX, DARK) == (16, .05)


def test_small_and_dense_pieces_have_a_level_where_the_earlier_protocol_finds_none():
    earlier = now = pieces = 0
    for _, image, labels in fields():
        whole = background_level(image, labels).level
        for top in range(0, image.shape[0] - 127, 128):
            for left in range(0, image.shape[1] - 127, 128):
                piece, nuclei = image[top:top + 128, left:left + 128], labels[top:top + 128, left:left + 128]
                found = background_level(piece, nuclei)
                pieces += 1
                earlier += automatic_background(piece, nuclei)[0] is not None
                now += found.level is not None
                if found.level is not None:
                    inside = piece[nuclei > 0]
                    assert not inside.size or found.level < inside.mean()
                    assert found.level >= image.min() and whole >= image.min()
    assert pieces > 40 and now == pieces and earlier < pieces / 2


def test_brighter_exposures_and_another_offset_move_the_level_with_the_values():
    for _, image, labels in fields():
        level = background_level(image, labels).level
        assert background_level(image.astype(np.float64) * 2.5 + 100, labels).level == pytest.approx(level * 2.5 + 100)
        assert background_level(image.astype(np.float32), labels) == background_level(image, labels)


def test_neither_reading_in_bands_nor_the_colours_beside_it_change_a_level(monkeypatch):
    for _, image, labels in fields():
        whole = background_level(image, labels)
        half = np.where(np.arange(labels.shape[1]) % 2, labels, 0)
        monkeypatch.setattr(module, "PIXELS_AT_ONCE", 48 * image.shape[1])
        assert background_levels({"a": image[::-1], "b": image}, Occupied((half, labels)))["b"] == whole
        monkeypatch.undo()


def test_the_black_border_of_a_stitched_image_is_no_background():
    _, image, labels = next(fields())
    level = background_level(image, labels)
    black, nothing = np.zeros((image.shape[0], 320), image.dtype), np.zeros((image.shape[0], 320), labels.dtype)
    bordered = background_level(np.hstack([black, image]), np.hstack([nothing, labels]))
    assert bordered.level == level.level and bordered.uniform == level.uniform + image.shape[0] // 16 * 20
    # Where every block holds one value, as in an export whose dark end was cut off, that value is the background.
    assert background_level(black, nothing).level == 0


def test_a_pixel_without_a_number_is_not_free_and_nothing_free_is_a_reason():
    _, image, labels = next(fields())
    holed = image.astype(np.float32)
    holed[::5, ::3] = np.nan
    assert background_level(holed, labels).level == pytest.approx(background_level(image, labels).level, rel=.05)
    for shape, covered in ((image.shape, np.ones(image.shape, bool)), ((15, 400), np.zeros((15, 400), bool))):
        found = background_level(np.resize(image, shape), covered)
        assert (found.level, found.blocks, found.reason) == (None, 0, NO_FREE_BLOCK)
    with pytest.raises(ValueError, match="region_background_exclusion_invalid"):
        background_level(image, labels[1:])
    with pytest.raises(ValueError, match="region_source_shape_or_dtype_invalid"):
        background_level(image.astype(complex), labels)


def test_a_background_at_the_end_of_the_values_is_none():
    """An overexposed image: its darkest places are cut off, too."""
    for kind, end in ((np.uint8, 255), (np.uint16, 65535), (np.uint16, 4095)):
        image = np.full((128, 128), end, kind)
        image[::9, ::7] = end - 5
        found = background_level(image, np.zeros(image.shape, np.uint32))
        assert (found.level, found.blocks, found.reason) == (None, 0, module.SATURATED), (kind, end)
        # A third as bright it is a background like any other.
        assert background_level(image // 3, np.zeros(image.shape, np.uint32)).level == end // 3
    # 4,095 in the middle of brighter values is no end.
    image = np.full((128, 128), 4095, np.uint16)
    image[::9, ::7] = 9000
    assert background_level(image, np.zeros(image.shape, np.uint32)).level == 4095
