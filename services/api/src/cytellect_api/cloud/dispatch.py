"""Hands the waiting jobs to containers: the one place of the Web service that starts any (docs/drafts/cloud-migration/contracts.md,
section 6.2).

A job is given away in one transaction, its container is asked for outside of any, and what became of that is written in a second
one. Whoever stops in between leaves a job that nobody starts: the queue takes it back when its time is over (job_queue.expire). A
container that is asked for twice, or that comes too late, is refused when it shows its ticket (job_queue.start). So nothing here is
needed for a job to run once, only for it to run soon.

dispatch() is called before an answer that says that a job was queued (cloud/app.py), when a container ends or is refused, which leaves
its place to the next job, and by the maintenance.
"""

import threading
import time
from collections.abc import Callable, Collection, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from typing import Protocol

from sqlalchemy import bindparam, select, update
from sqlalchemy.exc import OperationalError

from ..config import Settings
from ..db import Store, jobs, workspace_analysis_runs
from ..workspace_runs import advance_workspace_runs
from . import job_queue, tickets
from .logs import described, log

AT_ONCE = 8
SPAWN_SECONDS = 10.0  # for the provider to answer
CLAIM_SECONDS = 900.0  # for which a container that fetches its jobs may ask for them
AGAIN_SECONDS = 1.0  # until it is asked for the second and last time


class Spawner(Protocol):
    """What starts the containers of a pool, `cpu` or `gpu`."""

    def spawn(self, pool: str, ticket: str) -> str:
        """One container for the job of this ticket. The provider's number of the call."""

    def wake(self, pool: str, ticket: str) -> None:
        """One container that fetches its jobs itself. Several may get the same ticket."""


def asked[T](call: Callable[[], T]) -> T | None:
    """What the provider answers. None where it fails or says nothing, twice."""
    for wait in (AGAIN_SECONDS, None):
        answer: Future[T] = Future()

        def ask(answer=answer):
            try:
                answer.set_result(call())
            except Exception as error:
                answer.set_exception(error)

        # A thread that hangs holds nobody up, not even the end of the process.
        threading.Thread(target=ask, daemon=True).start()
        try:
            return answer.result(SPAWN_SECONDS)
        except Exception as error:
            log("spawn_failed", "WARNING", **described(error))
            if wait is not None:
                time.sleep(wait)
    return None


def advance_all(store: Store, settings: Settings, failures: list[Exception] | None, among: Collection[str] | None = None) -> None:
    """Lets the runs of all workspaces go on, or of those `among` them, one workspace after the other. One whose runs cannot
    is noted in `failures`, where that is given, and holds no other one up. A database that does not answer is no fault of a run."""
    runs = workspace_analysis_runs.c
    with store.read() as conn:
        under_way: Sequence[str] = conn.execute(select(runs.workspace_id).where(runs.state.in_(["queued", "running"])).distinct().order_by(
            runs.workspace_id)).scalars().all()
    for wid in under_way if among is None else [wid for wid in under_way if wid in among]:
        try:
            while advance_workspace_runs(store, settings, [wid]):
                pass
        except OperationalError:
            raise
        except Exception as error:
            if failures is None:
                raise
            log("advance_failed", "ERROR", workspace_id=wid, **described(error))
            failures.append(error)


def dispatch(store: Store, settings: Settings, spawner: Spawner | None, workspace_ids: Collection[str] | None = (), probe: bool = False,
             failures: list[Exception] | None = None, staying: str | None = None) -> int:
    """Lets the runs of these workspaces go on (None: all), then hands over as many waiting jobs as containers are free. How many.
    `failures` is for None: what kept the runs of single workspaces from going on (advance_all).
    `probe` tries one of the jobs, in each pool, that wait because containers or the storage could not be reached. Where nothing
    starts containers, or it is switched off, everything waits as it is. `staying`: a container of this pool is about to fetch one
    of these jobs itself."""
    if spawner is None or settings.dispatch_mode == "off":
        return 0
    stopped: list[str] = []
    if not settings.gpu_containers:  # Before the runs go on, which then show what was given up.
        with store.transaction() as conn:
            job_queue.expire(conn, store.now(conn))
            stopped = job_queue.give_up_on_the_gpu(conn)
    if workspace_ids is None:
        advance_all(store, settings, failures)
    elif workspace_ids:
        # Again while something moves: a run whose results are there already queues no job that would call for its next steps.
        while advance_workspace_runs(store, settings, workspace_ids):
            pass
    if stopped and workspace_ids is not None:
        advance_all(store, settings, [], stopped)  # A fault of another workspace is in the log, and holds nobody up here.
    containers = {"cpu": settings.cpu_containers, "gpu": settings.gpu_containers}
    if settings.dispatch_mode == "pull":
        with store.transaction() as conn:
            now = store.now(conn)
            wanted = job_queue.wanted(conn, now, containers=containers, probe=probe, budget=settings.budget_usd)
        if staying is not None and wanted.get(staying):
            wanted[staying] -= 1
        made = {pool: tickets.make(settings.ticket_key, {"use": "claim", "env": settings.environment, "pool": pool, "probe": probe,
                                                         "exp": int(now + CLAIM_SECONDS)}) for pool in wanted}
        # Each by itself: when one fails, only that one is asked for again.
        with ThreadPoolExecutor(AT_ONCE) as threads:
            list(threads.map(lambda pool: asked(partial(spawner.wake, pool, made[pool])), [pool for pool in wanted for _ in range(wanted[pool])]))
        return sum(wanted.values())

    with store.transaction() as conn:
        handed = job_queue.claim(conn, store.now(conn), containers=containers, probe=probe, budget=settings.budget_usd)
    if not handed:
        return 0

    def spawn(one: job_queue.Handed) -> str | None:
        ticket = tickets.make(settings.ticket_key, {"use": "start", "env": settings.environment, "job": one.job, "attempt": one.attempt,
                                                    "stage": one.stage, "exp": int(one.expires)})
        return asked(partial(spawner.spawn, one.pool, ticket))

    with ThreadPoolExecutor(AT_ONCE) as threads:
        calls = list(threads.map(spawn, handed))
    with store.transaction() as conn:
        if begun := [{"of": one.job, "attempt": one.attempt, "call": call} for one, call in zip(handed, calls) if call is not None]:
            conn.execute(update(jobs).where(jobs.c.id == bindparam("of"), jobs.c.lease == bindparam("attempt")).values(call_id=bindparam("call")), begun)
        failed = [one for one, call in zip(handed, calls) if call is None]
        job_queue.give_back(conn, failed)
    return len(handed) - len(failed)
