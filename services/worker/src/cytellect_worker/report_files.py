"""The measured tables of a run, on disk as soon as they are made.

A row of a table takes about a kilobyte in memory, and once more in every other form of it. So a run holds the rows of one field
at a time: they are written as the text that they are in measurements.json, and copied into it at the end.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from cytellect_analysis.region_contracts import region_report_from_json, validate_region_report_policy
from cytellect_analysis.region_measurement_v2 import RegionMeasurementTableType
from cytellect_api.storage import clean

_text = json.JSONEncoder(ensure_ascii=False, indent=2, allow_nan=False).encode  # as write_json writes
_HERE = "\0the tables of the fields\0"  # no text that a person enters holds such a character


def write_table(path: Path, table: RegionMeasurementTableType) -> dict:
    """Write a table as ``write_json`` would. Returns it with the rows of its first region alone: enough to check a report."""
    head = clean(table.model_dump(mode="json", exclude={"rows"}))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        stream.write(_text(head).removesuffix("\n}") + ',\n  "rows": [')
        for number, row in enumerate(table.rows):
            stream.write(("," if number else "") + "\n    " + _text(clean(row.model_dump(mode="json"))).replace("\n", "\n    "))
        stream.write("\n  ]\n}" if table.rows else "]\n}")
    return {**head, "rows": [clean(row.model_dump(mode="json")) for row in table.rows if row.region_id == table.rows[0].region_id]}


def write_report(path: Path, report: Mapping, tables: Mapping[str, Path]) -> None:
    """Write a report as ``write_json`` would, with the tables of its fields from their files."""
    before, after = _text(clean({**report, "field_tables": _HERE})).split(_text(_HERE))
    with path.open("w", encoding="utf-8") as stream:
        stream.write(before + "{")
        for number, (fid, file) in enumerate(tables.items()):
            stream.write(("," if number else "") + f"\n    {_text(fid)}: ")
            with file.open(encoding="utf-8") as table:
                stream.writelines(line if first else "    " + line for first, line in _first(table))
        stream.write(("\n  }" if tables else "}") + after)


def _first(lines):
    first = True
    for line in lines:
        yield first, line
        first = False


def checked_outlines(path: Path, config: dict) -> dict:
    """A saved report that was checked as a whole, for its outlines only: which fields have a table, without what the tables hold."""
    text = path.read_text(encoding="utf-8")
    validate_region_report_policy(region_report_from_json(text), config)
    report = json.loads(text)
    return {**report, "field_tables": dict.fromkeys(report["field_tables"])}
