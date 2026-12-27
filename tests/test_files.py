"""The window to a Store's saved files (cytellect_api/files.py, results.py). The files hold synthetic (合成) bytes."""

import asyncio
import errno
import json
import os
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from cytellect_analysis.images import sha256
from cytellect_api.config import Settings
from cytellect_api.db import (
    CommitUnanswered,
    Store,
    fields,
    jobs,
    next_position,
    revisions,
    tables,
    uid,
    workspaces,
)
from cytellect_api.files import Draft, StoredLinkError
from cytellect_api.results import require_result, result_file
from cytellect_api.storage import write_json
from cytellect_worker.main import cleanup
from fake_s3 import FakeS3
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import update
from test_api_optional_channels import metadata, tif_bytes
from test_api_worker import HEADERS, authenticated
from test_csv import content
from test_region_api import make_field, region_request
from test_region_ome import ome_bytes
from test_region_ome import upload as upload_ome

SAVED = ("runs/a/output/result.json", "runs/a/output/f/labels.npy", "workspaces/w/fields/f/ch0.tif",
         "workspaces/w/tables/t/table.json")


def with_files(root):
    store = Store(root)
    for place in SAVED:
        path = store.root / place
        path.parent.mkdir(parents=True)
        path.write_text(place, encoding="utf-8")
    return store


@pytest.fixture
def store(tmp_path):
    return with_files(tmp_path / "data")


def test_get_returns_the_recorded_file(store):
    files = store.files
    assert files.get("runs/a/output", "result.json") == store.safe_path("runs/a/output", "result.json")
    assert files.get("runs/a/output", "f", "labels.npy") == files.get("runs/a/output", "f/labels.npy")
    assert files.field("w", "f", "ch0.tif").read_text(encoding="utf-8") == "workspaces/w/fields/f/ch0.tif"
    assert files.table("w", "t", "table.json").read_text(encoding="utf-8") == "workspaces/w/tables/t/table.json"
    assert files.field_has("w", "f", "ch0.tif") and not files.field_has("w", "f", "ch1.tif")


def test_a_data_folder_that_is_itself_behind_a_link_is_used(tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "data").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    store = with_files(tmp_path / "data")
    assert store.files.get("runs/a/output", "result.json") == (tmp_path / "elsewhere/runs/a/output/result.json").resolve()


@pytest.mark.parametrize("target", ["inside", "outside"])
@pytest.mark.parametrize("linked", ["file", "folder"])
def test_a_link_or_a_missing_file_is_not_found(store, tmp_path, linked, target):
    with pytest.raises(FileNotFoundError) as missing:
        store.files.get("runs/a/output", "absent.json")
    assert not isinstance(missing.value, StoredLinkError)
    with pytest.raises(FileNotFoundError) as folder:
        store.files.get("runs/a/output", "f")
    assert not isinstance(folder.value, StoredLinkError)
    place = store.root / ("runs/a/output/result.json" if linked == "file" else "runs/a")
    moved = (store.root if target == "inside" else tmp_path) / "moved"
    place.rename(moved)
    place.symlink_to(moved, target_is_directory=linked == "folder")
    with pytest.raises(StoredLinkError):
        store.files.get("runs/a/output", "result.json")
    # A link is refused before anything is asked about its target.
    moved.unlink() if linked == "file" else moved.rename(tmp_path / "gone")
    with pytest.raises(StoredLinkError):
        store.files.get("runs/a/output", "result.json")


def test_a_junction_is_a_link(store, monkeypatch):
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(store.root / "runs"), str(store.root / "junction"))
    else:  # Only Windows has them: any folder of that name stands in for one.
        (store.root / "runs").rename(store.root / "junction")
        monkeypatch.setattr(Path, "is_junction", lambda path: path.name == "junction")
    try:
        with pytest.raises(StoredLinkError):
            store.files.get("junction/a/output", "result.json")
        assert not store.files.has("junction/a/output", "result.json")
    finally:
        if os.name == "nt":
            (store.root / "junction").rmdir()


