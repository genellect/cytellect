"""The queue of the Web service: which job a container gets, and what becomes of it (docs/drafts/cloud-migration/contracts.md, section 6).

Every function is called in a write transaction that is open (Store.transaction()), with the time of the database (Store.now()).
The service has one such transaction at a time, so what a function reads is still so when it writes, and no two callers hand over
the same job. Nothing here leaves the database: dispatch.py starts the containers.

A job that is handed over is `running` and has the number of a new attempt as its `lease`. Its container has to say that it has
started, and then every now and then that it goes on. When it does not, the job waits again, and whatever the attempt still says
later changes nothing: its number is no longer that of the job.

What the queue has to know of a job is found out once, when somebody makes it (facts()), and stands in columns of its row. Everybody
waits while jobs are handed over, so nothing is read then that a researcher has written: neither the configuration of an analysis,
which can be large, nor the payload of a job.
"""

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, and_, exists, or_, select, update

from ..db import (
    Store,
    attempts,
    imports,
    in_pieces,
    jobs,
    retention_policy,
    revisions,
    row_order,
    run_step,
    service_flags,
    uid,
    workspaces,
)
from . import ledger

ACCEPT_SECONDS = 280.0  # for a container to start after its job was handed over
REPORT_SECONDS = 240.0  # for one that has started to report again
SPARE_SECONDS = 60.0  # after the longest time that a stage may take, when nothing more is waited for
TRIES = 2  # of a stage that starts and does not end
IMPORT_TRIES = 10  # as on a PC (Store._recover_leases): an import goes on from the images that it has
PAUSES = 20  # of an import whose time was over, one after the other: each one has come further, so this is reached only when something is wrong
RETURNS = 20  # of an import that did not reach the storage, one after the other: some hours, in which the maintenance has tried it each time
# How long one run of an import may take. Its files are fetched and read, and the planes sent: that goes with their size. A slow line and
# a slow reader still manage so many bytes in a second (to be measured, docs/drafts/cloud-migration/units-web.md, W13-3).
IMPORT_BYTES_PER_SECOND = 10_000_000
IMPORT_SECONDS_PER_FILE = 2
LONGEST_IMPORT = 4 * 3600
# And for any of them, however small: a file gets as long without a word as on a PC (cytellect_worker.imports, Limits), 1,200 seconds the
# second time, beside what the container needs for its start and its last words.
IMPORT_SECONDS = 1500
# How long the search for the nuclei may take in large images: it goes with their pixels. One core needed 8 seconds for a million of them where
# the nuclei are large, and 30 where they are small and are searched on an enlarged copy, which nobody knows before (docs/varied-images.md).
SEARCH_SECONDS, SEARCH_SECONDS_PER_MILLION = 60, 45
LONGEST_SEARCH = 2 * 3600
LARGE_SHARE = 3  # Such searches have one of so many containers at most: they leave room for everything that is done in minutes.
UNSTARTED = 5  # hand-overs without a start, after which the job waits for a sign that containers start at all
# Why a job waits for more than its turn: no container started, or none reached the storage. Only a probe hands one over.
WORKERS, STORAGE = "workers", "storage"
# Or it could cost more than is left of the month's budget. Each claim finds out again which jobs these are.
BUDGET = "budget"
# Or as many containers as may search large images do so (LARGE_SHARE).
LARGE = "large"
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


def facts(conn: Connection, workspace_id: str, kind: str, payload: Mapping[str, Any], config: Mapping[str, Any] | None,
          revision_id: str) -> dict[str, Any]:
    """What the queue has to know of a new job, for the columns of its row (db.add_job). An analysis has the `config` of its revision, and
    an import its own number in the place of one."""
    step = run_step(payload) or {}
    stage, images, seconds = "main", None, import_seconds(conn, revision_id) if kind == "import" else None
    if kind == "analysis":
        assert config is not None
        if not config.get("cohort_sources"):  # What puts saved results together for a comparison is a part of the statistics.
            images = len(config["field_ids"])
            stage = "gpu" if _detects_on_gpu(conn, config) else "main"
            seconds = _search_seconds(conn, config, run_seconds(stage, images))
    return {"lab_id": conn.execute(select(workspaces.c.lab_id).where(workspaces.c.id == workspace_id)).scalar(),
            "stage": stage, "pool": "gpu" if stage == "gpu" else "cpu", "images": images,
            "run_seconds": seconds,
            "run_created": step.get("created"), "run_field": step.get("field"), "run_step": step.get("step")}


