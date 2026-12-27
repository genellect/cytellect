"""The pasted table of an analysis, and one paid reading of it (docs/drafts/researcher-flow/table-reading.md §5, §6).

The proposal service is replaced by a stand-in; no model is called. The table is a small one made up for wiring."""
import io
import json
import threading
import urllib.error
from datetime import UTC, datetime, timedelta

import pytest
from cytellect_analysis.table_reading_contracts import TABLE_READING_PROMPT_VERSION, TABLE_READING_SCOPE
from cytellect_api import proposals, table_readings
from cytellect_api.app import create_app
from cytellect_api.config import Settings
from cytellect_api.db import table_answers, table_consents, workspaces
from cytellect_api.db import table_readings as kept_tables
from cytellect_worker.main import cleanup
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_api_worker import HEADERS

KEY, OTHER = "a" * 64, "b" * 64
COLUMN = {"kind": "values", "finds": False, "distinct": 2, "empty": 0, "several": 0, "low": None, "high": None, "shape": None}
CONTEXT = {"protocol": "table-reading/1.0.0", "images": 4, "around": "", "places": [], "pairs": [], "earlier": [], "left_out": 0,
           "columns": [{"token": "c0", "header": "file", **COLUMN, "finds": True, "values": [{"token": "c0v0", "text": "img_1", "images": 1}]},
                       {"token": "c1", "header": "Genotype", **COLUMN, "values": [{"token": "c1v0", "text": "WT", "images": 2}]}]}
ANSWER = {"image_by": ["c0"], "condition": ["c1"], "second": [], "others": [], "nothing": ["c1v0"],
          "unit": {"state": "not_in_table", "counts": None, "by": None, "renewed_in": []}}
DIVISION = {"uses": ["image", "group"], "also": [], "unit": None, "apart": [], "open": False}
MINE = {**DIVISION, "uses": ["image", "none"], "unit": {"by": "c1", "counts": "animal"}}
TABLE = {"key": KEY, "cells": {"rows": [["file", "Genotype"], ["img_1", "WT"]], "merged": None}, "division": DIVISION, "by": "rules"}


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def good(answer=ANSWER, **more):
    return lambda request: Reply(json.dumps({"draft": answer, "model": "stand-in", "prompt_version": TABLE_READING_PROMPT_VERSION, **more}).encode())


def refusal(status, body=b""):
    def reply(request):
        raise urllib.error.HTTPError(request.full_url, status, "", {}, io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode()))
    return reply


@pytest.fixture
def screen(tmp_path, monkeypatch):
    """An app, its sessions, and the relay behind it."""
    class Screen:
        calls: list = []
        reply = staticmethod(good())

        def __init__(self):
            self.settings = Settings(tmp_path, app_origin="http://test", secure_cookies=False, proposal_url="https://relay.test",
                                     proposal_token="device", table_reading=True)
            self.app, self.calls = create_app(self.settings), []
            self.store = self.app.state.store
            monkeypatch.setattr(proposals._OPENER, "open", self.open)

        def open(self, request, timeout):
            self.calls.append((request.full_url, json.loads(request.data)))
            return self.reply(request)

        def person(self):
            client = TestClient(self.app, headers=HEADERS)
            assert client.post("/v1/invitations/redeem", json={"token": self.store.invite()}).status_code == 200
            return client

        def analysis(self, client):
            return client.post("/v1/workspaces", json={"title": "w"}).json()["id"]

        def rows(self, table):
            with self.store.read() as conn:
                return [dict(row) for row in conn.execute(select(table)).mappings()]

    return Screen()


def agree(client, allowed=True):
    return client.put("/v1/ai/table-reading", json={"allowed": allowed, "scope": TABLE_READING_SCOPE})


def ask(client, wid, key=KEY, context=CONTEXT):
    return client.post(f"/v1/workspaces/{wid}/table-reading", json={"key": key, "context": context})


def test_nothing_of_it_is_there_while_it_is_off(screen):
    client = screen.person()
    wid = screen.analysis(client)
    object.__setattr__(screen.settings, "table_reading", False)
    assert client.get("/v1/ai/table-reading").json()["enabled"] is False
    for response in (agree(client), client.get(f"/v1/workspaces/{wid}/table"), client.put(f"/v1/workspaces/{wid}/table", json=TABLE), ask(client, wid)):
        assert (response.status_code, response.json()["detail"]) == (404, "table_reading_disabled")
    assert screen.calls == [] and Settings(screen.settings.data_dir).table_reading is False


