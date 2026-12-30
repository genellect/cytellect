"""The Web service reads the images of an import from object storage as they are on a PC (cytellect_api/cloud/files.py,
stored_arrays.py): those that are there now, one that another took the place of, and the files that were chosen. It analyses, shows
and exports such an image like any other. The chosen files are read by a worker, not by the service itself.

One file is a registered public one (spleen.oib), the others are stacks of synthetic (合成) numbers."""

import io
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from cytellect_analysis.region_exports import replay_region_bundle
from cytellect_api.cloud.compression import restore
from cytellect_api.cloud.files import STORED
from cytellect_api.cloud.objects import Objects, incoming_key
from cytellect_api.db import (
    fields,
    imports,
    jobs,
    replaced_fields,
    revisions,
    tables,
    uid,
    waiting_fields,
)
from cytellect_api.files import StorageError
from cytellect_api.storage import read_json
from cytellect_api.stored_arrays import kept_files, original_of
from cytellect_showcase._executor import run_job
from fake_s3 import FakeS3
from sqlalchemy import select, update
from test_api_worker import HEADERS
from test_import_steps import bench, read  # noqa: F401 (bench is a fixture)
from test_import_worker import stack
from test_importing import FORMATS
from test_imports import lab  # noqa: F401 (a fixture)
from test_region_nuclear_worker import install_detector
from web_service import Service, moved


def test_an_import_is_read_from_the_storage(bench, tmp_path):  # noqa: F811
    pytest.importorskip("boto3")
    chosen = {"spleen.oib": (FORMATS / "spleen.oib").read_bytes(), "stack.tif": stack(colours=3)[0]}
    view = read(bench, bench.choose(list(chosen.items())))
    old = bench.fields()["stack"]["id"]
    with bench.store.transaction() as conn:  # A result was saved with the image that is replaced now.
        conn.execute(revisions.insert().values(id="r", workspace_id=bench.wid, config={"field_ids": [old]}, state="succeeded", created=1.0))
    assert bench.change({"field_id": old, "reading": {"heights": {"mode": "plane", "first": 2}}}).status_code == 202
    read(bench, view)
    pc, folder = bench.store, bench.store.root / "workspaces" / bench.wid / "fields"
    assert [row["id"] for row in pc.rows(replaced_fields)] == [old] and len(pc.rows(fields)) == 2
    with FakeS3() as storage:
        web = moved(pc, tmp_path / "service", storage)
        for row in (*pc.rows(fields), *pc.rows(replaced_fields)):
            names = {path.name for path in (folder / row["id"]).iterdir()}
            assert set(kept_files(row["image_info"])) == names and {original_of(row["image_info"], name) for name in names} == {None}
            for name in names:
                assert web.files.field_has(bench.wid, row["id"], name)
                assert web.files.field(bench.wid, row["id"], name).read_bytes() == (folder / row["id"] / name).read_bytes()
        [row] = web.rows(imports)
        for (number, content) in enumerate(chosen.values()):
            restore(web.files._objects.stream(row["storage"][str(number)]["key"]), row["storage"][str(number)], tmp_path / "back")
            assert (tmp_path / "back").read_bytes() == content
        assert not [key for key in storage.objects if "spleen" in key or "dapi" in key]
        with pytest.raises(NotImplementedError):  # On a PC the chosen files lie there. Here it would be the cache.
            web.files.work("workspaces", bench.wid, "imports", row["id"][:8])


@pytest.fixture
def service(bench, tmp_path):  # noqa: F811
    """The Web service over a workspace with one image of an import: a stack of two colours, one of which shows nuclei."""
    pytest.importorskip("boto3")
    chosen, planes = io.BytesIO(), np.random.default_rng(20261227).integers(0, 200, (4, 2, 8, 8)).astype(np.uint8)  # Their sum has 16 bits.
    tifffile.imwrite(chosen, planes, imagej=True, metadata={"axes": "ZCYX", "Labels": ["Hoechst", "GFP"] * 4})
    read(bench, bench.choose([("stack.tif", chosen.getvalue())]))
    [row] = bench.store.rows(fields)
    assert row["image_info"]["outline_arrays"].keys() == row["image_info"]["channel_arrays"].keys() == {"hoechst", "gfp"}
    with FakeS3() as storage:
        yield Service(SimpleNamespace(store=bench.store, id=bench.wid), tmp_path / "service", storage)


NUCLEI = {"region_set_id": "nuclei", "label": "Nuclei", "source": "stardist_nuclear", "version": "1.1.0", "defining_channel_id": "hoechst", "nuclear_stain_confirmed": True}


