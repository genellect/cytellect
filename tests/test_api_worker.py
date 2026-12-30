import os
import time
from dataclasses import replace

import pytest
from cytellect_api.app import create_app
from cytellect_api.config import Settings
from cytellect_api.db import jobs
from cytellect_worker.main import cleanup, process_one
from fastapi.testclient import TestClient
from first_release import CORNER, GFP, public_wells

HEADERS = {"origin": "http://test", "x-cytellect-request": "1"}


def authenticated(tmp_path):
    settings = Settings(tmp_path, app_origin="http://test", secure_cookies=False)
    app = create_app(settings)
    client = TestClient(app)
    token = app.state.store.invite()
    response = client.post("/v1/invitations/redeem", json={"token": token}, headers=HEADERS)
    assert response.status_code == 200
    return client, app, settings


def test_mutation_requires_origin_and_csrf(tmp_path):
    client, _, _ = authenticated(tmp_path)
    assert client.post("/v1/workspaces", json={"title": "x"}).status_code == 403
    assert client.post("/v1/workspaces", json={"title": "x"}, headers={"origin": "http://evil"}).status_code == 403
    assert client.post("/v1/workspaces", json={"title": "x"}, headers=HEADERS).status_code == 201


def test_ownership_is_enforced_without_leaking_existence(tmp_path):
    first, app, _ = authenticated(tmp_path)
    workspace = first.post("/v1/workspaces", json={"title": "owner"}, headers=HEADERS).json()
    second = TestClient(app)
    token = app.state.store.invite()
    assert second.post("/v1/invitations/redeem", json={"token": token}, headers=HEADERS).status_code == 200
    assert second.get(f"/v1/workspaces/{workspace['id']}").status_code == 404


def analysed_wells(tmp_path, fiji, *wells):
    """Real wells, sent, analysed by the worker's own child process, and read again as the screen does."""
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", json={"title": "wells"}, headers=HEADERS).json()["id"]
    ids = public_wells(client, wid, wells)
    queued = client.post(f"/v1/workspaces/{wid}/analyses", headers=HEADERS,
                         json={"recipe": GFP, "backgrounds": dict.fromkeys(ids, CORNER)})
    assert queued.status_code == 202
    assert process_one(app.state.store, replace(settings, fiji_executable=fiji))
    assert app.state.store.one(jobs, id=queued.json()["job_id"])["state"] == "succeeded"
    revision_id = queued.json()["revision_id"]
    assert client.get(f"/v1/revisions/{revision_id}").json()["state"] == "succeeded"
    return ids, client.get(f"/v1/revisions/{revision_id}/measurements").json()


@pytest.mark.fiji
def test_analysis_worker_vertical_slice(tmp_path):
    fiji = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not fiji:
        pytest.skip("Real Fiji runtime not configured; this check has NOT passed")
    ids, report = analysed_wells(tmp_path, fiji, "A12")
    assert report["field_failures"] == []
    # As many as fixtures/public/baseline holds of this well.
    assert [row["field_id"] for row in report["cells"]] == ids * 225


def test_without_fiji_every_field_says_so_and_none_gets_an_outline(tmp_path):
    ids, report = analysed_wells(tmp_path, "", "A01", "A06")
    assert report["field_failures"] == [
        {"field_id": fid, "reason": "fiji_not_configured", "category": "ValueError"} for fid in ids]
    assert report["cells"] == []


def test_cleanup_revokes_expired_workspace_files(tmp_path):
    client, app, _ = authenticated(tmp_path)
    workspace = client.post("/v1/workspaces", json={"title": "expired"}, headers=HEADERS).json()
    from cytellect_api.db import workspace_selections
    assert client.post(f"/v1/workspaces/{workspace['id']}/selection", headers=HEADERS,
                       json={"version": 0, "entries": []}).status_code == 200
    folder = app.state.store.safe_path("workspaces", workspace["id"])
    folder.mkdir(parents=True)
    with app.state.store.transaction() as conn:
        from cytellect_api.db import workspaces
        from sqlalchemy import update
        conn.execute(update(workspaces).where(workspaces.c.id == workspace["id"]).values(expires=time.time() - 1))
    assert client.get(f"/v1/workspaces/{workspace['id']}").status_code == 404
    assert cleanup(app.state.store) == {"workspaces_removed": 1}
    assert not folder.exists()
    assert not app.state.store.rows(workspace_selections, workspace_id=workspace["id"])
