"""How the images of a comparison 3.0.0 were taken: whether two groups can be compared by what the files record, and what the
figure says about it. Definitions: docs/methods.md, "Group comparison 3.0.0".

Nothing is normalised or left out here. What no file records is not known, and is said where only some groups have a record.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from fractions import Fraction
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .experiment_comparison import Compared, Unit

# A way in which images can differ: the value that each image has there. An image without a record is absent.
Way = Mapping[str, Any]
# The respects that matter, in the order in which one is named.
STORAGE, SETTINGS, PIXELS = "storage_differs", "settings_differ", "pixel_sizes_differ"
MATTERS = (STORAGE, SETTINGS, PIXELS)
# These are only said. Other days are often those of other experiments, which the values already are.
DAYS, UNKNOWN = "days_differ", "not_recorded"


def shares(images: Iterable[str], way: Way) -> dict[Any, Fraction]:
    """What part of some images was taken in each way; empty where nothing is recorded. The fractions are exact, so half is
    half for any number of images in any order."""
    known = Counter(way[fid] for fid in images if fid in way)
    return {value: Fraction(count, known.total()) for value, count in known.items()}


def common(first: Mapping[Any, Fraction], second: Mapping[Any, Fraction]) -> Fraction:
    """The part of two groups that was taken alike: 1 for all of it, also where nothing is recorded, 0 for none."""
    return sum((min(share, second.get(value, Fraction())) for value, share in first.items()), Fraction()) if first and second else Fraction(1)


class Taken:
    """What the files record about the images behind the values."""

    def __init__(self, images: Mapping[tuple[str, str], Collection[str]] | None = None, ways: Mapping[str, Sequence[Way]] | None = None,
                 recorded: Mapping[str, Collection[str]] | None = None, *, raw: bool = True):
        """``images``: those of every value, by its group and its name. ``ways``: for every respect the ways in which images can
        differ. ``recorded``: the images whose file records anything in a respect. ``raw``: whether the values are numbers as the
        file holds them, a brightness, so that those of 8 and of 16 bits have no common unit."""
        self.images, self.recorded, self.raw = images or {}, recorded or {}, raw
        # A way in which no two images differ says nothing.
        self.ways = {code: [way for way in own if len(set(way.values())) > 1] for code, own in (ways or {}).items()}

    def _over(self, code: str, units: Iterable[Unit]) -> list[dict[Any, Fraction]]:
        """What part of some values was taken in each way, for all ways of a respect. Every value counts alike, whatever its
        number of images."""
        found = []
        for way in self.ways.get(code, ()):
            known = [part for unit in units if (part := shares(self.images[unit.group, unit.unit], way))]
            whole = defaultdict[Any, Fraction](Fraction)
            for part in known:
                for value, share in part.items():
                    whole[value] += share / len(known)
            found.append(dict(whole))
        return found

    def alike(self, code: str, first: Sequence[Unit], second: Sequence[Unit], within: bool) -> dict[str, Fraction]:
        """The part of two groups that was taken alike, in the way in which it is smallest: for each experiment that holds both
        (``within``), or under the name "" for all their values. Brightnesses of 8 and of 16 bits have nothing in common at all; a
        proportion, a number or a ratio only has to come from one kind of file within each experiment."""
        sides = [(str(a.block), [a], [b]) for a, b in zip(first, second, strict=True)] if within else [("", [*first], [*second])]
        if code == STORAGE and not within and not self.raw:
            places = defaultdict[Any, list["Unit"]](list)
            for unit in (*first, *second):
                places[(unit.block,) if unit.block is not None else (unit.group, unit.unit)].append(unit)
            return {"": Fraction(all(len(part) < 2 for own in places.values() for part in self._over(code, own)))}
        return {name: Fraction(all(len(part) < 2 for part in self._over(code, [*a, *b]))) if code == STORAGE else
                min((common(*pair) for pair in zip(self._over(code, a), self._over(code, b), strict=True)), default=Fraction(1)) for name, a, b in sides}

    def why_not(self, first: Sequence[Unit], second: Sequence[Unit], within: bool) -> str | None:
        """Why two groups cannot be compared: other numbers of bits (``alike``), or less than half of the images taken alike in every
        experiment that holds both (as independent: in all). None where they can."""
        for code in MATTERS:
            if self.ways.get(code):
                parts = self.alike(code, first, second, within).values()
                if min(parts) < 1 if code == STORAGE else max(parts) < Fraction(1, 2):
                    return code
        return None

    def joins(self, group: Sequence[Unit], third: Sequence[Unit]) -> bool:
        """Whether a third group can join this one to another: at least half taken alike in every experiment, with the same bits."""
        return all(part >= Fraction(1, 2) for code in MATTERS if self.ways.get(code)
                   for part in self.alike(code, group, third, True).values())


def differences(taken: Taken, of: Mapping[str, Sequence[Unit]], compared: Callable[[str, str], Compared], wanted: Sequence[tuple[str, str]]) -> list[dict[str, Any]]:
    """What the figure says about how the groups of its ``wanted`` differences were taken, the weightiest first: a ``code``, the
    groups concerned (``conditions``), those they differ from (``others``) and the experiments in which they do (``units``)."""
    groups, found = list(of), list[dict[str, Any]]()
    for code in (*MATTERS, DAYS):
        items: dict[tuple[str, tuple[str, ...], tuple[str, ...]], list[str]] = defaultdict(list)
        against: dict[tuple[str, tuple[str, ...], str], list[str]] = defaultdict(list)
        for a, b in wanted if taken.ways.get(code) else ():
            own = compared(a, b)
            if own.beside:
                continue  # Each of them stands beside the group that joins them, taken alike.
            parts = taken.alike(code, own.first, own.second, own.within)
            some = tuple(sorted(name for name, part in parts.items() if part < 1))
            if own.why == code or code == DAYS and not any(parts.values()):
                against[code, (), a].append(b)
            elif code in (SETTINGS, PIXELS) and (some if own.within else any(len(whole) > 1 for whole in taken._over(code, [*own.first, *own.second]))):
                against[code + ("_in_units" if code == SETTINGS and own.within else "_in_part"), some if own.within else (), a].append(b)
        # Groups that differ in the same way from the same others share a sentence.
        for (name, units, group), others in against.items():
            items[name, units, tuple(others)].append(group)
        found += [{"code": name, "conditions": own, "others": list(others), "units": list(units)}
                  for (name, units, others), own in sorted(items.items(), key=lambda item: item[0][0] != code)]
    for code, images in taken.recorded.items():
        # Groups without any record beside groups that have one: whether they were taken alike cannot be read.
        known = [group for group in groups if any(fid in images for unit in of[group] for fid in taken.images[group, unit.unit])]
        if known and (unknown := [group for group in groups if group not in known]):
            found.append({"code": UNKNOWN, "conditions": unknown, "others": known, "units": [], "of": code})
    return found
