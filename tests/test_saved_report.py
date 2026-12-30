"""A saved report is read without its tables, and each of them when it is asked for (saved_report.py)."""
import csv
import hashlib
import json
import re
import tracemalloc

import numpy as np
import pytest
from cytellect_analysis import saved_report
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.descriptive import describe_regions
from cytellect_analysis.descriptive_contracts import parse_descriptive_request
from cytellect_analysis.region_contracts import region_report_from_json, validate_region_report_policy
from cytellect_analysis.region_exports import _json, _long_rows, _write_long_rows
from cytellect_analysis.region_measurement_v2 import region_table_from_json
from cytellect_analysis.region_source import source_fingerprint
from cytellect_analysis.saved_report import SavedTable, check_report, json_pieces, read_report, table_parts
from cytellect_api.storage import read_json, write_json
from cytellect_worker.report_files import checked_outlines, write_report, write_table
from test_gfp_gated_statistics import gate, nuclear_fixture, request
from test_pixel_values import measured
from traced_memory import start_tracing


def report_of(fields):
    report, config = nuclear_fixture({fid: ("A", fid, "d1", [(value, 7) for value in range(1, count + 1)]) for fid, count in fields.items()})
    report.update(field_outcomes={fid: "measured" if count else "no_regions" for fid, count in fields.items()}, protocol_version="1.0.0", field_masks={
        fid: {"mask_revision_id": table["region_set"]["mask_revision_id"], "mask_sha256": table["mask_sha256"], "region_set_id": "nuclei",
              "source": "stardist_nuclear", "shape": table["shape_yx"], "file": {"sha256": "0" * 64, "bytes": 1}} for fid, table in report["field_tables"].items()})
    return report, config


FIELDS = {"f1": 3, "a_field": 1, "f-2": 40, "none": 0, "last": 2}


def in_one_line(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def as_on_windows(path, value):
    write_json(path, value)
    # On Windows the text already has these line ends.
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))


