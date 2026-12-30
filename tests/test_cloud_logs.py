"""What the Web service writes down (cloud/logs.py): nothing that a researcher has named or measured gets there, by whatever way."""

import json
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from cytellect_api.app import create_app
from cytellect_api.cloud import app as cloud_app
from cytellect_api.cloud import logs
from cytellect_api.cloud.objects import StorageError
from cytellect_api.db import CommitUnanswered, Store, workspaces
from fake_containers import cloud, workspace
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from sqlalchemy import select
from statements import KEYS, statement
from test_cloud_app import without_ours

MARK = "zz-marker-HeLa-siNPM1"
ROOT = Path(__file__).parents[1]
NUMBER = "10000000-0000-4000-8000-000000000001"


def lines(text):
    return [json.loads(line) for line in text.splitlines()]


def last(capsys):
    return lines(capsys.readouterr().out)[-1]


# One line

def test_a_line_has_its_names_in_order_and_what_is_the_same_for_all(capsys, monkeypatch):
    monkeypatch.setenv("CYTELLECT_CODE_REVISION", "a" * 40)
    logs.log("job_failed", "ERROR", seconds=1.5, job_id=NUMBER, code="worker_interrupted", count=0, stage=None)
    line = last(capsys)
    assert list(line) == ["time", "severity", "event", "job_id", "code", "version", "instance", "count", "seconds"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", line["time"]) and line["count"] == 0


@pytest.mark.parametrize("name, value", [
    ("workspace_id", MARK), ("job_id", MARK), ("lab_id", f"{NUMBER} {MARK}"), ("request_id", 7),
    ("code", f"{MARK}.tif is missing"), ("code", "核"), ("code", ""), ("code", "a" * 201), ("route", "/a?name=x"), ("where", ["a"]),
    ("count", MARK), ("count", True), ("ms", float("nan")), ("bytes", "12"),
])
def test_a_value_of_another_form_is_not_written(capsys, name, value):
    logs.log("job_failed", **{name: value})
    assert last(capsys)[name] == "invalid"


def test_an_unknown_name_stops_the_tests_and_in_the_service_is_dropped_and_told(capsys, monkeypatch):
    with pytest.raises(ValueError, match="log_field_unknown: file, group"):
        logs.log("job_failed", file=MARK, group=MARK)
    monkeypatch.setenv("CYTELLECT_RUNTIME", "cloud")
    logs.log("job_failed", file=MARK, group=MARK, count=1)
    text = capsys.readouterr().out
    first, second = lines(text)
    assert (first["event"], first["count"]) == ("job_failed", 1) and (second["event"], second["count"]) == ("log_field_dropped", 2) and MARK not in text


def test_the_entry_uses_the_same_names():
    source = (ROOT / "services/app-worker/src/log.ts").read_text(encoding="utf-8")
    names = json.loads(re.search(r"const FIELDS = (\[.*?\]) as const", source)[1])
    assert len(names) > 5 and names == [name for name in logs.FIELDS if name in names]


# What a process says by itself

PROCESS = f"""
import logging, threading, warnings
from cytellect_api.cloud import logs
logs.install()
MARK = "{MARK}"
logging.getLogger("a.library").warning("opened %s", MARK)
logging.getLogger("a.library").info("opened %s", MARK)
try:
    raise ValueError(MARK)
except ValueError:
    logging.getLogger("other").exception(MARK)
warnings.warn(MARK)
def fails():
    raise KeyError(MARK)
thread = threading.Thread(target=fails, name=MARK)
thread.start(); thread.join()
class Falls:
    def __del__(self):
        raise RuntimeError(MARK)
falls = Falls()
del falls
from cytellect_api.config import budget_of
budget_of(MARK, MARK)
"""


def test_nothing_that_a_process_writes_by_itself_has_a_text(tmp_path):
    ended = subprocess.run([sys.executable, "-c", PROCESS], capture_output=True, text=True, cwd=tmp_path)
    assert ended.returncode == 1 and MARK not in ended.stdout + ended.stderr and ended.stderr == ""
    said = [(line["event"], line["severity"], line.get("code"), line.get("error")) for line in lines(ended.stdout)]
    assert said == [("library", "WARNING", "a.library", None), ("library", "ERROR", "other", "ValueError"), ("library", "WARNING", "warnings", "UserWarning"),
                    ("process_error", "ERROR", None, "KeyError"), ("process_error", "ERROR", None, "RuntimeError"),
                    ("process_error", "ERROR", None, "JSONDecodeError")]
    # The last line of our own code, not that of the library where it was raised.
    assert re.fullmatch(r"cytellect_api/config\.py:\d+", lines(ended.stdout)[-1]["where"])


def test_the_commands_go_through_it_and_their_answer_stays_as_it_is(tmp_path):
    ended = subprocess.run([sys.executable, "-c", "import sys; sys.argv = ['cytellect', 'cloud', 'ledger', '--month', '2027-01']\n"
                            "from cytellect_api.cli import main; sys.exit(main())"], capture_output=True, text=True, cwd=tmp_path,
                           env={**without_ours(), "CYTELLECT_RUNTIME": "cloud"})
    assert (ended.returncode, ended.stdout, ended.stderr) == (2, "", "cloud_setting_missing: CYTELLECT_ENVIRONMENT\n")


# Requests

@pytest.fixture
def service(tmp_path):
    from cytellect_api.cloud.cli import prepare_database
    chosen = cloud(tmp_path, identity_keys=KEYS)
    with Store.open(chosen).transaction() as conn:
        prepare_database(conn, chosen.workspace_retention_mode)
    api = create_app(chosen)

    @api.get("/v1/fails/{kind}/{name}")
    def fails(kind: str, name: str):
        raise {"other": RuntimeError(name), "storage": StorageError(name), "value": ValueError(name), "busy": HTTPException(503, "busy_try_again"),
               "refused": HTTPException(404, "not_found")}[kind]

    @api.get("/v1/breaks/{name}")
    def breaks(name: str):
        def pieces():
            yield b"the first"
            raise StorageError(name)
        return StreamingResponse(pieces())

    return api


def test_a_request_leaves_one_line_with_its_route_and_no_address(service, capsys):
    client = TestClient(service, base_url="https://app.example")
    answer = client.get(f"/v1/health?name={MARK}", headers={"x-request-id": NUMBER, "user-agent": MARK, "referer": MARK})
    text = capsys.readouterr().out
    [line] = lines(text)
    assert {name: line[name] for name in ("event", "severity", "route", "method", "status", "request_id")} == {
        "event": "request", "severity": "INFO", "route": "/v1/health", "method": "GET", "status": 200, "request_id": answer.headers["x-request-id"]}
    assert line["ms"] >= 0 and MARK not in text


@pytest.mark.parametrize("kind, status, error", [("other", 500, "RuntimeError"), ("storage", 503, "StorageError"), ("busy", 503, "HTTPException"),
                                                 ("value", 422, "ValueError"), ("refused", 404, None)])
def test_a_failure_can_be_followed_to_its_type_and_not_to_its_text(service, capsys, kind, status, error):
    answer = TestClient(service, base_url="https://app.example", raise_server_exceptions=False).get(f"/v1/fails/{kind}/{MARK}")
    written = capsys.readouterr()
    [line] = lines(written.out)
    assert answer.status_code == line["status"] == status and line.get("error") == error and line["route"] == "/v1/fails/{kind}/{name}"
    assert line["severity"] == ("ERROR" if status >= 500 else "INFO") and MARK not in written.out + written.err + answer.text


def test_an_answer_that_breaks_off_is_a_failure(service, capsys):
    """Its state has been sent already, and nobody is asked for another answer."""
    TestClient(service, base_url="https://app.example", raise_server_exceptions=False).get(f"/v1/breaks/{MARK}")
    text = capsys.readouterr().out
    [line] = lines(text)
    assert (line["severity"], line["status"], line["error"], line["route"]) == ("ERROR", 200, "StorageError", "/v1/breaks/{name}") and MARK not in text


@pytest.mark.parametrize("error", [HTTPException(503, "busy_try_again"), CommitUnanswered()], ids=lambda error: type(error).__name__)
def test_a_failure_before_the_route_can_be_followed_too(service, capsys, monkeypatch, error):
    """The guard of the uploads asks the database before any route does."""
    def fails(*_, **__):
        raise error

    monkeypatch.setattr(service.state.store, "one", fails)
    answer = TestClient(service, base_url="https://app.example").post(f"/v1/workspaces/{NUMBER}/tables", headers={
        "origin": service.state.settings.app_origin, "x-cytellect-request": "1", "x-cytellect-identity": statement()})
    line = last(capsys)
    assert answer.status_code == line["status"] == 503 and line["error"] == type(error).__name__ and line["where"].startswith("cytellect_api/")


def test_what_stands_in_the_address_in_place_of_a_number_is_not_written(service, capsys):
    client = TestClient(service, base_url="https://app.example")
    for path in (f"/v1/workspaces/{MARK}", f"/v1/{MARK}", f"/{MARK}?{MARK}"):
        client.get(path, headers={"x-request-id": MARK})
    text = capsys.readouterr().out
    assert MARK not in text and [(line["route"], line.get("workspace_id")) for line in lines(text)] == [
        ("/v1/workspaces/{wid}", "invalid"), ("unmatched", None), ("unmatched", None)]


def test_somebody_who_asks_for_the_analysis_of_another_laboratory_is_noted(service, capsys):
    wid = workspace(service.state.store, "20000000-0000-4000-8000-000000000002")
    said = statement()
    answer = TestClient(service, base_url="https://app.example").get(f"/v1/workspaces/{wid}", headers={"x-cytellect-identity": said})
    refused, asked = lines(capsys.readouterr().out)
    assert answer.status_code == asked["status"] == 404 and asked["lab_id"] != "20000000-0000-4000-8000-000000000002"
    assert (refused["event"], refused["workspace_id"], refused["request_id"]) == ("cross_lab_refused", wid, asked["request_id"])


def test_a_write_that_waited_long_is_noted(service, capsys):
    for seconds in (0.0999, 0.1234):
        service.state.store.on_lock_wait(seconds)
    assert [(line["event"], line["ms"]) for line in lines(capsys.readouterr().out)] == [("db_lock_wait", 123)]


def test_the_pc_version_writes_nothing(tmp_path, capsys):
    from cytellect_api.config import Settings
    api = create_app(Settings(tmp_path))
    with api.state.store.read() as conn:
        conn.execute(select(workspaces.c.id)).all()
    TestClient(api).get(f"/v1/workspaces/{MARK}")
    assert capsys.readouterr().out == ""


# The service for errors

@pytest.fixture
def sent(monkeypatch):
    sentry_sdk = pytest.importorskip("sentry_sdk")
    from sentry_sdk.transport import Transport
    kept = []

    class Kept(Transport):
        def capture_envelope(self, envelope):
            kept.append(envelope.serialize().decode())

    monkeypatch.setattr(logs, "report", logs.report)
    monkeypatch.setattr(logs, "flush", logs.flush)
    logs.report_to("https://key@errors.invalid/1", transport=Kept)
    yield kept
    sentry_sdk.get_client().close()
    sentry_sdk.init()


def test_the_service_for_errors_is_told_the_type_and_the_place_alone(service, capsys, sent, monkeypatch):
    monkeypatch.setenv("CYTELLECT_ENVIRONMENT", "staging")
    client = TestClient(service, base_url="https://app.example", raise_server_exceptions=False)
    for kind in ("value", "refused"):
        client.get(f"/v1/fails/{kind}/{MARK}?{MARK}")
    assert sent == []
    client.get(f"/v1/fails/other/{MARK}?{MARK}", headers={"x-request-id": NUMBER, "cookie": MARK})
    [told] = sent
    event = json.loads(told.splitlines()[-1])
    assert MARK not in told and event["exception"]["values"][0]["type"] == "RuntimeError" and event["tags"] == {"request_id": NUMBER}
    assert event["environment"] == "staging" and event.keys() <= {
        "event_id", "timestamp", "platform", "level", "release", "environment", "exception", "tags"}


def test_an_answer_that_breaks_off_is_told_too(service, sent):
    TestClient(service, base_url="https://app.example", raise_server_exceptions=False).get(f"/v1/breaks/{MARK}")
    [told] = sent
    assert MARK not in told and json.loads(told.splitlines()[-1])["exception"]["values"][0]["type"] == "StorageError"


def test_the_errors_are_sent_before_the_server_ends(service, monkeypatch):
    waited = []
    monkeypatch.setattr(logs, "flush", lambda: waited.append(True))
    with TestClient(service, base_url="https://app.example"):
        assert waited == []
    assert waited == [True]


@pytest.fixture
def slow_receiver():
    """A service for errors that answers later than a process needs to end."""
    kept = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            time.sleep(0.4)
            kept.append(self.rfile.read(int(self.headers["content-length"])))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Receiver) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://key@127.0.0.1:{server.server_port}/1", kept
        server.shutdown()