@pytest.mark.parametrize("parts", [
    ("..", "outside.json"), ("runs/a/output", "../../../../outside.json"), ("runs/a/output/f/..", "result.json"),
    ("runs/a/output", ""), ("", "runs/a/output/result.json"), (), ("{absolute}",), ("runs/a/output", "{absolute}"),
    *([("runs/a/output", r"\outside.json"), ("runs/a/output", "C:outside.json")] if os.name == "nt" else [])])
def test_a_path_outside_the_data_folder_is_refused(store, parts):
    (store.root.parent / "outside.json").write_text("outside", encoding="utf-8")
    parts = [part.format(absolute=store.root / "runs/a/output/result.json") for part in parts]
    for ask in (store.files.get, store.files.has, store.files.record):
        with pytest.raises(ValueError, match="^invalid_storage_path$"):
            ask(*parts)


def test_has_is_false_for_a_link_and_a_folder(store):
    output = store.root / "runs/a/output"
    (output / "link.json").symlink_to(output / "result.json")
    (output / "dangling.json").symlink_to(output / "absent.json")
    assert store.files.has("runs/a/output", "result.json")
    for name in ("link.json", "dangling.json", "f", "absent.json", "absent/result.json", "result.json/result.json"):
        assert not store.files.has("runs/a/output", name)


