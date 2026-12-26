"""Test helper: laboratories with jobs, and threads in the place of the containers that the Web service starts (cloud/dispatch.py). A
container shows its ticket, ends its job and calculates nothing. What it does is what the routes of K12-2 will do for a real one."""

import base64
import json
import threading
import time

from cytellect_api.cloud import job_queue
from cytellect_api.cloud.dispatch import dispatch
from cytellect_api.config import Settings
from cytellect_api.db import add_job, jobs, revisions, uid, workspaces
from sqlalchemy import update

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
    """A job as a request makes one, with a time that the test chooses."""
    config = store.one(revisions, id=rid)["config"] if kind == "analysis" else None

    def make(conn):
        jid = add_job(conn, cloud(store.root), wid, rid, kind, payload or {}, config)
        conn.execute(update(jobs).where(jobs.c.id == jid).values(created=created))
        return jid

    return do(store, make)


def step(store, wid, field=0, index=0, run=1.0, config=MANUAL):
    """A step of a workspace run: the analysis of one image."""
    rid = analysis(store, wid, {"field_ids": [f"image-{field}"], **config})
    return job(store, wid, run + 100, kind="analysis", rid=rid,
               payload={"run_step": {"run": str(run), "created": run, "field": field, "step": index}})


def read(ticket):
    return json.loads(base64.urlsafe_b64decode(ticket.split(".")[1] + "=="))


class Containers:
    """Each call of spawn() is a container that works for `seconds`. When it ends or is refused, the next jobs are handed over."""

    def __init__(self, store, settings, seconds=0.0):
        self.store, self.settings, self.seconds = store, settings, seconds
        self.lock, self.threads = threading.Lock(), []
        self.asked, self.ended, self.refused, self.errors = [], [], [], []

    def spawn(self, pool, ticket):
        claims = read(ticket)
        thread = threading.Thread(target=self._run, args=(claims,), daemon=True)
        with self.lock:
            self.asked.append((pool, claims))
            self.threads.append(thread)
        thread.start()
        return uid()

    def _run(self, claims):
        try:
            mine = claims["job"], claims["attempt"], claims["stage"]
            with self.store.transaction() as conn:
                row = job_queue.start(conn, *mine, "a version", self.store.now(conn))
            if row is None:
                self.refused.append(claims)
                dispatch(self.store, self.settings, self)
                return
            time.sleep(self.seconds)
            revision = self.store.one(revisions, id=row["revision_id"])
            outcome = {"version": 1, "measured": revision["config"]["field_ids"], "masks": {}, "failures": {}} if row["kind"] == "analysis" else None
            with self.store.transaction() as conn:
                ended = job_queue.finish(self.store, conn, *mine, result_dir=f"runs/{claims['attempt']}/output", error=None,
                                         outcome=outcome, seconds=self.seconds, now=self.store.now(conn))
            self.ended.append((claims["job"], claims["stage"], ended))
            dispatch(self.store, self.settings, self, [row["workspace_id"]])
        except Exception as error:
            self.errors.append(error)

    def wait(self, seconds=300):
        """Until no container works any more. Whoever ends asks for the next one first."""
        deadline = time.monotonic() + seconds
        for thread in self.threads:  # The list grows meanwhile.
            thread.join(max(0, deadline - time.monotonic()))
            assert not thread.is_alive(), "a container hangs"
        assert not self.errors, self.errors
