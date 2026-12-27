"""One open connection per Store: a write transaction and read() lend theirs to every read made inside them, and the watch
in conftest.py that fails a test whose code uses a second one, or a stored file, inside a write transaction."""

import ast
import contextlib
import contextvars
import gc
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from cytellect_api import db
from cytellect_api.db import Store, workspaces
from defusedxml import ElementTree
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.exc import OperationalError

ROOT = Path(__file__).resolve().parents[1]


def add(conn, wid):
    conn.execute(workspaces.insert().values(id=wid, owner="owner", title=wid, created=1.0, expires=time.time() + 3600,
                                            deleted=False, bytes=0))


def count(conn):
    return conn.execute(select(func.count()).select_from(workspaces)).scalar_one()


def idle(store):
    """Nothing is registered for it in this context, not even a closed connection, and none is still borrowed."""
    return not {id(store)} & {*db._OPEN.get(), *db._WRITING.get()} and store.engine.pool.checkedout() == 0


def test_reads_inside_a_transaction_use_its_connection_and_see_its_writes(tmp_path):
    store = Store(tmp_path)
    borrowed = []
    event.listen(store.engine, "checkout", lambda *_: borrowed.append(1))
    with store.transaction() as conn:
        add(conn, "w")
        assert store.writing() and store.open_connection() is conn
        assert store.one(workspaces, id="w")["title"] == "w"
        assert [row["id"] for row in store.rows(workspaces)] == ["w"]
        with store.read() as inner:
            assert inner is conn and count(inner) == 1
        # The inner read ends neither the transaction nor its registration.
        assert store.writing() and store.open_connection() is conn
        add(conn, "second")
    assert len(borrowed) == 1 and idle(store)
    assert len(store.rows(workspaces)) == 2 and len(borrowed) == 2


def test_a_read_sees_one_state_while_another_connection_writes(tmp_path):
    store, other = Store(tmp_path), Store(tmp_path)
    with store.read() as conn:
        assert count(conn) == 0
        with other.transaction() as writer:
            assert not store.writing() and other.writing()
            add(writer, "w")
        assert other.one(workspaces, id="w") is not None
        assert count(conn) == 0 and store.rows(workspaces) == []
        with store.read() as inner:
            assert inner is conn and count(inner) == 0
    assert idle(store) and len(store.rows(workspaces)) == 1


@pytest.mark.parametrize("outer", ["transaction", "read"])
def test_a_transaction_does_not_open_inside_another_block(tmp_path, outer):
    store = Store(tmp_path)
    with pytest.raises(RuntimeError, match="^nested_store_transaction$"):
        with getattr(store, outer)() as conn:
            if outer == "transaction":
                add(conn, "w")
            with store.transaction():
                pytest.fail("a second transaction opened")
    # The outer one is undone as a whole, and the Store goes on.
    assert idle(store) and store.rows(workspaces) == []
    with store.transaction() as conn:
        add(conn, "w")
    assert len(store.rows(workspaces)) == 1


@pytest.mark.sqlite_only
def test_a_transaction_reads_on_while_every_other_connection_waits_for_its_lock(tmp_path):
    """A second connection would wait for the pool, whose connections all wait for this transaction (30 seconds)."""
    store = Store(tmp_path)

    def write(index):
        with store.transaction() as conn:
            add(conn, f"w{index}")

    with ThreadPoolExecutor(14) as others:
        with store.transaction() as conn:
            waiting = [others.submit(write, index) for index in range(14)]
            deadline = time.monotonic() + 20
            while store.engine.pool.checkedout() < 15 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert store.engine.pool.checkedout() == 15
            started = time.monotonic()
            add(conn, "w")
            assert store.one(workspaces, id="w") and len(store.rows(workspaces)) == 1
            assert time.monotonic() - started < 10
        for write_ in waiting:
            write_.result(timeout=30)
    assert len(store.rows(workspaces)) == 15 and idle(store)


