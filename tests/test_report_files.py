"""The tables of a run lie on disk as soon as they are made; the report is, to the byte, the one that write_json would write."""
import json
import tracemalloc

import numpy as np
import pytest
from cytellect_api.storage import read_json, write_json
from cytellect_worker.report_files import write_report, write_table
from test_pixel_values import measured
from traced_memory import start_tracing


@pytest.mark.parametrize("protocol", ["1.0.0", "2.0.0", "3.0.0", "4.0.0"])
def test_a_report_in_pieces_is_the_report_in_one(protocol, tmp_path):
    plane = np.random.default_rng(5).normal(0.1, 0.02, (40, 50)).astype(np.float32)
    labels = np.where(np.indices(plane.shape).sum(axis=0) % 9 > 2, np.indices(plane.shape)[1] // 7 + 1, 0).astype(np.uint32)
    labels[-1] = 0
    tables = {"f1": measured(protocol, {"a": plane, "b": plane[::-1] * 1e-7}, labels), "f_2": measured(protocol, {"a": plane, "b": plane}, labels * 0)}
    head = {"analysis_kind": "region-2d", "recipe": {"label": '細胞 "1"\n'}}
    tail = {"field_failures": [], "exclusions": [{"field_id": "f1"}]}
    files = {fid: tmp_path / "scratch" / f"{fid}.json" for fid in tables}
    small = {fid: write_table(files[fid], table) for fid, table in tables.items()}
    write_json(tmp_path / "one.json", {**head, "field_tables": {fid: table.model_dump(mode="json") for fid, table in tables.items()}, **tail})
    write_report(tmp_path / "pieces.json", {**head, "field_tables": small, **tail}, files)
    assert (tmp_path / "pieces.json").read_bytes() == (tmp_path / "one.json").read_bytes()
    assert len(small["f1"]["rows"]) == 2 and small["f_2"]["rows"] == []
    for fid, table in tables.items():
        assert type(table).model_validate_json(json.dumps(small[fid])).status == table.status == read_json(files[fid])["status"]
    write_json(tmp_path / "empty.json", {**head, "field_tables": {}, **tail})
    write_report(tmp_path / "nothing.json", {**head, "field_tables": {}, **tail}, {})
    assert (tmp_path / "nothing.json").read_bytes() == (tmp_path / "empty.json").read_bytes()


def test_writing_a_table_needs_no_room_for_its_rows(tmp_path):
    labels = (np.arange(200 * 200).reshape(200, 200) // 8 + 1).astype(np.uint32)
    table = measured("3.0.0", {f"c{number}": (labels % 251).astype(np.uint16) for number in range(4)}, labels)
    start_tracing()
    write_table(tmp_path / "table.json", table)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert len(table.rows) == 20_000 and peak < 1_000_000 < (tmp_path / "table.json").stat().st_size
    assert read_json(tmp_path / "table.json") == table.model_dump(mode="json")
