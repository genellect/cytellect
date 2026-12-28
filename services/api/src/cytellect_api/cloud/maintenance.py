"""What the Web service does every ten minutes. Nothing of it runs while nobody uses it, so a clock outside (Cloud Scheduler) has to
call: jobs whose containers have gone wait again, and those that wait are handed over (docs/drafts/cloud-migration/units-database.md, K23)."""

import base64
import json
import logging
import time
from collections.abc import Sequence

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import func, select
from starlette.datastructures import Headers

from ..config import Settings
from ..db import Store, jobs, workspaces
from ..purge import purge_workspace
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


def remove_expired(store: Store) -> int:
    """Removes the workspaces whose time is over, the oldest first. One that cannot be removed now keeps no other one back."""
    with store.read() as conn:
        due: Sequence[str] = conn.execute(
            select(workspaces.c.id).where(store.workspace_expired_filter(store.now(conn)), workspaces.c.title != "")
            .order_by(workspaces.c.expires, workspaces.c.id)).scalars().all()
    begun, removed, failed = time.monotonic(), 0, None
    for wid in due:
        if removed == AT_ONCE or time.monotonic() - begun > REMOVING_SECONDS:
            break
        try:
            purge_workspace(store, wid)
            with store.read() as conn:  # It stays while a container still writes there.
                removed += conn.execute(select(workspaces.c.title).where(workspaces.c.id == wid)).scalar() == ""
        except Exception as error:
            failed = failed or error
    if failed is not None:
        raise failed
    return removed


def connect_maintenance(api: FastAPI, settings: Settings, store: Store) -> None:
    @api.post("/v1/internal/maintenance/tick", include_in_schema=False)
    def tick(request: Request) -> dict[str, int]:
        if caller(request.headers) not in settings.maintenance_callers:
            raise HTTPException(403, "caller_not_allowed")
        with store.transaction() as conn:
            returned = job_queue.expire(conn, store.now(conn))
        handed = dispatch(store, settings, api.state.spawner, None, probe=True)
        expired = remove_expired(store) if settings.workspace_retention_mode == "ttl" else 0
        with store.read() as conn:
            running, waiting = (conn.execute(select(func.count()).select_from(jobs).where(jobs.c.state == state)).scalar_one()
                                for state in ("running", "queued"))
        done = {"returned": returned, "handed": handed, "expired": expired, "running": running, "waiting": waiting}
        log.info("tick %s", json.dumps(done))
        return done