def test_a_table_is_sent_only_after_the_press_and_never_after_it_was_taken_back(screen):
    client = screen.person()
    wid = screen.analysis(client)
    assert client.get("/v1/ai/table-reading").json() == {"enabled": True, "state": "available", "allowed": False, "asked": False, "scope": "1",
                                                         "prompt_version": TABLE_READING_PROMPT_VERSION, "problem": None}
    assert (ask(client, wid).status_code, ask(client, wid).json()["detail"]) == (428, "table_reading_not_allowed")
    assert ask(client, wid, context=None).json()["state"] == "none"
    # A press on a page with another description does not count.
    assert client.put("/v1/ai/table-reading", json={"allowed": True, "scope": "0"}).status_code == 409
    assert screen.calls == []
    assert agree(client).json()["allowed"] is True
    first = ask(client, wid)
    assert first.json() == {"state": "answer", "answer": ANSWER, "correction": None, "reused": False}
    assert screen.calls == [("https://relay.test/v1/table-readings", {"context": CONTEXT, "prompt_version": TABLE_READING_PROMPT_VERSION})]
    assert agree(client, False).json()["allowed"] is False
    assert ask(client, wid, OTHER).status_code == 428 and len(screen.calls) == 1
    # What is known already is still used: nothing is sent for it.
    assert ask(client, wid).json()["reused"] is True and len(screen.calls) == 1


def test_the_offer_is_made_once_to_an_account(screen):
    client, other = screen.person(), screen.person()
    # The page says that it stood there; the researcher did not press.
    assert agree(client, False).json() | {"problem": 0} == client.get("/v1/ai/table-reading").json() | {"asked": True, "allowed": False, "problem": 0}
    assert other.get("/v1/ai/table-reading").json()["asked"] is False
    assert agree(client).json()["allowed"] is True


def test_a_new_description_of_what_is_sent_is_agreed_to_again(screen, monkeypatch):
    client = screen.person()
    wid = screen.analysis(client)
    agree(client)
    monkeypatch.setattr(table_readings, "TABLE_READING_SCOPE", "2")
    assert client.get("/v1/ai/table-reading").json() | {"problem": 0} == {
        "enabled": True, "state": "available", "allowed": False, "asked": False, "scope": "2",
        "prompt_version": TABLE_READING_PROMPT_VERSION, "problem": 0}
    assert ask(client, wid).status_code == 428 and screen.calls == []


def test_one_table_is_paid_for_once_by_an_account_and_never_shown_to_another(screen):
    one, other = screen.person(), screen.person()
    agree(one)
    agree(other)
    first, second = screen.analysis(one), screen.analysis(one)
    assert ask(one, first).json()["reused"] is False and ask(one, second).json() == {**ask(one, first).json(), "reused": True}
    assert len(screen.calls) == 1
    assert one.put(f"/v1/workspaces/{first}/table", json=TABLE).status_code == 204
    for response in (other.get(f"/v1/workspaces/{first}/table"), other.put(f"/v1/workspaces/{first}/table", json=TABLE), ask(other, first)):
        assert response.status_code == 404
    theirs = screen.analysis(other)
    assert ask(other, theirs, context=None).json()["state"] == "none"
    assert ask(other, theirs).json()["reused"] is False and len(screen.calls) == 2


def test_the_researchers_correction_counts_on_every_later_paste(screen):
    client = screen.person()
    agree(client)
    first, second = screen.analysis(client), screen.analysis(client)
    ask(client, first)
    for by, division in (("ai", DIVISION), ("rules", DIVISION), ("researcher", MINE)):
        assert client.put(f"/v1/workspaces/{first}/table", json={**TABLE, "division": division, "by": by}).status_code == 204
    kept = client.get(f"/v1/workspaces/{first}/table").json()
    assert kept == {**TABLE, "division": MINE, "by": "researcher"}
    assert ask(client, second).json() == {"state": "correction", "answer": None, "correction": MINE, "reused": True}
    # It was never read by a model, and is not from now on.
    assert client.put(f"/v1/workspaces/{second}/table", json={**TABLE, "key": OTHER, "division": MINE, "by": "researcher"}).status_code == 204
    assert ask(client, first, OTHER).json()["state"] == "correction" and len(screen.calls) == 1
    # The answer stays beside it, and what a page does by itself does not undo a correction.
    [row] = [row for row in screen.rows(table_answers) if row["key"] == KEY]
    assert (row["answer"], row["model"], row["prompt_version"], row["correction"]) == (ANSWER, "stand-in", TABLE_READING_PROMPT_VERSION, MINE)
    client.put(f"/v1/workspaces/{second}/table", json=TABLE)
    assert ask(client, second).json()["state"] == "correction"