@pytest.mark.parametrize("error", [errno.EACCES, errno.EBADF], ids=errno.errorcode.get)
def test_a_file_on_a_drive_that_does_not_answer_is_not_called_missing(store, monkeypatch, error):
    """The reader of a report waits and asks again, but not for one that is missing (outcomes.py). Path.is_file calls it
    missing for the second error, and since Python 3.14 for any."""
    ask = Path.stat

    def stat(path, *, follow_symlinks=True):
        if path.name == "result.json" and follow_symlinks:
            raise OSError(error, "not now")
        return ask(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", stat)
    with pytest.raises(OSError, match="not now") as failed:
        store.files.get("runs/a/output", "result.json")
    assert failed.value.errno == error


def test_has_answers_as_path_is_file_does(store, monkeypatch):
    """Endpoints that only ask keep their answers, those for a drive that does not answer included."""
    monkeypatch.setattr(Path, "is_file", lambda path: False)
    assert not store.files.has("runs/a/output", "result.json")

    def not_now(path):
        raise PermissionError("not now")

    monkeypatch.setattr(Path, "is_file", not_now)
    with pytest.raises(PermissionError, match="not now"):
        store.files.has("runs/a/output", "result.json")


def test_record_is_the_size_and_hash(store):
    path = store.root / "runs/a/output/result.json"
    assert store.files.record("runs/a/output", "result.json") == {"bytes": path.stat().st_size, "sha256": sha256(path)}
    with pytest.raises(FileNotFoundError):
        store.files.record("runs/a/output", "absent.json")


def test_a_folder_and_a_work_place_need_not_exist(store):
    assert store.files.folder("runs/a/output", ("result.json", "absent.json")) == store.safe_path("runs/a/output")
    assert store.files.folder("runs/b/output", ()) == store.safe_path("runs/b/output")
    assert store.files.work("engine-cache", "x") == store.safe_path("engine-cache", "x")
    # What an import keeps of its own lies here on a PC, and goes with the workspace.
    assert store.files.work("workspaces", "w", "imports", "i") == store.root / "workspaces/w/imports/i"
    for ask in (lambda: store.files.folder("../outside", ()), lambda: store.files.work("..", "outside")):
        with pytest.raises(ValueError, match="^invalid_storage_path$"):
            ask()


def test_send_answers_with_the_file_and_its_name(store):
    api = FastAPI()
    api.get("/file")(lambda: store.files.send("runs/a/output", "result.json", media_type="application/json",
                                              filename="figure 1.json"))
    response = TestClient(api).get("/file")
    path = store.root / "runs/a/output/result.json"
    assert response.status_code == 200 and response.content == path.read_bytes()
    assert response.headers["content-type"] == "application/json"
    assert response.headers["content-length"] == str(path.stat().st_size)
    assert response.headers["content-disposition"] == "attachment; filename*=utf-8''figure%201.json"
    with pytest.raises(FileNotFoundError):
        store.files.send("runs/a/output", "absent.json", media_type="application/json", filename="absent.json")


@pytest.mark.parametrize("kind", ["fields", "tables"])
@pytest.mark.parametrize("end", [None, HTTPException(422, "refused"), OSError(errno.ENOSPC, "no space left"), KeyboardInterrupt()],
                         ids=["found-its-row", "refused", "fault", "stopped"])
def test_a_draft_without_keep_leaves_nothing(store, kind, end):
    with pytest.raises(type(end)) if end else nullcontext(), store.files.draft("w", kind, "new") as draft:
        assert draft.folder == store.root / "workspaces/w" / kind / "new"
        (draft.folder / "inner").mkdir()
        (draft.folder / "inner" / "ch0.tif").write_bytes(b"pixels")
        assert draft.publish() is None
        if end:
            raise end
    assert not draft.folder.exists()
    assert store.files.field_has("w", "f", "ch0.tif") and store.files.table("w", "t", "table.json")


def test_a_kept_draft_stays(store):
    with store.files.draft("w", "fields", "new") as draft:
        (draft.folder / "ch0.tif").write_bytes(b"pixels")
        draft.keep()
    # What fails once the row is saved does not take the files of the row away.
    with pytest.raises(RuntimeError), store.files.draft("w", "tables", "new") as draft:
        (draft.folder / "table.json").write_bytes(b"{}")
        draft.keep()
        raise RuntimeError
    assert store.files.field("w", "new", "ch0.tif").read_bytes() == b"pixels"
    assert store.files.table("w", "new", "table.json").read_bytes() == b"{}"


@pytest.fixture(params=["a PC", "the Web service"])
def held(request, tmp_path):
    """A Store with one workspace, and its number: with the window to a folder, and with that to an object storage."""
    store, wid = Store(tmp_path / "data"), uid()
    with store.transaction() as conn:
        conn.execute(workspaces.insert().values(id=wid, owner="o", title="w", created=1.0, expires=time.time() + 3600, bytes=0, lab_id=uid()))
    if request.param == "a PC":
        yield store, wid
        return
    pytest.importorskip("boto3")
    from cytellect_api.cloud.files import connect_files

    with FakeS3() as storage:
        connect_files(store, Settings(store.root, **storage.settings))
        yield store, wid


def saved(store, wid, fid, end):
    """An image as a registration saves it: its files, its row, and then what ends the request."""
    with store.files.draft(wid, "fields", fid) as draft:
        (draft.folder / "ch0.tif").write_bytes(b"pixels")
        storage = draft.publish()
        with store.transaction() as conn:
            conn.execute(fields.insert().values(id=fid, workspace_id=wid, metadata={}, image_info={}, position=next_position(conn, wid), storage=storage))
        end()


def test_a_draft_stays_when_nobody_knows_whether_its_row_was_saved(held):
    store, wid = held
    first, second = uid(), uid()

    def unanswered():
        raise CommitUnanswered

    def ended():
        """The server stops while the request closes what was sent: the end of the request takes the place of the first error."""
        try:
            raise CommitUnanswered
        finally:
            raise asyncio.CancelledError

    with pytest.raises(CommitUnanswered):
        saved(store, wid, first, unanswered)
    with pytest.raises(asyncio.CancelledError):
        saved(store, wid, second, ended)
    assert [store.files.field(wid, fid, "ch0.tif").read_bytes() for fid in (first, second)] == [b"pixels"] * 2


@pytest.mark.parametrize("error", [HTTPException(422, "unsupported_or_invalid_image"), FileNotFoundError("ch0.tif")])
def test_what_fails_because_the_workspace_was_deleted_says_so(held, error):
    store, wid = held

    def deleted():
        with store.transaction() as conn:
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(deleted=True))
        store.files.delete_workspace(wid, ())

    with pytest.raises(type(error)), store.files.draft(wid, "fields", uid()):
        raise error  # The workspace is there: it is told as it is.
    with pytest.raises(HTTPException) as refused, store.files.draft(wid, "fields", uid()):
        deleted()
        raise error
    assert (refused.value.status_code, refused.value.detail) == (404, "workspace_not_found")
    # A request that was ended is still ended.
    with pytest.raises(asyncio.CancelledError), store.files.draft(wid, "fields", uid()):
        deleted()
        raise asyncio.CancelledError


