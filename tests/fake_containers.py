"""Test helper: laboratories with jobs, for the queue of the Web service (cloud/job_queue.py)."""

import base64

from cytellect_api.config import Settings
from cytellect_api.db import jobs, revisions, uid, workspaces

KEY = base64.urlsafe_b64encode(bytes(32)).rstrip(b"=").decode()  # It signs for nobody.
MANUAL = {"recipe": {"source": "manual"}}


def cloud(folder, **settings):
    """The settings of the Web service, whose workspaces stay until someone deletes them."""
    return Settings(folder, **{"app_origin": "https://app.example", "workspace_retention_mode": "manual", "runtime": "cloud",
                               "environment": "production", "code_revision": "0" * 40, "ticket_key": KEY, **settings})


def do(store, function, *arguments, **options):
    """What one caller does in one transaction."""
    with store.transaction() as conn:
        return function(conn, *arguments, **options)


def workspace(store, lab=None, **values):
    wid = uid()
    do(store, lambda conn: conn.execute(workspaces.insert().values(**{
        "id": wid, "owner": f"lab:{lab}", "title": "queue", "created": 1.0, "expires": 1.0, "bytes": 0, "lab_id": lab, **values})))
    return wid


def analysis(store, wid, config, state="queued", outcome=None):
    """A revision, as a request for an analysis makes one."""
    rid = uid()
    do(store, lambda conn: conn.execute(revisions.insert().values(id=rid, workspace_id=wid, config=config, state=state, created=1.0, outcome=outcome)))
    return rid


def job(store, wid, created=1.0, *, kind="statistics", rid="none", payload=None):
    jid = uid()
    do(store, lambda conn: conn.execute(jobs.insert().values(
        id=jid, workspace_id=wid, revision_id=rid, kind=kind, state="queued", payload=payload or {}, created=created, attempts=0)))
    return jid


def step(store, wid, field=0, index=0, run=1.0, config=MANUAL):
    """A step of a workspace run: the analysis of one image."""
    rid = analysis(store, wid, {"field_ids": [f"image-{field}"], **config})
    return job(store, wid, run + 100, kind="analysis", rid=rid,
               payload={"run_step": {"run": str(run), "created": run, "field": field, "step": index}})
