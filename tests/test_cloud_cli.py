"""The commands of the Web service (docs/drafts/cloud-migration/units-operations.md, W20-1): what comes before each of them, how
`cytellect serve` differs there, and `cytellect cloud check`. test_cloud_app.py has the settings one by one, and `migrate`."""

import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import time
from dataclasses import replace
from unittest import mock

import postgres_store
import pytest
from cytellect_api import cli
from cytellect_api.cloud import cli as commands
from cytellect_api.cloud import start
from cytellect_api.config import Settings
from cytellect_api.db import Store, events
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from test_cloud_app import COMMIT, HEADERS, ORIGIN, configured

OURS = ("CYTELLECT_", "MODAL_")
COMMANDS = (["serve"], ["cloud", "migrate"], ["cloud", "check"])


@pytest.fixture
def command(monkeypatch, capsys):
    """Runs `cytellect …` with these environment variables of ours and no others: its exit code, what it wrote, and for each
    server that it started the options, and ours as they were then."""
    def run(values, *arguments):
        started = []

        def served(_application, **options):
            started.append((options, {name: value for name, value in os.environ.items() if name.startswith(OURS)}))

        others = {name: value for name, value in os.environ.items() if not name.startswith(OURS)}
        with mock.patch.dict(os.environ, {**others, **values}, clear=True), monkeypatch.context() as patch:
            patch.setattr("uvicorn.run", served)
            patch.setattr("sys.argv", ["cytellect", *arguments])
            code = cli.main()
        return code, *capsys.readouterr(), started
    return run


# What comes before every command

def test_the_keys_arrive_together_and_become_settings(command, tmp_path):
    values = configured("staging", tmp_path)
    given = {name: value for name, value in values.items() if name != "CYTELLECT_DATABASE_URL"} | {
        "CYTELLECT_SECRETS": json.dumps({"CYTELLECT_DATABASE_URL": values["CYTELLECT_DATABASE_URL"],
                                         "CYTELLECT_APP_ORIGIN": "https://other.example"}),
        "CYTELLECT_JOB_SECRETS": json.dumps({"MODAL_TOKEN_ID": "a-token"})}
    code, shown, reason, started = command(given, "serve")
    assert (code, shown, reason) == (None, "", "")
    # A value that is set by itself stays. The two texts are gone: each key is one setting, under its own name.
    assert [environment for _, environment in started] == [{**values, "MODAL_TOKEN_ID": "a-token"}]


def test_every_command_needs_all_the_settings(command, tmp_path):
    """The jobs get those of the API (infra/cloud/run)."""
    values = {name: value for name, value in configured("staging", tmp_path).items() if name != "CYTELLECT_APP_ORIGIN"}
    for arguments in COMMANDS:
        assert command(values, *arguments) == (2, "", "cloud_setting_missing: CYTELLECT_APP_ORIGIN\n", [])


@pytest.mark.parametrize("variable", start.SECRETS)
@pytest.mark.parametrize("text", [
    "a-password", '"a-password"', '["a-password"]', '[["CYTELLECT_PROPOSAL_TOKEN", "a-password"]]', '{"CYTELLECT_PROPOSAL_TOKEN": "a-password"',
    '{"a-password"}', pytest.param("[" * 30_000, id="deeper than Python reads"),  # Windows takes no longer variable.
    *(json.dumps({name: "a-password"}) for name in (
        "PROPOSAL_TOKEN", "PATH", "CYTELLECT_", "cytellect_proposal_token", "CYTELLECT_PROPOSAL_TOKEN\n", "LD_CYTELLECT_X", "")),
    *(json.dumps({"CYTELLECT_PROPOSAL_TOKEN": value}) for value in (5, None, True, ["a-password"], {"a": "a-password"}, "a-password\0")),
])
def test_secrets_of_another_form_stop_every_command_and_are_not_shown(command, tmp_path, monkeypatch, variable, text):
    values = {**configured("staging", tmp_path), variable: text}
    for arguments in COMMANDS:
        assert command(values, *arguments) == (2, "", f"cloud_secrets_invalid: {variable}\n", [])
    monkeypatch.setenv(variable, text)
    with pytest.raises(ValueError) as raised:
        start.read_secrets()
    # No earlier error, whose text could hold the value, is shown with it.
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


