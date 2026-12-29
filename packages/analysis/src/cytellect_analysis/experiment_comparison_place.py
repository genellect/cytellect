"""Where a stain is measured in a comparison 3.0.0: in the nucleus, or over the nucleus and the ring around it; and the ratio of the two.

The rules are stain_place.py. Here the saved tables give them the rings that were measured (stain_ring.py), and their answer is
applied to the values, before these are made comparable (experiment_comparison_brightness.py). A request that names no place is
answered from the nucleus alone, as before there were rings.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from .brightness import BrightnessDecision, brightness
from .experiment_comparison_brightness import measured_pixels
from .stain_place import cell_mean, decide_place, log2_ratio
from .stain_place_contracts import PlaceAsked, PlaceDecision

# A nucleus and one of its images.
Key = tuple[str, int]


@dataclass(frozen=True)
class Rings:
    """What was measured of every nucleus and its ring in one colour."""
    pixels: Mapping[Key, int]  # of the nucleus: those that hold a number
    ring: Mapping[Key, tuple[float | None, int]]  # the mean of the ring, and its pixels with a number


def rings_of(tables: Mapping[str, Mapping[str, Any]], ids: Mapping[str, str]) -> Rings | None:
    """``ids``: that of the colour in every image. None where an image was measured before there were rings (measurement policy 1.4.0)."""
    if any(table.get("ring") is None for table in tables.values()):
        return None
    return Rings(measured_pixels(tables, ids), {
        (fid, row["region_id"]): (row.get("ring_mean"), row["ring_px"]) for fid, table in tables.items() for row in table["rows"] if row["channel_id"] == ids[fid]})


def _key(row: Mapping[str, Any]) -> Key:
    return row["field_id"], row["region_id"]


def place_of(decision: BrightnessDecision, selected: Iterable[Mapping[str, Any]], rings: Rings | None, asked: PlaceAsked, channel: Mapping[str, Any]) -> PlaceDecision:
    """The one place of a stain in a comparison, from all nuclei that it compares (``selected``, with their measured means).
    ``channel``: its name is what the researcher or the file calls the stain."""
    if rings is None:
        return PlaceDecision(place="nucleus", found_from="not_measured", ratio=None, read=0, nuclei=0)
    inside, around = [], []
    for row in selected:
        ring, of = rings.ring[_key(row)][0], decision.images[row["field_id"]]
        inside.append(brightness(row["value"], of))
        around.append(math.nan if ring is None else brightness(ring, of))
    return decide_place(np.array(inside), np.array(around), above_background=decision.basis == "above_background",
                        name=channel.get("stain") or channel.get("label"), chosen=None if asked == "automatic" else asked)


def over_cells(rows: Iterable[dict[str, Any]], rings: Rings) -> None:
    """Gives every row the mean over its nucleus and the ring, as measured; that of the nucleus alone where it has no ring."""
    for row in rows:
        ring, pixels = rings.ring[_key(row)]
        row["value"] = cell_mean(row["value"], rings.pixels[_key(row)], ring, pixels)


def as_ratios(rows: Iterable[Mapping[str, Any]], rings: Rings | None, backgrounds: Mapping[str, float | None]) -> list[dict[str, Any]]:
    """The observations with log2 of how much brighter the nucleus is than its ring, both above the background of their image,
    and with the reason where nothing can be divided."""
    found = []
    for row in rows:
        inside, background = row["value"], backgrounds.get(row["field_id"])
        ring = None if rings is None else rings.ring[_key(row)][0]
        value = log2_ratio(inside, ring, background)
        reason = (None if value is not None else row.get("missing_reason") if inside is None else "ring_not_measured" if rings is None else "no_ring" if ring is None
                  else "background_not_established" if background is None else "not_above_background")
        found.append({**row, "value": value, "missing_reason": reason})
    return found
