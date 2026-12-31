"""The order of rows is written in every read (DB-06), and an update of the database changes nothing that was saved.

A database returns rows without an order as it finds them: PostgreSQL moves a row that is written, and a new index can change
the order in SQLite as well. The images are registered public ones (BBBC013, and those of the public demo)."""

import ast
import contextlib
import hashlib
import io
import json
import sqlite3
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from cytellect_analysis.proposal_contracts import PROPOSAL_PROMPT_VERSION
from cytellect_analysis.region_contracts import RegionAnalysisRequest
from cytellect_api.app import create_app
from cytellect_api.config import Settings
from cytellect_api.db import (
    FIELD_SNAPSHOT,
    Store,
    add_job,
    attempts,
    direct_jobs_waiting,
    field_snapshot,
    fields,
    imports,
    jobs,
    meta,
    migrations,
    next_position,
    replaced_fields,
    revisions,
    schema_head,
    tables,
    uid,
    workspace_analysis_runs,
    workspaces,
)
from cytellect_api.proposals import _source_stamp
from cytellect_api.region_enqueue import enqueue_region
from fastapi.testclient import TestClient
from older_database import older_database
from sqlalchemy import Float, Integer, String, func, inspect, select, update
from test_api_optional_channels import metadata, tif_bytes
from test_api_worker import HEADERS, authenticated
from test_concurrent_actions import IMAGES, upload
from test_csv import content
from test_proposal_intent import answer
from test_proposals import FakeResponse, configured

ROOT = Path(__file__).resolve().parents[1]
# The columns that only the Web service fills (cloud/files.py, cloud/job_queue.py).
WEB_SERVICE = (fields.c.storage, tables.c.storage, attempts.c.outputs, attempts.c.worker, *(jobs.c[name] for name in (
    "lab_id", "pool", "stage", "images", "run_seconds", "run_created", "run_field", "run_step", "dispatches", "handed", "started", "call_id", "version", "waiting")))
SEED = ROOT / "apps/web/public/showcase/seed.zip"


def workspace(client):
    return client.post("/v1/workspaces", json={"title": "order"}, headers=HEADERS).json()["id"]


def test_images_stay_in_the_order_they_were_registered(tmp_path):
    """DB-06: the pixel size of the first and the third image is changed."""
    client, app, _ = authenticated(tmp_path)
    client.headers.update(HEADERS)
    store, wid = app.state.store, workspace(client)
    images = [upload(client, wid, image).json()["id"] for image in IMAGES[:5]]
    listed = f"/v1/workspaces/{wid}/region-fields"
    selection = f"/v1/workspaces/{wid}/selection"

    def orders():
        return [[row["id"] for row in client.get(listed).json()],
                [entry["field_id"] for entry in client.get(selection).json()["entries"]],
                [row["id"] for row in store.rows(fields, workspace_id=wid)]]

    assert orders() == [images] * 3
    for changed in (images[0], images[2]):
        client.put(f"{listed}/{changed}/calibration", json={"pixel_size_x_um": 0.5, "pixel_size_y_um": 0.5}).raise_for_status()
        assert orders() == [images] * 3
    # A saved selection gets the images that were added since: at its end, in the same order.
    client.post(selection, json=client.get(selection).json()).raise_for_status()
    images += [upload(client, wid, image).json()["id"] for image in (IMAGES[5], IMAGES[0])]
    client.put(f"{listed}/{images[5]}/calibration", json={"pixel_size_x_um": 0.5, "pixel_size_y_um": 0.5}).raise_for_status()
    assert orders() == [images] * 3


