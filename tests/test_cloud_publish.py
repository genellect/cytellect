"""A result of the Web service is seen as a whole or not at all, whatever stops at whatever moment, and it is the one that a PC would
have, although every job finds nothing but what the storage keeps of the jobs before it (cytellect_api/cloud/files.py, outputs.py).

The fields hold synthetic (合成) numbers, the smallest that give each kind of file. The storage is one on this computer (fake_s3.py).
"""

import io
import itertools
import json
import re
import time
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest
import statements
from cytellect_analysis.region_exports import replay_region_bundle
from cytellect_api import app, common_statistics, db, region_cohorts, region_enqueue, region_ome, regions
from cytellect_api.cloud import files as window
from cytellect_api.cloud.objects import Objects, workspace_prefix
from cytellect_api.cloud.outputs import KINDS, kept_files
from cytellect_api.db import (
    Store,
    attempts,
    fields,
    jobs,
    revisions,
    tables,
    workspaces,
)
from cytellect_api.files import ReaderChanged, StorageError, StoredFileDamaged
from fake_s3 import FakeS3
from fastapi.testclient import TestClient
from sqlalchemy import delete, update
from test_api_worker import HEADERS
from test_common_statistics_api import common_request
from test_csv import content
from test_numeric_export import descriptive_specification, specification
from test_region_api import tiff_bytes
from test_region_ome import ome_bytes
from test_saved_files import Workspace
from web_service import ORIGIN, Service, fetched

SQUARE = [[8, 8], [10, 8], [10, 10], [8, 10]]
OME = ome_bytes()  # Each has a number of its own.
PAGES = {"version": "2.0.0", "layout": "field-pages"}
SELECTION = {"source": "region", "region_set_id": "objects", "channel_id": "marker", "metric": "mean_corrected"}
IMAGES = {"kind": "superplot", "language": "en", "presentation": {"version": "1.0.0", "composition": "images-quantification"}}


def registered(space, index, condition, value):
    """A field with one outlined square in it."""
    outlines = np.zeros((12, 12), np.uint32)
    outlines[4:6, 4:6] = 1
    specification = {"channels": [{"channel_id": "marker", "label": "Marker", "identity_confirmed": True}], "metadata": {
        "condition": condition, "sample": f"sample-{index}", "experimental_unit": f"culture-{index}", "acquisition_date": "batch-1"}}
    return space.post(f"workspaces/{space.id}/region-fields", 201, data={"specification": json.dumps(specification)}, files={
        "ch0": ("image.tif", tiff_bytes((10 + value * outlines).astype(np.uint16)), "image/tiff"),
        "labels": ("outlines.tif", tiff_bytes(outlines), "image/tiff")})["id"]


def analysis_of(fids):
    background = {"marker": {"confirmed": True, "polygon": [[0, 0], [2, 0], [2, 2], [0, 2]]}}
    return {"field_ids": fids, "recipe": {"region_set_id": "objects", "label": "Objects", "source": "imported"},
            "backgrounds": dict.fromkeys(fids, background)}


# The same result as on a PC

def results(space, job):
    """The files that a job has left, those in a ZIP one by one."""
    def opened(data):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return {name: opened(archive.read(name)) if name.endswith(".zip") else archive.read(name) for name in archive.namelist()
                    if name != "manifest.json"}  # This and the *-archive.json hold the hashes of ZIPs, which have a time in them.

    kept = (space.store.one(attempts, job_id=job["id"])["outputs"] if isinstance(space, Service)
            else kept_files(job["kind"], None, space.store.root / job["result_dir"]))
    files = {name: space.store.files.get(job["result_dir"], name).read_bytes() for name in kept}
    return {name: opened(data) if name.endswith(".zip") else data if not name.endswith("-archive.json") else None for name, data in files.items()}


