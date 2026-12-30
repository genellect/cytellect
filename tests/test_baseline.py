"""The results of a released edition on public images (fixtures/public/baseline), and the tool that compares with them.

CI measures the sets marked "ci" again from their saved nuclei, without Fiji: every change to the packages or the
services keeps the released outlines and values, or explains a new baseline (docs/validation.md)."""
import argparse
import csv
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import threading
import types
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import engine
from cytellect_analysis.exports_csv import write_csv
from cytellect_analysis.regions import _array_hash
from cytellect_showcase import build

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("baseline", ROOT / "scripts/baseline.py")
assert spec is not None and spec.loader is not None
baseline = importlib.util.module_from_spec(spec)
sys.modules["baseline"] = baseline
spec.loader.exec_module(baseline)

CI = [name for name, entry in baseline.SETS.items() if entry.get("ci")]


@pytest.fixture(scope="module")
def saved():
    return baseline.load(baseline.BASELINE)


@pytest.fixture(scope="module")
def measured(saved, tmp_path_factory):
    """Run a set as the workspace does, once per module, with the saved nuclei in place of StarDist."""
    import cytellect_worker.regions as worker

    done, clients = {}, []

    def pixels(image):
        return hashlib.sha256(np.ascontiguousarray(image).tobytes()).hexdigest()

    def run(name):
        if name in done:
            return done[name]
        work = tmp_path_factory.mktemp(name)
        dataset, prepared = baseline.images(name, work)
        stain = dataset["channels"][0]["channel_id"]
        nuclei = {pixels(tifffile.imread(item["files"][stain])): f"{name}/{item['id']}/nuclei" for item in prepared}

        def saved_nuclei(image, detector, *args, **kwargs):
            return saved.outlines[nuclei[pixels(image)]].copy(), {
                "engine": "saved nuclei", "model": detector.model, "parameters": detector.model_dump(mode="json")}

        patch.setattr(worker, "detect_nuclei", saved_nuclei)
        api = build.open_api(work / "data", "http://127.0.0.1", "saved-nuclei")
        clients.append(api.client)
        space = baseline.open_set(api, name, dataset, prepared)
        done[name] = baseline.measure(space, name, dataset, outlines=False), space
        return done[name]

    with pytest.MonkeyPatch.context() as patch:
        yield run
    for client in clients:
        client.close()


@pytest.mark.parametrize("name", CI)
def test_saved_nuclei_give_the_baseline(name, saved, measured):
    """EQ-02: from the saved nuclei, the images, nucleoli, nucleoplasm and counts are the same, and every measured value
    and statistic is within rounding error."""
    record, _ = measured(name)
    summary, report = baseline.compare(saved, record)
    assert report.found == []
    fields = [place for place in saved.fields if place.startswith(f"{name}/")]
    assert summary["recorded fields"] == {name: f"{len(fields)} of {len(fields)}"}
    assert summary["not recorded"] == sorted({place.split("/")[0] for place in saved.fields} - {name})
    assert summary["B"]["comparisons not compared"] == []
    assert summary["B"]["values"] and record.results.keys() == {key for key in saved.results if key.startswith(f"{name}/")}


def test_a_level_recorded_beside_raw_values_is_an_addition_and_any_other_background_is_compared():
    raw = {"background_source": None, "status": "not_established", "reason": "raw_measurement_only"}
    level = {"background_source": "automatic_level", "status": "established", "reason": None, "level": 12.0}

    def found(old, new):
        report = baseline.Report()
        baseline.same_values({"rows": [], "backgrounds": {"dna": old}}, {"rows": [], "backgrounds": {"dna": new} if new else {}}, "set/field/nuclei/raw", report)
        return [column for _, _, column, _, _ in report.found]
    assert found(raw, level) == [] == found(raw, raw)
    assert found(raw, {**level, "background_source": "automatic_candidate"}) != [] and found(level, raw) != []
    # A detection that was recorded alone has no backgrounds: neither side then, or a difference.
    outlines, measured = {"rows": [], "mask_sha256": "a"}, {"rows": [], "mask_sha256": "a", "backgrounds": {"dna": raw}}
    for old, new, differs in ((outlines, outlines, []), (outlines, measured, []), (measured, outlines, ["backgrounds"])):
        report = baseline.Report()
        baseline.same_values(old, new, "set/field/nuclei/raw", report)
        assert [column for _, _, column, _, _ in report.found] == differs
    assert found(level, {**level, "level": 12.1}) == ["backgrounds.dna.level"] and found(raw, None) != []


