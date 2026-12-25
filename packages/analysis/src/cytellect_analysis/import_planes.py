"""What a field is made of: which pictures of a file show a place, and which of their planes are used
(docs/drafts/open-any-image/plan.md, section 2.3).

Nobody is asked. Along Z the values are the sum of the planes and the outlines come from their largest value; of a film the
first moment is used; red, green and blue are one colour when they hold the values of one. A plane that could not be read is
named, never made up.
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .colour_identity import Colour, KnownColours, stain_of
from .import_sets import STITCHED
from .open_images import RED_GREEN_BLUE, Channel, Picture, storable
from .reading_contracts import HeightsChoice, ReadingChoice

# Light through the sample, as microscopes and researchers name it. A stain in the same name counts more: "TD" is the detector
# behind the sample, "pH3" a stain.
TRANSMITTED = re.compile(r"(?<![a-z0-9])(?:td\d?|tl\d?|bf|dic|dpc|esid|nomarski|hoffman)(?![a-z])|t[ -]?pmt|bright[ -]?field|tr?ansmi(?:tted|ssion)"
                         r"|^trans\.?$|phase[ -]?contrast|^phase$", re.I)
LOOKED_AT = 4_000_000  # pixels
REPEATED = frozenset("APVILH")  # axes that take the same place again: angles, phases, views, illuminations, exposures
SHADES = {(1, 0, 0): "Red", (0, 1, 0): "Green", (0, 0, 1): "Blue", (1, 1, 0): "Yellow", (1, 0, 1): "Magenta", (0, 1, 1): "Cyan"}


# --- Planes ---------------------------------------------------------------------------------------------------------------

@dataclass
class Planes:
    """One colour of a field: its values, the plane that outlines are detected on, and the heights that could not be read."""
    values: np.ndarray | None
    outline: np.ndarray | None
    missing: list[int]


def type_of_sum(kind: np.dtype, count: int) -> np.dtype:
    """The type of the sum of so many planes. It follows from their type and their number and never from the values: values of
    two types are not tested against each other, so all sums of an experiment have to have one. Whole numbers stay exact."""
    if kind.kind == "f":
        return kind
    low, high = (count * limit for limit in (np.iinfo(kind).min, np.iinfo(kind).max))
    wider = (np.uint16, np.uint32) if kind.kind == "u" else (np.int16, np.int32)
    return np.dtype(next((one for one in wider if np.iinfo(one).min <= low and high <= np.iinfo(one).max), np.float64))


def put_together(read: Callable[[int], np.ndarray], heights: Sequence[int]) -> Planes:
    """The planes of one colour at these heights: the sum of their values, and the largest of them. The background is taken from
    the sum later, which gives the same as from each plane. A stack never has to fit into memory."""
    largest: Any = None
    total: Any = None
    missing, kind = [], np.dtype(np.uint8)
    for z in heights:
        try:
            plane = storable(read(z))
        except MemoryError:
            raise
        except Exception:  # a plane that the file lacks, or that is damaged
            missing.append(z)
            continue
        if len(heights) == 1:
            return Planes(plane, plane, [])
        if largest is None:
            kind, largest = plane.dtype, plane.copy()
            total = plane.astype(np.float64 if kind.kind == "f" else np.int64 if kind.kind == "i" else np.uint64)
            continue
        if plane.dtype != kind:  # of whole numbers with eight bytes, each plane has the type that holds it
            kind = np.result_type(kind, plane.dtype)
            largest, total = largest.astype(kind), total.astype(np.float64)
        np.fmax(largest, plane, out=largest)  # a pixel that is no number does not hide the others
        total += plane
    return Planes(None if total is None else total.astype(type_of_sum(kind, len(heights))), largest, missing)


def hue_of(red: np.ndarray, green: np.ndarray, blue: np.ndarray) -> tuple[str, int, str, bool]:
    """What the red, green and blue of a picture are: "equal", "one_hue" or "three"; the plane that holds the values of one
    hue, the name of that, and whether the ground is bright, as with DAB or H&E."""
    planes = (red, green, blue)
    if np.array_equal(red, green) and np.array_equal(green, blue):
        return "equal", 1, "", False
    step = max(1, math.isqrt(red.size // LOOKED_AT))  # of a slide every n-th pixel is enough to see its colours
    red, green, blue = planes = red[::step, ::step], green[::step, ::step], blue[::step, ::step]
    grey, most = np.minimum(np.minimum(red, green), blue), np.maximum(np.maximum(red, green), blue)
    top = 255.0 if red.dtype == np.uint8 else float(most.max(initial=0)) or 1.0
    # Of what is not black 99 % is grey: a grey picture that was saved as a JPEG, or that somebody drew coloured lines on.
    shown = most > 12 / 255 * top
    if not shown.any() or float(np.mean((most - grey)[shown] <= 2 / 255 * top)) >= 0.99:
        return "equal", 1, "", False
    if float(np.median(grey[::4, ::4])) > 0.2 * top:
        return "three", 0, "", True
    # Only what is coloured counts, not a white scale bar. 97 % of it has to point one way.
    colour = np.stack([(plane - grey).ravel().astype(np.float32) for plane in planes])
    colour = colour[:, colour.max(axis=0) > 12 / 255 * top]
    length, mean = np.sqrt((colour ** 2).sum(axis=0)), colour.sum(axis=1)
    along = float(np.sqrt((mean ** 2).sum()))
    if not length.size or float(length[mean @ colour >= 0.9 * along * length].sum()) < 0.97 * float(length.sum()):
        return "three", 0, "", False
    r, g, b = (int(part > 0.5 * mean.max()) for part in mean)
    return "one_hue", int(mean.argmax()), SHADES.get((r, g, b), RED_GREEN_BLUE[int(mean.argmax())]), False


def holds_regions(plane: np.ndarray) -> bool:
    """Whether a plane holds the numbers of regions and no picture: each number is one piece. A mask of one value is looked at as
    a picture."""
    if plane.dtype.kind not in "ui" or plane.size < 64 or float(np.mean(plane[::4, 1:] == plane[::4, :-1])) < 0.9:
        return False
    numbers = np.unique(plane)
    count = int((numbers != 0).sum())
    if count < 2 or count > plane.size / 16:
        return False
    from skimage.measure import label
    return int(label(plane, background=0, connectivity=2, return_num=True)[1]) <= 1.05 * count


# --- A picture with its axes settled --------------------------------------------------------------------------------------

@dataclass
class View:
    sizes: dict[str, int]
    channels: tuple[Channel, ...]
    plane: Callable[[int, int, int], np.ndarray]  # by its colour, height and time
    samples: int = 1
    axis: str = "recorded"
    middle: bool = False  # nobody knows what its planes along Z are
    lines: bool = False  # its rows are moments


def viewed(plane: Callable[[int, int, int], np.ndarray], picture: Picture, choice: ReadingChoice) -> View:
    """A picture as it is read: what its planes are when the file does not say it, and the scan of a line as rows."""
    given = picture.unnamed
    view = View(dict(picture.sizes), picture.channels, plane, picture.samples, "not_recorded" if given else "recorded", given == "Z")
    wanted = {"colours": "C", "heights": "Z", "times": "T"}.get(choice.axis or "")
    if given and wanted:
        view.axis, view.middle = "chosen", False
        if wanted != given and view.sizes[wanted] == 1:
            here, there = "CZT".index(given), "CZT".index(wanted)

            def turned(c: int, z: int, t: int) -> np.ndarray:
                at = [c, z, t]
                at[here], at[there] = at[there], at[here]
                return plane(*at)

            view.sizes, view.plane = {**view.sizes, wanted: view.sizes[given], given: 1}, turned
            view.channels = (Channel(),) * view.sizes["C"]
    if view.sizes["Y"] == 1 and view.sizes["T"] > 1:
        row, count = view.plane, view.sizes["T"]
        view.sizes, view.lines = {**view.sizes, "Y": count, "T": 1}, True
        view.plane = lambda c, z, t: np.concatenate([row(c, z, moment) for moment in range(count)])
    return view


def heights_of(view: View, choice: HeightsChoice | None) -> tuple[str, list[int]]:
    """Which planes along Z are used, and as what."""
    count = view.sizes["Z"]
    if view.middle and choice is None:
        return "middle", [count // 2]
    choice = choice or HeightsChoice()
    first = min(choice.first or 0, count - 1)
    if choice.mode == "plane":
        return "plane", [first]
    last = min(count - 1 if choice.last is None else choice.last, count - 1)
    return "projection", list(range(first, max(first, last) + 1))


@dataclass
class Taken:
    """A colour of a field, before its planes are read or with them."""
    said: Channel  # by its file
    number: int
    read: Callable[[], Planes]
    written: str | None = None  # the part of the name of its file that says the colour
    stain: str | None = None  # that this names


def _held(planes: Planes) -> Callable[[], Planes]:
    return lambda: planes


def colours_of(view: View, time: int, heights: Sequence[int], exported: str | None) -> tuple[list[Taken], str | None, bool]:
    """The colours of a picture. Of red, green and blue it is looked at first whether they hold the values of one: that is said,
    and whether the ground is bright."""
    def reading(c: int) -> Callable[[], Planes]:
        return lambda: put_together(lambda z: view.plane(c, z, time), heights)

    names = [channel.name for channel in view.channels]
    coloured = view.samples == 3 or names == list(RED_GREEN_BLUE)
    if not coloured:
        found = [Taken(channel, index, reading(index)) for index, channel in enumerate(view.channels)]
        if len(names) == 3 and not any(names):  # the same grey picture three times, saved by a program that knows only colours
            three = [colour.read() for colour in found]
            if all(one.outline is not None for one in three) and hue_of(*(one.outline for one in three))[0] == "equal":  # type: ignore[arg-type]
                return [Taken(Channel(), 1, _held(three[1]))], "equal", False
            found = [Taken(colour.said, colour.number, _held(planes)) for colour, planes in zip(found, three, strict=True)]
        return found, None, False
    found, kinds, lights = [], [], list[bool]()
    for first in range(0, view.sizes["C"], 3):
        channels = view.channels[first:first + 3]
        filter_ = re.sub(r" (?:1|Red)$", "", channels[0].name) if channels[0].name and view.sizes["C"] > 3 else None
        if exported == "largest":
            def largest(z: int, first: int = first) -> np.ndarray:
                return np.maximum.reduce([view.plane(first + part, z, time) for part in range(3)])

            found.append(Taken(Channel(name=filter_), first, _held(put_together(largest, heights))))
            kinds.append("largest")
            continue
        three = [reading(first + part)() for part in range(3)]
        kind, index, shade, light = "three", 0, "", False
        if exported != "three" and all(one.outline is not None for one in three):
            kind, index, shade, light = hue_of(*(one.outline for one in three))  # type: ignore[arg-type]
        lights.append(light)
        kinds.append(kind)
        if kind == "three":
            found += [Taken(Channel(name=" ".join(filter(None, (filter_, RED_GREEN_BLUE[part])))), first + part, _held(planes))
                      for part, planes in enumerate(three)]
        else:
            # What shines in one hue is no light through the sample, whatever the setting of the camera is called.
            channel = Channel(name=shade or filter_, transmitted=kind == "equal" and channels[0].transmitted)
            found.append(Taken(channel, first + index, _held(three[index])))
    # Several of them are the stains behind the filters of a colour camera, and no picture for the eye.
    return found, kinds[0] if len(kinds) == 1 else None, bool(lights) and all(lights)


# --- Which pictures of a file are fields ----------------------------------------------------------------------------------

@dataclass
class Position:
    """Pictures whose colours together make one field: one, or several that hold one colour each."""
    pictures: list[Picture]
    number: int
    same_place: list[Picture] = field(default_factory=list)


@dataclass
class Left:
    """Pictures that were set aside for one reason."""
    why: str
    pictures: list[Picture]
    number: int
    of: str | None = None


def said_of(channel: Channel) -> Colour:
    """What the file says about a colour, light through the sample also by its name. ZEN writes "Dye1" where no dye was set."""
    text, dye = channel.name or "", None if re.fullmatch(r"dye ?\d*", channel.dye or "", re.I) else channel.dye
    transmitted = channel.transmitted or stain_of(dye) is None and stain_of(text) is None and bool(TRANSMITTED.search(text))
    return Colour(channel.name or None, dye, channel.excitation_nm, channel.emission_nm, transmitted)


def _alike(one: Picture, other: Picture, share: float = 1e-3) -> bool:
    size, other_size = one.pixel_size_um, other.pixel_size_um
    return size is not None and other_size is not None and all(math.isclose(a, b, rel_tol=share) for a, b in zip(size, other_size, strict=True))


def _plain(picture: Picture) -> str:
    """The name of a picture without its turn: "TileScan 1 (tile 3)"."""
    return re.sub(r" \([a-z]+ \d+(?:, [a-z]+ \d+)*\)$", "", picture.name) if picture.turn else picture.name


def _place(picture: Picture) -> tuple[float, float] | None:
    """Where the stage stood. Without a motor a file says 0, 0."""
    return picture.place_um if picture.place_um and any(picture.place_um) else None


def _other_colour(one: Picture, other: Picture) -> bool:
    known = KnownColours()
    known.identify([said_of(one.channels[0])])
    return known.relation(said_of(other.channels[0]), next(iter(known.said))) == "different"


def positions(pictures: Sequence[Picture], wanted: Callable[[int], bool] = lambda _number: False) -> tuple[list[Position], list[Left]]:
    """The places that were imaged, from all that a file holds, and what only shows them once more. ``wanted`` says of the first
    number of what is set aside that the researcher uses it all the same: then it is among both."""
    left: list[Left] = []
    rest = dict(enumerate(pictures))
    kept: dict[int, Picture] = {}

    def aside(why: str, members: Iterable[int], of: str | None = None) -> None:
        chosen = {number: rest.pop(number) for number in list(members) if number in rest}
        if chosen:
            first_ = next(iter(chosen))
            left.append(Left(why, list(chosen.values()), first_, of or None))
            if wanted(first_):
                kept.update(chosen)

    main = [number for number, one in rest.items() if not one.beside]
    if not main:  # a file with nothing but such pictures: its largest one
        main = [max(rest, key=lambda number: rest[number].sizes["Y"] * rest[number].sizes["X"])]
    first = pictures[main[0]]
    for number, one in list(rest.items()):  # the small copy that a file holds of its own picture is no picture to speak of
        if one.beside == "thumbnail" and number not in main and math.isclose(
                one.sizes["X"] * first.sizes["Y"], one.sizes["Y"] * first.sizes["X"], rel_tol=0.05) and one.sizes["X"] < first.sizes["X"]:
            del rest[number]
    for beside, why in (("label", "overview"), ("macro", "overview"), ("thumbnail", "overview"), ("reference", "reference")):
        aside(why, [number for number, one in rest.items() if one.beside == beside and number not in main], None if why == "overview" else first.name)

    parents = {one.name: one.made_from for one in pictures if one.made_from}
    computed: dict[str, list[int]] = {}
    for number, one in rest.items():
        root = one.made_from
        while root in parents:
            root = parents[root]
        if root and any(other.name == root for other in rest.values()):
            computed.setdefault(root, []).append(number)
    for root, members in computed.items():
        aside("computed", members, root)

    # The same place once more, at another angle or phase: the first is used.
    again: dict[Any, list[int]] = {}
    for number, one in rest.items():
        if any(place for axis, place in one.turn.items() if axis in REPEATED):
            again.setdefault((one.series, *((axis, place) for axis, place in one.turn.items() if axis not in REPEATED)), []).append(number)
    for members in again.values():
        aside("repeats", members, _plain(rest[members[0]]))

    # A picture that was joined from tiles (LAS X, ZEN) begins with their name; so does a projection or a view of the screen.
    for number, joined in list(rest.items()):
        if number in rest and STITCHED.search(joined.name):
            aside("tiles", [other for other, tile in rest.items() if other != number and joined.name.startswith(_plain(tile))
                            and STITCHED.search(joined.name.removeprefix(_plain(tile))) and tile.sizes["C"] == joined.sizes["C"]
                            and tile.sizes["Z"] == joined.sizes["Z"] and _alike(tile, joined, 0.01)
                            and tile.sizes["X"] * tile.sizes["Y"] < joined.sizes["X"] * joined.sizes["Y"]], joined.name)
    for number, one in list(rest.items()):
        if number in rest and re.search(r"max|proj|mip|sum|average|snapshot", one.name, re.I):
            whole = [other for other_number, other in rest.items() if other_number != number and one.name.startswith(other.name) and one.name != other.name]
            if stack := next((other for other in whole if other.sizes["Z"] > 1 == one.sizes["Z"] and _alike(one, other)), None):
                aside("projection", [number], stack.name)
            elif one.colours and re.search(r"snapshot", one.name, re.I) and len(rest) > 1:
                aside("snapshot", [number], whole[0].name if whole else None)

    found: list[Position] = []
    single: dict[Any, list[Position]] = {}  # of one colour each, by the place that they show
    for number, one in sorted({**rest, **kept}.items()):
        place = _place(one)
        where = (round(place[0]), round(place[1]), *one.sizes.items()) if place and one.sizes["C"] == 1 and number in rest else None
        partner = next((position for position in single.get(where, ()) if all(_alike(one, other) and _other_colour(one, other) for other in position.pictures)),
                       None) if where else None
        if partner is not None:
            partner.pictures.append(one)
            continue
        found.append(Position([one], number))
        if where:
            single.setdefault(where, []).append(found[-1])
    _same_places(found)
    return found, left


def _same_places(found: Sequence[Position]) -> None:
    """Which of the fields show the same cells, by where the stage stood: closer than a quarter of the smaller one's width."""
    known = [(position, place) for position in found if (place := _place(position.pictures[0]))]
    if len(known) < 2:
        return
    places = np.array([place for _, place in known])
    widths = np.array([one.sizes["X"] * one.pixel_size_um[0] if (one := position.pictures[0]).pixel_size_um else 0 for position, _ in known])
    for index, (position, place) in enumerate(known):
        near = np.hypot(*(places - place).T) <= np.maximum(1.0, 0.25 * np.minimum(widths, widths[index]))
        position.same_place = [known[other][0].pictures[0] for other in np.flatnonzero(near) if other != index]


def form_of(kind: str, pictures: Sequence[Picture], heights: int = 1, times: int = 1) -> str:
    """The form of a field: files of one form are read in one way. How many planes there are does not matter, only whether."""
    first = pictures[0]
    parts: list[str] = [kind, "RGB" if first.samples == 3 else f"C{sum(picture.sizes['C'] for picture in pictures)}"]
    parts += ["Z"] if max(heights, first.sizes["Z"]) > 1 else []
    parts += ["T"] if max(times, first.sizes["T"]) > 1 else []
    return " ".join([*parts, *([f"{first.unnamed}?"] if first.unnamed else [])])
