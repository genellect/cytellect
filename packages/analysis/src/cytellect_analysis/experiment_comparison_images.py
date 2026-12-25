"""How the images of a comparison 3.0.0 were taken: which groups can be compared by what the files record, and what the
figure says about the others. Definitions: docs/methods.md, "Group comparison 3.0.0".

Nothing is normalised or left out here: brightness.py says which settings are left after a brightness was made comparable, and
only these arrive here. What no file records is not known, and is said where only some groups have a record.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from fractions import Fraction
from itertools import combinations
from typing import Any

# A way in which images can differ: the value that each image has there. An image without a record is absent.
Way = Mapping[str, Any]
# Two groups can be compared when at least half of their images were taken alike.
ALIKE = Fraction(1, 2)
# The respects in which groups can be mostly different and then have no P value, in the order in which one is named.
STORAGE, SETTINGS, PIXELS = "storage_differs", "settings_differ", "pixel_sizes_differ"
DAYS, UNKNOWN = "days_differ", "not_recorded"


def shares(way: Way, experiments: Iterable[Collection[str]]) -> dict[Any, Fraction]:
    """What part of a group was taken in each way. Every experiment counts alike, whatever its number of images; the
    fractions are exact, so half is half for any number of images in any order."""
    known = [own for images in experiments if (own := [way[fid] for fid in images if fid in way])]
    found: dict[Any, Fraction] = defaultdict(Fraction)
    for own in known:
        for value, count in Counter(own).items():
            found[value] += Fraction(count, len(own) * len(known))
    return found


def common(first: Mapping[Any, Fraction], second: Mapping[Any, Fraction]) -> Fraction:
    """The part of two groups that was taken alike: 1 for all of it, also where nothing is recorded, 0 for none."""
    return sum((min(share, second.get(value, Fraction())) for value, share in first.items()), Fraction()) if first and second else Fraction(1)


class Taken:
    """How much of any two groups was taken alike: in each experiment that holds both, or over all their experiments."""

    def __init__(self, values: Mapping[str, Sequence[tuple[str, str | None, Collection[str]]]], ways: Mapping[str, Sequence[Way]], storage: Way | None = None,
                 recorded: Mapping[str, Collection[str]] | None = None):
        """``values``: for every value of a group its name, its experiment, where this can hold other groups, and its images.
        ``ways``: what differs between images, by the respect. ``storage``: the kind of number in which an image is stored.
        ``recorded``: the images whose file records anything in a respect."""
        self.recorded = recorded or {}
        self.values, self.storage = values, storage if storage is not None and len(set(storage.values())) > 1 else {}
        self.ways = {code: [way for way in own if len(set(way.values())) > 1] for code, own in ways.items()}
        self.experiments = {group: {block: images for _, block, images in own if block is not None} for group, own in values.items()}
        self._shares: dict[tuple[str, int, str, str | None], dict[Any, Fraction]] = {}
        self._alike: dict[tuple[str, frozenset[str], bool], dict[str, Fraction]] = {}

    def _share(self, code: str, index: int, group: str, block: str | None) -> dict[Any, Fraction]:
        key = code, index, group, block
        if key not in self._shares:
            self._shares[key] = shares(self.ways[code][index], [images for *_, images in self.values[group]] if block is None else [self.experiments[group][block]])
        return self._shares[key]

    def alike(self, code: str, a: str, b: str, within: bool) -> dict[str, Fraction]:
        """The part taken alike, in the respect in which it is smallest: by experiment, or under the name "" for all of them.
        Groups that no experiment holds together are not compared directly within experiments: nothing is said of them."""
        key = code, frozenset((a, b)), within
        if key not in self._alike:
            shared = sorted(self.experiments[a].keys() & self.experiments[b].keys()) if within else []
            if not (self.storage if code == STORAGE else self.ways.get(code)):
                self._alike[key] = {}
            elif code == STORAGE:
                # The numbers of an 8-bit and a 16-bit file mean different things: one mean cannot hold both.
                images = ([own[block] for own in (self.experiments[a], self.experiments[b]) for block in shared] if within
                          else [own for group in (a, b) for *_, own in self.values[group]])
                kinds = {self.storage[fid] for own in images for fid in own if fid in self.storage}
                self._alike[key] = {"": Fraction(len(kinds) < 2)}
            else:
                self._alike[key] = {
                    block or "": min(common(self._share(code, index, a, block), self._share(code, index, b, block)) for index in range(len(self.ways[code])))
                    for block in (shared if within else [None])}
        return self._alike[key]

    def apart(self, code: str, a: str, b: str, within: bool) -> bool:
        """Whether two groups were mostly taken differently: less than half alike in every experiment that holds both, or
        over all their experiments."""
        found = self.alike(code, a, b, within)
        return bool(found) and max(found.values()) < ALIKE

    def unlike_most(self, code: str, groups: Iterable[str]) -> list[tuple[str, str]]:
        """The values of these groups, by group and name, that hold an image taken in another way than most. Every value counts
        alike; of two ways that are as usual as each other the first one stands for most."""
        own = [(group, name, images) for group in groups for name, _, images in self.values[group]]
        odd = set()
        for way in self.ways.get(code, []):
            usual = shares(way, [images for *_, images in own])
            most = max(sorted(usual, key=repr), key=usual.__getitem__, default=None)
            odd |= {(group, name) for group, name, images in own if any(way.get(fid, most) != most for fid in images)}
        return sorted(odd)

    def verdict(self, a: str, b: str, within: bool) -> str | None:
        """Why two groups cannot be compared, or None."""
        return next((code for code in (STORAGE, SETTINGS, PIXELS) if self.apart(code, a, b, within)), None)


def _others(groups: Sequence[str], alike: Callable[[str, str], bool], reference: str | None) -> dict[str, list[str]]:
    """The groups beside the largest set in which every two are alike (the set with the ``reference``, where there is one),
    each with those of that set that it differs from, the reference first."""
    near: dict[str, set[str]] = {group: {group} for group in groups}
    for a, b in combinations(groups, 2):
        if alike(a, b):
            near[a].add(b)
            near[b].add(a)
    best: set[str] = set()
    for start in [reference] if reference is not None and reference in near else groups:
        own = {start}
        for group in groups:
            if own <= near[group]:
                own.add(group)
        best = max(best, own, key=len)
    return {group: sorted((other for other in groups if other in best and other not in near[group]), key=lambda other: other != reference)
            for group in groups if group not in best}


def differences(taken: Taken, groups: Sequence[str], joined: Collection[str], reference: str | None,
                refused: Collection[tuple[str, str, str]]) -> list[dict[str, Any]]:
    """What the figure says about how its groups were taken, the weightiest first: a ``code``, the groups concerned
    (``conditions``), those they differ from (``others``) and the experiments or animals in which they do (``units``).
    ``values``: where a part of the settings differs, the values that it concerns, by group and name. In an experiment these are
    those of both groups; of animals that hold one group each, those that were taken in another way than most. They are drawn
    hollow and can be left out.

    ``joined``: the groups that stand beside each other within experiments. ``refused``: pairs that were not compared, with
    the reason."""
    found: list[dict[str, Any]] = []

    def alike(code: str, a: str, b: str) -> dict[str, Fraction]:
        return taken.alike(code, a, b, a in joined and b in joined)

    def say(code: str, odd: Mapping[str, list[str]], blocks: Callable[[str, str], Iterable[str]] = lambda group, other: ()) -> None:
        for others in dict.fromkeys(tuple(own) for own in odd.values()):
            own = [group for group, differs in odd.items() if tuple(differs) == others]
            units = sorted({block for group in own for other in others for block in blocks(group, other)})
            item: dict[str, Any] = {"code": code, "conditions": own, "others": list(others), "units": units}
            if code == SETTINGS + "_in_units":
                item["values"] = sorted([group, name] for group in (*own, *others) for name, block, _ in taken.values[group] if block in units)
            elif code == SETTINGS + "_in_part":
                item["values"] = [list(value) for value in taken.unlike_most(SETTINGS, (*own, *others))]
                item["units"] = sorted({name for _, name in item["values"]})
            found.append(item)

    for code in (STORAGE, SETTINGS, PIXELS):
        if not (taken.storage if code == STORAGE else taken.ways.get(code)):
            continue
        never = {frozenset((a, b)) for a, b, why in refused if why == code}
        odd = _others(groups, lambda a, b: frozenset((a, b)) not in never and not taken.apart(code, a, b, a in joined and b in joined), reference)
        say(code, odd)
        if code != STORAGE:
            partly = _others([group for group in groups if group not in odd], lambda a, b: all(share == 1 for share in alike(code, a, b).values()), reference)
            say(code + ("_in_units" if code == SETTINGS else "_in_part"), {group: others for group, others in partly.items() if group in joined},
                lambda group, other: (block for block, share in alike(code, group, other).items() if block and share < 1))
            say(code + "_in_part", {group: others for group, others in partly.items() if group not in joined})
    if taken.ways.get(DAYS):
        say(DAYS, _others(groups, lambda a, b: not alike(DAYS, a, b) or max(alike(DAYS, a, b).values()) > 0, reference))
    for code, images in taken.recorded.items():
        # Groups without any record beside groups that have one: whether they were taken alike cannot be read.
        known = [group for group in groups if any(fid in images for *_, own in taken.values[group] for fid in own)]
        if known and (unknown := [group for group in groups if group not in known]):
            found.append({"code": UNKNOWN, "conditions": unknown, "others": known, "units": [], "of": code})
    return found


def with_other_settings(found: Iterable[Mapping[str, Any]]) -> set[tuple[str, str]]:
    """The values, by group and name, that ``differences`` names because a part of the settings differs."""
    return {(group, name) for item in found for group, name in item.get("values", [])}
