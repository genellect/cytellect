"""What a container gets for a job (cytellect_api.cloud.bundle), and what becomes of a job that asks for more (cytellect_worker.cloud.bundle_store).
That every kind of job finds all it needs is shown by the tests of these jobs themselves, which CI runs with bundles alone (bundle_plugin.py)."""

import ast
import errno
import hashlib
import http.server
import json
import threading
import time
from pathlib import Path

import pytest
from bundles import container, work_of
from cytellect_api import db
from cytellect_api.cloud.bundle import KINDS, _Collected, job_bundle
from cytellect_api.config import Settings
from cytellect_api.db import fields, jobs, revisions, workspaces
from cytellect_api.files import StorageError
from cytellect_api.observations import SUMMARY
from cytellect_worker.cloud import bundle_store
from cytellect_worker.cloud.bundle_store import BundleFiles, fetch, place_of
from cytellect_worker.regions import run_region_analysis
from sqlalchemy import Table, select, update
from test_region_compartment_worker import compartments

WORKER = Path(__file__).parents[1] / "services/worker/src/cytellect_worker"


@pytest.fixture
def plasm(tmp_path, monkeypatch):
    """The nucleoplasm of an image, which is made from its nuclei and its nucleoli: the analysis that needs the most."""
    store, _, config = compartments(tmp_path, monkeypatch)
    with store.transaction() as conn:
        if conn.execute(select(workspaces.c.id).where(workspaces.c.id == "w")).first() is None:
            conn.execute(workspaces.insert().values(id="w", owner="lab:secret", title="A secret title", created=1.0, expires=2.0, bytes=0,
                                                    created_by="a person", analysis_plan={"purpose": "secret"}))
        else:
            conn.execute(update(workspaces).values(owner="lab:secret", title="A secret title", created_by="a person", analysis_plan={"purpose": "secret"}))
        conn.execute(revisions.insert().values(id="plasm", workspace_id="w", config=config, state="running", reviewed=False, created=1.0))
        conn.execute(jobs.insert().values(id="job", workspace_id="w", revision_id="plasm", kind="analysis", state="running", payload={}, created=1.0,
                                          attempts=1, lease="lease", lease_until=1e12))
    return store, dict(store.one(jobs, id="job"))


def test_a_bundle_holds_the_sources_and_not_whose_they_are(plasm):
    store, job = plasm
    with store.transaction() as conn:
        conn.execute(update(workspaces).values(lab_id="secret"))
        conn.execute(update(jobs).values(lab_id="secret"))
        conn.execute(update(fields).values(storage={"ch0.tif": {"key": "labs/secret/w/fields/f1/ch0.tif"}}))
    job = dict(store.one(jobs, id="job"))
    bundle = job_bundle(store, job)
    assert set(bundle.rows) == {"jobs", "workspaces", "revisions", "fields"} and "secret" not in json.dumps(bundle.rows)
    assert {row["id"] for row in bundle.rows["revisions"]} == {"plasm", "nuclear", "nucleoli"}
    # On Windows this test has the place of a result as `results\\nuclear`.
    assert {(place.replace("\\", "/").split("/")[-1], name) for place, name in bundle.files} == {
        ("f1", "ch0.tif"), ("f1", "ch1.tif"), *((source, name) for source in ("nuclear", "nucleoli")
                                                for name in ("measurements.json", "provenance.json", "f1/labels.npy"))}


def test_a_revision_of_another_workspace_that_a_condition_names_does_not_come_along(plasm):
    store, job = plasm
    with store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == "nucleoli").values(workspace_id="other"))
    bundle = job_bundle(store, job)
    assert "nucleoli" not in {row["id"] for row in bundle.rows["revisions"]} and ("revisions", "nucleoli") in bundle.absent_rows
    assert not [file for file in bundle.files if "nucleoli" in file[0]]


def analysed(store, output):
    run_region_analysis(store, Settings(store.root), {"revision_id": "plasm", "workspace_id": "w"}, output)
    return json.loads((output / "measurements.json").read_text(encoding="utf-8"))


def test_the_nucleoplasm_is_the_same_with_the_bundle_alone(tmp_path, plasm):
    store, job = plasm
    there = analysed(container(tmp_path / "container", work_of(store, job)), tmp_path / "there")
    here = analysed(store, tmp_path / "here")
    assert there == here and here["field_failures"] == []
    for path in (tmp_path / "here").rglob("*.*"):
        assert (tmp_path / "there" / path.relative_to(tmp_path / "here")).read_bytes() == path.read_bytes(), path.name


@pytest.mark.parametrize("what", ["row nuclear", "row nucleoli", "row f1", *(f"file {name}" for name in (
    "f1/ch0.tif", "nuclear/measurements.json", "nuclear/f1/labels.npy", "nucleoli/measurements.json", "nucleoli/provenance.json", "nucleoli/f1/labels.npy"))])
