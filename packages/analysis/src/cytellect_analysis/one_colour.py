"""Which colours of several images are one: the only place where this is decided (docs/methods.md, "One colour of many images").

Images of several days name and number their colours differently. Every colour of every image belongs to exactly one class here, so the
answer is the same in whatever order the images are read and whatever their IDs are. Two colours are never compared with each other:
likeness between pairs is not transitive ("Green" is like GFP and like Alexa 488), and a result that is put together from pairs changes
with their order.

A result asks for a channel ID and gets the class that the ID stands for, and the ID that this class has in every image. Every table and
every saved row keeps the ID of its own image. (The IDs themselves are given when files are read in, by colour_identity.py.)
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from typing import Any

from .colour_identity import DNA, LINE, SEEN, SHADE, name_in, plain, words_of
from .older_results import said_now

BY_NAME = "--"  # between a channel ID and what tells a colour by its name
READ, GATED = "colours_read", "gate_scope"  # what a report carries while a result is calculated from it
# Two names of one target, as far as the screens know them (grouping.ts), and what is written beside a target.
SYNONYMS = {"nucleolin": "ncl", "c23": "ncl", "b23": "npm1", "nucleophosmin": "npm1", "fibrillarin": "fbl", "ubtf": "ubf"}
BESIDE = re.compile(r"\s*(?:一次|二次|[12]次)?(?:抗体|染色)$|\b(?:ab|antibody)\b")


@dataclass(frozen=True)
class Name:
    """What a name says: what was stained, and its dye, as exactly as somebody wrote it."""
    target: str = ""
    dyes: frozenset[str] = frozenset()
    lines: frozenset[str] = frozenset()  # 488: a laser line, or the dye that is named after it
    shade: str = ""
    text: str = ""  # of a name that says nothing of this

    @property
    def parts(self) -> int:
        return 4 * bool(self.target) + (2 if self.dyes else bool(self.lines))

    def part_of(self, other: Name) -> bool:
        """Whether the other name says all of this and more."""
        if self.text or other.text or self.parts >= other.parts or self.target and self.target != other.target:
            return False
        numbers = other.lines | {number for dye in other.dyes for number in LINE.findall(dye)}
        if self.dyes:
            return self.dyes <= other.dyes or not other.dyes and any(set(LINE.findall(dye)) & numbers for dye in self.dyes)
        return self.lines <= numbers and (not self.shade or self.shade == other.shade or self.shade == other.seen)

    @cached_property
    def seen(self) -> str:
        """The colour in which it is seen."""
        dyes = self.dyes or {f"alexa{line}" for line in self.lines}
        return next((shade for shade, stains in SEEN.items() if any(map(stains.fullmatch, sorted(dyes)))), "")


@lru_cache(maxsize=4096)
def name_of(text: str) -> Name:
    word = plain(text)
    if SHADE.fullmatch(word):
        return Name(shade=word)
    bare = BESIDE.sub(" ", re.sub(r"(\d)\s*nm\b", r"\1", unicodedata.normalize("NFKC", text).casefold().replace("_", " "))).strip()
    words = words_of(bare)
    target = SYNONYMS.get(words.name, words.name)
    lines = frozenset() if words.dyes else frozenset(re.findall(r"(?<!\d)[3-8]\d\d(?!\d)", bare))
    if LINE.fullmatch(target):
        target = ""
    if words.dyes and words.dyes <= DNA:
        target = ""
    found = Name(target, words.dyes, lines)
    return found if found.parts else Name(text=word or text.strip())


@dataclass(frozen=True)
class Image:
    """An image as far as its colours are told apart: in the order of the screen."""
    id: str
    channels: Sequence[Mapping[str, Any]]
    nuclear: str | None = None  # the channel that shows its nuclei
    mode: str = "native"
    left_out: bool = False


@dataclass
class Colour:
    """One colour of an analysis: the ID that it has in every image that holds it."""
    nuclear: bool
    ids: dict[str, str] = field(default_factory=dict)
    channels: list[Mapping[str, Any]] = field(default_factory=list)
    said: Name | None = None  # its name, where that alone makes it one colour

    def asked_by(self, channel_id: str) -> str | None:
        """The ID that stands for this colour alone, where several colours have one channel ID."""
        if self.said is None:
            return None
        parts = (self.said.target, *sorted(self.said.dyes), *sorted(self.said.lines), self.said.shade, self.said.text)
        return f"{channel_id[:60]}{BY_NAME}{hashlib.sha256(chr(0).join(parts).encode()).hexdigest()[:10]}"

    @property
    def name(self) -> str | None:
        """How it is called, as most of its images write it; None where nobody names it."""
        return _most(name for channel in self.channels if (name := name_in(channel)) is not None)


def _most(names: Iterable[str]) -> str | None:
    counts = Counter(names)
    return min(counts, key=lambda name: (-counts[name], name)) if counts else None


class _Names:
    """The classes of the names of an analysis. A part of a name goes with the one whole name that it can belong to."""

    def __init__(self, images: Iterable[Iterable[Name]]):
        self.images = [[*names] for names in images]
        self.known = {name for names in self.images for name in names}
        self.alone: set[Name] = set()
        # Two colours of one image are two: what would make them one is no part of the other.
        while clash := {name for names in self.images for name in names if self.of(name) != name and Counter(map(self.of, names))[self.of(name)] > 1}:
            self.alone |= clash

    def of(self, name: Name) -> Name:
        if name in self.alone:
            return name
        whole = self._whole(name)
        return next(iter(whole)) if len(whole) == 1 else name

    def _whole(self, name: Name) -> set[Name]:
        more = {other for other in self.known if name.part_of(other)}
        return set().union(*map(self._whole, more)) if more else {name}


def _nuclear(image: Image) -> str | None:
    """Without a recorded role the one stain of DNA shows the nuclei."""
    if image.nuclear is not None:
        return image.nuclear if any(channel["channel_id"] == image.nuclear for channel in image.channels) else None
    stained = [channel["channel_id"] for channel in image.channels if (name := name_in(channel)) and (own := name_of(name)).dyes and own.dyes <= DNA]
    return stained[0] if len(stained) == 1 else None


def channels_of(info: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The channels of an image, each with the stain in the name of its file where that names none of them (ColourRead.of_file)."""
    files = {one["channel_id"]: one["of_file"] for one in (info.get("reading") or {}).get("colours") or () if one.get("of_file")}
    return [{**channel, "of_file": files[channel["channel_id"]]} if channel["channel_id"] in files else channel for channel in info.get("channels") or ()]