def every_job(space, now):
    """Images and a table, and one job of each kind, as a researcher asks for them: what each has left, and the three that have a ZIP.
    The numbers and the times that are saved with them are chosen, so that a PC and the Web service have the same."""
    numbers, left = itertools.count(1), {}
    with pytest.MonkeyPatch.context() as patch:
        for module in (app, db, region_cohorts, region_enqueue, region_ome, regions):
            patch.setattr(module, "uid", lambda: f"{next(numbers):08}-0000-4000-8000-000000000000")
        for module in (app, common_statistics, db, region_cohorts, region_enqueue):
            patch.setattr(module, "time", SimpleNamespace(**{**vars(time), "time": lambda: now}))

        def run(called, url, **request):
            queued, job = space.run(url, **request)
            left[called] = results(space, job)
            return queued.get("revision_id"), job["id"]

        fids = [registered(space, index, condition, value) for index, (condition, value) in enumerate((("A", 2), ("A", 4), ("B", 5), ("B", 7)))]
        table = space.post(f"workspaces/{space.id}/tables", 201, files={"file": ("table.csv", content(), "text/csv")})["table_id"]
        first, _ = run("analysis", f"workspaces/{space.id}/region-analyses", json=analysis_of(fids))
        space.post(f"revisions/{first}/review", 200, json={})
        corrected, _ = run("correction", f"revisions/{first}/region-edits", json={
            "field_id": fids[0], "region_set_id": "objects", "operation": "add", "polygon": SQUARE, "expected_mask_revision_id": first})
        together, _ = run("fields of a comparison", f"workspaces/{space.id}/region-cohorts", json={
            "sources": [{"field_id": fid, "revision_id": corrected if fid == fids[0] else first} for fid in fids],
            "metadata": {row["id"]: {**row["metadata"], "pair": None} for row in space.store.rows(fields) if row["id"] in fids},
            "expected_active_revision_id": corrected})
        space.post(f"revisions/{together}/review", 200, json={})
        _, comparison = run("comparison", f"revisions/{together}/common-statistics?figure=screen", json={**common_request(), "plot": IMAGES})
        run("association", f"revisions/{together}/common-statistics", json=common_request(association=True))
        run("description on pages", f"revisions/{together}/descriptive", json={"mode": "descriptive", "figure_policy": PAGES, "selection": SELECTION})
        _, figure = run("figure", f"jobs/{comparison}/figure-render", json={"request_id": "1", "plot": {"y_label": "Marker"}})
        _, export = run("export", f"revisions/{together}/export?include_raw=true")
        _, package = run("package", f"jobs/{figure}/publication-package", json={"request_id": "2", "analysis_job_id": export})
        run("table", f"tables/{table}/statistics", json=specification().model_dump())
        run("description of a table", f"tables/{table}/descriptive", json=descriptive_specification().model_dump(mode="json"))
        ome = space.post(f"workspaces/{space.id}/region-fields/ome", 201, files={"ome": ("image.ome.tif", OME, "image/tiff")})["id"]
        pictures = {colour: space.client.get(f"/v1/region-fields/{ome}/preview", params={"channel_id": colour}) for colour in ("c1", "c2")}
        assert all(picture.status_code == 200 for picture in pictures.values())
        left["pictures"] = {colour: picture.content for colour, picture in pictures.items()}
        # Where the files lie is in no answer.
        answers = {route: space.client.get(f"/v1/{route}") for route in (
            f"workspaces/{space.id}/fields", f"workspaces/{space.id}/tables", f"workspaces/{space.id}/jobs", f"revisions/{together}", f"jobs/{comparison}")}
        assert all(answer.status_code == 200 for answer in answers.values())
        left["answers"] = {route: answer.content for route, answer in answers.items()}
    return left, {"figure.zip": figure, "analysis.zip": export, "publication.zip": package}


