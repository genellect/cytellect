"""Nucleolar detection in parts, where the field or its label numbers are more than a detector takes.

A nucleolus is looked for inside one nucleus. So a large field is divided between its nuclei: every part is a window that
holds some of them whole, with the surroundings that a detector reads, and nothing has to be joined at a border. In a part
the nuclei have the numbers 1, 2, 3 ...; what comes back gets the numbers of the field again.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .field_bands import let_go, scratch_plane
from .masks import region_boxes
from .region_windows import Window, by_boxes, grown
from .steps import step_done

# The largest side that every detector has always taken as a whole.
ONE_PART_SIDE = 4096
PART_PX = 3072  # nuclei whose centres lie in one square of this size make a part: with their extent it stays below that side
# Beyond what a filter reads around a pixel (a rolling ball of up to 200 px and a Gaussian), and what a crop is padded with.
AROUND_PX = 256
FLOAT_LABELS = 2 ** 24  # from here on the detectors, whose labels are 32-bit floats, cannot tell two numbers apart

# What a detector says about a nucleus, by its number, and lists whose entries name a nucleus.
_BY_NUCLEUS = ("nucleolar_states", "nucleolar_status", "nucleolar_thresholds", "indeterminate_parent_reasons")
_ENTRIES = ("review_candidates", "nuclear_candidate_exclusions", "signal_support_parents", "parent_conditioning",
            "signal_review_candidates")


@dataclass(frozen=True)
class Part:
    window: Window
    nuclei: np.ndarray  # those of the part, numbered from 1
    ids: list[int]  # the number in the field of number 1, 2, 3 ...


def needs_parts(nuclei: np.ndarray, largest: int) -> bool:
    return max(nuclei.shape) > ONE_PART_SIDE or largest >= FLOAT_LABELS


def nuclear_parts(nuclei: np.ndarray) -> Iterator[Part]:
    """The parts of a field, from its upper left to its lower right corner."""
    whole = max(nuclei.shape) <= ONE_PART_SIDE
    squares: dict[tuple[int, int], dict[int, Window]] = {}
    for number, box in region_boxes(nuclei).items():
        square = (0, 0) if whole else ((box[0].start + box[0].stop) // 2 // PART_PX, (box[1].start + box[1].stop) // 2 // PART_PX)
        squares.setdefault(square, {})[number] = box
    for _, boxes in sorted(squares.items()):
        window = (slice(0, nuclei.shape[0]), slice(0, nuclei.shape[1])) if whole else grown(
            (slice(min(box[0].start for box in boxes.values()), max(box[0].stop for box in boxes.values())),
             slice(min(box[1].start for box in boxes.values()), max(box[1].stop for box in boxes.values()))),
            AROUND_PX, nuclei.shape)
        ids = np.array(sorted(boxes), np.int64)
        seen = np.asarray(nuclei[window])
        place = np.minimum(np.searchsorted(ids, seen), len(ids) - 1)
        own = np.where(ids[place] == seen, place + 1, 0).astype(np.uint32)
        yield Part(window, own, ids.tolist())
        let_go(nuclei)


def detect_by_parts(nuclei: np.ndarray, detect: Callable[[Part, Path], tuple[np.ndarray, dict]], output: Path
                    ) -> tuple[np.ndarray, dict]:
    """What ``detect`` finds in every part: nucleoli numbered through the field, and one record.

    Entries that are the same in all parts stay where they are in the record of a part; what differs is under ``parts``.
    """
    nucleoli = scratch_plane(nuclei.shape, np.uint32, output / "nucleoli-of-parts.npy")
    merged: dict[str, Any] = {"parent_ids": {}, "objects": {}}
    own: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    last = 0
    for number, part in enumerate(nuclear_parts(nuclei)):
        with by_boxes():
            labels, info = detect(part, output / f"part-{number + 1}")
        put = labels > 0
        nucleoli[part.window][put] = labels[put] + np.uint32(last)

        def field_number(value: Any, ids: list[int] = part.ids) -> int:
            return ids[int(value) - 1]

        info = dict(info)
        for key in _BY_NUCLEUS:
            if isinstance(info.get(key), dict):
                merged.setdefault(key, {}).update(
                    {(str(field_number(ident)) if isinstance(ident, str) else field_number(ident)): value
                     for ident, value in info.pop(key).items()})
        for key in _ENTRIES:
            if isinstance(info.get(key), list):
                merged.setdefault(key, []).extend({**_renamed(entry, field_number), "part": number + 1} for entry in info.pop(key))
        merged["parent_ids"].update({int(child) + last: field_number(parent) for child, parent in info.pop("parent_ids", {}).items()})
        merged["objects"].update({int(child) + last: {**_renamed(entry, field_number), "part": number + 1}
                                  for child, entry in info.pop("objects", {}).items()})
        if "review_candidate_count" in info:
            merged["review_candidate_count"] = merged.get("review_candidate_count", 0) + info.pop("review_candidate_count")
        own.append(info)
        parts.append({"window_yx": [[side.start, side.stop] for side in part.window], "nucleus_count": len(part.ids)})
        last += int(labels.max())
        let_go(nucleoli)
        step_done()
    common = {key: value for key, value in (own[0] if own else {}).items()
              if all(key in info and info[key] == value for info in own)}
    for part_record, info in zip(parts, own, strict=True):
        part_record.update({key: value for key, value in info.items() if key not in common})
    return nucleoli, {**common, **{key: value for key, value in merged.items() if value or key not in ("parent_ids", "objects")},
                      "nucleolar_states": merged.get("nucleolar_states", {}), "parts": parts}


def _renamed(entry: dict[str, Any], field_number: Callable[[Any], int]) -> dict[str, Any]:
    entry = dict(entry)
    if entry.get("parent_id") is not None:
        entry["parent_id"] = field_number(entry["parent_id"])
    if "parent_ids" in entry:
        entry["parent_ids"] = [field_number(parent) for parent in entry["parent_ids"]]
    return entry