def _told_apart_by(channel: Mapping[str, Any]) -> str | None:
    """Its name, or else the stain in the name of its file, which has several colours: it names none of them, and still another file whose
    name has another stain holds other colours (colour_identity.py)."""
    return (None if channel.get("stain") else channel.get("of_file")) or name_in(channel)


def colours_of(images: Sequence[Image]) -> list[Colour]:
    """The colours of an analysis, in the order in which the screen shows them first."""
    shown = {image.id: _nuclear(image) for image in images}
    names = {image.id: {channel["channel_id"]: name_of(said) for channel in image.channels
                        if channel["channel_id"] != shown[image.id] and (said := _told_apart_by(channel)) is not None} for image in images}
    kept = [image for image in images if not image.left_out] or [*images]
    classes = _Names(names[image.id].values() for image in kept)

    def places(image: Image) -> Any:
        return image.mode, len(image.channels), shown[image.id]
    # What the names say of a place: those of the colours that have it in images that were taken alike.
    own = {image.id: {cid: classes.of(name) for cid, name in names[image.id].items()} for image in images}
    twice = {name for image in kept for name, count in Counter(own[image.id].values()).items() if count > 1}
    there, taken, spots = (defaultdict[Any, set[Any]](set) for _ in range(3))
    for image in kept:
        for channel in image.channels:
            if (cid := channel["channel_id"]) != shown[image.id]:
                if cid in own[image.id]:
                    there[places(image), cid].add(own[image.id][cid])
                    spots[places(image), own[image.id][cid]].add(cid)
                else:
                    taken[places(image), cid] |= {*own[image.id].values()}

    found: dict[Any, Colour] = {}
    for image in images:
        double = twice | {name for name, count in Counter(own[image.id].values()).items() if count > 1}
        for channel in image.channels:
            cid = channel["channel_id"]
            place = places(image), cid
            name = own[image.id].get(cid)
            if name is None and len(there[place]) == 1 and not there[place] & (taken[place] | double | {*own[image.id].values()}):
                name = next((one for one in there[place] if len(spots[places(image), one]) == 1), name)
            key = "nuclei" if cid == shown[image.id] else (name, place) if name is None or name in double else name
            colour = found.setdefault(key, Colour(key == "nuclei", said=key if isinstance(key, Name) else None))
            colour.ids[image.id] = cid
            colour.channels.append(channel)
    return [*found.values()]