@pytest.fixture(scope="module")
def both(tmp_path_factory):
    """The same work on a PC and in the Web service."""
    pytest.importorskip("boto3")
    pc = Workspace(tmp_path_factory.mktemp("pc"))
    with FakeS3() as storage:
        web, now = Service(pc, tmp_path_factory.mktemp("web"), storage), time.time()
        (there, _), (here, zips) = every_job(pc, now), every_job(web, now)
        yield SimpleNamespace(pc=pc, web=web, there=there, here=here, zips=zips)


def test_every_kind_of_job_gives_the_result_of_a_pc_from_what_the_storage_keeps(both):
    assert both.here.keys() == both.there.keys() and {row["kind"] for row in both.web.store.rows(jobs)} == {*KINDS}
    for called, files in both.there.items():
        assert both.here[called].keys() == files.keys(), called
        for name in files:
            assert both.here[called][name] == files[name], (called, name)
    # The images in a figure were made again from the originals.
    assert "<image" in both.here["comparison"]["figure.svg"].decode()
    for table in (fields, tables):
        for here, there in zip(both.web.store.rows(table), both.pc.store.rows(table), strict=True):
            assert {**here, "storage": None, "created": None} == {**there, "created": None} | {"storage": None} and here["storage"]


def test_every_object_is_named_by_a_row_and_by_numbers_alone(both):
    """What a registration has written is not left in the container, but in its cache."""
    store, objects = both.web.store, both.web.storage.objects
    entries = [entry for row in store.rows(attempts) for entry in row["outputs"].values()] + [
        entry for table in (fields, tables) for row in store.rows(table) for entry in row["storage"].values()]
    assert {entry["key"]: entry["stored_bytes"] for entry in entries} == {key: len(kept.data) for key, kept in objects.items()}
    assert not re.search("marker|culture|sample|objects|figure|measure|analysis", " ".join([*objects, *(str(kept.headers) for key, kept in objects.items() if key.endswith(".cyz"))]))
    assert {path.name for path in store.root.iterdir() if not path.name.startswith("cytellect.sqlite")} <= {"cache", "tmp", "retention-mode"}


def test_a_zip_comes_whole_from_the_storage(both, tmp_path):
    for name, job in both.zips.items():
        status, headers, data = both.web.zipped(job, name)
        assert (status, headers["Content-Type"], headers["Content-Disposition"]) == (200, "application/zip", f'attachment; filename="Cytellect-{name}"')
        zipfile.ZipFile(io.BytesIO(data)).extractall(tmp_path / name)
        assert both.web.client.get(f"/v1/jobs/{job}/files/{name}").status_code == 404
    found = replay_region_bundle(tmp_path / "analysis.zip", tmp_path / "analysis.zip/raw", tmp_path / "replayed")
    assert found["matched_saved_measurements"] and found["matched_saved_comparisons"] and found["matched_saved_descriptions"]


def test_an_export_ends_after_14_days_and_a_figure_does_not(both):
    """A PC keeps both. (What is deleted, and when: test_cloud_outputs.py.)"""
    figure, export, package = both.zips.values()

    def answers(space):
        def answer(route, method="GET", **request):
            response = space.client.request(method, f"/v1/jobs/{route}", headers=HEADERS if space is both.pc else None, **request)
            return response.status_code if response.is_success else (response.status_code, response.json()["detail"])

        link = "/link" if space is both.web else ""
        return [answer(f"{export}/result"), answer(f"{export}/files/analysis.zip{link}"), answer(f"{package}/files/publication.zip{link}"), answer(f"{export}/files/methods.md"),
                answer(f"{figure}/publication-package", "POST", json={"request_id": str(space.asked), "analysis_job_id": export}),
                answer(f"{figure}/files/figure.zip{link}"), answer(f"{figure}/files/figure.svg")]

    ended = (410, "export_expired")
    for days, expected in ((13.9, [200, 200, 200, 200, 202, 200, 200]), (14, [ended, ended, ended, ended, (409, "publication_source_unavailable"), 200, 200])):
        for space in (both.web, both.pc):
            space.asked = days
            with space.store.transaction() as conn:
                conn.execute(update(attempts).values(created=time.time() - days * 86400))
            assert answers(space) == (expected if space is both.web else [200, 200, 200, 200, 202, 200, 200]), days


