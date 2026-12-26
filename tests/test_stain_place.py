"""The place of a stain 1.0.0 (stain_place.py) and the values of a nucleus that follow from it, on registered public images."""
import math

import numpy as np
import pytest
from cytellect_analysis.background_level import background_levels
from cytellect_analysis.masks import region_boxes
from cytellect_analysis.stain_place import cell_mean, decide_place, known_place, log2_ratio, moves
from cytellect_analysis.stain_ring import measure_rings, ring_size
from test_stain_ring import image, outlines


def sides(well, stain):
    """The brightness inside every nucleus and in its ring, above the background."""
    planes, labels = image(well), outlines(well)
    level = background_levels(planes, labels)[stain].level
    rings = measure_rings(planes, labels, region_boxes(labels), ring_size(labels, None))
    inside = np.array([planes[stain][labels == label].mean() for label in rings]) - level
    return inside, np.array([np.nan if ring.mean[stain] is None else ring.mean[stain] - level for ring in rings.values()])


def test_a_transcription_factor_is_where_the_treatment_brought_it():
    """FKHR-EGFP: in the cytoplasm without the drug (A01), in the nucleus at the highest dose (A12); the nuclear stain always inside."""
    without, highest = sides("A01", "gfp"), sides("A12", "gfp")
    assert decide_place(*sides("A01", "dapi"), above_background=True).place == decide_place(*highest, above_background=True).place == "nucleus"
    ratios = [np.mean([value for a, b in zip(*own, strict=True) if (value := log2_ratio(a, None if math.isnan(b) else b, 0.0)) is not None]) for own in (without, highest)]
    assert ratios[0] < 0 and ratios[1] > 1
    found = decide_place(*highest, above_background=True)
    assert found.found_from == "pixels" and found.ratio >= 1.8 and found.read >= math.ceil(found.nuclei / 10)


def test_the_place_is_read_from_the_nuclei_that_have_the_stain():
    """One in ten nuclei has it, around it; the antibody lies a little on the inside of all the others."""
    rng = np.random.default_rng(0)
    inside, ring = rng.normal(40, 4, 1000), rng.normal(15, 4, 1000)
    inside[:100], ring[:100] = rng.normal(200, 20, 100), rng.normal(600, 60, 100)
    found = decide_place(inside, ring, above_background=True)
    assert np.median(inside) / np.median(ring) > 2 and (found.place, found.found_from) == ("cell", "pixels") and found.ratio < .5


def test_a_name_decides_only_what_the_pixels_leave_open_and_the_researcher_everything():
    open_, inside, around = (np.full(50, 113.0), np.full(50, 100.0)), (np.full(50, 500.0), np.full(50, 100.0)), (np.full(50, 50.0), np.full(50, 100.0))
    assert decide_place(*open_, above_background=True).model_dump(include={"place", "found_from"}) == {"place": "cell", "found_from": "pixels"}
    assert decide_place(*open_, above_background=True, name="cPARP").model_dump(include={"place", "found_from"}) == {"place": "nucleus", "found_from": "name"}
    assert decide_place(*inside, above_background=True, name="E-cadherin").place == "nucleus" and decide_place(*around, above_background=True, name="EdU").place == "cell"
    chosen = decide_place(*inside, above_background=True, name="EdU", chosen="cell")
    assert (chosen.place, chosen.found_from, chosen.ratio) == ("cell", "researcher", 5.0)


@pytest.mark.parametrize(("inside", "ring", "above", "place", "source"), [
    ([], [], True, "nucleus", "unknown"), ([5.0, 6.0], [np.nan, np.nan], True, "nucleus", "unknown"), ([5.0, 6.0], [1.0, 1.0], False, "nucleus", "unknown"),
    ([0.0, 0.0, -1.0], [0.0, -2.0, 0.0], True, "nucleus", "unknown"), ([50.0] * 12, [0.0] * 12, True, "nucleus", "pixels"), ([5.0], [np.nan], True, "nucleus", "unknown"),
    ([0.0] * 12, [50.0] * 12, True, "cell", "pixels")])
def test_nuclei_that_do_not_say_it_stop_nothing(inside, ring, above, place, source):
    found = decide_place(inside, ring, above_background=above)
    assert (found.place, found.found_from) == (place, source) and found.model_validate_json(found.model_dump_json()) == found


def test_names():
    for name in ("Ki67", "Ki-67", "EdU (Alexa 647)", "anti-γH2AX", "c-Fos", "cPARP", "cleaved parp", "FoxP3", "Lamin B1"):
        assert known_place(name) == "nucleus", name
    for name in ("E-cadherin", "VE-cadherin 488", "F-actin", "phalloidin", "βIII-tubulin", "CD8", "CD31", "ZO-1", "GFAP", "Vimentin", "GLUT1", "MitoTracker Red"):
        assert known_place(name) == "cell", name
    for name in ("p65", "NF-kB", "YAP", "YAP/TAZ", "FOXO1", "SMAD2/3", "pSTAT3", "ERK-KTR", "FKHR", "β-catenin"):
        assert known_place(name) is None and moves(name), name
    for name in (None, "", "GFP", "Alexa 488", "TRITC", "Cy5", "C1", "anti-Rb", "Laminin and EdU"):
        assert known_place(name) is None and not moves(name), name


def test_values_of_one_nucleus_calculated_again():
    planes, labels = image(), outlines()
    boxes = region_boxes(labels)
    label = next(label for label, box in boxes.items() if box[0].start > 40 and box[1].start > 40)
    ring = measure_rings(planes, labels, {label: boxes[label]}, ring_size(labels, None))[label]
    inside = planes["gfp"][labels == label].astype(float)
    whole = (inside.sum() + ring.mean["gfp"] * ring.pixels["gfp"]) / (inside.size + ring.pixels["gfp"])
    assert ring.pixels["gfp"] and cell_mean(inside.mean(), inside.size, ring.mean["gfp"], ring.pixels["gfp"]) == pytest.approx(whole)
    assert cell_mean(7.0, 3, None, 0) == 7.0 and cell_mean(None, 0, 4.0, 5) is None
    assert log2_ratio(30.0, 15.0, 10.0) == 2 and log2_ratio(15.0, 30.0, 10.0) == -2
    assert all(log2_ratio(*own) is None for own in ((30.0, None, 10.0), (30.0, 15.0, None), (10.0, 15.0, 10.0), (30.0, 9.0, 10.0), (None, 15.0, 10.0)))