def test_what_is_neither_there_nor_absent_is_noted(tmp_path, plasm, what):
    """The analysis goes on with its other images, so that the job itself has to end for it (child.py, _run_job)."""
    kind, name = what.split(" ")
    work = work_of(*plasm)
    if kind == "row":
        work["rows"] = {table: [row for row in rows if row["id"] != name] for table, rows in work["rows"].items()}
        work["rows"] = {table: rows for table, rows in work["rows"].items() if rows}
    else:
        work["files"] = [file for file in work["files"] if not file["path"].endswith(name)]
    store = container(tmp_path / "container", work)
    assert analysed(store, tmp_path / "output")["field_failures"] and store.missing


def test_what_a_pc_does_not_find_either_is_no_fault_of_the_bundle(tmp_path, plasm):
    store, job = plasm
    store.files.get("results/nucleoli", "f1/labels.npy").unlink()
    there = container(tmp_path / "container", work_of(store, job))
    assert analysed(there, tmp_path / "output")["field_failures"] == [{"field_id": "f1", "reason": "region_input_file_missing"}]
    assert there.missing == []


@pytest.mark.parametrize("change", [lambda file: {**file, "sha256": "0" * 64}, lambda file: {**file, "bytes": file["bytes"] + 1},
                                    lambda file: {**file, "codec": "cyz"}])
def test_a_file_that_is_not_what_was_recorded_ends_the_job(tmp_path, plasm, change):
    work = work_of(*plasm)
    work["files"][0] = change(work["files"][0])
    with pytest.raises(ValueError, match="^bundle_file_damaged$"):
        container(tmp_path / "container", work)
    assert not list((tmp_path / "container/bundle").rglob("*.partial"))


def test_a_file_that_came_before_is_compared_and_not_fetched_again(tmp_path):
    source, target = tmp_path / "source", tmp_path / "folder" / "target"
    source.write_bytes(b"pixels")
    file = {"url": source.as_uri(), "codec": "none", "bytes": 6, "sha256": hashlib.sha256(b"pixels").hexdigest()}
    fetch(file, target)
    source.unlink()
    fetch(file, target)
    assert target.read_bytes() == b"pixels"
    target.write_bytes(b"others")
    source.write_bytes(b"pixels")
    fetch(file, target)
    assert target.read_bytes() == b"pixels"


@pytest.fixture
def storage():
    """A storage that answers with what the test says, one after the other and the last one again: a status and the bytes that come of
    six, or None for pieces without a length that break off."""
    answers, asked = [], []

    class Answers(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            asked.append(self.path)
            status, content = answers.pop(0) if len(answers) > 1 else answers[0]
            self.send_response(status)
            self.send_header("Connection", "close")
            self.send_header(*(("Transfer-Encoding", "chunked") if content is None else ("Content-Length", "6")))
            self.end_headers()
            self.wfile.write(b"6\r\npix" if content is None else content)
            self.close_connection = True

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answers)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield answers, asked, {"url": f"http://127.0.0.1:{server.server_port}/file", "codec": "none", "bytes": 6,
                           "sha256": hashlib.sha256(b"pixels").hexdigest()}
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("first", [(200, b"pix"), (200, None), (503, b"broken"), (429, b"broken")])
def test_a_file_that_did_not_come_whole_is_asked_for_again(tmp_path, monkeypatch, storage, first):
    monkeypatch.setattr(bundle_store, "WAITS", (0.01, 0.01))
    answers, asked, file = storage
    answers[:] = [first, (200, b"pixels")]
    fetch(file, tmp_path / "target")
    assert (tmp_path / "target").read_bytes() == b"pixels" and len(asked) == 2


@pytest.mark.parametrize("answer, error, times", [((503, b"broken"), StorageError, 3), ((200, b"pix"), StorageError, 3), ((200, None), StorageError, 3),
                                                  ((403, b"broken"), StorageError, 1), ((404, b"broken"), ValueError, 1), ((400, b"broken"), ValueError, 1)])
def test_only_what_another_time_can_help_is_a_fault_of_the_storage(tmp_path, monkeypatch, storage, answer, error, times):
    """After a fault of the storage the job waits again, and that is not counted."""
    monkeypatch.setattr(bundle_store, "WAITS", (0.01, 0.01))
    answers, asked, file = storage
    answers[:] = [answer]
    with pytest.raises(error) as raised:
        fetch(file, tmp_path / "target")
    assert len(asked) == times and str(raised.value) == ("bundle_file" if error is StorageError else "bundle_file_damaged")
    assert not [*tmp_path.iterdir()]


def test_a_full_disk_is_no_fault_of_the_storage(tmp_path, monkeypatch, storage):
    answers, asked, file = storage
    answers[:] = [(200, b"pixels")]

    def full(pieces, record, target):
        next(iter(pieces))
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(bundle_store, "restore", full)
    with pytest.raises(OSError) as raised:
        fetch(file, tmp_path / "target")
    assert raised.value.errno == errno.ENOSPC and not isinstance(raised.value, StorageError) and len(asked) == 1


