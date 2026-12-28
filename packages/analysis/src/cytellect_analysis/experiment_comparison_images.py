"""How the images of a comparison 3.0.0 were taken: whether two groups can be compared by what the files record, and what the
figure says about it. Definitions: docs/methods.md, "Group comparison 3.0.0".

Nothing is normalised or left out here: brightness.py says which settings are left after a brightness was made comparable, and
only these arrive here. What no file records is not known, and is said where only some groups have a record.
"""
from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from .acquisition_record import completed_records
from .older_results import brightness_decided, said_now

if TYPE_CHECKING:
    from .experiment_comparison import Compared, Unit

# A way in which images can differ: the value that each image has there. An image without a record is absent.
Way = Mapping[str, Any]
# The respects that matter, in the order in which one is named.
# THRESHOLD: images that share a threshold, which decides about their nuclei, hold different types of numbers. DYE: the brightness of the
# nuclei is that of different stains, such as DAPI and Hoechst.
THRESHOLD, STORAGE, DYE, SETTINGS, PIXELS = "threshold_types_differ", "storage_differs", "nuclear_stains_differ", "settings_differ", "pixel_sizes_differ"
MATTERS = (THRESHOLD, STORAGE, DYE, SETTINGS, PIXELS)
# Values that differ in one of these have no common unit at all, however few they are.
UNITS = (STORAGE, DYE)
# How differently two groups can have been taken before their difference can come from it. Over all experiments together, when one
# of them counts as taken alike: by how much the mean exposure times differ (as independent values, which spread more), and which part
# of the images of a group would have to change their other settings for the same mixture. What goes one way in some
# experiments and the other way in others makes the values spread, and no difference; one experiment alone does so as well.
EXPOSURE, EXPOSURE_OF_ALL, MIXTURE = .05, .10, .15
# From here on an experiment is named.
NAMED_EXPOSURE, NAMED_MIXTURE = .10, .25
# From here on legend and Methods name what differs on average over all experiments, also where it withholds nothing.
SAID_EXPOSURE, SAID_MIXTURE = .02, .05
# These are only said. Other days are often those of other experiments, which the values already are.
DAYS, UNKNOWN = "days_differ", "not_recorded"


# Deviations are sums of decimals.
SAME = 1e-9


def _part(more: Mapping[Any, float]) -> float:
    """Which part of the images would have to change for the same mixture."""
    return math.fsum(map(abs, more.values())) / 2


