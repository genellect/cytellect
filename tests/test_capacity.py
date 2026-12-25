"""What ends an addition or a job when the disk is full (requirement I07): `disk_full`, and what was saved before stays.
The full disk is simulated: the system's answer about its free space, or its refusal of a write. Images are 合成の 12×12 画像."""
import errno
import io
import json
import os
import shutil
from types import SimpleNamespace

import numpy as np
import pytest
from cytellect_api.capacity import DATABASE_BYTES, RESERVE_BYTES, disk_is_full, ended_by_full_disk
from cytellect_api.db import fields, jobs, revisions, tables, workspaces
from cytellect_api.files import LocalFiles
from cytellect_worker import child
from cytellect_worker.main import process_one
from cytellect_worker.regions import run_region_analysis
from cytellect_worker.supervision import execute
from sqlalchemy import update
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


def test_what_counts_as_a_full_disk(tmp_path, disk):
    _, store, _, _ = started(tmp_path)
    assert not disk_is_full(store)
    for number in (errno.ENOSPC, errno.EDQUOT):
        assert ended_by_full_disk(store, OSError(number, "full"))
    # NumPy reports a write cut short without a number: only the disk can say why.
    short = OSError("144 requested and 0 written")
    assert not ended_by_full_disk(store, short)
    assert not ended_by_full_disk(store, OSError(errno.EACCES, "refused")) and not ended_by_full_disk(store, ValueError("disk"))
    disk.free = DATABASE_BYTES - 1
    assert ended_by_full_disk(store, short) and disk_is_full(store)
    # A place without an end of its own, such as a cloud store, is never full.
    disk.free = None
    assert not disk_is_full(store) and not ended_by_full_disk(store, short)


def test_the_free_space_is_that_of_the_disk_with_the_data_folder(tmp_path, monkeypatch):
    _, store, _, _ = started(tmp_path)
    asked = []
    monkeypatch.setattr(shutil, "disk_usage", lambda path: asked.append(path) or SimpleNamespace(free=7))
    assert store.files.free() == 7 and asked == [store.root]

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
