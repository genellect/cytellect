"""What the Web service changes in the API (docs/drafts/cloud-migration/contracts.md §1, §2, §8 and §10): the settings without which
it does not start, the routes it removes, /v1/ready, and the number and the version on every answer. The PC version has none of
it. No database server is needed; test_postgres.py starts the same API on PostgreSQL."""

import ast
import asyncio
import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import Future
from pathlib import Path

import httpx
import postgres_store
import pytest
import statements
from alembic.script import ScriptDirectory
from cytellect_api import cli, config
from cytellect_api.app import create_app
from cytellect_api.cloud import app as cloud_app
from cytellect_api.cloud.cli import OtherRetention, prepare_database
from cytellect_api.config import Settings
from cytellect_api.db import Store, migrations, schema_head, sessions
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, OperationalError, ProgrammingError

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://app.example"
HEADERS = {"origin": ORIGIN, "x-cytellect-request": "1"}
COMMIT = "0123456789abcdef0123456789abcdef01234567"
ADDRESS = "postgresql+psycopg://service:a-password@db.invalid/cytellect"
VERIFIED = ADDRESS + "?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt"
RETENTION = {"staging": "ttl", "production": "manual"}
NUMBER = "10000000-0000-4000-8000-000000000001"
TICKETS = "A" * 43  # The base64url of 32 bytes.


def configured(environment, folder):
    """All that the Web service needs, by the names of the environment variables. The second address is for a migration alone."""
    address = VERIFIED if environment == "production" else ADDRESS + "?sslmode=require"
    return {"CYTELLECT_RUNTIME": "cloud", "CYTELLECT_ENVIRONMENT": environment, "CYTELLECT_APP_ORIGIN": ORIGIN,
            "CYTELLECT_DATABASE_URL": address, "CYTELLECT_DATABASE_DIRECT_URL": address + "&application_name=direct",
            "CYTELLECT_DATA_DIR": str(folder / "data"), "CYTELLECT_WORKSPACE_RETENTION_MODE": RETENTION[environment],
            "CYTELLECT_OBJECT_ENDPOINT": "https://storage.example", "CYTELLECT_OBJECT_BUCKET": "bucket-1",
            "CYTELLECT_OBJECT_ACCESS_KEY_ID": "an-id", "CYTELLECT_OBJECT_SECRET_ACCESS_KEY": "a-password",
            "CYTELLECT_CODE_REVISION": COMMIT, "CYTELLECT_IDENTITY_KEYS": statements.KEYS, "CYTELLECT_TICKET_KEY": TICKETS,
            "CYTELLECT_BUDGET_USD": json.dumps({environment: 1}), "CYTELLECT_MAINTENANCE_CALLERS": "tick@example.invalid",
            **({"CYTELLECT_RETENTION_SECONDS": "2592000"} if environment == "staging" else {})}


def without_ours():
    """The environment variables of this computer but ours, which a developer has set (CONTRIBUTING.md)."""
    return {name: value for name, value in os.environ.items() if not name.startswith("CYTELLECT_")}


COMMANDS = {"serve": ["serve", "--host", "0.0.0.0", "--port", "8080"], "migrate": ["cloud", "migrate"]}


@pytest.fixture
def run(monkeypatch, capsys):
    """Runs one of the COMMANDS with these environment variables of ours and no others: its exit code, what it wrote, and what it
    then began, a server or a migration."""
    def run(command, values):
        began = []

        def migrate(*asked):
            began.append(asked)
            return {}

        with monkeypatch.context() as patch:
            for name in os.environ.keys() - without_ours().keys():
                patch.delenv(name)
            for name, value in values.items():
                patch.setenv(name, value)
            patch.setattr("uvicorn.run", lambda application, **options: began.append((application, options)))
            patch.setattr("cytellect_api.cloud.cli.migrate", migrate)
            patch.setattr("sys.argv", ["cytellect", *COMMANDS[command]])
            code = cli.main()
        return code, *capsys.readouterr(), began
    return run


def within(seconds, call):
    """What `call` returns. When it takes longer the test fails, and is not held up."""
    answer: Future = Future()

    def ask():
        try:
            answer.set_result(call())
        except BaseException as error:
            answer.set_exception(error)

    threading.Thread(target=ask, daemon=True).start()
    return answer.result(seconds)


def service(folder, **settings):
    """The API of the Web service, on the database of the tests."""
    return create_app(Settings(folder, **{
        "app_origin": ORIGIN, "workspace_retention_mode": "manual", "runtime": "cloud", "environment": "production",
        "code_revision": COMMIT, "identity_keys": statements.KEYS, **settings}))


def signed_in(app, **about):
    """Someone whom the entry names to this API."""
    statement = statements.statement(environment=app.state.settings.environment, **about)
    return TestClient(app, base_url=ORIGIN, headers={**HEADERS, statements.HEADER: statement})


def operations(app):
    return {(method, route.path) for route in app.routes for method in route.methods}


def answers(response):
    return response.status_code, response.json()["detail"]


# The start

LATE = ("matplotlib", "scipy", "skimage", "pandas", "statsmodels", "boto3", "sentry_sdk", "modal", "cytellect_worker")
START = f"""
import sys, uvicorn
from cytellect_api import cli

def run(application, **options):
    from fastapi.testclient import TestClient
    config = uvicorn.Config(application, factory=options["factory"])
    config.load()
    with TestClient(config.loaded_app) as client:  # With what it does once it has started.
        assert client.get("/v1/health").status_code == 200

uvicorn.run = run
sys.argv = ["cytellect", "serve"]
cli.main()
print(*sorted({{*{LATE}}} & {{*sys.modules}}))
"""