@pytest.mark.parametrize("fault,status,code", [
    (StorageError("SlowDown"), 503, "busy_try_again"), (StoredFileDamaged(), 500, "stored_file_damaged"), (ReaderChanged(), 500, "image_reader_changed")])
def test_a_fault_of_the_storage_says_nothing_about_the_result(both, monkeypatch, fault, status, code):
    """Each of these has an answer of its own for a result that is not there or not right. (Every other place: test_file_access.py.)"""
    web, rows = both.web, both.web.store.rows
    [together] = [row for row in rows(revisions) if row["config"].get("cohort_sources")]
    pages = next(row for row in rows(jobs) if row["result_dir"] and "descriptive-output.json" in web.store.one(attempts, job_id=row["id"])["outputs"])
    routes = [f"jobs/{pages['id']}/files/figure-001.svg", f"jobs/{both.zips['figure.zip']}/discussion-history", f"revisions/{together['id']}/region-measurements"]

    def silent(_objects, _key):
        raise fault

    web.forget()
    with monkeypatch.context() as patch:
        patch.setattr(Objects, "stream", silent)
        for route in routes:
            answer = web.client.get(f"/v1/{route}")
            assert (answer.status_code, answer.json()) == (status, {"detail": code}), route
    for route in routes:
        assert web.client.get(f"/v1/{route}").status_code == 200, route


FAULTS = [(StorageError("SlowDown"), "storage_unavailable"), (StoredFileDamaged(), "stored_file_damaged"), (ReaderChanged(), "image_reader_changed")]


@pytest.mark.parametrize("fault,code", FAULTS, ids=[code for _, code in FAULTS])
@pytest.mark.parametrize("asked", ["an analysis", "an analysis without this field", "a figure", "an export"])
def test_a_fault_of_the_storage_during_a_job_ends_it(both, monkeypatch, asked, fault, code):
    """Not one image is called failed, and no figure is kept without its images. After `storage_unavailable` the job waits again
    (test_cloud_job_queue.py), and gives the whole result."""
    web = both.web
    while web.store.rows(jobs, state="queued"):  # What the tests before have asked for and not run.
        web.work()
    [together] = [row for row in web.store.rows(revisions) if row["config"].get("cohort_sources")]
    fids = together["config"]["field_ids"]
    originals = {entry["key"] for fid in fids[1:] for entry in web.store.one(fields, id=fid)["storage"].values()}
    analysis = analysis_of(fids)
    if asked == "an analysis without this field":
        analysis["exclusions"] = [{"field_id": fids[1], "region_id": None, "reason": "blurred"}]
    url, request = {"a figure": (f"revisions/{together['id']}/common-statistics?figure=screen", {"json": {**common_request(), "plot": IMAGES}}),
                    "an export": (f"revisions/{together['id']}/export?include_raw=true", {})}.get(
                        asked, (f"workspaces/{web.id}/region-analyses", {"json": analysis}))
    stream = Objects.stream

    def silent(objects, key):
        if key in originals:
            raise fault
        return stream(objects, key)

    with monkeypatch.context() as patch:
        patch.setattr(Objects, "stream", silent)
        queued = web.post(url, **request)
        web.work()
    job = web.store.one(jobs, id=queued["job_id"])
    assert (job["state"], job["error"], job["result_dir"]) == ("failed", code, None)
    if job["kind"] == "analysis":
        revision = web.store.one(revisions, id=queued["revision_id"])
        assert (revision["state"], revision["result_dir"], revision["outcome"]) == ("failed", None, None)
    # The same once more, when the storage answers.
    _, job = web.run(url, **request)
    if job["kind"] == "statistics":
        assert "<image" in web.client.get(f"/v1/jobs/{job['id']}/files/figure.svg").text


