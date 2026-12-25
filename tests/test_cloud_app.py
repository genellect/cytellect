"""What the Web service changes in the API (docs/drafts/cloud-migration/contracts.md §1, §2, §8 and §10): the settings without which
it does not start, the routes it removes, /v1/ready, and the number and the version on every answer. The PC version has none of
it. No database server is needed; test_postgres.py starts the same API on PostgreSQL."""

import ast
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import httpx
import pytest
import statements
from cytellect_api import cli, config
from cytellect_api.app import create_app
from cytellect_api.cloud import app as cloud_app
from cytellect_api.cloud.cli import OtherRetention, prepare_database
from cytellect_api.config import Settings
from cytellect_api.db import Store, schema_head
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError, ProgrammingError

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://app.example"
HEADERS = {"origin": ORIGIN, "x-cytellect-request": "1"}
COMMIT = "0123456789abcdef0123456789abcdef01234567"
ADDRESS = "postgresql+psycopg://service:a-password@db.invalid/cytellect"
VERIFIED = ADDRESS + "?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt"
RETENTION = {"staging": "ttl", "production": "manual"}
NUMBER = "10000000-0000-4000-8000-000000000001"


def configured(environment, folder):
    """All that the Web service needs, by the names of the environment variables."""
    return {"CYTELLECT_RUNTIME": "cloud", "CYTELLECT_ENVIRONMENT": environment, "CYTELLECT_APP_ORIGIN": ORIGIN,
            "CYTELLECT_DATABASE_URL": VERIFIED if environment == "production" else ADDRESS + "?sslmode=require",
            "CYTELLECT_DATA_DIR": str(folder / "data"), "CYTELLECT_WORKSPACE_RETENTION_MODE": RETENTION[environment],
            "CYTELLECT_CODE_REVISION": COMMIT, "CYTELLECT_IDENTITY_KEYS": statements.KEYS,
            **({"CYTELLECT_RETENTION_SECONDS": "2592000"} if environment == "staging" else {})}


@pytest.fixture
def serve(monkeypatch, capsys):
    """Runs `cytellect serve` with these environment variables of ours and no others: its exit code, what it wrote, and how it
    started the server."""
    def run(values):
        started = []
        with monkeypatch.context() as patch:
            for name in [name for name in os.environ if name.startswith("CYTELLECT_")]:
                patch.delenv(name)
            for name, value in values.items():
                patch.setenv(name, value)
            patch.setattr("uvicorn.run", lambda application, **options: started.append((application, options)))
            patch.setattr("sys.argv", ["cytellect", "serve", "--host", "0.0.0.0", "--port", "8080"])
            code = cli.main()
        return code, *capsys.readouterr(), started
    return run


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


# The settings

@pytest.mark.parametrize("environment", RETENTION)
def test_the_service_starts_with_all_its_settings(serve, tmp_path, monkeypatch, environment):
    values = configured(environment, tmp_path)
    code, shown, reason, started = serve(values)
    assert (code, shown, reason) == (None, "", "")
    assert [(application, options["host"], options["port"]) for application, options in started] == [
        ("cytellect_api.app:create_app", "0.0.0.0", 8080)]
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    settings = Settings.from_env()
    assert (settings.runtime, settings.environment, settings.code_revision) == ("cloud", environment, COMMIT)
    assert (settings.app_origin, settings.database_url) == (ORIGIN, values["CYTELLECT_DATABASE_URL"])
    assert settings.identity_keys == statements.KEYS
    assert settings.retention_policy == {"staging": {"retention_mode": "ttl", "retention_hours": 720},
                                         "production": {"retention_mode": "manual", "retention_hours": None}}[environment]


@pytest.mark.parametrize(("environment", "name"), [
    *((environment, name) for environment in RETENTION for name in config.CLOUD_REQUIRED), ("staging", "CYTELLECT_RETENTION_SECONDS")])
def test_a_missing_setting_stops_the_start_and_only_its_name_is_shown(serve, tmp_path, environment, name):
    values = configured(environment, tmp_path)
    assert name in values
    for value in (None, ""):
        less = {key: kept for key, kept in values.items() if key != name} | ({} if value is None else {name: value})
        assert serve(less) == (2, "", f"cloud_setting_missing: {name}\n", [])


