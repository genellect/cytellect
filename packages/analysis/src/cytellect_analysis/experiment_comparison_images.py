"""How the images of a comparison 3.0.0 were taken: whether values can be compared by what the files record, and what the
figure says about it. Definitions: docs/methods.md, "Group comparison 3.0.0".

Nothing is normalised or left out here: brightness.py says which settings are left after a brightness was made comparable, and
only these arrive here. What no file records is not known, and is said where only some groups have a record.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from fractions import Fraction
from itertools import combinations
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .experiment_comparison import Compared, Unit

# A way in which images can differ: the value that each image has there. An image without a record is absent.
Way = Mapping[str, Any]
# What is said of two groups in a respect: a code, and the experiments in which it holds.
Said = tuple[str, tuple[str, ...]]
# Two groups that were not taken alike can still be compared when at least half of their images were.
ALIKE = Fraction(1, 2)
# The respects that matter, in the order in which one is named: groups that differ mostly in one of them are not compared.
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
                 recorded: Mapping[str, Collection[str]] | None = None):
        """``images``: those of every value, by its group and its name. ``ways``: for every respect the ways in which images can
        differ. ``recorded``: the images whose file records anything in a respect."""
        self.images, self.recorded = images or {}, recorded or {}
        # A way in which no two images differ says nothing.
        self.ways = {code: [way for way in own if len(set(way.values())) > 1] for code, own in (ways or {}).items()}
        self._shares: dict[tuple[str, str, str], list[dict[Any, Fraction]]] = {}
        self._mixtures: dict[tuple[str, str], tuple[int, ...]] = {}
        self._numbers: dict[frozenset[Any], int] = {frozenset(): 0}

    def _of(self, code: str, unit: Unit) -> list[dict[Any, Fraction]]:
        """What part of the images of a value was taken in each way, for all ways of a respect."""
        key = code, unit.group, unit.unit
        if key not in self._shares:
            self._shares[key] = [shares(self.images[unit.group, unit.unit], way) for way in self.ways.get(code, ())]
        return self._shares[key]

    def _over(self, code: str, units: Iterable[Unit]) -> list[dict[Any, Fraction]]:
        """The same for several values. Every one counts alike, whatever its number of images."""
        found = []
        for own in zip(*(self._of(code, unit) for unit in units), strict=True):
            known, whole = [part for part in own if part], defaultdict[Any, Fraction](Fraction)
            for part in known:
                for value, share in part.items():
                    whole[value] += share / len(known)
            found.append(dict(whole))
        return found

    def kinds(self, units: Collection[Unit], respects: Iterable[str] = MATTERS) -> list[set[Any]]:
        """In each way in which images can differ, what occurs among the images of these values. Nothing that matters differs
        where none of these sets has two members."""
        return [{value for part in own for value in part} for code in respects if self.ways.get(code)
                for own in zip(*(self._of(code, unit) for unit in units), strict=True)]

    def same(self, units: Collection[Unit], respects: Iterable[str] = MATTERS) -> bool:
        return all(len(own) < 2 for own in self.kinds(units, respects))

    def mixture(self, unit: Unit) -> tuple[int, ...]:
        """How the images of one value were taken, as a number for every way that matters: the same number for values that were
        taken exactly alike, also with the same mixture, and 0 where nothing is recorded, which agrees with all."""
        key = unit.group, unit.unit
        if key not in self._mixtures:
            self._mixtures[key] = tuple(self._numbers.setdefault(frozenset(part.items()), len(self._numbers)) for code in MATTERS for part in self._of(code, unit))
        return self._mixtures[key]

    def alike(self, code: str, first: Sequence[Unit], second: Sequence[Unit], within: bool) -> dict[str, Fraction]:
        """The part of two groups that was taken alike, in the way in which it is smallest: for each experiment (``within``:
        every one holds both groups), or under the name "" for all their values. Empty where no two images differ."""
        if not self.ways.get(code) or not first or not second:
            return {}
        partner = {unit.block: unit for unit in second}
        sides = {str(unit.block): (self._of(code, unit), self._of(code, partner[unit.block])) for unit in first} if within else {
            "": (self._over(code, first), self._over(code, second))}
        return {name: min(map(common, *side)) for name, side in sides.items()}

    def why_not(self, first: Sequence[Unit], second: Sequence[Unit], within: bool) -> str | None:
        """The respect in which two groups were mostly taken differently: less than half alike in every experiment that is
        compared, or over all their values. None where there is none."""
        found = ((code, self.alike(code, first, second, within)) for code in (SETTINGS, PIXELS))
        return next((code for code, parts in found if parts and max(parts.values()) < ALIKE), None)

    def unlike_most(self, code: str, units: Collection[Unit]) -> list[Unit]:
        """Those of these values that hold an image taken in another way than most. Every value counts alike; of two ways that
        are as usual as each other the first one stands for most."""
        usual = [max(sorted(whole, key=repr), key=whole.__getitem__, default=None) for whole in self._over(code, units)]
        return [unit for unit in units if any(part.keys() - {most} for part, most in zip(self._of(code, unit), usual, strict=True))]


def _largest(near: Mapping[str, set[str]], reference: str | None) -> set[str]:
    """The largest set of groups in which every two are near each other; that of the reference, where there is one."""
    best: set[str] = set()
    for start in [reference] if reference is not None and reference in near else near:
        own = {start}
        for group in near:
            if own <= near[group]:
                own.add(group)
        best = max(best, own, key=len)
    return best


def differences(taken: Taken, of: Mapping[str, Sequence[Unit]], compared: Callable[[str, str], Compared], wanted: Sequence[tuple[str, str]],
                reference: str | None) -> list[dict[str, Any]]:
    """What the figure says about how its groups were taken, the weightiest first: a ``code``, the groups concerned
    (``conditions``), those they differ from (``others``) and the experiments in which they do (``units``). It holds for each
    of these groups against each of the others, over the values that the two are compared on (``compared``). ``values``: where
    a part of the settings differs, the values that it concerns, by group and name: in an experiment those of both groups; of
    independent ones those that were taken in another way than most. They are drawn hollow and can be left out.

    ``of``: the values of every group in the figure. Said is how the groups differ from the largest set in which every two were
    taken alike (that of the ``reference``, where there is one); every ``wanted`` difference; and two further groups that were
    mostly taken differently, unless one of them is said to be already."""
    groups, found = list(of), list[dict[str, Any]]()

    def relation(code: str, a: str, b: str) -> Said | None:
        """None where the two were taken alike, over the values that they are compared on."""
        own = compared(a, b)
        first, second = own.both(a, b)
        parts = taken.alike(code, first, second, own.within)
        most = max(parts.values(), default=1)
        if {STORAGE: own.why == STORAGE, DAYS: most == 0}.get(code, most < ALIKE):
            return code, ()
        if code in (STORAGE, DAYS):
            return None
        if not own.within:
            return None if taken.same([*first, *second], [code]) else (code + "_in_part", ())
        apart = tuple(sorted(name for name, part in parts.items() if part < 1))
        return (code + ("_in_units" if code == SETTINGS else "_in_part"), apart) if apart else None

    for code in (*MATTERS, DAYS):
        if not taken.ways.get(code):
            continue
        told = {frozenset(pair): said for pair in combinations(groups, 2) if (said := relation(code, *pair)) is not None}
        usual = _largest({group: {other for other in groups if frozenset((group, other)) not in told} for group in groups}, reference)
        pairs = [*((group, other) for group in groups if group not in usual for other in groups if other in usual), *wanted]
        named = {group for pair in pairs if told.get(frozenset(pair)) == (code, ()) for group in pair}
        pairs += [(b, a) for a, b in combinations(groups, 2) if told.get(frozenset((a, b))) == (code, ()) and not named & {a, b}]
        against: dict[tuple[Said, str], list[str]] = defaultdict(list)
        for a, b in pairs:
            if (said := told.pop(frozenset((a, b)), None)) is not None:
                against[said, a].append(b)
        # Groups that differ in the same way from the same others share a sentence.
        items: dict[tuple[Said, tuple[str, ...]], list[str]] = defaultdict(list)
        for (said, group), others in against.items():
            items[said, tuple(sorted(others, key=lambda other: (other != reference, groups.index(other))))].append(group)
        for ((name, units), whom), own in sorted(items.items(), key=lambda item: item[0][0][0] != code):
            item: dict[str, Any] = {"code": name, "conditions": sorted(own, key=groups.index), "others": list(whom), "units": list(units)}
            concerned = [unit for group in (*own, *whom) for unit in of[group]]
            if name == SETTINGS + "_in_units":
                item["values"] = sorted([unit.group, unit.unit] for unit in concerned if unit.block in units)
            elif name == SETTINGS + "_in_part":
                item["values"] = sorted([unit.group, unit.unit] for unit in taken.unlike_most(SETTINGS, concerned))
                item["units"] = sorted({name for _, name in item["values"]})
            found.append(item)
    for code, images in taken.recorded.items():
        # Groups without any record beside groups that have one: whether they were taken alike cannot be read.
        known = [group for group in groups if any(fid in images for unit in of[group] for fid in taken.images[group, unit.unit])]
        if known and (unknown := [group for group in groups if group not in known]):
            found.append({"code": UNKNOWN, "conditions": unknown, "others": known, "units": [], "of": code})
    return found


def with_other_settings(found: Iterable[Mapping[str, Any]]) -> set[tuple[str, str]]:
    """The values, by group and name, that ``differences`` names because a part of the settings differs."""
    return {(group, name) for item in found for group, name in item.get("values", [])}
