"""Security and immutable versions, from sending images to the saved archive.

Real images (BBBC013) but where nucleoli are needed: those are 合成の数値 (first_release.py). Nothing here is about detection."""

import io
import json
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import replace

import pytest
from cytellect_api import purge, registration
from cytellect_api.app import create_app
from cytellect_api.db import (
    Store,
    attempts,
    fields,
    jobs,
    meta,
    revisions,
    schema_head,
    sessions,
    tables,
    uid,
    usage_ledger,
    workspaces,
)
from cytellect_worker import main as worker
from cytellect_worker.main import cleanup, process_one, purge_workspace
from fastapi.testclient import TestClient
from first_release import (
    CORNER,
    GFP,
    PUBLIC,
    analyse,
    number_fields,
    number_outlines,
    public_wells,
    recorded_outlines,
)
from sqlalchemy import JSON, Boolean, Float, Integer, String, update
from test_api_optional_channels import metadata
from test_api_worker import HEADERS, authenticated
from test_csv import content
from test_region_api import make_field
from test_supervision import ended


def asked(client, register=public_wells, **recipe):
    """Fields in a new workspace, and their analysis in the queue."""
    wid = client.post("/v1/workspaces", json={"title": "versions"}, headers=HEADERS).json()["id"]
    ids = register(client, wid)
    config = {"backgrounds": dict.fromkeys(ids, CORNER), **recipe}
    return wid, ids, client.post(f"/v1/workspaces/{wid}/analyses", json=config, headers=HEADERS).json(), config


def test_invite_single_use_revocation_and_validation_do_not_echo_token(tmp_path):
    client, app, _ = authenticated(tmp_path)
    token = app.state.store.invite()
    other = TestClient(app)
    assert other.post("/v1/invitations/redeem", json={"token": token}, headers=HEADERS).status_code == 200
    assert client.post("/v1/invitations/redeem", json={"token": token}, headers=HEADERS).status_code == 401
    assert other.delete("/v1/session", headers=HEADERS).status_code == 200
    assert other.get("/v1/workspaces").status_code == 401
    bad = client.post("/v1/invitations/redeem", json={"token": "secret-short"}, headers=HEADERS)
    assert bad.status_code == 422
    assert "secret-short" not in bad.text


def test_versions_review_statistics_export_and_private_downloads(tmp_path, monkeypatch):
    """合成の数値: a corrected nucleus, and its nucleoli looked at again."""
    number_outlines(monkeypatch)
    client, app, settings = authenticated(tmp_path)
    wid, fids, job, _ = asked(client, number_fields)
    rid = job["revision_id"]
    assert analyse(app.state.store, settings)
    before = client.get(f"/v1/revisions/{rid}/measurements").json()
    edit = {"field_id": fids[0], "layer": "nuclei", "operation": "delete", "ids": [1]}
    changed = client.post(f"/v1/revisions/{rid}/edits", json=edit, headers=HEADERS)
    assert changed.status_code == 202
    newer = changed.json()["revision_id"]
    assert client.post(f"/v1/revisions/{rid}/edits", json=edit, headers=HEADERS).status_code == 409
    assert process_one(app.state.store, settings)
    after = client.get(f"/v1/revisions/{newer}/measurements").json()
    assert len(after["cells"]) == len(before["cells"]) - 1
    assert after["invalidated_nucleoli"] == [fids[0]]
    assert client.get(f"/v1/revisions/{rid}/measurements").json() == before
    assert client.post(f"/v1/revisions/{newer}/review", json={}, headers=HEADERS).status_code == 409
    redetected = client.post(
        f"/v1/revisions/{newer}/resegment", json={"field_ids": [fids[0]]}, headers=HEADERS
    )
    assert redetected.status_code == 202
    latest = redetected.json()["revision_id"]
    assert analyse(app.state.store, settings)
    assert client.get(f"/v1/revisions/{latest}/measurements").json()["invalidated_nucleoli"] == []
    assert client.post(f"/v1/revisions/{latest}/review", json={}, headers=HEADERS).status_code == 200
    stats = client.post(
        f"/v1/revisions/{latest}/statistics",
        headers=HEADERS,
        json={
            "metric": "ncl_nucleus_mean_corrected",
            "baseline": "Control",
            "comparisons": [["Treatment", "Control"]],
            "paired": True,
            "independent_units_confirmed": True,
            "plot": {"kind": "paired"},
        },
    )
    assert stats.status_code == 202
    sid = stats.json()["job_id"]
    assert process_one(app.state.store, settings)
    assert client.get(f"/v1/jobs/{sid}").json()["state"] == "succeeded"
    assert client.get(f"/v1/jobs/{sid}/result").json()["revision_id"] == latest
    assert client.get(f"/v1/jobs/{sid}/files/figure.svg").status_code == 200
    export = client.post(f"/v1/revisions/{latest}/export", headers=HEADERS).json()["job_id"]
    assert process_one(app.state.store, settings)
    artifact = client.get(f"/v1/jobs/{export}/files/analysis.zip")
    assert artifact.status_code == 200, client.get(f"/v1/jobs/{export}").json()
    assert artifact.headers["cache-control"] == "no-store"
    with zipfile.ZipFile(io.BytesIO(artifact.content)) as bundle:
        assert not any(n.startswith("raw/") for n in bundle.namelist())
        assert any(n.endswith(".roi") or n.endswith(".zip") for n in bundle.namelist())
    second = TestClient(app)
    second.post("/v1/invitations/redeem", json={"token": app.state.store.invite()}, headers=HEADERS)
    private_routes = [
        f"/v1/fields/{fids[0]}/preview",
        f"/v1/revisions/{latest}/fields/{fids[0]}/masks",
        f"/v1/jobs/{sid}/files/figure.svg",
        f"/v1/jobs/{export}/files/analysis.zip",
    ]
    for route in private_routes:
        assert second.get(route).status_code == 404
    expires = app.state.store.one(workspaces, id=wid)["expires"]
    client.get(f"/v1/jobs/{sid}")
    assert app.state.store.one(workspaces, id=wid)["expires"] == expires
    assert client.delete(f"/v1/workspaces/{wid}", headers=HEADERS).status_code == 200
    for route in private_routes:
        assert client.get(route).status_code == 404
    cleanup(app.state.store)
    assert not app.state.store.safe_path("workspaces", wid).exists()
    assert not app.state.store.rows(revisions, workspace_id=wid)