class Taken:
    """What the files record about the images behind the values."""

    def __init__(self, images: Mapping[tuple[str, str], Collection[str]] | None = None, ways: Mapping[str, Sequence[Way]] | None = None,
                 recorded: Mapping[str, Collection[str]] | None = None, *, raw: bool = True,
                 exposures: Mapping[str, float] | None = None, one_threshold: bool = True,
                 threshold_types: Mapping[str, str] | None = None, limits: Mapping[str, Any] | None = None):
        """``images``: those of every value, by its group and its name. ``ways``: for every respect the ways in which images can
        differ. ``recorded``: the images whose file records anything in a respect. ``raw``: whether the values are numbers as the
        file holds them, a brightness, so that those of different types (8 and 16 bits, or fractions) have no common unit. ``exposures``: the exposure time of the images
        whose file records it, where the values grow with it (not among the ``ways``); None where they do not, or were divided by it. ``one_threshold``: whether a
        threshold that decides which nuclei are compared means the same in all images that share it. ``threshold_types``: for one that was
        given by hand, or that every experiment has of its own, the type of numbers of every image in its colour; it means the same where
        that is one type. ``limits``: which threshold every image is judged by, where every experiment has one of its own, found from all its images."""
        self.one_threshold, self.threshold_types = one_threshold, threshold_types or {}
        self.limits: dict[Any, list[str]] = defaultdict(list)
        for fid, limit in (limits or {}).items():
            self.limits[limit].append(fid)
        self._limit_of = limits or {}
        self.images, self.recorded, self.raw, self.exposures = images or {}, recorded or {}, raw, exposures or {}
        # A way in which no two images differ says nothing.
        self.ways = {code: [way for way in own if len(set(way.values())) > 1] for code, own in (ways or {}).items()}

    def _pictures(self, units: Iterable[Unit]) -> list[str]:
        return [fid for unit in units for fid in self.images.get((unit.group, unit.unit), ())]

    def _ways(self, codes: Collection[str], images: Collection[str]) -> list[Way]:
        """The settings in which any two of these images differ."""
        return [way for code in codes for way in self.ways.get(code, ()) if len({way[fid] for fid in images if fid in way}) > 1]

    def types(self, unit: Unit) -> frozenset[Any]:
        """The types of numbers that the images behind a value hold, and the stains of their nuclei: each a unit of its own."""
        return frozenset((code, way[fid]) for code in UNITS for way in self.ways.get(code, ()) for fid in self._pictures([unit]) if fid in way)

    def on_one_threshold(self, units: Iterable[Unit], within: bool = False) -> bool:
        """Whether the threshold means the same in the images behind these values; ``within`` the experiments, where each has one of its
        own, in every one of them."""
        pictures = self._pictures(units)
        if self.limits:
            # The images of further groups in an experiment helped to find its threshold.
            own = [self.limits[limit] for limit in {self._limit_of[fid]: None for fid in pictures if fid in self._limit_of}]
            judged = own if within else [[fid for fids in own for fid in fids]]
        else:
            judged = [pictures]
        return self.one_threshold and all(len({self.threshold_types[fid] for fid in fids if fid in self.threshold_types}) < 2 for fids in judged)

    def on_one_scale(self, units: Iterable[Unit], codes: Collection[str] = UNITS) -> bool:
        """Whether these values can stand beside each other: no brightnesses of images that hold different types of numbers, or of
        different stains of the nuclei. Results from before images of all types were taken are calculated again without this."""
        types = frozenset().union(*map(self.types, units))
        return not self.raw or not said_now() or all(sum(code == own for own, _ in types) < 2 for code in codes)

    def same_types(self, first: Sequence[Unit], second: Sequence[Unit], within: bool, codes: Collection[str] = UNITS) -> bool:
        """Whether all values come from images of one type of numbers, and of one stain of the nuclei, in every experiment; as independent
        values brightnesses in all of them, because those of different ones have no common unit."""
        places = defaultdict[Any, list["Unit"]](list)
        for unit in (*first, *second):
            places[None if self.raw and not within else (unit.block,) if unit.block is not None else (unit.group, unit.unit)].append(unit)
        return not any(self._ways(codes, self._pictures(own)) for own in places.values())

    def _read(self, codes: Collection[str], places: Sequence[Sequence[Unit]]) -> dict[Unit, tuple[float | None, dict[Any, float]]]:
        """For every value of these experiments the mean exposure time of its images, and the part of its images in each combination of
        the other settings: of the light that they gathered, where all exposure times are known. A record that lacks a setting is
        completed by the other images of its experiment first."""
        times, completed = self.exposures if SETTINGS in codes else {}, dict[str, tuple[Any, ...]]()
        ways = self._ways(codes, self._pictures(unit for own in places for unit in own))
        for own in places:
            completed.update(completed_records(self._pictures(own), ways))
        kinds = completed_records(completed, [{fid: key[place] for fid, key in completed.items() if key[place] is not None} for place in range(len(ways))])
        found: dict[Unit, tuple[float | None, dict[Any, float]]] = {}
        for own in places:
            light = times if all(fid in times for fid in self._pictures(own)) else {}
            for unit in own:
                images = self._pictures([unit])
                known, part = [times[fid] for fid in images if fid in times], defaultdict[Any, list[float]](list)
                for fid in images:
                    if fid in kinds:
                        part[kinds[fid]].append(light.get(fid, 1.0))
                whole = math.fsum(value for values in part.values() for value in values)
                found[unit] = (math.fsum(known) / len(known) if known else None, {kind: math.fsum(values) / whole for kind, values in part.items()})
        return found

    def _by_experiment(self, codes: Collection[str], first: Sequence[Unit], second: Sequence[Unit]) -> list[tuple[str, float, dict[Any, float]]]:
        """For every experiment that holds both groups: by how much the exposure time of the first is longer (as a logarithm), and how much
        larger the part of its images in each combination of the other settings. Nothing differs where one of them has no record."""
        pairs, found = [*zip(first, second, strict=True)], []
        read = self._read(codes, pairs)
        for a, b in pairs:
            (time_a, mixture_a), (time_b, mixture_b) = read[a], read[b]
            more = {kind: mixture_a.get(kind, 0) - mixture_b.get(kind, 0) for kind in {**mixture_a, **mixture_b}} if mixture_a and mixture_b else {}
            found.append((str(a.block), math.log(time_a / time_b) if time_a and time_b else 0.0, more))
        return found

    def apart(self, codes: Collection[str], first: Sequence[Unit], second: Sequence[Unit]) -> list[str]:
        """The experiments, of those that hold both groups, in which these were taken so differently that they are named."""
        return [name for name, longer, more in self._by_experiment(codes, first, second)
                if abs(longer) > math.log1p(NAMED_EXPOSURE) + SAME or _part(more) > NAMED_MIXTURE + SAME]

    def unlike_most(self, code: str, units: Sequence[Unit]) -> list[Unit]:
        """Those of these independent values whose images were taken in another way than most, by as much as an experiment is named for,
        or at all where none differs so much. Every value counts alike; of two ways that are as usual as each other the first one
        stands for most."""
        read, off = self._read([code], [units]), dict[Any, tuple[float, float]]()
        times = [math.log(time) for unit in units if (time := read[unit][0])]
        time = max(times, key=lambda one: sum(abs(one - other) <= math.log1p(NAMED_EXPOSURE) + SAME for other in times), default=0.0)
        whole = defaultdict[Any, float](float)
        for unit in units:
            for kind, part in read[unit][1].items():
                whole[kind] += part
        usual = max(whole, key=lambda kind: round(whole[kind], 9), default=None)
        for unit in units:
            own, mixture = read[unit]
            off[unit] = abs(math.log(own) - time) if own else 0.0, 1 - mixture.get(usual, 0.0) if mixture else 0.0
        return [unit for unit in units if off[unit][0] > math.log1p(NAMED_EXPOSURE) + SAME or off[unit][1] > NAMED_MIXTURE + SAME] or [
            unit for unit in units if max(off[unit]) > SAME]

    def _on_average(self, codes: Collection[str], first: Sequence[Unit], second: Sequence[Unit], within: bool) -> Callable[[Any], tuple[float, float]]:
        """By how much the exposure time of the first group is longer over all values (as a logarithm), and which part of its images has
        other settings: a function of what counts as taken alike, the place of an experiment, an independent value, or None."""
        if within:
            runs = self._by_experiment(codes, first, second)

            def over_runs(aside: Any) -> tuple[float, float]:
                left = [(longer, more) for place, (_, longer, more) in enumerate(runs) if place != aside]
                means = {kind: math.fsum(more.get(kind, 0.0) for _, more in left) / len(runs) for kind in {kind for _, more in left for kind in more}}
                return math.fsum(longer for longer, _ in left) / len(runs), _part(means)
            return over_runs
        read = self._read(codes, [[*first, *second]])
        times = [{unit: time for unit in side if (time := read[unit][0])} for side in (first, second)]
        mixtures = [{unit: read[unit][1] for unit in side if read[unit][1]} for side in (first, second)]
        kinds = {kind for side in mixtures for own in side.values() for kind in own}

        def means(rows: Sequence[Mapping[Unit, float]], aside: Any) -> tuple[float, float]:
            """The means of both groups; a value that is set aside counts with that of the other group."""
            a, b = (math.fsum(own.values()) / len(own) for own in rows)
            return (a + (b - rows[0][aside]) / len(rows[0]) if aside in rows[0] else a), (b + (a - rows[1][aside]) / len(rows[1]) if aside in rows[1] else b)

        def over_values(aside: Any) -> tuple[float, float]:
            a, b = means(times, aside) if all(times) else (1.0, 1.0)
            pairs = {kind: means([{unit: own.get(kind, 0.0) for unit, own in side.items()} for side in mixtures], aside) for kind in kinds} if all(mixtures) else {}
            return math.log(a / b), _part({kind: a - b for kind, (a, b) in pairs.items()})
        return over_values

    def otherwise(self, codes: Collection[str], first: Sequence[Unit], second: Sequence[Unit], within: bool) -> int:
        """Whether two groups were taken alike enough over all their values (0), or are if one experiment, or one independent value,
        counts as taken alike (1), or not (2)."""
        shift = self._on_average(codes, first, second, within)

        def alike(aside: Any) -> bool:
            longer, part = shift(aside)
            return abs(longer) <= math.log1p(EXPOSURE if within else EXPOSURE_OF_ALL) + SAME and part <= MIXTURE + SAME
        single: Iterable[Any] = range(len(first)) if within else (*first, *second)
        return 0 if alike(None) else 1 if min(len(first), len(second)) > 1 and any(map(alike, single)) else 2

    def shifted(self, first: Sequence[Unit], second: Sequence[Unit], within: bool, why: str | None) -> list[dict[str, Any]]:
        """What differs on average over all values, none set aside, in a direction: the exposure time in percent of that of the second
        group, and the part of the images with other settings, in percent, where nothing else is said of these."""
        found: list[dict[str, Any]] = []
        for code in (SETTINGS, PIXELS):
            if not self.matters(code):
                continue
            longer, part = self._on_average([code], first, second, within)(None)
            if abs(longer) > math.log1p(SAID_EXPOSURE) + SAME:
                found.append({"of": "exposure_ms", "percent": float(f"{100 * math.expm1(longer):.6g}")})
            said = why == code or (self.apart([code], first, second) if within else self.otherwise([code], first, second, False))
            if part > SAID_MIXTURE + SAME and not said:
                found.append({"of": code, "percent": float(f"{100 * part:.6g}")})
        return found

    def matters(self, code: str) -> bool:
        """Whether images differ in this respect at all."""
        return code == THRESHOLD and (not self.one_threshold or len({*self.threshold_types.values()}) > 1) or bool(self.ways.get(code)) or code == SETTINGS and len({*self.exposures.values()}) > 1

    def why_not(self, first: Sequence[Unit], second: Sequence[Unit], within: bool, *, ratios: bool = True) -> str | None:
        """Why two groups cannot be compared: other types of numbers, other stains of the nuclei, or images taken so differently in more than one experiment that
        their difference can come from it. None where they can. ``ratios``: whether the changes within experiments are ratios, which do
        not depend on the scale of each experiment."""
        if not self.on_one_threshold([*first, *second], within):
            return THRESHOLD
        for code in UNITS:
            if self.ways.get(code) and not (self.same_types(first, second, within, [code]) and (ratios or self.on_one_scale([*first, *second]))):
                return code
        codes = [code for code in (SETTINGS, PIXELS) if self.matters(code)]
        if not codes or self.otherwise(codes, first, second, within) < 2:
            return None
        # Named is the respect in which they differ, or the first where only both together do.
        return next((code for code in codes if self.otherwise([code], first, second, within) > 1), codes[0])

    def named(self, code: str, first: Sequence[Unit], second: Sequence[Unit], refused: bool) -> list[str]:
        """The experiments to be named: those that differ much, or all that differ at all where many small differences add up."""
        codes = [code] if self.apart([code], first, second) or not refused else [SETTINGS, PIXELS]
        return self.apart(codes, first, second) or [name for name, longer, more in self._by_experiment(codes, first, second) if refused and (abs(longer) > SAME or _part(more) > SAME)]

    def days(self, units: Sequence[Unit]) -> bool:
        """Whether two groups have a day in common, or no known one."""
        way, days = self.ways[DAYS][0], defaultdict[str, set[Any]](set)
        for unit in units:
            days[unit.group].update(way[fid] for fid in self.images[unit.group, unit.unit] if fid in way)
        known = [own for own in days.values() if own]
        return len(known) < 2 or bool(set.intersection(*known))

    def joins(self, group: Sequence[Unit], third: Sequence[Unit]) -> bool:
        """Whether a third group can join this one to another: taken alike in every experiment."""
        return self.same_types(group, third, True) and not self.apart((SETTINGS, PIXELS), group, third)


