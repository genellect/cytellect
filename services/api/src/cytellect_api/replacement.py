"""What was said about an image moves to the one that takes its place, when its files are read in another way (imports.py).

What the researcher decided belongs to a picture and moves only to the same picture: the condition and the sample, a pixel size that
was entered, an exclusion with its reason, the roles of the colours, the links between images, the settings of the analysis. Where
several become one, that one gets what was decided for all of them; where one becomes several, each of them gets it. What was
measured does not move: outlines and values belong to the pixels that they were taken from, and saved results keep the old image.
An analysis that is under way goes on with the new image.

An image may come back: a choice is taken back, or a field is taken apart again. What was said of it is kept while it is gone
(``said_of``), and is said again then, with the outlines that were made on its pixels.
"""
from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from cytellect_analysis.regions import FIELD_EXCLUSION_REASON_MAX
from sqlalchemy import select, update

from .channel_assignments import assignments_at
from .db import (
    fields,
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


@dataclass
class Back:
    """An image that comes back. ``said``: what was said of it when it left. ``same``: it takes the place of the same picture, read in
    another way: what was decided meanwhile holds for it, and only the outlines are its own."""
    said: Mapping[str, Any]
    same: bool


def mentions(document: Any, name: str) -> list[dict[str, Any]]:
    """Where a document speaks of an image, and what it says there."""
    found = list[dict[str, Any]]()

    def look(value: Any, at: list[str | int]) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key == name:
                    found.append({"at": at, "said": item})
                else:
                    look(item, [*at, key])
        elif isinstance(value, list):
            if name in value:
                found.append({"at": at})
            for number, item in enumerate(value):
                if isinstance(item, (dict, list)):
                    look(item, [*at, number])
        elif value == name:
            found.append({"at": at, "is": True})

    look(document, [])
    return found


def mentioned(document: Any, name: str, said: Iterable[Mapping[str, Any]]) -> Any:
    """The document with what it said of an image, as far as it still has the places for that."""
    document = deepcopy(document)
    for one in said:
        *way, last = [*one["at"]] if one.get("is") else [*one["at"], None]
        place = document
        for key in way:
            place = place.get(key) if isinstance(place, dict) else place[key] if isinstance(place, list) and isinstance(key, int) and key < len(place) else None
        if isinstance(place, dict) and last in place:
            place[last] = name
        elif isinstance(place, dict) and "said" in one:
            place.setdefault(name, one["said"])
        elif isinstance(place, list) and last is None and "said" not in one and name not in place:
            place.append(name)
    return document


def said_of(conn, wid: str, names: Iterable[str]) -> dict[str, dict[str, Any]]:
    """What the documents of a workspace say of each of these images."""
    entries, roles, links, spec = (_saved(conn, wid, table) or {} for table in (workspace_selections, workspace_channel_assignments, workspace_field_links, workspace_analysis_specs))

    def role(name: str) -> dict[str, Any] | None:
        group = next((group for group in roles.get("groups", ()) if name in group["field_ids"]), None)
        return {**group, "field_ids": []} if group else {} if name in roles.get("global_field_ids", ()) else None

    return {name: {"selection": next((entry for entry in entries.get("entries", ()) if entry.get("field_id") == name), None), "role": role(name),
                   "links": [one for one in links.get("entries", ()) if name in (one["field_id"], one["reference_for_field_id"])],
                   "settings": mentions(spec.get("spec"), name)} for name in names}


def inherited(old: list[Mapping[str, Any]], new: Mapping[str, Any], again: bool = False) -> dict[str, Any]:
    """What the row of a new image takes over from those whose place it takes: the condition and the sample, and a pixel size that
    somebody entered. What was said about the new one meanwhile counts more. One that comes back (``again``) has what those say now: it
    was gone meanwhile."""
    said = {name: value for name, value in old[0]["metadata"].items() if value is not None and all(one["metadata"].get(name) == value for one in old)}
    info, before = dict(new["image_info"]), old[0]["image_info"]
    if again:
        sizes = [{name: one["image_info"].get(name) for name in ("shape", "calibration", "calibration_history")} for one in old]
        if all(one == sizes[0] for one in sizes) and before["shape"] == info["shape"]:
            info |= {name: before[name] for name in ("calibration", "calibration_history") if name in before}
        return {"metadata": {name: said.get(name) for name in new["metadata"]}, "image_info": info}
    entered = [(one["image_info"].get("calibration") or {}, one["image_info"]["shape"]) for one in old]
    if entered[0][0].get("source") == "entered" and all(one == entered[0] for one in entered) and before["shape"] == info["shape"]:
        info["calibration"] = before["calibration"]
        info["calibration_history"] = before.get("calibration_history", [])
    return {"metadata": {**new["metadata"], **{name: value for name, value in said.items() if new["metadata"].get(name) is None}}, "image_info": info}


def carry_over(conn, wid: str, moves: Moves, rows: Mapping[str, Any], back: Mapping[str, Back] | None = None) -> None:
    """What the documents of a workspace say about its images. ``rows``: the rows of the old and the new ones; ``back``: those of the new
    ones that were there before. Within the transaction of the caller, after the images were changed."""
    colours = {name: {channel["channel_id"] for channel in row["image_info"]["channels"]} for name, row in rows.items()}
    again = {name: one.said for name, one in (back or {}).items() if not one.same}
    outlines = {name: one.said["selection"] for name, one in (back or {}).items() if one.same and one.said.get("selection")}
    under_way = [run for run in conn.execute(select(workspace_analysis_runs).where(
        workspace_analysis_runs.c.workspace_id == wid, workspace_analysis_runs.c.state.in_(["queued", "running"]))
        .order_by(workspace_analysis_runs.c.created, workspace_analysis_runs.c.id)).mappings().all() if any(step["field_id"] in moves.heirs for step in run["steps"])]
    before = {"selection": selection_at(conn, wid), "assignments": assignments_at(conn, wid)} if under_way else {}

    def save(table, **values) -> None:
        conn.execute(update(table).where(table.c.workspace_id == wid).values(**values))

    record = _saved(conn, wid, workspace_selections)
    if record is not None:
        entries = _selected(moves, [*deepcopy(record["entries"]), *(_there(conn, said["selection"]) for said in again.values() if said.get("selection"))])
        for name, entry in outlines.items():
            own = next((one for one in entries if one.get("field_id") == name), None)
            if own is None:
                entries.append(own := {"id": name, "field_id": name, "revision_id": None, "exclusion_reason": None})
            own |= {key: value for key, value in _there(conn, entry).items() if key in ("revision_id", "target_revisions")}
        if entries != record["entries"]:
            save(workspace_selections, version=record["version"] + 1, entries=entries)
    record = _saved(conn, wid, workspace_channel_assignments)
    if record is not None:
        # The role of a colour holds for the new image when it has the same colours.
        same = Moves({old: [name for name in new if colours[name] == colours[old]] for old, new in moves.heirs.items()})
        everywhere, groups = [*record["global_field_ids"], *(name for name, said in again.items() if said.get("role") == {})], deepcopy(record["groups"])
        for name, said in again.items():
            if role := said.get("role"):
                group = next((one for one in groups if one["id"] == role["id"]), None)
                if group is None:
                    groups.append(group := {**role, "field_ids": []})
                group["field_ids"].append(name)
        values = {"global_field_ids": same.ids(everywhere),
                  "groups": [group for one in groups if (group := {**one, "field_ids": same.ids(one["field_ids"])})["field_ids"]]}
        if values != {key: record[key] for key in values}:
            save(workspace_channel_assignments, version=record["version"] + 1, **values)
    record = _saved(conn, wid, workspace_field_links)
    if record is not None:
        there = {one["field_id"] for one in record["entries"]}
        links = {one["field_id"]: one for said in again.values() for one in said.get("links", ()) if one["field_id"] not in there}
        entries = _linked(moves, [*record["entries"], *(one for one in links.values() if _both(conn, wid, one))])
        if entries != record["entries"]:
            save(workspace_field_links, version=record["version"] + 1, entries=entries)
    version = assignments_at(conn, wid)["version"]

    def settings(spec: dict[str, Any]) -> dict[str, Any]:
        for name, said in again.items():
            spec = mentioned(spec, name, said.get("settings", ()))
        found = moves.document(spec)
        if found.get("backgrounds"):  # an area of background was drawn on the old pixels
            found["backgrounds"] = {name: value for name, value in found["backgrounds"].items() if name in spec["backgrounds"]}
        return {**found, "channel_assignment_version": version} if "channel_assignment_version" in found else found

    record = _saved(conn, wid, workspace_analysis_specs)
    changed = record["version"] if record is not None else None
    if record is not None and (spec := settings(record["spec"])) != record["spec"]:
        changed = record["version"] + 1
        save(workspace_analysis_specs, version=changed, spec=spec)
    if under_way:
        _go_on(conn, wid, moves, rows, under_way, before, settings, {record["version"]: changed} if record is not None else {})


def _saved(conn, wid: str, table) -> Mapping[str, Any] | None:
    return conn.execute(select(table).where(table.c.workspace_id == wid)).mappings().first()


def _there(conn, entry: Mapping[str, Any]) -> dict[str, Any]:
    """An entry of a selection without the results that are there no more."""
    targets = entry.get("target_revisions") or {}
    known = {*conn.execute(select(revisions.c.id).where(revisions.c.id.in_([one for one in (entry.get("revision_id"), *targets.values()) if one]))).scalars()}
    left = {target: one for target, one in targets.items() if one in known}
    return {**{key: value for key, value in entry.items() if key != "target_revisions"}, "revision_id": entry.get("revision_id") if entry.get("revision_id") in known else None,
            **({"target_revisions": left} if left else {})}


def _both(conn, wid: str, link: Mapping[str, Any]) -> bool:
    """Whether the images of a link are both there."""
    names = {name for name in (link["field_id"], link["reference_for_field_id"]) if name}
    return len(names) == len(conn.execute(select(fields.c.id).where(fields.c.workspace_id == wid, fields.c.id.in_(names))).all())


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


def _go_on(conn, wid: str, moves: Moves, rows: Mapping[str, Any], under_way: Iterable[Mapping[str, Any]], before: Mapping[str, Any], settings,
           versions: Mapping[int, int | None]) -> None:
    """Analyses that are under way take the new image for the old one, from their first step on. They were started from documents
    that have changed with it, and hold copies of them. An image that is gone, or of which there are several now, has no step to go
    on with: then the step says so."""
    for run in under_way:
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