def test_an_analysis_of_the_made_up_images_of_an_earlier_version_still_opens(tmp_path, monkeypatch):
    """Until 2026-12-28 the product made images that imitated cells and marked them `synthetic`. 合成の数値 stand for them."""
    number_outlines(monkeypatch)
    client, app, settings = authenticated(tmp_path)
    wid, fids, job, _ = asked(client, lambda *place: number_fields(*place, 2))
    with app.state.store.transaction() as conn:
        conn.execute(update(fields).where(fields.c.workspace_id == wid).values(synthetic=True))
    assert analyse(app.state.store, settings)
    # The screen says 合成 beside them, so that nobody takes them for cells.
    assert [field["synthetic"] for field in client.get(f"/v1/workspaces/{wid}/fields").json()] == [True, True]
    rid = job["revision_id"]
    assert len(client.get(f"/v1/revisions/{rid}/measurements").json()["cells"]) == 4
    for read in (f"fields/{fids[0]}/preview", f"revisions/{rid}/fields/{fids[0]}/masks"):
        assert client.get(f"/v1/{read}").status_code == 200
    export = client.post(f"/v1/revisions/{rid}/export", headers=HEADERS).json()["job_id"]
    assert process_one(app.state.store, settings)
    assert client.get(f"/v1/jobs/{export}").json()["state"] == "succeeded"


def test_failed_field_cannot_be_silently_omitted_and_exclusion_is_versioned(tmp_path, monkeypatch):
    recorded_outlines(monkeypatch)
    client, app, settings = authenticated(tmp_path)
    wid, fids, job, config = asked(client, recipe=GFP)
    rid = job["revision_id"]
    assert analyse(app.state.store, settings)
    source = app.state.store.safe_path("workspaces", wid, "fields", fids[0], "gfp.npy")
    source.write_bytes(b"deliberately broken")
    queued = client.post(f"/v1/revisions/{rid}/reconfigure", json=config, headers=HEADERS).json()
    assert process_one(app.state.store, settings)
    damaged = queued["revision_id"]
    report = client.get(f"/v1/revisions/{damaged}/measurements").json()
    assert report["field_failures"][0]["reason"] == "field_analysis_failed"
    assert client.post(f"/v1/revisions/{damaged}/review", headers=HEADERS).status_code == 409
    config["exclusions"] = [{"field_id": fids[0], "reason": "broken file"}]
    child = client.post(f"/v1/revisions/{damaged}/reconfigure", json=config, headers=HEADERS).json()[
        "revision_id"
    ]
    assert process_one(app.state.store, settings)
    report = client.get(f"/v1/revisions/{child}/measurements").json()
    assert report["field_failures"] == []
    assert report["excluded_failed_fields"] == [{"field_id": fids[0], "reason": "broken file"}]
    assert client.post(f"/v1/revisions/{child}/review", headers=HEADERS).status_code == 200