def _otherwise(taken: Taken, own: Compared, runs: Collection[str]) -> list[Unit]:
    """The values that a difference in a part of the settings concerns: in the named experiments (``runs``) those of both groups; of
    independent ones those that were taken in another way than most."""
    values = [*own.first, *own.second]
    return [unit for unit in values if str(unit.block) in runs] if own.within else taken.unlike_most(SETTINGS, values)


def differences(taken: Taken, of: Mapping[str, Sequence[Unit]], compared: Callable[[str, str], Compared], wanted: Sequence[tuple[str, str]]) -> list[dict[str, Any]]:
    """What the figure says about how the groups of its ``wanted`` differences were taken, the weightiest first: a ``code``, the
    groups concerned (``conditions``), those they differ from (``others``) and the experiments in which they do (``units``).
    ``values``: where a part of the settings differs, the values that it concerns, by group and name (``_otherwise``). They are
    drawn hollow and can be left out."""
    groups, found = list(of), list[dict[str, Any]]()
    for code in (*MATTERS, DAYS):
        items: dict[tuple[str, tuple[str, ...], tuple[str, ...]], list[str]] = defaultdict(list)
        against: dict[tuple[str, tuple[str, ...], str], list[str]] = defaultdict(list)
        for a, b in wanted if taken.matters(code) else ():
            own = compared(a, b)
            if own.beside:
                continue  # Each of them stands beside the group that joins them, taken alike.
            if code == DAYS:
                days = [taken.days(side) for side in ([[a, b] for a, b in zip(own.first, own.second, strict=True)] if own.within else [[*own.first, *own.second]])]
                if not any(days):
                    against[code, (), a].append(b)
                continue
            some = tuple(sorted(taken.named(code, own.first, own.second, own.why == code))) if own.within and code not in (THRESHOLD, *UNITS) else ()
            if own.why == code:
                against[code, some, a].append(b)
            elif code not in (THRESHOLD, *UNITS) and (some if own.within else taken.otherwise([code], own.first, own.second, False)):
                against[code + ("_in_units" if code == SETTINGS and own.within else "_in_part"), some, a].append(b)
        # Groups that differ in the same way from the same others share a sentence.
        for (name, units, group), others in against.items():
            items[name, units, tuple(others)].append(group)
        for (name, units, whom), members in sorted(items.items(), key=lambda item: item[0][0] != code):
            item: dict[str, Any] = {"code": name, "conditions": members, "others": list(whom), "units": list(units)}
            if name in (SETTINGS + "_in_units", SETTINGS + "_in_part") and brightness_decided():
                item["values"] = [*map(list, sorted({(unit.group, unit.unit) for a in members for b in whom for unit in _otherwise(taken, compared(a, b), units)}))]
                item["units"] = item["units"] or sorted({name for _, name in item["values"]})
            found.append(item)
    for code, images in taken.recorded.items():
        # Groups without any record beside groups that have one: whether they were taken alike cannot be read.
        known = [group for group in groups if any(fid in images for unit in of[group] for fid in taken.images[group, unit.unit])]
        if known and (unknown := [group for group in groups if group not in known]):
            found.append({"code": UNKNOWN, "conditions": unknown, "others": known, "units": [], "of": code})
    return found


def shifts(taken: Taken, compared: Callable[[str, str], Compared], wanted: Iterable[tuple[str, str]]) -> list[dict[str, Any]]:
    """What the legend and Methods say of settings that differ on average (``Taken.shifted``) for every ``wanted`` difference; for one
    through a third group between each of the two and this one."""
    found: list[dict[str, Any]] = []
    for a, b in wanted:
        own = compared(a, b)
        pairs = [(a, b, own.first, own.second)] if not own.beside else [(group, side[0].group, values, side) for group, values, side in zip((a, b), (own.first, own.second), own.beside, strict=True)]
        for group, other, first, second in pairs:
            items = [{"condition": group, "other": other, **item} for item in taken.shifted(first, second, own.within, own.why)]
            found += [item for item in items if item not in found]
    return found


def with_other_settings(found: Iterable[Mapping[str, Any]]) -> set[tuple[str, str]]:
    """The values, by group and name, that ``differences`` names because a part of the settings differs."""
    return {(group, name) for item in found for group, name in item.get("values", ())}