@pytest.mark.parametrize(("environment", "name", "value"), [
    ("production", "CYTELLECT_RUNTIME", "clowd"),
    ("production", "CYTELLECT_ENVIRONMENT", "live"),
    *(("production", "CYTELLECT_APP_ORIGIN", value) for value in (
        "http://app.example", "https://", "https://app.example/workspace", "https://APP.example", "https://someone@app.example",
        "https://app.example, https://other.example", "app.example")),
    *(("staging", "CYTELLECT_DATABASE_URL", value) for value in (
        "db.invalid", "postgresql+psycopg://service:a-password@db.invalid:port/cytellect?sslmode=require",
        "postgresql://service:a-password@db.invalid/cytellect?sslmode=require", "sqlite:///cytellect.sqlite?sslmode=require",
        ADDRESS, *(f"{ADDRESS}?sslmode={mode}" for mode in ("", "disable", "allow", "prefer", "require&sslmode=disable")))),
    *(("production", "CYTELLECT_DATABASE_URL", value) for value in (
        ADDRESS, f"{ADDRESS}?sslmode=require", f"{ADDRESS}?sslmode=verify-full", f"{ADDRESS}?sslmode=verify-full&sslrootcert=system",
        VERIFIED.replace("verify-full", "verify-ca"), f"{VERIFIED}&sslmode=disable", VERIFIED.replace("+psycopg", ""))),
    pytest.param("production", "CYTELLECT_DATA_DIR", str(ROOT / "data"), id="data-in-the-checkout"),
    ("production", "CYTELLECT_WORKSPACE_RETENTION_MODE", "ttl"),
    ("staging", "CYTELLECT_WORKSPACE_RETENTION_MODE", "manual"),
    ("staging", "CYTELLECT_RETENTION_SECONDS", "86400"),
    *(("production", "CYTELLECT_CODE_REVISION", value) for value in ("main", COMMIT[:-1], COMMIT + "0", COMMIT.upper())),
    # test_cloud_identity.py has the other key sets that are refused.
    *(("production", "CYTELLECT_IDENTITY_KEYS", value) for value in ("a-secret", "{}", '{"keys": []}')),
    *(("production", name, value) for name in ("CYTELLECT_DEMO", "CYTELLECT_DESKTOP_OWNER") for value in ("true", "True")),
])
def test_a_setting_of_another_form_stops_the_start_and_its_value_is_not_shown(serve, tmp_path, monkeypatch, environment, name, value):
    values = {**configured(environment, tmp_path), name: value}
    assert serve(values) == (2, "", f"cloud_setting_invalid: {name}\n", [])
    for key, kept in values.items():
        monkeypatch.setenv(key, kept)
    with pytest.raises(ValueError) as raised:
        Settings.from_env()
    # No earlier error, whose text could hold the value, is shown with it.
    assert raised.value.__cause__ is None and (raised.value.__context__ is None or raised.value.__suppress_context__)


