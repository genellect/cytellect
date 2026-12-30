"""When the list of workspaces says that each was last worked in, from what is saved already (Store.last_used)."""
import re
import time

import pytest
from cytellect_api.app import create_app
from cytellect_api.config import Settings
from cytellect_api.db import imports, jobs, revisions, uid, workspace_analysis_runs, workspaces
from fastapi.testclient import TestClient
from sqlalchemy import event, update

HOUR, KEPT = 3600, 30 * 86400
HEADERS = {"origin": "http://localhost", "x-cytellect-request": "1"}


def joined(app):
    client = TestClient(app)
    assert client.post("/v1/invitations/redeem", json={"token": app.state.store.invite()}, headers=HEADERS).is_success
    return client


def service(tmp_path, mode="ttl"):
    app = create_app(Settings(tmp_path, app_origin="http://localhost", secure_cookies=False, retention_seconds=KEPT, workspace_retention_mode=mode))
    return joined(app), app


def made(client, title):
    return client.post("/v1/workspaces", json={"title": title}, headers=HEADERS).json()["id"]


def listed(client):
    return {row["title"]: row["updated"] for row in client.get("/v1/workspaces").json()}


def place(store, wid, ago, *, kept=KEPT):
    """The workspace as it was made and last changed `ago` seconds ago."""
    then = time.time() - ago
    with store.transaction() as conn:
        conn.execute(update(workspaces).where(workspaces.c.id == wid).values(created=then, expires=then + kept))
    return then


def test_the_newest_of_what_a_workspace_holds_is_when_it_was_last_used(tmp_path):
    client, app = service(tmp_path)
    store, titles = app.state.store, ["untouched", "job", "revision", "run", "import"]
    ids = {title: made(client, title) for title in titles}
    first = {title: place(store, wid, 100 * HOUR) for title, wid in ids.items()}
    recent, before = time.time() - HOUR, time.time() - 50 * HOUR
    with store.transaction() as conn:
        for created in (recent, before):  # The newest counts, in whatever order they were written.
            conn.execute(jobs.insert().values(id=uid(), workspace_id=ids["job"], revision_id="r", kind="statistics", state="succeeded", payload={}, created=created))
            conn.execute(revisions.insert().values(id=uid(), workspace_id=ids["revision"], config={}, state="draft", created=created))
        conn.execute(workspace_analysis_runs.insert().values(
            id=uid(), workspace_id=ids["run"], request_id="a", request_fingerprint="a", spec_version=1, spec_snapshot={}, selection_snapshot={},
            assignments_snapshot={}, target="nuclei", state="adopted", steps=[], created=before, updated=recent))
        given = {"id": uid(), "workspace_id": ids["import"], "client_import_id": "a", "created": recent}
        conn.execute(imports.insert().values({
            column.name: given.get(column.name, {"JSON": [], "FLOAT": recent, "INTEGER": 0, "BIGINT": 0, "BOOLEAN": False}.get(str(column.type), "x"))
            for column in imports.columns if column.name in given or not column.nullable}))
    assert listed(client) == pytest.approx({"untouched": first["untouched"], **dict.fromkeys(titles[1:], recent)}, abs=0.01)


def test_a_saved_setting_counts_where_workspaces_expire(tmp_path):
    client, app = service(tmp_path)
    wid = made(client, "saved")
    then = place(app.state.store, wid, 100 * HOUR)
    assert listed(client)["saved"] == pytest.approx(then, abs=0.01)
    spec = {"version": 0, "spec": {"channel_assignment_version": 0, "target": "cell"}}
    assert client.put(f"/v1/workspaces/{wid}/analysis-spec", json=spec, headers=HEADERS).is_success
    assert listed(client)["saved"] == pytest.approx(time.time(), abs=30)
    # Kept for longer when it was saved: its end tells nothing then, and nothing is said of the future.
    then = place(app.state.store, wid, 100 * HOUR, kept=KEPT + 200 * HOUR)
    assert listed(client)["saved"] == pytest.approx(then, abs=0.01)


def test_a_workspace_that_is_kept_has_its_time_too(tmp_path):
    client, app = service(tmp_path, "manual")
    then = place(app.state.store, made(client, "kept"), 100 * HOUR)
    assert listed(client)["kept"] == pytest.approx(then, abs=0.01)


def test_the_list_takes_the_same_statements_for_any_number_and_shows_nobody_elses(tmp_path):
    client, app = service(tmp_path)
    seen = []
    event.listen(app.state.store.engine, "before_cursor_execute",
                 lambda _conn, _cursor, statement, *_: seen.append(statement) if re.match(r"\s*(SELECT|WITH)", statement) else None)
    counts = []
    for number in (1, 20):
        for index in range(number):
            made(client, f"{number}-{index}")
        seen.clear()
        assert client.get("/v1/workspaces").is_success
        counts.append(len(seen))
    assert counts[0] == counts[1]
    assert listed(joined(app)) == {}
    # Of a single one it says nothing yet.
    assert client.get(f"/v1/workspaces/{made(client, 'one')}").json()["updated"] is None
