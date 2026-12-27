"""The images that a result reads a colour from.

The images of an analysis can come from several days and files. Two things follow for a result that reads one colour of them all:

* The nuclei can be shown by another channel in some of them (DAPI is ``ch1`` in the files of one day and ``dapi`` in those of
  another). A set of them names one channel in its recipe, and ``nuclear_channels`` the other ones by their fields. Who asks for the
  colour of the nuclei gets that of every image; every table and every saved row keeps the ID of its own image.
* One ID can hold two stains (EdU, and in one image NPM1). Two names that differ are never read as one stain: the result is that of the
  stain which most of the images have, and names the others, which it leaves out. An image without a name contradicts nothing.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .colour_identity import name_in, of_all, same_name


def nuclear_channel(recipe: Mapping[str, Any] | None) -> str | None:
    """The channel that shows the nuclei in the images of an analysis, but for those that ``nuclear_channels`` names."""
    recipe = recipe or {}
    return recipe.get("defining_channel_id") if recipe.get("source") == "stardist_nuclear" else recipe.get("nuclear_channel_id")


def shows_nuclei(report: Mapping[str, Any], channel_id: str | None) -> bool:
    """Whether who asks for this channel asks for the nuclei: it shows them in some of the images, and nothing else in any other."""
    common, others = nuclear_channel(report.get("recipe")), report.get("nuclear_channels") or {}
    if channel_id is None or channel_id == common:
        return channel_id is not None
    return channel_id in others.values() and not any(
        item["channel"]["channel_id"] == channel_id for fid, table in (report.get("field_tables") or {}).items() if others.get(fid, common) != channel_id
        for item in table.get("channel_provenance", ()))


def own_channel(report: Mapping[str, Any], field_id: str, channel_id: str | None) -> str | None:
    """The ID that a colour has in this field."""
    return (report.get("nuclear_channels") or {}).get(field_id, nuclear_channel(report.get("recipe"))) if shows_nuclei(report, channel_id) else channel_id


def provenance_of(source: Mapping[str, Any], channel_id: str | None) -> dict[str, Any] | None:
    """What a source field of a result records about the colour that was read (``measured_channel_id``: where it has another ID there)."""
    own = source.get("measured_channel_id") or channel_id
    return next((item for item in source.get("channel_provenance") or () if item["channel"]["channel_id"] == own), None)


def channels_read(*selections: Any) -> list[str]:
    """The channels whose brightness these selections read, for their values or to decide which nuclei count."""
    found: dict[str, None] = {}
    for selection in selections:
        for one in (selection, *(getattr(selection, name, None) for name in ("gfp_gate", "channel_gate", "positivity"))):
            for name in ("channel_id", "gfp_channel_id"):
                if isinstance(own := getattr(one, name, None), str):
                    found[own] = None
    return [*found]


def other_stains(report: Mapping[str, Any], snapshot: Mapping[str, Mapping[str, Any]], channels: Iterable[str]) -> list[dict[str, Any]]:
    """The fields that do not have the stain of these channels which most of the others have: with their own one, or None where they have
    no such colour. Those that the researcher left out decide nothing."""
    left_out = {item["field_id"] for item in report.get("exclusions", ()) if item.get("region_id") is None}
    found = dict[tuple[str, str | None], list[str]]()
    aside = set[str]()
    for channel_id in channels:
        names: list[tuple[str, list[str]]] = []
        lacking, nuclear = [], shows_nuclei(report, channel_id)
        for fid in sorted(snapshot):
            own = own_channel(report, fid, channel_id)
            channel = next((item for item in (snapshot[fid].get("image_info") or {}).get("channels", ()) if item["channel_id"] == own), None)
            if channel is None:
                lacking.append(fid)
            elif not nuclear and (name := name_in(channel)) is not None:
                known = next((fields for one, fields in names if same_name(one, name)), None)
                if known is None:
                    names.append((name, [fid]))
                else:
                    known.append(fid)
        most = max(names, key=lambda item: sum(fid not in left_out for fid in item[1]), default=None)
        for name, fields in [(None, lacking) if len(lacking) < len(snapshot) else (None, []), *(item for item in names if item is not most)]:
            if fields := [fid for fid in fields if fid not in aside]:
                found.setdefault((channel_id, name), []).extend(fields)
                aside.update(fields)
    return [{"channel_id": channel_id, "stain": name, "field_ids": fields} for (channel_id, name), fields in found.items()]


def without(aside: Iterable[Mapping[str, Any]], report: Mapping[str, Any], config: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """An analysis as if it had never held these fields."""
    gone = {fid for one in aside for fid in one["field_ids"]}

    def kept(value: Any) -> Any:
        if isinstance(value, Mapping):
            return {fid: own for fid, own in value.items() if fid not in gone}
        return [item for item in value if (item["field_id"] if isinstance(item, Mapping) else item) not in gone]
    parts = ("field_tables", "field_masks", "field_outcomes", "field_failures", "excluded_failed_fields", "exclusions", "nuclear_channels")
    more = ("field_ids", "field_snapshot", "exclusions", "cohort_sources", "nuclear_scales", "nuclear_channels")
    return ({**report, **{name: kept(report[name]) for name in parts if report.get(name)}},
            {**config, **{name: kept(config[name]) for name in more if config.get(name)}})


def of_fields(values: Mapping[Any, Any] | None, snapshot: Mapping[str, Any]) -> dict[Any, Any] | None:
    """What was read for every field, for these fields only."""
    return None if values is None else {fid: own for fid, own in values.items() if fid in snapshot}


def ids_of(report: Mapping[str, Any], channel_id: str) -> dict[str, str]:
    """The ID that a colour has in every measured field."""
    return {fid: own_channel(report, fid, channel_id) or channel_id for fid in report["field_tables"]}


def colour_read(sources: Iterable[Mapping[str, Any]], channel_id: str | None) -> dict[str, Any] | None:
    """The colour that was read in all of these fields, as a result names it."""
    found = [read["channel"] for source in sources if channel_id is not None and (read := provenance_of(source, channel_id)) is not None]
    return of_all(found) if found else None


def under_one_id(infos: Mapping[str, Mapping[str, Any]], sources: Iterable[Mapping[str, Any]], channel_id: str) -> dict[str, Mapping[str, Any]]:
    """The images as their files record them, with the settings of the colour that was read under one ID: to compare them."""
    own = {source["field_id"]: source["measured_channel_id"] for source in sources if source.get("measured_channel_id")}
    return {fid: info if fid not in own or not (record := info.get("acquisition")) else
            {**info, "acquisition": {**record, "channels": {channel_id: (record.get("channels") or {}).get(own[fid]) or {}}}} for fid, info in infos.items()}


def stains_of_the_nuclei(sources: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """What the nuclei of each image were stained with, where the result reads the brightness of that stain and as far as it is known.
    DAPI and Hoechst show the same, but not equally bright."""
    names: list[str] = []
    found = {}
    for source in sources:
        if name := source.get("nuclear_stain"):
            found[source["field_id"]] = next((known for known in names if same_name(known, name, nuclear=False)), name)
            names.append(found[source["field_id"]])
    return found