def test_the_space_that_is_left_is_that_of_the_data_folder(store, monkeypatch):
    monkeypatch.setattr("cytellect_api.files.shutil.disk_usage", lambda folder: SimpleNamespace(total=100, free=12) if folder == store.root else None)
    assert store.files.free() == 12


def test_a_draft_takes_no_place_that_is_taken(store):
    with pytest.raises(FileExistsError), store.files.draft("w", "fields", "f"):
        pass
    assert store.files.field_has("w", "f", "ch0.tif")


@pytest.mark.parametrize("name", ["", ".", "..", "f/..", "f/inner", "f/", "{absolute}", *(["f\\inner", "C:f"] if os.name == "nt" else [])])
def test_only_a_folder_of_its_own_is_made_or_deleted(store, name):
    """An empty number would be the folder of every image, or of every workspace."""
    name = name.format(absolute=store.root / "runs")
    for ask in (lambda: store.files.draft("w", "fields", name).__enter__(), lambda: store.files.draft(name, "fields", "new").__enter__(),
                lambda: store.files.delete_workspace(name, ()), lambda: store.files.delete_workspace("unknown", (name,))):
        with pytest.raises(ValueError, match="^invalid_storage_path$"):
            ask()
    assert all(store.files.has(place) for place in SAVED)


def test_delete_workspace_can_be_repeated(store, monkeypatch):
    """Windows deletes no file that another program has open: the deletion stops there, and is not called done."""
    for place in ("workspaces/other/fields/f/ch0.tif", "runs/b/output/result.json"):
        (store.root / place).parent.mkdir(parents=True)
        (store.root / place).write_text(place, encoding="utf-8")
    remove = os.unlink

    def in_use(path, **where):
        if os.path.basename(path) == "result.json":
            raise PermissionError(errno.EACCES, "in use")
        remove(path, **where)

    with monkeypatch.context() as patch:
        patch.setattr(os, "unlink", in_use)
        with pytest.raises(PermissionError, match="in use"):
            store.files.delete_workspace("w", ["a"])
    assert not (store.root / "workspaces/w").exists() and store.files.has("runs/a/output/result.json")
    assert store.files.delete_workspace("w", ["never", "a"]) == 1
    assert store.files.delete_workspace("w", ["never", "a"]) == 0
    assert store.files.has("workspaces/other/fields/f/ch0.tif") and store.files.has("runs/b/output/result.json")


def test_only_results_folders_of_the_old_layout_are_deleted(store):
    """`result_dir` as the versions so far have recorded it: below `results` or `artifacts` first, then in the attempt."""
    kept = ["runs/b/output", "workspaces/other", "results/three", "artifacts/three", "elsewhere/one"]
    for place in (*kept, "results/one", "artifacts/two"):
        (store.root / place).mkdir(parents=True)
        (store.root / place / "result.json").write_text(place, encoding="utf-8")
    recorded = ["results/one", "artifacts/two", "runs/a/output", "results/gone", *kept[:2], kept[-1], "results", "artifacts", ".",
                "results/one/../../workspaces/other"]
    assert store.files.delete_workspace("w", ["a"], recorded) == 4
    assert not any((store.root / place).exists() for place in ("results/one", "artifacts/two", "runs/a", "workspaces/w"))
    assert all(store.files.has(place, "result.json") for place in kept)
    with pytest.raises(ValueError, match="^invalid_storage_path$"):
        store.files.delete_workspace("other", ["b"], ["../outside"])
    assert all(store.files.has(place, "result.json") for place in kept)


