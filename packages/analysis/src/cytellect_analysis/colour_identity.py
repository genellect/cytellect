"""Which colour of a new field is which colour of the fields that are there already.

Every later step joins the images of a workspace by ``channel_id``: the role of the nuclear stain, the measures, the comparison,
the statistics. A mistake here would be silent. So an id follows what the files say about a colour (its name, its dye, its
wavelengths, or the part of the file's name that says it), in whatever order they hold their colours. Two that are known to be
different never share one. Only where a file says nothing does the order decide, between fields of as many colours, and the
reading of the field says so.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal

Matched = Literal["new", "name", "wavelength", "number", "position"]
Relation = Literal["name", "wavelength", "number", "different", "unknown"]

# Dyes and proteins as microscopes and researchers write them, and the one word for each.
STAINS: tuple[tuple[str, str], ...] = (
    (r"alexa(?: ?fluor)?[ -]?(\d{3})|\baf[ -]?(\d{3})\b|\ba(\d{3})\b", "alexa"), (r"\bcy(?:anine)?[ -]?(\d(?:\.\d)?)\b", "cy"),
    (r"\batto[ -]?(\d{3})", "atto"), (r"\bdylight[ -]?(\d{3})", "dylight"), (r"\bcf[ -]?(\d{3})\b", "cf"), (r"\bdraq[ -]?(\d)", "draq"),
    (r"dapi", "dapi"), (r"hoechst", "hoechst"), (r"\be?gfp\b", "gfp"), (r"\be?cfp\b", "cfp"), (r"\be?yfp\b", "yfp"), (r"\be?bfp\d?\b", "bfp"),
    (r"\bfitc", "fitc"), (r"\btritc", "tritc"), (r"\bte?x(?:as)?[ -]?red\b", "texasred"), (r"\bm[ -]?cherry\b", "mcherry"),
    (r"\b(?:t?d[ -]?)?tomato\b", "tomato"), (r"\bds[ -]?red\d?\b", "dsred"), (r"\b(?:tag|m)?rfp\b", "rfp"), (r"\bm[ -]?neon ?green\b", "mneongreen"),
    (r"\bvenus\b", "venus"), (r"\bphalloidin\b", "phalloidin"), (r"\bpropidium\b", "propidium"), (r"\brhodamine\b", "rhodamine"))
SHADE = re.compile(r"(?:red|green|blue|cyan|magenta|yellow|gr[ae]y|white|orange)\d*")
# The colour in which a stain is seen, and mostly shown: "Blue" is not Alexa Fluor 594. Of those beyond red nobody knows.
SEEN = {"blue": re.compile(r"dapi|hoechst|bfp|(?:alexa|atto|cf|dylight)(?:3\d\d|4[0-3]\d)"),
        "green": re.compile(r"gfp|fitc|cy2|mneongreen|(?:alexa|atto|cf|dylight)(?:48\d|5[0-2]\d)"),
        "red": re.compile(r"cy3(?:\.5)?|tritc|rhodamine|texasred|rfp|dsred|tomato|mcherry|propidium|(?:alexa|atto|cf|dylight)(?:5[4-9]\d|6[0-3]\d)")}
CAMERA = re.compile(r"camera|hamamatsu|orca|andor|zyla|ixon|coolsnap|photometrics|axiocam|dfc\d|retiga")
# What only counts, or names a part of the microscope: "CH1", "Ch2-T1", "w3", "Fluorescence".
COUNTS = re.compile(r"(?:ch(?:annel|an|s|a)?|c|w|t|tr|track|cam(?:era)?|pmt|hyd|sd|op|detector|d|img|image|fluo(?:rescence)?|mono|widefield|confocal|default"
                    r"|unknown|untitled|none|seq|ex|em|smc|sk|fk|fl|spinning|disk|live|raw|projection|\d+)+")


@lru_cache(maxsize=4096)
def stain_of(text: str | None) -> str | None:
    """The one word for the stain that a text names, or None when it names none or several."""
    plain = unicodedata.normalize("NFKC", text or "").casefold().replace("_", " ")
    found = {word + next((number for number in hit.groups() if number), "") for pattern, word in STAINS for hit in re.finditer(pattern, plain)}
    return found.pop() if len(found) == 1 else None


def _plain(text: str | None) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text or "").casefold())


@dataclass(frozen=True)
class Colour:
    """What is said about a colour: by its file, or by the name of the file."""
    name: str | None = None
    dye: str | None = None
    excitation_nm: float | None = None
    emission_nm: float | None = None
    transmitted: bool = False

    @property
    def stain(self) -> str | None:
        """What was stained or with what, in one word. A name that says neither is kept as it is: it still tells two apart."""
        for text in (self.dye, self.name):
            if word := stain_of(text):
                return word
        for text in (self.dye, self.name):
            if (word := _plain(text)) and not SHADE.fullmatch(word) and not COUNTS.fullmatch(word) and not CAMERA.search(word):
                return word
        return None

    @property
    def shade(self) -> str | None:
        """The colour in which it is only shown: one of an exported picture, or of a table of the microscope's software."""
        word = _plain(self.name)
        return word if SHADE.fullmatch(word) else None

    @property
    def count(self) -> str | None:
        word = _plain(self.name)
        return word if word and self.shade is None and (COUNTS.fullmatch(word) or CAMERA.search(word)) else None

    @property
    def silent(self) -> bool:
        return not (self.stain or self.shade or self.count or self.excitation_nm or self.emission_nm or self.transmitted)


