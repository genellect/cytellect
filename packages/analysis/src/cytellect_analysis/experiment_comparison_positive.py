"""Positive and negative nuclei in a comparison 3.0.0: from the brightness inside every nucleus to a number for every image.

The rule is positive_nuclei.py; it judges the brightness as it is compared (experiment_comparison_brightness.py). ``Nuclei``
holds everything that a limit does not change, so moving it means deciding and counting again, not reading.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .brightness import BrightnessDecision, taken_alike
from .descriptive_contracts import FieldSummarySelection
from .field_summary import FieldInput
from .field_summary_source import field_observations
from .positive_nuclei import decide_positive, decide_positive_alike
from .positive_nuclei_contracts import VERSION_ALIKE, PositiveDecision, PositiveDecisionAlike, PositiveUnit


@dataclass(frozen=True)
class Nuclei:
    """The nuclei that are judged, in columns, with the images that hold them."""
    decision: BrightnessDecision
    images: list[str]
    image: np.ndarray  # the place in ``images`` of the image of every nucleus
    region: np.ndarray
    measured: np.ndarray
    brightness: np.ndarray
    # Every experiment (or animal) with its groups, and that of every image: an animal is one of its group, also where
    # animals of two groups have the same number.
    units: list[tuple[str, list[str]]]
    unit: np.ndarray  # the place in ``units`` of every image
    groups: list[str]  # of every image
    # The way in which every image was taken (brightness.taken_alike), where each has limits of its own; None before 1.1.0.
    taken: np.ndarray | None
    # All images of the analysis with all their nuclei, also those that are not judged.
    fields: list[FieldInput]


@dataclass(frozen=True)
class Judged:
    """What the limits of one position of the slider say."""
    decision: PositiveDecision | PositiveDecisionAlike
    limits: np.ndarray  # of every nucleus
    positive: np.ndarray  # of every nucleus
    units: list[int]  # the place in ``Nuclei.units`` of every limit of the decision


def nuclei_of(decision: BrightnessDecision, selected: Sequence[Mapping[str, Any]], conditions: Sequence[str], fields: list[FieldInput], protocol: str) -> Nuclei:
    """``selected``: the nuclei that are compared, with their measured and their compared brightness. ``conditions``: the
    groups in the order of the figure. ``protocol``: the rule that is asked for."""
    of = {row["field_id"]: (row["condition"], row["experimental_unit"], None if row["pair"] else row["condition"]) for row in selected}
    images = sorted(of)
    held: dict[tuple[str, str], set[str]] = defaultdict(set)
    for group, name, alone in of.values():
        held[name, alone or ""].add(group)
    place, units = {fid: index for index, fid in enumerate(images)}, sorted(held)
    alike = taken_alike(decision) if protocol == VERSION_ALIKE else None
    return Nuclei(decision, images, np.array([place[row["field_id"]] for row in selected]), np.array([row["region_id"] for row in selected]),
                  np.array([row["measured"] for row in selected], dtype=np.float64), np.array([row["value"] for row in selected], dtype=np.float64),
                  [(name, sorted(held[name, alone], key=list(conditions).index)) for name, alone in units],
                  np.array([units.index((of[fid][1], of[fid][2] or "")) for fid in images]), [of[fid][0] for fid in images],
                  None if alike is None else np.array([alike[fid] for fid in images]), fields)


def judge(nuclei: Nuclei, shift: float) -> Judged:
    """Finds the limits of all experiments, moves them by the slider, and says of every nucleus on which side it lies."""
    unit, group, above = nuclei.unit[nuclei.image], np.array(nuclei.groups)[nuclei.image], nuclei.decision.basis == "above_background"

    def values(where: np.ndarray) -> dict[str, dict[str, np.ndarray]]:
        return {str(index): {name: nuclei.brightness[where & (unit == index) & (group == name)] for name in groups} for index, (_, groups) in enumerate(nuclei.units)}
    found: PositiveDecision | PositiveDecisionAlike
    if nuclei.taken is None:
        way = np.zeros_like(unit)
        found = decide_positive(values(way == 0), above_background=above, comparable=nuclei.decision.comparable, shift=shift)
    else:
        way = nuclei.taken[nuclei.image]
        found = decide_positive_alike({int(own): values(way == own) for own in np.unique(way)}, above_background=above, shift=shift)
    own = sorted(found.units, key=lambda one: (int(one.unit), getattr(one, "settings", 0)))
    limit = np.full((len(nuclei.units), int(way.max(initial=0)) + 1), np.nan)
    for one in own:
        limit[int(one.unit), getattr(one, "settings", 0)] = one.limit
    limits = limit[unit, way]
    named = [one.model_copy(update={"unit": nuclei.units[int(one.unit)][0]}) for one in own]
    return Judged(found.model_copy(update={"units": named}), limits, nuclei.brightness > limits, [int(one.unit) for one in own])


def observations(nuclei: Nuclei, judged: Judged, snapshot: Mapping[str, Any], fields: Sequence[dict[str, Any]], selection: FieldSummarySelection,
                 reasons: Mapping[str, str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """One observation for every image, as a gate gives them, and the sources of the images with the numbers behind it."""
    held: dict[str, dict[int, bool]] = defaultdict(dict)
    for image, region, positive in zip(nuclei.image.tolist(), nuclei.region.tolist(), judged.positive.tolist(), strict=True):
        held[nuclei.images[image]][region] = positive
    inputs: list[FieldInput] = [{**field, "regions": [{**region, "positive": held[field["field_id"]].get(region["region_id"])} for region in field["regions"]]}
                                for field in nuclei.fields]
    sources = [{**field} for field in fields]
    return field_observations(snapshot, sources, inputs, selection, reasons), sources


def ledger(nuclei: Nuclei, judged: Judged) -> list[dict[str, Any]]:
    """Every nucleus that was judged, with its brightness and on which side of the limit it lies."""
    return [{"field_id": nuclei.images[image], "region_id": region, "condition": nuclei.groups[image], "experimental_unit": nuclei.units[unit][0],
             "measured": measured, "brightness": brightness, "limit": limit, "positive": positive}
            for image, region, unit, measured, brightness, limit, positive in zip(
                nuclei.image.tolist(), nuclei.region.tolist(), nuclei.unit[nuclei.image].tolist(), nuclei.measured.tolist(), nuclei.brightness.tolist(),
                judged.limits.tolist(), judged.positive.tolist(), strict=True)]


def notes(judged: Judged) -> list[dict[str, Any]]:
    """That the nuclei of an experiment do not divide into two populations, and where its limit is from: of one that was taken in
    several ways where they divide in none, and by the way that holds most of them."""
    held: dict[int, list[PositiveUnit]] = defaultdict(list)
    for unit, one in zip(judged.units, judged.decision.units, strict=True):
        held[unit].append(one)
    whole = [max(those, key=lambda one: one.nuclei) for those in held.values() if not any(one.divided for one in those)]
    found = []
    for source in dict.fromkeys(one.found_from for one in whole if one.found_from != "all_units"):
        units = [one.unit for one in whole if one.found_from == source]
        found.append({"code": "one_population", "limit_from": source, "units": [] if len(units) == len(held) else units})
    return found
