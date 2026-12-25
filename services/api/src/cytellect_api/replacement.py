"""What was said about an image moves to the one that takes its place, when its files are read in another way (imports.py).

What the researcher decided belongs to a picture and moves only to the same picture: the condition and the sample, a pixel size that
was entered, an exclusion with its reason, the roles of the colours, the links between images, the settings of the analysis. Where
several become one, that one gets what was decided for all of them; where one becomes several, each of them gets it. What was
measured does not move: outlines and values belong to the pixels that they were taken from, and saved results keep the old image.
An analysis that is under way goes on with the new image.
"""
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from cytellect_analysis.regions import FIELD_EXCLUSION_REASON_MAX
from sqlalchemy import select, update

from .channel_assignments import assignments_at
from .db import (
    jobs,
    revisions,
    workspace_analysis_runs,
    workspace_analysis_specs,
    workspace_channel_assignments,
    workspace_field_links,
    workspace_selections,
)
from .workspace_selection import same_selection, selection_at


@dataclass
class Moves:
    """Which images took the place of which: for each one that is gone the new ones that hold its picture, or none."""
    heirs: Mapping[str, list[str]]

    @cached_property
    def made_of(self) -> dict[str, list[str]]:
        """The old images of each new one."""
        found: dict[str, list[str]] = {}
        for old, new in self.heirs.items():
            for name in new:
                found.setdefault(name, []).append(old)
        return found

    def decided(self, said: Mapping[str, Any]) -> dict[str, Any]:
        """What was said of old images, for the new ones: where it was the same for all that one was made of."""
        return {new: said[old[0]] for new, old in self.made_of.items() if all(name in said and said[name] == said[old[0]] for name in old)}

    def ids(self, names: list[str]) -> list[str]:
        """A list of images after the change."""
        moved, found = self.decided(dict.fromkeys(names, True)), list[str]()
        for name in names:
            found += [new for new in self.heirs[name] if new in moved and new not in found and new not in names] if name in self.heirs else [name]
        return found

    def document(self, value: Any) -> Any:
        """A saved document after the change. What was said about an image that none took the place of goes with it. Only a list that
        would be empty then keeps the old name: without its control image, a filter would let everything pass. Whoever uses the
        document finds that this image is gone, and says so."""
        if isinstance(value, dict):
            found = {key: self.document(item) for key, item in value.items() if key not in self.heirs}
            return found | {new: self.document(item) for new, item in self.decided(value).items() if new not in value}
        if isinstance(value, list):
            if value and all(isinstance(item, str) for item in value):
                return self.ids(value) or value
            return [self.document(item) for item in value]
        return self.heirs[value][0] if isinstance(value, str) and self.heirs.get(value) else value


def inherited(old: list[Mapping[str, Any]], new: Mapping[str, Any]) -> dict[str, Any]:
    """What the row of a new image takes over from those whose place it takes: the condition and the sample, and a pixel size that
    somebody entered. What was said about the new one meanwhile counts more."""
    said = {name: value for name, value in old[0]["metadata"].items() if value is not None and all(one["metadata"].get(name) == value for one in old)}
    info, before = dict(new["image_info"]), old[0]["image_info"]
    entered = [(one["image_info"].get("calibration") or {}, one["image_info"]["shape"]) for one in old]
    if entered[0][0].get("source") == "entered" and all(one == entered[0] for one in entered) and before["shape"] == info["shape"]:
        info["calibration"] = before["calibration"]
        info["calibration_history"] = before.get("calibration_history", [])
    return {"metadata": {**new["metadata"], **{name: value for name, value in said.items() if new["metadata"].get(name) is None}}, "image_info": info}


def carry_over(conn, wid: str, moves: Moves, rows: Mapping[str, Any]) -> None:
    """What the documents of a workspace say about its images. ``rows``: the rows of the old and the new ones. Within the
    transaction of the caller, after the images were changed."""
    colours = {name: {channel["channel_id"] for channel in row["image_info"]["channels"]} for name, row in rows.items()}
    before = {"selection": selection_at(conn, wid), "assignments": assignments_at(conn, wid)}

    def saved(table):
        return conn.execute(select(table).where(table.c.workspace_id == wid)).mappings().first()

    def save(table, **values) -> None:
        conn.execute(update(table).where(table.c.workspace_id == wid).values(**values))

    record = saved(workspace_selections)
    if record is not None:
        entries = _selected(moves, deepcopy(record["entries"]))
        if entries != record["entries"]:
            save(workspace_selections, version=record["version"] + 1, entries=entries)
    record = saved(workspace_channel_assignments)
    if record is not None:
        # The role of a colour holds for the new image when it has the same colours.
        same = Moves({old: [name for name in new if colours[name] == colours[old]] for old, new in moves.heirs.items()})
        values = {"global_field_ids": same.ids(record["global_field_ids"]),
                  "groups": [group for one in record["groups"] if (group := {**one, "field_ids": same.ids(one["field_ids"])})["field_ids"]]}
        if values != {key: record[key] for key in values}:
            save(workspace_channel_assignments, version=record["version"] + 1, **values)
    record = saved(workspace_field_links)
    if record is not None:
        entries = _linked(moves, record["entries"])
        if entries != record["entries"]:
            save(workspace_field_links, version=record["version"] + 1, entries=entries)
    version = assignments_at(conn, wid)["version"]

    def settings(spec: dict[str, Any]) -> dict[str, Any]:
        found = moves.document(spec)
        if found.get("backgrounds"):  # an area of background was drawn on the old pixels
            found["backgrounds"] = {name: value for name, value in found["backgrounds"].items() if name in spec["backgrounds"]}
        return {**found, "channel_assignment_version": version} if "channel_assignment_version" in found else found

    record = saved(workspace_analysis_specs)
    changed = record["version"] if record is not None else None
    if record is not None and (spec := settings(record["spec"])) != record["spec"]:
        changed = record["version"] + 1
        save(workspace_analysis_specs, version=changed, spec=spec)
    _go_on(conn, wid, moves, rows, before, settings, {record["version"]: changed} if record is not None else {})


