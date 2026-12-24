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
import sys
import zipfile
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
NUCLEOLI = {"region": "nucleoli"}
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
    assert set(saved.fields) == {f"{name}/{key}" for name in baseline.SETS for key in baseline.listed(name)}
    assert sum(path.stat().st_size for path in folder.iterdir()) <= baseline.MAXIMUM_BYTES
    allowed = baseline.read_json(ROOT / "fixtures/public/allowlist.json")
    scenes = {scene["id"]: scene for scene in baseline.read_json(build.PUBLIC / "manifest.json")["scenes"]}
    for name in dict.fromkeys(place.split("/")[0] for place in saved.fields):
        entry = baseline.SETS[name]
        inputs = {place.split("/", 1)[1]: files for place, files in saved.fields.items() if place.startswith(f"{name}/")}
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