def common_nuclear(images: Iterable[Image]) -> str | None:
    """The channel that shows the nuclei in most of the images; of equal numbers the first one."""
    images = [*images]
    kept = [image for image in images if not image.left_out] or images
    counts = Counter(image.nuclear for image in kept if image.nuclear is not None)
    return max(counts, key=counts.__getitem__) if counts else None


def asked_for(colours: Sequence[Colour], images: Sequence[Image], channel_id: str, common: str | None) -> Colour | None:
    """The colour that a channel ID stands for in an analysis whose nuclei most images show in the channel ``common``."""
    left_out = {image.id for image in images if image.left_out} if any(not image.left_out for image in images) else set()

    def under(colour: Colour) -> int:
        return sum(own == channel_id and fid not in left_out for fid, own in colour.ids.items())
    holding = [colour for colour in colours if channel_id in colour.ids.values()]
    if not holding:
        return next((colour for colour in colours if any(colour.asked_by(own) == channel_id for own in colour.ids.values())), None)
    if common is not None:  # (The first one of the greatest is taken.)
        holding.sort(key=lambda colour: colour.nuclear != (channel_id == common))
        holding = [colour for colour in holding if colour.nuclear == holding[0].nuclear]
    return max(holding, key=under, default=None)


def known_id(channel_id: str, channels: Iterable[Mapping[str, Any]]) -> bool:
    """Whether an ID can stand for one of these channels, by itself or with a name."""
    return any(channel_id == own or channel_id.startswith(f"{own[:60]}{BY_NAME}") for own in (channel.get("channel_id") or "" for channel in channels))


def offered(images: Sequence[Image]) -> list[tuple[str, Colour]]:
    """The colours that can be asked for, each with an ID that stands for it: the list of stains."""
    colours, common = colours_of(images), common_nuclear(images)
    found = []
    for colour in colours:
        ids = Counter(colour.ids.values())
        own = next((cid for cid, _ in ids.most_common() if asked_for(colours, images, cid, common) is colour), None) or colour.asked_by(ids.most_common(1)[0][0])
        if own is not None:
            found.append((own, colour))
    return found


# --- a saved analysis ---

def nuclear_channel(recipe: Mapping[str, Any] | None) -> str | None:
    """The channel that shows the nuclei in the images of an analysis, but for those that ``nuclear_channels`` names."""
    recipe = recipe or {}
    return recipe.get("defining_channel_id") if recipe.get("source") == "stardist_nuclear" else recipe.get("nuclear_channel_id")


def nuclei_in(report: Mapping[str, Any], field_id: str) -> str | None:
    """The channel that shows the nuclei of this image."""
    return (report.get("nuclear_channels") or {}).get(field_id, nuclear_channel(report.get("recipe")))


