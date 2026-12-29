"""No real provider calls: scientific proposal and billing-state invariants."""
import io
import json
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor

import pytest
from cytellect_analysis.proposal_contracts import PROPOSAL_PROMPT_VERSION, ProposalContext
from cytellect_analysis.proposal_validation import validate_draft
from cytellect_api import proposals
from cytellect_api.app import create_app
from cytellect_api.db import assistant_messages, fields, proposal_drafts, revisions, workspaces
from fastapi.testclient import TestClient
from sqlalchemy import update
from test_api_worker import HEADERS, authenticated
from test_proposals import ACTIN_DRAFT, CONTEXT, FakeResponse, codes, configured, draft
from test_region_api import make_field, region_request

BODY = {"transmission_confirmed": True}
REPLY = json.dumps({"draft": ACTIN_DRAFT, "model": "gpt-6.1-sol", "prompt_version": PROPOSAL_PROMPT_VERSION}).encode()


@pytest.mark.parametrize("status,code", [(400, "prompt_version_unsupported"), (400, "request_invalid"),
                                      (401, "unauthorized"), (403, "revoked"), (429, "quota_exhausted"),
                                      (503, "proposal_service_disabled")])
def test_known_pre_model_failures_can_be_sent_after_fix_without_a_paid_retry(tmp_path, monkeypatch, status, code):
    responses = iter([None, REPLY])
    def reply(request):
        body = next(responses)
        if body is None:
            raise urllib.error.HTTPError(request.full_url, status, "pre-model", {}, io.BytesIO(json.dumps({"code": code}).encode()))
        return FakeResponse(body)
    client, wid, calls = configured(tmp_path, monkeypatch, reply)
    path = f"/v1/workspaces/{wid}/proposal-drafts"
    first = client.post(path, json=BODY, headers=HEADERS)
    assert first.status_code >= 400
    assert client.app.state.store.rows(proposal_drafts)[0]["state"] == "unbilled"
    restarted = TestClient(create_app(client.app.state.settings))
    restarted.cookies.update(client.cookies)
    assert restarted.post(path, json=BODY, headers=HEADERS).status_code == 200
    assert len(calls) == 2


def test_ratio_requires_background_and_paired_three_conditions_are_unsupported():
    assert "proposal_background_not_available" in codes(draft(), CONTEXT.model_copy(update={"background_available": False}))
    paired = draft(statistics={"kind": "comparison", "test": "paired-t", "omnibus": None, "association": None})
    assert "proposal_paired_condition_count_unsupported" in codes(
        paired, CONTEXT.model_copy(update={"condition_count": 3, "pairing_known": True}))
    assert "proposal_independent_units_insufficient" in codes(draft(), CONTEXT.model_copy(update={"units_per_condition": [1, 3]}))
    assert "proposal_design_requires_paired" in codes(draft(), CONTEXT.model_copy(update={"pairing_known": True}))


def test_association_axes_and_regions_are_executable_and_multiple_analyses_are_separate():
    metric = {"metric": "mean_raw", "channel": "c3", "region": "nucleus"}
    ratio = {"metric": "area", "channel": None, "region": "nucleus"}
    association = {"kind": "association", "test": None, "omnibus": None, "association": "spearman", "x": metric, "y": ratio}
    raw = draft(additional_analyses=[association], figures=[
        *draft()["figures"], {"kind": "association-scatter", **ratio, "analysis_index": 1}])
    assert len(validate_draft(CONTEXT, raw, model="m", prompt_version="p").draft.additional_analyses) == 1
    association["y"] = metric
    assert "proposal_association_axes_identical" in codes(raw)
    assert "proposal_metric_region_required" in codes(draft(metrics=[{"metric": "mean_raw", "channel": "c3"}]))
    with pytest.raises(ValueError, match="proposal_context_channel_duplicate"):
        ProposalContext(field_count=1, channels=[{"token": "a"}, {"token": "a"}])


def test_cached_proposal_survives_restart_and_checks_ownership(tmp_path, monkeypatch):
    client, wid, calls = configured(tmp_path, monkeypatch, lambda request: FakeResponse(REPLY))
    path = f"/v1/workspaces/{wid}/proposal-drafts"
    first = client.post(path, json=BODY, headers=HEADERS)
    assert first.status_code == 200, first.text
    app = create_app(client.app.state.settings)
    restarted = TestClient(app)
    restarted.cookies.update(client.cookies)
    resent = restarted.post(path, json=BODY, headers=HEADERS).json()
    assert resent["proposal"] == first.json()["proposal"] and resent["message"]["state"] == "answered"  # from the record, after a restart
    assert len(calls) == 1
    stranger = TestClient(app)
    stranger.post("/v1/invitations/redeem", json={"token": app.state.store.invite()}, headers=HEADERS)
    assert stranger.post(path, json=BODY, headers=HEADERS).status_code == 404
    object.__setattr__(app.state.settings, "proposal_prompt_version", "different")
    assert restarted.post(path, json=BODY, headers=HEADERS).json()["detail"] == "proposal_service_version_mismatch"
    assert len(calls) == 2


