"""Test helper: a workspace of a PC as the Web service has it, with its files in object storage (fake_s3.py).

`moved(pc, folder, storage)` copies the rows of a Store into a new one and puts every file where the Web service keeps it: packed,
under the name that cytellect_api/cloud/objects.py gives it, and recorded in the row. What the Web service makes again is left out,
and so is what it does not keep of a result (cloud/outputs.py). `Service` is its API over such a workspace.
"""

import contextlib
import http.client
import shutil
from urllib.parse import urlsplit

import pytest
import statements
from cytellect_api.app import create_app
from cytellect_api.cloud import app as cloud_app
from cytellect_api.cloud.compression import pack, unpacked
from cytellect_api.cloud.files import CloudFiles
from cytellect_api.cloud.objects import Objects, field_key, import_key, run_key, table_key
from cytellect_api.cloud.outputs import is_zip, kept_files
from cytellect_api.config import Settings
from cytellect_api.db import (
    Store,
    attempts,
    fields,
    imports,
    jobs,
    replaced_fields,
    revisions,
    sessions,
    tables,
    uid,
    workspaces,
)
from cytellect_api.imports import import_file
from cytellect_api.stored_arrays import READER
from cytellect_api.stored_arrays import kept_files as kept_of_image
from cytellect_showcase._executor import run_job
from fastapi.testclient import TestClient
from sqlalchemy import update

ORIGIN = "https://app.example"


@contextlib.contextmanager
def registering():
    """The API that is made meanwhile takes single images as that of a PC does (cloud/app.py, REGISTRATION): for tests of what becomes of images,
    with outlines that no import brings."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cloud_app, "REMOVED_ROUTES", tuple(route for route in cloud_app.REMOVED_ROUTES if route not in cloud_app.REGISTRATION))
        yield


def moved(pc, folder, storage, *, lab=None, cache_bytes=256 * 1024**2):
    """The new Store, whose window is CloudFiles. `result_dir` names the results where they are now."""
    lab = lab or uid()
    store, objects, folder_of = Store(folder), Objects.open(Settings(folder, **storage.settings)), pc.root

    def sent(key, path):
        packed = folder / "packed"
        if key.endswith(".zip"):
            objects.put(key, path)
            return {"key": key, **unpacked(path)}
        record = pack(path, packed)
        objects.put(key, packed)
        packed.unlink()
        return {"key": key, **record}

    rows = {table: [dict(row) for row in pc.rows(table)]
            for table in (workspaces, fields, replaced_fields, imports, tables, attempts, jobs, revisions, sessions)}
    kinds = {row["id"]: row["kind"] for row in rows[jobs] if row["result_dir"]}  # An import has none: it makes images.
    for row in rows[workspaces]:
        row["lab_id"] = lab
    for row in rows[imports]:
        row["storage"] = {str(number): sent(import_key(lab, row["workspace_id"], row["id"], uid(), number), import_file(pc, row, number))
                          for number, chosen in enumerate(row["files"]) if chosen["bytes"]}
    for row in (*rows[fields], *rows[replaced_fields]):
        home, attempt = folder_of / "workspaces" / row["workspace_id"] / "fields" / row["id"], uid()
        read = {} if row["image_info"].get("reading") else {"reader": READER}
        row["storage"] = {name: {**sent(field_key(lab, row["workspace_id"], row["id"], attempt, called), home / name), **read}
                          for name, called in kept_of_image(row["image_info"]).items()}
    for row in rows[tables]:
        home = folder_of / "workspaces" / row["workspace_id"] / "tables" / row["id"]
        row["storage"] = {path.name: sent(table_key(lab, row["workspace_id"], row["id"], path.name), path) for path in sorted(home.iterdir())}
    for row in rows[attempts]:
        home = folder_of / "runs" / row["id"] / "output"
        # A test that makes an attempt without a job chooses its files itself.
        names = (kept_files(kinds[row["job_id"]], None, home) if row["job_id"] in kinds
                 else sorted(path.relative_to(home).as_posix() for path in home.rglob("*") if path.is_file()))
        row["outputs"] = {name: sent(run_key(lab, row["workspace_id"], row["id"], number, packed=not is_zip(name)), home / name)
                          for number, name in enumerate(names)}
    for row in (*rows[jobs], *rows[revisions]):
        if row["result_dir"]:
            row["result_dir"] = f"labs/{lab}/{row['workspace_id']}/runs/{row['result_dir'].split('/')[1]}"
    with store.transaction() as conn:
        for table, found in rows.items():
            for row in found:
                conn.execute(table.insert().values(**row))
    store.files = CloudFiles(store, objects, cache_bytes)
    return store


class Service:
    """The API of the Web service over the workspace of `pc` (test_saved_files.Workspace), which is a laboratory's there. Its
    jobs run in this process, with the handlers of the worker. Afterwards nothing that they or the API left on this computer is there any more: every
    file that is read again comes from the storage."""

    def __init__(self, pc, folder, storage, **settings):
        moved(pc.store, folder, storage, lab=statements.LAB).engine.dispose()
        self.settings = Settings(folder, app_origin=ORIGIN, runtime="cloud", environment="staging", code_revision="0" * 40,
                                 identity_keys=statements.KEYS, **storage.settings, **settings)
        with registering():
            self.app, self.storage, self.id, self.lab = create_app(self.settings), storage, pc.id, statements.LAB
        self.store = self.app.state.store
        with self.store.transaction() as conn:
            conn.execute(update(workspaces).values(owner=f"lab:{self.lab}"))
        self.client = self.entered()

    def entered(self, **about):
        """Someone whom the entry names to this API, a person of the laboratory unless `about` says otherwise."""
        def named(request):
            # A new statement on each request, as one ends after five minutes and a slow computer needs longer for all of them.
            request.headers[statements.HEADER] = statements.statement(environment=self.settings.environment, **about)

        client = TestClient(self.app, base_url=ORIGIN, headers={"origin": ORIGIN, "x-cytellect-request": "1"})
        client.event_hooks = {"request": [named]}
        return client

    def post(self, url, status=202, **request):
        response = self.client.post(f"/v1/{url}", **request)
        assert response.status_code == status, (url, response.text)
        return response.json()

    def work(self):
        """Run the job whose turn it is, and forget what lies here."""
        done = run_job(self.store, self.settings, self.store.claim())
        self.forget()
        return done

    def forget(self):
        assert not list(self.store.root.glob("tmp/files-*"))  # What is being sent goes at once.
        for name in ("runs", "cache"):
            shutil.rmtree(self.store.root / name, ignore_errors=True)

    def run(self, url, **request):
        """Queue one job and run it: what the API answered, and the finished job."""
        queued = self.post(url, **request)
        assert self.work()
        job = self.store.one(jobs, id=queued["job_id"])
        assert job["state"] == "succeeded", (url, job["error"])
        return queued, job

    def zipped(self, job, name):
        """A ZIP as a browser gets it: the headers and the bytes that its address gives."""
        address = self.client.get(f"/v1/jobs/{job}/files/{name}/link").json()["url"]
        return fetched(address)


def fetched(address):
    """What a browser gets that opens an address, without any proxy of this computer."""
    parts = urlsplit(address)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=30)
    try:
        connection.request("GET", f"{parts.path}?{parts.query}")
        answer = connection.getresponse()
        return answer.status, dict(answer.headers), answer.read()
    finally:
        connection.close()
