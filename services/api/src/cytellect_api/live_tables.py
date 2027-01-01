"""The measured tables behind the figure that follows every correction (live_comparison.py), image by image.

A saved result never changes: what was read and checked of an image is the same for every figure that shows it. After a
correction one image has another result; the others are used as they were read, and only their place in the experiment is
new. Nothing that is calculated is kept here.
"""
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from cytellect_analysis.descriptive import CheckedTable
from cytellect_analysis.recalibration import recalibrated_report


class LiveTables:
    """Those that were used last, up to a number of rows (one for each region and colour), of about 1.2 KB each: 1,000 images of 150
    nuclei in two colours. Of an experiment with more, every answer reads again what does not fit."""
    MOST_ROWS = 300_000

    def __init__(self) -> None:
        self._held: OrderedDict[tuple, dict[str, Any]] = OrderedDict()
        self._rows = 0
        self._lock = threading.Lock()

    def report(self, result: dict[str, Any], fid: str, calibration: dict[str, Any] | None, name: str, read: Callable[[], dict[str, Any]],
               history: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        """The report of one image alone, with its areas for the pixel size that it has now, under the ``name`` that all images
        of a figure share. ``read`` gives the saved report of the result; one that has nothing of the image is not kept. ``history``: how the
        outlines of its images came about, which stands beside the report under this name."""
        size = None if calibration is None else tuple(sorted(calibration.items()))
        key = (result["id"], result["result_dir"], fid, size, name)
        with self._lock:
            if key in self._held:
                self._held.move_to_end(key)
                return self._held[key]
        report = recalibrated_report(read(), fid, calibration)
        if fid not in report["field_tables"]:
            return {**report, "field_tables": {}}
        table = report["field_tables"][fid]
        own = {**{part: report[part] for part in ("protocol_version", "measurement") if part in report}, "field_tables": {fid: CheckedTable({
            **table, "analysis_revision_id": name, "rows": [{**row, "analysis_revision_id": name} for row in table["rows"]]})},
            "field_masks": {fid: report["field_masks"][fid]}, "history": history().get(fid, {})}
        with self._lock:
            if key not in self._held:
                self._held[key] = own
                self._rows += len(table["rows"])
            while self._rows > self.MOST_ROWS and len(self._held) > 1:
                _, oldest = self._held.popitem(last=False)
                self._rows -= sum(len(held["rows"]) for held in oldest["field_tables"].values())
        return own

    def clear(self) -> None:
        with self._lock:
            self._held.clear()
            self._rows = 0
