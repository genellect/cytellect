"""scripts/dev.py costs: the owner's read-only report of the proposal relay's spending.

A local stand-in for the Cloudflare API runs the D1 queries against SQLite with the relay's
migrations; nothing leaves this machine.
"""
import contextlib
import datetime
import http.server
import json
import re
import sqlite3
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dev  # noqa: E402

ACCOUNT = "0123456789abcdef0123456789abcdef"
DATABASE = "d1-database-uuid"
TOKEN = "cf-secret-value"
MONTH = "2026-12"
DEVICE = "a" * 64
OTHER_DEVICE = "b" * 64
INCIDENT = "c0ffee00-1234-4abc-8def-0123456789ab"
USER = "researcher@example.org"
OWNER = "owner@example.org"
MIGRATIONS = sorted((ROOT / "services/proposal-worker/migrations").glob("*.sql"))


def ledger_database(migrations: list[Path]) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:", check_same_thread=False)
    for migration in migrations:
        db.executescript(migration.read_text(encoding="utf-8"))
    columns = {row[1] for row in db.execute("PRAGMA table_info(reservations)")}
    current = "device" in columns
    for index, (spent, model, calls, device) in enumerate([
            (0.05, "claude-sonnet-5-5", 1, DEVICE), (0.07, "claude-sonnet-5-5", 2, DEVICE),
            (0.0, "claude-sonnet-5-5", 0, OTHER_DEVICE), (0.35, None, None, OTHER_DEVICE)]):
        reservation = f"r{index}"
        db.execute("INSERT INTO reservations (id, month, amount_usd, created_at, user_email) VALUES (?, ?, 0.35, 1, ?)",
                   (reservation, MONTH, USER if index == 0 else None))
        if current:
            db.execute("UPDATE reservations SET device = ? WHERE id = ?", (device, reservation))
        db.execute("INSERT INTO settlements (id, month, spent_usd, model, calls, user_email" + (", device" if current else "")
                   + ") SELECT id, month, ?, ?, ?, user_email" + (", device" if current else "") + " FROM reservations WHERE id = ?",
                   (spent, model, calls, reservation))
    db.execute("INSERT INTO reservations (id, month, amount_usd, created_at) VALUES ('held', ?, 0.35, 2)", (MONTH,))
    db.execute("INSERT INTO reservations (id, month, amount_usd, created_at) VALUES ('old', '2026-11', 0.35, 2)")
    if current:
        db.execute("INSERT INTO budget_notices (month, threshold, attempted_at, sent_at) VALUES (?, '50', 1, 2)", (MONTH,))
        db.execute("INSERT INTO budget_notices (month, threshold, attempted_at, sent_at) VALUES (?, '80', 1, NULL)", (MONTH,))
        db.execute("INSERT INTO budget_notices (month, threshold, attempted_at, sent_at) VALUES (?, ?, 1, 2)", (MONTH, f"incident:{INCIDENT}"))
    return db


SETTINGS = {"success": True, "result": {"bindings": [
    {"type": "plain_text", "name": "MONTHLY_BUDGET_USD", "text": "50"},
    {"type": "plain_text", "name": "DEVICE_HOURLY_REQUESTS", "text": "60"},
    {"type": "plain_text", "name": "OPENAI_MODEL", "text": "gpt-6.1-sol"},
    {"type": "plain_text", "name": "USER_PROPOSAL_USD_MONTH", "text": "5 USD; see https://example.invalid"},
    {"type": "plain_text", "name": "OWNER_EMAIL", "text": OWNER},
    {"type": "plain_text", "name": "MAIL_FROM", "text": "Cytellect <noreply@mail.example.org>"},
    {"type": "plain_text", "name": "ACCESS_AUD", "text": "private-audience-tag"},
    {"type": "secret_text", "name": "RESEND_API_KEY"},
    {"type": "secret_text", "name": "ANTHROPIC_API_KEY"},
    {"type": "d1", "name": "DB", "id": DATABASE},
]}}

USAGE = {"data": {"viewer": {"accounts": [{
    "workers": [
        {"sum": {"requests": 1200}, "dimensions": {"date": "2026-12-18", "scriptName": "cytellect-proposal"}},
        {"sum": {"requests": 800}, "dimensions": {"date": "2026-12-18", "scriptName": "another-worker"}},
        {"sum": {"requests": 300}, "dimensions": {"date": "2026-12-17", "scriptName": "cytellect-proposal"}},
    ],
    "d1": [
        {"sum": {"rowsRead": 250_000, "rowsWritten": 2_000}, "dimensions": {"date": "2026-12-18", "databaseId": DATABASE}},
        {"sum": {"rowsRead": 10_000, "rowsWritten": 500}, "dimensions": {"date": "2026-12-17", "databaseId": DATABASE}},
    ],
}]}}, "errors": None}


