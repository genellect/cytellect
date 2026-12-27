"""What ends an addition or a job when the disk is full (requirement I07): `disk_full`, and what was saved before stays.
The full disk is simulated: the system's answer about its free space, or its refusal of a write, and the database's
(`database_error`: SQLITE_FULL is what it says on a real disk without a byte left). Images are 合成の 12×12 画像."""
import errno
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest
from cytellect_api.capacity import DATABASE_BYTES, RESERVE_BYTES, disk_is_full, ended_by_full_disk
from cytellect_api.config import Settings
from cytellect_api.db import Store, fields, jobs, revisions, tables, workspaces
from cytellect_api.files import LocalFiles
from cytellect_worker import child, main
from cytellect_worker.main import process_one
from cytellect_worker.regions import run_region_analysis
from cytellect_worker.supervision import AnalysisSession, execute
from sqlalchemy import update
from sqlalchemy.exc import OperationalError
from test_api_worker import HEADERS, authenticated
from test_csv import content
from test_region_api import make_field, region_request, tiff_bytes
from test_region_cohorts import finish_analysis
from test_region_ome import image_bytes
from test_region_ome import upload as upload_ome
from test_supervision import queued, sleeping_process

# Made once: the header of an OME-TIFF names it by a new identity each time.
OME = image_bytes()[0]
LAST, NEXT = "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"


@pytest.fixture
def disk(monkeypatch):
    """The free space every Store of this test is told."""
    space = SimpleNamespace(free=100 * 1024**3)
    monkeypatch.setattr(LocalFiles, "free", lambda self: space.free)
    return space


def database_error(code=sqlite3.SQLITE_FULL):
    error = sqlite3.OperationalError("refused")
    error.sqlite_errorcode = code
    return OperationalError("UPDATE jobs", {}, error)


def started(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "disk"}).json()["id"]
    return client, app.state.store, settings, wid


def kept(store, wid):
    """The registered fields and tables, their folders, and the bytes counted for them."""
    names = {folder.name for kind in ("fields", "tables") if (place := store.safe_path("workspaces", wid, kind)).is_dir()
             for folder in place.iterdir()}
    rows = {row["id"] for table in (fields, tables) for row in store.rows(table, workspace_id=wid)}
    assert names == rows, "a folder without its row, or a row without its folder"
    return rows, store.one(workspaces, id=wid)["bytes"]


def sample(client, wid):
    return client.post(f"/v1/workspaces/{wid}/synthetic", headers=HEADERS)


def table(client, wid):
    return client.post(f"/v1/workspaces/{wid}/tables", headers=HEADERS, files={"file": ("units.csv", content(), "text/csv")})


def three_channels(client, wid):
    plane = tiff_bytes(np.arange(144, dtype=np.uint16).reshape(12, 12))
    metadata = {"condition": "control", "experimental_unit": "1", "sample": "1", "acquisition_date": "2026-01-01"}
    return client.post(f"/v1/workspaces/{wid}/fields", headers=HEADERS, data={"metadata": json.dumps(metadata)},
                       files={role: ("a.tif", io.BytesIO(plane), "image/tiff") for role in ("dapi", "ncl", "gfp")})


ADDITIONS = {"field": lambda client, wid: make_field(client, wid, client_upload_id=NEXT),
             "ome": lambda client, wid: upload_ome(client, wid, OME, NEXT),
             "sample": sample, "table": table, "three channels": three_channels}


@pytest.mark.parametrize("kind", ADDITIONS)
def test_a_full_disk_takes_no_more_and_keeps_what_was_registered(tmp_path, disk, kind):
    client, store, _, wid = started(tmp_path)
    if kind in ("field", "ome"):
        assert make_field(client, wid, client_upload_id=LAST).status_code == 201
    before = kept(store, wid)
    disk.free = RESERVE_BYTES - 1
    refused = ADDITIONS[kind](client, wid)
    assert (refused.status_code, refused.json()) == (413, {"detail": "disk_full"})
    assert kept(store, wid) == before
    # Room again: the same images are added, under the key the refused upload had.
    disk.free = RESERVE_BYTES
    assert ADDITIONS[kind](client, wid).status_code == 201
    assert len(kept(store, wid)[0]) > len(before[0])