def test_a_folder_on_a_drive_that_does_not_answer_is_not_called_deleted(store, monkeypatch):
    """The rows would go, and nothing would find the files again. Path.exists says no since Python 3.14."""
    ask = Path.stat

    def stat(path, *, follow_symlinks=True):
        if path.name == "a" and follow_symlinks:
            raise PermissionError(errno.EACCES, "not now")
        return ask(path, follow_symlinks=follow_symlinks)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", stat)
        patch.setattr(Path, "exists", lambda path, **_: False)
        with pytest.raises(PermissionError, match="not now"):
            store.files.delete_workspace("w", ["a"])
    assert store.files.delete_workspace("w", ["a"]) == 1  # The images went before the attempt was asked about.


def test_a_result_is_read_once_its_analysis_has_succeeded(store):
    succeeded = {"state": "succeeded", "result_dir": "runs/a/output"}
    assert result_file(store, succeeded, "f", "labels.npy") == store.files.get("runs/a/output", "f", "labels.npy")
    for rev in ({**succeeded, "state": "queued"}, {**succeeded, "state": "failed"}, {**succeeded, "result_dir": None}):
        for ask in (require_result, lambda *args: result_file(*args, "result.json")):
            with pytest.raises(HTTPException) as refused:
                ask(store, rev)
            assert (refused.value.status_code, refused.value.detail) == (409, "analysis_not_ready")
    with pytest.raises(ValueError, match="^invalid_storage_path$"):
        require_result(store, {**succeeded, "result_dir": "../outside"})


def test_the_database_module_starts_without_the_web_and_image_code():
    """Every process loads it, the analysis child for each job too: what the window needs is loaded when it is needed."""
    loaded = subprocess.run([sys.executable, "-c", "import sys, cytellect_api.db\n"
                             "print([name for name in ('fastapi', 'starlette', 'cytellect_analysis') if name in sys.modules])"],
                            capture_output=True, text=True, timeout=60, check=True).stdout.strip()
    assert loaded == "[]"


POLYGON = [[0, 0], [2, 0], [2, 2], [0, 2]]
CHANNEL = {"channel_id": "c1", "label": "c1", "stain": "DAPI", "identity_source": "user_entered"}
REGION = {"id": "region", "analysis_kind": "region-2d", "field_ids": ["f"],
          "recipe": {"source": "stardist_nuclear", "region_set_id": "nuclei", "defining_channel_id": "c1"}}
LEGACY = {"id": "legacy", "field_ids": ["g"], "recipe": {}}


@pytest.fixture
def api(tmp_path):
    """The application with one result of each workflow in its database, and no file of either."""
    client, app, _ = authenticated(tmp_path)
    store, wids = app.state.store, {}
    for config, info in ((REGION, {"kind": "region-2d", "channels": [CHANNEL]}), (LEGACY, {"legacy": False})):
        rid, (fid,) = config["id"], config["field_ids"]
        wid = wids[rid] = client.post("/v1/workspaces", headers=HEADERS, json={"title": rid}).json()["id"]
        field = {"id": fid, "workspace_id": wid, "metadata": {}, "image_info": info, "synthetic": True}
        with store.transaction() as conn:
            conn.execute(fields.insert().values(**field))
            conn.execute(revisions.insert().values(id=rid, workspace_id=wid, state="succeeded", reviewed=True, created=1.0,
                                                   config={**config, "field_snapshot": {fid: field}}, result_dir=f"runs/{rid}/output"))
            conn.execute(jobs.insert().values(id=f"{rid}-job", workspace_id=wid, revision_id=rid, kind="statistics", created=1.0,
                                              state="succeeded", payload={}, result_dir=f"runs/{rid}/output"))
    yield client, store, wids
    client.close()


def answers(client, wids, cases):
    """Each case's status and, for a refusal, its code."""
    found = {}
    for (method, url), body in cases.items():
        response = client.request(method, f"/v1/{url}".format(**wids), headers=HEADERS, **({} if body is None else {"json": body}))
        found[method, url] = (response.status_code, response.json().get("detail") if response.status_code >= 400 else response.json())
    return found


@pytest.mark.parametrize("record,answer", [
    ({"state": "running", "result_dir": None}, (409, "analysis_not_ready")),
    ({"result_dir": "../outside"}, (422, "invalid_analysis_input"))])
