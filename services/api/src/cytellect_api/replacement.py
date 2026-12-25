"""What was said about a field moves to the field that takes its place, when its files are read in another way (imports.py).

What was decided by the researcher moves: the condition and the sample, a pixel size that was entered, an exclusion with its
reason, the roles of the colours, the links between images, the settings of the analysis. What was measured does not: outlines
and values belong to the pixels that they were taken from, and saved results keep the old field.
"""
from copy import deepcopy
from typing import Any

from sqlalchemy import select, update

from .channel_assignments import assignments_at
from .db import (
    fields,
    workspace_analysis_specs,
    workspace_channel_assignments,
    workspace_field_links,
    workspace_selections,
)


def renamed(value: Any, after: dict[str, str | None]) -> Any:
    """A saved document with the new ids in the place of the old ones. What was said about a field that nothing takes the place
    of goes, and so does what would then be said twice."""
    if isinstance(value, dict):
        found: dict[str, Any] = {}
        for key, item in value.items():
            name = after.get(key, key)
            if name is not None and (key == name or name not in value and name not in found):
                found[name] = renamed(item, after)
        return found
    if isinstance(value, list):
        items: list[Any] = []
        for item in value:
            if isinstance(item, str):
                name = after.get(item, item)
                if name is not None and (name == item or name not in value and name not in items):
                    items.append(name)
            else:
                items.append(renamed(item, after))
        return items
    return after.get(value, value) if isinstance(value, str) else value


def carry_over(conn, wid: str, after: dict[str, str | None], gone: dict[str, Any]) -> None:
    """``after``: the new id for each field that is gone, or None; ``gone``: their rows. Within the caller's transaction."""
    colours: dict[str, set[str]] = {}
    for old, new in after.items():
        if new is None:
            continue
        row = conn.execute(select(fields.c.metadata, fields.c.image_info).where(fields.c.id == new)).mappings().one()
        before, info = gone[old], dict(row["image_info"])
        colours[old] = {channel["channel_id"] for channel in before["image_info"]["channels"]}
        colours[new] = {channel["channel_id"] for channel in info["channels"]}
        known = {key: value for key, value in before["metadata"].items() if value is not None}
        if (before["image_info"].get("calibration") or {}).get("source") == "entered" and before["image_info"]["shape"] == info["shape"]:
            info["calibration"] = before["image_info"]["calibration"]
            info["calibration_history"] = before["image_info"].get("calibration_history", [])
        conn.execute(update(fields).where(fields.c.id == new).values(metadata={**row["metadata"], **known}, image_info=info))

    def saved(table):
        return conn.execute(select(table).where(table.c.workspace_id == wid)).mappings().first()

    def save(table, **values) -> None:
        conn.execute(update(table).where(table.c.workspace_id == wid).values(**values))

    record = saved(workspace_selections)
    if record is not None:
        entries: list[dict[str, Any]] = []
        for entry in deepcopy(record["entries"]):
            fid = entry.get("field_id")
            if fid in after:
                if after[fid] is None or any(other.get("field_id") == after[fid] for other in [*entries, *record["entries"]]):
                    continue
                entry = {"id": after[fid], "field_id": after[fid], "revision_id": None, "exclusion_reason": entry.get("exclusion_reason")}
                if entry["exclusion_reason"] is None:
                    continue  # its outlines are not found yet: that needs no row
            entries.append(entry)
        if entries != record["entries"]:
            save(workspace_selections, version=record["version"] + 1, entries=entries)
    record = saved(workspace_channel_assignments)
    if record is not None:
        # The role of a colour holds for the new field when it has the same colours.
        same = {old: new if new is not None and colours[old] == colours[new] else None for old, new in after.items()}
        values = {"global_field_ids": renamed(record["global_field_ids"], same),
                  "groups": [group for one in record["groups"] if (group := {**one, "field_ids": renamed(one["field_ids"], same)})["field_ids"]]}
        if values != {key: record[key] for key in values}:
            save(workspace_channel_assignments, version=record["version"] + 1, **values)
    record = saved(workspace_field_links)
    if record is not None:
        entries = [{**one, "field_id": after.get(one["field_id"], one["field_id"]),
                    "reference_for_field_id": after.get(one["reference_for_field_id"], one["reference_for_field_id"])} for one in record["entries"]]
        entries = [one for one, old in zip(entries, record["entries"], strict=True)
                   if one["field_id"] is not None and (one["reference_for_field_id"] is None) == (old["reference_for_field_id"] is None)]
        if entries != record["entries"]:
            save(workspace_field_links, version=record["version"] + 1, entries=entries)
    record = saved(workspace_analysis_specs)
    if record is not None:
        spec = renamed(record["spec"], after)
        if spec is not None and spec.get("backgrounds"):
            # An area of background was drawn on the old pixels.
            spec["backgrounds"] = {fid: value for fid, value in spec["backgrounds"].items() if fid in record["spec"]["backgrounds"]}
        version = assignments_at(conn, wid)["version"]
        if spec is not None and (spec != record["spec"] or spec["channel_assignment_version"] != version):
            save(workspace_analysis_specs, version=record["version"] + 1, spec={**spec, "channel_assignment_version": version})
