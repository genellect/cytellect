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
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from .colour_identity import DNA, Colour, KnownColours, stain_of, words_of
from .import_seen import JOINED, MADE_OF, in_words
from .import_sets import of_the_moment
from .open_images import RED_GREEN_BLUE, TRANSMITTED, Channel, Picture, storable
from .reading_contracts import HeightsChoice, ReadingChoice

LOOKED_AT, COUNTED_AT = 4_000_000, 1_000_000  # pixels
REPEATED = frozenset("APVILH")  # axes that take the same place again: angles, phases, views, illuminations, exposures
SHADES = {(1, 0, 0): "Red", (0, 1, 0): "Green", (0, 0, 1): "Blue", (1, 1, 0): "Yellow", (1, 0, 1): "Magenta", (0, 1, 1): "Cyan"}


# --- Planes ---------------------------------------------------------------------------------------------------------------

@dataclass
class Planes:
    """One colour of a field: its values, the plane that outlines are detected on, and the heights that could not be read."""
    values: np.ndarray | None
    outline: np.ndarray | None
    missing: list[int]
    passing: bool = False  # one of these failed for a reason of the moment: another time it may be read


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
    missing, passing, kind = [], False, np.dtype(np.uint8)
    for z in heights:
        try:
            plane = storable(read(z))
        except MemoryError:
            raise
        except Exception as problem:  # a plane that the file lacks, or that is damaged, or cannot be had now
            missing.append(z)
            passing = passing or of_the_moment(problem)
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
    return Planes(None if total is None else total.astype(type_of_sum(kind, len(heights))), largest, missing, passing)


# Of a picture that was packed as a JPEG, single pixels go astray where it is bright. Their mean over 7 x 7 pixels stays below
# this part of the largest value, and a few steps; a second stain does not (docs/methods.md).
SPREAD, ASTRAY, STEPS = 7, 0.025, 3.0
ROWS = 1024  # looked at in one piece


def _follows(plane: np.ndarray, lead: np.ndarray, share: float, limit: float, lossy: bool) -> bool:
    """Whether a plane says at every pixel what another one says: its values are ``share`` times those."""
    margin, kind = SPREAD if lossy else 0, np.dtype(np.float32 if lead.dtype.itemsize < 4 else np.float64)
    for start in range(0, len(plane), ROWS):
        rows = slice(max(start - margin, 0), start + ROWS + margin)
        beyond = plane[rows].astype(kind) - lead[rows].astype(kind) * kind.type(share)
        if lossy:
            from scipy.ndimage import uniform_filter
            beyond = uniform_filter(beyond, SPREAD)
        if not float(np.abs(beyond).max(initial=0)) <= limit:  # also when one is no number
            return False
    return True


def _share(plane: np.ndarray, lead: np.ndarray) -> float:
    """How much of another plane a plane has, all pixels together."""
    whole, part = 0.0, 0.0
    for start in range(0, len(plane), ROWS):
        rows = np.asarray(lead[start:start + ROWS], np.float64)
        whole, part = whole + float((rows * rows).sum()), part + float((rows * plane[start:start + ROWS]).sum())
    return part / whole if whole else 0.0


def _limit(lead: np.ndarray, summed: int, lossy: bool) -> float:
    """How far a value may be from what it should be: it was rounded, as that of the other plane was."""
    if lead.dtype.kind == "f":
        return 1e-4 * float(np.nanmax(np.abs(lead), initial=0))
    return STEPS + ASTRAY * float(lead.max(initial=0)) if lossy else 1.5 * summed


