"""How many SQL statements one action takes, whatever the number of images (cloud migration plan, unit K15): a database on
another computer answers each of them after a round trip. Images are 合成の 12×12 画像 without outlines; no detector runs."""
import re

from cytellect_api import db
from cytellect_api.db import fields, jobs, rows_by_id
from cytellect_api.outcomes import attempt_outcome
from cytellect_api.workspace_runs import RUN_STEPS_PER_WORKSPACE, advance_workspace_runs
from cytellect_worker.regions import run_region_analysis
from sqlalchemy import event
from test_api_worker import HEADERS, authenticated
from test_region_api import make_field

# The table of K15, and the run that is under way ("current"). Queueing takes three for each step that enters the queue: a
# job, a revision and the deadline of the workspace.
LIMITS = {"fields": 6, "run": 6, "runs": 6, "current": 8, "start": 16, "accept": 20, "selection": 20, "cohort": 25,
          "unchanged": 8, "one finished": 15, "queueing": 15 + 3 * RUN_STEPS_PER_WORKSPACE}


def finish_next(store, settings):
    """The worker's part: the analysis, and its end with what the run asks about it."""
    job = store.claim()
    output = store.safe_path("results", job["id"])
    run_region_analysis(store, settings, job, output)
    assert store.finish(job, store.relative_path(output), outcome=attempt_outcome(job, output))


def counts(root, images):
    client, app, settings = authenticated(root)
    store, seen, taken = app.state.store, [], {}
    event.listen(store.engine, "before_cursor_execute",
                 lambda _conn, _cursor, statement, *_: seen.append(statement) if re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE|WITH)", statement) else None)

    def counted(name, action):
        seen.clear()
        answer = action()
        taken[name] = len(seen)
        return answer

    def posted(name, path, body):
        answer = counted(name, lambda: client.post(path, headers=HEADERS, json=body))
        assert answer.is_success, answer.text
        return answer.json()

    base = f"/v1/workspaces/{client.post('/v1/workspaces', headers=HEADERS, json={'title': 'counts'}).json()['id']}"
    ids = [make_field(client, base.rsplit("/", 1)[1], labels=False).json()["id"] for _ in range(images)]
    client.put(f"{base}/analysis-spec", headers=HEADERS, json={"version": 0, "spec": {
        "channel_assignment_version": 0, "target": "cell", "settings": {"background": "raw"},
        "measurement": {"version": "1.1.0", "mode": "raw_intensity"}}})
    run = posted("start", f"{base}/runs", {"request_id": "a", "spec_version": 1, "target": "cell", "field_ids": ids})
    counted("queueing", lambda: advance_workspace_runs(store, settings))
    assert len(store.rows(jobs, state="queued")) == RUN_STEPS_PER_WORKSPACE
    counted("unchanged", lambda: advance_workspace_runs(store, settings))
    for _ in range(images):
        finish_next(store, settings)
        # The last pass takes the end of one analysis, and of the run; those before may queue the next step too.
        counted("one finished", lambda: advance_workspace_runs(store, settings))
    path = f"{base}/runs/{run['id']}"
    for name, address in (("fields", f"{base}/region-fields"), ("run", path), ("runs", f"{base}/runs"), ("current", f"{base}/runs/current")):
        assert counted(name, lambda address=address: client.get(address)).is_success
    posted("accept", f"{path}/accept", {})
    current = client.get(f"{base}/selection").json()
    selection = posted("selection", f"{base}/selection", {"version": current["version"], "entries": [
        {**entry, "exclusion_reason": None} for entry in current["entries"]]})
    entries = {entry["field_id"]: entry["revision_id"] or entry["target_revisions"]["cell"] for entry in selection["entries"]}
    recorded = {field["id"]: field["metadata"] for field in client.get(f"{base}/region-fields").json()}
    posted("cohort", f"{base}/region-cohorts", {
        "sources": [{"field_id": fid, "revision_id": entries[fid]} for fid in ids],
        "metadata": {fid: {**recorded[fid], "condition": "ab"[index % 2]} for index, fid in enumerate(ids)},
        "workspace_selection": selection, "expected_active_revision_id": client.get(base).json()["active_revision"]})
    return taken


def test_an_action_takes_as_many_statements_for_few_images_as_for_many(tmp_path):
    # Both more than one pass queues, so that the same is left to do.
    few, many = counts(tmp_path / "few", RUN_STEPS_PER_WORKSPACE + 1), counts(tmp_path / "many", 2 * RUN_STEPS_PER_WORKSPACE)
    assert many == few
    over = {name: taken for name, taken in many.items() if taken > LIMITS[name]}
    assert not over, f"more statements than K15 allows: {over}"


def test_a_run_on_a_stain_proposed_for_each_image_asks_for_all_images_at_once(tmp_path):
    client, app, _ = authenticated(tmp_path)
    taken = []
    for images in (3, 6):
        base = f"/v1/workspaces/{client.post('/v1/workspaces', headers=HEADERS, json={'title': 'proposed'}).json()['id']}"
        ids = [make_field(client, base.rsplit("/", 1)[1], labels=False).json()["id"] for _ in range(images)]
        client.put(f"{base}/analysis-spec", headers=HEADERS, json={"version": 0, "spec": {"channel_assignment_version": 0, "target": "nuclei"}})
        seen: list[str] = []
        event.listen(app.state.store.engine, "before_cursor_execute", lambda _c, _cur, statement, *_, seen=seen: seen.append(statement))
        started = client.post(f"{base}/runs", headers=HEADERS, json={
            "request_id": "a", "spec_version": 1, "target": "nuclei", "purpose": "preview", "field_ids": ids,
            "nuclear_channels": dict.fromkeys(ids, "actin")})
        assert started.status_code == 202, started.text
        assert [step["nuclear_channel"] for step in started.json()["steps"]] == ["actin"] * images
        taken.append(len(seen))
    assert taken[0] == taken[1]


def test_more_ids_than_one_statement_takes_are_asked_for_in_parts(tmp_path, monkeypatch):
    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "parts"}).json()["id"]
    ids = [make_field(client, wid, labels=False).json()["id"] for _ in range(5)]
    monkeypatch.setattr(db, "IDS_AT_ONCE", 2)
    asked = []
    event.listen(app.state.store.engine, "before_cursor_execute", lambda _c, _cur, _statement, parameters, *_: asked.append(len(parameters)) if parameters else None)
    with app.state.store.read() as conn:
        found = rows_by_id(conn, fields, [*reversed(ids), "missing", ids[0]])
    # In the order they were asked for, whatever order the database finds them in.
    assert list(found) == ids[::-1] and asked == [2, 2, 2]