@pytest.mark.parametrize("failure", [pytest.param("begin", marks=pytest.mark.sqlite_only), "retention", "block", "commit"])
def test_nothing_stays_registered_or_borrowed_after_a_failure(tmp_path, monkeypatch, failure):
    store, other = Store(tmp_path), Store(tmp_path)
    if failure == "begin":
        event.listen(store.engine, "connect", lambda connection, _: connection.execute("PRAGMA busy_timeout=20"))
        store.engine.dispose()
        with other.transaction(), pytest.raises(OperationalError):
            with store.transaction():
                pytest.fail("two write transactions at once")
    elif failure == "retention":
        with monkeypatch.context() as patch:
            patch.setattr(store, "assert_retention_mode", lambda: (_ for _ in ()).throw(ValueError("refused")))
            with pytest.raises(ValueError, match="refused"):
                with store.transaction():
                    pytest.fail("opened under a refused policy")
    elif failure == "block":
        for block in (store.transaction, store.read):
            with pytest.raises(KeyError):
                with block() as conn:
                    count(conn)
                    raise KeyError
    else:
        def refuse(_conn):
            raise OSError("disk full")
        event.listen(store.engine, "commit", refuse)
        with pytest.raises(OSError, match="disk full"):
            with store.transaction() as conn:
                add(conn, "lost")
        event.remove(store.engine, "commit", refuse)
    assert idle(store) and store.rows(workspaces) == []
    with store.transaction() as conn:
        add(conn, "w")
    assert idle(store) and len(store.rows(workspaces)) == 1


def test_threads_and_contexts_that_outlive_a_block_use_a_connection_of_their_own(tmp_path):
    store = Store(tmp_path)
    seen = []
    with store.transaction() as conn:
        add(conn, "w")
        inside = contextvars.copy_context()  # What a task started here (asyncio.create_task) would keep.
        thread = threading.Thread(target=lambda: seen.append((store.open_connection(), store.writing())))
        thread.start()
        thread.join()
        assert inside.run(store.open_connection) is conn
    assert seen == [(None, False)]
    # The copy still names the closed connection; it is not used.
    assert inside.run(store.open_connection) is None and inside.run(store.writing) is False
    assert inside.run(store.one, workspaces, id="w")["title"] == "w"

    def write_and_read():
        with store.read() as conn:
            assert not store.writing() and count(conn) == 1
        with store.transaction() as conn:
            assert store.writing()
            add(conn, "second")

    inside.run(write_and_read)
    assert idle(store) and len(store.rows(workspaces)) == 2


def test_a_later_store_with_the_same_id_does_not_use_the_earlier_ones_connection(tmp_path):
    """Python gives the id of a Store that is gone to a new one; a copied context can still name the earlier connection."""
    earlier, later = Store(tmp_path / "earlier"), Store(tmp_path / "later")
    with earlier.transaction() as conn:
        def as_if_the_id_was_reused():
            db._OPEN.set({id(later): conn})
            db._WRITING.set(frozenset({id(later)}))
            assert later.open_connection() is None and not later.writing()
            with later.transaction() as own:
                assert own is not conn and later.open_connection() is own
            assert later.rows(workspaces) == []

        contextvars.copy_context().run(as_if_the_id_was_reused)
        assert earlier.open_connection() is conn


def test_a_response_streamed_from_a_read_ends_its_connection(tmp_path):
    """Each part of a streamed response is made in another context (a worker thread's), and so is its end."""
    store = Store(tmp_path)
    with store.transaction() as conn:
        for index in range(5):
            add(conn, f"w{index}")
    api = FastAPI()

    @api.get("/rows")
    def rows():
        def lines():
            with store.read() as conn:
                for wid in conn.execute(select(workspaces.c.id).order_by(workspaces.c.id)).scalars():
                    yield f"{wid}\n"
        return StreamingResponse(lines())

    assert TestClient(api).get("/rows").text == "w0\nw1\nw2\nw3\nw4\n"
    assert idle(store)
    # Given up half-way, as when the browser leaves.
    half = rows().body_iterator
    del half

    def lines():
        with store.read() as conn:
            yield count(conn)
            yield count(conn)

    parts = lines()
    assert contextvars.copy_context().run(next, parts) == 5
    contextvars.copy_context().run(parts.close)
    assert idle(store)


