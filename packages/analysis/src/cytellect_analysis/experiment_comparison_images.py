"""How the images of a comparison 3.0.0 were taken: whether two groups can be compared by what the files record, and what the
figure says about it. Definitions: docs/methods.md, "Group comparison 3.0.0".

Nothing is normalised or left out here. What no file records is not known, and is said where only some groups have a record.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from fractions import Fraction
from typing import TYPE_CHECKING, Any

from .acquisition_record import taken_alike

if TYPE_CHECKING:
    from .experiment_comparison import Compared, Unit

# A way in which images can differ: the value that each image has there. An image without a record is absent.
Way = Mapping[str, Any]
# The respects that matter, in the order in which one is named.
STORAGE, SETTINGS, PIXELS = "storage_differs", "settings_differ", "pixel_sizes_differ"
MATTERS = (STORAGE, SETTINGS, PIXELS)
# So many of the experiments that are compared can have their groups taken differently: with one a difference of the settings
# alone gives P < 0.05 in at most 5 of 100 studies, with two in 9, with three in 20 to 33, however many experiments there are.
OTHERWISE = 1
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


Kind = frozenset[tuple[Any, Fraction]]


def otherwise(first: Sequence[Kind], second: Sequence[Kind]) -> tuple[Fraction, bool]:
    """How many values of two groups were taken in ways that the other group does not hold as often, and whether any part of them was
    taken alike. They are counted in the group that has more values in other ways than the usual one."""
    if not first or not second:
        return Fraction(), True
    held = Counter((*first, *second))
    parts = [{kind: Fraction(count, len(own)) for kind, count in Counter(own).items()} for own in (first, second)]
    # Of equally usual ways the one that leaves more.
    sizes = [max((1 - part.get(usual, Fraction()), len(own)) for part, own in zip(parts, (first, second), strict=True))[1]
             for usual, count in held.items() if count == max(held.values())]
    alike = common(*parts)
    return (1 - alike) * max(sizes), alike > 0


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

    def _kinds(self, codes: Collection[str], units: Sequence[Unit]) -> list[Kind]:
        """How every value was taken, in all settings of these respects together: the parts of its images in each class of
        images taken alike, among those of these values; empty where nothing is recorded."""
        images = {unit: self.images.get((unit.group, unit.unit), ()) for unit in units}
        classes = taken_alike((fid for own in images.values() for fid in own), [way for code in codes for way in self.ways.get(code, ())])
        return [frozenset(shares(images[unit], classes).items()) for unit in units]

    def same_bits(self, first: Sequence[Unit], second: Sequence[Unit], within: bool) -> bool:
        """Whether all values come from one kind of file in every experiment; as independent values brightnesses in all of them,
        because 8 and 16 bits have no common unit."""
        places = defaultdict[Any, list["Unit"]](list)
        for unit in (*first, *second):
            places[None if self.raw and not within else (unit.block,) if unit.block is not None else (unit.group, unit.unit)].append(unit)
        return all(len({kind for kinds in self._kinds([STORAGE], own) for kind, _ in kinds}) < 2 for own in places.values())

    def apart(self, codes: Collection[str], first: Sequence[Unit], second: Sequence[Unit]) -> list[str]:
        """The experiments, of those that hold both groups, in which these were not taken alike."""
        return [str(a.block) for a, b in zip(first, second, strict=True) if len({kind for kind in self._kinds(codes, [a, b]) if kind}) > 1]

    def why_not(self, first: Sequence[Unit], second: Sequence[Unit], within: bool) -> str | None:
        """Why two groups cannot be compared: other numbers of bits, or more than one experiment whose groups were taken
        differently, or no other. None where they can."""
        if self.ways.get(STORAGE) and not self.same_bits(first, second, within):
            return STORAGE
        both = SETTINGS, PIXELS
        if not any(map(self.ways.get, both)):
            return None
        if within:
            count: Fraction | int = len(self.apart(both, first, second))
            refused = count > OTHERWISE or count == len(first)
        else:
            kinds = self._kinds(both, [*first, *second])
            count, some = otherwise([kind for kind in kinds[:len(first)] if kind], [kind for kind in kinds[len(first):] if kind])
            refused = count > OTHERWISE or not some
        # Named is the respect in which they differ, or the first where only the combinations do.
        return next((code for code in both if self.ways.get(code) and (self.apart([code], first, second) if within else len(set(self._kinds([code], [*first, *second])) - {frozenset()}) > 1)),
                    next(filter(self.ways.get, both))) if refused else None

    def days(self, units: Sequence[Unit]) -> bool:
        """Whether two groups have a day in common, or no known one."""
        way, days = self.ways[DAYS][0], defaultdict[str, set[Any]](set)
        for unit in units:
            days[unit.group].update(way[fid] for fid in self.images[unit.group, unit.unit] if fid in way)
        known = [own for own in days.values() if own]
        return len(known) < 2 or bool(set.intersection(*known))

    def joins(self, group: Sequence[Unit], third: Sequence[Unit]) -> bool:
        """Whether a third group can join this one to another: taken alike in every experiment."""
        return self.same_bits(group, third, True) and not self.apart((SETTINGS, PIXELS), group, third)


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
            if code == DAYS:
                days = [taken.days(side) for side in ([[a, b] for a, b in zip(own.first, own.second, strict=True)] if own.within else [[*own.first, *own.second]])]
                if not any(days):
                    against[code, (), a].append(b)
                continue
            some = tuple(sorted(taken.apart([code], own.first, own.second))) if own.within and code != STORAGE else ()
            if own.why == code:
                against[code, some, a].append(b)
            elif code != STORAGE and (some if own.within else len({kind for kind in taken._kinds([code], [*own.first, *own.second]) if kind}) > 1):
                against[code + ("_in_units" if code == SETTINGS and own.within else "_in_part"), some, a].append(b)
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