@contextlib.contextmanager
def cloudflare(db: sqlite3.Connection, settings: object = SETTINGS, settings_status: int = 200, usage: object = USAGE):
    calls: list[tuple[str, str, object]] = []

    class Api(http.server.BaseHTTPRequestHandler):
        def reply(self, status: int, body: object) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):  # noqa: N802
            calls.append(("GET", self.path, None))
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                return self.reply(403, {"success": False})
            if self.path == f"/accounts/{ACCOUNT}/workers/scripts/cytellect-proposal/settings":
                return self.reply(settings_status, settings)
            if self.path == f"/accounts/{ACCOUNT}/d1/database?name=cytellect-proposal":
                return self.reply(200, {"success": True, "result": [{"uuid": DATABASE, "name": "cytellect-proposal"}]})
            self.reply(404, {"success": False})

        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(("POST", self.path, body))
            if self.path == "/graphql":
                return self.reply(200, usage)
            if self.path != f"/accounts/{ACCOUNT}/d1/database/{DATABASE}/query":
                return self.reply(404, {"success": False})
            try:
                rows = db.execute(body["sql"], body["params"])
                names = [column[0] for column in rows.description]
                results = [dict(zip(names, row)) for row in rows.fetchall()]
            except sqlite3.Error as error:
                return self.reply(400, {"success": False, "errors": [{"code": 7500, "message": f"{error}: SQLITE_ERROR"}]})
            self.reply(200, {"success": True, "result": [{"results": results, "success": True, "meta": {}}]})

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    original = dev.CLOUDFLARE_API
    dev.CLOUDFLARE_API = f"http://127.0.0.1:{server.server_port}"
    try:
        yield calls
    finally:
        dev.CLOUDFLARE_API = original
        server.shutdown()


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", ACCOUNT)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
    monkeypatch.setattr(sys, "argv", ["dev.py", "costs", "--month", MONTH])


def run_costs(capsys, *extra: str) -> str:
    sys.argv += list(extra)
    dev.main()
    return capsys.readouterr().out


def assert_private(output: str) -> None:
    for private in (DEVICE[:8], OTHER_DEVICE[:8], INCIDENT[:8], USER, OWNER, "noreply@", "private-audience-tag", "ACCESS_AUD",
                    "OWNER_EMAIL", "MAIL_FROM", "example.invalid", TOKEN):
        assert private not in output


def test_costs_prints_the_month_in_aggregate_only(owner, capsys):
    with cloudflare(ledger_database(MIGRATIONS)) as calls:
        output = run_costs(capsys)
    assert "4 settled requests, 3 model calls, 0.47 USD (1 failed at 0 USD)" in output
    assert "budget 50.00 USD: 1.6% used, holds included" in output
    assert "claude-sonnet-5-5: 3 requests, 3 calls, 0.12 USD" in output
    assert "usage unknown (worst case): 1 requests, 0 calls, 0.35 USD" in output
    assert "outstanding reservations: 1, 0.35 USD" in output
    assert "unresolved budget incidents: 0" in output
    assert "owner notices this month: 50% sent, 80% not sent yet, incident sent" in output
    # 0.35 of 0.47 on the busier device; 0.05 of 0.47 for the one user.
    assert "devices with spend: 2, highest share of the month: 74.5%" in output
    assert "users with spend: 1, highest share of the month: 10.6%" in output
    assert "MONTHLY_BUDGET_USD=50" in output and "DEVICE_HOURLY_REQUESTS=60" in output
    assert "USER_PROPOSAL_USD_MONTH=(unexpected value, not shown)" in output
    assert "Owner notices by mail: configured" in output
    assert "relay Worker requests 1,500" in output
    assert "Worker requests (account), busiest day 2026-12-18: 2,000 = 2.0% of the free plan's daily limit (100,000)" in output
    assert "D1 rows read (account), busiest day 2026-12-18: 250,000 = 5.0%" in output
    assert "D1 rows written (account), busiest day 2026-12-18: 2,000 = 2.0%" in output
    assert "not an invoice" in output and "Cloudflare plan" in output
    assert_private(output)
    # Read-only: GET, the GraphQL query, and SELECT statements only.
    assert {method for method, _, _ in calls} == {"GET", "POST"}
    statements = [body["sql"] for _, path, body in calls if path.endswith("/query")]
    assert statements and all(re.match(r"\s*SELECT\s", sql) for sql in statements)
    graphql = [body for _, path, body in calls if path == "/graphql"]
    assert graphql[0]["variables"] == {"account": ACCOUNT, "start": "2026-12-01", "end": graphql[0]["variables"]["end"]}


def test_costs_json_is_valid_and_private(owner, capsys):
    with cloudflare(ledger_database(MIGRATIONS)):
        output = run_costs(capsys, "--json")
    report = json.loads(output)
    assert report["ledger"]["settled_requests"] == 4
    # An incident's notice is reported by its kind only, never by its settlement's id.
    assert report["ledger"]["notices"] == [{"threshold": "50", "sent": True}, {"threshold": "80", "sent": False},
                                           {"threshold": "incident", "sent": True}]
    assert INCIDENT not in output
    assert set(report["limits"]) <= set(dev.COST_VARIABLES)
    assert report["cloudflare"]["relay_d1_rows"] == {"read": 260_000, "written": 2_500}
    assert_private(output)