REGISTRATIONS = {
    "region-fields": {"data": {"specification": json.dumps({"channels": [{"channel_id": "marker", "label": "Marker", "identity_confirmed": True}], "metadata": {}})},
                      "files": {"ch0": ("image.tif", tiff_bytes(np.full((12, 12), 9, np.uint16)), "image/tiff")}},
    "region-fields/ome": {"files": {"ome": ("image.ome.tif", OME, "image/tiff")}},
    "tables": {"files": {"file": ("table.csv", content(), "text/csv")}},
}


@pytest.mark.parametrize("route", REGISTRATIONS)
def test_what_is_sent_into_a_workspace_that_is_deleted_meanwhile_is_told_so(web, monkeypatch, route):
    """By another container: the folder of this one is still there. The second time not even the row of the workspace is."""
    publish = window._Draft.publish
    for deletion in (update(workspaces).values(deleted=True), delete(workspaces)):
        def deleted_first(draft, deletion=deletion):
            with web.store.transaction() as conn:
                conn.execute(deletion)
            return publish(draft)

        with monkeypatch.context() as patch:
            patch.setattr(window._Draft, "publish", deleted_first)
            assert web.post(f"workspaces/{web.id}/{route}", 404, **REGISTRATIONS[route]) == {"detail": "workspace_not_found"}
        assert not web.store.rows(fields) and not web.store.rows(tables)
        web.forget()
        with web.store.transaction() as conn:
            conn.execute(update(workspaces).values(deleted=False))


@pytest.mark.parametrize("route", REGISTRATIONS)
def test_an_image_whose_files_do_not_reach_the_storage_is_not_called_wrong(web, monkeypatch, route):
    monkeypatch.setattr("botocore.endpoint.time", type("Time", (), {"sleep": staticmethod(lambda seconds: None)}))
    web.storage.failing = 1000
    assert web.post(f"workspaces/{web.id}/{route}", 503, **REGISTRATIONS[route]) == {"detail": "busy_try_again"}
    web.storage.failing = 0
    assert not web.store.rows(fields) and not web.store.rows(tables)
    answer = web.post(f"workspaces/{web.id}/{route}", 201, **REGISTRATIONS[route])
    assert "labs/" not in json.dumps(answer) and "incoming/" not in json.dumps(answer)


# As a whole or not at all

class Stopped(BaseException):
    """The process has ended: nothing of ours handles it."""


def shown(web, queued):
    """What the screens can ask about a queued analysis, and what they are told."""
    job, rid = queued["job_id"], queued["revision_id"]
    asked = [f"jobs/{job}/result", f"jobs/{job}/files/measurements.json", f"revisions/{rid}/region-measurements",
             *(f"revisions/{rid}/{what}?field_id={web.fid}" for what in ("region-masks", "region-result"))]
    return web.client.get(f"/v1/jobs/{job}").json()["state"], web.client.get(f"/v1/revisions/{rid}").json()["state"], [
        web.client.get(f"/v1/{route}").status_code for route in asked]


NOTHING, WHOLE = [409, 404, 409, 409, 409], [200, 404, 200, 200, 200]


def before(name, stops):
    """Ends where `name` is called."""
    def stopping(patch, owner):
        def ended(*_args, **_options):
            raise Stopped
        patch.setattr(owner, name, ended)
    return stopping, stops


def after(name, stops, times=1):
    """Ends when `name` has returned for the last of so many times: nothing more is done."""
    def stopping(patch, owner):
        done, call = [], getattr(owner, name)

        def ended(*args, **options):
            if len(done) < times:
                done.append(call(*args, **options))
            if len(done) == times:
                raise Stopped
            return done[-1]
        patch.setattr(owner, name, ended)
    return stopping, stops