def test_the_reference_experiment_keeps_its_conclusion(saved, measured, tmp_path):
    """EQ-05, the part CI can run: the comparison of the reference experiment, read from the CSV files saved with it."""
    record, space = measured("actd")
    name = "actd/comparison"
    _, found = baseline.conclusion(saved.results[name], record.results[name])
    assert found == []
    api = space.api
    jobs = [job["id"] for job in api.get(f"/v1/workspaces/{space.wid}/jobs") if job["kind"] == "statistics"]
    job, = [job for job in jobs if api.get(f"/v1/jobs/{job}/common-statistics")["metric"] == "mean"]
    for table in ("estimates", "estimates-groups", "estimates-runs"):
        (tmp_path / f"{table}.csv").write_bytes(api.client.get(f"/v1/jobs/{job}/files/{table}.csv").content)
    command = ["conclusion", str(baseline.BASELINE), name, str(tmp_path)]
    assert baseline.main(command) == 0
    runs = (tmp_path / "estimates-runs.csv").read_text(encoding="utf-8-sig")
    turned = record.results[name]["estimates"]["runs"][0]["difference"]
    (tmp_path / "estimates-runs.csv").write_text(runs.replace(str(turned), str(-turned)), encoding="utf-8-sig")
    assert baseline.main(command) == 1


# --- each level at its limit (synthetic numbers and label arrays, only to check the arithmetic) ---

SQUARES = np.kron(np.arange(1, 101, dtype=np.uint32).reshape(10, 10), np.ones((10, 12), dtype=np.uint32))
SQUARES[:, np.arange(120) % 12 >= 10] = 0  # 100 regions of 10 x 10 pixels, two empty columns between them


def recorded(labels=SQUARES, region="nuclei", results=None, image="0" * 64, exclusions=(), **row):
    """A record of one field with one measured row and, if given, one comparison."""
    place = f"set/field/{region}"
    values = {"mask_sha256": _array_hash(labels, "<u4"), "status": "measured", "failure": None, "backgrounds": {},
              "summary": None, "exclusions": list(exclusions),
              "rows": [{"region_id": 1, "channel_id": "dna", "area_px": 100, "touches_border": True,
                        "correction_missing_reason": None, "mean": 1000.0, "mean_corrected": 0.001,
                        "log2_ratio": 0.001, **row}]}
    return baseline.Record({"set/field": {"dna": {"sha256": image}}}, {place: labels}, {f"{place}/raw": values},
                           {"set/comparison": results} if results else {})


def smaller(count, pixels=1, keep_area=False):
    """The first ``count`` regions without ``pixels`` of their pixels; ``keep_area`` gives them as many new ones."""
    labels = SQUARES.copy()
    for index in range(count):
        top, left = index // 10 * 10, index % 10 * 12
        labels[top:top + pixels, left] = 0
        if keep_area:
            labels[top:top + pixels, left + 10] = index + 1
    return labels


def result(differences=(1.0, 2.0, 3.0), p=None, interval=(None, None), design="paired", means=(1.0, 3.0)):
    """A saved comparison: the spread between runs is 1.0, for a paired and for an independent design."""
    return {"estimates": {
        "design": design, "control": "Untreated", "treatment": "ActD",
        "runs": [{"pair": f"{index + 1}", "control": 1.0, "treatment": 1.0 + value, "difference": value}
                 for index, value in enumerate(differences)] if design == "paired" else [],
        "groups": [{"condition": "Untreated", "n": 3, "mean": means[0], "sd": 1.0},
                   {"condition": "ActD", "n": 3, "mean": means[1], "sd": 2.0}],
        "difference": {"ci_low": interval[0], "ci_high": interval[1]}},
        "comparisons": [{"group_a": "ActD", "group_b": "Untreated", "p_value": p, "p_holm": p}] if p else []}


def differing(old, new, how):
    """The levels at which two records, or two comparisons, differ."""
    found = baseline.conclusion(old, new)[1] if how == "conclusion" else baseline.compare(old, new, how)[1].found
    return {item[0] for item in found}