def hue_of(red: np.ndarray, green: np.ndarray, blue: np.ndarray, summed: int = 1, lossy: bool = False) -> tuple[str, int, str, bool]:
    """What the red, green and blue of a picture are: "equal", "one_hue" or "three"; the plane that holds the values of one
    hue, the name of that, and whether the ground is bright, as with DAB or H&E.

    They are one colour only when they say the same at every pixel: then each plane is the brightest one times a number, but for the
    rounding of ``summed`` planes, or, in a JPEG (``lossy``), for the few pixels that its way to pack leaves astray. A stain that is
    weak or sparse in one plane alone is so never lost: such a picture is three colours."""
    planes = (red, green, blue)
    if np.array_equal(red, green) and np.array_equal(green, blue):
        return "equal", 1, "", False
    step = max(1, math.isqrt(red.size // LOOKED_AT))
    few = [plane[::step, ::step] for plane in planes]
    lead = max(range(3), key=lambda part: float(few[part].sum(dtype=np.float64)))
    limit = _limit(planes[lead], summed, lossy)
    shares = [1.0 if part == lead else _share(few[part], few[lead]) for part in range(3)]
    others = [part for part in range(3) if part != lead]
    if all(lossy or _follows(few[part], few[lead], shares[part], limit, lossy) for part in others) and all(
            _follows(planes[part], planes[lead], shares[part], limit, lossy) for part in others):
        r, g, b = (int(share > 0.5) for share in shares)
        return "one_hue", lead, "" if r == g == b else SHADES[r, g, b], False
    top = 255.0 if red.dtype == np.uint8 else float(max(plane.max(initial=0) for plane in few)) or 1.0
    grey = np.minimum(np.minimum(few[0], few[1]), few[2])
    return "three", 0, "", float(np.median(grey[::4, ::4])) > 0.2 * top


def colours_in(red: np.ndarray, green: np.ndarray, blue: np.ndarray) -> int:
    """How many colours a picture lays over each other. A scale bar and a text in white are none, and what is seen where two of
    them lie on each other is no third one."""
    step = max(1, math.isqrt(red.size // COUNTED_AT))
    values = np.stack([plane[::step, ::step].ravel().astype(np.float32) for plane in (red, green, blue)])
    top = 255.0 if red.dtype == np.uint8 else float(values.max(initial=0)) or 1.0
    values = values[:, values.max(axis=0) - values.min(axis=0) > 8 / 255 * top] / top
    few, found = max(20, red.size // step**2 // 10_000), list[np.ndarray]()

    def new(plane: np.ndarray, *known: np.ndarray) -> bool:
        return all(int((np.abs(plane - one) > 0.1).sum()) >= few for one in known)

    for plane in sorted(values, key=lambda one: float(one.sum()), reverse=True):
        shares = [one * (float(one @ plane) / max(float(one @ one), 1e-9)) for one in found]
        both = [np.minimum(found[0] + found[1], 1), np.maximum(*found)] if len(found) == 2 else []
        between = [np.maximum(found[0] - found[1], 0), np.maximum(found[1] - found[0], 0)] if len(found) == 2 else []
        if new(plane, np.zeros_like(plane), *shares, *both, *between):
            found.append(plane)
    return max(1, len(found))


def mask_of(name: str) -> str | None:
    """The name (without its ending) of the image that a mask belongs to, where a name ends as programs call their masks: "a1_mask",
    "a1_cp_masks", "a1Mask" are of "a1". No other word counts, and none of a folder: "ROI1", "Cy3-labeled" and "Mask_Tanaka" hold photographs."""
    found = re.fullmatch(r"(.+?)(?:[\W_]+(?:cp|cellpose))?(?:[\W_]+(?i:masks?)|(?<=[a-z0-9])Masks?)", name)
    return found[1] if found else None


def _solid(plane: np.ndarray) -> bool:
    """Whether at least half of what is not background lies within areas of one value. The single photons of a dark picture do not."""
    inner = plane[1:-1, 1:-1]
    within = (inner == plane[:-2, 1:-1]) & (inner == plane[2:, 1:-1]) & (inner == plane[1:-1, :-2]) & (inner == plane[1:-1, 2:])
    return 2 * int((within & (inner != 0)).sum()) >= max(int((inner != 0).sum()), 1)


def holds_regions(plane: np.ndarray, called: bool = False) -> bool:
    """Whether a plane holds the numbers of regions and no picture. A number is a name there: nearly all of its pixels are one piece (a hand or
    a program leaves crumbs), it covers an area, and regions that touch have any two numbers. In a picture with few steps, which has areas
    of one value too, the steps follow each other at the border of an area. ``called``: it is named as the mask of an image that lies beside
    it (mask_of). Then a flat plane of two values is enough, or one whose areas are solid, as where three values keep touching regions apart.
    Without that it is looked at as a picture: a camera of one bit and a picture made black and white have two values, too."""
    if plane.dtype.kind not in "ui" or plane.size < 64 or float(np.mean(plane[::4, 1:] == plane[::4, :-1])) < 0.9:
        return False
    numbers, order, pixels = np.unique(plane, return_inverse=True, return_counts=True)
    if called and (len(numbers) <= 2 or _solid(plane)):
        return True
    first = int(numbers[0] == 0)  # what is not background
    pixels = pixels[first:]
    if len(pixels) < 2 or len(pixels) > plane.size / 16 or np.median(pixels) < 9:
        return False
    from skimage.measure import label
    order = order.reshape(plane.shape)
    pieces, count = label(order + 1 - first, background=0, connectivity=2, return_num=True)
    of = np.zeros(count + 1, dtype=np.int64)
    of[pieces.ravel()] = order.ravel()
    largest = np.zeros(len(numbers), dtype=np.int64)
    np.maximum.at(largest, of[1:], np.bincount(pieces.ravel(), minlength=count + 1)[1:])
    # Of all pixels, and of most numbers: a single large area does not speak for the others.
    if largest[first:].sum() < 0.99 * pixels.sum() or np.median(largest[first:] / pixels) < 0.99:
        return False
    steps = np.concatenate([np.abs(np.diff(order, axis=axis))[np.maximum(*sides) > first] for axis, sides in (
        (0, (order[1:], order[:-1])), (1, (order[:, 1:], order[:, :-1])))])
    steps = steps[steps > 0]
    return 2 * int((steps > 1).sum()) >= max(len(steps), 1)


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
    called: str | None = None  # Colour.called


def _held(planes: Planes) -> Callable[[], Planes]:
    return lambda: planes


def _hue(three: Sequence[Planes], count: int, lossy: bool) -> tuple[str, int, str, bool]:
    """What red, green and blue are, by their largest values along Z and by the sums of them: a colour that only one plane has does
    not hide behind the others."""
    if any(one.values is None or one.outline is None or one.missing for one in three):
        return "three", 0, "", False
    red, green, blue = three
    kind = hue_of(red.outline, green.outline, blue.outline, 1, lossy)  # type: ignore[arg-type]
    if kind[0] == "three" or count == 1:
        return kind
    summed = hue_of(red.values, green.values, blue.values, count, lossy)  # type: ignore[arg-type]
    return kind if summed[:3] == kind[:3] else ("three", 0, "", summed[3])


def colours_of(view: View, time: int, heights: Sequence[int], exported: str | None, lossy: bool = False) -> tuple[list[Taken], str | None, bool]:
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
            if _hue(three, len(heights), lossy)[0] == "equal":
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
        kind, index, shade, light = _hue(three, len(heights), lossy)
        kind = "three" if exported == "three" else kind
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


def shown_in(three: Sequence[Taken]) -> int | None:
    """Which of red, green and blue shows nearly all of a picture: what a scale bar, the noise of a JPEG or a neighbouring colour
    adds to the others is less than a third of it. None when it is spread over several."""
    planes = [colour.read().values for colour in three]
    if len(planes) != 3 or any(values is None for values in planes):
        return None
    pixels = np.stack([values[::2, ::2] for values in planes if values is not None]).astype(np.float64)
    light = (pixels - pixels.min(axis=0)).sum(axis=(1, 2))
    order = np.argsort(light)
    return int(order[2]) if light[order[2]] > 0 and light[order[1]] * 3 <= light[order[2]] else None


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
    positions: list[Position]  # each a field of its own, for whoever wants them
    of: str | None = None
    by: int | None = None  # the picture that is used for them, by its number: when that one cannot be used, they are


def said_of(channel: Channel) -> Colour:
    """What the file says about a colour, light through the sample also by its name. A stain in the same name counts more: "TD" is the
    detector behind the sample, "pH3" a stain. ZEN writes "Dye1" where no dye was set. A marker and its dye are one name, "CD8 (Opal 520)":
    several markers of a slide have one dye, and one marker with two dyes is not equally bright. A dye that stains only DNA says all."""
    if channel.marker and channel.name and channel.dye:
        only_dna = (dyes := words_of(channel.dye).dyes) and dyes <= DNA
        channel = replace(channel, name=channel.dye if only_dna else f"{channel.name} ({channel.dye})", dye=None)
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


def positions(pictures: Sequence[Picture]) -> tuple[list[Position], list[Left]]:
    """The places that were imaged, from all that a file holds, and what only shows them once more."""
    left: list[Left] = []
    rest = dict(enumerate(pictures))

    def aside(why: str, members: Iterable[int], of: str | None = None, by: int | None = None) -> None:
        if chosen := [Position([rest.pop(number)], number) for number in list(members) if number in rest]:
            left.append(Left(why, chosen, of or None, by))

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
        aside("computed", members, root, next(number for number, one in rest.items() if one.name == root))

    # The same place once more, at another angle or phase: the first is used.
    again: dict[Any, list[int]] = {}
    first_of: dict[Any, int] = {}
    for number, one in rest.items():
        same = (one.series, *((axis, place) for axis, place in one.turn.items() if axis not in REPEATED))
        if any(place for axis, place in one.turn.items() if axis in REPEATED):
            again.setdefault(same, []).append(number)
        else:
            first_of.setdefault(same, number)
    for same, members in again.items():
        aside("repeats", members, _plain(rest[members[0]]), first_of.get(same))

    # A picture that was joined from tiles (LAS X, ZEN) has their name before the word for that; so does a projection or a view of
    # the screen. It is the whole name that counts: "TileScan 1" is no tile of "TileScan 10_Merged".
    called = {number: in_words(_plain(one)) for number, one in rest.items()}
    by_name: dict[tuple[str, ...], list[int]] = {}
    for number, words in called.items():
        by_name.setdefault(words, []).append(number)

    def named_after(number: int, word: re.Pattern[str]) -> list[int]:
        """Of whom a picture has the name, with such a word behind it."""
        words = called[number]
        return [other for end in range(1, len(words)) if word.fullmatch(words[end]) for other in by_name.get(words[:end], ()) if other in rest]

    for number, joined in list(rest.items()):
        if number in rest:
            aside("tiles", [other for other in named_after(number, JOINED) if (tile := rest[other]).sizes["C"] == joined.sizes["C"]
                            and tile.sizes["Z"] == joined.sizes["Z"] and tile.sizes["T"] == joined.sizes["T"] and _alike(tile, joined, 0.01)
                            and tile.sizes["X"] * tile.sizes["Y"] < joined.sizes["X"] * joined.sizes["Y"]], joined.name, number)
    for number, one in list(rest.items()):
        whole = named_after(number, MADE_OF)
        stack = next((at for at in whole if (other := rest[at]).sizes["Z"] > 1 == one.sizes["Z"] and other.sizes["C"] >= one.sizes["C"] and _alike(one, other)
                      and all(other.sizes[axis] == one.sizes[axis] for axis in "YX")), None)
        if stack is not None:
            aside("projection", [number], rest[stack].name, stack)
        elif one.colours and "snapshot" in called[number] and len(rest) > 1:
            aside("snapshot", [number], rest[whole[0]].name if whole else None, whole[0] if whole else None)

    found: list[Position] = []
    single: dict[Any, list[Position]] = {}  # of one colour each, by the place that they show
    for number, one in sorted(rest.items()):
        place = _place(one)
        where = (round(place[0]), round(place[1]), *one.sizes.items()) if place and one.sizes["C"] == 1 else None
        partner = next((position for position in single.get(where, ()) if all(_alike(one, other) and _other_colour(one, other) for other in position.pictures)),
                       None) if where else None
        if partner is not None:
            partner.pictures.append(one)
            continue
        found.append(Position([one], number))
        if where:
            single.setdefault(where, []).append(found[-1])
    _same_places(found, [*found, *(position for group in left for position in group.positions)])
    return found, left


def _same_places(found: Sequence[Position], all_: Sequence[Position]) -> None:
    """Which of the fields show the same cells, by where the stage stood: closer than a quarter of the smaller one's width."""
    known = [(position, place) for position in found if (place := _place(position.pictures[0]))]
    places = np.array([place for _, place in known])

    def width(position: Position) -> float:
        one = position.pictures[0]
        return one.sizes["X"] * one.pixel_size_um[0] if one.pixel_size_um else 0.0

    widths = np.array([width(position) for position, _ in known])
    for position in all_ if known else ():
        if place := _place(position.pictures[0]):
            near = np.hypot(*(places - place).T) <= np.maximum(1.0, 0.25 * np.minimum(widths, width(position)))
            position.same_place = [other.pictures[0] for other in (known[index][0] for index in np.flatnonzero(near)) if other is not position]


def form_of(kind: str, pictures: Sequence[Picture], heights: int = 1, times: int = 1) -> str:
    """The form of a field: files of one form are read in one way. How many planes there are does not matter, only whether."""
    first = pictures[0]
    parts: list[str] = [kind, "RGB" if first.samples == 3 else f"C{sum(picture.sizes['C'] for picture in pictures)}"]
    parts += ["Z"] if max(heights, first.sizes["Z"]) > 1 else []
    parts += ["T"] if max(times, first.sizes["T"]) > 1 else []
    return " ".join([*parts, *([f"{first.unnamed}?"] if first.unnamed else [])])