def test_an_image_whose_answer_was_lost_is_answered_again_on_a_full_disk(tmp_path, disk):
    client, store, _, wid = started(tmp_path)
    first = make_field(client, wid, client_upload_id=LAST)
    ome = upload_ome(client, wid, OME, NEXT)
    before = kept(store, wid)
    disk.free = 0
    assert make_field(client, wid, client_upload_id=LAST).json() == first.json()
    assert upload_ome(client, wid, OME, NEXT).json() == ome.json()
    assert kept(store, wid) == before


@pytest.mark.parametrize("kind", ["field", "ome", "three channels"])
def test_a_disk_that_fills_while_an_image_is_written_leaves_nothing_of_it(tmp_path, monkeypatch, kind):
    client, store, _, wid = started(tmp_path)

    def refused(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    with monkeypatch.context() as full:
        full.setattr(np, "save", refused)
        response = ADDITIONS[kind](client, wid)
    assert (response.status_code, response.json()) == (413, {"detail": "disk_full"})
    assert kept(store, wid) == (set(), 0)
    assert ADDITIONS[kind](client, wid).status_code == 201


def test_what_counts_as_a_full_disk(tmp_path, disk, monkeypatch):
    _, store, _, _ = started(tmp_path)
    assert not disk_is_full(store)
    for number in (errno.ENOSPC, errno.EDQUOT):
        assert ended_by_full_disk(store, OSError(number, "full"))
    # NumPy reports a write cut short without a number: only the disk can say why.
    short = OSError("144 requested and 0 written")
    assert not ended_by_full_disk(store, short)
    assert not ended_by_full_disk(store, OSError(errno.EACCES, "refused")) and not ended_by_full_disk(store, ValueError("disk"))
    # The database says so, or that its own files cannot be written or made: then the disk is asked, too. Never when it is busy.
    assert ended_by_full_disk(store, database_error())
    unwritten = [database_error(code) for code in (sqlite3.SQLITE_IOERR_WRITE, sqlite3.SQLITE_IOERR_SHMSIZE, sqlite3.SQLITE_CANTOPEN)]
    assert not any(ended_by_full_disk(store, error) for error in unwritten)
    disk.free = DATABASE_BYTES - 1
    assert ended_by_full_disk(store, short) and disk_is_full(store)
    assert all(ended_by_full_disk(store, error) for error in unwritten)
    assert not ended_by_full_disk(store, database_error(sqlite3.SQLITE_BUSY))
    # On a machine of the Web service nobody can make room by deleting images.
    monkeypatch.setattr(store.files, "on_disk", False)
    assert not ended_by_full_disk(store, OSError(errno.ENOSPC, "full"))
    # A place without an end of its own, such as a cloud store, is never full.
    disk.free = None
    assert not disk_is_full(store) and not ended_by_full_disk(store, short)


def test_the_free_space_is_that_of_the_disk_with_the_data_folder(tmp_path, monkeypatch):
    _, store, _, _ = started(tmp_path)
    asked = []
    monkeypatch.setattr(shutil, "disk_usage", lambda path: asked.append(path) or SimpleNamespace(total=9, free=7))
    assert store.files.free() == 7 and asked == [store.root]
    monkeypatch.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(total=9, free=0))
    assert store.files.free() == 0 and disk_is_full(store)
    # A shared folder that does not know its size is not a full one.
    monkeypatch.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(total=0, free=0))
    assert store.files.free() is None and not disk_is_full(store)

    def unanswered(path):
        raise OSError("unavailable")

    monkeypatch.setattr(shutil, "disk_usage", unanswered)
    assert store.files.free() is None


def test_a_job_does_not_start_on_a_full_disk(tmp_path, disk, monkeypatch):
    store, settings, job = queued(tmp_path)
    launched = sleeping_process(monkeypatch)
    disk.free = DATABASE_BYTES - 1
    assert execute(store, settings, job)
    saved = store.one(jobs, id=job["id"])
    assert (saved["state"], saved["error"], saved["result_dir"]) == ("failed", "disk_full", None)
    assert store.one(revisions, id=job["revision_id"])["state"] == "failed"
    assert not launched and not store.safe_path("runs", job["lease"]).exists()