def test_every_way_to_register_images_numbers_them_and_an_analysis_keeps_the_same_columns(tmp_path):
    client, app, _ = authenticated(tmp_path)
    client.headers.update(HEADERS)
    store = app.state.store

    def send(wid, route, **request):
        response = client.post(f"/v1/workspaces/{wid}/{route}", **request)
        assert response.is_success, response.text
        return response.json()

    def numbered(wid, made):
        return [(row["id"], row["position"]) for row in store.rows(fields, workspace_id=wid)] == [
            (fid, position) for position, fid in enumerate(made)]

    regions, planes = workspace(client), np.stack([tifffile.imread(io.BytesIO(image)) for image in IMAGES[:2]])
    made = [upload(client, regions, IMAGES[0]).json()["id"]]
    made.append(send(regions, "region-fields/ome", files={"ome": ("image.ome.tif", tif_bytes(planes, ome=True), "image/tiff")})["id"])
    made.append(upload(client, regions, IMAGES[1]).json()["id"])
    assert numbered(regions, made)

    nuclei, files = workspace(client), {role: (f"{role}.tif", image, "image/tiff") for role, image in zip(("dapi", "gfp"), IMAGES)}
    made = [send(nuclei, "fields", data={"metadata": json.dumps(metadata())}, files=files)["id"] for _ in range(4)]
    assert numbered(nuclei, made)
    square = {"polygon": [[0, 0], [15, 0], [15, 15], [0, 15]], "confirmed": True}
    analysis = send(nuclei, "analyses", json={"field_ids": made[:2], "recipe": {"id": "gfp-nuclear-2d"}, "backgrounds": {fid: square for fid in made[:2]}})
    kept = store.one(revisions, id=analysis["revision_id"])["config"]["field_snapshot"]
    assert list(kept) == made[:2] and all(set(copy) == FIELD_SNAPSHOT for copy in kept.values())


def test_other_rows_stay_in_the_order_they_were_made(tmp_path):
    """Jobs whose state changes, and runs: without an order, SQLite lists these by their request_id, the index it uses."""
    store = Store(tmp_path)
    names = [uid() for _ in range(4)]

    def listed():
        return [[row["id"] for row in store.rows(jobs, revision_id="r", kind="analysis")],
                [row["id"] for row in store.rows(workspace_analysis_runs, workspace_id="w")]]

    with store.transaction() as conn:
        for index, name in enumerate(names):
            conn.execute(jobs.insert().values(id=name, workspace_id="w", revision_id="r", kind="analysis", state="failed",
                                              payload={}, created=float(index), attempts=1))
            conn.execute(workspace_analysis_runs.insert().values(
                id=name, workspace_id="w", request_id=str(9 - index), request_fingerprint="f", spec_version=1, spec_snapshot={}, selection_snapshot=[],
                assignments_snapshot={}, target="nuclei", state="queued", steps=[], created=float(index), updated=0.0))
    for name in names[:3]:
        with store.transaction() as conn:
            conn.execute(update(jobs).where(jobs.c.id == name).values(state="cancelled"))
            conn.execute(update(workspace_analysis_runs).where(workspace_analysis_runs.c.id == name).values(state="cancelled"))
        assert listed() == [names, names]


def test_the_migrations_make_the_tables_that_the_code_defines(tmp_path):
    """The tables, their columns with types, and the indexes."""
    with Store(tmp_path).read() as conn:
        assert compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), meta) == []


# The migrations as they came into `main`, and from there to the computers of researchers. Only the end of this list changes. A
# database whose number is behind another one is never asked for that one again: its tables would be missing for good.
RELEASED = ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011", "0012", "0013", "0014", "0015", "0016", "0018", "0019", "0020", "0021"]


def test_a_new_migration_comes_after_all_that_were_released():
    chain = [script.revision for script in ScriptDirectory.from_config(migrations()).walk_revisions()][::-1]
    assert chain == RELEASED, "a new migration follows the last one of this list, and is added to its end"


@pytest.mark.sqlite_only
@pytest.mark.parametrize("number", ["0016", "0018", "0019"])
def test_a_data_folder_of_each_released_version_gets_the_tables_of_the_imports(tmp_path, number):
    """With what was saved in it: its images have no import, and an import can be added to them."""
    path = older_database(tmp_path, number)
    with contextlib.closing(sqlite3.connect(path)) as older:
        older.execute("INSERT INTO workspaces (id, owner, title, created, expires, deleted, bytes) VALUES ('w', 'o', 't', 1, 9e9, 0, 5)")
        older.execute("INSERT INTO fields (id, workspace_id, metadata, image_info, synthetic, position) VALUES ('f', 'w', '{}', '{}', 0, 0)")
        older.commit()
    store = Store(tmp_path)
    assert [(row["id"], row["position"], row["import_id"], row["made_of"], row["storage"]) for row in store.rows(fields, workspace_id="w")] == [("f", 0, None, None, None)]
    with store.transaction() as conn:
        conn.execute(imports.insert().values(id="i", workspace_id="w", client_import_id="c", fingerprint="f", created=1.0, files=[], choices={}, progress={}, found={}, seen={}))
        conn.execute(replaced_fields.insert().values(**store.one(fields, id="f"), replaced_by="g", replaced_at=2.0, said={}))
    assert store.one(imports, id="i")["storage"] is None and store.field("f") is not None
    with store.read() as conn:  # the tables of the database are those that the code knows
        for table in (fields, replaced_fields, imports, workspaces):
            assert {column["name"] for column in inspect(conn).get_columns(table.name)} == {column.name for column in table.columns}, table.name


