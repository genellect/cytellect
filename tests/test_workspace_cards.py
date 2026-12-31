"""What the list of analyses reads of several of them at once (cytellect_api/workspace_cards.py)."""
import re

import pytest
from cytellect_api.db import (
    attempts,
    fields,
    imports,
    jobs,
    uid,
    workspace_analysis_runs,
    workspace_analysis_specs,
)
from cytellect_api.workspace_cards import arrangement
from sqlalchemy import event, update
from test_last_used import HEADERS, HOUR, joined, made, place, service


def cards(client, **asked):
    answer = client.get("/v1/workspace-cards", params=asked)
    assert answer.status_code == 200, answer.text
    return answer.json()


def row(table, **given):
    """A row with nothing in the columns that this file says nothing of."""
    return {column.name: given.get(column.name, {"JSON": {}, "FLOAT": 1.0, "INTEGER": 0, "BIGINT": 0, "BOOLEAN": False}.get(str(column.type), "x"))
            for column in table.columns if column.name in given or not column.nullable}


def filled(store, wid, images=2, made_jobs=(), run=None, receiving=None):
    names = [uid() for _ in range(images)]
    with store.transaction() as conn:
        for fid in names:
            conn.execute(fields.insert().values(row(fields, id=fid, workspace_id=wid, image_info={"kind": "region-2d"})))
        for kind, state, created in made_jobs:
            conn.execute(jobs.insert().values(row(jobs, id=f"{wid} {kind} {state} {created}", workspace_id=wid, kind=kind, state=state, created=created)))
        if run:
            conn.execute(workspace_analysis_runs.insert().values(row(
                workspace_analysis_runs, id=uid(), workspace_id=wid, target="nuclei", state=run, selection_snapshot={"version": 0, "entries": []},
                assignments_snapshot={"version": 0, "assignments": [], "overrides": {}},
                steps=[{"field_id": fid, "target": "nuclei", "state": "running", "job_id": None, "revision_id": None} for fid in names])))
        if receiving is not None:
            conn.execute(imports.insert().values(row(imports, id=uid(), workspace_id=wid, receiving=receiving, files=[])))
    return names


def test_the_last_used_come_first_and_hold_the_newest_job_of_each_kind_and_state(tmp_path):
    client, app = service(tmp_path)
    store, ids = app.state.store, {name: made(client, name) for name in ("old", "drawn", "empty")}
    for ago, wid in enumerate((ids["drawn"], ids["empty"], ids["old"])):
        place(store, wid, (ago + 1) * HOUR)
    filled(store, ids["drawn"], 3, [("analysis", "succeeded", 5.0), ("analysis", "succeeded", 6.0), ("statistics", "succeeded", 7.0), ("statistics", "failed", 8.0)])
    filled(store, ids["empty"], 0, receiving=True)
    drawn, empty = cards(client, newest=2)
    assert (drawn["id"], drawn["images"], drawn["run"], drawn["receiving"]) == (ids["drawn"], 3, None, False)
    assert [(job["kind"], job["state"], job["created"]) for job in drawn["jobs"]] == [("analysis", "succeeded", 6.0), ("statistics", "succeeded", 7.0), ("statistics", "failed", 8.0)]
    assert empty == {"id": ids["empty"], "groups": [], "runs": 0, "animals": False, "images": 0, "jobs": [], "run": None, "receiving": True, "figure": None}
    assert [card["images"] for card in cards(client, ids=ids["old"])] == [0]
    assert [card["id"] for card in cards(client)] == [ids["drawn"], ids["empty"], ids["old"]]


def test_the_run_is_that_of_the_analysis_screen_where_the_jobs_do_not_say_enough(tmp_path):
    client, app = service(tmp_path)
    own = [("analysis", "succeeded", 5.0), ("statistics", "succeeded", 7.0)]
    told = {"no figure": own[:1], "under way": [*own, ("analysis", "queued", 8.0)], "failed since": [*own, ("analysis", "failed", 8.0)],
            "drawn": own, "failed before": [("analysis", "failed", 5.0), own[1]], "stopped since": [*own, ("analysis", "cancelled", 8.0)]}
    for name, made_jobs in told.items():
        wid = made(client, name)
        filled(app.state.store, wid, made_jobs=made_jobs, run="running")
        [card] = cards(client, ids=wid)
        current = client.get(f"/v1/workspaces/{wid}/runs/current").json()
        assert current["state"] == "running" and len(current["steps"]) == 2
        assert card["run"] == (None if name in ("drawn", "failed before", "stopped since") else {
            "state": "running", "steps": [{"field_id": step["field_id"], "target": "nuclei", "state": "running", "waiting": None} for step in current["steps"]]}), name