def test_deadline_retry_lease_fencing_and_cleanup_protect_running_attempt(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid, _, queued, _ = asked(client, recipe=GFP)
    assert process_one(app.state.store, replace(settings, job_timeout_seconds=0))
    original = app.state.store.one(jobs, id=queued["job_id"])
    assert original["state"] == "failed"
    assert original["error"] == "job_time_limit"
    retried = client.post(f"/v1/jobs/{original['id']}/retry", headers=HEADERS)
    assert retried.status_code == 202
    assert client.post(f"/v1/jobs/{original['id']}/retry", headers=HEADERS).status_code == 409
    successor = app.state.store.claim()
    assert successor
    assert not app.state.store.finish(dict(original), "invalid-stale-result")
    with app.state.store.transaction() as conn:
        conn.execute(update(workspaces).where(workspaces.c.id == wid).values(deleted=True))
    folder = app.state.store.safe_path("workspaces", wid)
    cleanup(app.state.store)
    assert folder.exists()
    with app.state.store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.id == successor["id"]).values(lease_until=0))
    cleanup(app.state.store)
    assert not folder.exists()


def test_workspace_expiry_stops_active_tree_fences_result_and_then_cleans(tmp_path, monkeypatch):
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid, fids, queued, _ = asked(client, recipe=GFP)
    folder = store.safe_path("workspaces", wid)
    marker = tmp_path / "descendant.pid"
    original_popen, original_heartbeat = subprocess.Popen, store.heartbeat
    launched, attempts_seen, expiry_checks = [], [], []
    code = (
        "import subprocess,sys,time,pathlib; "
        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); "
        "pathlib.Path(sys.argv[1]).write_text(str(p.pid)); time.sleep(60)"
    )

    def launch(*args, **kwargs):
        # Exercise real process-tree termination independently of Fiji/model speed.
        process = original_popen([sys.executable, "-c", code, str(marker)], **kwargs)
        launched.append(process)
        return process

    def expire_during_heartbeat(job):
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker.exists() and launched[0].poll() is None
        attempt = store.safe_path("runs", job["lease"])
        attempts_seen.append(attempt)
        with store.transaction() as conn:
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(expires=time.time()-1))
        for route in (
            f"/v1/workspaces/{wid}", f"/v1/fields/{fids[0]}/preview",
            f"/v1/revisions/{queued['revision_id']}", f"/v1/jobs/{queued['job_id']}",
        ):
            assert client.get(route).status_code == 404
        # An already computed result cannot publish after expiry, even with its valid lease.
        assert not store.finish(job, "results/too-late")
        assert store.one(jobs, id=job["id"])["result_dir"] is None
        assert cleanup(store) == {"workspaces_removed": 0}
        assert folder.exists() and (attempt / "request.json").exists()
        expiry_checks.append(True)
        return original_heartbeat(job)

    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr(store, "heartbeat", expire_during_heartbeat)
    try:
        assert process_one(store, settings)
        assert len(launched) == 1 and launched[0].poll() is not None
        assert len(attempts_seen) == 1
        # execute sanitizes exceptions from callbacks, so require all assertions
        # inside the injected expiry boundary to have actually completed.
        assert expiry_checks == [True]
        descendant = int(marker.read_text())
        assert ended(descendant)
        saved = store.one(jobs, id=queued["job_id"])
        assert saved["lease_until"] == 0 and saved["result_dir"] is None
        assert not (attempts_seen[0] / "request.json").exists()
        assert cleanup(store) == {"workspaces_removed": 1}
        assert not folder.exists() and not attempts_seen[0].exists()
        assert not store.rows(revisions, workspace_id=wid)
    finally:
        # A failing regression must not leave its bounded test child alive.
        from cytellect_worker.supervision import terminate_tree

        for process in launched:
            if process.poll() is None:
                terminate_tree(process.pid)