def test_the_start_takes_along_nothing_that_the_first_answer_does_not_need(tmp_path):
    """While no container runs, everyone who comes waits for the start. In Cloud Run each file that it reads costs far more than on this
    computer, and these are thousands. Whoever draws, measures, detects or asks the object storage imports them in the function that does it."""
    pytest.importorskip("psycopg")
    values = {**configured("staging", tmp_path), "MODAL_TOKEN_ID": "a", "MODAL_TOKEN_SECRET": "b"}
    ended = subprocess.run([sys.executable, "-c", START], capture_output=True, text=True, cwd=ROOT, env={**without_ours(), **values})
    assert (ended.returncode, ended.stdout.splitlines()[-1:]) == (0, [""]), (ended.stdout, ended.stderr)


def connected(pool):
    """Once the start has opened its connection to the database, which it does in a thread."""
    until = time.monotonic() + 10
    while not pool.checkedin() and time.monotonic() < until:
        time.sleep(0.02)
    return pool.checkedin() == 1 and not pool.checkedout()


@postgres_store.on_postgres
def test_the_connection_to_the_database_is_there_before_the_first_request(tmp_path):
    app = service(tmp_path)
    engine = app.state.store.engine
    engine.dispose()
    with TestClient(app, base_url=ORIGIN):
        assert connected(engine.pool)


# The settings

@pytest.mark.parametrize("environment", RETENTION)
def test_the_service_starts_with_all_its_settings(run, tmp_path, monkeypatch, environment):
    values = configured(environment, tmp_path)
    code, shown, reason, started = run("serve", values)
    assert (code, shown, reason) == (None, "", "")
    assert [(application, options["host"], options["port"]) for application, options in started] == [
        ("cytellect_api.app:create_app", "0.0.0.0", 8080)]
    assert run("migrate", values) == (0, "{}\n", "", [(values["CYTELLECT_DATABASE_DIRECT_URL"], RETENTION[environment])])
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    settings = Settings.from_env()
    assert (settings.runtime, settings.environment, settings.code_revision) == ("cloud", environment, COMMIT)
    assert (settings.app_origin, settings.database_url) == (ORIGIN, values["CYTELLECT_DATABASE_URL"])
    assert (settings.object_endpoint, settings.object_bucket, settings.object_region) == ("https://storage.example", "bucket-1", "auto")
    assert (settings.object_access_key_id, settings.object_secret_access_key) == ("an-id", "a-password")
    assert settings.file_cache_bytes == 256 * 1024**2
    monkeypatch.setenv("CYTELLECT_OBJECT_REGION", "apac")
    monkeypatch.setenv("CYTELLECT_FILE_CACHE_BYTES", "1000")
    assert (Settings.from_env().object_region, Settings.from_env().file_cache_bytes) == ("apac", 1000)
    assert (settings.dispatch_mode, settings.cpu_containers, settings.gpu_containers, settings.ticket_key) == ("push", 9, 4, TICKETS)
    for mode, cpu, gpu in (("pull", "27", "0"), ("off", "1", "12"), ("push", "999", "")):
        for name, value in (("DISPATCH_MODE", mode), ("CPU_CONTAINERS", cpu), ("GPU_CONTAINERS", gpu)):
            monkeypatch.setenv(f"CYTELLECT_{name}", value)
        chosen = Settings.from_env()
        assert (chosen.dispatch_mode, chosen.cpu_containers, chosen.gpu_containers) == (mode, int(cpu), int(gpu or 4))
    assert not {"an-id", "a-password"} & set(re.findall(r"[a-z-]+", repr(settings))) and TICKETS not in repr(settings)
    assert settings.identity_keys == statements.KEYS
    assert settings.retention_policy == {"staging": {"retention_mode": "ttl", "retention_hours": 720},
                                         "production": {"retention_mode": "manual", "retention_hours": None}}[environment]


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize(("environment", "name"), [
    # Where an environment is named, so is the runtime.
    *((environment, name) for environment in RETENTION for name in ("CYTELLECT_RUNTIME", *config.CLOUD_REQUIRED)),
    ("staging", "CYTELLECT_RETENTION_SECONDS")])