def test_only_the_store_opens_connections():
    """Every other module asks the Store, so that a read inside a transaction never opens a second connection. The command
    that prepares the Web service's database (`cytellect cloud migrate`) runs by itself, before a Store opens it."""
    allowed = {"services/api/src/cytellect_api/db.py", "services/api/src/cytellect_api/cloud/cli.py"}
    found = []
    for path in sorted((ROOT / "services").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("connect", "begin", "raw_connection")
                    and "engine" in ast.unparse(node.func.value) and path.relative_to(ROOT).as_posix() not in allowed):
                found.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
    assert found == []


def left_by_return(conn):
    for row in conn.execute(select(workspaces.c.id)):
        return row


def left_by_any(conn):
    return any(row for row in conn.execute(select(workspaces.c.id)))


def left_by_an_error(conn):
    for row in conn.execute(select(workspaces.c.id)):
        raise ValueError(row)


def left_on_the_raw_connection(conn):
    raw = conn.connection.dbapi_connection
    raw.left = raw.execute("SELECT id FROM workspaces")
    raw.left.fetchone()


@pytest.mark.parametrize("block", ["read", "transaction"])
@pytest.mark.parametrize("leave", [left_by_return, left_by_any, left_by_an_error, left_on_the_raw_connection])
def test_a_read_that_is_left_early_hides_nothing_from_who_comes_next(tmp_path, leave, block):
    """SQLite shows a connection the old state for as long as one of its reads is not finished. Without the end that the
    Store puts to it, Python's cleaning up decides when that is, so it is switched off here."""
    store = Store(tmp_path / "data")
    with store.transaction() as conn:
        for wid in ("first", "second", "third"):
            add(conn, wid)
    gc.disable()
    try:
        with contextlib.suppress(ValueError), getattr(store, block)() as conn:
            leave(conn)
        # As the worker, or another request: on a connection of its own.
        other = Store(store.root)
        with other.transaction() as conn:
            add(conn, "saved meanwhile")
        assert store.one(workspaces, id="saved meanwhile")
    finally:
        gc.enable()


@pytest.mark.sqlite_only
def test_a_connection_that_somebody_still_reads_on_is_given_to_nobody_else(tmp_path, monkeypatch):
    store = Store(tmp_path / "data")
    with store.read() as conn:
        used = conn.connection.dbapi_connection

    def busy(self):
        raise sqlite3.ProgrammingError("Recursive use of cursors not allowed.")
    with monkeypatch.context() as patch:
        patch.setattr(db._SqliteConnection, "end_reads", busy)
        store.one(workspaces, id="w")
    assert store.engine.pool.checkedout() == 0
    with store.read() as conn:
        assert conn.connection.dbapi_connection is not used


