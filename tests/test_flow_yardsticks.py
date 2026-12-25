"""The twenty experiments of the researcher's flow and the rules by which a run of them is counted and judged
(scripts/flow_yardsticks.py, scripts/flow_files.py). No network, browser or detector: the pixels here are synthetic rows of
numbers (合成), and a run is written down by hand."""

import copy
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest
import tifffile

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))


def loaded(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


files, yard = loaded("flow_files"), loaded("flow_yardsticks")
LISTED, CATALOG = yard.load(), json.loads(yard.CATALOG.read_text(encoding="utf-8"))


def test_twenty_experiments_with_every_shape_are_listed_completely():
    assert yard.problems(LISTED, CATALOG) == []
    experiments = LISTED["experiments"]
    assert len(experiments) == 20
    assert {experiment["review"] for experiment in experiments} == {None, *range(1, 9)}
    assert sum("tissue" in experiment["has"] for experiment in experiments) >= 6
    assert {"japanese", "restarting", "exposure", "once", "twice", "groups", "two-factors", "plate", "split-colours",
            "exported", "table", "stack"} <= set(LISTED["shapes"])
    assert sum(experiment["names"]["from"] == "study" for experiment in experiments) >= 10


def test_the_document_shows_every_experiment():
    text = (yard.ROOT / "docs/flow-yardsticks.md").read_text(encoding="utf-8")
    for experiment in LISTED["experiments"]:
        assert f"| {experiment['id']} | {experiment['line']} |" in text


def by_id(listed, ident):
    return next(experiment for experiment in listed["experiments"] if experiment["id"] == ident)


@pytest.mark.parametrize(("change", "problem"), [
    (lambda listed: listed["experiments"].append(listed["experiments"][0]), "listed 2 times"),
    (lambda listed: by_id(listed, "F09")["files"].append(by_id(listed, "F09")["files"][0]), "twice"),
    (lambda listed: by_id(listed, "F09")["files"][0].update(path="../a.tif"), "leaves its folder"),
    (lambda listed: by_id(listed, "F09")["files"][0].pop("unit"), "no group, unit or field"),
    (lambda listed: by_id(listed, "F09")["files"][0].update(group="ほか"), "no group, unit or field"),
    (lambda listed: by_id(listed, "F09")["n"].update(ActD1=9), "n is said to be"),
    (lambda listed: by_id(listed, "F09").update(paired=False), "paired"),
    (lambda listed: by_id(listed, "F09").update(control="ActD1"), "the control is not the first group"),
    (lambda listed: by_id(listed, "F09").update(nuclear="DAPI"), "no colour DAPI"),
    (lambda listed: by_id(listed, "F09")["files"][0].update(pixels="?"), "how to make"),
    (lambda listed: by_id(listed, "F09")["files"][0]["of"][0].__setitem__(0, "ほか"), "no source"),
    (lambda listed: listed["sources"]["actd"].update(study="0"), "no registered study"),
    (lambda listed: next(iter(listed["studies"].values())).update(licence="CC BY-NC 4.0"), "licence CC BY-NC 4.0"),
    (lambda listed: listed["experiments"].remove(by_id(listed, "F12")), "no experiment has the shape twice"),
])
def test_what_makes_the_list_wrong_is_said(change, problem):
    listed = copy.deepcopy(LISTED)
    change(listed)
    assert any(problem in line for line in yard.problems(listed, CATALOG))


def test_a_choice_a_press_a_selection_a_typed_field_and_a_drag_are_one_operation_each():
    events = [{"op": kind, "what": ""} for kind in ("choose", "press", "select", "type", "drag")] + [{"refused": 2, "says": ""}]
    assert yard.operations(events) == 5
    with pytest.raises(ValueError, match="scroll"):
        yard.operations([{"op": "scroll", "what": ""}])


# An experiment of two groups and two runs, with one image each, and a figure of it that is right.
EXPERIMENT = {
    "id": "T", "groups": ["対照", "薬"], "unit": "run", "n": {"対照": 2, "薬": 2}, "nuclear": "DAPI", "want": {"measure": "nuclear_mean", "of": "Ki67"},
    "files": [{"path": f"{unit}/{group}.tif", "group": group, "unit": unit, "field": f"{unit} {group}", "nuclei": [8, 12],
               "colours": [{"name": "DAPI", "label": "DAPI"}, {"name": "Ki67", "label": "Cy3"}]}
              for unit in ("1 回目", "2 回目") for group in ("対照", "薬")]}


def figure(**changes):
    """One event of a run: the figure shown, with its fields as the product divided them."""
    shown = {"measure": "nuclear_mean", "colour": "c2", "nuclear": "c1", "beside": [], "nuclei": {f"f{at}": 10 for at in range(4)},
             "units": [{"group": group, "unit": unit, "fields": [f"f{2 * run + at}"]}
                       for run, unit in enumerate(("Rep1", "Rep2")) for at, group in enumerate(("control", "drug"))],
             "fields": [f"f{at}" for at in range(4)], **changes}
    fields = [{"id": f"f{at}", "name": str(at), "mixed": False, "holds": [file["field"]], "colours": [
        {"id": "c1", "label": "DAPI", "path": file["path"]}, {"id": "c2", "label": "Cy3", "path": file["path"]}]}
        for at, file in enumerate(EXPERIMENT["files"])]
    return {"figure": shown, "fields": fields}


def unit(group, name, *fields):
    return {"group": group, "unit": name, "fields": list(fields)}


@pytest.mark.parametrize(("changes", "wrong"), [
    ({}, set()),
    ({"units": [unit("薬・対照", "Rep1", "f0", "f1"), unit("薬・対照", "Rep2", "f2", "f3")]}, {"groups"}),
    ({"units": [unit("Rep1", "control", "f0"), unit("Rep1", "drug", "f1"), unit("Rep2", "control", "f2"), unit("Rep2", "drug", "f3")]}, {"groups"}),
    ({"units": [unit("control", "1", "f0", "f2"), unit("drug", "1", "f1", "f3")]}, {"n"}),
    ({"units": [], "colour": None}, set()),  # Every image by itself: no groups are claimed.
    ({"nuclear": "c2"}, {"nuclear"}),
    ({"nuclei": {"f0": 10, "f1": 10, "f2": 1, "f3": 10}}, {"count"}),
    ({"units": [unit("control", "Rep1", "f0"), unit("drug", "Rep1", "f1"), unit("control", "Rep2", "f2")], "fields": ["f0", "f1", "f2"]}, {"missing"}),
])
def test_a_figure_is_judged_for_what_it_claims(changes, wrong):
    assert set(yard.mistakes(EXPERIMENT, figure(**changes))) == wrong


def test_several_animals_taken_as_one_image_are_groups_in_one():
    slide = figure(units=[unit("control", "1", "f0"), unit("drug", "2", "f1")], fields=["f0", "f1"])
    slide["fields"] = [{**slide["fields"][at], "holds": [file["field"] for file in EXPERIMENT["files"][2 * at:2 * at + 2]]} for at in (0, 1)]
    assert yard.mistakes(EXPERIMENT, slide) == {"groups": "群が違う：2 群、分け方が違う"}


def test_animals_with_the_same_number_are_no_pair():
    animals = {**EXPERIMENT, "unit": "animal", "files": [{**file, "unit": f"{file['group']} {file['unit']}"} for file in EXPERIMENT["files"]]}
    paired = figure()
    for one in paired["figure"]["units"]:
        one["paired"] = True
    assert yard.mistakes(EXPERIMENT, paired) == {}  # The same run in both groups.
    assert yard.mistakes(animals, paired) == {"pairs": "別の個体を、対にした"}
    assert yard.mistakes(animals, figure()) == {}


def test_what_is_wrong_is_said_with_both_numbers():
    one_group = figure(units=[unit("薬・対照", "Rep1", "f0", "f1"), unit("薬・対照", "Rep2", "f2", "f3")])
    one_run = figure(units=[unit("control", "1", "f0", "f2"), unit("drug", "1", "f1", "f3")])
    assert yard.mistakes(EXPERIMENT, one_group) == {"groups": "群が違う：1 群（正しくは 2 群）"}
    assert yard.mistakes(EXPERIMENT, one_run) == {"n": "n が違う：1（正しくは 2）"}


def test_a_colour_under_the_name_of_another_or_mixed_with_others_is_wrong():
    exchanged, mixed = figure(), figure()
    for field in exchanged["fields"]:
        field["colours"][1]["label"] = "DAPI"
    for field in mixed["fields"]:
        field["mixed"] = True
    assert yard.mistakes(EXPERIMENT, exchanged)["colour"] == "DAPI と書いて、Ki67 を測った"
    assert yard.mistakes(EXPERIMENT, mixed)["colour"] == "2 色が混ざった明るさを測った"


def test_an_error_is_silent_until_a_line_beside_the_figure_tells_of_it():
    one_run = {"units": [unit("control", "1", "f0", "f2"), unit("drug", "1", "f1", "f3")]}
    told = figure(**one_run, beside=[{"text": "1 回の実験とみて、p 値は出していない", "about": "n"}])
    press = {"op": "press", "what": ""}
    silent = yard.judged(EXPERIMENT, {"events": [press, figure(**one_run), press, figure()], "reached": "wanted", "seconds": 1})
    assert (silent["figure"], silent["operations"], silent["first_figure"], set(silent["silent_errors"])) == ("wanted", 2, 1, {"n"})
    assert silent["idle_notices"] == []
    noticed = yard.judged(EXPERIMENT, {"events": [press, told], "reached": "wanted", "seconds": 1})
    assert (noticed["silent_errors"], noticed["idle_notices"]) == ({}, [])


def test_a_line_without_an_error_is_counted_unless_the_truth_expects_it():
    lines = [{"text": "2 回目は露光が違う", "about": "exposure"}, {"text": "核の平均輝度", "about": "other"}]
    record = {"events": [figure(beside=lines)], "reached": "wanted", "seconds": 1}
    assert yard.judged(EXPERIMENT, record)["idle_notices"] == ["2 回目は露光が違う"]
    assert yard.judged({**EXPERIMENT, "notices": ["exposure"]}, record)["idle_notices"] == []


def test_a_line_that_is_always_there_is_a_line_without_an_error():
    lines = [{"text": "撮影設定の記録なし。", "about": "caution"}]
    assert yard.judged(EXPERIMENT, {"events": [figure(beside=lines)], "reached": "wanted", "seconds": 1})["idle_notices"] == ["撮影設定の記録なし。"]


def test_the_reading_of_groups_and_every_refusal_are_kept():
    events = [{"refused": 2, "says": "TIFF 以外（2）"}, {"refused": 1, "says": "上限を超過（1）"}, {"read": "wrong", "groups": ["XY01"], "runs": ["対照"]}]
    result = yard.judged(EXPERIMENT, {"events": events, "stopped": "divided", "says": "分かれる", "seconds": 1})
    assert (result["groups_read"], result["refused"]) == ("wrong", "TIFF 以外（2）、上限を超過（1）")


def test_a_run_that_stops_says_where_and_why():
    refused = yard.judged(EXPERIMENT, {"events": [{"op": "choose", "what": ""}, {"refused": 4, "says": "TIFF 以外（4）"}], "stopped": "refused", "says": "TIFF 以外（4）", "seconds": 1})
    assert (refused["figure"], refused["first_figure"], refused["stopped"], refused["says"]) == (None, None, "refused", "TIFF 以外（4）")
    other = yard.judged(EXPERIMENT, {"events": [figure()], "stopped": "measure", "says": "測りたいものが、画面にない", "seconds": 1})
    assert other["figure"] == "other"
    images = yard.judged(EXPERIMENT, {"events": [figure(units=[])], "stopped": "groups", "says": "3 群に分ける操作がない", "seconds": 1})
    assert images["figure"] == "images"
    broken = yard.judged(EXPERIMENT, {"events": [figure()], "broken": "TimeoutError", "seconds": 1})
    assert (broken["figure"], broken["says"]) == ("unmeasured", "TimeoutError")  # Not counted as the product's failure.


def test_the_table_counts_the_experiments_that_reached_their_figure():
    done = {"id": "F09", "figure": "wanted", "operations": 45, "silent_errors": {}, "idle_notices": []}
    stopped = {"id": "F01", "figure": None, "operations": 1, "silent_errors": {"groups": "群が違う：2 群（正しくは 4 群）", "count": "核の数が違う"}, "idle_notices": ["a"], "says": "TIFF 以外（60）"}
    text = yard.table({"experiments": [done, stopped]}, LISTED)
    assert "| F09 |" in text and "| **出た** | 45 | — | — |" in text
    assert "| 群が違う：2 群（正しくは 4 群）。核の数が違う | TIFF 以外（60） |" in text
    assert "2 通りのうち 1 通り" in text and "知らせずに出た誤り：2。" in text and "誤りがないのに出た行：1。" in text


def test_files_are_built_from_kept_crops_and_refused_when_the_pixels_are_others(tmp_path):
    """合成: two planes of numbers stand for crops that were fetched before."""
    sources = {"numbers": {"study": "0", "url": "https://example.org/{name}.tif", "at": 0, "shape": [2, 4, 6], "axes": "CYX", "dtype": "<u2"}}
    takes = [["numbers", {"name": "a", "C": colour}, [0, 0, 4, 6]] for colour in (0, 1)]
    planes = [np.arange(24, dtype=np.uint16).reshape(4, 6) * 100 * (colour + 1) for colour in (0, 1)]
    (tmp_path / "crops").mkdir()
    for take, plane in zip(takes, planes, strict=True):
        np.savez(files.kept(take, tmp_path), plane=plane)
    file = {"path": "1 回目/対照_1.tif", "as": "imagej", "of": takes, "how": {"times": [1, 40]}, "pixels": files.pixels(planes)}
    listed, experiment = {"sources": sources}, {"id": "T", "files": [file], "forms": {"imagej": {"channels": [0, 0], "um": 0.5}}}
    [made] = files.build(listed, experiment, tmp_path / "made", tmp_path)
    assert made.relative_to(tmp_path / "made").as_posix() == file["path"]
    with tifffile.TiffFile(made) as written:
        assert written.is_imagej and written.series[0].axes == "CYX"
        np.testing.assert_array_equal(written.asarray(), np.stack([planes[0], np.minimum(planes[1].astype(int) * 40, 65535)]))  # Another exposure.
    file["pixels"] = "0" * 16
    with pytest.raises(SystemExit, match="not the recorded pixels"):
        files.build(listed, experiment, tmp_path / "made", tmp_path)


def test_the_forms_of_microscopes_hold_the_pixels_as_they_are(tmp_path):
    """合成: numbers, not an image. The readers of CZI and LIF are not in this environment; their files were read back with
    czifile, liffile and Bio-Formats when they were written."""
    planes = [np.arange(48 * 64, dtype=np.uint16).reshape(48, 64) + 1000 * colour for colour in (1, 2)]
    how = {"channels": [{"name": "DAPI", "ms": 5, "lut": "Blue"}, {"name": "CD8", "ms": 50, "lut": "Green"}], "um": 0.5, "step_um": 1, "date": "2024-01-01T00:00:00Z"}
    files.write_czi(tmp_path / "a.czi", planes, how)
    files.write_lif(tmp_path / "a.lif", [("Series001", planes), ("Series002", planes[::-1])], how)
    czi, lif = (tmp_path / "a.czi").read_bytes(), (tmp_path / "a.lif").read_bytes()
    assert czi.startswith(b"ZISRAWFILE") and all(czi.count(plane.tobytes()) == 1 for plane in planes) and b'Name="CD8"' in czi
    assert lif.startswith(b"\x70\0\0\0") and all(lif.count(plane.tobytes()) == 2 for plane in planes) and "Series002".encode("utf-16-le") in lif
    files.write_qptiff(tmp_path / "a.qptiff", planes, how)
    with tifffile.TiffFile(tmp_path / "a.qptiff") as slide:
        assert slide.is_qpi
        np.testing.assert_array_equal(slide.series[0].asarray(), np.stack(planes))
    colours = np.full((48, 64, 3), (200, 90, 120), np.uint8)
    files.write_ndpi(tmp_path / "a.ndpi", [colours], how)
    with tifffile.TiffFile(tmp_path / "a.ndpi") as slide:
        assert slide.is_ndpi and np.abs(slide.pages[0].asarray().astype(int) - colours).max() <= 3  # JPEG.


def test_no_measurement_starts_without_a_product(tmp_path):
    with pytest.raises(SystemExit, match="No Cytellect answers"):
        yard.main(["run", "--cache", str(tmp_path), "--origin", "http://127.0.0.1:9"])


def test_the_cache_is_never_inside_the_checkout():
    with pytest.raises(SystemExit, match="outside the checkout"):
        yard.outside(yard.ROOT / "cache")