OTHER_GROUP = result()
OTHER_GROUP["estimates"]["groups"][0]["condition"] = "Other"
INDEPENDENT = {"design": "independent"}
WITHOUT = {count: np.where(SQUARES > 100 - count, 0, SQUARES) for count in (1, 2)}
NUCLEOLI, CELL = {"region": "nucleoli"}, {"region": "cell"}
LIMITS = {
    # A: the image, the outline, and every text, whole number or empty value
    "A image": ("exact", recorded(), recorded(), recorded(image="1" * 64)),
    "A outline, one pixel": ("exact", recorded(), recorded(), recorded(smaller(1))),
    "A exclusion": ("exact", recorded(), recorded(), recorded(exclusions=[{"region_id": 1, "reason": "debris"}])),
    "A area_px": ("exact", recorded(), recorded(), recorded(area_px=101)),
    "A touches_border": ("exact", recorded(), recorded(), recorded(touches_border=False)),
    "A missing value": ("exact", recorded(), recorded(), recorded(mean=None)),
    "A reason": ("exact", recorded(), recorded(), recorded(correction_missing_reason="background_not_established")),
    "A region number": ("exact", recorded(), recorded(), recorded(region_id=2)),
    "A group": ("exact", recorded(results=result()), recorded(results=result()), recorded(results=OTHER_GROUP)),
    # B: 1e-12 of the larger value, of the value before subtraction for a corrected one, of 1 for a logarithm
    "B mean": ("exact", recorded(), recorded(mean=1000 + 0.9e-9), recorded(mean=1000 - 1.1e-9)),
    "B corrected": ("exact", recorded(), recorded(mean_corrected=0.001 + 0.9e-9), recorded(mean_corrected=0.001 - 1.1e-9)),
    "B logarithm": ("exact", recorded(), recorded(log2_ratio=0.001 + 0.9e-12), recorded(log2_ratio=0.001 - 1.1e-12)),
    "B statistics": ("exact", recorded(results=result()), recorded(results=result((1 + 0.9e-9, 2.0, 3.0))),
                     recorded(results=result((1 + 1.1e-9, 2.0, 3.0)))),
    "C area, 2 and 3 of 10,000 px": ("cpu", recorded(), recorded(smaller(2)), recorded(smaller(3))),
    "C 99 and 98 of 100 overlap by 0.99": ("cpu", recorded(), recorded(smaller(1, 5, True)), recorded(smaller(2, 5, True))),
    "C number": ("cpu", recorded(), recorded(), recorded(np.where(SQUARES == 100, 99, SQUARES))),
    "D 1 and 2 of 100 lost": ("gpu", recorded(**NUCLEOLI), recorded(WITHOUT[1], **NUCLEOLI), recorded(WITHOUT[2], **NUCLEOLI)),
    "D agreement 0.990 and 0.989": ("gpu", recorded(**NUCLEOLI), recorded(smaller(10, 10), **NUCLEOLI),
                                    recorded(smaller(11, 10), **NUCLEOLI)),
    "D cells, 1 and 2 of 100 lost": ("gpu", recorded(**CELL), recorded(WITHOUT[1], **CELL), recorded(WITHOUT[2], **CELL)),
    # E: a tenth of the spread between runs, the direction of a run, the side of 0.05, 0 in the interval
    "E paired": ("conclusion", result(), result((1.09, 2.09, 3.09)), result((1.11, 2.11, 3.11))),
    "E independent": ("conclusion", result(**INDEPENDENT), result(means=(1.0, 3.09), **INDEPENDENT),
                      result(means=(1.0, 3.11), **INDEPENDENT)),
    "E direction": ("conclusion", result((0.01, 2.0, 4.0)), result((0.001, 2.0, 4.0)), result((-0.01, 2.0, 4.0))),
    "E p value": ("conclusion", result(p=0.049), result(p=0.04), result(p=0.051)),
    "E test": ("conclusion", result(p=0.049), result(p=0.049), result()),
    "E interval": ("conclusion", result(interval=(0.01, 1.0)), result(interval=(0.02, 1.0)), result(interval=(-0.01, 1.0))),
}


@pytest.mark.parametrize("limit", LIMITS)
def test_each_level_fails_just_over_its_limit(limit):
    how, old, inside, outside = LIMITS[limit]
    assert differing(old, inside, how) == set()
    assert differing(old, outside, how) == {limit[0]}


def test_each_kind_of_region_is_judged_by_itself():
    """Synthetic label arrays. Cells that stayed the same say nothing about the nucleoli: with 1,000 of them, 2 lost nucleoli
    of 100 would be 0.2 %."""
    def both(nucleoli):
        record = recorded(np.kron(np.arange(1, 1001, dtype=np.uint32).reshape(20, 50), np.ones((2, 2), np.uint32)), **CELL)
        record.add(recorded(nucleoli, **NUCLEOLI))
        return record

    summary, report = baseline.compare(both(SQUARES), both(WITHOUT[2]), "gpu")
    assert {item[:3] for item in report.found} == {("D", "all nucleoli", "changes of the number per field"),
                                                   ("D", "all nucleoli", "overlap agreement")}
    assert summary["D"]["cell"]["overlap agreement"] == 1 and summary["D"]["nucleoli"]["regions"] == 100


def test_one_run_cannot_be_judged():
    assert differing(result((1.0,)), result((1.0,)), "conclusion") == {"E"}


@pytest.mark.parametrize("limit", [limit for limit in LIMITS if limit.startswith("E")])
def test_the_saved_csv_files_give_the_same_conclusion(limit, tmp_path):
    _, old, inside, outside = LIMITS[limit]
    for name, new in (("inside", inside), ("outside", outside)):
        estimates = new["estimates"]
        tables = {"estimates": [{"quantity": "difference", "control": "Untreated", "treatment": "ActD", **estimates["difference"]}],
                  "estimates-groups": estimates["groups"], "estimates-runs": estimates["runs"], "comparisons": new["comparisons"]}
        for table, rows in tables.items():
            if rows:  # as the product: a table without rows is not saved
                write_csv(tmp_path / name / f"{table}.csv", rows)
        assert baseline.conclusion(old, baseline.saved_tables(tmp_path / name)) == baseline.conclusion(old, new)


def test_values_are_compared_only_where_the_outlines_are_the_same():
    """After nuclei were detected again, a field with other nuclei is judged by them alone: neither its values nor the
    regions made from its nuclei are compared."""
    def nuclei_and_nucleoli(nuclei, mean):
        record = recorded(nuclei, mean=mean)
        record.add(recorded(region="nucleoli", mean=mean))
        return record

    old = nuclei_and_nucleoli(SQUARES, 1.0)
    assert differing(old, nuclei_and_nucleoli(smaller(1), 2.0), "cpu") == set()
    assert differing(old, nuclei_and_nucleoli(SQUARES, 2.0), "cpu") == {"B"}
    summary, _ = baseline.compare(old, nuclei_and_nucleoli(smaller(1), 2.0), "cpu")
    assert summary["B"]["fields"] == 0 and summary["A"]["outlines made from another outline, not compared"] == 1