def test_concurrent_requests_make_only_one_provider_call(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def blocked(request):
        entered.set()
        assert release.wait(10)
        return FakeResponse(REPLY)

    client, wid, calls = configured(tmp_path, monkeypatch, blocked)
    path = f"/v1/workspaces/{wid}/proposal-drafts"
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.post, path, json=BODY, headers=HEADERS)
        assert entered.wait(10)
        second = client.post(path, json=BODY, headers=HEADERS)
        release.set()
        assert second.status_code == 409 and second.json()["detail"] == "proposal_request_in_progress"
        assert first.result().status_code == 200
    assert len(calls) == 1


def test_timeout_needs_explicit_retry_and_uses_new_provider_request_id(tmp_path, monkeypatch):
    ids = []

    def timeout(request):
        ids.append(request.headers["Idempotency-key"])
        raise urllib.error.URLError("sanitized")

    client, wid, calls = configured(tmp_path, monkeypatch, timeout)
    path = f"/v1/workspaces/{wid}/proposal-drafts"
    assert client.post(path, json=BODY, headers=HEADERS).status_code == 503
    assert client.post(path, json=BODY, headers=HEADERS).json()["detail"] == "proposal_explicit_retry_required"
    assert len(calls) == 1
    assert client.post(path, json={**BODY, "retry_failed": True}, headers=HEADERS).status_code == 503
    assert len(ids) == 2 and ids[0] != ids[1]


@pytest.mark.parametrize("source", ["manual", "cellpose_cell"])
def test_adopted_cells_are_regions_to_measure(tmp_path, monkeypatch, source):
    client, app, _ = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "cells"}).json()["id"]
    fid = make_field(client, wid, labels=False).json()["id"]
    path = f"/v1/workspaces/{wid}/selection"
    selection = client.post(path, headers=HEADERS, json=client.get(path).json()).json()
    assert not proposals.build_context(store, wid, "")[0].supplied_regions
    with store.transaction() as conn:
        conn.execute(revisions.insert().values(id="cells", workspace_id=wid, state="succeeded", reviewed=False, created=1.0, config={
            "field_ids": [fid], "recipe": {"source": source, "region_set_id": "cell", "defining_channel_id": "actin"}}))
    selection["entries"][0]["revision_id"] = "cells"
    assert client.post(path, headers=HEADERS, json=selection).status_code == 200
    assert proposals.build_context(store, wid, "")[0].supplied_regions


def test_background_only_from_current_complete_cohort_and_no_mixed_region_claim(tmp_path, monkeypatch):
    client, wid, _ = configured(tmp_path, monkeypatch, lambda request: FakeResponse(REPLY))
    store = client.app.state.store
    fid = store.rows(fields, workspace_id=wid)[0]["id"]
    assert not proposals.build_context(store, wid, "")[0].background_available
    response = client.post(f"/v1/workspaces/{wid}/region-analyses", json=region_request(fid), headers=HEADERS)
    assert response.status_code == 202, response.text
    assert proposals.build_context(store, wid, "")[0].background_available
    assert make_field(client, wid, labels=False).status_code == 201
    context, _ = proposals.build_context(store, wid, "")
    assert not context.background_available and not context.supplied_regions
    # An old complete revision never lends its background to a newer empty one.
    rid = response.json()["revision_id"]
    with store.transaction() as conn:
        revision = store.one(revisions, id=rid)
        conn.execute(update(revisions).where(revisions.c.id == rid).values(config={**revision["config"], "backgrounds": {}}))
    assert not proposals.build_context(store, wid, "")[0].background_available


def test_expiry_during_provider_call_never_publishes_result(tmp_path, monkeypatch):
    client, wid, _ = configured(tmp_path, monkeypatch, lambda request: FakeResponse(REPLY))
    store = client.app.state.store

    def expire(request, timeout):
        with store.transaction() as conn:
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(expires=time.time() - 1))
        return FakeResponse(REPLY)

    monkeypatch.setattr(proposals._OPENER, "open", expire)
    assert client.post(f"/v1/workspaces/{wid}/proposal-drafts", json=BODY, headers=HEADERS).status_code == 404
    assert all(row["proposal"] is None for row in store.rows(proposal_drafts, workspace_id=wid))
    # The message is closed with the reason, and the request released: neither stays pending.
    assert [(row["state"], row["reasons"], row["stage"]) for row in store.rows(assistant_messages, workspace_id=wid)] == [
        ("failed", ["workspace_not_found"], "context")]
    assert [row["state"] for row in store.rows(proposal_drafts, workspace_id=wid)] == ["failed"]