def test_a_job_that_fills_the_disk_stops_and_gives_back_what_it_wrote(tmp_path, disk, monkeypatch):
    store, settings, job = queued(tmp_path)
    launched = sleeping_process(monkeypatch)
    beat = store.heartbeat

    def written_meanwhile(value):
        output = store.safe_path("runs", job["lease"], "output")
        output.mkdir(exist_ok=True)
        (output / "labels.npy").write_bytes(b"partial")
        disk.free = DATABASE_BYTES - 1
        return beat(value)

    monkeypatch.setattr(store, "heartbeat", written_meanwhile)
    assert execute(store, settings, job)
    assert launched[0].poll() is not None
    saved = store.one(jobs, id=job["id"])
    assert (saved["state"], saved["error"], saved["result_dir"]) == ("failed", "disk_full", None)
    assert not store.safe_path("runs", job["lease"], "output").exists()


def test_a_job_ends_where_the_database_cannot_write_either(tmp_path, monkeypatch):
    """Not a byte is left until what the job wrote is gone: only then can its end be recorded."""
    store, settings, job = queued(tmp_path)
    launched, output, write = sleeping_process(monkeypatch), store.safe_path("runs", job["lease"], "output"), store.transaction
    asked = []

    def free(self):
        asked.append(len(launched))
        if asked.count(1) == 1:  # The first look at the disk while the job runs.
            output.mkdir()
            (output / "labels.npy").write_bytes(b"partial")
        return 0 if output.exists() else 100 * 1024**3

    @contextmanager
    def transaction():
        if output.exists():
            raise database_error()
        with write() as conn:
            yield conn

    monkeypatch.setattr(LocalFiles, "free", free)
    monkeypatch.setattr(store, "transaction", transaction)
    assert execute(store, settings, job)
    assert 1 in asked and launched[0].poll() is not None and not output.exists()
    saved = store.one(jobs, id=job["id"])
    assert (saved["state"], saved["error"], saved["lease_until"]) == ("failed", "disk_full", 0)


def test_a_process_that_could_not_say_why_it_ended_ended_by_the_full_disk(tmp_path, disk, monkeypatch):
    """Its status file could not be written: the disk filled after the last look at it."""
    store, settings, job = queued(tmp_path)
    popen = subprocess.Popen

    def launch(*args, **kwargs):
        process = popen([sys.executable, "-c", "raise SystemExit(1)"], **kwargs)
        process.wait()
        disk.free = 0
        return process

    monkeypatch.setattr(subprocess, "Popen", launch)
    assert execute(store, settings, job)
    assert store.one(jobs, id=job["id"])["error"] == "disk_full"


def test_a_slot_of_the_worker_does_not_end_on_a_full_disk(tmp_path, monkeypatch):
    """The PC edition closes when its worker has ended for the third time."""
    settings = Settings(data_dir=tmp_path, worker_concurrency=1)
    monkeypatch.setattr(AnalysisSession, "start", lambda self: None)
    stopped, steps = threading.Event(), []

    def step(*_):
        steps.append(len(steps))
        if len(steps) < 3:
            raise database_error()
        stopped.set()
        return True

    monkeypatch.setattr(main, "slot_step", step)
    threads, failures = main.start_slots(Store(tmp_path), settings, stopped, 0.01)
    threads[0].join(timeout=30)
    assert steps == [0, 1, 2] and not failures
    # Any other error still ends it.
    with pytest.raises(OperationalError):
        main.unless_disk_full(Store(tmp_path), lambda: (_ for _ in ()).throw(database_error(sqlite3.SQLITE_CORRUPT)))


@pytest.mark.sqlite_only  # The loop of the worker process refuses another database.
def test_the_clean_up_of_the_worker_does_not_end_it_on_a_full_disk(tmp_path, monkeypatch):
    settings, shared, cleanups = Settings(data_dir=tmp_path), [], []

    def cleanup(_store):
        cleanups.append(len(cleanups))
        if len(cleanups) == 1:
            raise database_error()
        shared[0].set()

    monkeypatch.setattr(main, "start_slots", lambda store, settings, stopped, poll: shared.append(stopped) or ([], []))
    monkeypatch.setattr(main, "cleanup", cleanup)
    monkeypatch.setattr(main.Settings, "from_env", classmethod(lambda cls: settings))
    monkeypatch.setattr(sys, "argv", ["cytellect-worker"])
    main.main()
    assert cleanups == [0, 1]


