"""What the Store does on PostgreSQL alone (docs/drafts/cloud-migration/contracts.md §3.1). Every other test runs there as well
(postgres_store.py)."""

import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace

import numpy as np
import postgres_store
import pytest
import statements
from alembic import command
from cytellect_analysis.discussion_contracts import DISCUSSION_PROMPT_VERSION
from cytellect_analysis.proposal_contracts import PROPOSAL_PROMPT_VERSION
from cytellect_api import cli, db, discussions, proposals
from cytellect_api.app import create_app
from cytellect_api.cloud import postgres
from cytellect_api.config import Settings
from cytellect_api.db import (
    CommitUnanswered,
    Store,
    assistant_messages,
    events,
    fields,
    jobs,
    proposal_drafts,
    result_discussions,
    retention_policy,
    schema_head,
    tables,
    uid,
    workspaces,
)
from cytellect_worker.main import cleanup
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, update
from sqlalchemy.exc import (
    DBAPIError,
    IntegrityError,
    InternalError,
    OperationalError,
    TimeoutError,
)
from test_api_worker import HEADERS, authenticated
from test_cloud_app import service, signed_in
from test_numeric_export import content
from test_proposal_intent import answer
from test_proposals import ACTIN_DRAFT, FakeResponse, configured
from test_region_api import make_field, tiff_bytes
from test_region_ome import ome_bytes
from test_region_ome import upload as upload_ome
from test_result_discussion_api import DRAFT, MODEL, client_for, saved_job
from test_result_discussion_api import post as ask_for_a_discussion

pytestmark = postgres_store.on_postgres


def workspace(client, title="w"):
    return client.post("/v1/workspaces", json={"title": title}, headers=HEADERS)


def answers(response):
    return response.status_code, response.json()["detail"]


def test_a_write_transaction_begins_as_the_contract_says(tmp_path):
    assert postgres.BEGIN_WRITE == (
        "SET LOCAL lock_timeout = '10s'; SET LOCAL statement_timeout = '30s'; "
        "SET LOCAL idle_in_transaction_session_timeout = '30s'; SELECT pg_advisory_xact_lock(1129927729)")
    store = Store(tmp_path)
    shown = [f"SHOW {name}" for name in ("lock_timeout", "statement_timeout", "idle_in_transaction_session_timeout",
                                         "transaction_isolation", "transaction_read_only")]
    with store.transaction() as conn:
        assert [conn.exec_driver_sql(text).scalar_one() for text in shown] == ["10s", "30s", "30s", "read committed", "off"]
    # The limits end with the transaction: the next one that a pooler gives the connection to does not have them.
    with store.read() as conn:
        assert [conn.exec_driver_sql(text).scalar_one() for text in shown] == ["0", "0", "0", "repeatable read", "on"]


