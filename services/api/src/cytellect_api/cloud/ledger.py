"""What the containers of the Web service cost, job by job, and the budget of the month (docs/drafts/cloud-migration/contracts.md, section 6.8).

The most that a stage can cost is reserved when its job is handed over, and becomes what it has cost when the container says for how
long it worked. One that began and never came back keeps the most, one that was started and never reached its job counts for the time
that it had to, and where no container was started no row stays. Every function is called in the transaction that hands the job over or
takes its end (job_queue.py), so no two callers spend the same rest of the budget.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, case, delete, func, select, update

from ..db import usage_ledger

# US dollars for one second of a container, from https://modal.com/pricing: a core 0.0000131, a GiB of memory 0.00000222, an L40S
# 0.000553. Prices are changed here alone. A container that is pinned to a region costs 1.15 to 1.75 times as much: K12-3, which places
# the containers, multiplies them if it pins one.
UNIT_PRICES_CHECKED = "2026-12-28"
UNIT_USD_PER_SECOND = {
    "cpu": 1 * 0.0000131 + 4 * 0.00000222,
    "gpu": 0.000553 + 2 * 0.0000131 + 8 * 0.00000222,
}


def month_of(now: float) -> str:
    """The month of a time of the database, in UTC. A row keeps that in which its job was handed over."""
    return datetime.fromtimestamp(now, UTC).strftime("%Y-%m")


def worst_usd(pool: str, seconds: float) -> float:
    return seconds * UNIT_USD_PER_SECOND[pool]


def spent_usd(conn: Connection, now: float) -> float:
    """What this month has cost, with all that is still reserved."""
    row = usage_ledger.c
    return conn.execute(select(func.sum(case((row.state == "settled", row.usd), else_=row.reserved_usd)))
                        .where(row.month == month_of(now))).scalar() or 0.0


def reserve(conn: Connection, job: Mapping[Any, Any], attempt: str, now: float, seconds: float) -> None:
    """`seconds`: the longest that a container can work for this hand-over."""
    conn.execute(usage_ledger.insert().values(
        id=f"{attempt}:{job['stage']}", month=month_of(now), lab_id=job["lab_id"], workspace_id=job["workspace_id"], job_id=job["id"],
        pool=job["pool"], state="reserved", reserved_usd=worst_usd(job["pool"], seconds), created=now))


def settle(conn: Connection, attempt: str, stage: str, now: float, seconds: float | None) -> None:
    """The stage of the attempt has ended after so many seconds; None: nobody knows, and it counts as the most. A second time changes
    nothing."""
    row = usage_ledger.c
    kept = conn.execute(select(row.pool, row.reserved_usd).where(row.id == f"{attempt}:{stage}", row.state == "reserved")).first()
    if kept is None:
        return
    known = seconds if seconds is not None and seconds >= 0 else None
    conn.execute(update(usage_ledger).where(row.id == f"{attempt}:{stage}").values(
        state="settled", settled=now, seconds=known,
        usd=kept.reserved_usd if known is None else min(kept.reserved_usd, known * UNIT_USD_PER_SECOND[kept.pool])))


def extend(conn: Connection, attempt: str, stage: str, seconds: float | None) -> None:
    """The container went on after the end of its job, for so many seconds in all. A smaller number changes nothing."""
    row = usage_ledger.c
    kept = conn.execute(select(row.pool, row.seconds, row.reserved_usd).where(row.id == f"{attempt}:{stage}", row.state == "settled")).first()
    if kept is not None and kept.seconds is not None and seconds is not None and seconds > kept.seconds:
        conn.execute(update(usage_ledger).where(row.id == f"{attempt}:{stage}").values(
            seconds=seconds, usd=min(kept.reserved_usd, seconds * UNIT_USD_PER_SECOND[kept.pool])))


def drop(conn: Connection, attempt: str, stage: str) -> None:
    """No container was started for the attempt."""
    conn.execute(delete(usage_ledger).where(usage_ledger.c.id == f"{attempt}:{stage}", usage_ledger.c.state == "reserved"))


def of_month(conn: Connection, month: str) -> list[dict[str, Any]]:
    """The jobs, seconds and dollars of a month by the kind of container and the laboratory, to be compared with the provider's bill."""
    row = usage_ledger.c
    return [dict(found) for found in conn.execute(
        select(row.pool, row.lab_id, func.count().label("jobs"), func.coalesce(func.sum(row.seconds), 0.0).label("seconds"),
               func.coalesce(func.sum(case((row.state == "settled", row.usd))), 0.0).label("settled_usd"),
               func.coalesce(func.sum(case((row.state == "reserved", row.reserved_usd))), 0.0).label("reserved_usd"))
        .where(row.month == month).group_by(row.pool, row.lab_id).order_by(row.pool, row.lab_id)).mappings()]
