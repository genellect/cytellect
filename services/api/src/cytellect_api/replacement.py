"""What was said about an image moves to the one that takes its place, when its files are read in another way (imports.py).

What the researcher decided belongs to a picture and moves only to the same picture: the condition and the sample, a pixel size that
was entered, an exclusion with its reason, the roles of the colours, the links between images, the settings of the analysis. Where
several become one, that one gets what was decided for all of them; where one becomes several, each of them gets it. What was
measured does not move: outlines and values belong to the pixels that they were taken from, and saved results keep the old image. A
brightness that was typed in as a threshold holds as long as the values can be compared with it: not when the sum of planes became one
plane, or of fewer. Then the threshold is found automatically again, and the settings say why.
An analysis that is under way goes on with the new image.

An image may come back: a choice is taken back, or a field is taken apart again. What was said of it is kept while it is gone
(``said_of``), and is said again then, with the outlines and the areas of background that were made on its pixels.
"""
from collections.abc import Collection, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from cytellect_analysis.regions import FIELD_EXCLUSION_REASON_MAX
from sqlalchemy import select, update

from .channel_assignments import assignments_at
from .db import (
    fields,
    in_pieces,
    jobs,
    revisions,
    workspace_analysis_runs,
    workspace_analysis_specs,
    workspace_channel_assignments,
    workspace_field_links,
    workspace_selections,
)
from .workspace_runs import same_for_fields
from .workspace_selection import selection_at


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
        found, asked = dict[str, Any](), set[str]()
        for old, value in said.items():
            for new in self.heirs.get(old, ()):
                if new not in asked and all(name in said and said[name] == value for name in self.made_of[new]):
                    found[new] = value
                asked.add(new)
        return found

    def ids(self, names: list[str]) -> list[str]:
        """A list of images after the change."""
        moved, there, found = self.decided(dict.fromkeys(names, True)), {*names}, list[str]()
        for name in names:
            new = [one for one in self.heirs[name] if one in moved and one not in there] if name in self.heirs else [name]
            there.update(new)
            found += new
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
    another way: what was decided meanwhile holds for it, and only what was drawn on its pixels is its own: outlines, areas of background."""
    said: Mapping[str, Any]
    same: bool


def mentions(document: Any, names: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Where a document speaks of each of these images, and what it says there. It is gone through once, however many they are."""
    found: dict[str, list[dict[str, Any]]] = {name: [] for name in names}

    def look(value: Any, at: list[str | int]) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in found:
                    found[key].append({"at": at, "said": item})
                look(item, [*at, key])
        elif isinstance(value, list):
            for name in dict.fromkeys(item for item in value if isinstance(item, str) and item in found):
                found[name].append({"at": at})
            for number, item in enumerate(value):
                if isinstance(item, (dict, list)):
                    look(item, [*at, number])
        elif isinstance(value, str) and value in found:
            found[value].append({"at": at, "is": True})

    look(document, [])
    return found


def mentioned(document: Any, said: Mapping[str, Iterable[Mapping[str, Any]]]) -> Any:
    """The document with what it said of images, as far as it still has the places for that."""
    document, listed = deepcopy(document), dict[int, set[Any]]()
    for name, places in said.items():
        for one in places:
            *way, last = [*one["at"]] if one.get("is") else [*one["at"], None]
            place = document
            for key in way:
                place = place.get(key) if isinstance(place, dict) else place[key] if isinstance(place, list) and isinstance(key, int) and key < len(place) else None
            if isinstance(place, dict) and last in place:
                place[last] = name
            elif isinstance(place, dict) and "said" in one:
                place.setdefault(name, one["said"])
            elif isinstance(place, list) and last is None and "said" not in one:
                if id(place) not in listed:
                    listed[id(place)] = {item for item in place if isinstance(item, str)}
                if name not in listed[id(place)]:
                    listed[id(place)].add(name)
                    place.append(name)
    return document


def said_of(conn, wid: str, names: Iterable[str]) -> dict[str, dict[str, Any]]:
    """What the documents of a workspace say of each of these images."""
    entries, roles, links, spec = (_saved(conn, wid, table) or {} for table in (workspace_selections, workspace_channel_assignments, workspace_field_links, workspace_analysis_specs))
    settings = mentions(spec.get("spec"), names)
    role: dict[str, dict[str, Any]] = {name: {} for name in roles.get("global_field_ids", ())}
    linked = dict[str, list[dict[str, Any]]]()
    for group in reversed(roles.get("groups", ())):
        role.update(dict.fromkeys(group["field_ids"], {**group, "field_ids": []}))
    for one in links.get("entries", ()):
        for name in {one["field_id"], one["reference_for_field_id"]} & settings.keys():
            linked.setdefault(name, []).append(one)
    selected = _by_image(entries.get("entries", ()))
    return {name: {"selection": selected.get(name), "role": role.get(name), "links": linked.get(name, []), "settings": settings[name]} for name in settings}