def test_costs_degrade_on_a_ledger_before_migration_0005(owner, capsys):
    old = [path for path in MIGRATIONS if not path.name.startswith("0005")]
    with cloudflare(ledger_database(old)):
        output = run_costs(capsys)
    assert "4 settled requests" in output
    assert "owner notices: not available before migration 0005" in output
    assert "spend per device: not available before migration 0005" in output
    assert "users with spend: 1" in output
    assert_private(output)


def test_costs_say_how_many_laboratories_had_spending_and_name_none(owner, capsys):
    labs = ["11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"]
    db = ledger_database(MIGRATIONS)
    for lab, spent in zip(labs, (0.03, 0.5, 0), strict=True):
        db.execute("INSERT INTO labs (id, name, created_at) VALUES (?, ?, 1)", [lab, f"laboratory {lab[:4]}"])
        db.execute("INSERT INTO reservations (id, month, amount_usd, created_at, lab_id) VALUES (?, ?, 0.5, 1, ?)", [f"of {lab}", MONTH, lab])
        db.execute("INSERT INTO settlements (id, month, spent_usd, created_at, lab_id) VALUES (?, ?, ?, 1, ?)", [f"of {lab}", MONTH, spent, lab])
    db.commit()
    with cloudflare(db):
        output, report = run_costs(capsys), json.loads(run_costs(capsys, "--json"))
    # 0.5 of 1.00; the one whose requests cost nothing is not counted.
    assert "laboratories with spend: 2, highest share of the month: 50.0%" in output
    assert (report["ledger"]["labs_with_spend"], report["ledger"]["highest_lab_share_percent"]) == (2, 50.0)
    assert not any(lab in text or lab[:4] in text for lab in labs for text in (output, json.dumps(report)))
    assert_private(output)


def test_costs_degrade_on_a_ledger_before_migration_0006(owner, capsys):
    with cloudflare(ledger_database([path for path in MIGRATIONS if path.name < "0006"])):
        output = run_costs(capsys)
    assert "spend per laboratory: not available before migration 0006" in output and "laboratories with spend" not in output
    assert "users with spend: 1" in output


def test_costs_note_unreadable_analytics_and_settings(owner, capsys):
    with cloudflare(ledger_database(MIGRATIONS), settings={"success": False}, settings_status=403,
                    usage={"data": None, "errors": [{"message": "not authorized"}]}):
        output = run_costs(capsys)
    assert "Worker settings not readable (HTTP 403)" in output
    assert "Cloudflare usage not readable" in output
    # The database is found by name when the settings are not readable.
    assert "4 settled requests" in output


def test_costs_require_the_account_and_a_reachable_ledger(owner, monkeypatch, capsys):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "")
    with pytest.raises(SystemExit, match="CLOUDFLARE_ACCOUNT_ID"):
        run_costs(capsys)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", ACCOUNT)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "")
    with pytest.raises(SystemExit, match="CLOUDFLARE_API_TOKEN"):
        run_costs(capsys)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "wrong-token")
    with cloudflare(ledger_database(MIGRATIONS)), pytest.raises(SystemExit) as stopped:
        run_costs(capsys)
    assert "Cannot find the D1 database" in str(stopped.value) and "wrong-token" not in str(stopped.value)
    # Nothing listening: the network is missing.
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
    monkeypatch.setattr(dev, "CLOUDFLARE_API", "http://127.0.0.1:9")
    with pytest.raises(SystemExit, match="unreachable"):
        run_costs(capsys)
    monkeypatch.setattr(sys, "argv", ["dev.py", "costs", "--month", "2026-13"])
    with pytest.raises(SystemExit, match="YYYY-MM"):
        dev.main()


def test_costs_send_select_statements_only():
    assert dev.select_only("SELECT 1 AS ok") == "SELECT 1 AS ok"
    for sql in ("DELETE FROM reservations", "SELECT 1; DROP TABLE settlements", "UPDATE settlements SET spent_usd = 0",
                "WITH x AS (SELECT 1) INSERT INTO devices SELECT * FROM x", "PRAGMA table_info(settlements)",
                "SELECT 1 WHERE 1 IN (SELECT 1) AND 0 = (DELETE FROM x)"):
        with pytest.raises(ValueError):
            dev.select_only(sql)


def test_month_range_stops_today():
    assert dev._month_range("2026-12", datetime.date(2026, 12, 19)) == ("2026-12-01", "2026-12-19")
    assert dev._month_range("2026-11", datetime.date(2026, 12, 19)) == ("2026-11-01", "2026-11-30")
    assert dev._month_range("2026-12", datetime.date(2027, 1, 5)) == ("2026-12-01", "2026-12-31")