@pytest.mark.parametrize(("first", "second"), [
    ('{"CYTELLECT_TICKET_KEY": "one-key", "MODAL_TOKEN_ID": "a-token", "CYTELLECT_TICKET_KEY": "other-key"}', "{}"),
    ("{}", '{"CYTELLECT_TICKET_KEY": "one-key", "CYTELLECT_TICKET_KEY": "one-key"}'),
    ('{"CYTELLECT_TICKET_KEY": "one-key"}', '{"MODAL_TOKEN_ID": "a-token", "CYTELLECT_TICKET_KEY": "other-key"}'),
])
def test_a_key_that_is_given_twice_stops_every_command_and_is_named(command, tmp_path, first, second):
    """Whoever changed it cannot see which one is used."""
    values = {**configured("staging", tmp_path), "CYTELLECT_SECRETS": first, "CYTELLECT_JOB_SECRETS": second}
    for arguments in COMMANDS:
        assert command(values, *arguments) == (2, "", "cloud_secrets_name_twice: CYTELLECT_TICKET_KEY\n", [])


# `cytellect serve`

def test_the_service_is_served_for_cloud_run_and_a_pc_as_before(command, tmp_path):
    arguments = ["serve", "--host", "0.0.0.0", "--port", "8080"]
    as_before = {"factory": True, "host": "0.0.0.0", "port": 8080, "access_log": False}
    pc = {"CYTELLECT_DATA_DIR": str(tmp_path), "CYTELLECT_SECRETS": "not read"}
    assert command(pc, *arguments) == (None, "", "", [(as_before, pc)])
    # The log is that of the service (W22), nobody learns the server's name, and it ends before Cloud Run ends it.
    [(options, _)] = command(configured("production", tmp_path), *arguments)[3]
    assert options == {**as_before, "log_config": None, "server_header": False, "timeout_graceful_shutdown": 8}