def scale_of(info: Mapping[str, Any], channel: str) -> tuple[Any, ...]:
    """What the values of a colour are: two images whose colours agree in this have values that can be compared. How many planes were
    added up, how many bytes each value has, and whether it is the largest of three colours."""
    reading: Mapping[str, Any] = info.get("reading") or {}
    heights, (height, width) = reading.get("heights") or {}, info["shape"][-2:]
    planes = heights["last"] - heights["first"] + 1 if heights.get("mode") == "projection" else 1
    lost = sum(len(one["planes"]) for one in reading.get("not_read", ()) if one.get("channel_id") == channel)
    array = (info.get("channel_arrays") or {}).get(channel) or {}
    return planes - lost, array.get("bytes", 0) // (height * width), reading.get("exported") == "largest"


def comparable(spec: Mapping[str, Any], heirs: Mapping[str, Iterable[str]], rows: Mapping[str, Any]) -> dict[str, Any]:
    """The settings, where a threshold that was typed in is found automatically from now on when the values of an image that it is for
    have another scale than before. ``heirs``: the images that are gone, with those that have their places."""
    selection = spec.get("selection") or {}
    chosen, found = {*selection.get("field_ids", ())}, dict[str, Any]()
    for name, colour in (("channel_gate", "channel_id"), ("gfp", "gfp_channel_id")):
        gate = selection.get(name)
        if not gate or gate.get("method") != "manual":
            continue
        channel = gate[colour]
        pairs = [(rows[old]["image_info"], rows[one]["image_info"]) for old, new in heirs.items() for one in new if not chosen or old in chosen or one in chosen]
        if any(scale_of(before, channel) != scale_of(now, channel) for before, now in pairs if all(channel in (info.get("channel_arrays") or {}) for info in (before, now))):
            found[name] = {**gate, "method": "batch_otsu", "threshold": None, **{key: None for key in ("reference_sha256",) if key in gate}}
    return {**spec, "selection": {**selection, **found}, "threshold_reset": "values_not_comparable"} if found else {**spec}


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
    drawn = {name: [place for place in one.said.get("settings", ()) if place["at"] == ["backgrounds"]] for name, one in (back or {}).items() if one.same}
    under_way = [run for run in conn.execute(select(workspace_analysis_runs).where(
        workspace_analysis_runs.c.workspace_id == wid, workspace_analysis_runs.c.state.in_(["queued", "running"]))
        .order_by(workspace_analysis_runs.c.created, workspace_analysis_runs.c.id)).mappings().all() if any(step["field_id"] in moves.heirs for step in run["steps"])]
    before = {"selection": selection_at(conn, wid), "assignments": assignments_at(conn, wid)} if under_way else {}
    unchanged = {run["id"]: same_for_fields(run, before["selection"], before["assignments"], conn=conn) is None for run in under_way}

    def save(table, **values) -> None:
        conn.execute(update(table).where(table.c.workspace_id == wid).values(**values))

    record = _saved(conn, wid, workspace_selections)
    if record is not None:
        before_ = [said["selection"] for said in again.values() if said.get("selection")]
        known = _results(conn, [*before_, *outlines.values()])
        entries = _selected(moves, [*deepcopy(record["entries"]), *(_there(known, entry) for entry in before_)])
        own_ = _by_image(entries)
        for name, entry in outlines.items():
            if (own := own_.get(name)) is None:
                entries.append(own := {"id": name, "field_id": name, "revision_id": None, "exclusion_reason": None})
            own |= {key: value for key, value in _there(known, entry).items() if key in ("revision_id", "target_revisions")}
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
        images = {*conn.execute(select(fields.c.id).where(fields.c.workspace_id == wid)).scalars()} if links else set()
        entries = _linked(moves, [*record["entries"], *(one for one in links.values() if images.issuperset(filter(None, (one["field_id"], one["reference_for_field_id"]))))])
        if entries != record["entries"]:
            save(workspace_field_links, version=record["version"] + 1, entries=entries)
    version = assignments_at(conn, wid)["version"]

    def settings(spec: dict[str, Any]) -> dict[str, Any]:
        spec = mentioned(spec, {name: said.get("settings", ()) for name, said in again.items()}) if again else spec
        found = moves.document(comparable(spec, moves.heirs, rows))
        if found.get("backgrounds"):  # an area of background was drawn on the old pixels
            found["backgrounds"] = {name: value for name, value in found["backgrounds"].items() if name in spec["backgrounds"]}
        found = mentioned(found, drawn) if any(drawn.values()) else found
        return {**found, "channel_assignment_version": version} if "channel_assignment_version" in found else found

    record = _saved(conn, wid, workspace_analysis_specs)
    changed = record["version"] if record is not None else None
    if record is not None and (spec := settings(record["spec"])) != record["spec"]:
        changed = record["version"] + 1
        save(workspace_analysis_specs, version=changed, spec=spec)
    if under_way:
        _go_on(conn, wid, moves, rows, under_way, unchanged, settings, {record["version"]: changed} if record is not None else {})


