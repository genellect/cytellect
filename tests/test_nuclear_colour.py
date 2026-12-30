"""Which colour shows the nuclei, on registered public images. How often it is right on many: docs/validation.md."""
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis.nuclear_colour import nuclei_among
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def that_shows_nuclei(planes):
    """What is certain; where there is anything to say, the likely one is that same colour, or it is named alone."""
    sure, likely = nuclei_among(planes)
    assert sure is None or likely is None
    return sure


def cells(name):
    return np.asarray(Image.open(ROOT / f"apps/web/public/samples/bbbc007-a9-{name}.webp").convert("L"))


def test_nuclei_are_told_from_actin_in_any_order_type_and_size():
    dna, actin = cells("dna"), cells("actin")
    assert that_shows_nuclei({"c1": dna, "c2": actin}) == "c1" and that_shows_nuclei({"c1": actin, "c2": dna}) == "c2"
    brighter = {"c1": actin.astype(np.uint16) * 200, "c2": dna.astype(np.float32) / 1000 - 3}
    assert that_shows_nuclei(brighter) == "c2"
    assert that_shows_nuclei({name: np.kron(plane, np.ones((4, 4), plane.dtype)) for name, plane in brighter.items()}) == "c2"


def test_nothing_is_said_where_the_pixels_do_not_tell():
    dna, actin, empty = cells("dna"), cells("actin"), np.zeros((264, 264), np.uint8)
    # Two colours of the nuclei; none; one colour alone; empty or tiny ones; values that are no numbers.
    assert that_shows_nuclei({"c1": dna, "c2": dna.T}) is None
    assert that_shows_nuclei({"c1": actin, "c2": actin.T}) is None
    assert that_shows_nuclei({"c1": dna}) is None and that_shows_nuclei({}) is None
    assert that_shows_nuclei({"c1": empty, "c2": empty}) is None and that_shows_nuclei({"c1": empty[:5, :5], "c2": empty[:5, :5]}) is None
    assert that_shows_nuclei({"c1": np.full((264, 264), np.nan, np.float32), "c2": actin}) is None
    # Beside an empty colour it still is one.
    assert that_shows_nuclei({"c1": empty, "c2": dna}) == "c2"


@pytest.mark.parametrize("well", ["A01", "A06", "A12"])
def test_it_is_never_the_other_colour_of_a_plate(well):
    planes = {name: tifffile.imread(ROOT / f"fixtures/public/bbbc013/{well}-{name}.tif") for name in ("gfp", "dapi")}
    assert that_shows_nuclei(planes) in ("dapi", None)


def test_the_likely_one_is_named_where_the_pixels_are_in_doubt_and_never_an_empty_one():
    dna, actin, empty = cells("dna"), cells("actin"), np.zeros((264, 264), np.uint8)
    # A few nuclei are too few to be sure of: the corner of the image has some.
    few = {"c1": actin[:90, :90], "c2": dna[:90, :90]}
    assert nuclei_among(few) == (None, "c2")
    assert nuclei_among({"c1": empty, "c2": actin}) == (None, "c2")
    assert nuclei_among({"c1": empty, "c2": empty}) == nuclei_among({"c1": dna}) == (None, None)


@pytest.mark.parametrize("well", ["A01", "A06", "A12"])
def test_the_likely_one_of_a_plate_is_the_stain_of_the_nuclei(well):
    planes = {name: tifffile.imread(ROOT / f"fixtures/public/bbbc013/{well}-{name}.tif") for name in ("gfp", "dapi")}
    assert "dapi" in nuclei_among(planes)


def test_in_a_colour_picture_the_likely_one_is_blue_unless_it_shows_next_to_nothing():
    dna, actin = cells("dna")[:90, :90], cells("actin")[:90, :90]
    # The cells of the two colours lie apart in no way that tells the nuclei: only how nuclei are drawn does.
    planes = {"red": actin, "green": dna, "blue": dna.T}
    assert nuclei_among(planes)[0] is None and nuclei_among(planes, drawn=True) == (None, "blue")
    # What the pixels are sure of stays, and so does the likely one where blue is empty or holds the trace that a JPEG leaves.
    sure = {"red": cells("dna"), "green": cells("actin"), "blue": cells("actin").T}
    assert nuclei_among(sure, drawn=True) == nuclei_among(sure) == ("red", None)
    for blue in (np.zeros_like(dna), dna // 8):
        faint = {"red": actin, "green": dna, "blue": blue}
        assert nuclei_among(faint, drawn=True) == nuclei_among(faint) and nuclei_among(faint, drawn=True)[1] != "blue"