@pytest.mark.parametrize("kind", ["fields", "tables"])
def test_refused_images_and_tables_leave_nothing_and_are_checked_in_the_same_order(tmp_path, monkeypatch, kind):
    """A real image, and 合成の数値 for the table. The files are written before the write transaction opens. Which refusal comes first, its answer and
    what is left behind are the same as when they were written inside it."""
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", json={"title": "limits"}, headers=HEADERS).json()["id"]
    table = fields if kind == "fields" else tables
    image = (PUBLIC / "bbbc039/image/IXMtest_A22_s8_w1E2AFE190-831D-4D9C-961E-3AA2ECB3599D.tif").read_bytes()
    upload = {"files": {"file": ("units.csv", content(), "text/csv")}} if kind == "tables" else {
        "data": {"metadata": json.dumps(metadata())}, "files": {role: ("dna.tif", image, "image/tiff") for role in ("dapi", "gfp")}}

    def send(workspace=wid, **limits):
        browser = TestClient(create_app(replace(settings, **limits)))
        browser.cookies.update(client.cookies)
        response = browser.post(f"/v1/workspaces/{workspace}/{kind}", headers=HEADERS, **upload)
        return response.status_code, response.json().get("detail")

    def saved():
        folder = store.safe_path("workspaces", wid, kind)
        ids = {row["id"] for row in store.rows(table, workspace_id=wid)}
        assert {path.name for path in folder.iterdir()} == ids
        return ids, store.one(workspaces, id=wid)["bytes"]

    assert send() == (201, None)
    ids, used = saved()
    if kind == "fields":
        named = client.post("/v1/workspaces", json={"title": "named channels"}, headers=HEADERS).json()["id"]
        assert make_field(client, named).status_code == 201
        # Its room is one byte too small for the image, and yet the other refusal comes first.
        left = store.one(workspaces, id=named)["bytes"] + used - 1
        assert send(named, max_upload_bytes=left) == (409, "workflow_kind_mismatch")
    assert send(max_upload_bytes=2 * used - 1) == (413, "workspace_limit")
    assert saved() == (ids, used)
    assert send(max_upload_bytes=2 * used) == (201, None)
    before = saved()

    # Another tab deletes the workspace after this request has passed its first check.
    opened = Store.transaction

    def deleted_first(self):
        monkeypatch.setattr(Store, "transaction", opened)
        with self.transaction() as conn:
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(deleted=True))
        return self.transaction()

    late = create_app(settings)
    monkeypatch.setattr("test_lifecycle.create_app", lambda _: late)
    monkeypatch.setattr(Store, "transaction", deleted_first)
    assert send() == (404, "workspace_not_found")
    assert saved() == before


# But for the ledger of the Web service, which a PC does not write: what a deleted analysis cost has still been spent.
WORKSPACE_TABLES = [table for table in meta.tables.values() if "workspace_id" in table.c and table is not usage_ledger]


def ended_workspace(store, *, title="合成の行とファイル", expires=1.0, deleted=False):
    """A workspace with a row in every table and a file in every folder it can have, by default expired."""
    wid, blank = uid(), {String: "", Float: 1.0, Integer: 1, Boolean: False, JSON: {}}
    folders = {name: uid() for name in ("results", "artifacts", "runs")}
    with store.transaction() as conn:
        conn.execute(workspaces.insert().values(id=wid, owner="owner", title=title, created=1.0, expires=expires,
                                                deleted=deleted, bytes=7, active_revision="r"))
        for table in WORKSPACE_TABLES:
            row = {column.name: uid() if column.primary_key else blank[type(column.type)]
                   for column in table.c if not column.nullable}
            named = {"revisions": {"result_dir": f"results/{folders['results']}"},
                     "jobs": {"result_dir": f"artifacts/{folders['artifacts']}", "lease_until": 0.0},
                     "job_attempts": {"id": folders["runs"]}}
            conn.execute(table.insert().values(**{**row, "workspace_id": wid, **named.get(table.name, {})}))
    paths = [store.safe_path("workspaces", wid), *(store.safe_path(*value) for value in folders.items())]
    for path in paths:
        (path / "inner").mkdir(parents=True)
        (path / "inner" / "file").write_text("file", encoding="utf-8")
    return wid, paths


