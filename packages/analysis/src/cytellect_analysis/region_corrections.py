"""What a saved table still says after an outline was corrected, so that only the touched regions are measured again.

The raw values of a region come from its own pixels alone, and its corrected values from its raw ones and the background, which is
one for the whole field (``measurement.corrected_values``). So the raw values of a region whose pixels did not change are taken from
the saved table, and all that follows is the same as after measuring every region: the new table does not differ by a byte.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any

import numpy as np

from .field_bands import band_rows, let_go
from .masks import Window, region_boxes
from .region_measurement_v2 import RegionMeasurementSpecType
from .regions import _array_hash, plane_hash


@dataclass(frozen=True)
class Unchanged:
    """A saved table that was measured from the same planes in the same way, and where the outlines differ from its own."""
    table: Mapping[str, Any]
    touched: frozenset[int]  # the regions that gained or lost a pixel, those that are new or gone included
    boxes: dict[int, Window]  # of the touched ones that the corrected outlines have

    @cached_property
    def planes(self) -> dict[str, Mapping[str, Any]]:
        """What the table says of the plane of each channel."""
        return {item["channel"]["channel_id"]: item for item in self.table["channel_provenance"]}

    def rows(self, specification: RegionMeasurementSpecType) -> Iterator[dict[str, Any]]:
        """The rows of the regions that were not touched, as rows of the new revision."""
        ids = {"analysis_revision_id": specification.analysis_revision_id,
               "mask_revision_id": specification.region_set.mask_revision_id}
        return ({**row, **ids} for row in self.table["rows"] if row["region_id"] not in self.touched)


def touched_regions(before: np.ndarray, after: np.ndarray) -> frozenset[int]:
    """The regions that do not have the same pixels in both."""
    found: set[int] = set()
    for rows in band_rows(before.shape):
        differs = before[rows] != after[rows]
        for labels in (before, after):
            found.update(np.unique(labels[rows][differs]).tolist())
        let_go(before, after)
    return frozenset(found - {0})


def unchanged_regions(table: Mapping[str, Any], specification: RegionMeasurementSpecType, channels: Mapping[str, np.ndarray],
                      before: np.ndarray, after: np.ndarray) -> Unchanged | None:
    """What can be taken from a saved table of the outlines ``before``. None, and everything is measured, where it was made by
    another protocol or policy, or with another pixel size, other channels or another order of them, other pixels or other outlines."""
    asked = specification.model_dump(mode="json")
    said = {name: value for name, value in asked.items() if name not in ("analysis_revision_id", "region_set", "channels", "backgrounds")}
    outlines = {"region_set_id", "source", "defining_channel_id", "label"}
    if (any(table.get(name) != value for name, value in said.items())
            or any(table["region_set"][name] != asked["region_set"][name] for name in outlines)
            or [item["channel"] for item in table["channel_provenance"]] != asked["channels"]
            or before.shape != after.shape or list(before.shape) != list(table["shape_yx"])
            or any(item["pixel_sha256"] != plane_hash(channels[item["channel"]["channel_id"]]) for item in table["channel_provenance"])
            or table["mask_sha256"] != _array_hash(before, "<u4")):
        return None
    touched = touched_regions(before, after)
    return Unchanged(table, touched, region_boxes(after, touched))