def test_a_correction_made_while_the_model_reads_counts_before_its_answer(screen):
    client = screen.person()
    agree(client)
    wid = screen.analysis(client)

    def slow(request):
        client.put(f"/v1/workspaces/{wid}/table", json={**TABLE, "division": MINE, "by": "researcher"})
        return good()(request)
    screen.reply = slow
    assert ask(client, wid).json() == {"state": "correction", "answer": None, "correction": MINE, "reused": False}
    [row] = screen.rows(table_answers)
    assert row["state"] == "complete" and row["answer"] == ANSWER


def test_two_pastes_at_once_ask_once(screen):
    client = screen.person()
    agree(client)
    first, second = screen.analysis(client), screen.analysis(client)
    begun, go = threading.Event(), threading.Event()

    def slow(request):
        begun.set()
        assert go.wait(20)
        return good()(request)
    screen.reply = slow
    answers = []
    running = threading.Thread(target=lambda: answers.append(ask(client, first)))
    running.start()
    assert begun.wait(20)
    try:
        assert (ask(client, second).status_code, ask(client, second).json()["detail"]) == (409, "table_reading_in_progress")
    finally:
        go.set()
        running.join(30)
    assert answers[0].status_code == 200 and ask(client, second).json()["reused"] is True and len(screen.calls) == 1


@pytest.mark.parametrize("reply, status, detail, again", [
    # Not paid for: the next paste asks anew.
    (refusal(404, {"code": "not_found"}), 503, "table_reading_unsupported", True),
    (refusal(400, {"code": "prompt_version_unsupported"}), 502, "proposal_service_version_mismatch", True),
    (refusal(401), 503, "proposal_service_unauthorized", True),
    (refusal(429, {"code": "rate_limited", "retry_after_seconds": 60}), 429, {"code": "proposal_rate_limited", "retry_after_seconds": 60}, True),
    (refusal(503, {"code": "model_unavailable", "billed": False}), 503, "proposal_model_unavailable", True),
    # Nobody knows, or it was: never again.
    (refusal(503, {"code": "model_unavailable"}), 503, "proposal_model_unavailable", False),
    (refusal(502, {"code": "model_output_invalid"}), 502, "proposal_model_output_invalid", False),
    (refusal(504), 503, "proposal_service_unavailable", False),
    (good({**ANSWER, "condition": ["Genotype"]}), 502, "proposal_response_invalid", False),
    (good(None), 502, "proposal_response_invalid", False),
    (good(prompt_version="2026-01-01.1"), 502, "proposal_service_version_mismatch", False),
    (lambda request: Reply(b"<html>"), 502, "proposal_response_invalid", False),
])
def test_a_reading_that_failed_is_repeated_only_when_it_was_not_paid_for(screen, reply, status, detail, again):
    client = screen.person()
    agree(client)
    wid = screen.analysis(client)
    screen.reply = reply
    failed = ask(client, wid)
    assert (failed.status_code, failed.json()["detail"]) == (status, detail)
    screen.reply = good()
    second = ask(client, wid)
    if again:
        assert second.json()["state"] == "answer" and len(screen.calls) == 2
    else:
        assert (second.status_code, second.json()["detail"], len(screen.calls)) == (409, "table_reading_not_repeated", 1)
        # The researcher's own division is still kept and used.
        client.put(f"/v1/workspaces/{wid}/table", json={**TABLE, "division": MINE, "by": "researcher"})
        assert ask(client, wid).json()["state"] == "correction"


def test_a_page_that_went_away_in_the_middle_is_not_paid_for_again(screen, monkeypatch):
    client = screen.person()
    agree(client)
    wid = screen.analysis(client)
    ask(client, wid)
    with screen.store.transaction() as conn:
        conn.execute(table_answers.update().values(state="pending", answer=None, lease_until=1))
    assert ask(client, wid).json()["detail"] == "table_reading_not_repeated"