def test_an_error_that_ends_the_process_is_sent_to_the_address_among_the_secrets(tmp_path, slow_receiver):
    """As Cloud Run starts it: the address is in CYTELLECT_SECRETS alone."""
    pytest.importorskip("sentry_sdk")
    address, kept = slow_receiver
    program = ("from cytellect_api.cloud import start\nstart.check_cloud_settings = lambda: None\nstart.prepare()\n"
               "raise RuntimeError('a private name')")
    ended = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, cwd=tmp_path,
                           env={**without_ours(), "CYTELLECT_SECRETS": json.dumps({"CYTELLECT_ERROR_DSN": address})})
    assert ended.returncode == 1 and json.loads(ended.stdout.splitlines()[0])["event"] == "process_error" and "a private name" not in ended.stdout + ended.stderr
    assert len(kept) == 1


def test_a_message_without_an_error_is_not_sent(service, sent):
    import sentry_sdk
    sentry_sdk.capture_message(MARK)
    sentry_sdk.add_breadcrumb(message=MARK)
    assert sent == []


@pytest.mark.parametrize("address", [None, "https://key@errors.invalid/1"])
def test_the_reporter_is_not_loaded_before_the_first_error(tmp_path, address):
    ended = subprocess.run([sys.executable, "-c", "import sys; from cytellect_api.cloud import logs; logs.install(); logs.connect(); print('sentry_sdk' in sys.modules)"],
                           capture_output=True, text=True, cwd=tmp_path,
                           env={**without_ours(), **({"CYTELLECT_ERROR_DSN": address} if address else {})})
    assert ended.stdout == "False\n"