def rows_of(store, wid):
    return {table.name for table in WORKSPACE_TABLES if store.rows(table, workspace_id=wid)}


def assert_purged(store, wid, paths):
    assert rows_of(store, wid) == set() and not [path for path in paths if path.exists()]
    row = store.one(workspaces, id=wid)
    assert (row["deleted"], row["title"], row["bytes"], row["active_revision"]) == (True, "", 0, None)


@pytest.mark.parametrize("stop", ["results", "artifacts", "workspaces", "runs", "rows"])
def test_a_purge_that_stops_half_way_is_finished_by_the_next_cleanup(tmp_path, monkeypatch, stop):
    store = Store(tmp_path)
    wid, paths = ended_workspace(store)
    neighbour, kept = ended_workspace(store, expires=time.time() + 3600)
    with monkeypatch.context() as patch:
        if stop == "rows":
            commits = []
            patch.setattr(purge, "delete", lambda table: commits.append(table) or pytest.fail("the rows' transaction"))
        else:
            def in_use(path, **kwargs):
                if path.parent.name == stop:
                    (path / "inner" / "file").unlink()  # Part of the folder is gone already.
                    raise PermissionError("in use")
                return remove(path, **kwargs)
            remove = shutil.rmtree
            patch.setattr(worker.shutil, "rmtree", in_use)
        with pytest.raises((PermissionError, pytest.fail.Exception)):
            cleanup(store)
    # Closed for every request, and still known: its title and all its rows name what is left.
    row = store.one(workspaces, id=wid)
    assert row["deleted"] and row["title"] and rows_of(store, wid) == {table.name for table in WORKSPACE_TABLES}
    cleanup(store)
    assert_purged(store, wid, paths)
    assert cleanup(store) == {"workspaces_removed": 0}
    # Its neighbour is alive.
    assert rows_of(store, neighbour) == {table.name for table in WORKSPACE_TABLES}
    assert all((path / "inner" / "file").exists() for path in kept) and store.one(workspaces, id=neighbour)["title"]


@pytest.mark.parametrize("error", [PermissionError("in use"), ValueError("invalid_storage_path")])
def test_one_workspace_that_cannot_be_deleted_does_not_keep_the_others(tmp_path, monkeypatch, error):
    store = Store(tmp_path)
    first, _ = ended_workspace(store)
    second, paths = ended_workspace(store, deleted=True)
    with store.transaction() as conn:
        for name, expires, revoked in (("ended", 1.0, False), ("revoked", 1e12, True), ("live", 1e12, False)):
            conn.execute(sessions.insert().values(digest=name, owner="owner", expires=expires, revoked=revoked))
    remove = shutil.rmtree
    with monkeypatch.context() as patch:
        patch.setattr(worker.shutil, "rmtree", lambda path, **kwargs: remove(path, **kwargs) if path.name != first else (
            _ for _ in ()).throw(error))
        with pytest.raises(type(error)):
            cleanup(store)
    assert_purged(store, second, paths)
    assert rows_of(store, first) and [row["digest"] for row in store.rows(sessions)] == ["live"]
    assert cleanup(store) == {"workspaces_removed": 1}


def test_a_live_workspace_or_one_with_a_running_job_is_not_purged(tmp_path):
    store = Store(tmp_path)
    live, folders = ended_workspace(store, expires=time.time() + 3600)
    running, _ = ended_workspace(store)
    with store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.workspace_id == running).values(
            state="running", lease="lease", lease_until=time.time() + 60))
    # Asked for by name too: a request may have kept the workspace after cleanup listed it.
    assert not purge_workspace(store, live) and not purge_workspace(store, running) and not purge_workspace(store, uid())
    assert cleanup(store) == {"workspaces_removed": 0}
    for wid in (live, running):
        row = store.one(workspaces, id=wid)
        assert row["title"] and not row["deleted"] and rows_of(store, wid)
        assert (store.safe_path("workspaces", wid) / "inner" / "file").exists()
    assert all(path.exists() for path in folders)
    with store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.workspace_id == running).values(lease_until=0))
    assert cleanup(store) == {"workspaces_removed": 1}


