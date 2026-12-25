"""The queue of the Web service: which job a container gets, and what becomes of it (docs/drafts/cloud-migration/contracts.md, section 6).

Every function is called in a write transaction that is open (Store.transaction()), with the time of the database (Store.now()).
The service has one such transaction at a time, so what a function reads is still so when it writes, and no two callers hand over
the same job. Nothing here leaves the database: dispatch.py starts the containers.

A job that is handed over is `running` and has the number of a new attempt as its `lease`. Its container has to say that it has
started, and then every now and then that it goes on. When it does not, the job waits again, and whatever the attempt still says
later changes nothing: its number is no longer that of the job.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, and_, exists, or_, select, update

from ..db import (
    ORIGINALS_COMPRESS,
    Store,
    attempts,
    jobs,
    retention_policy,
    revisions,
    row_order,
    run_step,
    service_flags,
    uid,
    workspaces,
)

ACCEPT_SECONDS = 280.0  # for a container to start after its job was handed over
REPORT_SECONDS = 240.0  # for one that has started to report again
SPARE_SECONDS = 60.0  # after the longest time that a stage may take, when nothing more is waited for
TRIES = 2  # of a stage that starts and does not end
UNSTARTED = 5  # hand-overs without a start, after which the job waits for a sign that containers start at all
# Why a job waits for more than its turn: no container started, or none reached the storage. Only a probe hands one over.
WORKERS, STORAGE = "workers", "storage"
# A container has a job from the moment it is handed over until its `lease_until` is 0 again, also when somebody cancels it meanwhile.
HAS_CONTAINER = and_(jobs.c.state.in_(["running", "cancelled"]), jobs.c.lease_until > 0)


@dataclass(frozen=True)
class Handed:
    job: str
    attempt: str
    stage: str
    pool: str
    run_seconds: int
    expires: float  # when the job is taken back if its container has not started


def run_seconds(kind: str, stage: str, config: Mapping[Any, Any]) -> int:
    """How long one run of a stage may take. `config` is that of the revision."""
    return 180 if stage == "gpu" or kind == "analysis" and len(config.get("field_ids") or ()) == 1 else 540


def claim(conn: Connection, now: float, *, containers: Mapping[str, int], limit: int | None = None, probe: bool = False) -> list[Handed]:
    """Hands over the jobs whose turn it is, one for each free container of their pool, and `limit` at most. `containers` says how
    many of each pool run at once."""
    handed = []
    for job in _next(conn, now, containers, limit, probe):
        one = Handed(job["id"], uid(), job["stage"], job["pool"], run_seconds(job["kind"], job["stage"], job), now + ACCEPT_SECONDS)
        conn.execute(update(jobs).where(jobs.c.id == one.job).values(
            state="running", lease=one.attempt, lease_until=one.expires, attempts=job["attempts"] + 1,
            dispatches=(job["dispatches"] or 0) + 1, waiting=None))
        if job["kind"] == "analysis":
            conn.execute(update(revisions).where(revisions.c.id == job["revision_id"]).values(state="running"))
        handed.append(one)
    return handed


def wanted(conn: Connection, now: float, *, containers: Mapping[str, int], probe: bool = False) -> dict[str, int]:
    """How many containers of each pool would get a job now, where they fetch their jobs (`pull`)."""
    return dict(Counter(job["pool"] for job in _next(conn, now, containers, None, probe)))


def _next(conn: Connection, now: float, containers: Mapping[str, int], limit: int | None, probe: bool) -> list[dict[str, Any]]:
    """The jobs whose turn it is, in this order, as long as a container of their pool is free."""
    expire(conn, now)
    queued = _queued(conn, now)
    if conn.execute(select(service_flags.c.value).where(service_flags.c.key == "accept_analysis")).scalar() is False:
        # What puts saved results together for a comparison is a part of the statistics.
        queued = [job for job in queued if job["kind"] != "analysis" or job["cohort"]]
    used = conn.execute(select(jobs.c.pool, jobs.c.lab_id).where(HAS_CONTAINER).order_by(jobs.c.id)).all()
    free = Counter(containers)
    free.subtract(row.pool for row in used)
    busy = Counter(row.lab_id for row in used)

    def order(job):
        """What someone asked for by itself comes first, as it was made. Then the runs: the laboratory that uses the fewest containers
        is next, and its steps follow each other as on a PC (Store.claim). The originals are made smaller when nothing else can go."""
        step = run_step(job["payload"])
        if step is not None:
            return 1, busy[job["lab_id"]], step["created"], step["field"], step["step"], job["id"]
        return 2 if job["kind"] == ORIGINALS_COMPRESS else 0, 0, job["created"], 0, 0, job["id"]

    marked = sorted((job for job in queued if job["waiting"] in (WORKERS, STORAGE)), key=order)
    queued = [job for job in queued if job["waiting"] not in (WORKERS, STORAGE)]
    if probe:
        queued += [next(job for job in marked if job["pool"] == pool) for pool in {job["pool"] for job in marked}]
    chosen: list[dict[str, Any]] = []
    while limit is None or len(chosen) < limit:
        able = [job for job in queued if free[job["pool"]] > 0]
        if not able:
            break
        job = min(able, key=order)
        queued.remove(job)
        chosen.append(job)
        free[job["pool"]] -= 1
        busy[job["lab_id"]] += 1
    return chosen


def _queued(conn: Connection, now: float) -> list[dict[str, Any]]:
    """The waiting jobs of the workspaces that are there. One that is new gets its laboratory, stage and pool."""
    config = revisions.c.config
    # Where workspaces stay until someone deletes them, the last day in their rows says nothing (Store.workspace_expired_filter).
    kept = exists().where(retention_policy.c.mode == "manual")
    found = conn.execute(
        select(jobs.c.id, jobs.c.kind, jobs.c.revision_id, jobs.c.payload, jobs.c.created, jobs.c.attempts, jobs.c.dispatches,
               jobs.c.stage, jobs.c.pool, jobs.c.waiting, workspaces.c.lab_id,
               config["field_ids"].label("field_ids"), config["reuse_revision"].as_string().label("reuse"),
               config[("recipe", "detector", "engine")].as_string().label("engine"),
               config[("recipe", "nucleolar_revision_id")].as_string().label("nucleoli"),
               config["cohort_sources"].as_string().is_not(None).label("cohort"))
        .join(workspaces, workspaces.c.id == jobs.c.workspace_id).outerjoin(revisions, revisions.c.id == jobs.c.revision_id)
        .where(jobs.c.state == "queued", workspaces.c.deleted.is_(False), or_(workspaces.c.expires > now, kept))
        .order_by(*row_order(jobs))
    ).mappings().all()
    queued = [dict(job) for job in found]
    for job in queued:
        if job["stage"] is None:
            job["stage"], job["pool"] = ("gpu", "gpu") if _detects_on_gpu(conn, job) else ("main", "cpu")
            conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(lab_id=job["lab_id"], stage=job["stage"], pool=job["pool"]))
    return queued


def _detects_on_gpu(conn: Connection, job: Mapping[str, Any]) -> bool:
    """Whether an analysis has to detect with Cellpose. A correction, another measurement and a comparison keep the outlines that are
    there, and nucleoplasm is what the nucleoli leave of the nuclei."""
    if job["kind"] != "analysis" or not (job["engine"] or "").startswith("cellpose-sam") or job["nucleoli"] or job["cohort"]:
        return False
    outcome = conn.execute(select(revisions.c.outcome).where(revisions.c.id == job["reuse"])).scalar() if job["reuse"] else None
    return not set(job["field_ids"] or ()) <= set((outcome or {}).get("masks") or ())


def give_back(conn: Connection, handed: Sequence[Handed]) -> None:
    """No container was started for these. One that has started all the same keeps its job."""
    for one in handed:
        job = conn.execute(select(jobs).where(jobs.c.id == one.job, jobs.c.lease == one.attempt, jobs.c.started.is_(None))).mappings().first()
        if job is None:
            continue
        if job["state"] == "running":
            _wait(conn, job, attempts=job["attempts"] - 1, dispatches=job["dispatches"] - 1, waiting=WORKERS)
        else:
            _release(conn, one.job, one.attempt)


def start(conn: Connection, job_id: str, attempt: str, stage: str, version: str | None, now: float) -> Mapping[Any, Any] | None:
    """The job, for the first container that shows its ticket in time. None for every other: it ends without calculating."""
    mine = and_(jobs.c.id == job_id, jobs.c.lease == attempt, jobs.c.started.is_(None))
    begun = conn.execute(update(jobs).where(mine, jobs.c.stage == stage, jobs.c.state == "running", jobs.c.lease_until > now).values(
        started=now, lease_until=now + REPORT_SECONDS, version=version, dispatches=0))
    if begun.rowcount != 1:
        # Cancelled before it started: this container has nothing to stop, so its place is free at once.
        conn.execute(update(jobs).where(mine, jobs.c.state == "cancelled").values(lease_until=0))
        return None
    job = conn.execute(select(jobs).where(jobs.c.id == job_id)).mappings().one()
    # The screens show a step as running once its attempt has a row (workspace_runs.run_view).
    conn.execute(attempts.insert().values(id=attempt, workspace_id=job["workspace_id"], job_id=job_id, created=now))
    _unmark(conn, job["pool"], WORKERS)
    return job


def heartbeat(conn: Connection, job_id: str, attempt: str, now: float) -> bool:
    """Whether the attempt goes on. It does not once the job is cancelled, or was taken back."""
    job = conn.execute(select(jobs.c.kind, jobs.c.stage, jobs.c.started, revisions.c.config["field_ids"].label("field_ids"))
                       .outerjoin(revisions, revisions.c.id == jobs.c.revision_id)
                       .where(jobs.c.id == job_id, jobs.c.lease == attempt, jobs.c.state == "running", jobs.c.started.is_not(None),
                              jobs.c.lease_until > now)).mappings().first()
    if job is None:
        return False
    end = job["started"] + run_seconds(job["kind"], job["stage"], job) + SPARE_SECONDS
    conn.execute(update(jobs).where(jobs.c.id == job_id).values(lease_until=min(now + REPORT_SECONDS, end)))
    return True


def finish(store: Store, conn: Connection, job_id: str, attempt: str, stage: str, *, result_dir: str | None, error: str | None,
           outcome: dict | None, seconds: float | None, now: float) -> bool:
    """The end of an attempt, taken once and only while its lease is live: whether it was. After the GPU the job waits for a CPU. An
    attempt that was cut short, or that did not reach the storage, is no failure of the analysis: the job waits again. `seconds`, for
    which the container worked, is for the ledger (K6-2)."""
    job = conn.execute(select(jobs).where(jobs.c.id == job_id, jobs.c.lease == attempt, jobs.c.stage == stage)).mappings().first()
    if job is None:
        return False
    live = job["state"] == "running" and job["lease_until"] > now
    if live and error == "worker_interrupted":
        _interrupted(conn, job)
    elif live and error == "storage_unavailable":
        _wait(conn, job, attempts=job["attempts"] - 1, waiting=STORAGE)
    elif live and not error and stage == "gpu":
        _wait(conn, job, attempts=0, stage="main", pool="cpu", payload={**job["payload"], "gpu_result_dir": result_dir})
    else:
        live = store.finish_in(conn, job, result_dir, error, outcome, now)
        _release(conn, job_id, attempt)
    if live and not error:
        _unmark(conn, job["pool"], STORAGE)
    return live


def expire(conn: Connection, now: float) -> int:
    """Takes back the jobs whose containers have not been heard of in time. How many of them wait again."""
    again = 0
    for job in conn.execute(select(jobs).where(HAS_CONTAINER, jobs.c.lease_until < now).order_by(*row_order(jobs))).mappings().all():
        if job["state"] == "cancelled":
            _release(conn, job["id"], job["lease"])
        elif job["started"] is None:
            # Nothing was calculated, so this attempt does not count.
            _wait(conn, job, attempts=job["attempts"] - 1, waiting=WORKERS if job["dispatches"] >= UNSTARTED else None)
            again += 1
        else:
            again += _interrupted(conn, job)
    return again


def _interrupted(conn: Connection, job: Mapping[Any, Any]) -> bool:
    """An attempt that began and did not end: there is one more, and then the job has failed. Whether it waits again."""
    if job["attempts"] < TRIES:
        _wait(conn, job)
        return True
    conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(state="failed", error="worker_interrupted", lease=None, lease_until=0))
    if job["kind"] == "analysis":
        conn.execute(update(revisions).where(revisions.c.id == job["revision_id"]).values(state="failed"))
    return False


def _wait(conn: Connection, job: Mapping[Any, Any], **values: Any) -> None:
    """Back to the queue, without an attempt."""
    conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(
        state="queued", lease=None, lease_until=0, started=None, call_id=None, **values))


def _release(conn: Connection, job_id: str, attempt: str) -> None:
    """The container has gone, and the job has ended or is cancelled. One that still counts as running is for expire()."""
    conn.execute(update(jobs).where(jobs.c.id == job_id, jobs.c.lease == attempt, jobs.c.state != "running").values(lease_until=0))


def _unmark(conn: Connection, pool: str, waiting: str) -> None:
    """What kept these jobs back is over: they have their turn again."""
    conn.execute(update(jobs).where(jobs.c.state == "queued", jobs.c.pool == pool, jobs.c.waiting == waiting).values(waiting=None, dispatches=0))
