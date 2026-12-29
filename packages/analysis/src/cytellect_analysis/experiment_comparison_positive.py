"""Positive and negative nuclei in a comparison 3.0.0: from the brightness inside every nucleus to a number for every image.

The rule is positive_nuclei.py; it judges the brightness as it is compared (experiment_comparison_brightness.py). ``Nuclei``
holds everything that a limit does not change, so moving it means deciding and counting again, not reading.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .brightness import BrightnessDecision, taken_alike
from .descriptive_contracts import FieldSummarySelection
from .field_summary import FieldInput
from .field_summary_source import field_observations
from .positive_nuclei import FEW, Found, find_limits, find_limits_alike, place_limits
from .positive_nuclei_contracts import VERSION_ALIKE, PositiveDecision, PositiveUnit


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
    control: str | None  # the group without the first antibody
    # The limits as the rule finds them: a slider that moves does not look for them again.
    found: Found


@dataclass(frozen=True)
class Judged:
    """What the limits of one position of the slider say."""
    decision: PositiveDecision
    limits: np.ndarray  # of every nucleus
    positive: np.ndarray  # of every nucleus
    units: list[int]  # the place in ``Nuclei.units`` of every limit of the decision


def nuclei_of(decision: BrightnessDecision, selected: Sequence[Mapping[str, Any]], conditions: Sequence[str], fields: list[FieldInput], protocol: str,
              control: str | None = None) -> Nuclei:
    """``selected``: the nuclei that are compared, with their measured and their compared brightness, and those of the ``control``
    without the first antibody. ``conditions``: the groups in the order of the figure, with the control. ``protocol``: the rule that
    is asked for."""
    of = {row["field_id"]: (row["condition"], row["experimental_unit"], None if row["pair"] else row["condition"]) for row in selected}
    images = sorted(of)
    held: dict[tuple[str, str], set[str]] = defaultdict(set)
    for group, name, alone in of.values():
        held[name, alone or ""].add(group)
    place, keys = {fid: index for index, fid in enumerate(images)}, sorted(held)
    units, groups = [(name, sorted(held[name, alone], key=list(conditions).index)) for name, alone in keys], [of[fid][0] for fid in images]
    image, unit = np.array([place[row["field_id"]] for row in selected]), np.array([keys.index((of[fid][1], of[fid][2] or "")) for fid in images])
    brightness, group, above = np.array([row["value"] for row in selected], dtype=np.float64), np.array(groups)[image], decision.basis == "above_background"

    def values(where: np.ndarray) -> dict[str, dict[str, np.ndarray]]:
        return {str(index): {name: brightness[where & (unit[image] == index) & (group == name)] for name in own} for index, (_, own) in enumerate(units)}
    if protocol == VERSION_ALIKE:
        alike = taken_alike(decision)
        taken = np.array([alike[fid] for fid in images])
        found = find_limits_alike({int(own): values(taken[image] == own) for own in np.unique(taken[image])}, above_background=above, control=control)
    else:
        taken, found = None, find_limits(values(np.ones(image.size, bool)), above_background=above, comparable=decision.comparable, control=control)
    return Nuclei(decision, images, image, np.array([row["region_id"] for row in selected]), np.array([row["measured"] for row in selected], dtype=np.float64),
                  brightness, units, unit, groups, taken, fields, control, found)


def judge(nuclei: Nuclei, shift: float | None) -> Judged:
    """Moves the limits of all experiments by the slider, and says of every nucleus on which side it lies. Images of an experiment
    that hold only the control have no limit, and no nucleus of them is positive."""
    found = place_limits(nuclei.found, shift)
    way = np.zeros_like(nuclei.unit) if nuclei.taken is None else nuclei.taken
    limit = np.full((len(nuclei.units), int(way.max(initial=0)) + 1), np.inf)
    own = sorted(found.units, key=lambda one: (int(one.unit), getattr(one, "settings", 0)))
    for one in own:
        limit[int(one.unit), getattr(one, "settings", 0)] = one.limit
    limits = limit[nuclei.unit, way][nuclei.image]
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
    """Every nucleus that was judged, with its brightness and on which side of the limit it lies; also those of the control, where
    its experiment has a limit."""
    return [{"field_id": nuclei.images[image], "region_id": region, "condition": nuclei.groups[image], "experimental_unit": nuclei.units[unit][0],
             "measured": measured, "brightness": brightness, "limit": limit, "positive": positive}
            for image, region, unit, measured, brightness, limit, positive in zip(
                nuclei.image.tolist(), nuclei.region.tolist(), nuclei.unit[nuclei.image].tolist(), nuclei.measured.tolist(), nuclei.brightness.tolist(),
                judged.limits.tolist(), judged.positive.tolist(), strict=True) if np.isfinite(limit)]


def notes(nuclei: Nuclei, judged: Judged) -> list[dict[str, Any]]:
    """That the nuclei of an experiment do not divide into two populations, and where its limit is from; that a control was named that
    holds no nuclei; that there is no other experiment with which a limit could be compared, so that its histogram has to be looked at; and the experiments in which hardly any nucleus is positive, or none: the staining can have failed there. With
    these the images that hold the few. An experiment that was taken in several ways is named where nothing tells the limit of one of
    them, or where it divides in none."""
    decision = judged.decision
    held: dict[int, list[PositiveUnit]] = defaultdict(list)
    for index, one in zip(judged.units, decision.units, strict=True):
        held[index].append(one)
    whole = [next((one for one in those if one.found_from == "undivided"), None) or max(those, key=lambda one: one.nuclei) for those in held.values()
             if any(one.found_from == "undivided" for one in those) or not any(one.divided for one in those)]
    found: list[dict[str, Any]] = []
    for source in dict.fromkeys(own.found_from for own in whole if own.found_from not in ("own", "all_units")):
        units = [own.unit for own in whole if own.found_from == source]
        found.append({"code": "one_population", "limit_from": source, "units": [] if len(units) == len(held) else units})
    if nuclei.control is not None and nuclei.control not in nuclei.groups:
        found.append({"code": "control_without_nuclei", "conditions": [nuclei.control]})
    if decision.shift is not None or not decision.measured:
        return found
    # Limits are compared among the images that were taken alike.
    beside = Counter(getattr(one, "settings", 0) for one in decision.units)
    if nuclei.control not in nuclei.groups and (1 in beside.values() or nuclei.taken is None and not nuclei.decision.comparable):
        found.append({"code": "limit_unconfirmed"})
    # Counted where one limit was found: in each experiment, or in all of them together. The others would hide it.
    unit, counted = nuclei.unit[nuclei.image], np.array(nuclei.groups)[nuclei.image] != nuclei.control
    parts = [([], counted)] if decision.one_limit else [([nuclei.units[index][0]], counted & (unit == index)) for index in np.unique(unit[counted])]
    for none in (True, False):
        few = [(names, own) for names, own in parts if (count := (own & judged.positive).sum()) <= FEW * own.sum() and (count == 0) == none]
        if few:
            own = np.logical_or.reduce([own for _, own in few])
            images = np.bincount(nuclei.image[own & judged.positive], minlength=len(nuclei.images))
            found.append({"code": "few_positive", "units": [name for names, _ in few for name in names], "share": float(judged.positive[own].mean()),
                          "images": [nuclei.images[index] for index in np.argsort(-images, kind="stable") if images[index]]})
    return found