def test_a_field_or_region_missing_in_some_fields_is_a_difference():
    """A set, region or background that was not recorded at all is only listed."""
    def fields(*names, of="ab"):
        return baseline.Record({f"set/{name}": {} for name in of}, {}, {
            f"set/{name}": next(iter(recorded().values.values())) for name in names})

    old = fields("a/nuclei/raw", "b/nuclei/raw", "a/nuclei/automatic", "b/nuclei/automatic")
    assert differing(old, fields("a/nuclei/raw", "b/nuclei/raw", "a/nuclei/automatic"), "exact") == {"A"}
    summary, report = baseline.compare(old, fields("a/nuclei/raw", "b/nuclei/raw"))
    assert report.found == [] and summary["not recorded"] == ["set/nuclei/automatic"]
    lost = fields("a/nuclei/raw", "a/nuclei/automatic", of="a")
    assert baseline.compare(old, lost)[1].found == [("A", "set/b", "images", "recorded", "missing")]
    summary, report = baseline.compare(old, lost, partial=True)
    assert report.found == [] and summary["recorded fields"] == {"set": "1 of 2"}
    old.add(baseline.Record({"other/c": {}}))
    assert baseline.compare(old, fields("a/nuclei/raw", "b/nuclei/raw"))[0]["not recorded"] == ["other", "set/nuclei/automatic"]


def test_only_judged_levels_decide_the_exit_code(tmp_path, capsys):
    folders = [tmp_path / "old", tmp_path / "new"]
    for folder, labels in zip(folders, (SQUARES, smaller(3))):
        baseline.write(recorded(labels), folder, {})
    arguments = ["compare", *map(str, folders), "--outlines", "cpu"]
    assert baseline.main(arguments) == 0
    assert "C set/field/nuclei total area_px: 10000 | 9997" in capsys.readouterr().out
    assert baseline.main([*arguments, "--judge", "ABC"]) == 1
    with pytest.raises(SystemExit):
        baseline.main(["compare", *map(str, folders), "--judge", "ABC"])  # nothing was detected again


# --- the comparison of private files ---

def test_the_csv_comparison_prints_no_value(tmp_path, capsys):
    """Two editions number their images and revisions differently and may list rows in another order."""
    def rows(field, revision, factor=1.0):
        return [{"field_id": field, "analysis_revision_id": revision, "condition": "HIDDEN-GROUP",
                 "methods": "HIDDEN-TEXT " + field, "field_ids": json.dumps([field]), "region_id": region,
                 "HIDDEN STAIN mean": 12345.678 * region * factor, "hiddenstain__mean": 77.25 * region * factor,
                 "value": None if region == 2 else 98.7654321 * region} for region in (1, 2, 3)]

    def compared(*paths):
        code = baseline.main(["csv", *map(str, paths)])
        printed.append(capsys.readouterr().out)
        return code, [json.loads(line) for line in printed[-1].splitlines()]

    printed = []
    first, second = tmp_path / "HIDDEN-FOLDER" / "pc", tmp_path / "HIDDEN-FOLDER" / "web"
    ids = ["1" * 8 + "-1111-1111-1111-" + "1" * 12, "2" * 8 + "-2222-2222-2222-" + "2" * 12]
    write_csv(first / "regions.csv", rows(*ids))
    write_csv(second / "regions.csv", rows(*reversed(ids))[::-1])
    assert compared(first / "regions.csv", second / "regions.csv") == (0, [
        {"csv": "regions", "rows": [3, 3], "matched": 3, "over 1e-9": 0, "columns in one file only": 0,
         "largest relative difference": {}}, {"compared": 1, "in one folder only": 0, "passed": True}])

    for name in ("nucleus-table", "HIDDEN-FILE"):
        write_csv(first / f"{name}.csv", rows(*ids))
        write_csv(second / f"{name}.csv", rows(*reversed(ids), 1 + 1e-6)[:2])
    code, (table, other, _, total) = compared(first, second)
    assert code == 1 and total == {"compared": 3, "in one folder only": 0, "passed": False}
    change = pytest.approx(1e-6, rel=1e-3)
    counts = {"rows": [3, 2], "matched": 2, "over 1e-9": 4, "columns in one file only": 0}
    # The product's own column names are printed, without the stain; a file it did not write shows none.
    assert table == {"csv": "nucleus-table", **counts, "largest relative difference": {"column 7": change, "stain 1 mean": change}}
    assert other == {"csv": "other", **counts, "largest relative difference": {"column 7": change, "column 8": change}}

    (second / "HIDDEN-FILE.csv").write_bytes("値".encode("cp932"))
    with pytest.raises(SystemExit) as stopped:
        baseline.main(["csv", str(first), str(second)])
    text = "".join(printed) + capsys.readouterr().out + str(stopped.value)
    assert not re.search("hidden|12345|77\\.25|98\\.76|pc|web|[12]{8}", text, re.IGNORECASE)


