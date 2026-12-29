"""What the Web service does every ten minutes. Nothing of it runs while nobody uses it, so a clock outside (Cloud Scheduler) has to
call: jobs whose containers have gone wait again, and those that wait are handed over (docs/drafts/cloud-migration/units-database.md, K23)."""

import base64
import json
import logging
import random
import time
from collections.abc import Sequence

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import func, select
from starlette.datastructures import Headers

from ..config import Settings
from ..db import Store, jobs, workspaces
from ..purge import purge_workspace, rows_after_purge
from . import job_queue
from .dispatch import dispatch

AT_ONCE = 5  # Workspaces that one call removes.
REMOVING_SECONDS = 60.0  # after which it begins no further one: the clock waits for 120 seconds.
log = logging.getLogger(__name__)


def caller(headers: Headers) -> str | None:
    """The account that Cloud Run has let in, by the address in its token. Cloud Run has checked the signature and taken it off. Of the
    two headers it checks the first one alone, where it is there. The entry always sends that one, with its own account."""
    for name in ("x-serverless-authorization", "authorization"):
        if sent := headers.getlist(name):
            break
    else:
        return None
    try:
        [value] = sent
        kind, token = value.split(" ")
        _, payload, _ = token.split(".")
        claims = json.loads(base64.b64decode(payload + "=" * (-len(payload) % 4), altchars=b"-_", validate=True))
        return claims["email"] if kind.lower() == "bearer" and claims["email_verified"] is True else None
    except (ValueError, KeyError, TypeError):
        return None


def remove_expired(store: Store, failures: list[Exception]) -> int:
    """Removes the workspaces whose time is over, and once more those that got rows after they were removed (not counted). What cannot be
    removed now is noted in `failures`. The order is another one each time: one that takes all the time and fails keeps no other one back
    for good. A file that came late without a row is left to the sweep of the night (K16-2)."""
    with store.read() as conn:
        expired: Sequence[str] = conn.execute(
            select(workspaces.c.id).where(store.workspace_expired_filter(store.now(conn)), workspaces.c.title != "")
            .order_by(workspaces.c.id)).scalars().all()
        due = [*expired, *rows_after_purge(conn)]
    random.shuffle(due)
    begun, removed = time.monotonic(), 0
    for wid in due:
        if removed == AT_ONCE or time.monotonic() - begun > REMOVING_SECONDS:
            break
        try:
            purge_workspace(store, wid)
            if wid in expired:
                with store.read() as conn:  # It stays while a container still writes there.
                    removed += conn.execute(select(workspaces.c.title).where(workspaces.c.id == wid)).scalar() == ""
        except Exception as error:
            log.error("removal_failed %s %s", wid, type(error).__name__)  # Its text can hold a name.
            failures.append(error)
    return removed


def connect_maintenance(api: FastAPI, settings: Settings, store: Store) -> None:
    @api.post("/v1/internal/maintenance/tick", include_in_schema=False)
    def tick(request: Request) -> dict[str, int]:
        if caller(request.headers) not in settings.maintenance_callers:
            raise HTTPException(403, "caller_not_allowed")
        failures: list[Exception] = []
        with store.transaction() as conn:
            returned = job_queue.expire(conn, store.now(conn))
        handed = dispatch(store, settings, api.state.spawner, None, probe=True, failures=failures)
        expired = remove_expired(store, failures) if settings.workspace_retention_mode == "ttl" else 0
        with store.read() as conn:
            running, waiting = (conn.execute(select(func.count()).select_from(jobs).where(jobs.c.state == state)).scalar_one()
                                for state in ("running", "queued"))
        done = {"returned": returned, "handed": handed, "expired": expired, "running": running, "waiting": waiting}
        # Cloud Run takes a line of JSON as a record of the log. Nothing shows what `logging` gets below a warning.
        print(json.dumps({"severity": "ERROR" if failures else "INFO", "event": "tick", **done}), flush=True)
        if failures:
            raise HTTPException(500, "maintenance_incomplete")
        return done