def test_what_the_web_service_writes_beside_a_row_is_in_no_answer_and_no_copy(tmp_path):
    """Where the files are (`storage`, `outputs`), which container worked (`worker`), and what the queue knows of a job, but
    for the reason why it waits, which the screens show. A copy with one column more would make another analysis of the same images,
    and a saved answer of the AI would be asked for and charged again."""
    client, app, settings = authenticated(tmp_path)
    client.headers.update(HEADERS)
    store, wid = app.state.store, workspace(client)
    images = [upload(client, wid, image).json()["id"] for image in IMAGES[:2]]
    client.post(f"/v1/workspaces/{wid}/tables", files={"file": ("table.csv", content(), "text/csv")}).raise_for_status()
    request = {"field_ids": images, "recipe": {"region_set_id": "cell", "label": "Cells", "source": "manual"},
               "measurement": {"version": "1.1.0", "mode": "raw_intensity"}}

    def analysed():
        return store.one(revisions, id=enqueue_region(store, settings, wid, RegionAnalysisRequest.model_validate(request))["revision_id"])["config"]

    first = analysed()
    with store.transaction() as conn:
        conn.execute(attempts.insert().values(id=uid(), workspace_id=wid, job_id=store.rows(jobs, workspace_id=wid)[0]["id"], created=1.0,
                                              outputs=None, worker=None))
        # Nothing of it on a PC, and no `null` of JSON in its place.
        for column in WEB_SERVICE:
            assert conn.execute(select(func.count()).where(column.is_(None))).scalar_one() == conn.execute(select(func.count(column.table.c.id))).scalar_one() > 0

    waiting = []

    def answers():
        found = [client.get(f"/v1/workspaces/{wid}/{route}").json() for route in ("region-fields", "fields", "tables", "jobs", "selection")]
        waiting.append({job.pop("waiting") for job in found[3]})
        return found

    before, stamp = answers(), _source_stamp(store, wid)
    assert [set(row) for row in before[2]] == [{"id", "workspace_id", "metadata", "row_count", "created"}]
    with store.transaction() as conn:
        for column in WEB_SERVICE:
            value = {String: "budget", Integer: 1, Float: 1.0}.get(type(column.type), {
                "ch0.tif": {"key": "labs/…", "codec": "none", "sha256": "0" * 64, "bytes": 1, "stored_bytes": 1}})
            conn.execute(update(column.table).values({column: value}))
    assert answers() == before and _source_stamp(store, wid) == stamp and waiting == [{None}, {"budget"}]
    assert json.dumps(analysed()) == json.dumps(first)


def test_images_that_an_older_version_registered_come_last(tmp_path):
    """After a return to the version before, the Web service's database gets rows without a position."""
    store = Store(tmp_path)

    def add(name, position=None):
        with store.transaction() as conn:
            assert next_position(conn, "other") == 0
            following = next_position(conn, "w")
            conn.execute(fields.insert().values(id=name, workspace_id="w", metadata={}, image_info={}, position=position))
        return following

    assert [add("c", 0), add("a"), add("b"), add("d", 3), add("e", 7), add("f")] == [0, 1, 2, 3, 4, 8]
    assert [row["id"] for row in store.rows(fields, workspace_id="w")] == ["c", "d", "e", "a", "b", "f"]


