"""Hands the waiting jobs to containers: the one place of the Web service that starts any (docs/drafts/cloud-migration/contracts.md,
section 6.2).

A job is given away in one transaction, its container is asked for outside of any, and what became of that is written in a second
one. Whoever stops in between leaves a job that nobody starts: the queue takes it back when its time is over (job_queue.expire). A
container that is asked for twice, or that comes too late, is refused when it shows its ticket (job_queue.start). So nothing here is
needed for a job to run once, only for it to run soon.

dispatch() is called before an answer that says that a job was queued (cloud/app.py), when a container ends or is refused, which leaves
its place to the next job, and by the maintenance.
"""

import logging
import threading
import time
from collections.abc import Callable, Collection
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from typing import Protocol

from sqlalchemy import update

from ..config import Settings
from ..db import Store, jobs
from ..workspace_runs import advance_workspace_runs
from . import job_queue, tickets

AT_ONCE = 8
SPAWN_SECONDS = 10.0  # for the provider to answer
AGAIN_SECONDS = 1.0  # until it is asked for the second and last time
log = logging.getLogger(__name__)


class Spawner(Protocol):
    """What starts the containers of a pool, `cpu` or `gpu`."""

    def spawn(self, pool: str, ticket: str) -> str:
        """One container for the job of this ticket. The provider's number of the call."""

    def wake(self, pool: str, count: int) -> None:
        """Containers that fetch their jobs themselves."""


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
            log.warning("spawn_failed %s", type(error).__name__)  # Its text could hold the ticket.
            if wait is not None:
                time.sleep(wait)
    return None


def dispatch(store: Store, settings: Settings, spawner: Spawner | None, workspace_ids: Collection[str] | None = (), probe: bool = False) -> int:
    """Lets the runs of these workspaces go on (None: all), then hands over as many waiting jobs as containers are free. How many.
    `probe` tries one of the jobs, in each pool, that wait because containers or the storage could not be reached. Where nothing
    starts containers, or it is switched off, everything waits as it is."""
    if spawner is None or settings.dispatch_mode == "off":
        return 0
    if workspace_ids is None or workspace_ids:
        # Again while something moves: a run whose results are there already queues no job that would call for its next steps.
        while advance_workspace_runs(store, settings, workspace_ids):
            pass
    containers = {"cpu": settings.cpu_containers, "gpu": settings.gpu_containers}
    if settings.dispatch_mode == "pull":
        with store.transaction() as conn:
            wanted = job_queue.wanted(conn, store.now(conn), containers=containers, probe=probe, budget=settings.budget_usd)
        for pool, count in wanted.items():
            asked(partial(spawner.wake, pool, count))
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
        for one, call in zip(handed, calls):
            if call is not None:
                conn.execute(update(jobs).where(jobs.c.id == one.job, jobs.c.lease == one.attempt).values(call_id=call))
        failed = [one for one, call in zip(handed, calls) if call is None]
        job_queue.give_back(conn, failed)
    return len(handed) - len(failed)