def test_the_service_ends_when_it_is_asked_to_and_does_not_name_its_server(tmp_path):
    """Also while a request waits for a body that never comes. Cloud Run stops a container with a signal, and 10 seconds later
    without."""
    pytest.importorskip("psycopg")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    secrets = json.dumps({"CYTELLECT_DATABASE_URL": "postgresql+psycopg://service:a-password@127.0.0.1:9/none?sslmode=require"})
    values = {name: value for name, value in configured("staging", tmp_path).items() if name != "CYTELLECT_DATABASE_URL"}
    others = {name: value for name, value in os.environ.items() if not name.startswith(OURS)}
    process = subprocess.Popen([sys.executable, "-m", "cytellect_api.cli", "serve", "--port", str(port)],
                               env={**others, **values, "CYTELLECT_SECRETS": secrets}, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    try:
        for _ in range(600):
            try:
                server = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
                server.request("GET", "/v1/health")
                break
            except ConnectionRefusedError:
                assert process.poll() is None, process.communicate()[0]
                time.sleep(0.1)
        answer = server.getresponse()
        assert (answer.status, answer.headers["X-Cytellect-Version"], answer.headers["Server"]) == (200, COMMIT, None)
        # The body of this request never comes.
        with socket.create_connection(("127.0.0.1", port)) as unfinished:
            unfinished.sendall("\r\n".join([
                "POST /v1/workspaces HTTP/1.1", f"Host: {ORIGIN.removeprefix('https://')}", "Content-Type: application/json",
                "Content-Length: 5", *(f"{name}: {value}" for name, value in HEADERS.items()), "", ""]).encode())
            time.sleep(0.5)
            process.send_signal(signal.SIGTERM)
            assert process.wait(60) == -signal.SIGTERM
    finally:
        process.kill()
        shown = process.communicate(timeout=30)[0]
    assert "a-password" not in shown


# `cytellect cloud check`

PASSED = '{"settings": "ok", "database": "ok", "direct_database": "ok"}\n'


@pytest.fixture
def check(tmp_path, monkeypatch, capsys):
    """Runs `cytellect cloud check` as a job of production, on the database of the tests. Both addresses lead there."""
    direct = postgres_store.address(tmp_path) if postgres_store.URL else "not asked"
    monkeypatch.setattr(commands, "is_cloud_database", lambda *_: True)  # That of the tests has no certificate.

    with monkeypatch.context() as environment:
        for name, value in configured("production", tmp_path).items():
            environment.setenv(name, value)
        # Whatever a later version needs is in there too. The files are on this computer, like the database.
        production = replace(Settings.from_env(), data_dir=tmp_path, database_url="", object_endpoint="")

    def run(*arguments, direct_url=direct, **settings):
        chosen = replace(production, **settings)
        monkeypatch.setattr(Settings, "from_env", classmethod(lambda cls: chosen))
        monkeypatch.setattr(commands, "runtime_from_env", lambda: "cloud")
        monkeypatch.setenv(commands.DIRECT_URL, direct_url)
        code = commands.main(["check", *arguments])
        return code, *capsys.readouterr()
    return run


def test_check_passes_and_leaves_nothing_in_the_database(check, tmp_path):
    assert check("--skip-workers") == (0, PASSED, "")
    assert check() == (1, "", "cloud_check_failed: workers: modal_token_missing\n")
    assert Store(tmp_path, workspace_retention_mode="manual").rows(events) == []


def test_check_finds_a_setting_with_which_the_api_does_not_start(check, monkeypatch):
    """It is the start itself, so what a later version checks there is asked here as well."""
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", "measurment,engine-start")
    assert check() == (1, "", "cloud_check_failed: settings: fast_path_unknown\n")
    monkeypatch.delenv("CYTELLECT_FAST_PATHS")
    monkeypatch.setattr("cytellect_api.cloud.app.REMOVED_ROUTES", (("GET", "/v1/another-name"),))
    assert check() == (1, "", "cloud_check_failed: settings: cloud_route_missing\n")


@pytest.mark.parametrize(("address", "reason"), [
    (None, "missing"), ("", "missing"), ("nothing", "invalid"), ("postgresql+psycopg://jobs:a-password@db.invalid/cytellect", "invalid"),
    ("postgresql+psycopg://jobs:a-password@db.invalid/cytellect?sslmode=prefer", "invalid")])
@pytest.mark.parametrize("environment", ["staging", "production"])
def test_check_needs_the_address_of_the_jobs_as_migrate_does(command, tmp_path, environment, address, reason):
    values = {name: value for name, value in configured(environment, tmp_path).items() if name != commands.DIRECT_URL}
    values |= {} if address is None else {commands.DIRECT_URL: address}
    for arguments in (["cloud", "migrate"], ["cloud", "check"]):
        assert command(values, *arguments) == (2, "", f"cloud_setting_{reason}: CYTELLECT_DATABASE_DIRECT_URL\n", [])


def test_check_finds_a_database_that_takes_no_row(check, tmp_path):
    with Store(tmp_path, workspace_retention_mode="manual").transaction() as conn:
        conn.exec_driver_sql("DROP TABLE events")
    code, shown, reason = check()
    assert (code, shown) == (1, "") and reason in (
        "cloud_check_failed: database: OperationalError\n", "cloud_check_failed: database: ProgrammingError 42P01\n")


def test_check_finds_a_database_that_was_not_prepared_for_this_environment(check):
    assert check(environment="staging", workspace_retention_mode="ttl") == (
        1, "", "cloud_check_failed: database: retention_policy_missing\n")


@postgres_store.on_postgres
def test_check_finds_a_database_of_an_earlier_version(check, tmp_path):
    """With SQLite an API that starts brings its database up to date itself."""
    with Store(tmp_path, workspace_retention_mode="manual").transaction() as conn:
        conn.exec_driver_sql("UPDATE alembic_version SET version_num = '0001'")
    assert check() == (1, "", "cloud_check_failed: database: schema_outdated\n")


@pytest.fixture
def a_role(tmp_path):
    """Makes a role of the tests' database that may read all and has these rights: the address with it."""
    schema, made = postgres_store.schema_of(tmp_path), []

    def make(*rights):
        role = f"{schema}_{len(made)}"
        made.append(role)
        with postgres_store.owner().begin() as conn:
            conn.exec_driver_sql(f"CREATE ROLE {role}; GRANT pg_read_all_data TO {role}; SET LOCAL search_path TO {schema}")
            for right in rights:
                conn.exec_driver_sql(f"GRANT {right} TO {role}")
        url = make_url(postgres_store.address(tmp_path)).update_query_dict({"options": f"-csearch_path={schema} -crole={role}"})
        return url.render_as_string(hide_password=False)

    yield make
    with postgres_store.owner().begin() as conn:
        for role in made:
            conn.exec_driver_sql(f"DROP OWNED BY {role}; DROP ROLE {role}")


@postgres_store.on_postgres
def test_check_finds_a_role_that_may_not_change_every_table(check, tmp_path, a_role):
    """A new table, for one, that nobody opened to the role of the API."""
    Store(tmp_path, workspace_retention_mode="manual")  # The tables.
    assert check("--skip-workers", database_url=a_role("pg_write_all_data")) == (0, PASSED, "")
    some = a_role("INSERT ON workspaces, events", "UPDATE, DELETE ON workspaces")
    assert check(database_url=some) == (1, "", "cloud_check_failed: database: database_rights_missing\n")
    assert check(direct_url=some) == (1, "", "cloud_check_failed: direct_database: database_rights_missing\n")


@postgres_store.on_postgres
def test_check_asks_at_the_address_of_the_jobs_as_well(check, tmp_path):
    """The runbook uses it right after that address was changed (docs/drafts/cloud-migration/runbooks.md, §4 D)."""
    url = make_url(postgres_store.address(tmp_path))
    for changed, reason in ((url.set(database="no_such_database"), "database_unreachable"), (url.set(host="127.0.0.1", port=9), "database_unreachable"),
                            (make_url(postgres_store.URL).update_query_dict({"options": "-csearch_path=pg_temp"}), "schema_outdated")):
        assert check(direct_url=changed.render_as_string(hide_password=False)) == (
            1, "", f"cloud_check_failed: direct_database: {reason}\n")


@postgres_store.on_postgres
def test_check_finds_two_addresses_of_different_databases(check, tmp_path):
    """Such as that of a restored copy, where a release would then change the one and the API use the other."""
    copy = f"{postgres_store.schema_of(tmp_path)}_copy"
    engine = create_engine(postgres_store.URL, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.exec_driver_sql(f"CREATE DATABASE {copy}")
    try:
        url = make_url(postgres_store.URL).set(database=copy).render_as_string(hide_password=False)
        assert commands.migrate(url, "manual")["before"] is None
        assert check(direct_url=url) == (1, "", "cloud_check_failed: direct_database: other_database\n")
    finally:
        with engine.connect() as conn:
            conn.exec_driver_sql(f"DROP DATABASE {copy} WITH (FORCE)")
        engine.dispose()


def test_check_shows_no_address_of_a_database_that_does_not_answer(check, tmp_path):
    """Port 9 of this computer answers nobody."""
    pytest.importorskip("psycopg")
    assert check(database_url="postgresql+psycopg://service:a-password@127.0.0.1:9/none?sslmode=require") == (
        1, "", "cloud_check_failed: database: database_unreachable\n")


class Refused(Exception):
    sqlstate = "42501"


@pytest.mark.parametrize(("error", "reason"), [
    (commands.NotReady("schema_outdated"), "schema_outdated"),
    (HTTPException(503, "service_read_only"), "service_read_only"),
    (OperationalError("INSERT", {"token": "a-password"}, Refused("a-password")), "OperationalError 42501"),
    (ConnectionError("https://a-password@storage.invalid"), "ConnectionError"),
    (ValueError("a_code_of_ours: a-password"), "a_code_of_ours"), (ValueError("not a_code: a-password"), "ValueError"),
])
def test_check_ends_at_the_first_part_that_fails_and_names_it(check, monkeypatch, error, reason):
    asked = []

    def part(name, fails=None):
        def ask(settings):
            asked.append((name, settings.environment))
            if fails:
                raise fails
        return name, ask

    monkeypatch.setattr(commands, "CHECKS", (part("database"), part("storage", error), part("workers")))
    assert check() == (1, "", f"cloud_check_failed: storage: {reason}\n")
    assert asked == [("database", "production"), ("storage", "production")]
    # The containers of the analysis are placed after the API: their part alone can be left out.
    monkeypatch.setattr(commands, "CHECKS", (part("database"), part("storage"), part("workers", error)))
    assert check() == (1, "", f"cloud_check_failed: workers: {reason}\n")
    assert check("--skip-workers") == (0, '{"database": "ok", "storage": "ok"}\n', "")
    monkeypatch.setattr(commands, "CHECKS", (part("database"), part("storage", error), part("workers")))
    assert check("--skip-workers") == (1, "", f"cloud_check_failed: storage: {reason}\n")


def test_check_waits_for_another_writer(check, monkeypatch):
    """Who holds the lock of all writers for longer than one try waits. That is no fault of the settings."""
    answers = [HTTPException(503, "busy_try_again")] * 2 + [None]

    def ask(_settings):
        if error := answers.pop(0):
            raise error

    monkeypatch.setattr(commands, "CHECKS", (("database", ask),))
    assert check() == (0, '{"database": "ok"}\n', "") and answers == []
    answers[:] = [HTTPException(503, "busy_try_again")] * 4
    assert check() == (1, "", "cloud_check_failed: database: busy_try_again\n") and len(answers) == 1


def test_check_is_a_command_of_the_service_alone(command, tmp_path):
    assert command({"CYTELLECT_DATA_DIR": str(tmp_path)}, "cloud", "check") == (2, "", "cloud_setting_invalid: CYTELLECT_RUNTIME\n", [])