FILES = 4  # of the analysis below: its two reports, the outlines and the background
STOPS = {
    "before the objects are written down": (before("declare", window), 0),
    "when they are written down": (after("declare", window), 0),
    "after the first file": (after("put", Objects), 1),
    "after the last file": (after("put", Objects, times=FILES), FILES),
    "when all files have been seen": (after("missing", window), FILES),
    "before the job is finished": (before("finish", Store), FILES),
}


@pytest.fixture(scope="module")
def empty(tmp_path_factory):
    """A workspace without anything in it."""
    return Workspace(tmp_path_factory.mktemp("empty"))


@pytest.fixture
def web(empty, tmp_path):
    pytest.importorskip("boto3")
    with FakeS3() as storage:
        yield Service(empty, tmp_path / "service", storage)


@pytest.fixture
def one(web, monkeypatch):
    """A service that sends one file after the other, and a field to analyse."""
    monkeypatch.setattr(window, "SENT_AT_ONCE", 1)
    web.fid = registered(web, 0, "A", 2)
    return web


def swept(web):
    """The attempts whose objects no result names: what the sweep deletes later (K16-2)."""
    prefix = f"{workspace_prefix(web.lab, web.id)}runs/"
    named = {row["result_dir"] for table in (jobs, revisions) for row in web.store.rows(table)}
    return {key.rpartition("/")[0] for key in web.storage.objects if key.startswith(prefix)} - named


@pytest.mark.parametrize("where", STOPS)
def test_stopping_at_each_point_shows_no_partial_result(one, monkeypatch, where):
    """OS-04. The process ends there: its lease ends later, and the next attempt gives the whole result."""
    ((stop, owner), sent), web = STOPS[where], one
    queued = web.post(f"workspaces/{web.id}/region-analyses", json=analysis_of([web.fid]))
    before_that = {key for key in web.storage.objects}
    with monkeypatch.context() as patch:
        stop(patch, owner)
        with pytest.raises(Stopped):
            web.work()
    web.forget()
    assert shown(web, queued) == ("running", "running", NOTHING)
    lost = {row["id"] for row in web.store.rows(attempts, job_id=queued["job_id"])}
    assert len(lost) == 1 and len({key for key in web.storage.objects} - before_that) == sent
    with web.store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.id == queued["job_id"]).values(lease_until=0))
    assert web.work()
    assert shown(web, queued) == ("succeeded", "succeeded", WHOLE)
    assert swept(web) == ({f"{workspace_prefix(web.lab, web.id)}runs/{attempt}" for attempt in lost} if sent else set())


def test_stopping_after_the_end_leaves_the_whole_result(one, monkeypatch):
    web, finish = one, Store.finish
    queued = web.post(f"workspaces/{web.id}/region-analyses", json=analysis_of([web.fid]))
    given = {}

    def ended(store, job, *rest):
        given.update(job=job, rest=rest, done=finish(store, job, *rest))
        raise Stopped

    with monkeypatch.context() as patch:
        patch.setattr(Store, "finish", ended)
        with pytest.raises(Stopped):
            web.work()
    web.forget()
    assert given["done"] and shown(web, queued) == ("succeeded", "succeeded", WHOLE) and not swept(web)
    row = web.store.one(jobs, id=queued["job_id"])
    # Told once more, as after an answer that was lost: nothing changes.
    assert not web.store.finish(given["job"], *given["rest"]) and not web.store.finish(given["job"], None, "worker_interrupted")
    assert web.store.one(jobs, id=queued["job_id"]) == row and shown(web, queued) == ("succeeded", "succeeded", WHOLE)


def test_whoever_looks_while_a_result_is_sent_sees_nothing_of_it(one):
    """The screens ask all the time. Here they ask whenever a file has arrived."""
    web, seen = one, []
    queued = web.post(f"workspaces/{web.id}/region-analyses", json=analysis_of([web.fid]))
    web.storage.hold = lambda method, key: seen.append(shown(web, queued)) if (method, key) == ("GET", "") or method == "PUT" else None
    assert web.work()
    web.storage.hold = lambda method, key: None
    assert seen == [("running", "running", NOTHING)] * (FILES + 1)  # And once more when the storage is asked what is there.
    assert shown(web, queued) == ("succeeded", "succeeded", WHOLE)