def test_a_limit_that_was_reached_is_told_until_it_lifts(screen):
    client = screen.person()
    agree(client)
    wid = screen.analysis(client)
    later = (datetime.now(UTC) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    screen.reply = refusal(429, {"code": "quota_exceeded", "resets_at": later, "share": 0.8})
    assert ask(client, wid).json()["detail"] == {"code": "proposal_allowance_exhausted", "resets_at": later}
    assert client.get("/v1/ai/table-reading").json()["problem"] == {"code": "proposal_allowance_exhausted", "resets_at": later}
    with screen.store.transaction() as conn:
        conn.execute(table_consents.update().values(problem={"code": "proposal_allowance_exhausted", "resets_at": "2026-01-01T00:00:00Z"}))
    assert client.get("/v1/ai/table-reading").json()["problem"] is None
    screen.reply = good()
    assert ask(client, wid).status_code == 200


def test_the_table_goes_with_its_analysis_and_what_was_said_of_it_with_the_last_one(screen):
    client = screen.person()
    agree(client)
    first, second = screen.analysis(client), screen.analysis(client)
    ask(client, first)
    for wid in (first, second):
        client.put(f"/v1/workspaces/{wid}/table", json=TABLE)
    assert client.delete(f"/v1/workspaces/{first}").status_code == 200
    assert [row["workspace_id"] for row in screen.rows(kept_tables)] == [second] and len(screen.rows(table_answers)) == 1
    client.delete(f"/v1/workspaces/{second}")
    assert screen.rows(kept_tables) == [] == screen.rows(table_answers)
    # Another table in the place of the first one: the one before is gone.
    third = screen.analysis(client)
    for key in (KEY, OTHER):
        client.put(f"/v1/workspaces/{third}/table", json={**TABLE, "key": key})
    assert [row["key"] for row in screen.rows(kept_tables)] == [OTHER]


def test_an_analysis_that_ran_out_takes_its_table_along(screen):
    client = screen.person()
    agree(client)
    wid = screen.analysis(client)
    ask(client, wid)
    client.put(f"/v1/workspaces/{wid}/table", json=TABLE)
    with screen.store.transaction() as conn:
        conn.execute(workspaces.update().values(expires=1))
    cleanup(screen.store)
    assert screen.rows(kept_tables) == [] == screen.rows(table_answers)


def test_what_is_kept_of_an_answer_holds_no_text_of_the_table(screen):
    client = screen.person()
    agree(client)
    wid = screen.analysis(client)
    ask(client, wid)
    client.put(f"/v1/workspaces/{wid}/table", json={**TABLE, "division": MINE, "by": "researcher"})
    for text in ("Genotype", "WT", "img_1"):
        assert text not in json.dumps(screen.rows(table_answers) + screen.rows(table_consents))


def test_a_question_or_a_table_that_is_not_the_contracts_is_refused(screen):
    client = screen.person()
    agree(client)
    wid = screen.analysis(client)
    wide = {**CONTEXT, "columns": [{**CONTEXT["columns"][1], "token": f"c{at}", "header": "h" * 80, "values": []} for at in range(400)]}
    assert ask(client, wid, context=wide).json()["detail"] == "table_reading_too_large"
    for response in (ask(client, wid, "short"), ask(client, wid, context={**CONTEXT, "path": "/home/x"}),
                     client.put(f"/v1/workspaces/{wid}/table", json={**TABLE, "by": "model"}),
                     client.put(f"/v1/workspaces/{wid}/table", json={**TABLE, "division": {**DIVISION, "also": ["Genotype"]}})):
        assert response.status_code == 422
    big = {**TABLE, "cells": {"rows": [["x" * 1000] * 100] * 90, "merged": None}}
    assert client.put(f"/v1/workspaces/{wid}/table", json=big).json()["detail"] == "table_too_large"
    nul = {**TABLE, "cells": {"rows": [["a\0b"]], "merged": [{"row": 0, "column": 0, "rows": 2, "columns": 1}]}}
    assert client.put(f"/v1/workspaces/{wid}/table", json=nul).status_code == 204
    assert client.get(f"/v1/workspaces/{wid}/table").json()["cells"]["rows"] == [["ab"]]
    assert screen.calls == []
