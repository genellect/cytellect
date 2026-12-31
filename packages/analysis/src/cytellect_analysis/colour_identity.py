"""Which colour of a new field is which colour of the fields that are there already.

Every later step joins the images of a workspace by ``channel_id``: the role of the nuclear stain, the measures, the comparison,
the statistics. A mistake here would be silent. So an id follows what the files say about a colour (its name, its dye, its
wavelengths, or the part of the file's name that says it), in whatever order they hold their colours. A colour is called only
what is recorded for it, and two recorded names that differ never share an id, but for the stains of the nuclei: DAPI in one
image and Hoechst in another one show the same (each keeps its name). What the researcher said of a colour counts as its name. A colour that only has the shade in which it is shown
("Green") goes with the one that is shown in the same shade, and the reading says so; those of a picture on a bright ground go only
with others of such pictures. Recorded wavelengths decide before the order. Only
between colours that no file names does the order decide, in fields of as many colours, and the reading of the field says so. One
colour alone has no order: without a record it goes with the others that have none.

What a colour is called and which colour it is are two questions. A stain in the name of a file with several colours names none of them,
but it tells such files apart: unnamed colours of two of them go together, by their order, only when both files name the same (``called``).
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any, Literal

Matched = Literal["new", "apart", "name", "nuclear", "shade", "wavelength", "number", "position"]
Relation = Literal["name", "word", "nuclear", "shade", "wavelength", "number", "different", "unknown"]

# Dyes and proteins as microscopes and researchers write them, and the one word for each.
STAINS: tuple[tuple[str, str], ...] = (
    (r"alexa(?: ?fluor)?[ -]?(\d{3})|\baf[ -]?(\d{3})\b|\ba(\d{3})\b", "alexa"), (r"\bcy(?:anine)?[ -]?(\d(?:\.\d)?)\b", "cy"),
    (r"\batto[ -]?(\d{3})", "atto"), (r"\bdylight[ -]?(\d{3})", "dylight"), (r"\bcf[ -]?(\d{3})\b", "cf"), (r"\bdraq[ -]?(\d)", "draq"),
    (r"dapi", "dapi"), (r"hoechst|ヘキスト|\bh ?3?3(?:342|258)\b", "hoechst"), (r"\be?gfp\b", "gfp"), (r"\be?cfp\b", "cfp"), (r"\be?yfp\b", "yfp"), (r"\be?bfp\d?\b", "bfp"),
    (r"\bfitc", "fitc"), (r"\btritc", "tritc"), (r"\bte?x(?:as)?[ -]?red\b", "texasred"), (r"\bm[ -]?cherry\b", "mcherry"),
    (r"\b(?:t?d[ -]?)?tomato\b", "tomato"), (r"\bds[ -]?red\d?\b", "dsred"), (r"\b(?:tag|m)?rfp\b", "rfp"), (r"\bm[ -]?neon ?green\b", "mneongreen"),
    (r"\bvenus\b", "venus"), (r"\bphalloidin\b", "phalloidin"), (r"\bpropidium\b", "propidium"), (r"\brhodamine\b", "rhodamine"))
DNA = frozenset({"dapi", "hoechst", "draq5", "draq7"})  # that stain nothing else: "DAPI (old)" is DAPI
SHADE = re.compile(r"(?:red|green|blue|cyan|magenta|yellow|gr[ae]y|white|orange|rainbow|glow)\d*")
# The colour in which a stain is seen, and mostly shown: "Blue" is not Alexa Fluor 594. Of those beyond red nobody knows.
SEEN = {"blue": re.compile(r"dapi|hoechst|bfp|(?:alexa|atto|cf|dylight)(?:3\d\d|4[0-3]\d)"),
        "green": re.compile(r"gfp|fitc|cy2|mneongreen|(?:alexa|atto|cf|dylight)(?:48\d|5[0-2]\d)"),
        "red": re.compile(r"cy3(?:\.5)?|tritc|rhodamine|texasred|rfp|dsred|tomato|mcherry|propidium|(?:alexa|atto|cf|dylight)(?:5[4-9]\d|6[0-3]\d)")}
CAMERA = re.compile(r"camera|hamamatsu|orca|andor|zyla|ixon|coolsnap|photometrics|axiocam|dfc\d|retiga")
# Whole words that only count, or name a part of the microscope: "CH1", "ChS2", "OP4CH", "Cam1", "ch1sk1fk1fl1", "50um". No word is
# one of them for its end: CD8, SMC3 and WT1 are names.
PART = re.compile(r"(?:ch|chs|cha|chan|channel|track|tr|cam|camera|pmt|hyd|sd|det|detector|fl|fluo|fluorescence|seq|series|img|image|mono|widefield|wf"
                  r"|confocal|conf|default|unknown|untitled|none|spinning|disk|raw|projection|sim|sted|ex|em)\d*|op\d+ch|(?:ch\d+)?(?:sk\d+)?(?:fk\d+)?(?:fl\d+)?"
                  r"|t|[23]d|\d+(?:nm|ms|um|x)|[3-8]\d\d")
# Of these, what says how an image was taken, and not with which detector: exposure, magnification, a size, the light, "3D". It can differ
# between two images of one colour; the light is compared as it is recorded (_light).
TAKEN_WITH = re.compile(r"\d+(?:nm|ms|um|x)|[3-8]\d\d|(?:ex|em)\d+|[23]d")
# Words that count in one file and name in another one: "C3" beside "C1" and "C2" is a number, beside "DAPI" a protein; "Live" is a
# way to look at a sample, or a stain beside "Dead". They are names where another colour of the file has one.
EITHER = re.compile(r"[cwtd]\d+|live")
# How dyes are sold and written about.
ABOUT = frozenset("dye labeled labelled antibody conjugate conjugated oligonucleotide h2o bound dsdna stain staining anti filter cube narrow wide lp bp".split())


@dataclass(frozen=True)
class Words:
    """What a text says of a colour."""
    dyes: frozenset[str]  # each in one word
    name: str  # the rest: what the dye was bound to, or a name that stands for itself
    count: str  # the whole of it, when it only counts


@lru_cache(maxsize=4096)
def words_of(text: str | None) -> Words:
    rest = unicodedata.normalize("NFKC", text or "").casefold().replace("_", " ")
    dyes = set[str]()
    for pattern, word in STAINS:
        dyes |= {word + next((number for number in hit.groups() if number), "") for hit in re.finditer(pattern, rest)}
        rest = re.sub(pattern, " ", rest)
    words = re.findall(r"[^\W_]+", rest)
    if (dyes or len(words) > 1) and re.fullmatch(r"t\d+", words[-1] if words else ""):  # the track of a Zeiss microscope: "EGFP-T2"
        words.pop()
    if dyes:
        words = [word for word in words if word not in ABOUT and not CAMERA.search(word)]
    elif CAMERA.search("".join(words)):
        words = []
    named = [word for word in words if not PART.fullmatch(word)]
    if len(dyes) == 1 and dyes <= DNA or all(word.isdigit() or word in ABOUT for word in named):
        named = []
    return Words(frozenset(dyes), "".join(word for word in named if word not in ABOUT), "" if dyes or named else plain(text))


def stain_of(text: str | None) -> str | None:
    """The one word for the stain that a text names, or None when it names none or several."""
    dyes = words_of(text).dyes
    return next(iter(dyes)) if len(dyes) == 1 else None


def marker_of(stain: str | None) -> str:
    """What a stain shows, without the dye that a record writes behind it: "CD8 (Opal 520)" is CD8. As markerOf in nucleolar-definition.ts."""
    return re.sub(r"\s*\([^()]*\)\s*$", "", stain or "").strip().casefold()


def plain(text: str | None) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text or "").casefold())


@dataclass(frozen=True)
class Colour:
    """What is said about a colour: by its file, or by the name of the file."""
    name: str | None = None
    dye: str | None = None
    excitation_nm: float | None = None
    emission_nm: float | None = None
    transmitted: bool = False
    among_names: bool = False  # whether another colour of the file has a name (together)
    nuclear: bool = False  # the researcher said that it shows the nuclei
    given: bool = False  # by the researcher, and by no file
    bright: bool = False  # a part of a picture on a bright ground (DAB, H&E, a photograph): its red is no light of a dye
    # The stain in the name of its file, of which nobody knows whether it is that of this colour, with the name that the file itself gives
    # it: "GFP", "DAPI Red". Before 2026-12-30 such colours were called so.
    called: str | None = None
    among: int = 0  # how many colours its file has (together)

    def _named(self, text: str | None) -> tuple[frozenset[str], str]:
        words = words_of(text)
        only_counts = SHADE.fullmatch(words.name) or not self.among_names and not words.dyes and EITHER.fullmatch(words.name)
        return words.dyes, "" if only_counts else words.name

    @property
    def stain(self) -> str | None:
        """What was stained and with what, in one word: "alexa488", "npm1", "alexa488+npm1". Two names that differ give two words, also
        when one may be a short form of the other: that one stain has two ids is seen at once, that two have one is not."""
        (dyes, bound), (others, name) = self._named(self.dye), self._named(self.name)
        if not dyes and not bound:
            dyes, bound = others, name
        elif name and name != bound and not dyes <= DNA:
            bound = f"{bound}+{name}" if bound else name
        return "+".join(filter(None, (*sorted(dyes), bound))) or None

    @property
    def shade(self) -> str | None:
        """The colour in which it is only shown: one of an exported picture, or of a table of the microscope's software."""
        word = plain(self.name)
        return word if SHADE.fullmatch(word) else None

    @property
    def count(self) -> str | None:
        """What tells a colour without a name from the others of its file: "ch1", "cam2"."""
        words = words_of(self.name)
        return words.count or (words.name if words.name and self.stain is None and self.shade is None else None) or None

    @property
    def nameless(self) -> bool:
        """Whether nobody says what it is. A number of the detector is no name."""
        return not (self.stain or self.shade or self.transmitted)

    @property
    def only_called(self) -> bool:
        return bool(self.called) and not self.stain

    @property
    def silent(self) -> bool:
        return self.nameless and not (self.count or self.excitation_nm or self.emission_nm)


