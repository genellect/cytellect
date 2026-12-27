"""The table that a researcher pasted beside the images (docs/drafts/researcher-flow/table-reading.md §5, §6).

The table and the last use of its columns are kept with the analysis. What a model says its columns mean is asked for
once for a table of one kind and account (`key`, made by the page: table-asked.ts), through the proposal service, and only
after the researcher agreed once to what is sent. A correction by the researcher counts before it, on every later paste.
Answers and corrections are tokens without any text of the table; the page holds them against the table it has.

Everything here is closed while `CYTELLECT_TABLE_READING` is not `true`.
"""
import json
import time
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from cytellect_analysis.table_reading_contracts import (
    TABLE_READING_BYTES,
    TABLE_READING_PROMPT_VERSION,
    TABLE_READING_SCOPE,
    TableDivision,
    TableReadingAnswer,
    TableReadingContext,
)
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError
from sqlalchemy import delete, select, update

from .db import table_answers, table_consents, table_readings, workspaces
from .proposals import (
    ProposalServiceError,
    effective_settings,
    post_to_service,
    service_url,
    while_busy,
    without_nul,
)

ROUTE = "/v1/table-readings"
# A sheet of 5,000 images with 100 columns fits; a larger one divides the images and is not kept.
CELLS_BYTES = 8 * 1024**2
Key = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class TableModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Merge(TableModel):
    row: Annotated[int, Field(ge=0)]
    column: Annotated[int, Field(ge=0)]
    rows: Annotated[int, Field(ge=1)]
    columns: Annotated[int, Field(ge=1)]


class PastedCells(TableModel):
    """What was copied, as the page reads it (cells.ts)."""
    rows: list[list[str]] = Field(min_length=1, max_length=20_001)
    merged: list[Merge] | None


class KeptTable(TableModel):
    key: Key
    cells: PastedCells
    division: TableDivision
    # Who said what the columns are used for: the rules of the page, a model, or the researcher.
    by: Literal["rules", "ai", "researcher"]


class TableConsent(TableModel):
    allowed: StrictBool
    # The description that the page showed.
    scope: Annotated[str, Field(min_length=1, max_length=20)]


class TableProblem(TableModel):
    code: str
    resets_at: str | None = None


class TableReadingStatus(TableModel):
    """What the page needs before it offers anything. `enabled` false: it shows nothing of it."""
    enabled: bool
    state: Literal["available", "sign_in_required", "unconfigured", "misconfigured"]
    allowed: bool
    # The offer stood on the screen of this account already: it is made once, and found again in the settings.
    asked: bool = False
    scope: str = TABLE_READING_SCOPE
    prompt_version: str = TABLE_READING_PROMPT_VERSION
    problem: TableProblem | None = None


class TableQuestion(TableModel):
    key: Key
    # Null asks only for what is known of a table of this kind; nothing is sent then.
    context: TableReadingContext | None


class TableKnown(TableModel):
    state: Literal["none", "answer", "correction"]
    answer: TableReadingAnswer | None = None
    correction: TableDivision | None = None
    # No model was asked for this one.
    reused: bool = True


def forget_tables(conn, wid: str) -> None:
    """The table goes with its analysis, and so does what was said of it, unless another analysis of the account has such a table."""
    kept = conn.execute(select(table_readings.c.owner, table_readings.c.key).where(
        table_readings.c.workspace_id == wid)).first()
    if kept is None:
        return
    conn.execute(delete(table_readings).where(table_readings.c.workspace_id == wid))
    other = conn.execute(select(table_readings.c.workspace_id).where(
        table_readings.c.owner == kept.owner, table_readings.c.key == kept.key).order_by(table_readings.c.workspace_id)).first()
    if other is None:
        conn.execute(delete(table_answers).where(
            table_answers.c.owner == kept.owner, table_answers.c.key == kept.key, table_answers.c.state != "pending"))


def _current(problem) -> TableProblem | None:
    """A limit that was reached, until it lifts."""
    resets = (problem or {}).get("resets_at")
    try:
        over = not resets or datetime.fromisoformat(resets.replace("Z", "+00:00")) <= datetime.now(UTC)
    except (ValueError, TypeError):
        over = True
    return None if over else TableProblem.model_validate(problem)