def test_the_csv_comparison_names_only_the_products_columns(tmp_path, capsys):
    """A table of the researcher's own can have a name that the product uses, and groups as columns."""
    for folder, value in (("pc", 1.0), ("web", 2.0)):
        write_csv(tmp_path / folder / "counts.csv", [{"count": value, "sitp53_dmso": value, "sitp53__mean": value}])
    assert baseline.main(["csv", str(tmp_path / "pc"), str(tmp_path / "web")]) == 1
    printed = capsys.readouterr().out
    assert json.loads(printed.splitlines()[0])["largest relative difference"] == {
        "count": 0.5, "column 2": 0.5, "stain 1 mean": 0.5}
    assert "sitp53" not in printed


def test_every_number_column_of_the_demos_csv_files_has_a_name_in_the_output():
    with zipfile.ZipFile(build.PUBLIC / "seed.zip") as archive:
        files = [name for name in archive.namelist() if name.endswith(".csv")]
        assert files
        for name in files:
            rows = list(csv.DictReader(io.StringIO(archive.read(name).decode("utf-8-sig"))))
            numbers = {key for key in rows[0] if baseline.column_kind(key, [row[key] for row in rows]) == "number"}
            assert baseline.kind_of(name) != "other" and numbers <= baseline.COLUMNS, name


def test_files_with_a_generated_number_in_their_name_are_paired_by_content(tmp_path, capsys):
    """The browser names a saved partition table after its field, whose number differs between two editions."""
    def saved_tables(folder, first, *values):
        for index, value in enumerate(values):
            write_csv(tmp_path / folder / f"region-partition-{first + index:08d}-1111-1111-1111-111111111111.csv",
                      [{"nucleus_id": "1", "raw_k": value}, {"nucleus_id": "2", "raw_k": value + 1}])

    def compared(second):
        code = baseline.main(["csv", str(tmp_path / "pc"), str(tmp_path / second)])
        return code, json.loads(capsys.readouterr().out.splitlines()[-1])

    saved_tables("pc", 1, 0.5, 0.75)
    saved_tables("same", 3, 0.75, 0.5)
    saved_tables("changed", 5, 0.75, 0.6)
    saved_tables("fewer", 7, 0.5)
    assert compared("same") == (0, {"compared": 2, "in one folder only": 0, "passed": True})
    assert compared("changed") == (1, {"compared": 2, "in one folder only": 0, "passed": False})
    assert compared("fewer") == (1, {"compared": 1, "in one folder only": 1, "passed": False})


# --- recording ---

def test_a_recording_that_lacks_a_field_does_not_replace_the_baseline(tmp_path, monkeypatch):
    monkeypatch.setattr(baseline, "BASELINE", tmp_path / "baseline")  # nothing of the repository, should this fail
    baseline.write(recorded(), tmp_path / "part", {})
    with pytest.raises(SystemExit, match="lacks 87 fields, the first of them actd/"):
        baseline.main(["pack", str(tmp_path / "part")])
    assert not (tmp_path / "baseline").exists()


def detected_on_a_gpu(folder, number=1):
    """A recording of `cellpose` as scripts/cloud_measure.py keeps it, of synthetic label arrays."""
    record = baseline.Record()
    for key, region in baseline.SETS["cellpose"]["regions"].items():
        place = f"cellpose/{key}"
        record.fields[place], record.outlines[f"{place}/{region}"] = {"dna": {"sha256": "0" * 64}}, SQUARES + number
        record.values[f"{place}/{region}/raw"] = {"mask_sha256": _array_hash(SQUARES + number, "<u4"), "rows": []}
    record.recipes["cellpose"] = {"cell": {"batch_size": number}}
    baseline.write(record, folder, {"release": {"tag": None, "commit": f"{number}" * 40}, "machine": {"gpu": "Tesla L4"}})
    return folder


