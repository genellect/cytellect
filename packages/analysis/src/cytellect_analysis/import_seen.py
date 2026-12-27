"""A picture of an import as far as it is known without its pixels, and when it only shows what another one holds.

What a reading saw of the pictures of a file is kept with the import, and with every image what it was made of. So no file is
opened again to decide about them, and an image that is there needs none of its files to stay.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields
from functools import cached_property
from typing import Any

from .colour_identity import EITHER, PART, stain_of
from .import_sets import OVERLAID, PROJECTED, REDUCED, STITCHED, stem

# Words by which a tile is told from the others of its picture, beside its number.
TILE = re.compile(r"\d+|tile|t|s|m|p|f|x|y|r|c|row|col|column|pos|position|field|fov|part|of")
JOINED = re.compile(r"(?:stitch(?:ed|ing)?|merg(?:e|ed|ing)|fused|mosaic|montage)|つなぎ合わせ|連結")
# What a projection or a view of the screen is called behind the name of the picture that it was made of.
MADE_OF = re.compile(r"(?!z$)z?(?:max(?:imum)?|min(?:imum)?|avg|average|mean|sum|med(?:ian)?|std)?(?:intensity)?(?:proj(?:ect(?:ion|ed))?|m?ip)?|snapshot")


@dataclass
class Seen:
    """A picture of the chosen files, without its pixels."""
    key: str  # names it, whatever file it was found in and whatever else was chosen
    parts: list[tuple[str, int]]  # the files that hold it, each with its number among the pictures of that file: this is what it is
    by: str  # the file that was opened for it: that one names its colours
    path: str
    home: str  # the folder of its files
    form: str
    name: str  # of the field that it gives
    number: int  # among the pictures that were found with it
    shape: tuple[int, int]  # Y and X
    colours: int
    heights: int
    times: int
    samples: int  # 3 for red, green and blue
    of: int = 1
    without: int = 0  # how many of its colours no file holds: the plan names them, and their files gave nothing or did not fit
    picture: str | None = None  # its name in a file that holds several
    called: str = ""  # as its file writes it: by this and by its size it is known again when a file lists its pictures in another order
    size_um: tuple[float, float] | None = None
    names: list[str] = field(default_factory=list)  # of its first files, without their endings
    title: str = ""  # what those have in common
    words: str = ""  # what the plan says of its files
    content: list[tuple[str, int]] = field(default_factory=list)  # its files by what is in them, and its number in each
    shows: list[str] = field(default_factory=list)  # files whose colours it lays over each other, as the plan says
    carries: int = 0  # how many colours such a picture shows
    same_place: list[str] = field(default_factory=list)
    other_size: list[str] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)  # names of files that were not chosen, and may hold a part of it
    told: list[str] = field(default_factory=list)  # those of them that are missed also when no plane of it is
    how: str | None = None  # Together.how
    together: dict[str, Any] | None = None  # Together.kept: how its files are read together

    @cached_property
    def marks(self) -> set[str]:
        return {mark for mark, _ in self.parts}

    def kept(self) -> dict[str, Any]:
        """As it is saved."""
        return {one.name: value for one in fields(self) if (value := getattr(self, one.name)) or one.name in _NEEDED}

    @classmethod
    def of_kept(cls, saved: Mapping[str, Any]) -> Seen:
        pairs = {name: [(one, number) for one, number in saved.get(name, ())] for name in ("parts", "content")}
        saved = {one.name: saved[one.name] for one in fields(cls) if one.name in saved}
        return cls(**{**saved, **pairs, "shape": tuple(saved["shape"]), "size_um": tuple(saved["size_um"]) if saved.get("size_um") else None})


_NEEDED = frozenset(one.name for one in fields(Seen)[:13])


def in_words(name: str) -> tuple[str, ...]:
    """A name in its words and numbers: two names are the same, or one begins with the other, only by whole ones."""
    return tuple(re.findall(r"\d+|[^\W\d_]+", unicodedata.normalize("NFKC", name).casefold()))


def begins(whole: Sequence[str], start: Sequence[str]) -> Sequence[str]:
    """What follows in a name that begins with another one. Empty also when it does not."""
    return whole[len(start):] if start and tuple(whole[:len(start)]) == tuple(start) else ()


def _without(name: str, word: re.Pattern[str]) -> tuple[str, ...]:
    return in_words(word.sub(" ", name))


def _without_colour(name: str) -> tuple[str, ...]:
    """The name of a file of one colour without the word that says which one: "10_CH1" is 10."""
    words = in_words(name)
    for length in (2, 1):
        end = "".join(words[-length:])
        if len(words) > length and (PART.fullmatch(end) or EITHER.fullmatch(end) or stain_of(end)):
            return words[:-length]
    return words


def called(one: Seen) -> set[tuple[str, ...]]:
    """All by which others may call a picture whose view, small copy or projection they are."""
    return {in_words(one.title), *map(in_words, one.names), *(map(_without_colour, one.names) if len(one.names) == 1 else ())}


def called_after(one: Seen) -> set[tuple[str, ...]]:
    """What others are called, when this picture is called as if it only showed one of them. () when its name says no more."""
    return {_without(one.names[0], word) for word in (OVERLAID, REDUCED, PROJECTED) if word.search(one.names[0])} if len(one.names) == 1 else set()


def joined_from(one: Seen) -> tuple[str, ...]:
    """How the names of the tiles of a joined picture begin. () for any other one."""
    return _without(one.title, STITCHED) if STITCHED.search(one.title) else ()


def shown_in(one: Seen, other: Seen, alone: bool = False) -> str | None:
    """Why a picture is set aside for another one of its folder, or None: "tiles", "overlay", "reduced" or "projection". Two
    things have to be certain: that they belong together, by the whole of their names and not only the beginning, and that the
    other one holds what this one holds. ``alone``: whether the other one is all that there is beside it: then the folder says
    that they belong together."""
    if one.home != other.home or one.of > 1 or other.of > 1 or one.marks & other.marks:
        return None
    if start := joined_from(other):
        rest = begins(in_words(one.title), start)
        if rest and all(map(TILE.fullmatch, rest)) and any(map(str.isdigit, rest)) and _holds(other, one) and _same_scale(one, other):
            if math.prod(one.shape) < math.prod(other.shape):
                return "tiles"
    if len(one.names) != 1:
        return None
    name, whole = one.names[0], called(other)

    def belongs(word: re.Pattern[str]) -> bool:
        base = _without(name, word)
        return base in whole if base else alone

    if one.samples == 3 and one.shape == other.shape and one.carries <= other.colours and ({*one.shows} & other.marks or OVERLAID.search(name) and belongs(OVERLAID)):
        return "overlay"
    if REDUCED.search(name) and all(small < large for small, large in zip(one.shape, other.shape, strict=True)) and belongs(REDUCED):
        return "reduced"
    if PROJECTED.search(name) and other.heights > 1 == one.heights and one.shape == other.shape and one.colours <= other.colours and belongs(PROJECTED):
        return "projection"
    return None


def _holds(whole: Seen, part: Seen) -> bool:
    """Both have the same colours: as they are planned, or as their files hold them."""
    same = whole.colours == part.colours or whole.colours - whole.without == part.colours - part.without
    return same and whole.heights >= part.heights and whole.times >= part.times


def _same_scale(one: Seen, other: Seen) -> bool:
    return one.size_um is None or other.size_um is None or all(math.isclose(a, b, rel_tol=0.01) for a, b in zip(one.size_um, other.size_um, strict=True))


def may_lie_over(name: str) -> bool:
    """Whether a picture is called one that lays colours over each other."""
    return bool(OVERLAID.search(stem(name)))