def test_a_missing_setting_stops_the_start_and_only_its_name_is_shown(run, tmp_path, command, environment, name):
    values = configured(environment, tmp_path)
    assert name in values
    for value in (None, ""):
        less = {key: kept for key, kept in values.items() if key != name} | ({} if value is None else {name: value})
        assert run(command, less) == (2, "", f"cloud_setting_missing: {name}\n", [])


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize(("environment", "name", "value"), [
    *(("production", "CYTELLECT_RUNTIME", value) for value in ("local", "clowd", "Cloud", "cloud ")),
    *(("production", "CYTELLECT_ENVIRONMENT", value) for value in ("live", "prod", "Production")),
    *(("production", "CYTELLECT_APP_ORIGIN", value) for value in (
        "http://app.example", "https://", "https://app.example/workspace", "https://APP.example", "https://someone@app.example",
        "https://app.example, https://other.example", "app.example", "https://.", "https://app..example",
        *(f"https://app.example:{port}" for port in ("", "443", "0", "08443", "65536", "99999", "port")))),
    *(("staging", "CYTELLECT_DATABASE_URL", value) for value in (
        "db.invalid", "postgresql+psycopg://service:a-password@db.invalid:port/cytellect?sslmode=require",
        "postgresql://service:a-password@db.invalid/cytellect?sslmode=require", "sqlite:///cytellect.sqlite?sslmode=require",
        ADDRESS, *(f"{ADDRESS}?sslmode={mode}" for mode in ("", "disable", "allow", "prefer", "require&sslmode=disable")))),
    *(("production", "CYTELLECT_DATABASE_URL", value) for value in (
        ADDRESS, f"{ADDRESS}?sslmode=require", f"{ADDRESS}?sslmode=verify-full", f"{ADDRESS}?sslmode=verify-full&sslrootcert=system",
        VERIFIED.replace("verify-full", "verify-ca"), f"{VERIFIED}&sslmode=disable", VERIFIED.replace("+psycopg", ""))),
    pytest.param("production", "CYTELLECT_DATA_DIR", str(ROOT / "data"), id="data-in-the-checkout"),
    *(("production", "CYTELLECT_OBJECT_ENDPOINT", value) for value in (
        "http://storage.example", "storage.example", "https://storage.example/", "https://storage.example/bucket-1",
        "https://someone@storage.example", "https://storage.example?a=b")),
    *(("production", "CYTELLECT_OBJECT_BUCKET", value) for value in (
        "b", "Bucket", "bucket.example", "bucket/labs", "-bucket", "bucket-", "a bucket", "b" * 64)),
    *(("production", name, value) for name in ("CYTELLECT_OBJECT_ACCESS_KEY_ID", "CYTELLECT_OBJECT_SECRET_ACCESS_KEY")
      for value in ("a-password\n", "a password", "パスワード")),
    ("production", "CYTELLECT_WORKSPACE_RETENTION_MODE", "ttl"),
    ("staging", "CYTELLECT_WORKSPACE_RETENTION_MODE", "manual"),
    ("staging", "CYTELLECT_RETENTION_SECONDS", "86400"),
    *(("production", "CYTELLECT_CODE_REVISION", value) for value in ("main", COMMIT[:-1], COMMIT + "0", COMMIT.upper())),
    *(("production", "CYTELLECT_TICKET_KEY", value) for value in ("a-secret", TICKETS[:-1], TICKETS + "A", TICKETS[:-1] + "+")),
    *(("staging", "CYTELLECT_MAINTENANCE_CALLERS", value) for value in ("tick", "a@example.invalid,", "a@example.invalid, b@example.invalid")),
    *(("staging", "CYTELLECT_BUDGET_USD", value) for value in ("1", "{}", '{"production": 1}', '{"staging": "1"}', '{"staging": -1}', '{"staging": NaN}', '{"staging": true}', "{")),
    *(("staging", "CYTELLECT_DISPATCH_MODE", value) for value in ("on", "Push", "push ")),
    *(("staging", "CYTELLECT_CPU_CONTAINERS", value) for value in ("0", "-1", "9.5", "09", "nine", "1000")),
    *(("staging", "CYTELLECT_GPU_CONTAINERS", value) for value in ("-1", "4 ", "many")),
    # test_cloud_identity.py has the other key sets that are refused.
    *(("production", "CYTELLECT_IDENTITY_KEYS", value) for value in ("a-secret", "{}", '{"keys": []}')),
    # Too short to be random enough, or no key at all: what the relay knows of it is a plain setting.
    *(("staging", "CYTELLECT_PROPOSAL_TOKEN", value) for value in ("a-secret", "k" * 42, "k" * 42 + " ", "k" * 43 + "\n", "k" * 201)),
    *(("production", "CYTELLECT_DESKTOP_OWNER", value) for value in ("true", "True")),
])
def test_a_setting_of_another_form_stops_the_start_and_its_value_is_not_shown(
        run, tmp_path, monkeypatch, command, environment, name, value):
    values = {**configured(environment, tmp_path), name: value}
    assert run(command, values) == (2, "", f"cloud_setting_invalid: {name}\n", [])
    for key, kept in values.items():
        monkeypatch.setenv(key, kept)
    with pytest.raises(ValueError) as raised:
        Settings.from_env()
    # No earlier error, whose text could hold the value, is shown with it.
    assert raised.value.__cause__ is None and (raised.value.__context__ is None or raised.value.__suppress_context__)


@pytest.mark.parametrize("sent", ["https://app.example", "https://app.example:8443", "https://a-1.app.example:65535", "https://localhost:80"])
def test_an_origin_is_that_which_a_browser_sends(run, tmp_path, sent):
    for given in (sent, sent + "/"):
        assert run("serve", {**configured("staging", tmp_path), "CYTELLECT_APP_ORIGIN": given})[2] == ""
    client = TestClient(service(tmp_path, app_origin=sent), base_url=sent)
    assert answers(client.post("/v1/workspaces", headers={**HEADERS, "origin": sent})) == (401, "session_required")