def test_an_address_that_is_none_does_not_stop_the_service_and_is_not_shown(tmp_path):
    pytest.importorskip("sentry_sdk")
    ended = subprocess.run([sys.executable, "-c", "from cytellect_api.cloud import logs; logs.install(); logs.connect(); print('goes on'); raise RuntimeError"], capture_output=True, text=True,
                           cwd=tmp_path, env={**without_ours(), "CYTELLECT_ERROR_DSN": MARK})
    begun, *said = ended.stdout.splitlines()
    assert begun == "goes on" and MARK not in ended.stdout + ended.stderr
    assert [(line["event"], line["error"]) for line in map(json.loads, said)] == [("process_error", "RuntimeError"), ("process_error", "BadDsn")]


FIRST = """
import threading, time
from cytellect_api.cloud import logs

class Late:
    def __del__(self):
        raise KeyError

def report_to(address):
    time.sleep(0.5)
    Late()
    logs.report = lambda error: told.append((type(error).__name__, logs.REQUEST_ID.get()))

told, logs.report_to = [], report_to
logs.install()
logs.connect()
logs.REQUEST_ID.set("one")
begun = time.monotonic()
logs.report(ValueError())
waited = time.monotonic() - begun
for thread in threading.enumerate():
    if thread is not threading.main_thread():
        thread.join()
logs.report(TypeError())
print(waited < 0.4, told)
"""


def test_the_first_error_holds_nobody_up_and_one_that_arises_while_the_reporter_is_loaded_waits_for_nothing(tmp_path):
    """Python raises the error of a `__del__` in whatever thread the object ends, here in the one that loads."""
    ended = subprocess.run([sys.executable, "-c", FIRST], capture_output=True, text=True, cwd=tmp_path, timeout=60,
                           env={**without_ours(), "CYTELLECT_ERROR_DSN": "an address"})
    assert ended.returncode == 0 and ended.stdout.splitlines()[-1] == "True [('ValueError', 'one'), ('KeyError', None), ('TypeError', 'one')]", ended.stderr


def test_the_number_of_a_request_is_that_of_the_answer():
    assert cloud_app.REQUEST_ID is logs.REQUEST_ID