def test_a_result_that_did_not_arrive_as_it_was_sent_is_not_shown(one, monkeypatch):
    """A storage that says it has a file and does not, or has another one under its name."""
    web = one
    for changed in (lambda objects, key: objects.pop(key), lambda objects, key: setattr(objects[key], "data", objects[key].data[:-1])):
        queued = web.post(f"workspaces/{web.id}/region-analyses", json=analysis_of([web.fid]))
        put, done = Objects.put, []

        def lost(objects, key, *args, **options):
            put(objects, key, *args, **options)
            done.append(key)
            if len(done) == 2:
                changed(web.storage.objects, key)

        with monkeypatch.context() as patch:
            patch.setattr(Objects, "put", lost)
            web.work()
        assert shown(web, queued)[:2] == ("failed", "failed") and shown(web, queued)[2] == NOTHING


def test_a_file_that_was_sent_before_is_not_sent_again(one, monkeypatch):
    """The answer of the storage was lost: the library sends once more, and is told that the object is there."""
    web, put = one, Objects.put
    queued = web.post(f"workspaces/{web.id}/region-analyses", json=analysis_of([web.fid]))

    def twice(objects, key, *args, **options):
        put(objects, key, *args, **options)
        put(objects, key, *args, **options)

    monkeypatch.setattr(Objects, "put", twice)
    assert web.work() and shown(web, queued) == ("succeeded", "succeeded", WHOLE)


def test_a_storage_that_stops_answering_ends_the_sending(web, monkeypatch):
    """And not every file of a large result waits for it in turn."""
    monkeypatch.setattr("botocore.endpoint.time", type("Time", (), {"sleep": staticmethod(lambda seconds: None)}))
    folder, names = web.store.root / "many", [f"table-{number}.csv" for number in range(200)]
    folder.mkdir()
    for name in names:
        (folder / name).write_bytes(b"1")
    asked = []
    web.storage.hold = lambda method, key: asked.append(key)
    web.storage.failing = 10_000
    with pytest.raises(window.StorageError, match="^SlowDown$"):
        web.store.files._send({name: folder / name for name in names}, {
            name: {"key": f"{workspace_prefix(web.lab, web.id)}runs/{web.id}/{number}.cyz", "stored_bytes": 1} for number, name in enumerate(names)})
    assert len(set(asked)) < 30


def test_the_address_of_a_zip_is_given_to_whoever_may_see_the_result(one):
    web = one
    analysed, _ = web.run(f"workspaces/{web.id}/region-analyses", json=analysis_of([web.fid]))
    _, export = web.run(f"revisions/{analysed['revision_id']}/export")
    route = f"/v1/jobs/{export['id']}/files"
    answer = web.client.get(f"{route}/analysis.zip/link")
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store" and 890 < answer.json()["expires"] - time.time() <= 900
    with zipfile.ZipFile(io.BytesIO(fetched(answer.json()["url"])[2])) as archive:
        assert archive.testzip() is None and json.loads(archive.read("revision.json"))["id"] == export["revision_id"]
    # Every other file comes through the API, and what is not there has no address.
    for name in ("methods.md", "result.json", "figure.zip", "publication.zip", "other.zip", "..%2Fanalysis.zip"):
        assert web.client.get(f"{route}/{name}/link").status_code == 404, name
    for who, status in ((web.entered(user=statements.COLLEAGUE), 200), (web.entered(user=statements.STRANGER, lab=statements.OTHER_LAB), 404),
                        (TestClient(web.app, base_url=ORIGIN), 401)):
        assert who.get(f"{route}/analysis.zip/link").status_code == who.get(f"{route}/methods.md").status_code == status