def test_a_gpus_detections_are_added_and_kept_when_the_other_sets_are_recorded_again(tmp_path, monkeypatch, capsys):
    """The baseline has two parts, each from one recording: neither takes anything of the other along."""
    def released(folder, commit):
        record = recorded()
        record = baseline.Record({f"{one}/{key}": item for item in record.fields.values()},
                                 {f"{one}/{key}/nuclei": SQUARES}, {f"{one}/{key}/nuclei/raw": item for item in record.values.values()})
        baseline.write(record, folder, {"release": {"tag": "v1", "commit": commit}, "machine": {"cpu": "x"}, "recorded": commit})
        return folder

    def packed(folder):
        assert baseline.main(["pack", str(folder)]) == 0
        manifest = baseline.read_json(tmp_path / "public/baseline/manifest.json")
        return baseline.load(tmp_path / "public/baseline"), manifest

    one, (key, ) = "nuclear-scale", baseline.listed("nuclear-scale")
    monkeypatch.setattr(baseline, "RECORDED", [one])  # so that a small recording is a whole one
    monkeypatch.setattr(baseline, "BASELINE", tmp_path / "public/baseline")
    (tmp_path / "public").mkdir()
    (tmp_path / "public/allowlist.json").write_text('{"other": {"sha256": "1"}}', encoding="utf-8")
    before, first = packed(released(tmp_path / "v1", "a" * 40))
    assert set(before.fields) == {f"{one}/{key}"} and "cellpose" not in first

    record, manifest = packed(detected_on_a_gpu(tmp_path / "gpu"))
    assert list(record.fields) == [f"{one}/{key}", *(f"cellpose/{name}" for name in baseline.listed("cellpose"))]
    assert len(record.outlines) == 7 and record.recipes["cellpose"] == {"cell": {"batch_size": 1}}
    assert {name: value for name, value in manifest.items() if name in baseline.ORIGIN} == {
        name: value for name, value in first.items() if name in baseline.ORIGIN}
    assert manifest["cellpose"] == {"release": {"tag": None, "commit": "1" * 40}, "machine": {"gpu": "Tesla L4"}}
    allowed = baseline.read_json(tmp_path / "public/allowlist.json")
    entry = allowed["fixtures/public/baseline/outlines.npz"]
    assert allowed["other"] and entry["sha256"] == baseline.digest((tmp_path / "public/baseline/outlines.npz").read_bytes())
    sources, licenses = (entry[about].split(" ; ") for about in ("source", "license"))
    ncl = baseline.read_json(baseline.PUBLIC / "nucleolar/manifest.json")
    for item in (ncl, *(item for name in (one, "bbbc013", "large") for item in baseline.published(name))):
        assert item["source"] in sources and item["license"] in licenses
    assert len(sources) == 4

    record, manifest = packed(released(tmp_path / "v2", "b" * 40))
    assert manifest["release"]["commit"] == manifest["recorded"] == "b" * 40 and manifest["cellpose"]["release"]["commit"] == "1" * 40
    assert len(record.fields) == 7 and len(record.outlines) == 7 and len(record.values) == 7 and "cellpose" in record.recipes
    record, manifest = packed(detected_on_a_gpu(tmp_path / "gpu2", 2))  # the whole part is replaced
    assert manifest["cellpose"]["release"]["commit"] == "2" * 40 and record.outlines["cellpose/A01/cell"].max() == 102
    assert manifest["release"]["commit"] == "b" * 40 and len(record.outlines) == 7

    small = baseline.load(tmp_path / "gpu")
    small.fields.pop("cellpose/A12")
    baseline.write(small, tmp_path / "part", {})
    with pytest.raises(SystemExit, match="lacks 1 fields, the first of them cellpose/A12"):
        baseline.main(["pack", str(tmp_path / "part")])
    monkeypatch.setattr(baseline, "MAXIMUM_BYTES", 1_000)
    with pytest.raises(SystemExit, match="more than 1,000"):
        baseline.main(["pack", str(tmp_path / "gpu")])
    assert baseline.read_json(tmp_path / "public/baseline/manifest.json") == manifest


def test_a_set_that_needs_a_gpu_is_not_recorded_here(tmp_path):
    with pytest.raises(SystemExit, match="--sets takes actd, .*, nuclear-scale$"):
        baseline.main(["record", "--here", "--sets", "cellpose", "--output", str(tmp_path / "a"), "--cache", str(tmp_path / "b")])


@pytest.fixture
def small_sources(tmp_path, monkeypatch):
    """In the place of the published images: a corner of registered ones, served by this machine under its own digests. The
    nuclei are synthetic: one number in every pixel."""
    def corner(name, at):
        return tifffile.imread(ROOT / f"fixtures/public/bbbc013/{name}.tif")[at:at + 16, at:at + 16]

    served, asked = {}, []

    class Files(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(served[self.path])

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Files)
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()

    def publish(name, planes):
        path = tmp_path / f"{name}.tiff"
        tifffile.imwrite(path, np.stack(planes), metadata={"axes": "CYX"}, photometric="minisblack", ome=True)
        served[f"/{name}.tiff"] = data = path.read_bytes()
        return {"url": f"http://127.0.0.1:{server.server_port}/{name}.tiff", "bytes": len(data),
                "sha256": baseline.digest(data), "md5": hashlib.md5(data).hexdigest()}

    public, datasets = tmp_path / "public", tmp_path / "datasets"
    shutil.copytree(ROOT / "fixtures/public/bbbc013", public / "bbbc013")
    ncl = baseline.read_json(ROOT / "fixtures/public/nucleolar/manifest.json")
    planes = {"ncl": corner("A01-gfp", 0), "dapi": corner("A01-dapi", 0)}
    source = publish("ncl", [planes["ncl"], planes["dapi"]])
    (public / "nucleolar").mkdir()
    (public / "nucleolar/manifest.json").write_text(json.dumps({**ncl, **source, "download_url": source["url"]}))
    large = baseline.read_json(baseline.DATASETS / "zenodo-6643470.json")
    for number, item in enumerate(large["fields"]):
        item["crop"] = [0, 0, 8, 8]
        large["sources"][item["id"]] = publish(f"large-{number}", [corner("A06-gfp", number + index) for index in range(4)])
    datasets.mkdir()
    (datasets / "zenodo-6643470.json").write_text(json.dumps(large))
    record = baseline.Record()
    for number, item in enumerate(large["fields"]):
        planes[item["id"]] = corner("A06-gfp", number + 1)[:8, :8]
        for stain, index in (("hoechst", 3), ("npm1", 1)):
            path = tmp_path / "plane.tif"
            tifffile.imwrite(path, np.ascontiguousarray(corner("A06-gfp", number + index)[:8, :8]), photometric="minisblack")
            record.fields.setdefault(f"large/{item['id']}", {})[stain] = {"sha256": baseline.digest(path.read_bytes())}
        record.outlines[f"large/{item['id']}/nuclei"] = np.full((8, 8), number + 1, np.uint32)
    baseline.write(record, tmp_path / "baseline", {})
    for name, value in {"PUBLIC": public, "DATASETS": datasets, "BASELINE": tmp_path / "baseline"}.items():
        monkeypatch.setattr(baseline, name, value)
    monkeypatch.setattr(build.time, "sleep", lambda seconds: None)
    monkeypatch.setenv("CYTELLECT_FIJI_EXECUTABLE", "fiji")
    monkeypatch.setattr(baseline, "nuclei_of", lambda image, fiji: (image == planes["dapi"]).astype(np.uint32) * 7)
    yield types.SimpleNamespace(served=served, asked=asked, planes=planes, record=record, folder=tmp_path)
    server.shutdown()
    server.server_close()