def _selected(moves: Moves, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Which images are left out, and why. The outlines of a new one are not found yet: that needs no entry."""
    reasons = {entry["field_id"]: entry.get("exclusion_reason") for entry in entries if entry.get("field_id") in moves.heirs}
    there, found = {entry.get("field_id") for entry in entries}, list[dict[str, Any]]()
    for entry in entries:
        if entry.get("field_id") not in moves.heirs:
            found.append(entry)
            continue
        for name in moves.heirs[entry["field_id"]]:
            said = [reasons.get(old) for old in moves.made_of[name]]
            if name not in there and all(said):
                there.add(name)
                reason = "、".join(dict.fromkeys(filter(None, said)))[:FIELD_EXCLUSION_REASON_MAX]
                found.append({"id": name, "field_id": name, "revision_id": None, "exclusion_reason": reason})
    return found


def _linked(moves: Moves, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Which image is a reference for which."""
    said = moves.decided({one["field_id"]: {**one, "field_id": None} for one in entries})
    there, found = {one["field_id"] for one in entries}, list[dict[str, Any]]()
    for one in entries:
        names = [name for name in moves.heirs[one["field_id"]] if name in said and name not in there] if one["field_id"] in moves.heirs else [one["field_id"]]
        there.update(names)
        target = one["reference_for_field_id"]
        new = moves.heirs[target] if target in moves.heirs else [target]
        found += [{**one, "field_id": name, "reference_for_field_id": new[0]} for name in names if new]
    return found


def _go_on(conn, wid: str, moves: Moves, rows: Mapping[str, Any], before: Mapping[str, Any], settings, versions: Mapping[int, int | None]) -> None:
    """Analyses that are under way take the new image for the old one, from their first step on. They were started from documents
    that have changed with it, and hold copies of them. An image that is gone, or of which there are several now, has no step to go
    on with: then the step says so."""
    under_way = workspace_analysis_runs.c.state.in_(["queued", "running"])
    for run in conn.execute(select(workspace_analysis_runs).where(workspace_analysis_runs.c.workspace_id == wid, under_way)
                            .order_by(workspace_analysis_runs.c.created, workspace_analysis_runs.c.id)).mappings().all():
        if not any(step["field_id"] in moves.heirs for step in run["steps"]):
            continue
        steps, there = list[dict[str, Any]](), {(step["field_id"], step["target"]) for step in run["steps"]}
        for step in deepcopy(run["steps"]):
            new = moves.heirs.get(step["field_id"])
            if new is None:
                steps.append(step)
                continue
            if step["state"] == "queued":
                stopped = conn.execute(update(jobs).where(jobs.c.id == step["job_id"], jobs.c.state.in_(["queued", "running"])).values(state="cancelled"))
                if stopped.rowcount:
                    conn.execute(update(revisions).where(revisions.c.id == step["revision_id"]).values(state="cancelled"))
            if len(new) != 1:
                if step["state"] in ("pending", "queued"):
                    step.update(state="failed", error="analysis_run_image_gone")
                steps.append(step)
            elif (new[0], step["target"]) not in there:
                there.add((new[0], step["target"]))
                channel = step.pop("nuclear_channel", None)
                kept = {name: value for name, value in step.items() if name not in ("started", "finished")}
                proposed = {"nuclear_channel": channel} if channel in {one["channel_id"] for one in rows[new[0]]["image_info"]["channels"]} else {}
                steps.append({**kept, **proposed, "field_id": new[0], "state": "pending", "background_pending": False, "revision_id": None, "job_id": None,
                              "recipe": None, "error": None})
        values: dict[str, Any] = {"steps": steps, "spec_snapshot": settings(run["spec_snapshot"])}
        if versions.get(run["spec_version"]):
            values["spec_version"] = versions[run["spec_version"]]
        if run["assignments_snapshot"] == before["assignments"]:
            values["assignments_snapshot"] = assignments_at(conn, wid)
        if same_selection(run["selection_snapshot"], before["selection"]):
            values["selection_snapshot"] = selection_at(conn, wid)
        conn.execute(update(workspace_analysis_runs).where(workspace_analysis_runs.c.id == run["id"]).values(**values))