# Reads of several rows whose order changes nothing. The function, and for each such read of it, in the order of the source,
# what becomes of the rows.
ANY_ORDER = {
    "db.py execute": ["passes on what it was given (_SqliteConnection)"],
    "analysis_spec.py save_spec": ["a set"],
    "channel_assignments.py save_assignments": ["sets"],
    "db.py _recover_leases": ["each is written by itself"],
    "db.py claim": ["their number"],
    "db.py claim_import": ["whether there is one"],
    "db.py direct_jobs_waiting": ["their number"],
    "db.py last_used": ["found by their id"],
    "workspace_cards.py cards": ["a number of each analysis", "one of each analysis", "one of each analysis", "a set"],
    "files.py ask": ["looked up by their numbers"],
    "db.py rows_by_id": ["put in the order they were asked for"],
    "field_links.py save_link": ["a set"],
    "0008_channel_groups.py upgrade": ["each is written by itself", "asked only whether an image is among them"],
    "imports.py delete_import": ["whether there is one", "whether there is one"],
    "import_book.py _without_pixels": ["a set", "a set"],
    "reading.py storage_of": ["one image, in each of two tables"],
    "reading.py _record": ["whether there is one"],
    "reading.py _page": ["each kind has its order"],
    "reading.py ended": ["one job"],
    "reading.py _checked": ["whether there is one"],
    "reading.py _leaving": ["a set"],
    "imports.py without_rows": ["a set"],
    "leftovers.py forget_stopped_runs": ["folders, each cleaned by itself", "a set"],
    "outcomes.py _missing": ["each is written by itself"],
    "region_cohorts.py assemble": ["a set"],
    "replacement.py _results": ["a set"],
    "replacement.py _saved": ["the one row that a workspace has in each of these tables"],
    "replacement.py carry_over": ["a set"],
    "registration.py holds_other_workflow": ["all images of a workspace are of one kind"],
    "region_enqueue.py _way_of": ["sets, and the latest time of each"],
    "workspace_runs.py run_view": ["each belongs to its own step"],
    "workspace_runs.py advance_workspace_runs": ["sets"],
    "workspace_runs.py start_run": ["a set"],
    "workspace_selection.py save_selection": ["a set"],
    "workspace_selection.py selection_at": ["whether an image has one alone, or the active one"],
    "arrivals.py chosen": ["looked up by their numbers"],
    "arrivals.py entries_of": ["looked up by their numbers"],
    "build.py example_discussion": ["whether it is the one that is stored"],
    "run.py _begin": ["deletes all that is there"],
    "job_queue.py start": ["one row, by its key"],
    "ledger.py settle": ["one row, by its key"],
    "ledger.py spent_usd": ["one sum"],
    "purge.py rows_after_purge": ["a set"],
    "purge.py purge_workspace": ["whether there is one", "folders, each deleted by itself", "a set", "a set"],
    "main.py _returned_after_purge": ["a set"],
    "main.py cleanup": ["each is purged by itself", "whether there is one"],
}


def chain(node):
    """A chain of method calls: what it starts with, and the calls in the order they are made."""
    calls = []
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        calls.append(node)
        node = node.func.value
    return node, calls[::-1]


def key_of(table):
    """The sets of columns that name one row of a table."""
    return [{column.name for column in table.primary_key}, *({column.name for column in index.columns} for index in table.indexes
                                                              if index.unique)]


def names_one_row(calls):
    """Whether `where` compares every column of a key of one table."""
    compared: dict[str, set[str]] = {}
    for call in calls:
        for test in call.args if call.func.attr == "where" else ():
            if (isinstance(test, ast.Compare) and isinstance(test.ops[0], ast.Eq) and isinstance(test.left, ast.Attribute)
                    and ast.unparse(test.left).count(".c.") == 1):
                table, column = ast.unparse(test.left).split(".c.")
                compared.setdefault(table, set()).add(column)
    from cytellect_api import db

    return any(key <= columns for name, columns in compared.items() if hasattr(db, name) for key in key_of(getattr(db, name)))