def test_a_card_says_whether_its_newest_drawing_has_a_figure(tmp_path):
    client, app = service(tmp_path)
    store, one = app.state.store, {"figure.svg": {"key": "k", "bytes": 1}}
    for name, (before, last, said) in {"one page": ({}, one, True), "several pages": (one, {"figure-001.svg": {"key": "k"}}, False),
                                       "nobody knows": (one, None, None)}.items():
        wid = made(client, name)
        filled(store, wid, made_jobs=[("statistics", "succeeded", 1.0), ("figure-render", "succeeded", 2.0)])
        with store.transaction() as conn:
            for kind, created, outputs in (("statistics", 1.0, before), ("figure-render", 2.0, last)):
                jid, attempt = f"{wid} {kind} succeeded {created}", uid()
                conn.execute(attempts.insert().values(row(attempts, id=attempt, workspace_id=wid, job_id=jid, outputs=outputs)))
                conn.execute(update(jobs).where(jobs.c.id == jid).values(lease=attempt))
        assert [card["figure"] for card in cards(client, ids=wid)] == [said], name


def test_what_is_gone_or_anothers_is_left_out_and_alone_is_not_found(tmp_path):
    client, app = service(tmp_path)
    stranger = joined(app)
    mine, gone, theirs = made(client, "mine"), made(client, "gone"), made(stranger, "theirs")
    assert client.delete(f"/v1/workspaces/{gone}", headers=HEADERS).is_success
    assert [card["id"] for card in cards(client, ids=[gone, theirs, uid(), mine, mine])] == [mine]
    for one in (gone, theirs, uid()):
        answer = client.get("/v1/workspace-cards", params={"ids": one})
        assert (answer.status_code, answer.json()) == (404, {"detail": "workspace_not_found"})
    assert [card["id"] for card in cards(client)] == [mine] and [card["id"] for card in cards(stranger)] == [theirs]
    for asked in ({"ids": [mine] * 25}, {"newest": 25}, {"newest": 0}):
        assert client.get("/v1/workspace-cards", params=asked).status_code == 422


def test_the_cards_take_the_same_statements_for_any_number(tmp_path):
    client, app = service(tmp_path)
    seen, counts = [], []
    event.listen(app.state.store.engine, "before_cursor_execute",
                 lambda _conn, _cursor, statement, *_: seen.append(statement) if re.match(r"\s*(SELECT|WITH)", statement) else None)
    for number in (1, 20):
        for index in range(number):
            filled(app.state.store, made(client, f"{number}-{index}"), made_jobs=[("statistics", "succeeded", 1.0)])
        seen.clear()
        assert len(cards(client, newest=24)) == min(24, 1 if not counts else 21)
        counts.append(len(seen))
    assert counts[0] == counts[1] <= 8


@pytest.mark.parametrize(("spec", "said"), [
    (None, ([], 0, False)),
    ({"experiment": None, "statistics": None}, ([], 0, False)),
    # The groups that hold images, in the order of the design; the image of which nothing is known counts nowhere.
    ({"experiment": {"groups": [{"id": "1", "label": "DMSO"}, {"id": "2", "label": "none"}, {"id": "3", "label": "10 uM"}],
                     "fields": {"f": {"group_id": "3", "run_id": "r"}, "g": {"group_id": "1", "run_id": "r"}}}}, (["DMSO", "10 uM"], 1, False)),
    ({"experiment": {"version": "2.0.0", "unit": "animal", "groups": [{"id": "r", "label": "右"}, {"id": "l", "label": "左"}],
                     "fields": {"a": {"group_id": "r", "unit_id": "1"}, "b": {"group_id": "l", "unit_id": "1"}, "c": {"group_id": "l", "unit_id": "2"},
                                "d": {"group_id": None, "unit_id": None}}}}, (["右", "左"], 2, True)),
    # Named in 「統計」, in the order that was chosen there; a run may have a name of its own in each group.
    ({"statistics": {"conditions": ["DMSO", "1 uM"], "field_metadata": {
        str(at): {"condition": group, "experimental_unit": unit} for at, (group, unit) in enumerate([
            ("10 uM", "0512 · 10 uM"), ("10 uM", "0519 · 10 uM"), ("1 uM", "0512 · 1 uM"), ("DMSO", "0512 · DMSO"), ("DMSO", "0512 · DMSO"), (None, None)])}}},
     (["DMSO", "1 uM", "10 uM"], 2, False)),
])
def test_the_groups_are_those_that_hold_images(tmp_path, spec, said):
    assert arrangement(spec) == said
    client, app = service(tmp_path)
    wid = made(client, "w")
    with app.state.store.transaction() as conn:
        conn.execute(workspace_analysis_specs.insert().values(workspace_id=wid, version=1, spec=spec or {}))
    [card] = cards(client, ids=wid)
    assert (card["groups"], card["runs"], card["animals"]) == said