def test_a_revision_without_a_result_to_read_is_refused_everywhere_with_one_code(api, record, answer):
    client, store, wids = api
    with store.transaction() as conn:
        conn.execute(update(revisions).values(**record))
    source = {"field_id": "f", "revision_id": "region"}
    cases = {
        **{("GET", f"revisions/region/{name}"): None for name in (
            "measurements", "region-measurements", "region-compartment-status", "region-masks?field_id=f",
            "region-result?field_id=f", "compartment-summary?field_id=f")},
        ("POST", "revisions/region/review"): {},
        ("POST", "revisions/region/export"): None,
        ("POST", "revisions/region/region-edits"): {"field_id": "f", "region_set_id": "nuclei", "operation": "add", "polygon": POLYGON},
        ("POST", "revisions/region/region-reconfigure"): region_request("f"),
        ("POST", "revisions/region/region-metadata"): {"fields": {"f": {"condition": "A"}}},
        ("POST", "workspaces/{region}/gfp-gate"): {"gfp_channel_id": "c1", "method": "batch_otsu", "fields": [source]},
        ("POST", "workspaces/{region}/channel-gate"): {"fields": [source], "filter": {
            "version": "1.0.0", "gate_protocol": "channel-gate/1.0.0", "channel_id": "c1", "method": "manual", "threshold": 1.0,
            "keep": "positive"}},
        ("POST", "workspaces/{region}/region-cohorts"): {"sources": [source], "metadata": {"f": {"condition": "A"}},
                                                         "expected_active_revision_id": "region"},
        ("GET", "revisions/legacy/fields/g/masks"): None,
        ("POST", "revisions/legacy/edits"): {"field_id": "g", "layer": "nuclei", "operation": "delete", "ids": [1]},
        ("POST", "revisions/legacy/resegment"): {"field_ids": ["g"]},
        ("POST", "revisions/legacy/reconfigure"): {},
        ("POST", "workspaces/{legacy}/analyses"): {"reuse_revision": "legacy"},
    }
    assert answers(client, wids, cases) == dict.fromkeys(cases, answer)


def test_a_missing_file_keeps_the_code_the_screen_explains(api):
    client, store, wids = api
    # The first job has a drawn figure in its result; neither has the export a publication package needs.
    write_json(store.root / "runs/region/output/result.json", {"figure": {"formats": ["svg"]}})
    write_json(store.root / "runs/region/output/figure-archive.json", {"bytes": 0, "sha256": ""})
    edit = {"field_id": "f", "region_set_id": "nuclei", "operation": "add", "polygon": POLYGON}
    cases = {
        ("GET", "revisions/region/region-masks?field_id=f"): (None, 409, "field_failed"),
        ("POST", "revisions/region/region-edits"): (edit, 409, "field_failed"),
        ("GET", "revisions/region/compartment-summary?field_id=f"): (None, 409, "compartment_summary_unavailable"),
        ("POST", "workspaces/{region}/region-cohorts"): ({
            "sources": [{"field_id": "f", "revision_id": "region"}], "metadata": {"f": {"condition": "A"}},
            "expected_active_revision_id": "region"}, 409, "cohort_source_invalid"),
        ("GET", "revisions/legacy/fields/g/masks"): (None, 409, "field_failed"),
        ("GET", "jobs/legacy-job/result"): (None, 200, {"files": ["analysis.zip"]}),
        ("GET", "jobs/region-job/files/figure.svg"): (None, 404, "artifact_not_found"),
        ("GET", "jobs/region-job/files/figure.zip"): (None, 404, "artifact_not_found"),
        ("GET", "jobs/region-job/files/publication.zip"): (None, 404, "artifact_not_found"),
        ("POST", "jobs/region-job/publication-package"): ({"analysis_job_id": "region-job", "request_id": "1"},
                                                          409, "publication_source_unavailable"),
    }
    assert answers(client, wids, {case: body for case, (body, *_) in cases.items()}) == {
        case: (status, answer) for case, (_, status, answer) in cases.items()}


