"""What the Store does on PostgreSQL alone (docs/drafts/cloud-migration/contracts.md §3.1). Every other test runs there as well
(postgres_store.py)."""

import json
import math
import os
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import postgres_store
import pytest
from alembic import command
from cytellect_api import cli, db
from cytellect_api.app import create_app
from cytellect_api.cloud import postgres
from cytellect_api.config import Settings
from cytellect_api.db import (
    Store,
    events,
    fields,
    jobs,
    retention_policy,
    schema_head,
    uid,
    workspaces,
)
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import (
    DBAPIError,
    IntegrityError,
    InternalError,
    OperationalError,
    TimeoutError,
)
from test_api_worker import HEADERS, authenticated
from test_region_api import make_field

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


def test_a_process_that_deletes_after_a_day_is_refused_by_a_database_that_keeps(tmp_path):
    """At its first write, since it asks nothing at its start."""
    Store(tmp_path, workspace_retention_mode="manual")
    address = postgres_store.address(tmp_path) + "&application_name=unprepared"  # Opened as the Web service opens it.
    for mode, refused in (("ttl", True), ("manual", False)):
        store = Store(tmp_path, workspace_retention_mode=mode, database_url=address)
        with pytest.raises(ValueError, match="manual_to_ttl_forbidden") if refused else nullcontext(), store.transaction():
            pass
        store.engine.dispose()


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


def run_migrate(monkeypatch, capsys, url):
    monkeypatch.setenv("CYTELLECT_DATABASE_DIRECT_URL", url)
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
    environment = {**os.environ, "CYTELLECT_DATABASE_DIRECT_URL": empty_schema}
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
    assert run_migrate(monkeypatch, capsys, "") == (1, "", "cloud_setting_missing: CYTELLECT_DATABASE_DIRECT_URL\n")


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