def test_two_cleanups_and_an_attempt_at_the_same_time_leave_nothing(tmp_path, monkeypatch):
    """Two workers can run by accident, and an attempt can be recorded while its workspace is being purged."""
    store = Store(tmp_path)
    remove = shutil.rmtree

    def during(act):
        def first_act(path, **kwargs):
            monkeypatch.setattr(worker.shutil, "rmtree", remove)
            act()
            remove(path, **kwargs)
        monkeypatch.setattr(worker.shutil, "rmtree", first_act)

    wid, paths = ended_workspace(store)
    during(lambda: cleanup(Store(tmp_path)))
    cleanup(store)
    assert_purged(store, wid, paths)

    wid, paths = ended_workspace(store)
    late = store.safe_path("runs", uid())

    def record():
        with store.transaction() as conn:
            conn.execute(attempts.insert().values(id=late.name, workspace_id=wid, job_id="late", created=1.0))
        late.mkdir()

    during(record)
    cleanup(store)
    assert late.exists() and rows_of(store, wid) and store.one(workspaces, id=wid)["title"]
    cleanup(store)
    assert_purged(store, wid, [*paths, late])


def test_an_upload_that_ends_after_the_purge_leaves_nothing(tmp_path, monkeypatch):
    """The browser still sends an image when the workspace is deleted in another tab and purged."""
    client, app, _ = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", json={"title": "late upload"}, headers=HEADERS).json()["id"]
    other = client.post("/v1/workspaces", json={"title": "alive"}, headers=HEADERS).json()["id"]
    assert make_field(client, wid).status_code == make_field(client, other).status_code == 201

    def purged_first():
        monkeypatch.setattr(registration, "uid", uid)
        assert client.delete(f"/v1/workspaces/{wid}", headers=HEADERS).status_code == 200
        assert cleanup(store) == {"workspaces_removed": 1}
        return uid()

    monkeypatch.setattr(registration, "uid", purged_first)
    late = make_field(client, wid)
    assert (late.status_code, late.json()["detail"]) == (404, "workspace_not_found")
    folder = store.safe_path("workspaces", wid)
    assert folder.exists() and rows_of(store, wid) == set()
    # A request that had passed its check can leave a row in the same way, and an attempt its folder.
    run = store.safe_path("runs", uid())
    run.mkdir(parents=True)
    with store.transaction() as conn:
        conn.execute(attempts.insert().values(id=run.name, workspace_id=wid, job_id="late", created=1.0))
        conn.execute(update(workspaces).where(workspaces.c.id == other).values(title=""))
    cleanup(store)
    assert folder.exists()  # Looked for once a minute.
    store._scratch_recovery_after = 0
    cleanup(store)
    assert_purged(store, wid, [folder, run])
    # A workspace that is alive is not purged, even with an empty title.
    assert len(list(store.safe_path("workspaces", other, "fields").iterdir())) == 1 and rows_of(store, other) == {"fields"}


def test_a_cleanup_with_nothing_to_do_takes_no_write_lock(tmp_path, monkeypatch):
    store = Store(tmp_path)
    ended_workspace(store)
    ended_workspace(store, expires=1e12)
    cleanup(store)
    monkeypatch.setattr(store, "transaction", lambda: pytest.fail("a write transaction"))
    store._scratch_recovery_after = 0
    assert cleanup(store) == {"workspaces_removed": 0}


@pytest.mark.sqlite_only
def test_versioned_migration_upgrades_existing_bootstrap_and_is_idempotent(tmp_path):
    import sqlite3

    tmp_path.mkdir(exist_ok=True)
    with sqlite3.connect(tmp_path / "cytellect.sqlite") as connection:
        connection.execute(
            "CREATE TABLE revisions (id VARCHAR PRIMARY KEY, workspace_id VARCHAR NOT NULL, parent_id VARCHAR, config JSON NOT NULL, state VARCHAR NOT NULL, reviewed BOOLEAN NOT NULL, result_dir VARCHAR, created FLOAT NOT NULL)"
        )
    first = Store(tmp_path)
    second = Store(tmp_path)
    with second.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == schema_head()
        assert {"workspace_id", "version", "entries"}.issubset({r[1] for r in connection.exec_driver_sql("PRAGMA table_info(workspace_selections)")})
        assert "review_record" in {r[1] for r in connection.exec_driver_sql("PRAGMA table_info(revisions)")}
        assert {"workspace_id", "cache_key", "request_id", "state", "proposal"}.issubset(
            {r[1] for r in connection.exec_driver_sql("PRAGMA table_info(proposal_drafts)")})
    first.engine.dispose()
    second.engine.dispose()