def test_when_one_file_does_not_come_the_others_are_not_asked_for(tmp_path, monkeypatch, plasm, storage):
    monkeypatch.setattr(bundle_store, "WAITS", (0.01, 60.0))
    answers, asked, file = storage
    answers[:] = [(503, b"broken")]
    files = [{**file, "path": f"runs/{number}"} for number in range(400)]
    files[3]["url"] += "-gone"
    known = fetch

    def once(one, target, stopped):  # This one is given up at once, while the others wait to ask again.
        if one["url"].endswith("-gone"):
            raise StorageError("bundle_file")
        known(one, target, stopped)

    monkeypatch.setattr(bundle_store, "fetch", once)
    begun = time.monotonic()
    with pytest.raises(StorageError):
        BundleFiles(plasm[0], {"files": files, "absent_files": []}).fetch_all()
    assert time.monotonic() - begun < 30 and len(asked) < 50


@pytest.mark.parametrize("content", ["{\"fields\": ", "[]"])
@pytest.mark.parametrize("name", ["measurements.json", "provenance.json"])
def test_a_report_that_cannot_be_read_goes_along_as_it_is(plasm, name, content):
    """The job says so, as on a PC."""
    store, job = plasm
    store.files.get("results/nuclear", name).write_text(content, encoding="utf-8")
    bundle = job_bundle(store, {**job, "revision_id": "nuclear", "kind": "statistics"})
    assert ("results/nuclear", name) in {(place.replace("\\", "/"), file) for place, file in bundle.files}


def test_of_a_saved_comparison_an_export_reads_what_was_saved_without_observations(plasm):
    store, job = plasm
    folder = store.root / "results/comparison"
    folder.mkdir()
    (folder / "result.json").write_text("not read", encoding="utf-8")
    (folder / SUMMARY).write_text('{"spec": {"metric": "area"}}', encoding="utf-8")
    found = _Collected(store, job)
    assert found.comparison({"result_dir": "results/comparison"}) == {"spec": {"metric": "area"}} and not found._reports
    assert found.bundle().files == [("results/comparison", "result.json"), ("results/comparison", SUMMARY)]
    # One of an earlier version has no such file, and this one cannot be read.
    (folder / SUMMARY).unlink()
    found = _Collected(store, job)
    assert found.comparison({"result_dir": "results/comparison"}) == {} and found.bundle().absent_files == [("results/comparison", SUMMARY)]


@pytest.mark.parametrize("parts", [(), ("",), ("..", "a"), ("/etc/passwd",), ("runs/../../a",), ("runs", "")])
def test_no_name_leads_out_of_the_folder(tmp_path, parts):
    with pytest.raises(ValueError, match="invalid_storage_path"):
        place_of(tmp_path, *parts)


def test_a_job_that_no_container_does_has_no_bundle(plasm):
    store, job = plasm
    with pytest.raises(ValueError, match="job_kind_not_allowlisted"):
        job_bundle(store, {**job, "kind": "another"})
    # That of an import has no more than the job itself: its container asks for the files (cloud/reading.py).
    found = job_bundle(store, {**job, "kind": "import", "payload": {"carried": {"ready": {}}}})
    assert found.rows.keys() == {"jobs", "workspaces"} and found.rows["jobs"][0]["payload"] == {} and not found.files
    assert set(KINDS) == {"analysis", "statistics", "table-statistics", "figure-render", "publication-package", "export"}


def test_a_table_of_people_or_talks_is_in_no_bundle():
    source = (Path(__file__).parents[1] / "services/api/src/cytellect_api/cloud/bundle.py").read_text(encoding="utf-8")
    named = {node.id for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Name) and isinstance(getattr(db, node.id, None), Table)}
    # `attempts` is only asked which answers of the GPU there are (_analysis): no row of it goes along.
    assert named == {"attempts", "fields", "jobs", "replaced_fields", "revisions", "tables", "workspace_analysis_specs", "workspace_selections", "workspaces"}


def test_the_places_where_a_job_asks_the_database_itself_are_known():
    """BundleStore sees what is asked through one(), field() and rows(). These ask with a statement: what they read is in the bundle
    (bundle.py, _statistics), and nothing would notice if another one read something else."""
    found = [f"{path.name} {function.name}" for path in sorted(WORKER.glob("*.py")) for function in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
             if isinstance(function, ast.FunctionDef) for node in ast.walk(function)
             if isinstance(node, ast.Attribute) and node.attr == "read" and isinstance(node.value, ast.Name) and node.value.id == "store"]
    around = {"main.py cleanup", "main.py _returned_after_purge", "leftovers.py forget_stopped_runs"}  # Of the worker of a PC, around the jobs.
    assert sorted(name for name in found if name not in around and not name.startswith(("imports.py", "supervision.py"))) == [
        "common_statistics.py run_common_statistics", "common_statistics.py run_common_statistics", "descriptive.py run_descriptive",
        "descriptive.py run_descriptive", "region_comparisons.py run_region_comparison"]


def test_the_bundle_is_not_for_a_pc(tmp_path):
    """What only the Web service uses is not loaded by the worker of a PC (test_cloud_boundary.py starts one)."""
    for path in WORKER.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        outside = [node for node in tree.body if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(("cloud", "cytellect_api.cloud"))]
        assert not outside, path.name