def test_a_setting_that_is_refused_while_the_api_is_built_ends_the_command_the_same_way(tmp_path, monkeypatch, capsys):
    """A real server calls create_app, and passes its error on."""
    def refuse():
        raise ValueError("cloud_setting_invalid: CYTELLECT_APP_ORIGIN")

    for name, value in configured("staging", tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("cytellect_api.app.create_app", refuse)
    monkeypatch.setattr("sys.argv", ["cytellect", "serve", "--port", "0"])
    assert cli.main() == 2 and capsys.readouterr().err.endswith("cloud_setting_invalid: CYTELLECT_APP_ORIGIN\n")


def test_other_errors_of_the_command_stay_what_they_are(run, tmp_path):
    with pytest.raises(ValueError, match="CYTELLECT_DATA_DIR must explicitly name"):
        run("serve", {"CYTELLECT_DATA_DIR": ""})
    with pytest.raises(ValueError, match="workspace_retention_mode_invalid"):
        run("serve", {"CYTELLECT_DATA_DIR": str(tmp_path), "CYTELLECT_WORKSPACE_RETENTION_MODE": "unlimited"})


def test_a_pc_starts_as_before_whatever_the_other_settings_say(tmp_path, monkeypatch):
    monkeypatch.setenv("CYTELLECT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("CYTELLECT_CODE_REVISION", raising=False)
    assert (Settings.from_env().runtime, Settings.from_env().code_revision) == ("local", "")
    for name, value in configured("production", tmp_path).items():
        monkeypatch.setenv(name, value)
    # The two that say what runs, and where, are of the Web service alone.
    monkeypatch.setenv("CYTELLECT_RUNTIME", "")
    monkeypatch.setenv("CYTELLECT_ENVIRONMENT", "")
    # A laboratory's own server still deletes what nobody uses.
    with pytest.raises(ValueError, match="workspace_retention_manual_requires_loopback"):
        Settings.from_env()
    monkeypatch.setenv("CYTELLECT_APP_ORIGIN", "http://127.0.0.1:8765")
    assert (Settings.from_env().runtime, Settings.from_env().workspace_retention_mode) == ("local", "manual")


# Who may ask in which environment the service runs (contracts.md §1.1), with the reason. Staging and production take the same
# images, refuse with the same words and calculate alike; an answer that asked for the environment could differ.
READS_THE_ENVIRONMENT = {
    "services/api/src/cytellect_api/config.py": "checks the settings that the service needs",
    "services/api/src/cytellect_api/cloud/dispatch.py": "a ticket of one environment opens nothing in the other",
    "services/api/src/cytellect_api/cloud/worker_routes.py": "a ticket of one environment opens nothing in the other",
    "services/api/src/cytellect_api/cloud/app.py": "tells the layer that reads the statements",
    "services/api/src/cytellect_api/cloud/logs.py": "names it to the service for errors",
    "services/api/src/cytellect_api/cloud/identity.py": "a statement for one environment opens nothing in the other",
}


def reads_the_environment(source):
    """By its name as an environment variable, or as a field of Settings."""
    return any(isinstance(node, ast.Attribute) and node.attr == "environment"
               or isinstance(node, ast.Constant) and node.value in ("CYTELLECT_ENVIRONMENT", "environment")
               for node in ast.walk(ast.parse(source)))


def sources(*patterns):
    return {path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
            for pattern in patterns for path in ROOT.glob(pattern) if "node_modules" not in path.parts}


def test_only_the_listed_places_read_the_environment():
    for found in ('settings.environment == "staging"', 'os.environ["CYTELLECT_ENVIRONMENT"]', 'getattr(settings, "environment")'):
        assert reads_the_environment(found)
    assert not reads_the_environment("import os\nos.environ\nenvironment = 1\ndef environment(): pass\n")
    python = sources("services/*/src/**/*.py", "packages/*/src/**/*.py")
    screens = sources("services/*/src/**/*.ts", "apps/web/src/**/*.ts*")
    assert "services/worker/src/cytellect_worker/main.py" in python and "services/app-worker/src/index.ts" in screens
    assert {path for path, source in python.items() if reads_the_environment(source)} | {
        path for path, source in screens.items() if "CYTELLECT_ENVIRONMENT" in source} == set(READS_THE_ENVIRONMENT)


def test_the_calculations_do_not_know_where_they_run():
    assert not [path for path, source in sources("packages/analysis/src/**/*.py").items() if "CYTELLECT_RUNTIME" in source]


# The routes

ASKED_BY_CONTAINERS = ("start", "claim", "heartbeat", "outputs", "reading", "finish")  # services/app-worker/src/route.ts lets these through


def test_the_service_has_the_routes_of_the_pc_version_but_seven(tmp_path):
    here, there = create_app(Settings(tmp_path / "pc")), service(tmp_path / "service")
    removed = {("POST", "/v1/invitations/redeem"): 404, ("DELETE", "/v1/session"): 405,
              ("POST", "/v1/workspaces/{wid}/fields"): 405,
              ("PUT", "/v1/workspaces/{wid}/imports/{iid}/files/{number}"): 405, ("POST", "/v1/intake/inspect"): 404,
              ("POST", "/v1/workspaces/{wid}/region-fields"): 405, ("POST", "/v1/workspaces/{wid}/region-fields/ome"): 404}
    assert operations(here) - operations(there) == set(removed)
    assert operations(there) - operations(here) == {("GET", "/v1/ready"), ("GET", "/v1/jobs/{jid}/files/{name}/link"),
                                                      *(("POST", f"/v1/workspaces/{{wid}}/imports/{{iid}}/{name}") for name in ("addresses", "arrived")),
                                                      ("POST", "/v1/internal/maintenance/tick"),
                                                      *(("POST", f"/v1/internal/worker/{name}") for name in ASKED_BY_CONTAINERS)}
    assert [route.path for route in there.routes if not route.include_in_schema] == [  # No screen asks for them.
        "/v1/ready", "/v1/internal/maintenance/tick", *(f"/v1/internal/worker/{name}" for name in ASKED_BY_CONTAINERS)]
    client = signed_in(there)
    wid = client.post("/v1/workspaces", json={"title": "w"}).json()["id"]
    for (method, path), status in removed.items():
        request = {"files": {"dapi": ("dapi.tif", b"", "image/tiff")}} if path.endswith(("fields", "/ome", "/inspect")) else {"json": {"token": "x" * 40}}
        assert client.request(method, path.replace("{wid}", wid), **request).status_code == status, path
    # The others of the same paths stay.
    assert client.get(f"/v1/workspaces/{wid}/fields").json() == [] and client.get("/v1/session").status_code == 200


def test_a_route_that_got_another_name_does_not_stay(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud_app, "REMOVED_ROUTES", (*cloud_app.REMOVED_ROUTES, ("POST", "/v1/invitations/accept")))
    with pytest.raises(RuntimeError, match="cloud_route_missing: POST /v1/invitations/accept"):
        service(tmp_path)


def test_the_pc_version_has_the_routes_of_its_contract_and_no_header_of_the_service(tmp_path):
    app = create_app(Settings(tmp_path, app_origin=ORIGIN, code_revision=COMMIT))
    contract = json.loads((ROOT / "packages/contracts/openapi.json").read_text(encoding="utf-8"))
    assert operations(app) == {(method.upper(), path) for path, methods in contract["paths"].items() for method in methods}
    client = TestClient(app, base_url=ORIGIN)
    for response in (client.get("/v1/health", headers={"x-request-id": NUMBER}), client.get("/v1/ready"),
                     client.post("/v1/workspaces"), client.post("/v1/workspaces", headers=HEADERS)):
        assert not {"x-request-id", "x-cytellect-version"} & set(response.headers)
    assert client.get("/v1/ready").status_code == 404
    # It has no route below this path, and answers there as it does to every request from another site.
    assert answers(client.post("/v1/internal/maintenance/tick")) == (403, "origin_or_csrf_invalid")


# /v1/ready

def asked(app):
    return TestClient(app, base_url=ORIGIN).get("/v1/ready")


def test_ready_answers_from_the_database_as_it_is_now(tmp_path):
    """Asked again each time: when the database has been prepared, the same process is ready."""
    app = service(tmp_path)
    engine, newest = app.state.store.engine, schema_head()

    def change(statement):
        with engine.begin() as conn:
            conn.exec_driver_sql(statement)

    ready = {"status": "ready", "version": COMMIT, "schema": newest}
    assert (asked(app).status_code, asked(app).json()) == (200, ready)
    change("UPDATE alembic_version SET version_num = '0001'")
    assert answers(asked(app)) == (503, "schema_outdated")
    # Newer than this version, which was put back in place of a later one.
    change("UPDATE alembic_version SET version_num = '9999'")
    assert (asked(app).status_code, asked(app).json()) == (200, {**ready, "schema": "9999"})
    change(f"UPDATE alembic_version SET version_num = '{newest}'")
    change("UPDATE retention_policy SET mode = 'ttl'")  # The database of staging.
    assert answers(asked(app)) == (503, "retention_policy_missing")
    change("DELETE FROM retention_policy")
    assert answers(asked(app)) == (503, "retention_policy_missing")
    change("DROP TABLE retention_policy")
    change("DELETE FROM alembic_version")
    assert answers(asked(app)) == (503, "schema_outdated")
    change("DROP TABLE alembic_version")  # An empty database.
    assert answers(asked(app)) == (503, "schema_outdated")
    assert TestClient(app, base_url=ORIGIN).get("/v1/health").status_code == 200


def test_the_numbers_of_the_migrations_can_be_compared_as_they_are_written():
    """Each has four digits and a higher one than that before it, in the names of the files and in the chain. A number can be free
    for a while: that of a change that is not merged yet."""
    names = [path.name.split("_")[0] for path in sorted((ROOT / "services/api/src/cytellect_api/migrations/versions").glob("*.py"))]
    chain = [script.revision for script in ScriptDirectory.from_config(migrations()).walk_revisions()][::-1]
    assert names == chain == sorted(set(chain)) and all(re.fullmatch("[0-9]{4}", number) for number in chain)
    assert chain[0] == "0001" and chain[-1] == schema_head()


@pytest.mark.parametrize("error", [
    HTTPException(503, "busy_try_again"), OperationalError("", None, None), ProgrammingError("", None, None)], ids=lambda error: type(error).__name__)
def test_a_database_that_cannot_be_asked_is_unreachable(tmp_path, monkeypatch, error):
    app = service(tmp_path)

    def refuse():
        raise error

    monkeypatch.setattr(app.state.store, "_connection", refuse)
    assert answers(asked(app)) == (503, "database_unreachable")


def test_ready_answers_in_time_when_the_database_does_not(tmp_path, monkeypatch):
    """Before those who ask give up: the monitors wait for 10 seconds (docs/drafts/cloud-migration/runbooks.md, §2)."""
    assert 0 < cloud_app.ANSWER_SECONDS < cloud_app.READY_SECONDS <= 5
    monkeypatch.setattr(cloud_app, "READY_SECONDS", 0.3)
    app, answer = service(tmp_path), threading.Event()
    connection = app.state.store._connection

    def silent():
        assert answer.wait(60)
        return connection()

    monkeypatch.setattr(app.state.store, "_connection", silent)
    with TestClient(app, base_url=ORIGIN) as client:  # One server for all the requests.
        try:
            for _ in range(3):
                assert answers(within(20, lambda: client.get("/v1/ready"))) == (503, "database_unreachable")
            assert client.get("/v1/health").status_code == 200
        finally:
            answer.set()
        monkeypatch.setattr(cloud_app, "READY_SECONDS", 20)
        assert client.get("/v1/ready").status_code == 200


class Line:
    """A way to the database of the tests. When it falls silent, its connections stay open and carry nothing more."""

    def __init__(self):
        self.target = make_url(postgres_store.URL)
        self.sockets, self.silences, self.new_ones_are_silent = [], [], False
        self.entry = socket.create_server(("127.0.0.1", 0))
        threading.Thread(target=self._accept, daemon=True).start()

    def address(self, folder):
        url = make_url(postgres_store.address(folder)).set(host="127.0.0.1", port=self.entry.getsockname()[1])
        return url.render_as_string(hide_password=False)

    def fall_silent(self):
        for silence in self.silences:
            silence.set()

    def _accept(self):
        while True:
            try:
                near, _ = self.entry.accept()
            except OSError:
                return
            far, silence = socket.create_connection((self.target.host, self.target.port or 5432)), threading.Event()
            if self.new_ones_are_silent:
                silence.set()
            self.sockets += near, far
            self.silences.append(silence)
            for source, sink in ((near, far), (far, near)):
                threading.Thread(target=self._carry, args=(source, sink, silence), daemon=True).start()

    def _carry(self, source, sink, silence):
        try:
            while (data := source.recv(65536)) and not silence.is_set():
                sink.sendall(data)
        except OSError:
            pass
        if not silence.is_set():
            sink.close()

    def close(self):
        """Whoever still waits hears of it."""
        for one in (self.entry, *self.sockets):
            with contextlib.suppress(OSError):
                one.shutdown(socket.SHUT_RDWR)
            one.close()


@pytest.fixture
def line():
    if not make_url(postgres_store.URL).host:
        pytest.skip("the database of the tests is reached by a file")
    line = Line()
    yield line
    line.close()


@postgres_store.on_postgres
def test_a_connection_that_fell_silent_is_given_up(tmp_path, monkeypatch, line):
    """As after a failure of the machine that the database ran on: nothing tells the API that its connections lead nowhere."""
    monkeypatch.setattr(cloud_app, "ANSWER_SECONDS", 1.5)
    monkeypatch.setattr(cloud_app, "READY_SECONDS", 15)
    Store(tmp_path, workspace_retention_mode="manual")
    app = service(tmp_path, database_url=line.address(tmp_path))
    pool = app.state.store.engine.pool
    with TestClient(app, base_url=ORIGIN) as client:
        try:
            assert connected(pool) and client.get("/v1/ready").status_code == 200 and pool.checkedin() == 1
            line.fall_silent()
            # The database has another machine: a new connection reaches it, in the same request.
            assert within(20, lambda: client.get("/v1/ready")).status_code == 200
            line.new_ones_are_silent = True
            line.fall_silent()
            with monkeypatch.context() as patch:
                patch.setattr(cloud_app, "READY_SECONDS", 2)
                assert answers(within(20, lambda: client.get("/v1/ready"))) == (503, "database_unreachable")
            line.new_ones_are_silent = False
            assert within(20, lambda: client.get("/v1/ready")).status_code == 200
        finally:
            line.close()  # The connection that is still being opened ends, and does not wait for its 10 seconds.
    assert pool.checkedout() == 0
    app.state.store.engine.dispose()


@postgres_store.on_postgres
@pytest.mark.parametrize(("prepare", "options"), [
    pytest.param("SELECT 1", "-csearch_path={0} -cdefault_transaction_read_only=on", id="set-to-read-only"),
    pytest.param("SELECT 1", "-csearch_path={0} -crole=pg_read_all_data", id="a-role-that-only-reads"),
    # Of two functions with this name, the first is asked.
    pytest.param("CREATE FUNCTION {0}.pg_is_in_recovery() RETURNS boolean LANGUAGE sql AS 'SELECT true'",
                 "-csearch_path={0},pg_catalog", id="a-replica"),
])
def test_a_database_that_takes_no_write_is_not_ready(tmp_path, request, prepare, options):
    store, schema = Store(tmp_path, workspace_retention_mode="manual"), postgres_store.schema_of(tmp_path)
    with store.engine.begin() as conn:
        conn.exec_driver_sql(prepare.format(schema))
    url = make_url(postgres_store.address(tmp_path)).update_query_dict({"options": options.format(schema)})
    app = service(tmp_path, database_url=url.render_as_string(hide_password=False))
    assert answers(asked(app)) == (503, "database_read_only")
    if "replica" not in request.node.name:  # That one is only played.
        with pytest.raises(DBAPIError), app.state.store.transaction() as conn:
            conn.execute(sessions.insert().values(digest="d", owner="o", expires=1.0, revoked=False))
    assert app.state.store.rows(sessions) == []
    app.state.store.engine.dispose()


def test_the_service_starts_as_a_process_while_its_database_is_stopped(tmp_path, monkeypatch):
    """Port 9 of this computer answers nobody."""
    pytest.importorskip("psycopg")
    monkeypatch.setenv("CYTELLECT_FIJI_EXECUTABLE", "a developer's own")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    environment = {**without_ours(), **configured("staging", tmp_path),
                   "CYTELLECT_DATABASE_URL": "postgresql+psycopg://service:a-password@127.0.0.1:9/none?sslmode=require"}
    process = subprocess.Popen([sys.executable, "-m", "cytellect_api.cli", "serve", "--port", str(port)], env=environment,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")

    def get(path, **headers):
        try:
            answer = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers), timeout=30)
        except urllib.error.HTTPError as refused:
            answer = refused
        with answer:
            return answer.status, json.loads(answer.read()), answer.headers["X-Cytellect-Version"]

    try:
        for _ in range(600):
            try:
                assert get("/v1/health") == (200, {"status": "ok", "version": "0.1.0", "fiji_configured": False}, COMMIT)
                break
            except urllib.error.URLError:
                assert process.poll() is None, process.communicate()[0]
                time.sleep(0.1)
        assert get("/v1/ready") == (503, {"detail": "database_unreachable"}, COMMIT)
        # Who asks is known without the database.
        for environment, answer in (("staging", (503, "busy_try_again")), ("production", (401, "session_required"))):
            named = {statements.HEADER: statements.statement(environment=environment)}
            assert get("/v1/workspaces", **named) == (answer[0], {"detail": answer[1]}, COMMIT)
    finally:
        process.terminate()
        shown = process.communicate(timeout=30)[0]
    assert "a-password" not in shown


# The database that `cytellect cloud migrate` prepares

def writes(app):
    """Whether someone can add a workspace, which the policy of the database allows or refuses."""
    return signed_in(app).post("/v1/workspaces", json={"title": "w"}).status_code == 201


@pytest.mark.parametrize(("environment", "mode"), RETENTION.items())
def test_the_api_of_an_environment_writes_to_the_database_that_was_prepared_for_it(tmp_path, environment, mode):
    engine = Store(tmp_path).engine  # Its tables, and no policy.
    for _ in range(2):  # The second release finds nothing to do.
        with engine.begin() as conn:
            assert prepare_database(conn, mode) == {"before": schema_head(), "after": schema_head()}
    other = {"ttl": "manual", "manual": "ttl"}[mode]
    with pytest.raises(OtherRetention) as raised, engine.begin() as conn:
        prepare_database(conn, other)
    assert str(raised.value) == f"the database records the retention mode {mode}, CYTELLECT_WORKSPACE_RETENTION_MODE is {other}"
    app = service(tmp_path, environment=environment, workspace_retention_mode=mode)
    assert writes(app) and asked(app).status_code == 200


@pytest.mark.sqlite_only
@pytest.mark.parametrize(("environment", "mode"), RETENTION.items())
def test_an_empty_database_is_prepared_for_an_environment(tmp_path, environment, mode):
    engine = create_engine("sqlite:///" + (tmp_path / "cytellect.sqlite").as_posix())
    with engine.begin() as conn:
        assert prepare_database(conn, mode) == {"before": None, "after": schema_head()}
    engine.dispose()
    app = service(tmp_path, environment=environment, workspace_retention_mode=mode)
    assert writes(app) and asked(app).json() == {"status": "ready", "version": COMMIT, "schema": schema_head()}


@pytest.mark.parametrize(("environment", "name", "value", "reason"), [
    ("staging", "CYTELLECT_DATABASE_DIRECT_URL", "", "missing"),
    ("staging", "CYTELLECT_DATABASE_DIRECT_URL", ADDRESS, "invalid"),
    ("production", "CYTELLECT_DATABASE_DIRECT_URL", ADDRESS + "?sslmode=require", "invalid"),
    # A developer's own database: its connection is not encrypted, and it can stand for either environment.
    (None, "CYTELLECT_DATABASE_DIRECT_URL", "", "missing"),
    (None, "CYTELLECT_WORKSPACE_RETENTION_MODE", "", "missing"),
    (None, "CYTELLECT_WORKSPACE_RETENTION_MODE", "forever", "invalid"),
    (None, "CYTELLECT_RUNTIME", "Cloud", "invalid"),
])
def test_a_migration_has_an_address_of_its_own(run, tmp_path, environment, name, value, reason):
    for mode in [RETENTION[environment]] if environment else ["ttl", "manual"]:
        values = configured(environment, tmp_path) if environment else {
            "CYTELLECT_DATABASE_DIRECT_URL": ADDRESS, "CYTELLECT_WORKSPACE_RETENTION_MODE": mode}
        assert run("migrate", values) == (0, "{}\n", "", [(values["CYTELLECT_DATABASE_DIRECT_URL"], mode)])
        assert run("migrate", {**values, name: value}) == (2, "", f"cloud_setting_{reason}: {name}\n", [])


def test_a_migration_that_fails_shows_no_address(monkeypatch, capsys):
    def refuse(url):
        raise ConnectionError(url)

    monkeypatch.setenv("CYTELLECT_DATABASE_DIRECT_URL", ADDRESS)
    monkeypatch.setenv("CYTELLECT_WORKSPACE_RETENTION_MODE", "manual")
    monkeypatch.setattr("sys.argv", ["cytellect", "cloud", "migrate"])
    monkeypatch.setattr("cytellect_api.cloud.postgres.connect", refuse)
    assert (cli.main(), *capsys.readouterr()) == (1, "", "cloud_migrate_failed: ConnectionError\n")


# The number and the version of every answer

@pytest.fixture
def numbered(tmp_path):
    """The service with routes that tell which number they run under, as a line of the log would."""
    app = service(tmp_path)

    @app.get("/v1/number")
    def number():
        return {"number": cloud_app.REQUEST_ID.get()}

    @app.get("/v1/number/later")
    async def later():
        await everyone_is_here.wait()
        return {"number": cloud_app.REQUEST_ID.get()}

    @app.get("/v1/broken")
    def broken():
        raise RuntimeError("a private name")

    @app.post("/v1/internal/caller")
    def caller():
        return {"number": cloud_app.REQUEST_ID.get()}

    everyone_is_here = asyncio.Barrier(5)
    return app


def test_every_answer_names_the_version_and_the_request(numbered):
    member, stranger = signed_in(numbered), TestClient(numbered, base_url=ORIGIN)
    numbers = set()
    for status, response in (
            (200, member.get("/v1/health")), (401, stranger.get("/v1/session")), (403, stranger.post("/v1/workspaces")),
            (404, member.get("/v1/nothing")), (405, member.put("/v1/health")), (422, member.post("/v1/workspaces", json={"title": ""})),
            (500, member.get("/v1/broken")),
            # Two that are answered before they reach a route: an upload without a session, and what a browser asks first.
            (401, stranger.post(f"/v1/workspaces/{NUMBER}/tables", headers=HEADERS)),
            (200, stranger.options("/v1/workspaces", headers={"origin": ORIGIN, "access-control-request-method": "POST"}))):
        assert (response.status_code, response.headers["x-cytellect-version"]) == (status, COMMIT)
        numbers.add(str(uuid.UUID(response.headers["x-request-id"])))
    assert len(numbers) == 9


@pytest.mark.parametrize("sent", [NUMBER, NUMBER.replace("1", "F")])
def test_the_number_that_the_entry_sends_is_kept(numbered, sent):
    response = TestClient(numbered, base_url=ORIGIN).get("/v1/number", headers={"x-request-id": sent})
    assert response.headers["x-request-id"] == response.json()["number"] == sent


@pytest.mark.parametrize("sent", ["", "7", NUMBER[1:], NUMBER + "0", f"{NUMBER} {NUMBER}", "{" + NUMBER + "}", NUMBER.replace("-", "")])
def test_what_is_no_uuid_is_replaced_by_a_new_number(numbered, sent):
    responses = [TestClient(numbered, base_url=ORIGIN).get("/v1/number", headers={"x-request-id": sent}) for _ in range(2)]
    numbers = [response.headers["x-request-id"] for response in responses]
    assert [response.json()["number"] for response in responses] == numbers == [str(uuid.UUID(number)) for number in numbers]
    assert len({sent, *numbers}) == 3


def test_requests_at_once_have_a_number_each(numbered):
    async def together():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(numbered), base_url=ORIGIN) as client:
            responses = await asyncio.wait_for(asyncio.gather(*(client.get("/v1/number/later") for _ in range(5))), 60)
            await client.get("/v1/number")  # In this task, whose own number is none.
            return responses, cloud_app.REQUEST_ID.get()

    responses, left = asyncio.run(together())
    numbers = [response.headers["x-request-id"] for response in responses]
    assert [response.json()["number"] for response in responses] == numbers and len(set(numbers)) == 5 and left is None