def on_the_screen(order: Sequence[str], snapshot: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The images in the order in which the screen shows them; those that it does not know by their names."""
    place = {fid: index for index, fid in enumerate(order)}

    def key(fid: str) -> Any:
        name = str(snapshot[fid].get("display_name") or "")
        return place.get(fid, len(place)), [(part.isdigit(), int(part) if part.isdigit() else 0, part) for part in re.split(r"([0-9]+)", name)], fid
    return sorted(snapshot, key=key)


def _images(report: Mapping[str, Any], snapshot: Mapping[str, Mapping[str, Any]] | None) -> list[Image]:
    left_out = {item["field_id"] for item in report.get("exclusions") or () if item.get("region_id") is None}
    if snapshot is None:
        snapshot = {fid: {"image_info": {"channels": [item["channel"] for item in table["channel_provenance"]]}} for fid, table in report["field_tables"].items()}
    infos = {fid: snapshot[fid].get("image_info") or {} for fid in on_the_screen(report.get("image_order") or (), snapshot)}
    return [Image(fid, channels_of(info), nuclei_in(report, fid), info.get("input_mode", "native"), fid in left_out) for fid, info in infos.items()]


@dataclass(frozen=True)
class Read:
    """What a channel ID that a result asks for is in every image."""
    ids: Mapping[str, str | None]  # of every image; None where it does not have the colour
    nuclear: bool = False
    others: Sequence[tuple[tuple[str | None, bool], list[str]]] = ()  # what the images without it have in its place: its name, else whether a colour of theirs has no name and could be it


def _read(report: Mapping[str, Any], snapshot: Mapping[str, Mapping[str, Any]] | None, channel_id: str) -> Read:
    common = nuclear_channel(report.get("recipe"))
    if not said_now():
        return Read(dict.fromkeys(report["field_tables"] if snapshot is None else snapshot, channel_id), channel_id == common)
    images = _images(report, snapshot)
    colours = colours_of(images)
    colour = asked_for(colours, images, channel_id, common)
    if colour is None:
        return Read({image.id: None for image in images})
    others = defaultdict[Any, list[str]](list)
    under = {channel_id} if channel_id in colour.ids.values() else {*colour.ids.values()}
    for image in images:
        if image.id not in colour.ids:
            instead = next((other for other in colours if not other.nuclear and other.ids.get(image.id) in under), None)
            called = instead.name if instead else None
            unnamed = called is None and not colour.nuclear and any(other.name is None and not other.nuclear and image.id in other.ids for other in colours)
            others[called, unnamed].append(image.id)
    return Read({image.id: colour.ids.get(image.id) for image in images}, colour.nuclear, [*others.items()])


def read_in(report: Mapping[str, Any], channel_id: str | None, snapshot: Mapping[str, Mapping[str, Any]] | None) -> Read:
    """What a channel ID stands for in the images of a report: as it was decided for the whole analysis, where a result is calculated.
    ``snapshot``: the records of the images. Without them (None) only the results speak, which do not hold the names of the files."""
    if channel_id is None:
        return Read({})
    return (report.get(READ) or {}).get(channel_id) or _read(report, snapshot, channel_id)


def ids_of(report: Mapping[str, Any], channel_id: str | None, snapshot: Mapping[str, Mapping[str, Any]] | None) -> dict[str, str | None]:
    """The ID that a colour has in every image; None where the image does not have it."""
    found = dict(read_in(report, channel_id, snapshot).ids)
    return found if channel_id is not None else dict.fromkeys(report.get("field_tables") or snapshot or ())


def measured_ids(report: Mapping[str, Any], channel_id: str, snapshot: Mapping[str, Mapping[str, Any]] | None) -> dict[str, str]:
    """The same of the images of a result, which all have the colour."""
    return {fid: own for fid, own in ids_of(report, channel_id, snapshot).items() if own is not None}


def provenance_of(source: Mapping[str, Any], channel_id: str | None) -> dict[str, Any] | None:
    """What a source field of a result records about the colour that was read (``measured_channel_id``: where it has another ID there)."""
    own = source.get("measured_channel_id") or channel_id
    return next((item for item in source.get("channel_provenance") or () if item["channel"]["channel_id"] == own), None)


def gate_channel(selection: Any) -> str | None:
    """The channel by which a selection decides which nuclei count."""
    for name in ("gfp_gate", "channel_gate", "positivity"):
        if (gate := getattr(selection, name, None)) is not None:
            return getattr(gate, "channel_id", None) or getattr(gate, "gfp_channel_id", None)
    return None


def of_one_colour(report: Mapping[str, Any], config: Mapping[str, Any], selections: Iterable[Any]) -> tuple[Mapping[str, Any], Mapping[str, Any], list[dict[str, Any]]]:
    """The analysis as if it had only the images whose colours these selections read, and what the others have in their place. Who counts by
    a gate is decided in all images that have the colour of the gate (``GATED``)."""
    snapshot = config.get("field_snapshot") or {}
    selections = [*selections]
    gates = [*dict.fromkeys(own for one in selections if (own := gate_channel(one)))]
    channels = [*dict.fromkeys([*(own for one in selections if (own := getattr(one, "channel_id", None))), *gates])]
    read = {channel_id: _read(report, snapshot, channel_id) for channel_id in channels}
    found, gone = list[dict[str, Any]](), set[str]()
    for channel_id, one in read.items():
        for (stain, unnamed), fields in one.others if len(one.ids) > sum(len(fields) for _, fields in one.others) else ():
            if fields := [fid for fid in sorted(fields) if fid not in gone]:
                found.append({"channel_id": channel_id, "stain": stain, **({"unnamed": True} if unnamed else {}), "field_ids": fields})
                gone.update(fields)
    found.sort(key=lambda item: (channels.index(item["channel_id"]), item["stain"] is not None, item["stain"] or "", "unnamed" in item))
    report = {**report, READ: read}
    if not found:
        return report, config, []
    held, held_config = without(gone, report, config)
    by_gate = {fid for channel_id in gates for fid, there in read[channel_id].ids.items() if there is None}
    if gates and gone != by_gate:
        held = {**held, GATED: without(by_gate, report, config)}
    return held, held_config, found


def without(gone: set[str], report: Mapping[str, Any], config: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """An analysis as if it had never held these fields."""
    def kept(value: Any) -> Any:
        if isinstance(value, Mapping):
            return {fid: own for fid, own in value.items() if fid not in gone}
        return [item for item in value if (item["field_id"] if isinstance(item, Mapping) else item) not in gone]
    parts = ("field_tables", "field_masks", "field_outcomes", "field_failures", "excluded_failed_fields", "exclusions", "nuclear_channels", "image_order")
    more = ("field_ids", "field_snapshot", "exclusions", "cohort_sources", "nuclear_scales", "nuclear_roles", "nuclear_channels", "image_order")
    return ({**report, **{name: kept(report[name]) for name in parts if report.get(name)}},
            {**config, **{name: kept(config[name]) for name in more if config.get(name)}})


def of_fields(values: Mapping[Any, Any] | None, snapshot: Mapping[str, Any]) -> dict[Any, Any] | None:
    """What was read for every field, for these fields only."""
    return None if values is None else {fid: own for fid, own in values.items() if fid in snapshot}


def of_all(channels: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The colour of several images as a result names it: with every stain that they have, "DAPI or Hoechst"."""
    all_ = [*channels]
    if not said_now():
        return dict(all_[0])
    written = defaultdict[str, list[str]](list)
    for channel in all_:
        if channel.get("stain"):
            written[channel["stain"].casefold()].append(channel["stain"])
    names = sorted((_most(own) or "" for own in written.values()), key=str.casefold)
    first = min(all_, key=lambda channel: ((channel.get("stain") or "") != (names[0] if names else ""), name_in(channel) is None, str(channel.get("label") or ""), channel["channel_id"]))
    return dict(first) if len(names) < 2 else {**first, "stain": " or ".join(names)[:120], "label": " or ".join(names)[:120]}


def colour_read(sources: Iterable[Mapping[str, Any]], channel_id: str | None) -> dict[str, Any] | None:
    """The colour that was read in all of these fields, as a result names it."""
    found = [read["channel"] for source in sources if channel_id is not None and (read := provenance_of(source, channel_id)) is not None]
    return {**of_all(found), "channel_id": channel_id} if found else None


def under_one_id(infos: Mapping[str, Mapping[str, Any]], sources: Iterable[Mapping[str, Any]], channel_id: str) -> dict[str, Mapping[str, Any]]:
    """The images as their files record them, with the settings of the colour that was read under one ID: to compare them."""
    own = {source["field_id"]: source["measured_channel_id"] for source in sources if source.get("measured_channel_id")}

    def renamed(info: Mapping[str, Any], cid: str) -> dict[str, Any]:
        found = {name: {channel_id: values[cid]} if cid in (values := info[name]) else {} for name in ("recorded_bits", "value_ranges", "plane_types") if info.get(name)}
        if record := info.get("acquisition"):
            found["acquisition"] = {**record, "channels": {channel_id: (record.get("channels") or {}).get(cid) or {}}}
        return {**info, **found}
    return {fid: renamed(info, own[fid]) if fid in own else info for fid, info in infos.items()}


def stain_of_the_nuclei(read: Read, channel: Mapping[str, Any]) -> dict[str, str]:
    """For the record of an image whose brightness of the nuclear stain is read: what that stain is. Older results do not say it."""
    return {"nuclear_stain": name} if read.nuclear and said_now() and (name := name_in(channel)) else {}


def stains_of_the_nuclei(sources: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """What the nuclei of each image were stained with, where the result reads the brightness of that stain and as far as it is known.
    DAPI and Hoechst show the same, but not equally bright."""
    own = {source["field_id"]: name_of(source["nuclear_stain"]) for source in sources if source.get("nuclear_stain")}
    classes = _Names([name] for name in own.values())
    said = {fid: classes.of(name) for fid, name in own.items()}
    return {fid: "+".join((name.target, *sorted(name.dyes), *sorted(name.lines), name.shade, name.text)) for fid, name in said.items()}