def reads_without_an_order(path):
    """The functions of a file that read more than one row, or one of several, without `order_by`."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "execute" and node.args):
            continue
        start, calls = chain(node.args[0])
        names = [call.func.attr for call in calls]
        writes = names[:1] in (["insert"], ["update"], ["delete"]) or (
            isinstance(start, ast.Call) and isinstance(start.func, ast.Name) and start.func.id in ("update", "delete"))
        if writes or isinstance(start, (ast.Constant, ast.JoinedStr, ast.BinOp)) or "order_by" in names:
            continue  # SQL as text is for one database file: a setting, or a tool of the demo.
        last, function = node, node
        while isinstance(parents[last], ast.Attribute) and isinstance(parents[parents[last]], ast.Call):
            last = parents[parents[last]]
        taken = last.func.attr if isinstance(last.func, ast.Attribute) else ""
        if taken in ("one", "one_or_none", "scalar_one", "scalar_one_or_none") or (taken in ("first", "scalar") and names_one_row(calls)):
            continue
        while not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = parents[function]
        found.append((node.lineno, node.col_offset, f"{path.name} {function.name}"))
    return [name for *_, name in sorted(found)]


def test_every_read_of_several_rows_has_an_order():
    found: dict[str, int] = {}
    for path in sorted((ROOT / "services").rglob("*.py")):
        for name in reads_without_an_order(path):
            found[name] = found.get(name, 0) + 1
    # Store.one() takes the first row of what its callers name; the next test looks at them.
    assert found.pop("db.py one") == 1
    assert found == {name: len(reasons) for name, reasons in ANY_ORDER.items()}, (
        "give the read an order (db.row_order), or write in ANY_ORDER why it needs none")


def test_store_one_is_asked_by_a_key():
    from cytellect_api import db

    asked = 0
    for path in sorted((ROOT / "services").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "one" and node.args):
                if path.name in ("bundle.py", "bundle_store.py") and ast.unparse(node.args[0]) == "table":
                    continue  # Whichever table a job asks for, by the number that it asks for (cloud/bundle.py, row).
                table, names = ast.unparse(node.args[0]).split(".")[-1], {keyword.arg for keyword in node.keywords}
                assert any(key <= names for key in key_of(getattr(db, table))), f"{path.name}:{node.lineno}"
                asked += 1
    assert asked > 50


def test_no_statement_looks_inside_a_document_with_a_researchers_text():
    """PostgreSQL ends one that does as soon as any text of the document holds a NUL character."""
    looks = [path.name for path in sorted((ROOT / "services").rglob("*.py")) for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
             if isinstance(node, ast.Attribute) and node.attr in (
                 "as_string", "as_integer", "as_float", "as_numeric", "as_boolean", "as_json", "op", "json_extract", "json_extract_path_text")]
    # An outcome holds IDs, codes and numbers alone, and what is noted of the files that arrived holds numbers and hash values.
    # The files of a finished job have names and places of our own (cloud/outputs.py).
    assert looks == ["arrivals.py", "outcomes.py", "workspace_cards.py"]


def test_the_check_finds_a_read_without_an_order(tmp_path):
    source = '''
def several(conn, wid):
    conn.execute(select(fields).where(fields.c.workspace_id == wid)).mappings().all()
    conn.execute(select(jobs).where(jobs.c.revision_id == wid)).mappings().first()
    conn.execute(statement).scalars()
def one(conn, wid):
    conn.execute(select(jobs).where(jobs.c.id == wid, jobs.c.kind == "analysis")).mappings().first()
    conn.execute(select(proposal_drafts).where(proposal_drafts.c.workspace_id == wid, proposal_drafts.c.cache_key == "k")).first()
    conn.execute(select(fields).order_by(fields.c.id)).all()
    conn.execute(update(jobs).values(state="queued"))
'''
    (tmp_path / "example.py").write_text(source, encoding="utf-8")
    assert reads_without_an_order(tmp_path / "example.py") == ["example.py several"] * 3


def saved_rows(path):
    """Every table as it is in the file, in the order the version before returned it."""
    with contextlib.closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        names = [name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {name: [dict(row) for row in conn.execute(f'SELECT * FROM "{name}" ORDER BY rowid')] for name in names}


def as_read(row):
    """A row of `fields` as the version before read it: it kept `dict(row)` in revisions, exports and the key of an answer."""
    return {**row, "metadata": json.loads(row["metadata"]), "image_info": json.loads(row["image_info"]),
            "synthetic": bool(row["synthetic"])}


@pytest.mark.sqlite_only
def test_jobs_that_waited_during_an_update_are_done_in_the_order_they_had(tmp_path):
    """On a PC the columns of the Web service stay empty in them, and nothing asks for these."""
    current, settings = Store(tmp_path / "current"), Settings(tmp_path / "current")
    with current.transaction() as conn:
        conn.execute(workspaces.insert().values(id="w", owner="me", title="", created=1.0, expires=time.time() + 3600, bytes=0))
        later, first = (add_job(conn, settings, "w", "r", "analysis", {"run_step": {"run": "run", "created": 1.0, "field": field, "step": 0}})
                        for field in (1, 0))
        direct = add_job(conn, settings, "w", "r", "statistics", {})
    older_database(tmp_path / "before", "0018", rows_of=tmp_path / "current")
    store, done = Store(tmp_path / "before"), []
    with store.read() as conn:
        assert direct_jobs_waiting(conn, "w") == 1
    while job := store.claim():
        done.append(job["id"])
        assert store.finish(job, "a result")
    assert done == [direct, first, later]


@pytest.mark.sqlite_only
def test_an_update_numbers_the_images_and_changes_nothing_that_was_saved(tmp_path):
    """The public demo's workspaces, saved by an earlier release from registered public images, as version 0015 left them."""
    with zipfile.ZipFile(SEED) as seed:
        seed.extract("cytellect.sqlite", tmp_path)
    before = saved_rows(older_database(tmp_path, "0015"))
    assert set(before["fields"][0]) == FIELD_SNAPSHOT and len(before["fields"]) > 50
    store = Store(tmp_path)
    after = saved_rows(tmp_path / "cytellect.sqlite")
    assert before.pop("alembic_version") != after.pop("alembic_version") == [{"version_num": schema_head()}]
    # Tables that came later are empty.
    assert not any(after.pop(name) for name in set(after) - set(before))
    # To the byte, with JSON as it is written in the file.
    assert {name: [{column: row[column] for column in old} for old, row in zip(before[name], rows, strict=True)]
            for name, rows in after.items()} == before
    for row in before["workspaces"]:
        registered = [as_read(field) for field in before["fields"] if field["workspace_id"] == row["id"]]
        now = store.rows(fields, workspace_id=row["id"])
        assert [(field["id"], field["position"]) for field in now] == [(field["id"], n) for n, field in enumerate(registered)]
        assert json.dumps([field_snapshot(field) for field in now]) == json.dumps(registered)
        # The key of the answer to a question that was asked before the update.
        active = next((json.loads(rev["config"]) for rev in before["revisions"] if rev["id"] == row["active_revision"]), {})
        guard = {"fields": sorted(registered, key=lambda field: field["id"]), "recipe": active.get("recipe"),
                 "measurement": active.get("measurement"), "backgrounds": active.get("backgrounds"),
                 "snapshot": active.get("field_snapshot")}
        assert _source_stamp(store, row["id"]) == hashlib.sha256(json.dumps(guard, sort_keys=True).encode()).hexdigest()
    # What the earlier release wrote into its revisions is what is written today.
    images = {field["id"]: field for field in store.rows(fields)}
    copies = [(fid, copy) for rev in before["revisions"] for fid, copy in json.loads(rev["config"])["field_snapshot"].items()]
    assert len(copies) > 300 and all(json.dumps(field_snapshot(images[fid])) == json.dumps(copy) for fid, copy in copies)
    # The rows that are listed come in the same order.
    for table in meta.tables.values():
        if "created" in table.c and table.name in before:
            assert [row["id"] for row in store.rows(table)] == [row["id"] for row in before[table.name]]