def older_image(client, wid):
    return client.post(f"/v1/workspaces/{wid}/fields", headers=HEADERS, data={"metadata": json.dumps(metadata())}, files={
        role: (f"{role}.tif", tif_bytes(np.full((16, 16), value, np.uint16)), "image/tiff") for role, value in (("dapi", 10), ("gfp", 20))})


# Every way to register: how it is sent, the table of its rows, and the files of each row.
REGISTRATIONS = {
    "stains": (make_field, fields, ["ch0.tif", "channel-actin.npy", "labels.npy", "labels.tif"]),
    "ome": (lambda client, wid: upload_ome(client, wid, OME), fields, ["channel-c1.npy", "channel-c2.npy", "ome.tif"]),
    "older": (older_image, fields, ["dapi.npy", "dapi.tif", "gfp.npy", "gfp.tif"]),
    "samples": (lambda client, wid: client.post(f"/v1/workspaces/{wid}/synthetic", headers=HEADERS), fields,
                ["dapi.npy", "dapi.tif", "gfp.npy", "gfp.tif", "ncl.npy", "ncl.tif", "synthetic-truth.npz"]),
    "table": (lambda client, wid: client.post(f"/v1/workspaces/{wid}/tables", headers=HEADERS, files={
        "file": ("table.csv", content(), "text/csv")}), tables, ["input.csv", "table.json"]),
}
OME = ome_bytes()


@pytest.mark.parametrize("kind", REGISTRATIONS)
def test_a_registration_publishes_whole_files_before_its_row_and_keeps_them_after(tmp_path, monkeypatch, kind):
    """The Web service puts them elsewhere in publish(). That neither happens inside a transaction is watched in every test
    (conftest.py)."""
    client, app, _ = authenticated(tmp_path)
    store, (send, table, names) = app.state.store, REGISTRATIONS[kind]
    wid, steps = client.post("/v1/workspaces", json={"title": "drafts"}, headers=HEADERS).json()["id"], []

    def noted(name):
        step = getattr(Draft, name)

        def call(draft):
            files = {path.name: path.read_bytes() for path in draft.folder.iterdir()}
            steps.append((name, draft.folder.name, files, store.one(table, id=draft.folder.name) is not None))
            return step(draft)
        monkeypatch.setattr(Draft, name, call)

    noted("publish")
    noted("keep")
    assert send(client, wid).status_code == 201
    rows = [row["id"] for row in store.rows(table, workspace_id=wid)]
    assert rows and [(name, item, there) for name, item, _, there in steps] == [
        *(("publish", item, False) for item in rows), *(("keep", item, True) for item in rows)]
    folders = store.root / "workspaces" / wid / table.name.removeprefix("numerical_")
    for _, item, files, _ in steps:
        assert sorted(files) == names and files == {path.name: path.read_bytes() for path in (folders / item).iterdir()}
    if kind == "ome":  # Sent again with its key, it is the image that is there: nothing is published or kept.
        steps.clear()
        assert [send(client, wid).json()["id"]] == rows and steps == [] and [path.name for path in folders.iterdir()] == rows


@pytest.mark.parametrize("kind", REGISTRATIONS)
def test_what_is_sent_into_a_workspace_that_is_deleted_meanwhile_is_told_so(tmp_path, monkeypatch, kind):
    """In another tab, and its folder is gone by the time the row is to be added."""
    client, app, _ = authenticated(tmp_path)
    store, (send, table, _) = app.state.store, REGISTRATIONS[kind]
    wid = client.post("/v1/workspaces", json={"title": "drafts"}, headers=HEADERS).json()["id"]

    def deleted_first(_draft):
        with store.transaction() as conn:
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(deleted=True))
        cleanup(store)
        assert not (store.root / "workspaces" / wid).exists()

    monkeypatch.setattr(Draft, "publish", deleted_first)
    answer = send(client, wid)
    assert (answer.status_code, answer.json()["detail"]) == (404, "workspace_not_found")
    assert store.rows(table) == [] and not (store.root / "workspaces" / wid).exists()