def _light(one: Colour, other: Colour) -> Relation | None:
    """What the wavelengths say. A filter and a laser for one dye may differ by some nanometres."""
    pairs = [(a, b, near, far) for a, b, near, far in ((one.excitation_nm, other.excitation_nm, 10, 30), (one.emission_nm, other.emission_nm, 15, 40)) if a and b]
    if any(abs(a - b) > far for a, b, _, far in pairs):
        return "different"
    return "wavelength" if pairs and all(abs(a - b) <= near for a, b, near, _ in pairs) else None


def _seen_as(one: Colour, other: Colour) -> bool:
    """Whether a stain and a colour in which something is only shown do not fit each other."""
    seen = next((shade for shade, stains in SEEN.items() if one.stain and stains.fullmatch(one.stain)), None)
    return bool(seen and not other.stain and other.shade in SEEN and other.shade != seen)


def related(one: Colour, other: Colour) -> Relation:
    """Whether two colours are the same, and by what that is known."""
    if one.transmitted and other.transmitted:
        return "name"
    if one.stain and other.stain:
        return "name" if one.stain == other.stain and not one.transmitted and not other.transmitted else "different"
    if (one.transmitted and other.stain) or (other.transmitted and one.stain):
        return "different"
    if light := _light(one, other):
        return light
    if _seen_as(one, other) or _seen_as(other, one):
        return "different"
    if one.shade and other.shade:
        return "name" if one.shade == other.shade else "different"
    if one.count and other.count:
        if one.count == other.count:
            return "number"
        return "different" if re.sub(r"\d+", "", one.count) == re.sub(r"\d+", "", other.count) else "unknown"
    return "unknown"


@dataclass
class KnownColours:
    """The colours of the fields of a workspace, by their ids."""
    said: dict[str, list[Colour]] = field(default_factory=dict)  # of each id, once
    orders: list[tuple[str, ...]] = field(default_factory=list)  # the ids of the fields in the order of their files

    def copy(self) -> KnownColours:
        return KnownColours({name: list(said) for name, said in self.said.items()}, list(self.orders))

    def add(self, colours: Iterable[tuple[str, Colour]]) -> None:
        pairs = list(colours)
        for name, colour in pairs:
            if colour not in self.said.setdefault(name, []):
                self.said[name].append(colour)
        order = tuple(name for name, _ in pairs)
        if order not in self.orders:
            self.orders.append(order)

    def add_field(self, image_info: Mapping[str, Any]) -> None:
        """A field as it is saved, whichever way it came in."""
        read = {one["channel_id"]: one for one in (image_info.get("reading") or {}).get("colours", [])}
        pairs = []
        for channel in image_info.get("channels", []):
            name, more = channel["channel_id"], read.get(channel["channel_id"], {})
            label = channel.get("label") if channel.get("label") != name else None
            pairs.append((name, Colour(name=more.get("name") or label, dye=more.get("dye") or channel.get("stain"), excitation_nm=more.get("excitation_nm"),
                                       emission_nm=more.get("emission_nm"), transmitted=bool(more.get("transmitted")))))
        if pairs:
            self.add(pairs)

    def relation(self, colour: Colour, name: str) -> Relation:
        """What a colour is to all that is known of an id."""
        found = {related(colour, other) for other in self.said[name]}
        if "different" in found and "name" not in found:
            return "different"
        order: tuple[Relation, ...] = ("name", "wavelength", "number")
        return next((one for one in order if one in found), "unknown")

    def identify(self, colours: Sequence[Colour]) -> list[tuple[str, Matched]]:
        """The id of each colour of a new field, and how it was found. The field is then known, too."""
        found: dict[int, tuple[str, Matched]] = {}
        used = set[str]()

        def take(index: int, name: str, matched: Matched) -> None:
            found[index] = name, matched
            used.add(name)

        relations = {(index, name): self.relation(colour, name) for index, colour in enumerate(colours) for name in self.said}
        levels: tuple[Matched, ...] = ("name", "wavelength", "number")
        for level in levels:
            for index in range(len(colours)):
                match = next((name for name in self.said if index not in found and name not in used and relations[index, name] == level), None)
                if match is not None:
                    take(index, match, level)
        # Only an order in which the colours that are known stand where they stand here.
        order = next((order for order in self.orders if len(order) == len(colours) and all(order[index] == name for index, (name, _) in found.items())), ())
        for index, name in enumerate(order):
            if index not in found and name not in used and relations[index, name] == "unknown":
                take(index, name, "position")
        taken = {name.casefold() for name in self.said}
        for index, colour in enumerate(colours):
            if index in found:
                continue
            number_ = colour.count if colour.count and re.search(r"\d", colour.count) and len(colour.count) < 9 else ""
            base = "transmitted" if colour.transmitted and not stain_of(colour.name) else colour.stain or colour.shade or number_
            base = re.sub(r"[^a-z0-9]+", "-", f"c{base}" if base.isdigit() else base).strip("-")[:40] or f"c{index + 1}"
            name, number = base, 1
            while name.casefold() in taken:
                number += 1
                name = f"{base}-{number}"
            taken.add(name.casefold())
            take(index, name, "new")
        result = [found[index] for index in range(len(colours))]
        self.add((name, colour) for (name, _), colour in zip(result, colours, strict=True))
        return result