def test_the_api_says_that_the_disk_is_full(tmp_path, monkeypatch):
    """What cannot be saved, and an image that the disk does not take while it is received."""
    client, store, _, wid = started(tmp_path)

    def refused(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    with monkeypatch.context() as full:
        full.setattr("starlette.formparsers.SpooledTemporaryFile", refused)
        answers = [make_field(client, wid), client.post("/v1/intake/inspect", headers=HEADERS, data={"kind": "image"},
                                                        files={"file": ("a.tif", tiff_bytes(np.zeros((12, 12), np.uint8)), "image/tiff")})]
    with monkeypatch.context() as full:
        full.setattr(type(store), "transaction", lambda self: (_ for _ in ()).throw(database_error()))
        answers.append(client.post("/v1/workspaces", headers=HEADERS, json={"title": "x"}))
    assert [(answer.status_code, answer.json()) for answer in answers] == [(413, {"detail": "disk_full"})] * 3
    with monkeypatch.context() as broken:
        broken.setattr(type(store), "transaction", lambda self: (_ for _ in ()).throw(database_error(sqlite3.SQLITE_CORRUPT)))
        assert client.post("/v1/workspaces", headers=HEADERS, json={"title": "x"}).json() == {"detail": "internal_error"}
    assert make_field(client, wid).status_code == 201
    # A body that is not an upload is refused as before.
    unread = client.post(f"/v1/workspaces/{wid}/region-fields", headers={**HEADERS, "content-type": "multipart/form-data; boundary=x"}, content=b"--y")
    assert unread.status_code in (400, 422) and unread.json() != {"detail": "disk_full"}


def test_an_analysis_on_a_full_disk_fails_whole_and_runs_again_when_there_is_room(tmp_path, monkeypatch):
    """The images are not at fault: no field is recorded as one that could not be analysed."""
    client, store, settings, wid = started(tmp_path)
    fid = make_field(client, wid).json()["id"]
    queued_analysis = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=region_request(fid)).json()
    job = store.claim()

    def refused(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    descriptor = store.safe_path("runs", job["lease"], "request.json")
    descriptor.parent.mkdir(parents=True)
    with monkeypatch.context() as full:
        full.setattr(np, "save", refused)
        with pytest.raises(OSError, match="No space left"):
            run_region_analysis(store, settings, job, tmp_path / "direct")
        child._run_job(store, settings, job, descriptor)
    assert (descriptor.parent / "status.json").read_text(encoding="utf-8").count("disk_full") == 1
    assert store.finish(job, None, "disk_full")
    with store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(lease_until=0))  # Its process has ended.
    again = client.post(f"/v1/jobs/{queued_analysis['job_id']}/retry", headers=HEADERS)
    assert again.status_code == 202, again.text
    assert process_one(store, settings)
    assert store.one(revisions, id=queued_analysis["revision_id"])["state"] == "succeeded"


def test_unchanged_outlines_are_copied_where_a_file_cannot_have_two_names(tmp_path, monkeypatch):
    """A disk without hard links (exFAT): the outlines a measurement takes over are written again."""
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "links"}).json()["id"]
    fid = make_field(client, wid).json()["id"]
    first = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=region_request(fid)).json()["revision_id"]
    original = finish_analysis(app, settings)
    saved = store.safe_path(store.one(revisions, id=first)["result_dir"], fid, "labels.npy")
    body = {"recipe": store.one(revisions, id=first)["config"]["recipe"], "backgrounds": {},
            "measurement": {"version": "1.1.0", "mode": "raw_intensity"}}

    def remeasured():
        latest = client.get(f"/v1/workspaces/{wid}").json()["active_revision"]
        child_revision = client.post(f"/v1/revisions/{latest}/region-reconfigure", headers=HEADERS, json=body)
        assert child_revision.status_code == 202, child_revision.text
        report = finish_analysis(app, settings)
        assert report["field_masks"][fid]["file"] == original["field_masks"][fid]["file"]
        return store.safe_path(store.one(revisions, id=child_revision.json()["revision_id"])["result_dir"], fid, "labels.npy")

    shared = remeasured()
    assert shared.samefile(saved)

    def refused(*args, **kwargs):
        raise OSError(errno.ENOTSUP, "no links here")

    monkeypatch.setattr(os, "link", refused)
    copied = remeasured()
    assert not copied.samefile(saved) and copied.read_bytes() == saved.read_bytes()