# Requests from another site

def test_only_the_services_own_callers_may_leave_out_the_origin(numbered):
    """A ticket or an ID token says who they are."""
    client = TestClient(numbered, base_url=ORIGIN)
    called = client.post("/v1/internal/caller")
    assert (called.status_code, called.json()["number"]) == (200, called.headers["x-request-id"])
    for path in ("/v1/workspaces", "/v1/internal", "/v1/internals/caller", "/v1/INTERNAL/caller", "/v1/workspaces?next=/v1/internal/",
                 "/v1/workspaces/%2Fv1%2Finternal%2F/touch"):
        assert answers(client.post(path)) == (403, "origin_or_csrf_invalid"), path
    # What the path is, only the path says.
    assert answers(client.post("/v1/workspaces", headers={"host": "app.example/v1/internal/?"})) == (403, "origin_or_csrf_invalid")
    assert client.post("/v1/internal/%2E%2E/workspaces").status_code == 404


def test_a_page_of_another_site_cannot_write(tmp_path):
    client = signed_in(service(tmp_path))
    for headers in ({"origin": "https://other.example"}, {"origin": ""}, {"x-cytellect-request": "0"}):
        assert answers(client.post("/v1/workspaces", json={"title": "w"}, headers=headers)) == (403, "origin_or_csrf_invalid")
    assert client.get("/v1/workspaces").json() == []