@pytest.mark.sqlite_only
def test_an_analysis_and_a_question_repeated_after_the_update_are_the_same(tmp_path, monkeypatch):
    """The images were registered, analysed and asked about before the update from version 0015."""
    reply = json.dumps({"draft": answer(channels=[]), "model": "gpt-6.1-sol", "prompt_version": PROPOSAL_PROMPT_VERSION}).encode()
    client, wid, calls = configured(tmp_path / "before", monkeypatch, lambda request: FakeResponse(reply), upload=False)
    client.headers.update(HEADERS)
    images = [upload(client, wid, image).json()["id"] for image in IMAGES[:3]]
    request = {"field_ids": images, "recipe": {"region_set_id": "cell", "label": "Cells", "source": "manual"},
               "measurement": {"version": "1.1.0", "mode": "raw_intensity"}}
    first = client.post(f"/v1/workspaces/{wid}/region-analyses", json=request).json()["revision_id"]
    question = {"goal": "核染色はどれですか。", "transmission_confirmed": True}
    asked = client.post(f"/v1/workspaces/{wid}/proposal-drafts", json=question)
    assert asked.status_code == 200 and len(calls) == 1, asked.text

    settings = client.app.state.settings
    path = older_database(tmp_path / "after", "0015", rows_of=tmp_path / "before")
    registered = {row["id"]: as_read(row) for row in saved_rows(path)["fields"]}
    updated = create_app(Settings(**{**vars(settings), "data_dir": tmp_path / "after"}))
    browser = TestClient(updated, headers=HEADERS, cookies=client.cookies)
    again = browser.post(f"/v1/workspaces/{wid}/proposal-drafts", json=question)
    assert again.status_code == 200 and len(calls) == 1, again.text
    second = enqueue_region(updated.state.store, settings, wid, RegionAnalysisRequest.model_validate(request))["revision_id"]
    configs = {row["id"]: row["config"] for row in saved_rows(path)["revisions"]}
    assert configs[second] == configs[first]
    assert json.dumps(json.loads(configs[second])["field_snapshot"]) == json.dumps({fid: registered[fid] for fid in images})
