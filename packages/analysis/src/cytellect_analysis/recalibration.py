"""Areas in µm² for another pixel size, from the saved pixel counts (genellect/cytellect#337).

An area in µm² is the saved pixel count times the pixel's area, so a corrected pixel size needs no new measurement. Masks,
pixel counts, intensities and every identity stay as they are; only the size, the areas in µm² and the reason for a missing
one are replaced. The saved report is not changed: a result calculated earlier keeps the size it was calculated with.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from .regions import Calibration2D


def same_size(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    """Whether two recorded pixel sizes give the same areas, whatever says where they came from."""
    return (None if a is None else (a["pixel_size_x_um"], a["pixel_size_y_um"])) == (
        None if b is None else (b["pixel_size_x_um"], b["pixel_size_y_um"]))


def recalibrated_report(report: dict[str, Any], field_id: str, calibration: dict[str, Any] | None) -> dict[str, Any]:
    """The report as measured, with one field's areas in µm² for ``calibration``. The same report when nothing differs."""
    table = report.get("field_tables", {}).get(field_id)
    # The source counts too: two tables of one field then carry the same record and can be read together.
    if table is None or table.get("calibration") == calibration:
        return report
    size = None if calibration is None else Calibration2D.model_validate(calibration)
    changed = deepcopy(table)
    changed["calibration"] = None if size is None else size.model_dump(mode="json")
    pixel_area = None if size is None else size.pixel_size_x_um * size.pixel_size_y_um
    for row in changed["rows"]:
        row["area_um2"] = None if pixel_area is None else row["area_px"] * pixel_area
        row["area_missing_reason"] = "calibration_unknown" if pixel_area is None else None
    return {**report, "field_tables": {**report["field_tables"], field_id: changed}}
