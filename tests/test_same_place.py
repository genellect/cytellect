"""One place in several colours, or several places (same_place.py), on public images: BBBC013 (two stains) and BBBC039 (one stain)."""
from __future__ import annotations

from itertools import permutations
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis.same_place import LONGEST, one_place, reduced
from scipy import ndimage

PUBLIC = Path(__file__).parents[1] / "fixtures/public"


@pytest.fixture(scope="module")
def stains() -> dict[str, list[np.ndarray]]:
    """Three wells of BBBC013, each in DNA and GFP."""
    return {well: [tifffile.imread(PUBLIC / f"bbbc013/{well}-{stain}.tif") for stain in ("dapi", "gfp")] for well in ("A01", "A06", "A12")}


@pytest.fixture(scope="module")
def nuclei() -> list[np.ndarray]:
    """Five places of BBBC039, all in the same stain."""
    return [tifffile.imread(path) for path in sorted((PUBLIC / "bbbc039/image").glob("*.tif"))]


@pytest.fixture(scope="module")
def cells(nuclei) -> list[np.ndarray]:
    """Single nuclei of BBBC039, each in the middle of a picture of its own, as people cut them out."""
    found = []
    for plane in nuclei:
        smooth = ndimage.gaussian_filter(plane.astype(float), 2)
        places, count = ndimage.label(smooth > smooth.mean() + smooth.std())
        for place, size in enumerate(np.bincount(places.ravel())[1:], 1):
            down, across = (round(middle) for middle in ndimage.center_of_mass(places == place))
            window = plane[down - 32:down + 32, across - 32:across + 32] if min(down, across) >= 32 else plane[:0]
            if 300 < size < 1200 and window.shape == (64, 64):
                found.append(window)
    return found


def test_two_stains_of_one_place_are_recognized(stains):
    assert one_place(list(stains.values()))
    assert all(one_place([pictures]) for pictures in stains.values())


def test_two_places_are_not_two_colours_of_one(stains, nuclei):
    assert not one_place([nuclei[:3], nuclei[3:]])
    assert not any(one_place([[nuclei[a], nuclei[b]]]) for a, b in permutations(range(5), 2) if a < b)
    # Another stain of another well: neither.
    wells = list(stains.values())
    assert not one_place([[wells[a][0], wells[b][1]] for a, b in permutations(range(3), 2)])


def test_single_cells_in_the_middle_are_not_two_colours_of_one(cells):
    """They agree best where they lie on each other, whatever they show: so do cells of other names, and one that is turned round."""
    draw = np.random.default_rng(5)
    alone = [one_place([[cells[a], cells[b]]]) for a, b in (draw.permutation(len(cells))[:2] for _ in range(60))]
    more = [one_place([[cells[a], cells[b]] for a, b in draw.permutation(len(cells))[:12].reshape(6, 2)]) for _ in range(20)]
    assert len(cells) > 40 and sum(one is True for one in alone) <= 2 and not any(more)
    assert None in alone and None in more  # and that the pixels do not tell is said


def test_colours_that_lie_a_little_apart_still_show_one_place(stains):
    assert one_place([[dna, np.roll(gfp, (3, -2), (0, 1))] for dna, gfp in stains.values()])
    assert not one_place([[dna, np.roll(gfp, (150, 200), (0, 1))] for dna, gfp in stains.values()])


def test_the_brightness_of_a_picture_does_not_matter(stains):
    changed = [[dna, (np.sqrt(gfp.astype(float)) * 1e6 - 5e8).astype(np.float32)] for dna, gfp in stains.values()]
    turned = [[dna, gfp.max() - gfp] for dna, gfp in stains.values()]
    assert one_place(changed) and one_place(turned)


def test_pictures_that_cannot_be_compared_tell_nothing(stains, nuclei):
    dna, gfp = stains["A01"]
    black = np.zeros_like(dna)
    for nothing in ([[dna, nuclei[0]]], [[dna, black]], [[np.full((3, 4), 7), np.full((3, 4), 7)]], [], [[dna]]):
        assert one_place(nothing) is None
    # The others decide: what is black in the controls, or has another size, does not speak against them.
    assert one_place([[dna, gfp], [stains["A06"][0], black], [stains["A12"][0], black], [stains["A06"][0], nuclei[0]]])


def test_pixels_without_a_number_are_left_out(stains):
    with_gaps = [[dna, np.where(gfp < np.percentile(gfp, 2), np.nan, gfp)] for dna, gfp in stains.values()]
    assert one_place(with_gaps)


def test_large_pictures_are_compared_on_small_copies():
    plane = np.arange(1000 * 700, dtype=np.uint32).reshape(1000, 700)
    copy = reduced(plane)
    assert max(copy.shape) <= LONGEST and copy.shape == (250, 175) and copy[0, 0] == plane[:4, :4].mean()
    assert np.array_equal(reduced(copy), copy)  # the import keeps only these, and the answer is the same
