"""What the list of analyses shows of each beside its name, for several in one answer: how many images, in which groups, and from what
the screen says how far the work is (apps/web/src/lib/analyses.ts). Read in a few statements for all of them, whatever each holds."""

from collections import defaultdict
from collections.abc import Collection, Mapping
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from .db import attempts, fields, imports, jobs, workspace_analysis_specs, workspaces
from .imports import TAKEN_BACK
from .workspace_runs import current_run_at

MOST = 24  # in one answer
DRAWS = ("statistics", "figure-render", "table-statistics")  # The jobs that make a figure.
ACTIVE = ("queued", "running")


class CardJob(BaseModel):
    id: str
    kind: str
    state: str
    created: float


class CardStep(BaseModel):
    field_id: str
    target: str
    state: str
    waiting: str | None = None


class CardRun(BaseModel):
    state: str
    steps: list[CardStep]


class WorkspaceCard(BaseModel):
    id: str
    # The names of the groups that hold images, in their order, and how many runs of the experiment or animals there are.
    groups: list[str]
    runs: int
    animals: bool
    images: int
    # Of each kind and state the newest.
    jobs: list[CardJob]
    # Where a detection is under way, has failed since the figure, or there is no figure: the run of the settings as they are now.
    run: CardRun | None
    # Files are still to come.
    receiving: bool
    # Whether the newest finished drawing has a figure.svg, which one on several pages has not. None where the database does not know its files.
    figure: bool | None


def arrangement(spec: Mapping[str, Any] | None) -> tuple[list[str], int, bool]:
    """From the design of 「実験」, else from the groups that were named in 「統計」. Version 2.0.0 of the design has units, which can be
    animals, in place of runs, and leaves open what is not known."""
    spec = spec or {}
    design = spec.get("experiment") or {}
    if placed := list((design.get("fields") or {}).values()):
        held, units = {one.get("group_id") for one in placed}, {one.get("run_id") or one.get("unit_id") for one in placed} - {None}
        return [group["label"] for group in design["groups"] if group["id"] in held], len(units), design.get("unit") == "animal"
    named, statistics = defaultdict[str, set[str]](set), spec.get("statistics") or {}
    for one in (statistics.get("field_metadata") or {}).values():
        if one.get("condition"):
            named[one["condition"]].add(one.get("experimental_unit") or "")
    order = {name: at for at, name in enumerate(statistics.get("conditions") or [])}
    # A run may have a name of its own in each group.
    return sorted(named, key=lambda name: order.get(name, len(order))), max(map(len, named.values()), default=0), False


def cards(conn, wids: Collection[str]) -> list[dict[str, Any]]:
    """In the order of the numbers."""
    images = dict(conn.execute(select(fields.c.workspace_id, func.count()).where(fields.c.workspace_id.in_(wids)).group_by(fields.c.workspace_id)).all())
    specs = dict(conn.execute(select(workspace_analysis_specs.c.workspace_id, workspace_analysis_specs.c.spec)
                              .where(workspace_analysis_specs.c.workspace_id.in_(wids))).all())
    place = func.row_number().over(partition_by=(jobs.c.workspace_id, jobs.c.kind, jobs.c.state), order_by=(jobs.c.created.desc(), jobs.c.id))
    placed = select(jobs.c.workspace_id, jobs.c.id, jobs.c.kind, jobs.c.state, jobs.c.created, place.label("place")).where(jobs.c.workspace_id.in_(wids)).subquery()
    newest = defaultdict[str, list[dict[str, Any]]](list)
    for row in conn.execute(select(placed).where(placed.c.place == 1).order_by(placed.c.created, placed.c.id)).mappings():
        newest[row["workspace_id"]].append({name: row[name] for name in ("id", "kind", "state", "created")})
    asked = select(jobs.c.id).where(jobs.c.revision_id == imports.c.id, jobs.c.kind == "import", func.coalesce(jobs.c.error, "") != TAKEN_BACK).exists()
    receiving = set(conn.execute(select(imports.c.workspace_id).where(imports.c.workspace_id.in_(wids), or_(imports.c.receiving, ~asked))).scalars())
    drawings = [job["id"] for own in newest.values() if (job := _newest_drawing(own))]
    there = attempts.c.outputs[("figure.svg", "key")].as_string().is_not(None)
    figures = dict(conn.execute(select(jobs.c.workspace_id, there).join(attempts, attempts.c.id == jobs.c.lease).where(
        jobs.c.id.in_(drawings), attempts.c.outputs.is_not(None))).all()) if drawings else {}
    found = []
    for wid in wids:
        groups, runs, animals = arrangement(specs.get(wid))
        run = current_run_at(conn, wid) if images.get(wid) and _tells(newest[wid]) else None
        found.append({"id": wid, "groups": groups, "runs": runs, "animals": animals, "images": images.get(wid, 0), "jobs": newest[wid],
                      "run": run, "receiving": wid in receiving, "figure": figures.get(wid)})
    return found


def _newest_drawing(own: Collection[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    return max((job for job in own if job["kind"] in DRAWS and job["state"] == "succeeded"), key=lambda job: (job["created"], job["id"]), default=None)


def _tells(own: Collection[Mapping[str, Any]]) -> bool:
    """Whether the run says more than the jobs."""
    drawn = last["created"] if (last := _newest_drawing(own)) else None
    return drawn is None or any(job["kind"] == "analysis" and (job["state"] in ACTIVE or job["state"] == "failed" and job["created"] > drawn) for job in own)


def register_workspace_card_routes(api, store, settings, owner):
    Owner = Annotated[str, Depends(owner)]

    @api.get("/v1/workspace-cards", response_model=list[WorkspaceCard])
    def workspace_cards(who: Owner, ids: Annotated[list[str] | None, Query(max_length=MOST)] = None, newest: Annotated[int, Query(ge=1, le=MOST)] = 12):
        """Of the analyses with these numbers, else of the `newest` last used. One that is gone or another's is left out, as if there were
        none; where none of them is there, the answer is that for a single one."""
        with store.read() as conn:
            live = {row["id"] for row in store.rows(workspaces, owner=who) if store.workspace_is_live(row)}
            if ids is None:
                used = store.last_used(who, settings.retention_seconds)
                return cards(conn, sorted(live, key=lambda wid: -used[wid])[:newest])
            for wid in {*ids} - live:
                if (other := store.one(workspaces, id=wid)) and other["owner"] != who:
                    api.state.refused(wid)
            if live.isdisjoint(ids):
                raise HTTPException(404, "workspace_not_found")
            return cards(conn, [wid for wid in dict.fromkeys(ids) if wid in live])