def test_a_gpu_gets_six_public_planes_with_their_nuclei(small_sources, tmp_path):
    fields = {field["id"]: field for field in baseline.gpu_fields(tmp_path / "cache")}
    first, fourth = ([item["id"] for item in baseline.read_json(ROOT / "services/showcase/datasets/zenodo-6643470.json")["fields"]][at]
                     for at in (0, 3))
    assert list(fields) == ["A01", "A06", "A12", "4DNFI7FAWT6C", first, fourth] == baseline.listed("cellpose")
    for name in ("A01", "A06", "A12"):  # the cells, from the nuclear stain, on the whole image
        assert np.array_equal(fields[name]["image"], tifffile.imread(ROOT / f"fixtures/public/bbbc013/{name}-dapi.tif"))
        assert (fields[name]["nuclei"], fields[name]["detector"].engine) == (None, "cellpose-sam")
    ncl = fields["4DNFI7FAWT6C"]
    assert np.array_equal(ncl["image"], small_sources.planes["ncl"]) and (ncl["nuclei"] == 7).all()  # found in the DAPI plane
    for number, name in ((1, first), (4, fourth)):  # NPM1, with the nuclei the released edition found
        assert np.array_equal(fields[name]["image"], small_sources.planes[name]) and (fields[name]["nuclei"] == number).all()
        assert fields[name]["inputs"] == small_sources.record.fields[f"large/{name}"]
    for name in (first, fourth, "4DNFI7FAWT6C"):
        detector = fields[name]["detector"]
        assert (detector.engine, detector.protocol_version, detector.model) == ("cellpose-sam-ncl-parent", "4.3.0", "cpsam_v2")
    assert small_sources.asked == ["/ncl.tiff", "/large-0.tiff", "/large-3.tiff"]  # and none of the other four
    baseline.gpu_fields(tmp_path / "cache")
    assert len(small_sources.asked) == 3


def test_an_image_that_is_not_the_published_one_is_refused(small_sources, tmp_path):
    served = small_sources.served["/ncl.tiff"]
    for other in (served[:-1], served[:-1] + bytes([served[-1] ^ 1])):  # cut short, or one bit of it changed
        small_sources.served["/ncl.tiff"] = other
        with pytest.raises(SystemExit, match="source integrity mismatch"):
            baseline.gpu_fields(tmp_path / "cache")
        assert not list((tmp_path / "cache").iterdir())  # nothing is left that the next try would take
    small_sources.served["/ncl.tiff"] = served
    assert len(baseline.gpu_fields(tmp_path / "cache")) == 6


def test_the_nuclei_of_a_baseline_are_used_for_its_own_image_only(small_sources, tmp_path, monkeypatch):
    small_sources.record.fields[f"large/{baseline.listed('cellpose')[4]}"]["npm1"] = {"sha256": "0" * 64}
    baseline.write(small_sources.record, tmp_path / "baseline", {})
    with pytest.raises(SystemExit, match="the baseline's nuclei were found in another image"):
        baseline.gpu_fields(tmp_path / "cache")


def test_the_nuclei_of_the_ncl_image_come_from_the_baseline_once_it_has_them(small_sources, tmp_path, monkeypatch):
    monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE")
    with pytest.raises(SystemExit, match="set CYTELLECT_FIJI_EXECUTABLE"):
        baseline.gpu_fields(tmp_path / "cache")
    assert small_sources.asked == []  # before anything is downloaded
    small_sources.record.outlines["cellpose/4DNFI7FAWT6C/nuclei"] = np.full((16, 16), 5, np.uint32)
    baseline.write(small_sources.record, tmp_path / "baseline", {})
    assert (baseline.gpu_fields(tmp_path / "cache")[3]["nuclei"] == 5).all()