def test_an_imported_image_is_analysed_shown_and_exported_as_on_a_pc(service, bench, tmp_path, monkeypatch):  # noqa: F811
    calls, [row] = install_detector(monkeypatch), bench.store.rows(fields)
    asked = {"field_ids": [row["id"]], "recipe": NUCLEI, "measurement": {"version": "1.1.0", "mode": "raw_intensity"}}
    pictures = [f"/v1/region-fields/{row['id']}/preview?channel_id={colour}&plane={plane}" for colour in ("hoechst", "gfp") for plane in ("measured", "outline")]

    def on_the_pc(url, **request):
        answer = bench.client.post(f"/v1/{url}", headers=HEADERS, **request)
        assert answer.status_code == 202, answer.text
        assert run_job(bench.store, bench.client.app.state.settings, bench.store.claim())
        return answer.json(), bench.store.one(jobs, id=answer.json()["job_id"])

    tables_of, results = [], []
    for store, run in ((bench.store, on_the_pc), (service.store, service.run)):
        queued, job = run(f"workspaces/{bench.wid}/region-analyses", json=asked)
        report = read_json(store.files.get(job["result_dir"], "measurements.json"))
        assert not report["field_failures"]
        tables_of.append([{name: value for name, value in one.items() if "revision" not in name} for one in report["field_tables"][row["id"]]["rows"]])
        results.append(queued["revision_id"])
    assert tables_of[0] == tables_of[1] and len(tables_of[0]) == 4
    for call in calls:  # The outlines come from the plane that shows them, and not from the one that is measured.
        np.testing.assert_array_equal(call["pixels"], bench.array(row, "outline-hoechst.npy"))
    assert len(calls) == 2

    here = [bench.client.get(url) for url in pictures]
    there = [service.client.get(url) for url in pictures]
    assert [answer.status_code for answer in (*here, *there)] == [200] * 8 and [answer.content for answer in here] == [answer.content for answer in there]
    assert len({answer.content for answer in there}) == 4

    _, export = service.run(f"revisions/{results[1]}/export?include_raw=true")
    status, _, data = service.zipped(export["id"], "analysis.zip")
    assert status == 200
    zipfile.ZipFile(io.BytesIO(data)).extractall(tmp_path / "bundle")
    found = replay_region_bundle(tmp_path / "bundle", tmp_path / "bundle/raw", tmp_path / "again")
    assert found["matched_saved_measurements"] and found["measured_fields_replayed"] == [row["id"]]


def test_a_fault_of_the_storage_says_nothing_about_an_imported_image(service, monkeypatch):
    install_detector(monkeypatch)
    [row] = service.store.rows(fields)

    def silent(_objects, _key):
        raise StorageError("SlowDown")

    queued = service.post(f"workspaces/{service.id}/region-analyses", json={
        "field_ids": [row["id"]], "recipe": NUCLEI, "measurement": {"version": "1.1.0", "mode": "raw_intensity"}})
    shown = f"/v1/region-fields/{row['id']}/preview?channel_id=gfp&plane=outline"
    with monkeypatch.context() as patch:
        patch.setattr(Objects, "stream", silent)
        answer = service.client.get(shown)
        assert (answer.status_code, answer.json()) == (503, {"detail": "busy_try_again"})
        service.work()
    job = service.store.one(jobs, id=queued["job_id"])
    assert (job["state"], job["error"], job["result_dir"]) == ("failed", "storage_unavailable", None)
    assert service.client.get(shown).status_code == 200


def test_an_import_goes_with_its_workspace(service):
    """Its files and those of its images, also what still lies where the browser sent it."""
    assert {*STORED} == {fields, replaced_fields, waiting_fields, imports, tables}
    store, objects = service.store, service.storage.objects
    [row] = store.rows(imports)
    sent = incoming_key(service.lab, row["id"], 0)
    store.files._objects.put(sent, b"sent")
    with store.transaction() as conn:
        conn.execute(update(imports).values(storage={"0": {**row["storage"]["0"], "key": sent}}))
        [image] = conn.execute(select(fields)).mappings()
        old = {**image, "id": uid(), "storage": {name: {**entry, "key": incoming_key(service.lab, uid(), "ome.tif")} for name, entry in image["storage"].items()}}
        conn.execute(replaced_fields.insert().values(**old))
        waits = {**old, "id": uid(), "storage": {name: {**entry, "key": incoming_key(service.lab, uid(), "ome.tif")} for name, entry in image["storage"].items()}}
        conn.execute(waiting_fields.insert().values(**waits, request="r", picture="k", found={}))
    for entry in (*old["storage"].values(), *waits["storage"].values()):
        store.files._objects.put(entry["key"], b"sent")
    for kept in objects.values():
        kept.written -= 15 * 86400  # The bucket keeps for 14 days what lies under labs/.
    assert len(objects) > 2 + len(old["storage"])
    store.files.delete_workspace(service.id, ())
    assert not objects


def test_the_web_service_reads_no_import_itself(service):
    """It takes the list of the files that were chosen. Their bytes go to the storage (test_cloud_arrivals.py), and nothing is written or
    waits for a worker until they are to be read. Without an import the other routes find nothing."""
    empty = service.client.post("/v1/workspaces", json={"title": "empty"}).json()["id"]
    announced = {"client_import_id": uid(), "files": [{"path": "a.tif", "bytes": 1}]}
    at = f"/v1/workspaces/{empty}/imports"
    jobs_before = len(service.store.rows(jobs))
    for method, url, request, status in (
        ("POST", at, {"json": announced}, 202), ("POST", f"{at}/{uid()}/start", {}, 404), ("PUT", f"{at}/{uid()}/files/0", {"content": b"1"}, 405),
        ("POST", f"{at}/{uid()}/files", {"json": {"files": announced["files"]}}, 404), ("GET", f"{at}/{uid()}/files", {}, 404),
        ("DELETE", f"{at}/{uid()}/files/0", {}, 404), ("PUT", f"{at}/{uid()}/arrangement", {"json": {"version": 0}}, 404), ("DELETE", f"{at}/{uid()}", {}, 404),
        ("PUT", f"/v1/workspaces/{empty}/reading", {"json": {"field_id": service.store.rows(fields)[0]["id"], "reading": None}}, 404),
    ):
        assert service.client.request(method, url, **request).status_code == status, (method, url)
    [begun] = service.client.get(at).json()
    assert begun["state"] == "receiving" and len(service.store.rows(jobs)) == jobs_before
    assert not (service.store.root / "workspaces").exists()