def test_a_setting_that_is_refused_while_the_api_is_built_ends_the_command_the_same_way(tmp_path, monkeypatch, capsys):
    """A real server calls create_app, and passes its error on."""
    def refuse():
        raise ValueError("cloud_setting_invalid: CYTELLECT_APP_ORIGIN")

    for name, value in configured("staging", tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("cytellect_api.app.create_app", refuse)
    monkeypatch.setattr("sys.argv", ["cytellect", "serve", "--port", "0"])
    assert cli.main() == 2 and capsys.readouterr().err.endswith("cloud_setting_invalid: CYTELLECT_APP_ORIGIN\n")


def test_other_errors_of_the_command_stay_what_they_are(serve, tmp_path):
    with pytest.raises(ValueError, match="CYTELLECT_DATA_DIR must explicitly name"):
        serve({"CYTELLECT_DATA_DIR": ""})
    with pytest.raises(ValueError, match="workspace_retention_mode_invalid"):
        serve({"CYTELLECT_DATA_DIR": str(tmp_path), "CYTELLECT_WORKSPACE_RETENTION_MODE": "unlimited"})


def test_a_pc_starts_as_before_whatever_the_other_settings_say(tmp_path, monkeypatch):
    monkeypatch.setenv("CYTELLECT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("CYTELLECT_CODE_REVISION", raising=False)
    assert (Settings.from_env().runtime, Settings.from_env().code_revision) == ("local", "")
    for name, value in configured("production", tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("CYTELLECT_RUNTIME", "")
    # A laboratory's own server still deletes what nobody uses.
    with pytest.raises(ValueError, match="workspace_retention_manual_requires_loopback"):
        Settings.from_env()
    monkeypatch.setenv("CYTELLECT_APP_ORIGIN", "http://127.0.0.1:8765")
    assert (Settings.from_env().runtime, Settings.from_env().workspace_retention_mode) == ("local", "manual")


# Who may ask in which environment the service runs (contracts.md §1.1), with the reason. Staging and production take the same
# images, refuse with the same words and calculate alike; an answer that asked for the environment could differ.
READS_THE_ENVIRONMENT = {
    "services/api/src/cytellect_api/config.py": "checks the settings that the service needs",
    "services/api/src/cytellect_api/cloud/app.py": "tells the layer that reads the statements",
    "services/api/src/cytellect_api/cloud/identity.py": "a statement for one environment opens nothing in the other",
    "services/api/src/cytellect_api/cloud/cli.py": "checks the address of the database that a migration prepares",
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

def test_the_service_has_the_routes_of_the_pc_version_but_four(tmp_path):
    here, there = create_app(Settings(tmp_path / "pc")), service(tmp_path / "service")
    removed = {("POST", "/v1/invitations/redeem"): 404, ("DELETE", "/v1/session"): 405,
              ("POST", "/v1/workspaces/{wid}/synthetic"): 404, ("POST", "/v1/workspaces/{wid}/fields"): 405}
    assert operations(here) - operations(there) == set(removed)
    assert operations(there) - operations(here) == {("GET", "/v1/ready")}
    assert [route.path for route in there.routes if not route.include_in_schema] == ["/v1/ready"]  # No screen asks for it.
    client = signed_in(there)
    wid = client.post("/v1/workspaces", json={"title": "w"}).json()["id"]
    for (method, path), status in removed.items():
        request = {"files": {"dapi": ("dapi.tif", b"", "image/tiff")}} if path.endswith("fields") else {"json": {"token": "x" * 40}}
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
    store, newest = app.state.store, schema_head()

    def change(statement):
        with store.transaction() as conn:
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
    names = [path.name for path in sorted((ROOT / "services/api/src/cytellect_api/migrations/versions").glob("0*.py"))]
    assert [name.split("_")[0] for name in names] == [f"{number:04}" for number in range(1, len(names) + 1)]
    assert names[-1].startswith(f"{schema_head()}_")


@pytest.mark.parametrize("error", [
    HTTPException(503, "busy_try_again"), OperationalError("", None, None), ProgrammingError("", None, None)], ids=lambda error: type(error).__name__)
def test_a_database_that_cannot_be_asked_is_unreachable(tmp_path, monkeypatch, error):
    app = service(tmp_path)

    def refuse():
        raise error

    monkeypatch.setattr(app.state.store, "_connection", refuse)
    assert answers(asked(app)) == (503, "database_unreachable")


def test_the_service_starts_as_a_process_while_its_database_is_stopped(tmp_path):
    """Port 9 of this computer answers nobody."""
    pytest.importorskip("psycopg")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    environment = {**os.environ, **configured("staging", tmp_path),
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
                assert get("/v1/health") == (200, {"status": "ok", "version": "0.1.0", "demo": False, "fiji_configured": False}, COMMIT)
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


@pytest.mark.parametrize(("environment", "address", "mode", "reason"), [
    (None, None, "manual", "cloud_setting_missing: CYTELLECT_DATABASE_DIRECT_URL"),
    (None, ADDRESS, None, "cloud_setting_missing: CYTELLECT_WORKSPACE_RETENTION_MODE"),
    (None, ADDRESS, "forever", "cloud_setting_invalid: CYTELLECT_WORKSPACE_RETENTION_MODE"),
    ("staging", ADDRESS, "ttl", "cloud_setting_invalid: CYTELLECT_DATABASE_DIRECT_URL"),
    ("production", ADDRESS + "?sslmode=require", "manual", "cloud_setting_invalid: CYTELLECT_DATABASE_DIRECT_URL"),
    # These go on to the database: a developer's own, and those of the two environments.
    (None, ADDRESS, "manual", "cloud_migrate_failed: ConnectionError"),
    ("staging", ADDRESS + "?sslmode=require", "ttl", "cloud_migrate_failed: ConnectionError"),
    ("production", VERIFIED, "manual", "cloud_migrate_failed: ConnectionError"),
])
def test_a_migration_asks_the_database_only_with_the_right_settings(monkeypatch, capsys, environment, address, mode, reason):
    def refuse(url):
        raise ConnectionError(url)

    for name, value in {"CYTELLECT_RUNTIME": environment and "cloud", "CYTELLECT_ENVIRONMENT": environment,
                        "CYTELLECT_DATABASE_DIRECT_URL": address, "CYTELLECT_WORKSPACE_RETENTION_MODE": mode}.items():
        if value:
            monkeypatch.setenv(name, value)
    monkeypatch.setattr("sys.argv", ["cytellect", "cloud", "migrate"])
    monkeypatch.setattr("cytellect_api.cloud.postgres.connect", refuse)
    assert (cli.main(), *capsys.readouterr()) == (1, "", reason + "\n")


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
            (401, stranger.post(f"/v1/workspaces/{NUMBER}/region-fields", headers=HEADERS)),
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