@pytest.mark.fiji
def test_the_nuclei_for_a_gpu_are_found_as_the_product_finds_them(saved):
    fiji = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not fiji:
        pytest.skip("Real Fiji runtime not configured; this check has NOT passed")
    nuclei = baseline.nuclei_of(tifffile.imread(ROOT / "fixtures/public/bbbc013/A01-dapi.tif"), fiji)
    assert np.array_equal(nuclei, saved.outlines["bbbc013/A01/nuclei"])


@pytest.mark.parametrize(("changes", "commit"), [("", "a" * 40), (" M services/api/app.py", None)])
def test_a_recording_in_this_process_names_the_commit_of_its_source_only(changes, commit, tmp_path, monkeypatch):
    """Not one left in the shell by the recording of a release, and none for a source with uncommitted changes."""
    monkeypatch.setattr(engine, "_bridge_cache", None)
    monkeypatch.setenv("CYTELLECT_CODE_REVISION", "b" * 40)
    monkeypatch.setenv("CYTELLECT_FIJI_EXECUTABLE", "fiji")
    monkeypatch.setattr(baseline, "git", lambda *arguments: changes if arguments[0] == "status" else "a" * 40)
    monkeypatch.setattr(build, "open_api", lambda *arguments: os.environ.get("CYTELLECT_CODE_REVISION"))
    assert baseline.open_server(argparse.Namespace(here=True), tmp_path) == (commit, "checkout")
    assert engine._bridge_cache == tmp_path / "engine-cache"  # a prepared engine needs a place, as a worker has one


# --- the files ---

def test_the_files_match_the_manifest(saved):
    """Each file is the one the manifest describes, small enough to keep, without generated numbers or paths, and made
    from registered images only."""
    folder = baseline.BASELINE
    # `cellpose` comes with the first measurement on a GPU (units-analysis.md, M1-2), and then as a whole.
    sets = [name for name in baseline.SETS if name != "cellpose" or any(place.startswith("cellpose/") for place in saved.fields)]
    assert set(saved.fields) == {f"{name}/{key}" for name in sets for key in baseline.listed(name)}
    assert sum(path.stat().st_size for path in folder.iterdir()) <= baseline.MAXIMUM_BYTES
    allowed = baseline.read_json(ROOT / "fixtures/public/allowlist.json")
    scenes = {scene["id"]: scene for scene in baseline.read_json(build.PUBLIC / "manifest.json")["scenes"]}
    for name in dict.fromkeys(place.split("/")[0] for place in saved.fields):
        entry = baseline.SETS[name]
        inputs = {place.split("/", 1)[1]: files for place, files in saved.fields.items() if place.startswith(f"{name}/")}
        if entry.get("gpu"):
            ncl = baseline.read_json(baseline.PUBLIC / "nucleolar/manifest.json")
            assert inputs == {
                **{key: {"dapi": saved.fields[f"bbbc013/{key}"]["dapi"]} for key in ("A01", "A06", "A12")},
                ncl["accession"]: dict.fromkeys(("dapi", "ncl"), {"sha256": ncl["sha256"]}),
                **{key: saved.fields[f"large/{key}"] for key in inputs if f"large/{key}" in saved.fields}}
            continue
        if "files" in entry:
            assert inputs == {key: {stain: {"sha256": allowed[f"fixtures/public/{entry['list']}/{file}"]["sha256"]}
                                    for stain, file in files.items()} for key, files in entry["files"].items()}
            continue
        listed = baseline.read_json(baseline.DATASETS / entry["list"])
        assert list(inputs) == [item["id"] for item in listed["fields"]]
        if scene := scenes.get(listed["id"]):
            assert inputs == {item["id"]: {stain: {"sha256": made["tiff_sha256"]}
                                           for stain, made in item["derivation"].items()} for item in scene["fields"]}
    masks = {key.rsplit("/", 1)[0]: value["mask_sha256"] for key, value in saved.values.items()}
    assert set(saved.outlines) == set(masks)
    ci = [name for name in masks if name.split("/")[0] in CI]
    assert {name: _array_hash(saved.outlines[name], "<u4") for name in ci} == {name: masks[name] for name in ci}
    text = (folder / "manifest.json").read_text(encoding="utf-8") + json.dumps([saved.values, saved.results])
    assert not baseline.UUID.search(text) and not re.search(r"/(home|root|tmp|data|Users)/|:\\\\", text)


def test_a_running_server_is_waited_for(monkeypatch):
    answers = {"runs": iter([["queued"], ["succeeded"], ["succeeded"]]), "jobs": iter([["running"], ["succeeded"]])}
    waited = []
    monkeypatch.setattr(build.time, "sleep", waited.append)

    class Server:
        app = None

        def get(self, path):
            return [{"state": state} for state in next(answers[path.rsplit("/", 1)[1]])]

    build.drain(Server(), "workspace")
    assert waited == [1, 1]