@pytest.mark.parametrize("writer", [write_json, _json, as_on_windows, in_one_line])
def test_a_report_read_table_by_table_is_the_report(tmp_path, writer):
    """As the worker writes it, as an export does, as both do on Windows, and in one line, as nobody does now."""
    report, _ = report_of(FIELDS)
    report["field_tables"]['f"4\\'] = report["field_tables"].pop("last")  # any name, though the product gives none like this
    report["recipe"] = {**report["recipe"], "label": 'a "field_tables": {\n    "f9": {'}  # what a person entered is text, wherever it stands
    file = tmp_path / "measurements.json"
    writer(file, report)
    read = read_report(file)
    assert all(isinstance(table, SavedTable) == (writer is not in_one_line) for table in read["field_tables"].values())
    assert list(read) == list(read_json(file)) and list(read["field_tables"]) == list(read_json(file)["field_tables"])
    assert {**read, "field_tables": dict(read["field_tables"])} == read_json(file) == report
    table = read["field_tables"]["f1"]
    assert (table["field_id"], len(list(table["rows"])), table.get("nothing"), len(table)) == ("f1", 3 * 3, None, len(report["field_tables"]["f1"]))
    assert "".join(json_pieces(read)) == json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    assert "".join(json_pieces(read, None)) == json.dumps(report, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    writer(file, {**report, "field_tables": {}})
    assert dict(read_report(file)["field_tables"]) == {} and read_report(file)["field_masks"] == report["field_masks"]


def test_the_tables_are_found_wherever_the_blocks_of_the_file_end(tmp_path, monkeypatch):
    report = {"first": 1, "field_tables": {f"field-{number}": {"list": [1], "rows": [{"row": row} for row in range(number)], "another": [[]]}
                                           for number in range(6)}, "last": [2]}
    write_json(tmp_path / "small.json", report)
    monkeypatch.setattr(saved_report, "_LONGEST", 40)
    for block in range(41, 161):
        monkeypatch.setattr(saved_report, "_BLOCK", block)
        read = read_report(tmp_path / "small.json")
        assert all(isinstance(table, SavedTable) for table in read["field_tables"].values()) and read == report


def test_the_files_of_a_run_are_read_like_any_other(tmp_path):
    labels = np.arange(1, 13, dtype=np.uint32).reshape(3, 4)
    tables = {}
    for fid in ("f1", "f2"):
        tables[fid] = tmp_path / f"{fid}.json"
        write_table(tables[fid], measured("3.0.0", {"a": np.ones((3, 4), np.uint8)}, labels))
    write_report(tmp_path / "measurements.json", {"kind": "x", "field_tables": {}, "last": [1]}, tables)
    read = read_report(tmp_path / "measurements.json")
    assert isinstance(read["field_tables"]["f2"], SavedTable) and read["last"] == [1] and len(list(read["field_tables"]["f2"]["rows"])) == 12


def test_a_table_is_read_strictly_in_parts_of_whole_regions(tmp_path, monkeypatch):
    report, config = report_of({"f1": 5, "none": 0})
    write_json(tmp_path / "report.json", report)
    whole = {fid: region_table_from_json(json.dumps(table)) for fid, table in report["field_tables"].items()}
    for at_once, sizes in ((10_000, [15]), (7, [6, 6, 3]), (1, [3] * 5)):  # rows; a region has one for each of three colours
        monkeypatch.setattr(saved_report, "ROWS_AT_ONCE", at_once)
        read = read_report(tmp_path / "report.json")
        parts = list(table_parts(read["field_tables"]["f1"]))
        assert [len(part.rows) for part in parts] == sizes and [row for part in parts for row in part.rows] == list(whole["f1"].rows)
        assert {part.model_copy(update={"rows": ()}) for part in parts} == {whole["f1"].model_copy(update={"rows": ()})}
        assert list(table_parts(read["field_tables"]["none"])) == [whole["none"]]
        check_report(read, config)


@pytest.mark.parametrize("protocol", ["3.0.0", "4.0.0"])
def test_the_parts_of_a_table_are_held_against_each_other(tmp_path, monkeypatch, protocol):
    """A region that is in two of them, and regions that are larger than the field together, are found in parts as in one piece."""
    labels = np.arange(1, 13, dtype=np.uint32).reshape(3, 4)
    table = measured(protocol, {"a": np.ones((3, 4), np.uint8)}, labels).model_dump(mode="json")
    monkeypatch.setattr(saved_report, "ROWS_AT_ONCE", 1)

    def read(rows):
        write_json(tmp_path / "report.json", {"field_tables": {"f1": {**table, "rows": rows}}})
        for one in (json.loads((tmp_path / "report.json").read_text(encoding="utf-8")), read_report(tmp_path / "report.json")):
            yield sum(len(part.rows) for part in table_parts(one["field_tables"]["f1"]))

    rows = table["rows"]
    assert list(read(rows)) == [12, 12]
    larger = [{**row, "area_px": row["area_px"] + (row is rows[-1]), "integrated": row["integrated"] + (row is rows[-1])} for row in rows]
    for wrong in ([*rows[:-1], rows[0]], larger):
        for calculate in (lambda: next(read(wrong)), lambda: list(read_parts(tmp_path / "report.json"))):
            with pytest.raises(ValueError, match="region_measurement_table_inconsistent"):
                calculate()


def read_parts(path):
    return table_parts(read_report(path)["field_tables"]["f1"])


def test_statistics_do_not_depend_on_the_parts(tmp_path, monkeypatch):
    """Of the measured nuclei and of those that a filter decides about."""
    report, config = nuclear_fixture()
    write_json(tmp_path / "report.json", report)
    description = parse_descriptive_request({"mode": "descriptive", "selection": {
        "source": "region", "region_set_id": "nuclei", "channel_id": "ncl", "metric": "mean", "gfp_gate": gate()}})

    def calculated(source):
        return (describe_regions(source, config["field_snapshot"], description),
                analyze_region_comparison(source, config, request(filter_=gate())))

    whole = calculated(report)
    for at_once in (10_000, 1):
        monkeypatch.setattr(saved_report, "ROWS_AT_ONCE", at_once)
        assert calculated(read_report(tmp_path / "report.json")) == whole


@pytest.mark.parametrize("value", [{}, {"b": {}, "a": [], "c": [{"z": 1, "y": [1, {"k": "ü\n"}]}]}, {"x": {2: "two", 1: "one"}}, [1.5, None, True], "text"])
def test_the_pieces_are_the_text_of_the_json(value):
    assert "".join(json_pieces(value)) == json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
    assert "".join(json_pieces(value, None)) == json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def test_a_column_that_only_a_later_row_has_is_in_the_table_of_all_rows(tmp_path):
    report, config = report_of({"f1": 2, "f2": 2})
    report["field_tables"]["f2"]["rows"][-1]["missing_pixels"] = 3
    write_json(tmp_path / "report.json", report)
    _write_long_rows(tmp_path / "rows.csv", read_report(tmp_path / "report.json"), config)
    with (tmp_path / "rows.csv").open(encoding="utf-8-sig", newline="") as stream:
        assert [row["missing_pixels"] for row in csv.DictReader(stream)] == [""] * (2 * 2 * 3 - 1) + ["3"]


def test_the_fingerprint_of_a_source_is_that_of_the_whole_report(tmp_path):
    """Saved results hold it, and an export compares it."""
    report, config = report_of(FIELDS)
    write_json(tmp_path / "report.json", report)
    source = {key: config.get(key) for key in ("recipe", "field_ids", "field_snapshot", "backgrounds", "exclusions", "review_record")}
    whole = json.dumps({"report": report, "source": source}, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    assert source_fingerprint(read_report(tmp_path / "report.json"), config) == hashlib.sha256(whole.encode()).hexdigest()


def test_a_cut_off_file_is_no_report(tmp_path):
    report, _ = report_of(FIELDS)
    write_json(tmp_path / "whole.json", report)
    text = (tmp_path / "whole.json").read_text(encoding="utf-8")
    for part in (0.2, 0.6, 0.95):
        (tmp_path / "cut.json").write_text(text[:int(len(text) * part)], encoding="utf-8")
        with pytest.raises(ValueError):
            read_report(tmp_path / "cut.json")


CHANGES = {
    "nothing": lambda r: None,
    "a value of the last row": lambda r: r["field_tables"]["f2"]["rows"][-1].update(mean="bright"),
    "a key of the last row": lambda r: r["field_tables"]["f2"]["rows"][-1].update(more=1),
    "a table of another protocol": lambda r: r["field_tables"]["f2"].update(protocol_version="2.0.0"),
    "the field of a table": lambda r: r["field_tables"]["f2"].update(field_id="f1"),
    "the outline of a table": lambda r: r["field_masks"]["f2"].update(mask_sha256="1" * 64),
    "a table that is missing": lambda r: r["field_tables"].pop("f2"),
    "a key of the report": lambda r: r.update(more=1),
    "the kind of measurement": lambda r: r.update(protocol_version="3.0.0"),
}


@pytest.mark.parametrize("name", CHANGES)
def test_a_report_is_checked_as_when_all_of_it_is_read(tmp_path, monkeypatch, name):
    monkeypatch.setattr(saved_report, "ROWS_AT_ONCE", 1)  # one region at a time
    report, config = report_of({"f1": 5, "f2": 5})
    CHANGES[name](report)
    file = tmp_path / "measurements.json"
    write_json(file, report)

    def refused(check):
        try:
            check()
        except ValueError:
            return True
        return False

    whole = refused(lambda: validate_region_report_policy(region_report_from_json(file.read_text(encoding="utf-8")), config))
    assert whole == (name != "nothing")
    assert refused(lambda: check_report(read_report(file), config)) == refused(lambda: checked_outlines(file, config)) == whole


def test_the_steps_after_an_analysis_hold_the_rows_of_one_field(tmp_path):
    """Whatever the number of fields: reading and checking a report, its rows for a table and its text for an export."""
    peaks = []
    for count in (2, 8):
        report, config = report_of({f"f{number}": 300 for number in range(count)})
        file = tmp_path / f"{count}.json"
        write_json(file, report)
        del report
        start_tracing()
        checked_outlines(file, config)
        read = read_report(file)
        assert sum(1 for _ in _long_rows(read, config)) == count * 900
        _json(tmp_path / f"again{count}.json", read)
        peaks.append(tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()
        assert read_json(tmp_path / f"again{count}.json") == read_json(file)
    assert peaks[1] < 1.3 * peaks[0]


@pytest.mark.parametrize("writer", [write_json, as_on_windows])
def test_a_file_that_is_cut_off_while_its_rows_are_read_is_an_error(tmp_path, writer):
    """Also exactly behind a row, where every row that is left is a whole one."""
    report, _ = report_of({"f1": 3})
    file = tmp_path / "report.json"
    writer(file, report)
    rows, text = read_report(file)["field_tables"]["f1"]["rows"], file.read_bytes()
    ends = [found.end() for found in re.finditer(rb"\n        \},?\r?\n", text) if rows.start < found.end() <= rows.end]
    assert len(ends) == len(list(rows)) == 9 and ends[-1] == rows.end
    for end in (rows.start, *ends[:-1], ends[0] + 30):
        file.write_bytes(text[:end])
        with pytest.raises(ValueError, match="region_measurement_table_inconsistent"):
            list(rows)
    file.write_bytes(text[:rows.end])
    assert len(list(rows)) == 9