def register_table_routes(api, store, settings, owner, workspace, credentials=None):
    Owner = Annotated[str, Depends(owner)]

    def enabled() -> None:
        if not settings.table_reading or settings.demo:
            raise HTTPException(404, "table_reading_disabled")

    def service_state() -> Literal["available", "sign_in_required", "unconfigured", "misconfigured"]:
        try:
            if service_url(effective_settings(settings, credentials)):
                return "available"
        except (ValueError, OSError):
            return "misconfigured"
        if settings.proposal_url or settings.proposal_token:
            return "misconfigured"
        return "sign_in_required" if credentials is not None else "unconfigured"

    def consent(conn, who: str):
        row = conn.execute(select(table_consents).where(table_consents.c.owner == who)).mappings().first()
        return row, bool(row and row["allowed"] and not row["withdrawn"] and row["scope"] == TABLE_READING_SCOPE)

    @api.get("/v1/ai/table-reading", response_model=TableReadingStatus)
    def status(who: Owner):
        """Local reads only: no call, no credential and no address."""
        if not settings.table_reading or settings.demo:
            return TableReadingStatus(enabled=False, state="unconfigured", allowed=False)
        with store.read() as conn:
            row, allowed = consent(conn, who)
        return TableReadingStatus(enabled=True, state=service_state(), allowed=allowed, scope=TABLE_READING_SCOPE,
                                  asked=bool(row and row["scope"] == TABLE_READING_SCOPE), problem=_current(row["problem"]) if row else None)

    @api.put("/v1/ai/table-reading", response_model=TableReadingStatus)
    def agree(body: TableConsent, who: Owner):
        """The researcher's word, for all browsers of the account. It counts for the description that was on the screen."""
        enabled()
        if body.allowed and body.scope != TABLE_READING_SCOPE:
            raise HTTPException(409, "table_reading_scope_changed")
        now = time.time()
        values = {"scope": body.scope, "allowed": now, "withdrawn": None} if body.allowed else {"scope": body.scope, "withdrawn": now}
        with store.transaction() as conn:
            row, _ = consent(conn, who)
            if row is None:
                conn.execute(table_consents.insert().values(**{"owner": who, "allowed": None, **values}))
            else:
                conn.execute(update(table_consents).where(table_consents.c.owner == who).values(**values))
        return status(who)

    @api.get("/v1/workspaces/{wid}/table", response_model=KeptTable | None)
    def kept_table(wid: str, who: Owner):
        workspace(wid, who)
        enabled()
        with store.read() as conn:
            row = conn.execute(select(table_readings).where(table_readings.c.workspace_id == wid)).mappings().first()
        return None if row is None else KeptTable(key=row["key"], cells=row["cells"], division=row["division"], by=row["by"])

    @api.put("/v1/workspaces/{wid}/table", status_code=204)
    def keep_table(wid: str, body: KeptTable, who: Owner):
        workspace(wid, who)
        enabled()
        cells = without_nul(body.cells.model_dump(mode="json"))
        if len(json.dumps(cells, ensure_ascii=False).encode()) > CELLS_BYTES:
            raise HTTPException(413, "table_too_large")
        now, division = time.time(), body.division.model_dump(mode="json")
        values = {"owner": who, "key": body.key, "changed": now, "cells": cells, "division": division, "by": body.by}
        with store.transaction() as conn:
            live = conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().first()
            if not store.workspace_is_live(live, now) or live["owner"] != who:
                raise HTTPException(404, "workspace_not_found")
            before = conn.execute(select(table_readings.c.key).where(table_readings.c.workspace_id == wid)).first()
            if before is not None and before.key != body.key:
                forget_tables(conn, wid)
                before = None
            if before is None:
                conn.execute(table_readings.insert().values(workspace_id=wid, created=now, **values))
            else:
                conn.execute(update(table_readings).where(table_readings.c.workspace_id == wid).values(**values))
            if body.by == "researcher":
                known = conn.execute(select(table_answers.c.id).where(
                    table_answers.c.owner == who, table_answers.c.key == body.key)).first()
                if known is None:
                    conn.execute(table_answers.insert().values(id=str(uuid.uuid4()), owner=who, key=body.key, state="none",
                                                               created=now, lease_until=0, correction=division, corrected=now))
                else:
                    conn.execute(update(table_answers).where(table_answers.c.id == known.id).values(correction=division, corrected=now))

    def known_of(row) -> TableKnown | None:
        if row is None:
            return None
        if row["correction"]:
            return TableKnown(state="correction", correction=row["correction"])
        return TableKnown(state="answer", answer=row["answer"]) if row["state"] == "complete" else None

    @api.post("/v1/workspaces/{wid}/table-reading", response_model=TableKnown)
    def read_table(wid: str, body: TableQuestion, who: Owner):
        """What the columns of this table mean: the researcher's own correction, an answer that was kept, or one call."""
        workspace(wid, who)
        enabled()
        service = effective_settings(settings, credentials)
        request_id, now = str(uuid.uuid4()), time.time()
        with store.transaction() as conn:
            row = conn.execute(select(table_answers).where(table_answers.c.owner == who, table_answers.c.key == body.key)).mappings().first()
            known = known_of(row)
            if known:
                return known
            if body.context is None:
                return TableKnown(state="none")
            _, allowed = consent(conn, who)
            if not allowed:
                raise HTTPException(428, "table_reading_not_allowed")
            if service_state() != "available":
                raise HTTPException(503, "proposal_service_disabled")
            context = body.context.model_dump(mode="json")
            if len(json.dumps(context, ensure_ascii=False, separators=(",", ":")).encode()) > TABLE_READING_BYTES:
                raise HTTPException(413, "table_reading_too_large")
            asked = store.now(conn)
            if row and row["state"] == "pending" and row["lease_until"] > asked:
                raise HTTPException(409, "table_reading_in_progress")
            if row and row["state"] in ("pending", "failed"):
                # That request may have been paid for: a table is never paid for twice.
                raise HTTPException(409, "table_reading_not_repeated")
            lease = {"state": "pending", "request_id": request_id, "lease_until": asked + settings.proposal_timeout_seconds + 30}
            held = time.monotonic() + settings.proposal_timeout_seconds + 30
            if row:
                conn.execute(update(table_answers).where(table_answers.c.id == row["id"]).values(**lease))
            else:
                conn.execute(table_answers.insert().values(id=str(uuid.uuid4()), owner=who, key=body.key, created=now, **lease))

        def finish(problem: dict | None, **values) -> None:
            with store.transaction() as conn:
                conn.execute(update(table_answers).where(table_answers.c.owner == who, table_answers.c.key == body.key, table_answers.c.request_id == request_id,
                                                         table_answers.c.state == "pending").values(**values))
                conn.execute(update(table_consents).where(table_consents.c.owner == who).values(problem=problem))

        try:
            payload = post_to_service(service, ROUTE, {"context": context, "prompt_version": TABLE_READING_PROMPT_VERSION}, request_id)
            answer = TableReadingAnswer.model_validate(payload.get("draft"))
            if payload["prompt_version"] != TABLE_READING_PROMPT_VERSION:
                raise ProposalServiceError(502, "proposal_service_version_mismatch")
        except ProposalServiceError as error:
            limit = {"code": error.code, "resets_at": error.extra["resets_at"]} if error.extra.get("resets_at") else None
            state = "failed" if error.may_have_charged else "unbilled"
            while_busy(lambda: finish(limit, state=state), held)
            raise HTTPException(error.status, error.detail) from None
        except ValidationError:
            while_busy(lambda: finish(None, state="failed"), held)
            raise HTTPException(502, "proposal_response_invalid") from None
        except BaseException:
            while_busy(lambda: finish(None, state="failed"), held)
            raise
        while_busy(lambda: finish(None, state="complete", answered=time.time(), answer=answer.model_dump(mode="json"),
                                  model=payload["model"], prompt_version=payload["prompt_version"]), held)
        # The researcher may have corrected the same table meanwhile: that counts.
        with store.read() as conn:
            known = known_of(conn.execute(select(table_answers).where(table_answers.c.owner == who, table_answers.c.key == body.key)).mappings().first())
        return (known or TableKnown(state="answer", answer=answer)).model_copy(update={"reused": False})