def _detects_on_gpu(conn: Connection, config: Mapping[str, Any]) -> bool:
    """Whether an analysis has to detect with Cellpose. A correction and another measurement keep the outlines that are there, and
    nucleoplasm is what the nucleoli leave of the nuclei."""
    recipe = config.get("recipe") or {}
    return (str((recipe.get("detector") or {}).get("engine")).startswith("cellpose-sam") and not recipe.get("nucleolar_revision_id")
            and _searches(conn, config))


def _searches(conn: Connection, config: Mapping[str, Any]) -> bool:
    """Whether outlines have to be found: those of a former analysis are kept where it has them for every image."""
    outcome = conn.execute(select(revisions.c.outcome).where(revisions.c.id == config.get("reuse_revision"))).scalar() or {}
    return not set(config["field_ids"]) <= set(outcome.get("masks") or ())


def _search_seconds(conn: Connection, config: Mapping[str, Any], usual: int) -> int | None:
    """How long one run may take that searches the nuclei of large images. None for every other: `usual` is enough."""
    if ((config.get("recipe") or {}).get("detector") or {}).get("engine") != "fiji-stardist-2d" or not _searches(conn, config):
        return None
    shapes = [(image.get("image_info") or {}).get("shape") or (0, 0) for image in (config.get("field_snapshot") or {}).values()]
    seconds = SEARCH_SECONDS + round(SEARCH_SECONDS_PER_MILLION * sum(height * width for height, width in shapes) / 1e6)
    return min(LONGEST_SEARCH, seconds) if seconds > usual else None


def is_large(job: Any) -> bool:
    """Whether a job searches the nuclei of images so large that it can keep its container for longer than any other analysis."""
    return job["kind"] == "analysis" and (job["run_seconds"] or 0) > run_seconds("main", None)


def run_seconds(stage: str, images: int | None) -> int:
    """How long one run of a stage may take, if its job does not say so itself."""
    return 180 if stage == "gpu" or images == 1 else 540