def together(colours: Sequence[Colour]) -> list[Colour]:
    """The colours of one file, which are looked at together: where one has a name, "C3" and "Live" beside it are names, too."""
    names = any(colour.stain for colour in colours)
    return [replace(colour, among_names=names, among=len(colours)) for colour in colours]


def _same_word(one: Colour, other: Colour) -> bool:
    return bool(one.called and other.called) and related(Colour(one.called), Colour(other.called)) in ("name", "shade")


def _called_alike(one: Colour, other: Colour) -> bool:
    """Whether the names of their files say the same stain, and nothing that the files themselves say speaks against it: as many colours, no
    other light, no other number of a detector and no other shade."""
    if not one.called or not other.called or one.among != other.among or _light(one, other) == "different":
        return False
    first, second = ({word for word in re.findall(r"[^\W_]+", colour.called.casefold())
                      if SHADE.fullmatch(word) or PART.fullmatch(word) and re.search(r"\d", word) and not TAKEN_WITH.fullmatch(word)}
                     for colour in (one, other) if colour.called)
    return (not first or not second or first == second) and _same_word(one, other)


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


def _shows_nuclei(colour: Colour) -> bool:
    return not colour.transmitted and (colour.stain in DNA or colour.nuclear)


def related(one: Colour, other: Colour) -> Relation:
    """Whether two colours are the same, and by what that is known."""
    if one.bright != other.bright:
        return "different"
    if _called_alike(one, other):
        return "word"
    if one.transmitted and other.transmitted:
        return "name"
    if (one.only_called or other.only_called) and not one.given and not other.given:
        return _light(one, other) or "different"  # the names of their files differ, or only one has a name
    if _shows_nuclei(one) and _shows_nuclei(other) and one.stain != other.stain:
        return "nuclear"
    if one.stain and other.stain:
        return "name" if one.stain == other.stain and not one.transmitted and not other.transmitted else "different"
    if (one.transmitted and other.stain) or (other.transmitted and one.stain):
        return "different"
    if light := _light(one, other):
        return light
    if _seen_as(one, other) or _seen_as(other, one):
        return "different"
    if one.shade and other.shade:
        return "shade" if one.shade == other.shade else "different"
    if one.count and other.count:
        if one.count == other.count:
            return "number"
        return "different" if re.sub(r"\d+", "", one.count) == re.sub(r"\d+", "", other.count) else "unknown"
    return "unknown"