def test_the_connections_are_made_as_the_contract_says(tmp_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(postgres, "create_engine", lambda url, **options: (url, options))
        patch.setattr(postgres, "event", SimpleNamespace(listen=lambda *_: None))
        url, options = postgres.connect("address")
    assert url == "address" and callable(options.pop("json_serializer")) and options == {
        "pool_size": 5, "max_overflow": 5, "pool_timeout": 10, "pool_pre_ping": True, "pool_recycle": 300, "hide_parameters": True,
        "connect_args": {"prepare_threshold": None, "connect_timeout": 10}}
    # A pooler gives the next transaction to another connection, which would not know a prepared statement.
    store = Store(tmp_path)
    with store.read() as conn:
        for _ in range(10):
            store.rows(events, kind="k")
        assert conn.exec_driver_sql("SELECT count(*) FROM pg_prepared_statements").scalar_one() == 0


def test_nothing_is_written_in_a_read(tmp_path):
    store = Store(tmp_path)
    with pytest.raises(InternalError, match="read-only transaction"), store.read() as conn:
        conn.execute(events.insert().values(id="e", kind="k", created=1.0, data={}))
    assert store.rows(events) == []


def test_a_write_that_waits_too_long_for_the_lock_is_answered_503(tmp_path, monkeypatch):
    client, app, _ = authenticated(tmp_path)
    store, waited = app.state.store, []
    wid = workspace(client).json()["id"]
    monkeypatch.setattr(store, "_begin_write", store._begin_write.replace("lock_timeout = '10s'", "lock_timeout = '300ms'"))
    store.on_lock_wait = waited.append
    with postgres_store.owner().begin() as other:  # Another machine of the service.
        other.exec_driver_sql(store._begin_write)
        assert answers(workspace(client)) == (503, "busy_try_again")
        # An upload turns other failures into 422.
        assert answers(make_field(client, wid)) == (503, "busy_try_again")
        assert client.get(f"/v1/workspaces/{wid}").status_code == 200  # Reads go on.
    assert len(waited) == 2 and all(0.3 <= seconds < 5 for seconds in waited)
    assert store.engine.pool.checkedout() == 0 and not store.writing()
    assert make_field(client, wid).status_code == 201 and len(store.rows(workspaces)) == 1
    assert len(waited) > 2 and max(waited[2:]) < 0.3
    assert len(list(store.safe_path("workspaces", wid, "fields").iterdir())) == 1  # Nothing is left of the refused one.


def test_a_request_that_gets_no_connection_is_answered_503(tmp_path):
    client, app, _ = authenticated(tmp_path)
    wid, pool = workspace(client).json()["id"], app.state.store.engine.pool
    pool._timeout = 0.1
    held = [app.state.store.engine.connect() for _ in range(10)]
    try:
        for response in (client.get("/v1/workspaces"), workspace(client), make_field(client, wid)):
            assert answers(response) == (503, "busy_try_again")
    finally:
        for connection in held:
            connection.close()
    assert client.get("/v1/workspaces").status_code == 200


def test_the_api_starts_while_the_database_is_stopped(tmp_path):
    """Port 9 of this machine answers nobody. Neither the file of a database nor the marker of a retention policy is made."""
    app = create_app(Settings(tmp_path, app_origin="http://localhost", secure_cookies=False, workspace_retention_mode="manual",
                              database_url="postgresql+psycopg://cytellect@127.0.0.1:9/none"))
    client = TestClient(app, cookies={"cytellect_dev": "a-session"})
    assert client.get("/v1/health").status_code == 200
    assert answers(client.get("/v1/workspaces")) == (503, "busy_try_again")
    assert [path.name for path in tmp_path.iterdir()] == ["tmp"]


OTHER_ENVIRONMENT = pytest.mark.parametrize(("recorded", "own"), [("manual", "ttl"), ("ttl", "manual")])


@OTHER_ENVIRONMENT
def test_a_process_is_refused_by_the_database_of_another_environment(tmp_path, recorded, own):
    """At its first write, since it asks nothing at its start."""
    with Store(tmp_path).engine.begin() as conn:  # As `cytellect cloud migrate` does.
        conn.execute(retention_policy.insert().values(id=1, mode=recorded, activated=1.0))
    address = postgres_store.address(tmp_path) + "&application_name=service"  # Opened as the Web service opens it.
    for mode, refused in ((own, True), (recorded, False)):
        store = Store(tmp_path, workspace_retention_mode=mode, database_url=address)
        with pytest.raises(HTTPException, match="service_read_only") if refused else nullcontext(), store.transaction():
            pass
        store.engine.dispose()


@OTHER_ENVIRONMENT
def test_nothing_changes_in_the_database_of_another_environment(tmp_path, recorded, own):
    """Neither by a researcher nor by a clean-up. What is saved can be seen."""
    client, app, _ = authenticated(tmp_path)
    store, wid, deleted = app.state.store, workspace(client).json()["id"], workspace(client).json()["id"]
    with store.engine.begin() as conn:
        conn.execute(retention_policy.insert().values(id=1, mode=recorded, activated=1.0))
        conn.execute(update(workspaces).where(workspaces.c.id == deleted).values(deleted=True))
    before, store.workspace_retention_mode = store.rows(workspaces), own
    for response in (workspace(client), make_field(client, wid), client.delete(f"/v1/workspaces/{wid}", headers=HEADERS)):
        assert answers(response) == (503, "service_read_only")
    with pytest.raises(HTTPException, match="service_read_only"):
        cleanup(store)
    assert store.rows(workspaces) == before and client.get(f"/v1/workspaces/{wid}").status_code == 200
    store.workspace_retention_mode = recorded
    assert make_field(client, wid).status_code == 201
    cleanup(store)
    assert store.one(workspaces, id=deleted)["title"] == ""


def test_the_database_is_waited_for_with_the_patience_of_the_context(tmp_path):
    store = Store(tmp_path)
    with postgres.patience(1):
        with pytest.raises(OperationalError), store.read() as conn:
            conn.exec_driver_sql("SELECT 1 FROM pg_sleep(4)")
        # The late answer is not taken for that of the next statement, which has a connection of its own.
        with store.read() as conn:
            assert conn.exec_driver_sql("SELECT 2").scalar_one() == 2
        with socket.create_server(("127.0.0.1", 0)) as silent:  # Takes a connection and says nothing.
            began = time.monotonic()
            with pytest.raises(OperationalError):
                postgres.connect(f"postgresql+psycopg://cytellect@127.0.0.1:{silent.getsockname()[1]}/none").connect()
            assert time.monotonic() - began < 7  # The driver waits for at least 2 seconds, and here otherwise for 10.
    with store.read() as conn:
        assert conn.exec_driver_sql("SELECT 1 FROM pg_sleep(1.2)").scalar_one() == 1


def test_a_connection_that_the_database_ended_is_replaced(tmp_path):
    store = Store(tmp_path)
    with store.read() as conn:
        ended = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
    with postgres_store.owner().begin() as conn:
        assert conn.exec_driver_sql(f"SELECT pg_terminate_backend({ended})").scalar_one()
    with store.read() as conn:
        assert conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != ended


@pytest.mark.parametrize(("error", "busy"), [
    (TimeoutError(), True),
    *((OperationalError("", None, SimpleNamespace(sqlstate=state)), state != "57014") for state in (
        None, "55P03", "53300", "57P01", "57P02", "57P03", "08006", "57014"))])
def test_only_a_wait_that_ended_without_the_database_is_busy(error, busy):
    with pytest.raises(HTTPException if busy else OperationalError) as raised, postgres.busy():
        raise error
    if busy:
        assert (raised.value.status_code, raised.value.detail) == (503, "busy_try_again")
    if isinstance(error, OperationalError):
        with pytest.raises(CommitUnanswered if busy else OperationalError), postgres.commit():
            raise error


@contextmanager
def losing_the_answer_to_commit(store, table):
    """Each COMMIT that saves a new row of `table` is carried out, and its answer is lost."""
    answered, before = store._commit, len(store.rows(table))

    @contextmanager
    def commit():
        with postgres.commit():
            saves = store.open_connection().execute(select(func.count()).select_from(table)).scalar_one() > before
            yield
            if saves:
                raise OperationalError("", None, None)

    store._commit = commit
    try:
        yield
    finally:
        store._commit = answered


def older_image(client, wid):
    return client.post(f"/v1/workspaces/{wid}/fields", headers=HEADERS, files={
        role: (f"{role}.tif", tiff_bytes(np.full((16, 16), value, np.uint16)), "image/tiff") for role, value in (("dapi", 10), ("gfp", 20))},
        data={"metadata": json.dumps({"condition": "A", "experimental_unit": "u", "sample": "s", "acquisition_date": "2026-01-01"})})


def numbers(client, wid):
    return client.post(f"/v1/workspaces/{wid}/tables", headers=HEADERS, files={"file": ("table.csv", content(), "text/csv")})


OME = ome_bytes()
SAVED_WITH_FILES = {
    "stains": (lambda client, wid: make_field(client, wid, client_upload_id="10000000-0000-4000-8000-000000000001"), fields, "fields"),
    "ome": (lambda client, wid: upload_ome(client, wid, OME), fields, "fields"),
    "older": (older_image, fields, "fields"),
    "table": (numbers, tables, "tables"),
}


@pytest.mark.parametrize("kind", SAVED_WITH_FILES)
def test_files_stay_where_nobody_knows_whether_their_row_was_saved(tmp_path, kind):
    send, table, place = SAVED_WITH_FILES[kind]
    client, app, _ = authenticated(tmp_path)
    store, wid = app.state.store, workspace(client).json()["id"]
    with losing_the_answer_to_commit(store, table):
        assert answers(send(client, wid)) == (503, "busy_try_again")
    saved = [row["id"] for row in store.rows(table, workspace_id=wid)]
    folders = store.safe_path("workspaces", wid, place)
    assert saved and all(any((folders / name).iterdir()) for name in saved)
    if kind in ("stains", "ome"):  # Sent again with its key, it is the image that the first one saved.
        again = send(client, wid)
        assert again.status_code == 201 and [again.json()["id"]] == saved == [row["id"] for row in store.rows(table, workspace_id=wid)]
        channel = again.json()["image_info"]["channels"][0]["channel_id"]
        assert client.get(f"/v1/region-fields/{saved[0]}/preview", params={"channel_id": channel}).status_code == 200


def test_a_connection_that_ends_at_commit_is_answered_503(tmp_path):
    client, app, _ = authenticated(tmp_path)
    store = app.state.store

    @contextmanager
    def ended():
        own = store.open_connection().exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
        with postgres_store.owner().begin() as other:
            other.exec_driver_sql(f"SELECT pg_terminate_backend({own})")
        with postgres.commit():
            yield

    store._commit = ended
    assert answers(workspace(client)) == (503, "busy_try_again")
    store._commit = postgres.commit
    assert store.rows(workspaces) == [] and workspace(client).status_code == 201


def losing_connections(store, monkeypatch, seen=lambda: None):
    """After `skip` more connections, the next `left` cannot be had. `seen` is called at each wait for the next try."""
    real, state = store.engine.connect, {"left": 0, "skip": 0}

    def connect():
        if state["skip"]:
            state["skip"] -= 1
        elif state["left"]:
            state["left"] -= 1
            raise TimeoutError("no connection in 10 s")
        return real()

    monkeypatch.setattr(store.engine, "connect", connect)
    monkeypatch.setattr(proposals.time, "sleep", lambda seconds: seen())
    return state


@pytest.mark.parametrize("kept", [True, False], ids=["usable", "text-only"])
@pytest.mark.parametrize(("skip", "left"), [*((skip, 1) for skip in range(6)), (0, 3)])
def test_a_paid_answer_is_saved_once_the_database_is_free_again(tmp_path, monkeypatch, skip, left, kept):
    """Whichever step after the answer finds the database busy: the model is asked once, and the answer is shown."""
    draft = answer(channels=[]) if kept else {**ACTIN_DRAFT, "rationale": "アクチンを測ります。"}  # It has no such image.
    body = json.dumps({"draft": draft, "model": "m", "prompt_version": PROPOSAL_PROMPT_VERSION}).encode()
    state, waiting = {}, []
    client, wid, calls = configured(tmp_path, monkeypatch, lambda request: (state.update(left=left, skip=skip), FakeResponse(body))[1], upload=False)
    store = client.app.state.store
    state = losing_connections(store, monkeypatch, lambda: state["left"] or waiting.append(store.rows(proposal_drafts)[0]["state"]))
    question = {"goal": "核染色はどれですか。", "transmission_confirmed": True}
    shown = client.post(f"/v1/workspaces/{wid}/proposal-drafts", json=question, headers=HEADERS)
    assert shown.status_code == 200 and len(calls) == 1
    assert (shown.json()["proposal"] is not None) == kept and shown.json()["message"]["state"] == "answered" and shown.json()["message"]["reply"]
    state.update(left=0)
    # The request is held meanwhile: a second one would be paid for again.
    assert set(waiting) <= ({"pending", "complete"} if kept else {"pending"}) and (waiting or skip > 1)
    assert [row["state"] for row in store.rows(proposal_drafts, workspace_id=wid)] == ["complete" if kept else "failed"]
    assert [row["state"] for row in store.rows(assistant_messages, workspace_id=wid)] == ["answered"]


@pytest.mark.parametrize("statement", ["SELECT", "UPDATE proposal_drafts", "UPDATE assistant_messages"])
def test_a_paid_answer_outlives_a_connection_that_ends(tmp_path, monkeypatch, statement):
    """In the middle of a transaction or of a read, and not only while one is waited for."""
    body = json.dumps({"draft": answer(channels=[]), "model": "m", "prompt_version": PROPOSAL_PROMPT_VERSION}).encode()
    ready = []
    client, wid, calls = configured(tmp_path, monkeypatch, lambda request: (ready.append(1), FakeResponse(body))[1], upload=False)
    store = client.app.state.store
    monkeypatch.setattr(proposals.time, "sleep", lambda seconds: None)

    @event.listens_for(store.engine, "before_cursor_execute")
    def end(conn, cursor, text, *_):
        if ready and text.startswith(statement):
            ready.clear()
            with postgres_store.owner().begin() as other:
                other.exec_driver_sql(f"SELECT pg_terminate_backend({cursor.connection.info.backend_pid})")

    question = {"goal": "核染色はどれですか。", "transmission_confirmed": True}
    shown = client.post(f"/v1/workspaces/{wid}/proposal-drafts", json=question, headers=HEADERS)
    assert shown.status_code == 200 and shown.json()["message"]["state"] == "answered" and len(calls) == 1 and not ready
    assert [row["state"] for row in store.rows(proposal_drafts, workspace_id=wid)] == ["complete"]


def test_the_web_service_keeps_a_paid_answer_while_its_database_is_away_for_two_seconds(tmp_path, monkeypatch):
    """The answer has a NUL character, too, which the database holds in no text."""
    app = service(tmp_path, app_origin="http://test", proposal_url="https://proposal.example", proposal_token="k" * 43)
    client, store, labs, away = signed_in(app), app.state.store, [], {}
    real = store.engine.connect

    def connect():
        if time.monotonic() < away.get("until", 0):
            raise TimeoutError("no connection in 10 s")
        return real()

    def urlopen(request, timeout):
        labs.append(request.get_header("X-cytellect-lab"))
        away["until"] = time.monotonic() + 2
        return FakeResponse(json.dumps({"draft": {**answer(channels=[]), "rationale": "核\0染色です。"}, "model": "m",
                                        "prompt_version": PROPOSAL_PROMPT_VERSION}).encode())

    monkeypatch.setattr(store.engine, "connect", connect)
    monkeypatch.setattr(proposals._OPENER, "open", urlopen)
    wid = client.post("/v1/workspaces", json={"title": "w"}, headers=HEADERS).json()["id"]
    question = {"goal": "核染色はどれですか。", "transmission_confirmed": True}
    for _ in range(2):  # Asked again, it is answered from what was saved.
        shown = client.post(f"/v1/workspaces/{wid}/proposal-drafts", json=question, headers=HEADERS)
        assert shown.status_code == 200, shown.text
        assert shown.json()["message"]["state"] == "answered" and shown.json()["proposal"]["draft"]["rationale"] == "核染色です。"
    assert labs == [statements.LAB]
    assert [row["state"] for row in store.rows(proposal_drafts, workspace_id=wid)] == ["complete"]


@pytest.mark.parametrize("skip", range(3))
def test_a_paid_discussion_is_saved_once_the_database_is_free_again(tmp_path, monkeypatch, skip):
    client, app = client_for(tmp_path)
    (job, store), calls = saved_job(client, app), []
    state = losing_connections(store, monkeypatch)

    def service(settings, path, content, request_id=None):
        calls.append(path)
        state.update(left=2, skip=skip)
        return {"model": MODEL, "prompt_version": DISCUSSION_PROMPT_VERSION, "draft": DRAFT}

    monkeypatch.setattr(discussions, "post_to_service", service)
    assert ask_for_a_discussion(client, job).status_code == 200
    state.update(left=0)
    assert ask_for_a_discussion(client, job).status_code == 200 and len(calls) == 1
    assert [row["state"] for row in store.rows(result_discussions)] == ["complete"]


def test_a_failure_inside_a_transaction_stays_what_it_is(tmp_path):
    store = Store(tmp_path)
    with pytest.raises(OperationalError) as raised, store.transaction() as conn:
        conn.exec_driver_sql("SET LOCAL statement_timeout = '50ms'; SELECT pg_sleep(5)")
    assert raised.value.orig.sqlstate == "57014"
    values = {"id": "w", "owner": "o", "title": "synthetic title", "created": 1.0, "expires": 1.0}
    for _ in range(2):
        try:
            with store.transaction() as conn:
                conn.execute(workspaces.insert().values(**values))
        except IntegrityError as error:
            assert "synthetic title" not in str(error)  # hide_parameters
            break
    else:
        pytest.fail("two workspaces with one id")


def test_a_workspace_holds_more_than_two_gibibytes(tmp_path):
    store = Store(tmp_path)
    with store.transaction() as conn:
        conn.execute(workspaces.insert().values(id="w", owner="o", title="t", created=1.0, expires=1.0, bytes=5 * 2**30))
        conn.execute(update(workspaces).values(bytes=workspaces.c.bytes + 1))
    assert store.one(workspaces, id="w")["bytes"] == 5 * 2**30 + 1


def test_a_number_that_json_has_no_name_for_is_null(tmp_path):
    store = Store(tmp_path)
    data = {"nan": math.nan, "inside": [math.inf, {"deep": -math.inf}], "pair": (1, 2.5), "numpy": np.float32(0.5), "text": "µm\0"}
    with store.transaction() as conn:
        conn.execute(events.insert().values(id="e", kind="k", created=1.0, data=data))
    assert store.one(events, id="e")["data"] == {"nan": None, "inside": [None, {"deep": None}], "pair": [1, 2.5], "numpy": 0.5,
                                                  "text": "µm\0"}


def test_json_keeps_the_order_of_its_keys_and_its_numbers(tmp_path):
    """As SQLite keeps the text: hashes and exports are made of it."""
    store = Store(tmp_path)
    data = {"z": 0.1 + 0.2, "a": [1.0, 1e300, -0.0], "m": 2**60, "b": {"y": None, "x": True}}
    with store.transaction() as conn:
        conn.execute(events.insert().values(id="e", kind="k", created=1.0, data=data))
        assert conn.exec_driver_sql("SELECT data::text FROM events").scalar_one() == json.dumps(data)
    assert json.dumps(store.one(events, id="e")["data"]) == json.dumps(data)


def test_a_text_with_a_nul_character_is_refused(tmp_path):
    client, app, _ = authenticated(tmp_path)
    refused = (422, "invalid_request_parameters")
    titled = workspace(client, "a\0b")
    assert answers(titled) == refused and titled.headers["access-control-allow-origin"] == "http://test"
    assert answers(client.get("/v1/workspaces/%00")) == refused
    assert answers(client.post("/v1/workspaces/%00/region-fields", headers=HEADERS)) == refused
    assert app.state.store.rows(workspaces) == [] and workspace(client, "ab").status_code == 201


def test_the_time_of_leases_is_the_databases(tmp_path, monkeypatch):
    store = Store(tmp_path)
    with store.transaction() as conn:
        with monkeypatch.context() as patch:
            patch.setattr(db, "time", SimpleNamespace(time=lambda: 0.0))  # This machine's clock is not asked.
            first = store.now(conn)
        time.sleep(0.05)
        assert 0.04 < store.now(conn) - first < 5  # Not the time at which the transaction began.
        assert first == pytest.approx(conn.exec_driver_sql("SELECT extract(epoch from now())::float8").scalar_one(), abs=5)
        conn.execute(workspaces.insert().values(id="w", owner="o", title="t", created=1.0, expires=time.time() + 60))
        conn.execute(jobs.insert().values(id=uid(), workspace_id="w", revision_id="r", kind="export", state="queued", payload={},
                                          created=1.0, attempts=0))
    store.now = lambda conn: 1_000_000.0  # A database whose clock is far from this machine's.
    job = store.claim()
    assert store.one(jobs, id=job["id"])["lease_until"] == 1_000_060.0
    store.now = lambda conn: 1_000_050.0
    assert store.heartbeat(job) and store.one(jobs, id=job["id"])["lease_until"] == 1_000_110.0
    store.now = lambda conn: 1_000_111.0
    assert not store.heartbeat(job) and not store.finish(job, error="late")
    again = store.claim()
    assert again["attempts"] == 2 and store.finish(again, error="in time")


def test_an_open_read_does_not_hold_a_writer_up(tmp_path):
    store, other = Store(tmp_path), Store(tmp_path)
    done = threading.Event()

    def write():
        with other.transaction() as conn:
            conn.execute(events.insert().values(id="e", kind="k", created=1.0, data={}))
        done.set()

    with store.read() as conn:
        assert conn.execute(select(events.c.id)).all() == []
        threading.Thread(target=write).start()
        assert done.wait(10)
        assert conn.execute(select(events.c.id)).all() == []
    assert len(store.rows(events)) == 1


@pytest.fixture
def empty_schema(tmp_path):
    """The address of a schema with nothing in it."""
    schema, url = postgres_store.schema_of(tmp_path), postgres_store.address(tmp_path)
    with postgres_store.owner().begin() as conn:
        conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {schema} CASCADE; CREATE SCHEMA {schema}")
    yield url
    with postgres_store.owner().begin() as conn:
        conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")


def run_migrate(monkeypatch, capsys, url, mode="manual"):
    monkeypatch.setenv("CYTELLECT_DATABASE_DIRECT_URL", url)
    monkeypatch.setenv("CYTELLECT_WORKSPACE_RETENTION_MODE", mode)
    monkeypatch.setattr("sys.argv", ["cytellect", "cloud", "migrate"])
    code = cli.main()
    return code, *capsys.readouterr()


def test_migrate_prepares_a_database_once(empty_schema, monkeypatch, capsys):
    limits = []

    def upgrade(migration, target, original=command.upgrade):
        limits.append(migration.attributes["connection"].exec_driver_sql("SHOW statement_timeout").scalar_one())
        original(migration, target)

    monkeypatch.setattr(command, "upgrade", upgrade)
    done = json.dumps({"before": None, "after": schema_head()}) + "\n"
    assert run_migrate(monkeypatch, capsys, empty_schema) == (0, done, "") and limits == ["15min"]
    engine = postgres.connect(empty_schema)
    with engine.connect() as conn:
        first = conn.execute(select(retention_policy)).mappings().all()
        assert [(row["id"], row["mode"]) for row in first] == [(1, "manual")]
    again = json.dumps({"before": schema_head(), "after": schema_head()}) + "\n"
    assert run_migrate(monkeypatch, capsys, empty_schema) == (0, again, "")
    with engine.connect() as conn:
        assert conn.execute(select(retention_policy)).mappings().all() == first
    engine.dispose()


def test_two_migrations_at_once_do_the_work_once(empty_schema):
    command = [sys.executable, "-m", "cytellect_api.cli", "cloud", "migrate"]
    environment = {**os.environ, "CYTELLECT_DATABASE_DIRECT_URL": empty_schema, "CYTELLECT_WORKSPACE_RETENTION_MODE": "ttl"}
    both = [subprocess.Popen(command, env=environment, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    shown = [process.communicate(timeout=120)[0] for process in both]
    assert [process.returncode for process in both] == [0, 0]
    assert sorted(map(json.loads, shown), key=lambda found: found["before"] or "") == [
        {"before": None, "after": schema_head()}, {"before": schema_head(), "after": schema_head()}]


def test_a_migration_that_fails_changes_nothing_and_shows_no_address(empty_schema, monkeypatch, capsys):
    def refuse(*_arguments, **_options):
        raise RuntimeError(empty_schema)

    with monkeypatch.context() as patch:
        patch.setattr("alembic.op.create_index", refuse)
        assert run_migrate(monkeypatch, capsys, empty_schema) == (1, "", "cloud_migrate_failed: RuntimeError\n")
    engine = postgres.connect(empty_schema)
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM pg_tables WHERE schemaname = current_schema()").scalar_one() == 0
        conn.exec_driver_sql("CREATE TABLE alembic_version (version_num varchar(32)); INSERT INTO alembic_version VALUES ('9999')")
    engine.dispose()
    # A database of a later version, no database, one that refuses, and no address.
    assert run_migrate(monkeypatch, capsys, empty_schema) == (1, "", "cloud_migrate_failed: CommandError\n")
    for url in ("postgresql+psycopg://cytellect:a-password@127.0.0.1:9/none", "no address"):
        code, shown, reason = run_migrate(monkeypatch, capsys, url)
        assert (code, shown) == (1, "") and reason.startswith("cloud_migrate_failed: ") and url not in reason
        assert "a-password" not in reason and "127.0.0.1" not in reason
    assert run_migrate(monkeypatch, capsys, "") == (2, "", "cloud_setting_missing: CYTELLECT_DATABASE_DIRECT_URL\n")


def test_a_migration_with_another_retention_policy_changes_nothing(empty_schema, monkeypatch, capsys):
    engine, migration = postgres.connect(empty_schema), db.migrations()
    recorded = {"id": 1, "mode": "manual", "activated": 1.0}
    with engine.begin() as conn:
        migration.attributes["connection"] = conn
        command.upgrade(migration, "0015")
        conn.execute(retention_policy.insert().values(**recorded))
    assert run_migrate(monkeypatch, capsys, empty_schema, "ttl") == (
        1, "", "cloud_migrate_failed: the database records the retention mode manual, CYTELLECT_WORKSPACE_RETENTION_MODE is ttl\n")
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0015"
        assert conn.execute(select(retention_policy)).mappings().all() == [recorded]
    engine.dispose()


@pytest.mark.parametrize(("environment", "mode"), [("staging", "ttl"), ("production", "manual")])
def test_the_web_service_is_ready_and_writes_once_its_database_is_migrated(empty_schema, tmp_path, monkeypatch, capsys, environment, mode):
    """The API that was started before the migration, in both environments (contracts.md §1.1)."""
    app = create_app(Settings(tmp_path, app_origin="https://app.example", workspace_retention_mode=mode, runtime="cloud",
                              environment=environment, code_revision="a" * 40, identity_keys=statements.KEYS,
                              database_url=empty_schema + "&application_name=service"))  # Opened as the Web service opens it.
    store = app.state.store
    client = TestClient(app, base_url="https://app.example", headers={
        "origin": "https://app.example", "x-cytellect-request": "1", statements.HEADER: statements.statement(environment=environment)})
    assert answers(client.get("/v1/ready")) == (503, "schema_outdated")
    assert run_migrate(monkeypatch, capsys, empty_schema, mode)[0] == 0
    ready = client.get("/v1/ready")
    assert (ready.status_code, ready.json()) == (200, {"status": "ready", "version": "a" * 40, "schema": schema_head()})
    assert client.post("/v1/workspaces", json={"title": "w"}).status_code == 201
    assert [(row["owner"], row["lab_id"], row["created_by"]) for row in store.rows(workspaces)] == [
        (f"lab:{statements.LAB}", statements.LAB, statements.PERSON)]
    store.engine.dispose()


def test_an_error_of_the_driver_is_never_an_answer(tmp_path):
    """The text of an exception can hold the address or a row."""
    client, app, _ = authenticated(tmp_path)

    @app.get("/broken")
    def broken():
        with app.state.store.read() as conn:
            conn.exec_driver_sql("SELECT nothing FROM fields")

    with pytest.raises(DBAPIError):
        app.state.store.one(fields, id="f\0")
    response = client.get("/broken")
    assert answers(response) == (500, "internal_error")