def _saved(conn, wid: str, table) -> Mapping[str, Any] | None:
    return conn.execute(select(table).where(table.c.workspace_id == wid)).mappings().first()


def _by_image(entries: Iterable[Any]) -> dict[Any, Any]:
    """The first entry of a selection for each image."""
    found = dict[Any, Any]()
    for entry in entries:
        found.setdefault(entry.get("field_id"), entry)
    return found


def _results(conn, entries: Iterable[Mapping[str, Any]]) -> set[str]:
    """Which of the results that these entries of a selection name are there."""
    named = {one for entry in entries for one in (entry.get("revision_id"), *(entry.get("target_revisions") or {}).values()) if one}
    return {one for some in in_pieces(sorted(named)) for one in conn.execute(select(revisions.c.id).where(revisions.c.id.in_(some))).scalars()}


def _there(known: Collection[str], entry: Mapping[str, Any]) -> dict[str, Any]:
    """An entry of a selection without the results that are there no more."""
    targets = entry.get("target_revisions") or {}
    left = {target: one for target, one in targets.items() if one in known}
    return {**{key: value for key, value in entry.items() if key != "target_revisions"}, "revision_id": entry.get("revision_id") if entry.get("revision_id") in known else None,
            **({"target_revisions": left} if left else {})}


def _selected(moves: Moves, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Which images are left out, and why. The outlines of a new one are not found yet: that needs no entry."""
    reasons = {entry["field_id"]: entry.get("exclusion_reason") for entry in entries if entry.get("field_id") in moves.heirs}
    there, found = {entry.get("field_id") for entry in entries}, list[dict[str, Any]]()
    for entry in entries:
        if entry.get("field_id") not in moves.heirs:
            found.append(entry)
            continue
        for name in moves.heirs[entry["field_id"]]:
            if name in there:
                continue
            there.add(name)
            if all(said := [reasons.get(old) for old in moves.made_of[name]]):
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


def _go_on(conn, wid: str, moves: Moves, rows: Mapping[str, Any], under_way: Iterable[Mapping[str, Any]], unchanged: Mapping[str, bool], settings,
           versions: Mapping[int, int | None]) -> None:
    """Analyses that are under way take the new image for the old one, from their first step on. They were started from documents
    that have changed with it, and hold copies of them. An image that is gone, or of which there are several now, has no step to go
    on with: then the step says so. ``unchanged``: the runs for whose images nothing else had changed since they were started."""
    for run in under_way:
        steps, there = list[dict[str, Any]](), {(step["field_id"], step["target"]) for step in run["steps"]}
        change = 1 + max((step.get("change", 0) for step in run["steps"]), default=0)  # by which a window finds what is new (run_view)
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
                    step.update(state="failed", error="analysis_run_image_gone", change=change)
                steps.append(step)
            elif (new[0], step["target"]) not in there:
                there.add((new[0], step["target"]))
                channel = step.pop("nuclear_channel", None)
                kept = {name: value for name, value in step.items() if name not in ("started", "finished")}
                proposed = {"nuclear_channel": channel} if channel in {one["channel_id"] for one in rows[new[0]]["image_info"]["channels"]} else {}
                steps.append({**kept, **proposed, "field_id": new[0], "state": "pending", "background_pending": False, "revision_id": None, "job_id": None,
                              "recipe": None, "error": None, "change": change})
        if steps:
            steps[0] = {**steps[0], "renewed": change}  # there are other steps now
        values: dict[str, Any] = {"steps": steps, "spec_snapshot": settings(run["spec_snapshot"])}
        if versions.get(run["spec_version"]):
            values["spec_version"] = versions[run["spec_version"]]
        if unchanged[run["id"]]:
            values |= {"assignments_snapshot": assignments_at(conn, wid), "selection_snapshot": selection_at(conn, wid)}
        conn.execute(update(workspace_analysis_runs).where(workspace_analysis_runs.c.id == run["id"]).values(**values))