def _called_before(image_info: Mapping[str, Any], read: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """The colours of a field that was read before 2026-12-30 which have their names from that of a file with several colours."""
    reading, channels = image_info.get("reading") or {}, image_info.get("channels", [])
    named = {one["channel_id"]: read[one["channel_id"]].get("name") or "" for one in channels if one.get("identity_source") == "filename" and one["channel_id"] in read}
    # Of several files each names its own colours. Several of one name are of one file.
    of_one = reading.get("files", len(reading.get("sources", ()))) == 1 or len(named) > 1 and len({*named.values()}) == 1
    if len(read) < 2 or not of_one or any(read[name].get("dye") for name in named) or any(one.get("of_file") for one in read.values()):
        return {}
    return {name: said for name, said in named.items() if Colour(said).stain or Colour(said).shade}


@dataclass
class KnownColours:
    """The colours of the fields of a workspace, by their ids."""
    said: dict[str, list[Colour]] = field(default_factory=dict)  # of each id, once
    orders: list[tuple[str, ...]] = field(default_factory=list)  # the ids of the fields in the order of their files

    def copy(self) -> KnownColours:
        return KnownColours({name: list(said) for name, said in self.said.items()}, list(self.orders))

    def add(self, colours: Iterable[tuple[str, Colour]]) -> None:
        names, said = zip(*colours, strict=True)
        pairs = list(zip(names, together(said), strict=True))
        for name, colour in pairs:
            if colour not in self.said.setdefault(name, []):
                self.said[name].append(colour)
        order = tuple(name for name, _ in pairs)
        if order not in self.orders:
            self.orders.append(order)

    def add_field(self, image_info: Mapping[str, Any]) -> None:
        """A field as it is saved, whichever way it came in."""
        reading = image_info.get("reading") or {}
        read, bright = {one["channel_id"]: one for one in reading.get("colours", [])}, bool(reading.get("bright_ground"))
        before = _called_before(image_info, read)
        pairs, more_said = [], list[tuple[str, Colour]]()
        for channel in image_info.get("channels", []):
            name = channel["channel_id"]
            given = (image_info.get("given") or {}).get(name) or {}  # what the researcher said of it
            if given.get("stain") or given.get("role") == "nuclear":
                more_said.append((name, Colour(given.get("stain"), nuclear=given.get("role") == "nuclear", given=True, bright=bright)))
            if more := read.get(name):
                pairs.append((name, Colour(None if name in before else more.get("name"), more.get("dye"), more.get("excitation_nm"), more.get("emission_nm"),
                                           bool(more.get("transmitted")), bright=bright, called=before.get(name) or more.get("of_file"))))
            else:
                pairs.append((name, Colour(channel.get("label") if channel.get("label") != name else None, channel.get("stain"))))
        if pairs:
            self.add(pairs)
        for name, colour in more_said:
            if colour not in self.said[name]:
                self.said[name].append(colour)

    def relation(self, colour: Colour, name: str) -> Relation:
        """What a colour is to all that is known of an id."""
        found = {related(colour, other) for other in self.said[name]}
        if "different" in found and found.isdisjoint(("name", "word", "nuclear", "shade")):
            return "different"
        order: tuple[Relation, ...] = ("name", "word", "nuclear", "shade", "wavelength", "number")
        return next((one for one in order if one in found), "unknown")

    def _nearness(self, colour: Colour, name: str) -> tuple[int, int]:
        """Of several ids that a colour could have by its name: first the one that was taken in the same light, then the one that is
        written in the same way. A file may call two colours the same."""
        said = self.said[name]
        lights = {_light(colour, other) for other in said}
        light = 0 if "wavelength" in lights else 2 if lights == {"different"} else 1
        written = {(other.called or other.name or "").casefold() for other in said}
        return light, (colour.called or colour.name or "").casefold() not in written

    def identify(self, given: Sequence[Colour]) -> list[tuple[str, Matched]]:
        """The id of each colour of a new field, and how it was found. The field is then known, too."""
        colours, found, used = together(given), dict[int, tuple[str, Matched]](), set[str]()

        def take(index: int, name: str, matched: Matched) -> None:
            found[index] = name, matched
            used.add(name)

        relations = {(index, name): self.relation(colour, name) for index, colour in enumerate(colours) for name in self.said}
        levels: tuple[Literal["name", "word", "nuclear", "shade", "wavelength", "number"], ...] = ("name", "word", "nuclear", "shade", "wavelength", "number")
        for level in levels:
            pairs = [(*self._nearness(colours[index], name), index, place, name) for place, name in enumerate(self.said)
                     for index in range(len(colours)) if relations[index, name] == level]
            for _, _, index, _, name in sorted(pairs):
                if index not in found and name not in used:
                    own = colours[index]  # among files that name the same: by what the file itself says of it, or by its place
                    take(index, name, level if level != "word" else "name" if own.stain else "shade" if own.shade else "number" if own.count else "position")
        def fits(index: int, name: str) -> bool:
            """Whether a colour may have an id by its place: only when nobody names it, here and there, so that a name is never given
            to one by its place. Of one colour alone the place says nothing: all that say nothing are one."""
            if index in found:
                return found[index][0] == name
            return name not in used and relations[index, name] == "unknown" and all(
                one.nameless if len(colours) > 1 else one.silent for one in (colours[index], *(other for other in self.said[name] if not other.given)))

        order = next((order for order in self.orders if len(order) == len(colours) and all(map(fits, range(len(order)), order))), ())
        for index, name in enumerate(order):
            if index not in found:
                take(index, name, "position")
        taken = {name.casefold() for name in self.said}
        for index, colour in enumerate(colours):
            if index in found:
                continue
            number_ = colour.count if colour.count and len(colour.count) < 9 and re.search(r"\d", colour.count) else ""
            base = "transmitted" if colour.transmitted and not stain_of(colour.name) else colour.stain or colour.shade or number_
            base = re.sub(r"[^a-z0-9]+", "-", f"c{base}" if base.isdigit() else base).strip("-")[:40] or f"c{index + 1}"
            name, number = base, 1
            while name.casefold() in taken:
                number += 1
                name = f"{base}-{number}"
            taken.add(name.casefold())
            take(index, name, "new")
        result = [found[index] for index in range(len(colours))]
        if any(how == "new" for _, how in result) and any(colour.called for said in ([*colours], *self.said.values()) for colour in said):
            # Whether it is new for that name alone: without it, it would have gone with a colour that is there.
            bare = KnownColours({name: [replace(one, called=None) for one in said] for name, said in self.said.items()}, list(self.orders))
            alike = bare.identify([replace(colour, called=None) for colour in colours])
            result = [(name, "apart" if how == "new" != other and not any(_same_word(colour, one) for one in self.said[like]) else how)
                      for (name, how), (like, other), colour in zip(result, alike, colours, strict=True)]
        self.add((name, colour) for (name, _), colour in zip(result, colours, strict=True))
        return result


# What a colour is called when it is only counted, also by somebody who typed it. (A "C3" that somebody typed is a protein.)
COUNTED = re.compile(r"(?:ch|chs|chan|channel)\W*\d*")
LINE = re.compile(r"[3-8]\d\d")  # a laser line, or the dye that is named after it


def name_in(channel: Mapping[str, Any]) -> str | None:
    """What a channel of an image is called: its stain, else the name in its file. None where nobody names it: "c1", "CH2"."""
    stain, label = channel.get("stain"), channel.get("label")
    if stain and stain.strip():
        return None if COUNTED.fullmatch(stain.strip().casefold()) else stain
    if not label or label == channel.get("channel_id") and channel.get("identity_source") != "filename":
        return None
    words = words_of(label)
    if words.dyes or LINE.fullmatch(words.count) or SHADE.fullmatch(plain(label)):
        return label
    return None if words.count or not words.name or EITHER.fullmatch(words.name) else label