def test_channel_tokens_are_opaque_and_cannot_collide(tmp_path, monkeypatch):
    client, wid, _ = configured(tmp_path, monkeypatch, lambda request: FakeResponse(REPLY))
    store = client.app.state.store
    row = store.rows(fields, workspace_id=wid)[0]
    info = {**row["image_info"], "channels": [
        {**row["image_info"]["channels"][0], "channel_id": identifier} for identifier in ("A", "a", "ch1")]}
    with store.transaction() as conn:
        conn.execute(update(fields).where(fields.c.id == row["id"]).values(image_info=info))
    context, links = proposals.build_context(store, wid, "")
    assert [item.token for item in context.channels] == ["ch1", "ch2", "ch3"]
    assert [item.channel_id for item in links] == ["A", "a", "ch1"]


def test_cleanup_removes_private_drafts_and_cache_rejects_changed_local_design(tmp_path, monkeypatch):
    from cytellect_worker.main import cleanup

    client, wid, calls = configured(tmp_path, monkeypatch, lambda request: FakeResponse(REPLY))
    store = client.app.state.store
    path = f"/v1/workspaces/{wid}/proposal-drafts"
    assert client.post(path, json=BODY, headers=HEADERS).status_code == 200
    row = store.rows(fields, workspace_id=wid)[0]
    with store.transaction() as conn:
        conn.execute(update(fields).where(fields.c.id == row["id"]).values(metadata={**row["metadata"], "condition": "other"}))
    assert client.post(path, json=BODY, headers=HEADERS).status_code == 200
    assert len(calls) == 2  # Same anonymous counts, different private experimental design.
    assert client.delete(f"/v1/workspaces/{wid}", headers=HEADERS).status_code == 200
    assert client.post(path, json=BODY, headers=HEADERS).status_code == 404
    cleanup(store)
    assert store.rows(proposal_drafts, workspace_id=wid) == []


def test_context_change_during_call_releases_the_request(tmp_path, monkeypatch):
    client, wid, calls = configured(tmp_path, monkeypatch, lambda request: FakeResponse(REPLY))
    stamps = iter(["before", "after"])
    monkeypatch.setattr(proposals, "_source_stamp", lambda store, workspace_id: next(stamps, "after"))
    path = f"/v1/workspaces/{wid}/proposal-drafts"
    changed = client.post(path, json=BODY, headers=HEADERS)
    assert changed.status_code == 409 and changed.json()["detail"] == "proposal_context_changed"
    store = client.app.state.store
    with store.transaction() as conn:
        assert [row.state for row in conn.execute(proposal_drafts.select())] == ["failed"]
    # The changed workspace is a new request; the stale one is not left pending.
    assert client.post(path, json=BODY, headers=HEADERS).status_code == 200
    assert len(calls) == 2


@pytest.mark.parametrize("additional", [False, True])
@pytest.mark.parametrize("other_region", ["nucleoli", "nucleoplasm", None])
def test_association_requires_explicit_same_region_for_every_analysis(additional, other_region):
    x = {"metric": "mean_raw", "channel": "c3", "region": "nucleus"}
    y = {"metric": "mean_raw", "channel": "ncl", "region": other_region}
    association = {"kind": "association", "test": None, "omnibus": None,
                   "association": "pearson", "x": x, "y": y}
    raw = draft(metrics=[x, y], figures=[], **({"additional_analyses": [association]}
                if additional else {"statistics": association}))
    assert "proposal_association_same_region_required" in codes(raw)


@pytest.mark.parametrize("additional", [False, True])
def test_saved_proposal_axes_cannot_change_region(additional):
    from cytellect_api.analysis_spec import AnalysisSpecView, AnalysisSpecWrite

    method = {"kind": "association", "test": None, "omnibus": None, "association": "pearson",
              "x": {"metric": "mean_raw", "channel": "c3", "region": "nucleoli"},
              "y": {"metric": "mean_raw", "channel": "ncl", "region": "nucleus"}}
    body = {"channel_assignment_version": 0, **({"additional_analyses": [method]}
            if additional else {"statistics": {"method": method}})}
    # Historical settings remain readable so the operator can replace the proposal.
    assert AnalysisSpecView.model_validate({"version": 1, "spec": body}).spec is not None
    with pytest.raises(ValueError, match="proposal_association_same_region_required"):
        AnalysisSpecWrite.model_validate({"version": 1, "spec": body})


@pytest.mark.sqlite_only
def test_an_older_app_does_not_open_a_database_of_a_newer_schema(tmp_path):
    """#284 W2 adds migration 0013; a version that does not know a revision refuses to start and changes nothing."""
    import sqlite3

    import pytest
    from alembic.util import CommandError
    from cytellect_api.db import Store
    Store(tmp_path).engine.dispose()
    with sqlite3.connect(tmp_path / "cytellect.sqlite") as conn:
        conn.execute("UPDATE alembic_version SET version_num = '9999'")
    before = (tmp_path / "cytellect.sqlite").read_bytes()
    with pytest.raises(CommandError):
        Store(tmp_path)
    assert (tmp_path / "cytellect.sqlite").read_bytes() == before
