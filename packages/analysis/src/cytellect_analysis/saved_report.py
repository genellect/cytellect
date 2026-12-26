"""A saved report (measurements.json) without the rows of its tables in memory.

A row takes about a kilobyte, and once more in every other form of it, and an analysis can have millions. So the steps after the
measurement read the report without them, and the rows one after the other from the file.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from functools import cached_property
from itertools import batched, chain, zip_longest
from pathlib import Path
from typing import IO, Any

from .region_contracts import region_report_from_json, validate_region_report_policy
from .region_measurement_v2 import RegionMeasurementTableType, region_table_from_json
from .steps import step_done

TABLES, ROWS = "field_tables", "rows"
ROWS_AT_ONCE = 10_000  # that are read strictly together: about 40 MB
# Reports are written with two spaces for every level, and no text in them holds a line break. So these are the beginnings of the
# tables, of the table of a field and of its rows, the end of a list in a table, and that of the tables. Before the next table or row
# there is a comma, and on Windows every line ends with one character more.
_PLACES = re.compile(rb'\n(?:  "%s": \{\}?|    ("(?:[^"\\]|\\.){1,400}"): \{|      "%s": \[\]?|      \]|  \})' % (TABLES.encode(), ROWS.encode()))
_ROW_ENDS, _BETWEEN = b"        }", b",\r\n"
_BLOCK, _LONGEST = 2 ** 24, 1024  # bytes: of the file that are looked at together, and of such a place
_INDENTED = json.JSONEncoder(ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2).encode
_COMPACT = json.JSONEncoder(ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode


class SavedRows:
    """The rows of a saved table. Each is read from the file when it is its turn, and none is kept."""

    def __init__(self, path: Path, start: int, end: int) -> None:
        self._path, self.start, self.end = path, start, end

    def texts(self) -> Iterator[bytes]:
        with self._path.open("rb") as stream:
            stream.seek(self.start)
            left, row = self.end - self.start, list[bytes]()
            for line in stream:
                if left <= 0:
                    break
                left -= len(line)
                row.append(line)
                if line.startswith(_ROW_ENDS):
                    yield b"".join(row).rstrip(_BETWEEN)
                    row.clear()
        if left or row:  # the file was cut off or replaced since its tables were found
            raise ValueError("region_measurement_table_inconsistent")

    def __iter__(self) -> Iterator[dict[str, Any]]:
        return map(json.loads, self.texts())

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Iterable) and all(one == two for one, two in zip_longest(self, other))


class SavedTable(Mapping[str, Any]):
    """The table of a field, whose rows are ``SavedRows``."""

    def __init__(self, path: Path, start: int, rows: SavedRows, end: int) -> None:
        self._path, self._start, self._rows, self._end = path, start, rows, end

    @cached_property
    def _around(self) -> tuple[bytes, bytes]:
        """The text before the rows, and that after them."""
        with self._path.open("rb") as stream:
            stream.seek(self._start)
            before = stream.read(self._rows.start - self._start)
            stream.seek(self._rows.end)
            return before, stream.read(self._end - self._rows.end).rstrip(_BETWEEN)

    @cached_property
    def _head(self) -> dict[str, Any]:
        head: dict[str, Any] = json.loads(b"".join(self._around))
        return {**head, ROWS: self._rows}

    def __getitem__(self, key: str) -> Any:
        return self._head[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._head)

    def __len__(self) -> int:
        return len(self._head)

    def parts(self) -> Iterator[bytes]:
        """The text of the table with the first of its regions alone, then with the next ones, until all have been in one."""
        before, after = self._around
        colours = len(self["channel_provenance"])  # every region has a row for each, one after the other
        rows = batched(self._rows.texts(), max(ROWS_AT_ONCE // colours, 1) * colours)
        for some in chain([next(rows, ())], rows):
            yield before + b",".join(some) + after


def table_parts(table: Mapping[str, Any]) -> Iterator[RegionMeasurementTableType]:
    """A table, read strictly: a saved one as several tables of some of its regions each. A table checks its own rows; that no
    region is in two of them, and that all together fit into the field, is checked here."""
    last, area = 0, 0
    for number, text in enumerate(table.parts() if isinstance(table, SavedTable) else [json.dumps(table).encode()]):
        part = region_table_from_json(text)
        areas = {row.region_id: row.area_px for row in part.rows}
        area += sum(areas.values())
        if number and (min(areas) <= last or area > part.shape_yx[0] * part.shape_yx[1]):
            raise ValueError("region_measurement_table_inconsistent")
        last = max(areas, default=0)
        step_done()
        yield part


def _places(stream: IO[bytes]) -> Iterator[tuple[int, int, re.Match[bytes]]]:
    held, offset, more = b"", 0, True
    while more:
        block = stream.read(_BLOCK)
        text, more = held + block, bool(block)
        done = end = max(len(text) - _LONGEST, 0) if more else len(text)  # what begins later is found with the next block
        for match in _PLACES.finditer(text):
            if match.start() < end:
                yield offset + match.start(), offset + match.end(), match
                done = max(done, match.end())
        held, offset = text[done:], offset + done


def _tables(path: Path) -> tuple[int, int, dict[str, SavedTable]] | None:
    """Where the tables begin and end in the file, and that of each field. None for a file that was written otherwise."""
    begin, tables = None, dict[str, SavedTable]()
    name, places = "", list[int]()  # of the table that is looked at: where it begins, its rows, and what comes after them
    with path.open("rb") as stream:
        for start, end, match in _places(stream):
            what = match[0].strip()
            if begin is None:
                if what.endswith(b"{}"):
                    return end - 2, end, {}
                if match[1] is None and what.endswith(b": {"):
                    begin = end - 1
            elif match[1] is not None or what == b"}":
                if len(places) == 3:
                    tables[name] = SavedTable(path, places[0], SavedRows(path, *places[1:]), start)
                elif places:
                    return None
                if match[1] is None:
                    return begin, end, tables
                name, places = json.loads(match[1]), [end - 1]
            elif what.endswith(b"[]"):
                places += [end - 1, end - 1]
            elif what.endswith(b"["):
                places.append(end)
            elif len(places) == 2:
                places.append(start + 1)
    return None


def read_report(path: Path) -> dict[str, Any]:
    """A saved report. Each of its tables is a ``SavedTable``."""
    if (places := _tables(path)) is None:
        whole: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return whole
    begin, end, tables = places
    with path.open("rb") as stream:
        before = stream.read(begin)
        stream.seek(end)
        report: dict[str, Any] = json.loads(before + b"{}" + stream.read())
    return {**report, TABLES: tables}


def _checked(saved: Mapping[str, Any]) -> dict[str, Any]:
    """A table that was read strictly, with the rows of its first region alone."""
    head: dict[str, Any] = {}
    for part in table_parts(saved):
        head = head or {**part.model_dump(mode="json", exclude={ROWS}),
                        ROWS: [row.model_dump(mode="json") for row in part.rows if row.region_id == part.rows[0].region_id]}
    return head


def check_report(report: Mapping[str, Any], config: Mapping[str, Any]) -> None:
    """Read a report strictly and hold it against the settings it was made with: each table by itself, and then all together."""
    heads = {fid: _checked(table) for fid, table in report[TABLES].items()}
    validate_region_report_policy(region_report_from_json(json.dumps({**report, TABLES: heads})), config)


def json_pieces(value: Any, level: int | None = 0) -> Iterator[str]:
    """The text of ``json.dumps`` with sorted keys, in pieces, so that the rows of a saved table stay out of memory: with two spaces for
    every level, or without any for ``level`` None."""
    encode, line, colon = (_COMPACT, "", ":") if level is None else (_INDENTED, "\n" + "  " * (level + 1), ": ")
    end, opened = line[:-2], False
    if isinstance(value, Mapping) and value and all(isinstance(key, str) for key in value):
        for key in sorted(value):
            yield ("," if opened else "{") + line + encode(key) + colon
            yield from json_pieces(value[key], None if level is None else level + 1)
            opened = True
        yield end + "}"
    elif isinstance(value, list | tuple | SavedRows):
        for item in value:
            yield ("," if opened else "[") + line + encode(item).replace("\n", line)
            opened = True
        yield end + "]" if opened else "[]"
    else:
        yield encode(value).replace("\n", end)