ACTS = '''
import os
import shutil

import pytest
from cytellect_api.db import Store, workspaces
from cytellect_api.files import Draft
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "data")
    (store.root / "kept").mkdir()
    (store.root / "kept" / "file").write_text("synthetic")
    return store


FORBIDDEN = {
    "open": lambda root, store: (root / "kept" / "file").read_text(),
    "open of a missing file": lambda root, store: (root / "missing").open(),
    "os.open": lambda root, store: os.close(os.open(root / "kept" / "file", os.O_RDONLY)),
    "os.mkdir": lambda root, store: (root / "new").mkdir(),
    "os.remove": lambda root, store: (root / "kept" / "file").unlink(),
    "os.rename": lambda root, store: (root / "kept").rename(root / "moved"),
    "os.rename into it": lambda root, store: (root.parent / "outside").rename(root / "outside"),
    "os.rmdir": lambda root, store: (root / "kept").rmdir(),
    "os.scandir": lambda root, store: list(os.scandir(root)),
    "os.listdir": lambda root, store: os.listdir(root / "kept"),
    "shutil.rmtree": lambda root, store: shutil.rmtree(root / "kept"),
    "shutil.copyfile": lambda root, store: shutil.copyfile(root.parent / "outside", root / "copy"),
    "Store.safe_path": lambda root, store: store.safe_path("kept"),
    "Store.files.get": lambda root, store: store.files.get("kept", "file"),
    "Store.files.has": lambda root, store: store.files.has("missing"),
    "Store.files.field_has": lambda root, store: store.files.field_has("w", "f", "missing"),
    "Store.files.preview": lambda root, store: store.files.preview("w", "f", ("k.png",), lambda: (b"",), 0),
    "Store.files.taking": lambda root, store: store.files.taking(None),
    "Store.files.work": lambda root, store: store.files.work("runs"),
    "Store.files.draft": lambda root, store: store.files.draft("w", "fields", "f"),
    "Store.files.expired": lambda root, store: store.files.expired("runs/a/output"),
    "Store.files.publish_run": lambda root, store: store.files.publish_run({}, root / "kept"),
    "Store.files.delete_workspace": lambda root, store: store.files.delete_workspace("w", ()),
    "Draft.publish": lambda root, store: Draft(root / "kept").publish(),
    "Draft.keep": lambda root, store: Draft(root / "kept").keep(),
    "a second connection": lambda root, store: store.engine.connect().close(),
}


@pytest.mark.parametrize("act", list(FORBIDDEN))
def test_forbidden(store, act):
    """Through an endpoint that turns every exception into an answer, as an upload does."""
    api = FastAPI()
    (store.root.parent / "outside").write_text("synthetic")

    @api.post("/act")
    def act_():
        try:
            with store.transaction() as conn:
                conn.execute(workspaces.select())
                FORBIDDEN[act](store.root, store)
                raise RuntimeError
        except Exception:
            raise HTTPException(422, "refused") from None

    assert TestClient(api).post("/act").json() == {"detail": "refused"}


def test_a_second_connection_during_a_read(store):
    with store.read():
        store.engine.connect().close()


def test_allowed(store, tmp_path):
    with store.read():
        store.safe_path("kept", "file").read_text()
        store.files.get("kept", "file").read_text()
        store.one(workspaces, id="w")
    with store.transaction() as conn:
        conn.execute(workspaces.select())
        store.rows(workspaces)
        (tmp_path / "outside").write_text("synthetic")
        with Store(tmp_path / "another").transaction():
            pass
    shutil.rmtree(store.root / "kept")


@pytest.mark.parametrize("name", ["figure.svg", "figure.tif"])
def test_a_result(store, name):
    (store.root / "kept" / "result.json").write_text("{}")
    (store.root / "kept" / "file").rename(store.root / "kept" / name)
    assert store.files.publish_run({"kind": "statistics"}, store.root / "kept") == "kept"
'''


def test_each_forbidden_act_fails_the_test_that_caused_it(tmp_path):
    """The watch of conftest.py, on tests that break the rule on purpose: each act is reported with its place although the
    endpoint has caught the exception, and what is allowed is not. So is a result with a file that the Web service would refuse."""
    (tmp_path / "test_acts.py").write_text(ACTS, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "tests"), os.environ.get("PYTHONPATH", "")]),
           "PYTHONDONTWRITEBYTECODE": "1"}
    run = subprocess.run([sys.executable, "-m", "pytest", "-p", "conftest", "-p", "no:cacheprovider", "-q",
                          f"--rootdir={tmp_path}", f"--basetemp={tmp_path / 'runs'}", "--junitxml=acts.xml", "test_acts.py"],
                         cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    cases = ElementTree.parse(tmp_path / "acts.xml").findall(".//testcase")
    # The tests themselves pass; only the watch reports, at their end.
    assert run.returncode == 1 and cases and not [case for case in cases if case.find("failure") is not None], run.stdout
    reported = {case.get("name"): error.get("message") for case in cases if (error := case.find("error")) is not None}
    expected = {f"test_forbidden[{act}]": {"open of a missing file": "open", "os.open": "open",
                                          "os.rename into it": "os.rename"}.get(act, act)
                for act in re.findall(r'^    "([^"]+)": lambda', ACTS, re.M)}
    expected["test_a_second_connection_during_a_read"] = "a second connection"
    assert re.search(r"A result that the Web service refuses .*: statistics ValueError output_not_allowed figure\.tif\b", reported.pop("test_a_result[figure.tif]", ""))
    assert set(reported) == set(expected), run.stdout
    for name, act in expected.items():
        assert re.search(rf"In an open transaction .*\b{re.escape(act)} at test_acts\.py:\d+", reported[name]), reported[name]
