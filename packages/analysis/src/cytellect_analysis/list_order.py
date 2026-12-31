"""The order in which a set of images is listed: that of the list on the screen (``orderedFields``: group, experiment, name), which sends it
with the images. A set of results keeps it as ``list_order`` in its configuration. Only what is shown and written out follows it. What is
calculated reads the images in the order of their numbers, as before: sums, and the places of points, depend on it in the last digit."""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .older_results import images_listed


def listed(fields: Iterable[str], order: Sequence[str] | None) -> list[str]:
    """These images as the list has them. Without an order (sets of an earlier version, single images) nothing is moved."""
    place = {fid: index for index, fid in enumerate(order or ())}
    return sorted(fields, key=lambda fid: place.get(fid, len(place)))


def rows_listed(rows: Sequence[Mapping[str, Any]], order: Sequence[str] | None) -> list[Any]:
    """The rows of a table image by image; those of one image keep their order, and a table that names no images stays as it is."""
    if not order or not all("field_id" in row for row in rows):
        return [*rows]
    place = {fid: index for index, fid in enumerate(order)}
    return sorted(rows, key=lambda row: place.get(row["field_id"], len(place)))


def described_as_listed(result: dict[str, Any], config: Mapping[str, Any]) -> dict[str, Any]:
    """A description of every image, in the order of the list: its table, its files and, where no other order was asked for, its figure."""
    order = config.get("list_order")
    if order and images_listed():
        for name in ("plot_data", "field_summary", "missingness"):
            result[name] = rows_listed(result[name], order)
        result["selection"] = {**result["selection"], **{name: rows_listed(result["selection"][name], order) for name in ("by_field", "records")}}
    return result