def import_seconds(conn: Connection, import_id: str) -> int:
    """How long one run of an import may take, by the files that it has now. What takes longer goes on in another run."""
    row = conn.execute(select(imports.c.files, imports.c.choices).where(imports.c.id == import_id)).one()
    out = set(row.choices.get("out", ()))
    sizes = [file["bytes"] for number, file in enumerate(row.files) if number not in out]
    return min(LONGEST_IMPORT, IMPORT_SECONDS + sum(sizes) // IMPORT_BYTES_PER_SECOND + IMPORT_SECONDS_PER_FILE * len(sizes))


def seconds_of(job: Mapping[Any, Any]) -> int:
    """How long one run of this job may take."""
    return job["run_seconds"] or run_seconds(job["stage"], job["images"])


def longest_seconds(job: Mapping[Any, Any]) -> float:
    """How long a container can work for one hand-over, and is paid for: until it has started, for the run, and until nothing more is
    waited for."""
    return ACCEPT_SECONDS + seconds_of(job) + SPARE_SECONDS


def claim(conn: Connection, now: float, *, containers: Mapping[str, int], limit: int | None = None, probe: bool = False,
          budget: float | None = None) -> list[Handed]:
    """Hands over the jobs whose turn it is, one for each free container of their pool, and `limit` at most. `containers` says how
    many of each pool run at once, `budget` how many US dollars this month may cost (None: as many as it takes)."""
    handed = []
    for job in _next(conn, now, containers, limit, probe, budget):
        one = Handed(job["id"], uid(), job["stage"], job["pool"], seconds_of(job), now + ACCEPT_SECONDS)
        ledger.reserve(conn, job, one.attempt, now, longest_seconds(job))
        conn.execute(update(jobs).where(jobs.c.id == one.job).values(
            state="running", lease=one.attempt, lease_until=one.expires, attempts=job["attempts"] + 1,
            dispatches=(job["dispatches"] or 0) + 1, handed=now, waiting=None))
        if job["kind"] == "analysis":
            conn.execute(update(revisions).where(revisions.c.id == job["revision_id"]).values(state="running"))
        handed.append(one)
    return handed


def wanted(conn: Connection, now: float, *, containers: Mapping[str, int], probe: bool = False, budget: float | None = None) -> dict[str, int]:
    """How many containers of each pool would get a job now, where they fetch their jobs (`pull`)."""
    return dict(Counter(job["pool"] for job in _next(conn, now, containers, None, probe, budget)))


def _next(conn: Connection, now: float, containers: Mapping[str, int], limit: int | None, probe: bool, budget: float | None) -> list[Mapping[Any, Any]]:
    """The jobs whose turn it is, in this order, as long as a container of their pool is free and the budget can pay for them."""
    expire(conn, now)
    left = math.inf if budget is None else budget - ledger.spent_usd(conn, now)
    if containers.get("gpu") == 0:
        give_up_on_the_gpu(conn)
    queued = waiting = _queued(conn, now)
    if conn.execute(select(service_flags.c.value).where(service_flags.c.key == "accept_analysis")).scalar() is False:
        queued = [job for job in queued if job["images"] is None]
    used = conn.execute(select(jobs.c.pool, jobs.c.lab_id, jobs.c.kind, jobs.c.workspace_id, jobs.c.run_seconds).where(HAS_CONTAINER).order_by(jobs.c.id)).all()
    # One import at a time in a workspace: the colours of a new image are named by those of the images before it (Store.claim_import).
    reading = {row.workspace_id for row in used if row.kind == "import"}
    queued = [job for job in queued if job["kind"] != "import" or job["workspace_id"] not in reading]
    free = Counter(containers)
    free.subtract(row.pool for row in used)
    busy = Counter(row.lab_id for row in used)
    large = max(1, containers.get("cpu", 0) // LARGE_SHARE) - sum(is_large(row._mapping) for row in used)

    def order(job):
        """What someone asked for by itself comes first, as it was made. Then the runs: the laboratory that uses the fewest containers
        is next, and its steps follow each other as on a PC (Store.claim)."""
        if job["run_created"] is not None:
            return 1, busy[job["lab_id"]], job["run_created"], job["run_field"], job["run_step"], job["id"]
        return 0, 0, job["created"], 0, 0, job["id"]

    def most(job):
        return ledger.worst_usd(job["pool"], longest_seconds(job))

    marked = [job for job in queued if job["waiting"] in (WORKERS, STORAGE)]
    queued = [job for job in queued if job["waiting"] not in (WORKERS, STORAGE)]
    if probe:
        # Another one each time: the one whose last try was longest ago. What stops a job may be its own, and says nothing of the others.
        marked.sort(key=lambda job: (job["handed"] or 0, order(job)))
        # One that the budget cannot pay for would be the oldest each time.
        payable = [job for job in marked if most(job) <= left]
        queued += [next(job for job in payable if job["pool"] == pool) for pool in {job["pool"] for job in payable}]
    chosen: list[Mapping[Any, Any]] = []
    while limit is None or len(chosen) < limit:
        able = [job for job in queued if free[job["pool"]] > 0 and most(job) <= left and (large > 0 or not is_large(job))]
        if not able:
            break
        job = min(able, key=order)
        queued.remove(job)
        if job["kind"] == "import":
            queued = [one for one in queued if one["kind"] != "import" or one["workspace_id"] != job["workspace_id"]]
        left -= most(job)
        chosen.append(job)
        free[job["pool"]] -= 1
        large -= is_large(job)
        busy[job["lab_id"]] += 1
    # The jobs that the budget or other large images keep back now, and no others, say so. (What else keeps one back stays: only a probe may
    # try that one.)
    held = {job["id"]: BUDGET if free[job["pool"]] > 0 and most(job) > left else LARGE if is_large(job) and large <= 0 else None for job in queued}
    for reason in (None, BUDGET, LARGE):
        _mark(conn, [job["id"] for job in waiting if job["waiting"] in (None, BUDGET, LARGE) and job["waiting"] != reason
                     and job["pool"] in containers and held.get(job["id"]) == reason], reason)
    return chosen


def _mark(conn: Connection, ids: Sequence[str], waiting: str | None) -> None:
    for some in in_pieces(ids):
        conn.execute(update(jobs).where(jobs.c.id.in_(some)).values(waiting=waiting))


def _queued(conn: Connection, now: float) -> list[Mapping[Any, Any]]:
    """The waiting jobs of the workspaces that are there: no more of each than the queue has to know."""
    # Where workspaces stay until someone deletes them, the last day in their rows says nothing (Store.workspace_expired_filter).
    kept = exists().where(retention_policy.c.mode == "manual")
    return list(conn.execute(
        select(jobs.c.id, jobs.c.workspace_id, jobs.c.kind, jobs.c.revision_id, jobs.c.created, jobs.c.attempts, jobs.c.lab_id, jobs.c.pool, jobs.c.stage,
               jobs.c.images, jobs.c.run_seconds, jobs.c.run_created, jobs.c.run_field, jobs.c.run_step, jobs.c.dispatches, jobs.c.handed, jobs.c.waiting)
        .join(workspaces, workspaces.c.id == jobs.c.workspace_id)
        .where(jobs.c.state == "queued", workspaces.c.deleted.is_(False), or_(workspaces.c.expires > now, kept))
        .order_by(*row_order(jobs))
    ).mappings().all())


def give_back(conn: Connection, handed: Sequence[Handed]) -> None:
    """No container was started for these. One that has started all the same keeps its job."""
    for one in handed:
        job = conn.execute(select(jobs.c.id, jobs.c.state, jobs.c.attempts, jobs.c.dispatches).where(
            jobs.c.id == one.job, jobs.c.lease == one.attempt, jobs.c.started.is_(None))).mappings().first()
        if job is None:
            continue
        ledger.drop(conn, one.attempt, one.stage)
        if job["state"] == "running":
            _wait(conn, job, attempts=job["attempts"] - 1, dispatches=job["dispatches"] - 1, waiting=WORKERS)
        else:
            _release(conn, one.job, one.attempt)


def start(conn: Connection, job_id: str, attempt: str, stage: str, version: str | None, now: float, imports_too: bool = True) -> Mapping[Any, Any] | None:
    """The job, for the first container that shows its ticket in time. None for every other: it ends without calculating. `imports_too`:
    whether containers as this one read imports: if not, those that wait for one go on waiting."""
    mine = and_(jobs.c.id == job_id, jobs.c.lease == attempt, jobs.c.started.is_(None))
    begun = conn.execute(update(jobs).where(mine, jobs.c.stage == stage, jobs.c.state == "running", jobs.c.lease_until > now).values(
        started=now, lease_until=now + REPORT_SECONDS, version=version, dispatches=0))
    if begun.rowcount != 1:
        # Cancelled before it started: this container has nothing to stop, so its place is free at once. It has cost its way here.
        handed = conn.execute(select(jobs.c.handed).where(mine, jobs.c.state == "cancelled")).scalar()
        if handed is not None:
            conn.execute(update(jobs).where(mine, jobs.c.state == "cancelled").values(lease_until=0))
            ledger.settle(conn, attempt, stage, now, now - handed)
        return None
    job = conn.execute(select(jobs).where(jobs.c.id == job_id)).mappings().one()
    # The screens show a step as running once its attempt has a row (workspace_runs.run_view).
    conn.execute(attempts.insert().values(id=attempt, workspace_id=job["workspace_id"], job_id=job_id, created=now))
    _unmark(conn, job["pool"], WORKERS, imports_too)
    return job


def put_off(conn: Connection, job_id: str, attempt: str, now: float) -> bool:
    """An import that got a container which cannot read it: of another version, for some minutes of a release. It waits for the next sign
    of life of the containers, and this was no attempt. Whether it was one."""
    job = conn.execute(select(jobs).where(jobs.c.id == job_id, jobs.c.lease == attempt, jobs.c.kind == "import", jobs.c.state == "running",
                                          jobs.c.lease_until > now)).mappings().first()
    if job is None:
        return False
    ledger.settle(conn, attempt, job["stage"], now, now - job["handed"])
    _wait(conn, job, attempts=job["attempts"] - 1, waiting=WORKERS)
    return True


def heartbeat(conn: Connection, job_id: str, attempt: str, now: float) -> bool:
    """Whether the attempt goes on. It does not once the job is cancelled, or was taken back."""
    job = conn.execute(select(jobs.c.stage, jobs.c.images, jobs.c.run_seconds, jobs.c.started)
                       .where(jobs.c.id == job_id, jobs.c.lease == attempt, jobs.c.state == "running", jobs.c.started.is_not(None),
                              jobs.c.lease_until > now)).mappings().first()
    if job is None:
        return False
    end = job["started"] + seconds_of(job) + SPARE_SECONDS
    conn.execute(update(jobs).where(jobs.c.id == job_id).values(lease_until=min(now + REPORT_SECONDS, end)))
    return True


def finish(store: Store, conn: Connection, job_id: str, attempt: str, stage: str, *, result_dir: str | None, error: str | None,
           outcome: dict | None, seconds: float | None, now: float, carried: Mapping[str, Any] | None = None) -> bool:
    """The end of an attempt, taken once and only while its lease is live: whether it was. After the GPU the job waits for a CPU. An
    attempt that was cut short, or that did not reach the storage, is no failure of the analysis: the job waits again. `seconds`, for
    which the container worked, is for the ledger, which also takes those of an attempt that is late or cancelled. `carried`: what an import that stopped on its way
    leaves for the next container, where its time was over (`import_paused`) or the storage was not reached. Neither goes on for ever."""
    job = conn.execute(select(jobs).where(jobs.c.id == job_id, jobs.c.lease == attempt, jobs.c.stage == stage)).mappings().first()
    if job is None:
        return False
    ledger.settle(conn, attempt, stage, now, seconds)
    live = job["state"] == "running" and job["lease_until"] > now
    if live and error == "worker_interrupted":
        _interrupted(conn, job)
    elif live and job["kind"] == "import" and error in ("import_paused", "storage_unavailable"):
        name, most, waiting = ("pauses", PAUSES, None) if error == "import_paused" else ("returns", RETURNS, STORAGE)
        payload = {**job["payload"], name: job["payload"].get(name, 0) + 1, **({"carried": carried} if carried else {})}
        if payload[name] > most:
            live = store.finish_in(conn, job, None, "job_time_limit" if error == "import_paused" else error, None, now)
            _release(conn, job_id, attempt)
        else:  # It may have more files by now.
            _wait(conn, job, attempts=job["attempts"] - 1, waiting=waiting, run_seconds=import_seconds(conn, job["revision_id"]), payload=payload)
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
    late = select(jobs.c.id, jobs.c.kind, jobs.c.revision_id, jobs.c.state, jobs.c.stage, jobs.c.lease, jobs.c.attempts, jobs.c.dispatches, jobs.c.started,
                  jobs.c.call_id)
    for job in conn.execute(late.where(HAS_CONTAINER, jobs.c.lease_until < now).order_by(*row_order(jobs))).mappings().all():
        if job["started"] is not None:
            ledger.settle(conn, job["lease"], job["stage"], now, None)
        elif job["call_id"] is not None:  # A container was started and did not get as far as its job: nobody knows how far.
            ledger.settle(conn, job["lease"], job["stage"], now, ACCEPT_SECONDS)
        else:
            ledger.drop(conn, job["lease"], job["stage"])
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
    if job["attempts"] < (IMPORT_TRIES if job["kind"] == "import" else TRIES):
        _wait(conn, job)
        return True
    conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(state="failed", error="worker_interrupted", lease=None, lease_until=0))
    if job["kind"] == "analysis":
        conn.execute(update(revisions).where(revisions.c.id == job["revision_id"]).values(state="failed"))
    return False


def give_up_on_the_gpu(conn: Connection) -> list[str]:
    """The jobs that wait for a GPU when the environment has none any more. Another detection can be chosen for their images. Returns
    their workspaces, whose runs have to go on (dispatch.py)."""
    waiting = select(jobs.c.id).where(jobs.c.state == "queued", jobs.c.pool == "gpu")
    places: Sequence[str] = conn.execute(waiting.with_only_columns(jobs.c.workspace_id).distinct().order_by(jobs.c.workspace_id)).scalars().all()
    conn.execute(update(revisions).where(revisions.c.id.in_(waiting.with_only_columns(jobs.c.revision_id))).values(state="failed"))
    conn.execute(update(jobs).where(jobs.c.id.in_(waiting)).values(state="failed", error="gpu_detection_unavailable", waiting=None))
    return list(places)


def _wait(conn: Connection, job: Mapping[Any, Any], **values: Any) -> None:
    """Back to the queue, without an attempt."""
    conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(
        state="queued", lease=None, lease_until=0, started=None, call_id=None, **values))


def _release(conn: Connection, job_id: str, attempt: str) -> None:
    """The container has gone, and the job has ended or is cancelled. One that still counts as running is for expire()."""
    conn.execute(update(jobs).where(jobs.c.id == job_id, jobs.c.lease == attempt, jobs.c.state != "running").values(lease_until=0))


def _unmark(conn: Connection, pool: str, waiting: str, imports_too: bool = True) -> None:
    """What kept these jobs back is over: they have their turn again."""
    conn.execute(update(jobs).where(jobs.c.state == "queued", jobs.c.pool == pool, jobs.c.waiting == waiting, *(() if imports_too else (jobs.c.kind != "import",))).values(waiting=None, dispatches=0))
