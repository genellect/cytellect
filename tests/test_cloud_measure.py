"""The first cloud measurement (scripts/cloud_measure.py, infra/modal_measure.py) without a cloud.

It will spend money, so most of this is about when it must not start, must stop, or must not decide. No connection leaves
this machine and the provider's SDK is not imported; every record here is invented and only checks a rule's arithmetic.
"""
import ast
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    assert spec is not None and spec.loader is not None
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool, baseline = script("cloud_measure"), script("baseline")
COMMIT, SECOND_TIME = "a" * 40, tool.FAST_PATHS
PRICES = {"L4": 1, "A10": 2, "L40S": 3}  # invented, and no price of anything


@pytest.fixture(autouse=True)
def _one_baseline(monkeypatch):
    monkeypatch.setitem(sys.modules, "baseline", baseline)  # tests/test_baseline.py loads one of its own


# --- the rules (2 to 6 of units-analysis.md, M1-1, and 1 to 5 of M1-2), just inside and just outside of each limit -----

def write(folder, kind, runs, version=COMMIT, **more):
    """Invented records: run -> its parts, or the code of a failure."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"{kind}.jsonl").open("a", encoding="utf-8") as stream:
        for run, parts in runs.items():
            failed = isinstance(parts, str)
            stream.write(json.dumps({
                "schema": tool.SCHEMA, "kind": kind, "at": "2027-01-05T00:00:00Z", "run": run, "parts": {} if failed else parts,
                "ok": not failed, "code": parts if failed else None, "machine": {"cpu": "", "gpu": None},
                "version": version, **more}) + "\n")


SAME = {"cellpose/A01/cell": "0" * 64}  # what every GPU detected, but where a test says otherwise


def on_a_gpu(folder, seconds, runs, outlines=SAME):
    """Records of runs on a GPU: ``seconds`` until the model was loaded on the slowest cold container, and for the longest
    image in a row."""
    start, image = seconds
    for run in runs:
        number = int(run[-1])
        images = {name: 0.001 for name in baseline.listed("cellpose")}
        parts = ({"health": start - 1.5 - 3 + number, "server": 0.5, "model": 1.5, **images} if "/cold/" in run
                 else {"model": 0.001, **images, "4DNFI7FAWT6C": image - 3 + number})
        write(folder, "gpu", {run: {name: round(value, 6) for name, value in parts.items()}}, outlines=outlines)


def runs_of(gpu):
    return [run for run in tool.RUNS["gpu"] if run.startswith(f"{gpu}/")]


def measured(folder, *, cold=10.0, slower=2, awake=100.0, longest=20.0, peak=2000, gap=0.5, lost=0, api=0.2, database=0.002,
             r2=1.0, tigris=1.0, lost_r2=0, lost_tigris=0, lacking=None, fast_paths=SECOND_TIME, leave_out=(), **gpus):
    """A folder with every record. ``slower`` cold starts take longer than ``cold``, so that the 38th of 40 is ``cold``
    with 2 of them; one speed of the storage takes ``r2`` and ``tigris``, all others are the same. ``gpus`` are the seconds
    of ``on_a_gpu`` for each type."""
    def cold_start(number):
        return {"handover": 0.1, "container": 1.0, "python": 2.0, "fiji": 3.0, "answer": 3.5,
                "total": 999.0 if number <= slower else cold}

    def speeds(provider, lost):
        for index, run in enumerate(run for run in tool.RUNS["storage"] if run.startswith(provider) and "/features/" not in run):
            special = run.startswith(f"{provider}/container/get-0.1mb/")
            yield run, "get_failed" if index < lost else {
                "first_byte": 0.1, "all": {"r2": r2, "tigris": tigris}[provider] if special else 1.0}

    kinds = {
        "start": {f"cold/{n}": cold_start(n) for n in range(1, 41)},
        "cpu": {f"{name}/{n}": {"in_a_row": awake - n + 1 if name == "actd" else 9999.0, "longest": longest - n + 1}
                for name in ("actd", "large") for n in (1, 2, 3)},
        "dispatch": {f"job/{n}": "hand_over_failed" if n > 54 - lost else {} if n <= 9 else {"gap": gap} for n in range(1, 55)},
        "network": {**{f"api/{n}": {"api": api} for n in range(1, 201)},
                    **{f"database/{n}": {"database": database} for n in range(1, 201)}},
        "storage": {**{f"{provider}/features/{name}": "not_supported" if (provider, name) == lacking else {}
                       for provider in tool.PROVIDERS for name in tool.FEATURES},
                    **dict(speeds("r2", lost_r2)), **dict(speeds("tigris", lost_tigris))}}
    for kind, runs in kinds.items():
        write(folder, kind, {run: parts for run, parts in runs.items() if run not in leave_out},
              **({"fast_paths": fast_paths} if kind in ("start", "cpu") else {}),
              **({"peak_rss_mb": peak} if kind == "cpu" else {}))
    for gpu in tool.GPUS:
        on_a_gpu(folder, gpus.get(gpu, SLOW), [run for run in runs_of(gpu) if run not in leave_out])
    return folder


def decided(folder, prices=PRICES):
    found, records = {}, tool.Records(folder, {gpu: tool.Decimal(price) for gpu, price in prices.items()})
    for name, rule in tool.RULES:
        records.versions = set()
        try:
            found[name] = rule(records)[0]
        except tool.Undecided:
            found[name] = None
    return found


(COLD, STAGING, PRODUCTION, ALL, HAND_OVER, K15, LIMIT, MEMORY, DETECTION, GPU, GPU_COUNT, GPU_LIMIT, STORAGE,
 WAKE) = (name for name, _ in tool.RULES)
GPU_SETTINGS = {DETECTION, GPU, GPU_COUNT, GPU_LIMIT}
# Seconds until a loaded model, and of an image: SLOW fits into 150 s on four containers, TOO_SLOW does not.
SLOW, TOO_SLOW = (20.0, 18.0), (20.0, 50.0)
ALONE = {"A10": TOO_SLOW, "L40S": TOO_SLOW}  # leaves L4
LIMITS = {
    "PF-07: 14 s": (COLD, {"cold": 14.0}, "合格", {"cold": 14.0001}, "不合格"),
    "PF-07: 2 and 3 of 40 slower": (COLD, {"slower": 2}, "合格", {"slower": 3}, "不合格"),
    "n: 9 and 10": (STAGING, {"awake": 405.0}, "9", {"awake": 405.0001}, "10"),
    # 55 - 13.1 is exactly 41.9 here, and 377.1 / 41.9 exactly 9; with binary fractions n would be 10.
    "n: decimal seconds": (STAGING, {"cold": 13.1, "awake": 377.1}, "9", {"cold": 13.1, "awake": 377.2}, "10"),
    "n: 27 and 28": (STAGING, {"awake": 1215.0}, "27", {"awake": 1215.0001}, "オーナーが決める"),
    "n in production": (PRODUCTION, {"awake": 1215.0}, "27", {"awake": 1215.0001}, "28"),
    "all fields: n = 27": (ALL, {"awake": 1215.0}, "変えない", {"awake": 1216.0}, "オーナーに示す案：61 秒"),
    "all fields: S = 55 s": (ALL, {"cold": 54.0, "awake": 27.0}, "変えない", {"cold": 55.0, "awake": 27.0}, "オーナーに示す案：61 秒"),
    "gap: 1.0 s": (HAND_OVER, {"gap": 1.0}, "push", {"gap": 1.0001}, "pull"),
    "hand-over: 0 and 1 of 54 failed": (HAND_OVER, {"lost": 0}, "push", {"lost": 1}, "pull"),
    "API: 3 trips in 1.5 s": (HAND_OVER, {"api": 0.5}, "push", {"api": 0.5001}, "pull"),
    "database: 5 ms": (K15, {"database": 0.005}, "段階 4 のまま", {"database": 0.0051}, "段階 2 に早める"),
    "one image: 90 s": (LIMIT, {"longest": 90.0}, "変えない", {"longest": 90.0001}, "180 秒では足りない"),
    "memory: 3.2 GiB": (MEMORY, {"peak": 3276}, "変えない", {"peak": 3277}, "`memory` を `(6144, 7168)`"),
    "storage: 1.2 times": (STORAGE, {"r2": 0.7, "tigris": 0.84}, "Tigris", {"r2": 0.7, "tigris": 0.8401}, "R2"),
    "storage: failures": (STORAGE, {"lost_r2": 1, "lost_tigris": 1}, "Tigris", {"lost_r2": 1, "lost_tigris": 2}, "R2"),
    "wake: 3 s": (WAKE, {"cold": 3.0}, "画像を選んだ時", {"cold": 3.0001}, "画像を選んだ時と、解析の画面を開いた時"),
    # s + ceil(18 / n) * t + 40 <= 150: with 4 containers 5 t, with 3, 2 and 1 of them 6, 9 and 18 t.
    "GPU: 150 s on 4 containers, s": (GPU, {**ALONE, "L4": (60.0, 10.0)}, "L4", {**ALONE, "L4": (60.0001, 10.0)}, "オーナーが決める"),
    "GPU: 150 s on 4 containers, t": (GPU, {**ALONE, "L4": (60.0, 10.0)}, "L4", {**ALONE, "L4": (60.0, 10.0001)}, "オーナーが決める"),
    "GPU: 1 and 2 containers": (GPU_COUNT, {**ALONE, "L4": (20.0, 5.0)}, "1", {**ALONE, "L4": (20.0, 5.0001)}, "2"),
    "GPU: 2 and 3 containers": (GPU_COUNT, {**ALONE, "L4": (20.0, 10.0)}, "2", {**ALONE, "L4": (20.0, 10.0001)}, "3"),
    "GPU: 3 and 4 containers": (GPU_COUNT, {**ALONE, "L4": (50.0, 10.0)}, "3", {**ALONE, "L4": (50.0, 10.0001)}, "4"),
    "GPU: 4 containers and none": (GPU_COUNT, {**ALONE, "L4": (60.0, 10.0)}, "4", {**ALONE, "L4": (60.0, 10.0001)}, "オーナーが決める"),
    # With the prices 1 and 2: 10 for an image on L4, and 11 or a little more on A10, which is faster.
    "GPU: a price within 10 %": (GPU, {"L4": (20.0, 10.0), "A10": (20.0, 5.5), "L40S": TOO_SLOW}, "A10",
                                 {"L4": (20.0, 10.0), "A10": (20.0, 5.5001), "L40S": TOO_SLOW}, "L4"),
    "GPU: 60 s for an image": (GPU_LIMIT, dict.fromkeys(tool.GPUS, (20.0, 60.0)), "変えない",
                               {**dict.fromkeys(tool.GPUS, (20.0, 60.0)), "A10": (20.0, 60.0001)}, "A10 では 180 秒に余裕がない"),
    **{f"storage: {name}": (STORAGE, {}, "Tigris", {"lacking": ("tigris", name)}, "R2") for name in tool.FEATURES},
}


@pytest.mark.parametrize("limit", LIMITS)
def test_a_rule_changes_its_answer_just_over_its_limit(limit, tmp_path):
    setting, inside, answer, outside, other = LIMITS[limit]
    assert decided(measured(tmp_path / "inside", **inside))[setting].startswith(answer)
    assert decided(measured(tmp_path / "outside", **outside))[setting].startswith(other)
    if limit == "wake: 3 s":
        assert decided(tmp_path / "inside")[setting] == answer


def decide(folder):
    return tool.main(["decide", str(folder), *(option for gpu, price in PRICES.items() for option in ("--price", f"{gpu}={price}"))])


def test_complete_records_decide_every_setting(tmp_path, capsys):
    assert decide(measured(tmp_path)) == 0
    table = capsys.readouterr().out
    assert table.count("\n| ") == len(tool.RULES) and "決めない" not in table
    assert "n = ceil(W ÷ (60 - S - 5)) = 3" in table  # 100 s in 45 s
    assert "38 番目が 10 秒" in table and "`answer` 3.5、`fiji` 3、`python` 2、`container` 1、`handover` 0.1" in table
    assert f"- `start`：40 件、失敗 0。2027-01-05T00:00:00Z から 2027-01-05T00:00:00Z。コミット {COMMIT}" in table


@pytest.mark.parametrize("lost, settings", [
    ("cold/40", {COLD, STAGING, PRODUCTION, ALL, WAKE}),
    ("actd/2", {STAGING, PRODUCTION, ALL, LIMIT, MEMORY}),
    ("large/3", {LIMIT, MEMORY}),
    ("job/54", {HAND_OVER}),
    ("api/200", {HAND_OVER}),
    ("database/1", {K15}),
    ("r2/pc/put-25mb-18-at-once/5", {STORAGE}),
    ("tigris/features/cors", {STORAGE}),
    ("L4/cold/1", GPU_SETTINGS),
    ("L40S/awake/3", GPU_SETTINGS),
])
def test_one_missing_record_keeps_its_settings_open(lost, settings, tmp_path, capsys):
    folder = measured(tmp_path, leave_out={lost})
    assert {name for name, value in decided(folder).items() if value is None} == settings
    assert decide(folder) == 1
    shown = capsys.readouterr()
    assert f"（{lost} など）" in shown.out and f"{len(settings)} of {len(tool.RULES)} settings are not decided" in shown.err


@pytest.mark.parametrize("spoil, reason", [
    (lambda lines: [], "40 回のうち、40 回の記録がない"),
    (lambda lines: [*lines, lines[0]], "同じ回が 2 つある（cold/1）"),
    (lambda lines: [*lines[:-1], lines[-1][:80]], "40 行目が、この道具の記録ではない"),
    (lambda lines: [*lines, "null"], "41 行目が、この道具の記録ではない"),
    (lambda lines: [line.replace('"total": 10.0', '"total": NaN') for line in lines], "この道具の記録ではない"),
    (lambda lines: [line.replace('"total": 10.0', '"total": -1.0') for line in lines], "この道具の記録ではない"),
    (lambda lines: [line.replace('"total": 10.0', '"other": 10.0') for line in lines], "`total` の秒数がない記録がある"),
    (lambda lines: [line.replace('"ok": true', '"ok": false') for line in lines], "この道具の記録ではない"),
    (lambda lines: [lines[0].replace("a" * 40, "b" * 40), *lines[1:]], "1 つのコミットのものではない"),
    (lambda lines: [line.replace("a" * 40, "changed") for line in lines], "1 つのコミットのものではない"),
])
def test_records_that_cannot_be_trusted_decide_nothing(spoil, reason, tmp_path, capsys):
    file = measured(tmp_path) / "start.jsonl"
    file.write_text("".join(f"{line}\n" for line in spoil(file.read_text("utf-8").splitlines())), encoding="utf-8")
    assert decided(tmp_path)[COLD] is None
    assert tool.main(["decide", str(tmp_path)]) == 1
    assert reason in capsys.readouterr().out


def test_the_same_run_on_a_gpu_twice_decides_nothing(tmp_path, capsys):
    folder = measured(tmp_path)
    on_a_gpu(folder, (10.0, 10.0), ["A10/cold/2"])  # made again, because the first one was slow
    assert {name for name, value in decided(folder).items() if value is None} == GPU_SETTINGS
    assert decide(folder) == 1 and "`gpu` に、同じ回が 2 つある（A10/cold/2）" in capsys.readouterr().out


@pytest.mark.parametrize(("kind", "runs", "settings"), [
    ("storage", "tigris/", {STORAGE}), ("cpu", "", {STAGING, PRODUCTION, ALL}), ("network", "api/", {HAND_OVER}),
    ("gpu", "A10/", GPU_SETTINGS)])
def test_one_rule_never_compares_two_commits(kind, runs, settings, tmp_path):
    """Each command is of one commit, but a rule reads two of them. What reads only one of them is decided."""
    folder = measured(tmp_path)
    file = folder / f"{kind}.jsonl"
    file.write_text("".join(line.replace(COMMIT, "b" * 40) if f'"run": "{runs}' in line else line
                            for line in file.read_text("utf-8").splitlines(keepends=True)), encoding="utf-8")
    assert {name for name, value in decided(folder).items() if value is None} == settings


def test_an_empty_folder_decides_nothing(tmp_path):
    assert set(decided(tmp_path).values()) == {None}


def test_only_containers_with_the_new_paths_decide_their_number(tmp_path):
    """Rule 2: the first measurement, before K8 and K10 are in, tries the tool."""
    before = decided(measured(tmp_path / "before", fast_paths=""))
    assert {name for name, value in before.items() if value is None} == {STAGING, PRODUCTION, ALL, WAKE}
    two = decided(measured(tmp_path / "two", fast_paths="engine-start,measurement"))
    assert two[STAGING] is None and before[COLD] == "合格"


def test_failures_count_as_the_slowest(tmp_path):
    """Two failed cold starts are the 39th and 40th; a third is the 38th. A failed set leaves no W and no memory. A call that
    failed before its container answered says nothing about the paths of that container."""
    for count, answer in ((2, "合格"), (3, "不合格")):
        folder = measured(tmp_path / str(count), slower=0, leave_out={f"cold/{n}" for n in range(1, count + 1)})
        write(folder, "start", {f"cold/{n}": "no_answer" for n in range(1, count + 1)}, fast_paths="")
        assert decided(folder)[COLD].startswith(answer)
        assert (decided(folder)[STAGING] is None) == (count == 3)
    folder = measured(tmp_path / "cpu", leave_out={"actd/3"})
    write(folder, "cpu", {"actd/3": "job_memory_limit"}, fast_paths=SECOND_TIME, peak_rss_mb=None)
    assert {name for name, value in decided(folder).items() if value is None} == {STAGING, PRODUCTION, ALL, LIMIT, MEMORY}


def test_jobs_without_a_gap_are_the_first_of_nine_containers_at_most(tmp_path):
    folder = measured(tmp_path, leave_out={"job/54"})
    write(folder, "dispatch", {"job/54": {}})
    assert decided(folder)[HAND_OVER] is None


def test_memory_that_was_not_measured_is_not_little_memory(tmp_path):
    assert decided(measured(tmp_path, peak=0))[MEMORY] is None


SQUARES = np.zeros((20, 200), np.uint32)  # synthetic: 100 regions of 1 x 10 pixels, and no picture of anything
SQUARES[::2] = np.repeat(np.arange(1, 101, dtype=np.uint32).reshape(10, 10), 20, axis=1) * (np.arange(200) % 20 < 10)


def lost(count, labels=SQUARES):
    """Without the last regions."""
    return np.where(labels > labels.max() - count, 0, labels)


def recorded(folder, run, cells=SQUARES, nucleoli=SQUARES, nuclei=SQUARES > 0, image="1" * 64):
    """Synthetic label arrays, kept as `gpu` keeps the outlines of one run; returns what its line of the record says of
    them."""
    given = {"inputs": {"ncl": {"sha256": image}}, "detector": types.SimpleNamespace(model_dump=lambda mode: {})}
    run_of_the_server = {"service": {}, "precision": "float32", "runtime_packages": {}}
    record = baseline.gpu_record(
        [{**given, "id": "A01", "nuclei": None}, {**given, "id": "4DNFI7FAWT6C", "nuclei": nuclei.astype(np.uint32)}],
        [(cells, run_of_the_server), (nucleoli, run_of_the_server)])
    baseline.write(record, folder / run.replace("/", "-"), {})
    return {key.rsplit("/", 1)[0]: value["mask_sha256"] for key, value in record.values.items()}


def detecting(folder, others, first=None):
    """A folder in which one run or more detected something else than the first of L4: run -> what ``recorded`` takes."""
    outlines = recorded(folder, "L4/cold/1", **(first or {}))
    for run in tool.RUNS["gpu"]:
        on_a_gpu(folder, SLOW, [run], recorded(folder, run, **others[run]) if run in others else outlines)
    return folder


@pytest.mark.parametrize(("inside", "outside"), [
    ({"nucleoli": lost(1)}, {"nucleoli": lost(2)}),
    ({"cells": lost(1)}, {"cells": lost(2)}),
])
def test_a_type_that_detects_something_else_is_not_used(inside, outside, tmp_path, capsys):
    """Rule 1, on synthetic label arrays: level D of E1-1, 1 % of the regions and an overlap of 0.99, for every run and for
    each kind of region."""
    assert decided(detecting(tmp_path / "inside", {"A10/awake/3": inside, "L40S/cold/2": inside}))[DETECTION] == "L4、A10、L40S"
    folder = detecting(tmp_path / "outside", {"A10/awake/3": outside, "L40S/cold/2": inside})
    assert decided(folder)[DETECTION] == "L4、L40S"
    decide(folder)
    table = capsys.readouterr().out
    assert "A10（None）：1 画素も違わない／" in table and "の個数の差 2 / 100、重なりの一致 0.980000" in table


def test_cells_do_not_hide_what_changed_in_the_nucleoli(tmp_path):
    """Synthetic label arrays: two of 100 nucleoli are 0.2 % of all regions when 1,000 cells are counted with them."""
    cells = np.repeat(np.arange(1, 1001, dtype=np.uint32).reshape(10, 100), 2, axis=0)
    folder = detecting(tmp_path, {"A10/cold/1": {"cells": cells, "nucleoli": lost(2)}}, {"cells": cells})
    assert decided(folder)[DETECTION] == "L4、L40S"


def test_a_type_that_is_not_used_cannot_be_the_cheapest(tmp_path):
    folder = detecting(tmp_path, {"L4/cold/2": {"nucleoli": lost(1)}, "A10/cold/1": {"nucleoli": lost(2)}})
    assert decided(folder, {"L4": 2, "A10": 1, "L40S": 3})[GPU] == "L4"
    assert decided(folder, {"L4": 3, "A10": 1, "L40S": 2})[GPU] == "L40S"


@pytest.mark.parametrize(("others", "reason"), [
    ({"L4/awake/1": {"nucleoli": lost(2)}}, "L4 の中でも、回ごとに D を超えて違う"),
    ({"A10/cold/1": {"nucleoli": lost(1), "nuclei": lost(1) > 0}}, "別の画像か、別の核の中で検出している"),
    ({"A10/cold/1": {"nucleoli": lost(1), "image": "2" * 64}}, "別の画像か、別の核の中で検出している"),
])
def test_detections_that_cannot_be_compared_decide_nothing(others, reason, tmp_path, capsys):
    folder = detecting(tmp_path, others)
    assert {name for name, value in decided(folder).items() if value is None} >= GPU_SETTINGS
    assert decide(folder) == 1 and reason in capsys.readouterr().out


@pytest.mark.parametrize(("spoil", "reason"), [
    (lambda folder: shutil.rmtree(folder / "A10-cold-1"), "`A10/cold/1` の輪郭を読めない（FileNotFoundError"),
    (lambda folder: (folder / "A10-cold-1/outlines.npz").write_bytes(b""), "`A10/cold/1` の輪郭を読めない（SystemExit"),
    (lambda folder: (folder / "A10-cold-1/manifest.json").write_bytes(b"{"), "`A10/cold/1` の輪郭を読めない（JSONDecodeError"),
    (lambda folder: (folder / "A10-cold-1/manifest.json").write_text(json.dumps({"schema": baseline.SCHEMA}), "utf-8"),
     "`A10/cold/1` の輪郭を読めない（KeyError"),
    (lambda folder: recorded(folder, "A10/cold/1", nucleoli=lost(3)), "`A10/cold/1` のフォルダーの輪郭が、記録の時のものではない"),
    (lambda folder: recorded(folder, "L4/cold/1", nucleoli=lost(1)), "`L4/cold/1` のフォルダーの輪郭が、記録の時のものではない"),
])
def test_outlines_that_are_not_those_of_the_record_decide_nothing(spoil, reason, tmp_path, capsys):
    folder = detecting(tmp_path, {"A10/cold/1": {"nucleoli": lost(1)}})
    assert decided(folder)[DETECTION] == "L4、A10、L40S"
    spoil(folder)
    assert decided(folder)[DETECTION] is None
    assert decide(folder) == 1 and reason in capsys.readouterr().out


def test_a_python_without_numpy_decides_what_needs_none(tmp_path, monkeypatch, capsys):
    same, other = measured(tmp_path / "same"), detecting(tmp_path / "other", {"A10/cold/1": {"nucleoli": lost(1)}})
    monkeypatch.setitem(sys.modules, "numpy", None)
    assert decided(same)[DETECTION] == "L4、A10、L40S" and decided(other)[DETECTION] is None
    decide(other)
    assert "の輪郭を読めない（ModuleNotFoundError。`uv run` で動かす）" in capsys.readouterr().out


@pytest.mark.parametrize("runs", [["A10/cold/1"], tool.RUNS["gpu"]])
def test_a_record_without_outlines_decides_nothing(runs, tmp_path):
    """Nor when none has any, although nothing differs then."""
    folder = measured(tmp_path, leave_out=runs)
    on_a_gpu(folder, SLOW, runs, {})
    assert {name for name, value in decided(folder).items() if value is None} == GPU_SETTINGS


def test_a_price_is_needed_for_a_choice_and_never_shown(tmp_path, capsys):
    folder = measured(tmp_path / "three")
    without = decided(folder, {"L4": 1, "A10": 2})
    assert {name for name, value in without.items() if value is None} == {GPU, GPU_COUNT, GPU_LIMIT}
    assert decided(measured(tmp_path / "one", **ALONE), {})[GPU] == "L4"  # there is nothing to choose
    assert tool.main(["decide", str(folder), *"--price L4=7182 --price A10=9000 --price L40S=7181".split()]) == 0
    shown = capsys.readouterr().out
    # The times are the same: nothing but the price can decide, and neither it nor t × price is in the table.
    assert f"| {GPU} | L40S |" in shown and not re.search(r"718|9,?000|129,?2|162,?0", shown)
    for wrong in ("L4", "L4=", "L4=0", "L4=-1", "L4=1e3", "T4=1", "=1"):
        with pytest.raises(SystemExit):
            tool.main(["decide", str(folder), "--price", wrong])
    with pytest.raises(SystemExit, match="twice"):  # the second was meant for another type
        tool.main(["decide", str(folder), *"--price L4=7182 --price A10=9000 --price L4=7181".split()])


def test_the_faster_of_two_types_of_about_the_same_price_is_taken(tmp_path):
    """Rule 3: within 10 % the price does not count, not even between those that are within it."""
    folder = measured(tmp_path, L4=(20.0, 11.0), A10=(20.0, 5.2), L40S=(20.0, 3.5))  # 11, 10.4 and 10.5 for an image
    assert decided(folder)[GPU] == "L40S"


def test_a_type_with_a_failed_run_is_not_used(tmp_path, capsys):
    """A failed run counts as the longest. When every type has one, no number is left to show to anyone."""
    folder = measured(tmp_path / "one", leave_out={"L4/awake/2", "A10/cold/2"})
    write(folder, "gpu", {"L4/awake/2": "cellpose_memory_exhausted", "A10/cold/2": "no_answer"}, outlines={})
    assert decided(folder)[DETECTION] == "L4、A10、L40S" and decided(folder)[GPU] == "L40S"
    decide(folder)
    assert "L4 は、失敗した回がある。A10 は、失敗した回がある。L40S は s 20 秒、t 18 秒、4 台で 150 秒" in capsys.readouterr().out
    folder = measured(tmp_path / "never", leave_out=runs_of("A10"))  # of which nobody knows what it detects
    write(folder, "gpu", dict.fromkeys(runs_of("A10"), "no_answer"), outlines={})
    assert decided(folder)[DETECTION] == "L4、L40S" and decided(folder)[GPU] == "L4"
    folder = measured(tmp_path / "all", leave_out={f"{gpu}/awake/1" for gpu in tool.GPUS})
    write(folder, "gpu", {f"{gpu}/awake/1": "no_answer" for gpu in tool.GPUS}, outlines={})
    assert {name for name, value in decided(folder).items() if value is None} == {GPU, GPU_COUNT, GPU_LIMIT}
    folder = measured(tmp_path / "first", leave_out={"L4/cold/1"})  # what the others are compared with
    write(folder, "gpu", {"L4/cold/1": "no_answer"}, outlines={})
    assert {name for name, value in decided(folder).items() if value is None} == GPU_SETTINGS
    decide(folder)
    assert "比べる元になる L4 の 1 回目が失敗している（no_answer）" in capsys.readouterr().out


def test_the_limit_of_the_gpu_part_is_judged_for_the_type_that_is_used(tmp_path):
    assert decided(measured(tmp_path, A10=(20.0, 61.0)))[GPU_LIMIT].startswith("変えない")


def test_a_check_that_fails_at_r2_too_is_a_fault_of_the_check(tmp_path):
    assert decided(measured(tmp_path, lacking=("r2", "cors")))[STORAGE] is None
    many = decided(measured(tmp_path / "many", lost_r2=3))
    assert many[STORAGE] is None  # 3 of 50 failed: the 48th of R2 is a failure, and nothing compares with it


def test_a_time_is_kept_finer_than_every_limit(tmp_path):
    """5.04 ms is more than 5 ms."""
    log = tool.Log("network", tmp_path, ["database/1"], COMMIT)
    log.add("database/1", {"database": 0.00504})
    assert json.loads((tmp_path / "network.jsonl").read_text("utf-8"))["parts"] == {"database": 0.00504}


def test_the_slowest_five_percent_are_left_out():
    values = [tool.Decimal(number) for number in range(1, 201)]
    assert [int(tool.p95(values[:count])) for count in (5, 40, 50, 200)] == [5, 38, 48, 190]


# --- what may start ---------------------------------------------------------------------------------------------------

def test_the_container_has_the_settings_of_the_plan():
    """The table of K12-3 in docs/drafts/cloud-migration/units-worker.md; 9 is its number for the staging environment."""
    limits = tool.Limits()
    assert limits.container == {
        "cpu": (1.0, 1.0), "memory": (4096, 5120), "max_containers": 9, "min_containers": 0, "buffer_containers": 0,
        "retries": 0, "scaledown_window": 10, "timeout": 600, "startup_timeout": 180, "restrict_modal_access": True}
    # contracts.md §6.1: a job of one image ends before the container's own limit; K12-3: the child's memory.
    assert (tool.RUN_SECONDS, tool.WORKER_MEMORY_MB) == (180, limits.container["memory"][0])


def test_the_estimate_counts_every_second_a_container_can_run():
    limits = tool.Limits()
    # A start, work that hangs until its limit, the wait for another call and the end.
    assert limits.one_call("Cpu") == limits.one_call("trips") == 180 + 600 + 10 + 40
    assert limits.one_call("pause") == 180 + 30 + 10 + 40
    assert limits.estimate(limits.work("start")) == 1800 + 40 * 830
    assert limits.estimate(limits.work("start", once=True)) == 1800 + 830
    assert limits.estimate(limits.work("cpu")) == 1800 + 6 * 830
    assert limits.estimate(limits.work("dispatch")) == 1800 + 54 * 260
    for gpu in tool.GPUS:  # three cold containers; the runs in a row are part of the last call
        assert limits.estimate(limits.work("gpu", gpu)) == 1800 + 3 * 830
    limits.gpu = {**limits.gpu, "timeout": 700, "scaledown_window": 20}
    assert limits.one_call("L4") == 180 + 700 + 20 + 40 and limits.one_call("Cpu") == 830
    limits.container = {**limits.container, "retries": 2}
    assert limits.one_call("Cpu") == 3 * 830


@pytest.fixture
def no_cloud(monkeypatch):
    """Any connection, any program and the SDK are errors."""
    def refuse(*args, **kwargs):
        raise AssertionError("a connection or a program was started")

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(tool.http.client.socket.socket, name, refuse)
    monkeypatch.setattr(tool.http.client.socket, "getaddrinfo", refuse)
    monkeypatch.setattr(tool.subprocess, "Popen", refuse)
    monkeypatch.setitem(sys.modules, "modal", None)


def test_plan_prints_the_seconds_to_allow_and_connects_to_nothing(no_cloud, capsys):
    assert tool.main(["plan"]) == 0
    table = capsys.readouterr().out
    limits = tool.Limits()
    for name, calls, at_once, seconds in (("`start`", 40, 1, 35_000), ("`cpu`", 6, 3, 6_780), ("`dispatch`", 54, 9, 15_840),
                                          ("`gpu --gpu L4`", 3, 1, 4_290), ("`gpu --gpu A10`", 3, 1, 4_290),
                                          ("`gpu --gpu L40S`", 3, 1, 4_290), ("`network --from container`", 1, 1, 2_630)):
        assert f"| {name} | {calls} | {at_once} | {seconds:,} |" in table
    assert limits.estimate(limits.work("start")) == 35_000
    assert tool.main(["plan", "--once"]) == 0
    table = capsys.readouterr().out
    assert "| `start --once` | 1 | 1 | 2,630 |" in table and "| `gpu --gpu L4 --once` | 1 | 1 | 2,630 |" in table


MEASURING = {
    "start": [], "cpu": ["--cache", "CACHE"], "dispatch": [], "gpu": ["--gpu", "A10", "--cache", "CACHE"],
    "network": ["--from", "container"], "storage": ["--from", "container", "--provider", "r2"],
}


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setattr(tool, "commit", lambda: COMMIT)
    for name in [name for name in os.environ if name.startswith("CYTELLECT_")] + ["CLOUD_RUN_JOB", "K_SERVICE"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CYTELLECT_APP_ORIGIN", "https://marker-origin.example.com")
    for name in ("ENDPOINT", "BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY"):
        monkeypatch.setenv(f"CYTELLECT_OBJECT_{name}", f"https://marker-{name.lower()}.example.com")
    # Nobody answers there: no test may ask a name server for an address.
    monkeypatch.setattr(tool, "signer", lambda: lambda method, key: f"http://127.0.0.1:9/marker-storage/{method}/{key}")
    monkeypatch.setattr(tool, "RETRY_SECONDS", 0)
    return monkeypatch


def command(kind, folder, seconds=None, *more):
    options = [str(folder / "cache") if option == "CACHE" else option for option in MEASURING[kind]]
    limit = [] if seconds is None else ["--limit-container-seconds", str(seconds)]
    return [kind, "--output", str(folder / "out"), *options, *limit, *more]


@pytest.mark.parametrize("kind", MEASURING)
def test_nothing_starts_without_the_allowed_seconds_or_with_too_few(kind, no_cloud, settings, tmp_path, capsys):
    settings.setattr(tool, "Provider", lambda: pytest.fail("the provider was opened"))
    with pytest.raises(SystemExit) as missing:
        tool.main(command(kind, tmp_path))
    assert missing.value.code == 2 and "--limit-container-seconds" in capsys.readouterr().err
    limits = tool.Limits()
    with pytest.raises(SystemExit, match="nothing was started"):
        tool.main(command(kind, tmp_path, limits.estimate(limits.work(kind, "A10" if kind == "gpu" else "container")) - 1))
    assert list(tmp_path.iterdir()) == []


def test_a_measurement_is_named_by_its_commit(no_cloud, settings, tmp_path):
    settings.setattr(tool, "Provider", lambda: pytest.fail("the provider was opened"))
    settings.setattr(tool, "commit", lambda: None)
    with pytest.raises(SystemExit, match="changed since its last commit"):
        tool.main(command("start", tmp_path, 35_000))
    settings.setattr(tool, "commit", lambda: COMMIT)
    with pytest.raises(SystemExit, match="outside the checkout"):
        tool.main(["start", "--output", str(ROOT / "work"), "--limit-container-seconds", "35000"])
    for kind in ("cpu", "gpu"):
        with pytest.raises(SystemExit, match="--cache must be outside the checkout"):
            tool.main([*command(kind, tmp_path, 6_780), "--cache", str(ROOT / "work")])


def test_a_changed_or_new_file_leaves_no_commit(monkeypatch, tmp_path):
    def git(*arguments):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments], cwd=tmp_path, check=True,
                       capture_output=True)

    monkeypatch.setattr(tool, "ROOT", tmp_path)
    monkeypatch.setenv("CYTELLECT_CODE_REVISION", "b" * 40)  # left over in the shell: the checkout knows better
    git("init", "-q")
    (tmp_path / "services").mkdir()
    (tmp_path / "services/a.py").write_text("1\n")
    (tmp_path / "notes.md").write_text("1\n")
    git("add", ".")
    git("commit", "-q", "-m", "first")
    named = tool.commit()
    assert named and named != "b" * 40
    (tmp_path / "notes.md").write_text("2\n")
    assert tool.commit() == named
    (tmp_path / "services/b.py").write_text("1\n")
    assert tool.commit() is None
    monkeypatch.setattr(tool, "ROOT", tmp_path / "services")  # no repository: an image carries its commit
    assert tool.commit() == "b" * 40


# --- the calls: a stand-in for the provider ---------------------------------------------------------------------------

ACCOUNT = ("marker-workspace", "https://marker-app.example.com/x", "marker-environment", "fc-MARKER01CALL", tool.ENVIRONMENT)


class ProviderError(Exception):
    """What the provider says: every kind of name that must not be shown."""

    def __init__(self):
        super().__init__(f"{ACCOUNT}: not found")


class Fake:
    """``behave(call)`` gives the answer of the call or raises; ``containers`` still run when the next call is due."""

    def __init__(self, behave):
        self.behave, self.handed, self.cancelled, self.ended = behave, [], [], 0
        self.running_containers = 0
        self.lock = threading.Lock()

    @contextlib.contextmanager
    def running(self):
        try:
            yield
        finally:
            self.ended += 1

    def spawn(self, name, expires, *arguments):
        call = FakeCall(self, name, expires, arguments)
        with self.lock:
            self.handed.append(call)
            call.number = len(self.handed)
        if call.number in getattr(self, "refused", ()):
            raise ProviderError()
        return call

    def containers(self, name):
        return self.running_containers

    def stop_command(self):
        return "modal app stop ap-MARKER --yes"


LOCK = json.loads((ROOT / "engines/cellpose/gpu.lock.json").read_text("utf-8"))
PUBLISHED = re.search(r'^IMAGE = "(ghcr\.io/.+@sha256:[0-9a-f]{64})"$', (ROOT / "infra/modal_cellpose.py").read_text("utf-8"), re.M)[1]


def answer_of_the_server(body, gpu="NVIDIA A10G", **service):
    """What the GPU server says to one request of the product. Synthetic: its labels are a 1 in the first corner."""
    with np.load(io.BytesIO(body)) as sent:
        labels = np.zeros(sent["image"].shape, np.uint32)
    labels[0, 0] = 1
    run = {"gpu": gpu, "device": "cuda", "precision": "float32", "runtime_packages": LOCK["packages"], "service": {
        "runner_sha256": LOCK["baseline_runner_sha256"], "server_sha256": "0" * 64,
        "requirements_sha256": LOCK["requirements_sha256"], "model_sha256": LOCK["model"]["sha256"], **service}}
    stream = io.BytesIO()
    np.savez_compressed(stream, labels=labels, receipt=np.frombuffer(json.dumps(run).encode(), np.uint8))
    return stream.getvalue()


def awake_gpu(call, gpu=None, network=None, **service):
    """A GPU container that did what it was asked for."""
    images, count = call.arguments
    device = gpu or {"L4": "Tesla L4", "A10": "NVIDIA A10G", "L40S": "NVIDIA L40S"}[call.name]
    return {"calls": 1, "server": 2.0, "since_ready": 0.0, "cpu": "Intel test", "runs": [{
        "parts": {name: 1.0 for name, _ in images},
        "network": {name: {"calls": {"model": 0, **(network or {})}.get(name, 1), "seconds": 0.5} for name, _ in images},
        "answers": {name: answer_of_the_server(body, device, **service) for name, body in images}} for _ in range(count)]}


class FakeCall:
    def __init__(self, provider, name, expires, arguments):
        self.provider, self.name, self.expires, self.arguments = provider, name, expires, arguments
        self.over, self.number, self.object_id = threading.Event(), 0, "fc-MARKER01CALL"

    def get(self, timeout):
        self.timeout = timeout
        return self.provider.behave(self)

    def cancel(self, terminate_containers=False):
        assert terminate_containers
        self.provider.cancelled.append(self.number)
        self.over.set()


def awake(call):
    """A container that did what it was asked for."""
    if call.name in tool.GPUS:
        return awake_gpu(call)
    if call.name == "pause":
        begun = time.monotonic()
        return {"container": str(call.number % 9), "began": begun, "ended": begun + 1e-6, "cpu": "Intel test"}
    return {"loaded": time.time(), "calls": 1, "python": 2.0, "fiji": 3.0, "answer": 1.0, "cpu": "Intel test",
            "fast_paths": "", "parts": {"in_a_row": 5.0, "longest": 1.0}, "peak_rss_mb": 900,
            **({"files": {"manifest.json": b"{}"}} if call.arguments else {})}


class Clock:
    """The time, with sleep that only moves it on."""

    def __init__(self):
        self.slept = 0.0

    def sleep(self, seconds):
        self.slept += seconds

    def monotonic(self):
        return time.monotonic() + self.slept

    def time(self):
        return time.time() + self.slept

    def __getattr__(self, name):
        return getattr(time, name)


@pytest.fixture
def fake(settings):
    """Puts a provider with the given behaviour in the place of the real one."""
    settings.setattr(tool, "time", Clock())

    def use(behave=awake):
        provider = Fake(behave)

        def opened(app="app"):
            provider.app = app
            return provider

        settings.setattr(tool, "Provider", opened)
        return provider

    settings.setattr(tool, "public_images", lambda name, cache: {"set": name, "fields": []})
    settings.setattr(baseline, "gpu_fields", lambda cache: small_fields())
    return use


def small_fields():
    """Synthetic: the fields a GPU gets by their names, each of four numbers. Nothing is detected in them."""
    from cytellect_analysis.cellpose_engine import CellposeDetectorSpec, NclParentCellposeDetectorSpec

    numbers = np.arange(4, dtype=np.uint16).reshape(2, 2)
    return [{"id": name, "image": numbers, "inputs": {"dapi": {"sha256": "1" * 64}},
             "nuclei": None if region == "cell" else np.ones((2, 2), np.uint32),
             "detector": CellposeDetectorSpec() if region == "cell" else NclParentCellposeDetectorSpec()}
            for name, region in baseline.SETS["cellpose"]["regions"].items()]


def most_used(shown):
    """The container seconds the last line of a command says it can have used."""
    return int(re.search(r"at most ([\d,]+) container seconds used", shown).group(1).replace(",", ""))


def records(folder, kind):
    return [json.loads(line) for line in (folder / "out" / f"{kind}.jsonl").read_text("utf-8").splitlines()]


def test_cold_starts_are_made_one_by_one_and_recorded(fake, tmp_path, capsys):
    provider = fake()
    assert tool.main(command("start", tmp_path, 35_000)) == 0
    found = records(tmp_path, "start")
    assert [record["run"] for record in found] == tool.RUNS["start"] and len(provider.handed) == 40
    first = found[0]
    assert first.keys() == tool.KEYS | {"fast_paths"}
    assert first["parts"].keys() == {"handover", "container", "python", "fiji", "answer", "total"}
    assert (first["ok"], first["code"], first["version"], first["machine"]) == (True, None, COMMIT,
                                                                             {"cpu": "Intel test", "gpu": None})
    # The provider may deliver a call again; after this moment the container does nothing with it.
    assert 0 < provider.handed[0].expires - time.time() <= 180 + 30
    assert provider.handed[0].timeout == 790  # what a call can take without the time of its end
    assert tool.time.slept == 39 * 10  # before each of the others the container of the last one was left alone
    shown = capsys.readouterr()
    assert shown.out.splitlines() == (tmp_path / "out/start.jsonl").read_text("utf-8").splitlines()
    assert shown.err.count("modal app stop ap-MARKER --yes") == 2  # when it starts, should it be killed, and at the end
    assert "Recorded 40 of 40 runs, 0 failed" in shown.err
    assert 0 <= most_used(shown.err) - 40 * (10 + 40) < 60  # and the moment each call took here
    assert provider.ended == 1 and provider.cancelled == []


def test_a_call_stays_valid_while_its_input_is_on_its_way(settings):
    limits, provider = tool.Limits(), Fake(awake)
    settings.setattr(tool, "SLOWEST_UPLOAD", 1_000)
    tool.Calls(provider, tool.Meter(10_000), limits, limits.work("cpu")).make({"fields": b"x" * 100_000})
    assert 3 * 100 + 200 < provider.handed[0].expires - time.time() < 3 * 101 + 210  # three inputs share the line


def test_a_call_is_counted_and_waited_for_by_the_limits_of_its_own_container(settings, monkeypatch):
    clock = Clock()
    settings.setattr(tool, "time", clock)
    limits = tool.Limits()
    limits.gpu = {**limits.gpu, "startup_timeout": 1_000, "timeout": 2_000, "scaledown_window": 300}
    for name, start, run, idle in (("Cpu", 180, 600, 10), ("L4", 1_000, 2_000, 300)):
        provider, meter = Fake(lambda call: {}), tool.Meter(100_000)
        calls = tool.Calls(provider, meter, limits, tool.Work(name, 2, 1))
        calls.make()
        assert provider.handed[0].timeout == start + run + idle and 0 <= meter.used - idle - 40 < 5
        assert 0 < provider.handed[0].expires - clock.time() <= start + 30
        slept = clock.slept
        calls.none_left()
        assert clock.slept - slept == idle


def test_a_warm_container_is_no_cold_start(fake, tmp_path):
    provider = fake(lambda call: {**awake(call), "calls": 2 if call.number == 5 else 1})
    assert tool.main(command("start", tmp_path, 35_000)) == 1
    assert [record["run"] for record in records(tmp_path, "start") if record["code"] == "container_was_warm"] == ["cold/5"]
    assert len(provider.handed) == 40


def test_a_failed_call_is_recorded_and_not_made_again(fake, tmp_path):
    class FunctionTimeoutError(Exception):
        pass

    def behave(call):
        if call.number == 2:
            raise TimeoutError  # the client waited as long as the call can take
        if call.number == 4:
            raise FunctionTimeoutError
        if call.number == 6:
            raise ProviderError
        return {"code": "engine_not_started"} if call.number == 8 else awake(call)

    provider = fake(behave)
    provider.refused = {10}
    assert tool.main(command("start", tmp_path, 35_000)) == 1
    failed = {record["run"]: record["code"] for record in records(tmp_path, "start") if not record["ok"]}
    assert failed == {"cold/2": "no_answer", "cold/4": "time_limit", "cold/6": "call_failed", "cold/8": "engine_not_started",
                      "cold/10": "hand_over_failed"}
    assert len(provider.handed) == 40 and provider.cancelled == [2, 4, 6]


@pytest.mark.parametrize("kind", ["start", "cpu", "dispatch", "gpu"])
def test_three_failures_in_a_row_end_a_command(kind, fake, tmp_path, capsys):
    def behave(call):
        raise ProviderError

    provider = fake(behave)
    assert tool.main(command(kind, tmp_path, 100_000)) == 1
    assert len(provider.handed) < 3 + 9 and provider.ended == 1  # those already on their way in the other slots
    shown = capsys.readouterr().err
    assert "three calls in a row failed, the last with call_failed" in shown and "modal app stop" in shown
    assert {record["code"] for record in records(tmp_path, kind)} == {"call_failed"} and len(records(tmp_path, kind)) >= 3


@pytest.mark.parametrize("kind", ["start", "cpu", "dispatch", "gpu", "network"])
def test_ctrl_c_cancels_what_runs_ends_the_app_and_shows_how_to_stop_it(kind, fake, tmp_path, capsys):
    at_once = {"start": 1, "cpu": 3, "dispatch": 9, "gpu": 1, "network": 1}[kind]
    waiting = threading.Semaphore(0)

    def behave(call):
        waiting.release()
        assert call.over.wait(30)
        raise ProviderError

    def press():
        for _ in range(at_once):
            waiting.acquire()
        tool.interrupt()

    provider = fake(behave)
    if at_once == 1:  # the main thread itself waits for the call, and no signal ends its wait on Windows
        def behave_in_main(call):
            raise KeyboardInterrupt
        provider.behave = behave_in_main
    else:
        threading.Thread(target=press, daemon=True).start()
    assert tool.main(command(kind, tmp_path, 100_000)) == 130
    assert sorted(set(provider.cancelled)) == list(range(1, at_once + 1)) and provider.ended == 1
    assert len(provider.handed) == at_once
    shown = capsys.readouterr().err
    assert "Interrupted" in shown and "modal app stop ap-MARKER --yes" in shown


def test_a_call_handed_over_while_the_command_ends_is_cancelled_too(settings):
    limits = tool.Limits()
    provider = Fake(awake)
    calls = tool.Calls(provider, tool.Meter(10_000), limits, limits.work("start"))
    hand_over = provider.spawn

    def slowly(*arguments):
        call = hand_over(*arguments)
        calls.end()  # just before the hand-over returned
        return call

    provider.spawn = slowly
    with pytest.raises(tool.Stopped):
        calls.make()
    assert provider.cancelled == [1] and calls.live == {}


def test_a_call_that_could_not_be_cancelled_is_cancelled_again_at_the_end(fake, settings, tmp_path, capsys):
    def behave(call):
        if call.number == 1:
            raise ProviderError
        return awake(call)

    provider, cancel, tries = fake(behave), FakeCall.cancel, []

    def fails_once(call, terminate_containers=False):
        tries.append(call.number)
        if len(tries) == 1:
            raise ProviderError
        cancel(call, terminate_containers)

    settings.setattr(FakeCall, "cancel", fails_once)
    assert tool.main(command("start", tmp_path, 35_000)) == 1
    assert tries == [1, 1] and provider.cancelled == [1]
    # Until then its container can run as long as a call can.
    assert 0 <= most_used(capsys.readouterr().err) - (830 + 39 * 50) < 60


def test_a_call_that_uses_more_than_was_counted_ends_the_command(fake, settings, tmp_path, capsys):
    def behave(call):
        tool.time.sleep(40_000)  # an answer long after the call should have been over
        return awake(call)

    provider = fake(behave)
    assert tool.main(command("start", tmp_path, 35_000)) == 1
    assert len(provider.handed) == 1 and provider.ended == 1
    assert "more container seconds than were counted" in capsys.readouterr().err
    # A container that stays for good.
    provider = fake()
    provider.running_containers = 1
    assert tool.main(["start", "--output", str(tmp_path / "again"), "--limit-container-seconds", "35000"]) == 1
    assert len(provider.handed) == 1 and provider.ended == 1
    assert "a container still runs" in capsys.readouterr().err


def test_what_a_container_runs_longer_than_expected_is_added(fake, settings, tmp_path, capsys):
    provider = fake()
    left = iter([1] * 45 + [0])  # looked at every 2 s after the first 10: gone after 100 s, and 50 were counted
    provider.containers = lambda name: next(left)
    settings.setitem(tool.RUNS, "start", tool.RUNS["start"][:2])
    assert tool.main(command("start", tmp_path, 35_000)) == 0
    assert 0 <= most_used(capsys.readouterr().err) - (50 + 50 + 50) < 10  # two calls with 50 each, and 50 more


def test_a_lost_answer_about_the_containers_ends_nothing(fake, settings, tmp_path, capsys):
    """While the provider does not say, a container may be there: the next start waits, and none is made again."""
    provider = fake()
    answers = iter([ProviderError(), 1, ProviderError(), 0])

    def containers(name):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    provider.containers = containers
    settings.setitem(tool.RUNS, "start", tool.RUNS["start"][:2])
    assert tool.main(command("start", tmp_path, 35_000)) == 0
    shown = capsys.readouterr().err
    assert len(provider.handed) == 2 and not any(marker in shown for marker in ACCOUNT)


@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_every_way_to_end_the_program_is_the_one_of_ctrl_c(name):
    """Also Ctrl+C where a shell started the command in the background, which has it ignored: the time limit of the build
    uses it."""
    number = getattr(signal, name, None)
    if number is None:
        pytest.skip("not on this system")
    before = signal.signal(number, signal.SIG_DFL if name == "SIGHUP" else signal.SIG_IGN)
    try:
        ignored = signal.getsignal(number)
        with pytest.raises(KeyboardInterrupt), tool.one_way_out():
            signal.raise_signal(number)
        assert signal.getsignal(number) == ignored
        if name == "SIGHUP":  # `nohup`
            signal.signal(number, signal.SIG_IGN)
            with tool.one_way_out():
                signal.raise_signal(number)
    finally:
        signal.signal(number, before)


def test_an_image_that_takes_too_long_is_ended(fake, settings, tmp_path, capsys):
    settings.setattr(tool, "BUILD_SECONDS", 0.2)
    provider = fake()

    @contextlib.contextmanager
    def building():
        for _ in range(1000):
            time.sleep(0.02)
        pytest.fail("the build was not ended")
        yield

    provider.running = building
    assert tool.main(command("start", tmp_path, 100_000)) == 1
    assert "building the image took more than" in capsys.readouterr().err and provider.handed == []


@pytest.mark.parametrize("kind", MEASURING)
def test_neither_a_record_nor_the_terminal_shows_a_name_an_address_or_a_number(kind, fake, tmp_path, capsys):
    """The provider's errors and the settings hold markers. The app's own number, in the command that stops it, is all
    that may be shown."""
    def behave(call):
        if call.number == 1:
            raise ProviderError
        return {"code": " ".join(ACCOUNT), "cpu": ACCOUNT[1]} if call.number == 2 else awake(call)

    provider = fake(behave)
    tool.main(command(kind, tmp_path, 100_000))
    shown = capsys.readouterr()
    files = "".join(path.read_text("utf-8") for path in tmp_path.rglob("*.jsonl"))
    text = files + shown.out + shown.err.replace("ap-MARKER", "")
    assert provider.handed and "modal app stop" in text
    assert "marker" not in text.lower() and not any(name in text for name in ACCOUNT)


def test_an_unexpected_error_shows_its_type_and_our_line_only(fake, tmp_path, capsys):
    provider = fake()

    @contextlib.contextmanager
    def refused():
        raise ProviderError
        yield

    provider.running = refused
    assert tool.main(command("start", tmp_path, 35_000)) == 1
    shown = capsys.readouterr().err
    assert "Failed: ProviderError at cloud_measure.py:" in shown and "marker" not in shown.replace("ap-MARKER", "").lower()


def test_a_run_is_never_recorded_twice_in_one_folder(fake, tmp_path):
    provider = fake()
    assert tool.main(command("start", tmp_path, 2_630, "--once")) == 0
    assert len(provider.handed) == 1 and [record["run"] for record in records(tmp_path, "start")] == ["cold/1"]
    with pytest.raises(SystemExit, match="give another folder"):
        tool.main(command("start", tmp_path, 35_000))
    assert len(provider.handed) == 1
    (tmp_path / "out/dispatch.jsonl").write_text("something else\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="give another folder"):
        tool.main(command("dispatch", tmp_path, 100_000))


def test_the_results_of_the_containers_are_kept_in_the_form_of_the_baseline(fake, tmp_path, capsys):
    provider = fake()
    assert tool.main(command("cpu", tmp_path, 6_780)) == 0
    assert {record["run"] for record in records(tmp_path, "cpu")} == set(tool.RUNS["cpu"])
    assert all(record["peak_rss_mb"] == 900 for record in records(tmp_path, "cpu"))
    assert sorted(path.name for path in (tmp_path / "out").iterdir() if path.is_dir()) == [
        "actd-1", "actd-2", "actd-3", "large-1", "large-2", "large-3"]
    assert (tmp_path / "out/large-3/manifest.json").read_bytes() == b"{}"
    lines = [line for line in capsys.readouterr().err.splitlines() if "baseline.py compare" in line]
    assert len(lines) == 6 and all(("--partial" in line) == ("large" in line) for line in lines)
    assert len(provider.handed) == 6


def test_a_type_of_gpu_runs_on_three_cold_containers_and_then_three_times_in_a_row(fake, tmp_path, capsys):
    provider = fake()
    assert tool.main(command("gpu", tmp_path, 4_290)) == 0
    found = records(tmp_path, "gpu")
    assert [record["run"] for record in found] == [f"A10/{series}/{n}" for series in ("cold", "awake") for n in (1, 2, 3)]
    # The row is the rest of the third call: whatever this machine or its line does, nothing comes between its runs.
    assert [(call.name, call.arguments[1]) for call in provider.handed] == [("A10", 1), ("A10", 1), ("A10", 4)]
    assert provider.app == "gpu_app"  # which has no part of the CPU containers, so that their image is not built
    names = ["model", *baseline.listed("cellpose")]
    assert all([name for name, _ in call.arguments[0]] == names for call in provider.handed)
    assert tool.time.slept == 2 * 10  # before each of the others the container of the last one was left alone
    cold, awake = found[0], found[5]
    assert cold["parts"].keys() == {"health", "server", *names} and awake["parts"].keys() == set(names)
    assert cold["machine"] == awake["machine"] == {"cpu": "Intel test", "gpu": "NVIDIA A10G"}
    assert cold["network"] == {name: {"calls": 1, "seconds": 0.5} for name in names[1:]}
    saved = baseline.load(tmp_path / "out/A10-awake-3")
    assert saved.masks() == awake["outlines"] and len(saved.outlines) == 9 and saved.outlines["cellpose/A01/cell"].tolist() == [[1, 0], [0, 0]]
    origin = json.loads((tmp_path / "out/A10-awake-3/manifest.json").read_text("utf-8"))
    assert origin["release"] == {"tag": None, "commit": COMMIT} and origin["machine"] == {"gpu": "NVIDIA A10G"}
    assert origin["software"]["image"] == PUBLISHED and origin["engine"]["runner_sha256"] == LOCK["baseline_runner_sha256"]
    assert "Recorded 6 of 6 runs, 0 failed" in capsys.readouterr().err


def test_the_types_of_gpu_in_one_folder_look_in_the_same_nuclei(fake, settings, tmp_path):
    """Else `decide` could not compare them, after all three were paid for. Another machine may find other nuclei."""
    provider, others = fake(), small_fields()
    assert tool.main(command("gpu", tmp_path, 4_290)) == 0
    next(field for field in others if field["nuclei"] is not None)["nuclei"][0, 0] = 2  # one pixel
    settings.setattr(baseline, "gpu_fields", lambda cache: others)
    again = [option if option != "A10" else "L4" for option in command("gpu", tmp_path, 4_290)]
    with pytest.raises(SystemExit, match="in other nuclei.*Nothing was started"):
        tool.main(again)
    assert len(provider.handed) == 3 and len(records(tmp_path, "gpu")) == 6
    settings.setattr(baseline, "gpu_fields", lambda cache: small_fields())
    assert tool.main(again) == 0 and len(provider.handed) == 6 and len(records(tmp_path, "gpu")) == 12


def test_the_types_of_gpu_in_one_folder_are_of_one_commit(fake, settings, tmp_path):
    """`decide` refuses two together, after both were paid for. `network` does not ask: what a container and what Cloud Run
    measure is in one file and decided apart (test_one_rule_never_compares_two_commits)."""
    provider = fake()
    assert tool.main(command("gpu", tmp_path, 4_290)) == 0
    settings.setattr(tool, "commit", lambda: "f" * 40)
    with pytest.raises(SystemExit, match="another commit: give another folder"):
        tool.main([option if option != "A10" else "L4" for option in command("gpu", tmp_path, 4_290)])
    assert len(provider.handed) == 3
    lines = [{**json.loads((tmp_path / "out/gpu.jsonl").read_text("utf-8").splitlines()[0]), "kind": "network",
              "run": "database/1", "version": COMMIT}]
    (tmp_path / "out/network.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    assert tool.Log("network", tmp_path / "out", ["api/1"], "f" * 40).before == lines


def test_the_first_try_of_a_gpu_is_one_run(fake, tmp_path):
    provider = fake()
    assert tool.main(command("gpu", tmp_path, 2_630, "--once")) == 0
    assert len(provider.handed) == 1 and [record["run"] for record in records(tmp_path, "gpu")] == ["A10/cold/1"]


def test_the_images_on_their_way_are_no_part_of_a_cold_start(fake, settings, tmp_path):
    """s ends when the server answers: neither the images before it nor what the container does after it belong to it, and
    both are taken from durations, not from two clocks."""
    provider = fake(lambda call: (tool.time.sleep(100), {**awake(call), "since_ready": 70.0})[1])
    hand_over = provider.spawn

    def slowly(*arguments):
        tool.time.sleep(1_000)
        return hand_over(*arguments)

    provider.spawn = slowly
    assert tool.main(command("gpu", tmp_path, 100_000, "--once")) == 0
    assert 0 <= records(tmp_path, "gpu")[0]["parts"]["health"] - 30 < 5


@pytest.mark.parametrize(("behave", "code"), [
    (lambda call: {**awake_gpu(call), "calls": 2}, "container_was_warm"),
    (lambda call: awake_gpu(call, "NVIDIA L40S"), "another_gpu"),
    (lambda call: awake_gpu(call, runner_sha256="0" * 64), "cellpose_remote_version_mismatch"),
    (lambda call: awake_gpu(call, model_sha256="0" * 64), "cellpose_remote_version_mismatch"),
    (lambda call: awake_gpu(call, network={"A06": 0}), "network_not_seen"),
    (lambda call: awake_gpu(call, network={"model": 1}), "network_not_seen"),
    (lambda call: {"code": "server_not_started"}, "server_not_started"),
])
def test_a_run_that_was_not_what_was_asked_for_is_a_failure(behave, code, fake, tmp_path, capsys):
    provider = fake(behave)
    arguments = ["gpu", "--gpu", "L4", "--cache", str(tmp_path / "cache"), "--output", str(tmp_path / "out"),
                 "--limit-container-seconds", "4290"]
    assert tool.main(arguments) == 1
    found = records(tmp_path, "gpu")
    assert [record["code"] for record in found] == [code] * 6 and len(provider.handed) == 3
    assert all(record["parts"] == record["outlines"] == record["network"] == {} for record in found)
    assert [path.name for path in (tmp_path / "out").iterdir()] == ["gpu.jsonl"]
    assert found[0]["machine"]["gpu"] == ("NVIDIA L40S" if code == "another_gpu" else None)
    assert f"three calls in a row failed, the last with {code}" in capsys.readouterr().err


def test_a_failure_in_the_row_keeps_the_runs_before_it(fake, tmp_path):
    """The third container: its cold run and the first one after it are results, the two that are left are failures."""
    def behave(call):
        answer = awake(call)
        return {**answer, "runs": [*answer["runs"][:2], *[{"code": "time_limit"}] * 2]} if call.number == 3 else answer

    fake(behave)
    assert tool.main(command("gpu", tmp_path, 4_290)) == 1
    assert [record["code"] for record in records(tmp_path, "gpu")] == [None] * 4 + ["time_limit"] * 2
    assert sorted(path.name for path in (tmp_path / "out").iterdir()) == [
        "A10-awake-1", "A10-cold-1", "A10-cold-2", "A10-cold-3", "gpu.jsonl"]


def test_gaps_are_between_jobs_of_one_container():
    def job(container, began, ended):
        return {"container": container, "began": began, "ended": ended}

    # Two containers with clocks of their own; the last call failed.
    answers = [job("a", 5.0, 5.5), job("b", 900.0, 900.5), job("a", 6.0, 6.5), job("b", 900.75, 901.0), job("a", 6.625, 7.0), {}]
    assert tool.gaps(answers) == [None, None, 0.5, 0.25, 0.125, None]


def test_push_hands_over_54_jobs_to_at_most_nine_containers(fake, tmp_path):
    running, most, lock = [0], [0], threading.Lock()

    def behave(call):
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
        time.sleep(0.01)
        with lock:
            running[0] -= 1
        return awake(call)

    provider = fake(behave)
    assert tool.main(command("dispatch", tmp_path, 15_840)) == 0
    found = records(tmp_path, "dispatch")
    assert [record["run"] for record in found] == tool.RUNS["dispatch"] and len(provider.handed) == 54
    assert sum("gap" in record["parts"] for record in found) == 54 - 9 and most[0] <= 9


# --- network and storage ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("arguments, missing", [
    (["network", "--from", "container"], "CYTELLECT_APP_ORIGIN"),
    (["network", "--from", "cloud-run"], "Cloud Run job itself"),
    (["storage", "--from", "pc", "--provider", "r2"], "CYTELLECT_APP_ORIGIN"),
    (["storage", "--from", "cloud-run", "--provider", "r2"], "place this command runs in"),
])
def test_network_and_storage_refuse_until_their_settings_are_given(arguments, missing, no_cloud, settings, tmp_path):
    settings.setattr(tool, "Provider", lambda: pytest.fail("the provider was opened"))
    settings.delenv("CYTELLECT_APP_ORIGIN")
    with pytest.raises(SystemExit) as refused:
        tool.main([*arguments, "--limit-container-seconds", "100000", "--output", str(tmp_path / "out")])
    assert missing in str(refused.value) and "othing was started" in str(refused.value)
    assert tool.ENVIRONMENT not in str(refused.value)
    assert list(tmp_path.iterdir()) == []


def test_a_wrong_setting_is_named_without_its_value(monkeypatch):
    monkeypatch.setenv("CYTELLECT_APP_ORIGIN", "http://marker.example.com")
    with pytest.raises(SystemExit) as refused:
        tool.setting("CYTELLECT_APP_ORIGIN", "https://", "W20-1")
    assert "CYTELLECT_APP_ORIGIN (it starts with https://)" in str(refused.value) and "marker" not in str(refused.value)


@pytest.fixture
def server():
    """A small server on this machine; ``answer(handler)`` returns the status, the headers and the body."""
    servers = []

    def start(answer):
        class Handler(BaseHTTPRequestHandler):
            protocol_version, disable_nagle_algorithm = "HTTP/1.1", True

            def do(self):
                self.data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                status, headers, body = answer(self)
                self.send_response(status)
                for name, value in {**headers, "Content-Length": str(len(body))}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_PUT = do_POST = do_DELETE = do_OPTIONS = do

            def log_message(self, *args):
                pass

        class Server(ThreadingHTTPServer):
            daemon_threads, request_queue_size = True, 64

        servers.append(Server(("127.0.0.1", 0), Handler))
        threading.Thread(target=servers[-1].serve_forever, args=(0.02,), daemon=True).start()
        return f"http://127.0.0.1:{servers[-1].server_port}"

    yield start
    for one in servers:
        one.shutdown()
        one.server_close()


def test_a_trip_counts_only_when_the_api_itself_answered(server):
    """The entrance answers /v1/ready from its memory for ten seconds, so the containers' own route is asked."""
    asked = []

    def staging(handler):
        asked.append((handler.command, handler.path, handler.headers["Authorization"], handler.headers["User-Agent"]))
        return 401, {"X-Cytellect-Version": COMMIT, "Content-Type": "application/json"}, b'{"detail": "ticket_invalid"}'

    trips = list(tool.api_trips({"origin": server(staging)}, time.monotonic() + 60))
    assert [trip["run"] for trip in trips] == [run for run in tool.RUNS["network"] if run.startswith("api/")]
    assert all(trip["code"] is None and 0 < trip["parts"]["api"] < 5 for trip in trips)
    assert set(asked) == {("POST", "/v1/internal/worker/start", "Bearer v1.measure.measure", "Cytellect-measure/1")}
    # The entrance alone, without the version of the API, or an address nobody answers.
    alone = server(lambda handler: (503, {}, b'{"detail": "busy_try_again"}'))
    for origin in (alone, "http://127.0.0.1:9"):
        codes = [trip["code"] for trip in tool.api_trips({"origin": origin}, time.monotonic() + 60)]
        assert codes == ["api_did_not_answer"] * 3  # and then no more


def test_the_loops_end_at_the_time_limit(server):
    origin = server(lambda handler: (401, {"X-Cytellect-Version": COMMIT}, b""))
    assert list(tool.api_trips({"origin": origin}, time.monotonic() - 1)) == []


def test_a_loop_that_ran_out_of_time_is_no_success(fake, settings, tmp_path, capsys):
    settings.setenv("CYTELLECT_APP_ORIGIN", "https://app.example.com")
    fake(lambda call: {"trips": [{"run": "api/1", "parts": {"api": 0.1}, "code": None}], "cpu": "Intel test"})
    assert tool.main(["network", "--from", "container", "--limit-container-seconds", "2630", "--output",
                      str(tmp_path / "out")]) == 1
    assert "Recorded 1 of 200 runs, 0 failed" in capsys.readouterr().err


def test_the_database_is_asked_on_one_connection(tmp_path):
    trips = list(tool.database_trips(f"sqlite:///{tmp_path / 'db.sqlite'}", time.monotonic() + 60))
    assert len(trips) == 200 and all(trip["code"] is None for trip in trips)
    broken = list(tool.database_trips(f"sqlite:///{tmp_path / 'none' / 'db.sqlite'}", time.monotonic() + 60))
    assert [trip["code"] for trip in broken] == ["database_did_not_answer"] * 3 and "db.sqlite" not in str(broken)


def test_the_job_in_cloud_run_needs_only_the_tool_and_the_settings_of_the_api(no_cloud, settings, tmp_path, capsys):
    """Its image holds no infra/modal_measure.py, and the settings come together as one JSON text (contracts.md §2.1)."""
    settings.setattr(tool, "APP", tmp_path / "not-in-this-image.py")
    settings.setenv("CLOUD_RUN_JOB", "measure")
    job = ["network", "--from", "cloud-run", "--limit-container-seconds", "600", "--output", str(tmp_path / "out")]
    for unusable in ("", "marker", "[]", "{}"):
        settings.setenv("CYTELLECT_SECRETS", unusable)
        with pytest.raises(SystemExit, match="set CYTELLECT_DATABASE_URL"):
            tool.main(job)
    settings.setenv("CYTELLECT_SECRETS", json.dumps({"CYTELLECT_DATABASE_URL": f"sqlite:///{tmp_path / 'marker.sqlite'}"}))
    with pytest.raises(SystemExit, match="more than the 599 that were allowed"):
        tool.main([*job[:4], "599", *job[5:]])
    assert tool.main(job) == 0
    shown = capsys.readouterr()
    assert [json.loads(line)["run"] for line in shown.out.splitlines()] == tool.RUNS["network"][200:]
    assert "marker" not in shown.out + shown.err and "Recorded 200 of 200 runs, 0 failed" in shown.err


@pytest.fixture
def bucket(server, monkeypatch):
    """A storage with the rules of contracts.md §5 (or without those named), and small objects."""
    monkeypatch.setattr(tool, "SAME_OBJECT_SECONDS", 0)
    monkeypatch.setattr(tool, "PUT_BYTES", 5_000)
    monkeypatch.setattr(tool, "READ_BYTES", {"get-5mb": 1_000, "get-0.1mb": 100})

    def open_bucket(*without):
        held = {}

        def answer(handler):
            method, key = handler.command, urllib.parse.urlsplit(handler.path).path[1:]
            if method == "OPTIONS":
                allowed = handler.headers["Origin"] == "https://app.example.com" or "cors" in without
                return 200 if allowed else 403, {"Access-Control-Allow-Origin": handler.headers["Origin"]} if allowed else {}, b""
            if method == "PUT":
                if handler.headers["If-None-Match"] != "*" and "signed-condition" not in without:
                    return 403, {}, b""
                if key in held and "no-overwrite" not in without:
                    return 412, {}, b""
                held[key] = handler.data
                return 200, {}, b""
            if method == "DELETE":
                if key.startswith("labs/") and "kept-14-days" not in without:
                    return 403, {}, b""
                return 204 if held.pop(key, None) is not None else 404, {}, b""
            if key not in held:
                return 404, {}, b""
            wanted = handler.headers["Range"]
            return (206, {}, held[key][:int(wanted.split("-")[1]) + 1]) if wanted else (200, {}, held[key])

        origin = server(answer)
        return held, lambda method, key: f"{origin}/{key}?signed={method}"

    return open_bucket


@pytest.mark.parametrize("without", [(), *((name,) for name in tool.FEATURES)])
def test_a_missing_feature_of_the_storage_is_found(without, bucket):
    held, address = bucket(*without)
    found = {item["run"]: item["code"] for item in tool.features("tigris", address, "https://app.example.com")}
    assert found == {f"tigris/features/{name}": "not_supported" if name in without else None for name in tool.FEATURES}
    assert all(key.startswith("labs/") for key in held)  # what may not be deleted for 14 days


@pytest.mark.parametrize("locked", [True, False])
def test_a_lock_that_keeps_versions_keeps_the_object(locked, server):
    """The Object Lock of Tigris: a DELETE hides the object, and only the one that names the version is refused. Versions
    without a lock are no protection. One object is written to at most once a second, as R2 asks."""
    held, hidden, writes = {}, set(), {}

    def answer(handler):
        url = urllib.parse.urlsplit(handler.path)
        key, version = url.path, urllib.parse.parse_qs(url.query).get("versionId")
        if handler.command == "OPTIONS":
            allowed = handler.headers["Origin"] == "https://app.example.com"
            return 200, {"Access-Control-Allow-Origin": handler.headers["Origin"]} if allowed else {}, b""
        if handler.command == "PUT" and handler.headers["If-None-Match"] != "*":
            return 403, {}, b""
        if handler.command in ("PUT", "DELETE") and not version:
            before, writes[key] = writes.get(key, 0.0), time.monotonic()
            if writes[key] - before < 1:
                return 429, {}, b""
        if handler.command == "PUT":
            if key in held:
                return 412, {}, b""
            held[key] = handler.data
            return 200, {"x-amz-version-id": "v1"}, b""
        if handler.command == "DELETE":
            if version and locked:
                return 403, {}, b""
            if version:
                held.pop(key)
            hidden.add(key)
            return 204, {}, b""
        return (200, {}, held[key]) if key in held and (version or key not in hidden) else (404, {}, b"")

    origin = server(answer)
    found = {item["run"]: item["code"] for item in tool.features(
        "tigris", lambda method, key, version="": f"{origin}/{key}" + (f"?versionId={version}" if version else ""),
        "https://app.example.com")}
    assert found == {f"tigris/features/{name}": None if locked or name != "kept-14-days" else "not_supported"
                     for name in tool.FEATURES}


@pytest.mark.parametrize("number", range(3, 9))
@pytest.mark.parametrize("answer", [429, 503])
def test_one_busy_moment_of_a_storage_is_no_missing_feature(answer, number, bucket, server, settings, tmp_path, capsys):
    """Nor a feature that is there: a refusal of a check can be the good answer. The two first requests write; from the
    third on a check follows the other."""
    held, address = bucket()
    asked = iter(range(1, 100))

    def ask(wire, method, target, *arguments, **options):
        if next(asked) == number:
            return {"status": answer, "headers": {}, "bytes": 0, "first_byte": 0.0, "all": 0.0}
        return real(wire, method, target, *arguments, **options)

    real = tool.Wire.ask
    settings.setattr(tool.Wire, "ask", ask)
    with pytest.raises(tool.Stopped, match="nothing was checked"):
        list(tool.features("tigris", address, "https://app.example.com"))


@pytest.mark.parametrize("answer", [None, 403, 500])
def test_a_storage_that_cannot_be_used_says_nothing_about_its_features(answer, server, settings, tmp_path, capsys):
    """No connection, or a wrong key: every check would look like a missing feature, and the rule would choose R2."""
    origin = server(lambda handler: (answer, {}, b"")) if answer else "http://127.0.0.1:9"
    settings.setattr(tool, "signer", lambda: lambda method, key: f"{origin}/{key}")
    assert tool.main(storage("pc", tmp_path)) == 1
    assert "nothing was checked" in capsys.readouterr().err and not (tmp_path / "out/storage.jsonl").exists()


def storage(place, folder, provider="tigris"):
    return ["storage", "--from", place, "--provider", provider, "--limit-container-seconds", "2630", "--output", str(folder / "out")]


def test_storage_is_measured_from_here_and_cleaned_up(bucket, settings, tmp_path):
    held, address = bucket()
    settings.setattr(tool, "signer", lambda: address)
    settings.setenv("CYTELLECT_APP_ORIGIN", "https://app.example.com/")
    assert tool.main(storage("pc", tmp_path)) == 0
    found = records(tmp_path, "storage")
    assert [record["run"] for record in found] == [run for run in tool.RUNS["storage"]
                                                   if run.startswith(("tigris/features/", "tigris/pc/"))]
    assert all(record["ok"] for record in found) and found[-1]["parts"].keys() == {"first_byte", "all"}
    assert [key.split("/")[0] for key in held] == ["labs"]


def test_the_storages_in_one_folder_are_measured_at_one_commit(bucket, settings, tmp_path):
    """`decide` compares them and refuses two commits, after the transfers were paid for."""
    held, address = bucket()
    settings.setattr(tool, "signer", lambda: address)
    settings.setenv("CYTELLECT_APP_ORIGIN", "https://app.example.com/")
    (tmp_path / "out").mkdir()
    (tmp_path / "out/storage.jsonl").write_text(json.dumps({"run": "r2/pc/put-25mb/1", "version": "b" * 40}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="storage.jsonl .* another commit: give another folder"):
        tool.main(storage("pc", tmp_path))
    assert not held


def test_cloud_run_is_told_the_commit_of_the_other_storage_runs(bucket, settings, tmp_path):
    """It starts with an empty folder, and sends as much as the other places before `decide` could refuse its commit."""
    held, address = bucket()
    settings.setattr(tool, "signer", lambda: address)
    settings.setenv("CYTELLECT_APP_ORIGIN", "https://app.example.com/")
    settings.setenv("CLOUD_RUN_JOB", "measure")
    job, own = storage("cloud-run", tmp_path), tool.commit() or "a" * 40
    settings.setattr(tool, "commit", lambda: own)
    with pytest.raises(SystemExit, match="name their commit with --beside"):
        tool.main(job)
    with pytest.raises(SystemExit, match=f"this is commit {own[:8]}, and the runs beside it are of bbbbbbbb"):
        tool.main([*job, "--beside", "b" * 40])
    for unusable in ("", f"{own}\n{'b' * 40}", own[:8]):  # no record, records of two commits, a short name
        with pytest.raises(SystemExit):
            tool.main([*job, "--beside", unusable])
    assert not held and not (tmp_path / "out/storage.jsonl").exists()
    for right in ("none", own):
        assert tool.main([*storage("cloud-run", tmp_path / right), "--beside", right]) == 0
    assert [key.split("/")[0] for key in held] == []


def moved(address):
    objects = {"provider": "tigris", "alone": [f"incoming/{n}" for n in range(50)],
               "together": [f"incoming/{n}" for n in range(50, 50 + 5 * tool.AT_ONCE)]}
    return list(tool.transfers("pc", objects, address, time.monotonic() + 60))


@pytest.mark.parametrize("number, run", [(7, "put-25mb/7"), (55, "put-25mb-18-at-once/1")])
def test_a_failed_write_is_one_failure_and_not_that_of_a_read_too(number, run, bucket, settings):
    held, address = bucket()
    real, asked, lock = tool.Wire.ask, iter(range(1, 1000)), threading.Lock()

    def ask(wire, method, *arguments, **options):
        with lock:
            refused = next(asked) == number
        return {"status": 503, "headers": {}, "bytes": 0, "first_byte": 0.0, "all": 0.0} if refused else real(
            wire, method, *arguments, **options)

    settings.setattr(tool.Wire, "ask", ask)
    found = moved(address)
    assert len(found) == 155 and [item["run"] for item in found if item["code"]] == [f"tigris/pc/{run}"]


def test_a_connection_the_storage_closed_meanwhile_is_no_failure(bucket, settings):
    held, address = bucket()
    real, used = tool.Wire.ask, {}

    def ask(wire, method, *arguments, **options):
        used.setdefault(id(wire), (wire, set()))[1].add(method)
        return real(wire, method, *arguments, **options)

    settings.setattr(tool.Wire, "ask", ask)
    assert all(item["code"] is None for item in moved(address))
    assert all(len(methods) == 1 for _, methods in used.values())  # none waits while 18 others are at work


def test_nothing_is_read_where_nothing_was_written(server):
    origin = server(lambda handler: (503, {}, b""))
    found = moved(lambda method, key: f"{origin}/{key}")
    assert {item["run"].split("/")[2] for item in found} == {"put-25mb", "put-25mb-18-at-once"}


def test_the_time_limit_of_a_connection_is_not_that_of_a_whole_file(server, settings):
    """A slow line that never stops: every part is sent within the limit, and all of them together are not."""
    settings.setattr(tool, "SENT_AT_ONCE", 1_000)
    origin = server(lambda handler: (200, {}, str(len(handler.data)).encode()))
    wire = tool.Wire(origin)
    wire.connection.connect()
    wire.connection.sock.settimeout(0.3)
    send, sizes = wire.connection.send, []

    def slowly(data):
        sizes.append(len(data))
        time.sleep(0.05)
        send(data)

    settings.setattr(wire.connection, "send", slowly)
    got = wire.ask("PUT", origin + "/x", b"x" * 10_500)
    assert got["status"] == 200 and got["bytes"] == len("10500") and got["all"] > 0.3
    assert sizes[1:] == [1_000] * 10 + [500]


def test_an_address_names_the_bucket_in_its_host(monkeypatch):
    pytest.importorskip("boto3")
    for name, value in {"ENDPOINT": "https://storage.example.com", "BUCKET": "bucket", "ACCESS_KEY_ID": "a",
                        "SECRET_ACCESS_KEY": "b"}.items():
        monkeypatch.setenv(f"CYTELLECT_OBJECT_{name}", value)
    address = tool.signer()
    assert urllib.parse.urlsplit(address("PUT", "incoming/a")).hostname == "bucket.storage.example.com"
    assert "versionId=v1" in address("GET", "labs/a", "v1") and "versionId" not in address("GET", "labs/a")


def test_a_storage_that_lacks_a_feature_is_not_timed(bucket, settings, tmp_path, capsys):
    held, address = bucket("cors")
    settings.setattr(tool, "signer", lambda: address)
    settings.setenv("CYTELLECT_APP_ORIGIN", "https://app.example.com")
    assert tool.main(storage("pc", tmp_path)) == 1
    assert len(records(tmp_path, "storage")) == 4 and "tigris lacks cors" in capsys.readouterr().err
    folder = measured(tmp_path / "decide", leave_out={run for run in tool.RUNS["storage"] if run.startswith("tigris/")})
    write(folder, "storage", {record["run"]: record["code"] or {} for record in records(tmp_path, "storage")})
    assert decided(folder)[STORAGE] == "R2"


def test_a_container_gets_addresses_and_no_key(bucket, fake, settings, tmp_path):
    held, address = bucket()

    def behave(call):
        kind, request = call.arguments
        assert kind == "storage" and request.keys() == {"objects", "addresses"} and "marker" not in json.dumps(request)
        assert order == ["the image is ready", "addresses"]  # they are valid for 15 minutes only
        return {"trips": list(tool.TRIPS[kind](request, time.monotonic() + 60)), "cpu": "Intel test"}

    provider, order = fake(behave), []
    running = provider.running

    @contextlib.contextmanager
    def building():
        with running():
            order.append("the image is ready")
            yield

    def noted(method, key):
        if "addresses" not in order:
            order.append("addresses")
        return address(method, key)

    provider.running = building
    settings.setattr(tool, "signer", lambda: noted)
    assert tool.main(storage("container", tmp_path)) == 0
    assert {record["run"] for record in records(tmp_path, "storage")} == {
        run for run in tool.RUNS["storage"] if run.startswith("tigris/container/")}
    assert held == {}


def test_objects_are_deleted_after_a_failure_and_what_is_left_is_reported(bucket, fake, settings, tmp_path, capsys):
    held, address = bucket("no-overwrite")

    def behave(call):
        for item in list(call.arguments[1]["addresses"])[:3]:
            held[item.split(" ", 1)[1]] = b"written"
        raise ProviderError

    fake(behave)
    settings.setattr(tool, "signer", lambda: address)
    assert tool.main(storage("container", tmp_path)) == 1
    assert held == {} and "are left" not in capsys.readouterr().err
    assert tool.clean_up(["incoming/a", "incoming/b", "incoming/c"], lambda method, key: "http://127.0.0.1:9/" + key) == 3
    assert "3 objects are left under incoming/" in capsys.readouterr().err


# --- the containers (infra/modal_measure.py), with a stand-in for the SDK, which CI does not install ---------------------

class Image:
    """Notes how the image is built."""

    def __init__(self, name, setup):
        self.name, self.setup, self.groups, self.values, self.files = name, setup, [], {}, {}

    @classmethod
    def from_registry(cls, name, setup_dockerfile_commands=()):
        return cls(name, [*setup_dockerfile_commands])

    def add_local_file(self, local, remote):
        self.files[remote] = Path(local)
        return self

    def dockerfile_commands(self, lines, context_dir, ignore):
        self.groups.append((lines, context_dir, ignore))
        return self

    def env(self, values):
        self.values.update(values)
        return self


class App:
    def __init__(self, name):
        self.name, self.options, self.app_id = name, {}, None

    @contextlib.contextmanager
    def run(self, environment_name):
        self.app_id, self.environment = "ap-1", environment_name
        with contextlib.suppress(KeyboardInterrupt):  # the real one goes on after Ctrl+C as if nothing had happened
            yield

    def keep(self, **options):
        def note(thing):
            self.options[thing.__name__] = options
            if isinstance(thing, type):
                thing.with_options = classmethod(lambda cls, **more: type(cls.__name__, (cls,), {"options": more}))
            return thing
        return note

    cls = function = keep


@pytest.fixture
def app(monkeypatch):
    modal = types.ModuleType("modal")
    modal.Image, modal.App, modal.is_local = Image, App, lambda: True
    modal.enter = modal.exit = modal.method = lambda: lambda method: method
    monkeypatch.setitem(sys.modules, "modal", modal)
    loading = importlib.util.spec_from_file_location("modal_measure", ROOT / "infra/modal_measure.py")
    module = importlib.util.module_from_spec(loading)
    loading.loader.exec_module(module)
    return module


def test_the_provider_runs_the_app_in_the_test_environment_and_ctrl_c_ends_it(app, monkeypatch):
    for owner, name in ((threading, "excepthook"), (sys, "unraisablehook")):
        monkeypatch.setattr(owner, name, getattr(owner, name))  # put back afterwards
    monkeypatch.setattr(sys, "path", [*sys.path])
    silenced = []
    monkeypatch.setattr(tool.logging, "disable", silenced.append)
    monkeypatch.setitem(sys.modules, "modal_measure", app)
    monkeypatch.setenv("MODAL_ENVIRONMENT", "production")  # left over in the shell
    with tool.warnings.catch_warnings():
        provider = tool.Provider()
    assert provider.stop_command() is None and provider.function("pause") is app.pause
    assert silenced == [tool.logging.CRITICAL]  # what the client logs can name the account
    with pytest.raises(KeyboardInterrupt), provider.running():
        raise KeyboardInterrupt
    assert app.app.environment == "staging" and provider.stop_command().endswith(" modal app stop ap-1 --yes")
    # An app builds the images of everything in it: that of the GPU containers has one of its own.
    assert app.gpu_app.app_id is None and app.gpu_app.options.keys() == {"Gpu"}
    with tool.warnings.catch_warnings():
        provider = tool.Provider("gpu_app")
    with provider.running():
        assert provider.function("L40S").__self__.options == {
            "gpu": "L40S", "cpu": (2.0, 2.0), "memory": (8192, 10240), "max_containers": 1}
    assert app.gpu_app.environment == "staging" and provider.stop_command().endswith(" modal app stop ap-1 --yes")


def test_the_gpu_container_runs_the_published_server_as_the_deployed_one_does(app):
    """K12-4 in units-worker.md: its size, and otherwise what the CPU container has. One at a time: how many the product
    gets is what is measured. The image is that of infra/modal_cellpose.py, with the measuring script next to its files."""
    assert app.gpu_app.name == "cytellect-measure"
    assert app.gpu_app.options["Gpu"] == {"image": app.GPU_IMAGE, **tool.Limits().gpu} == {
        "image": app.GPU_IMAGE, **tool.Limits().container, "cpu": (2.0, 2.0), "memory": (8192, 10240), "max_containers": 1}
    image = app.GPU_IMAGE
    assert (image.name, image.setup, image.groups, image.values) == (PUBLISHED, ["USER root"], [], {})
    assert {remote: local.read_bytes() for remote, local in image.files.items()} == {
        "/app/scripts/cloud_measure.py": (ROOT / "scripts/cloud_measure.py").read_bytes()}
    deployed = ast.parse((ROOT / "infra/modal_cellpose.py").read_text("utf-8"))
    environment = next(node.value for node in ast.walk(deployed) if isinstance(node, ast.Assign)
                       and getattr(node.targets[0], "id", "") == "environment")
    settings = {key.value: value.value if isinstance(value, ast.Constant) else ast.unparse(value)
                for key, value in zip(environment.keys, environment.values) if key}
    assert app.SERVER == {**settings, "CYTELLECT_CELLPOSE_HOST": "127.0.0.1", "CYTELLECT_CELLPOSE_PORT": "8080"}
    assert tool.GPU_SERVER == "http://127.0.0.1:8080" and settings["CYTELLECT_CELLPOSE_PORT"] == "str(PORT)"


def test_every_container_has_the_settings_of_the_plan(app):
    assert app.app.name == "cytellect-measure" and app.app.options.keys() == {"Cpu", "pause", "trips"}
    limits = tool.Limits()
    for name, options in app.app.options.items():
        assert options == {"image": app.IMAGE, **limits.container,
                           **({"timeout": limits.pause} if name == "pause" else {})}


def test_the_image_takes_the_steps_of_the_shared_base(app):
    """`base` of infra/Dockerfile.python as it is, before it Fiji and after it the scripts."""
    text = (ROOT / "infra/Dockerfile.python").read_text("utf-8")
    base = text.split(" AS base\n", 1)[1].split("\nFROM ", 1)[0].splitlines()
    fiji, shared, rest = (lines for lines, _, _ in app.IMAGE.groups)
    assert app.IMAGE.name == "python:3.12.14-slim-bookworm" and shared == base
    assert "RUN uv sync --frozen --no-dev --no-editable" in shared
    assert fiji[-1] == "RUN python /app/scripts/fiji_setup.py /opt/fiji --platform linux-x64"
    assert "COPY engines/fiji /app/engines/fiji" in rest and rest[-1] == "ENTRYPOINT []"
    assert app.IMAGE.values.keys() == {"CYTELLECT_CODE_REVISION"}
    folder, = {folder for _, folder, _ in app.IMAGE.groups}
    for name in ("uv.lock", "packages/analysis/src/cytellect_analysis/engine.py", "services/api/src/cytellect_api/app.py",
                 "infra/runtime-entrypoint.py", "engines/fiji/CytellectEngine.java", "scripts/cloud_measure.py"):
        assert (folder / name).read_bytes() == (ROOT / name).read_bytes()
    assert {path.name for path in folder.iterdir()} == {
        "pyproject.toml", "uv.lock", "README.md", "LICENSE", "packages", "services", "engines", "infra", "scripts"}


def test_a_private_file_in_the_checkout_stays_out_of_the_image(app, monkeypatch, tmp_path):
    """An operator's Worker configuration names the account, and Git ignores it. Docker's own list does not."""
    for name, text in {".gitignore": "wrangler.toml\n", "services/a.py": "1", "services/wrangler.toml": "account",
                       "services/new.py": "2", "services/gone.py": "3"}.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "services/a.py", "services/gone.py"], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "services/gone.py").unlink()
    monkeypatch.setattr(app, "ROOT", tmp_path)
    (tmp_path / "services/a.py").chmod(0o600)  # as under the `umask 077` of the operator's terminal
    folder = app.files_of([["COPY services /app/services", "RUN true"]])
    assert sorted(path.name for path in folder.rglob("*") if path.is_file()) == ["a.py", "new.py"]
    assert all(path.stat().st_mode & 0o444 == 0o444 for path in folder.rglob("*.py"))  # the analysis there is not root


def test_the_analysis_gets_what_the_plan_lists_and_nothing_of_the_provider(app):
    """K12-3 names the variables; the last two of its seven belong to the image it will use."""
    assert app.ANALYSIS.keys() == {
        "PATH", "HOME", "TMPDIR", "MPLCONFIGDIR", "TF_NUM_INTRAOP_THREADS", "TF_NUM_INTEROP_THREADS", "CYTELLECT_DATA_DIR",
        "CYTELLECT_FIJI_EXECUTABLE", "CYTELLECT_ENGINE_ASSETS", "CYTELLECT_FAST_PATHS"}
    assert app.ANALYSIS["CYTELLECT_DATA_DIR"] == "/work/data"
    assert app.ANALYSIS["CYTELLECT_FAST_PATHS"] == ","  # none, until the image has the preparation of K10: then all three


BOOT = '{"python": 1.0, "fiji": 2.0, "answer": 3.0, "cpu": "Intel test", "fast_paths": ""}'


@pytest.fixture
def container(app, monkeypatch, tmp_path):
    """A container whose analysis process is the given program."""
    started = []
    popen = subprocess.Popen

    def begin(program):
        def start(command, env, user, group, cwd, **options):
            assert command[1:3] == ["/app/scripts/cloud_measure.py", "inside"] and user == group == 10001
            assert not any(name.startswith("MODAL") for name in env)
            return popen([sys.executable, "-c", program], **options)

        monkeypatch.setenv("MODAL_TOKEN_SECRET", "must not be handed on")
        monkeypatch.setattr(app, "WORK", tmp_path)
        monkeypatch.setattr(app.subprocess, "Popen", start)
        one = app.Cpu()
        one.start()
        started.append(one)
        return one

    yield begin
    for one in started:
        one.end()


def test_a_container_answers_with_its_start_and_its_result(container, tmp_path):
    result = tmp_path / "result"
    result.mkdir()
    (result / "manifest.json").write_bytes(b"{}")
    one = container(f"""
import json, sys
print({BOOT!r}, flush=True)
for line in sys.stdin:
    request = json.loads(line)
    seen = {{stain: open(path, "rb").read().decode() for stain, path in request["fields"][0]["files"].items()}}
    print(json.dumps({{"parts": {{"in_a_row": 1.0}}, "seen": seen, "result": {str(result)!r}}}), flush=True)
""")
    boot = one.run(time.time() + 60)
    assert boot["calls"] == 1 and boot["python"] == 1.0 and boot["loaded"] <= time.time()
    answer = one.run(time.time() + 60, {"set": "actd", "dataset": {}, "fields": [{"id": "a", "files": {"npm1": b"pixels"}}]})
    assert answer["files"] == {"manifest.json": b"{}"} and answer["seen"] == {"npm1": "pixels"}
    assert one.run(time.time() + 60)["calls"] == 3


def test_a_call_delivered_again_after_its_time_does_nothing(container, app):
    one = container(f"print({BOOT!r}, flush=True); input()")
    assert one.run(time.time() - 1) == {"code": "call_expired"} and one.boot is None
    assert app.pause(time.time() - 1) == app.trips(time.time() - 1, "network", {}) == {"code": "call_expired"}


@pytest.mark.parametrize("program, code", [
    ("raise SystemExit(1)", "analysis_process_ended"),
    ("print('not an answer', flush=True)", "container_failed"),
    ('print(\'{"code": "engine_not_started"}\', flush=True)', "engine_not_started"),
])
def test_a_container_never_raises(program, code, container):
    """After an exception the provider would start container after container for the same call."""
    one = container(program)
    assert one.run(time.time() + 60)["code"] == code
    assert one.run(time.time() + 60, {"set": "actd", "fields": []})["code"]


def test_a_container_whose_analysis_ended_starts_it_again(container, app, monkeypatch, tmp_path):
    """It is the idle container, so the next calls reach it: they must not fail in its place."""
    one = container(f"""
import json, sys
print({BOOT!r}, flush=True)
sys.stdin.readline()
if not list(__import__("pathlib").Path({str(tmp_path)!r}).glob("images-2")):
    raise SystemExit(1)
print(json.dumps({{"parts": {{}}}}), flush=True)
""")
    folders, launch = [], one.launch
    monkeypatch.setattr(one, "launch", lambda data: (folders.append(data), launch(data)))
    request = {"set": "actd", "fields": []}
    assert one.run(time.time() + 60, request)["code"] == "analysis_process_ended"
    assert one.run(time.time() + 60, request) == {"parts": {}, "fast_paths": "", "cpu": "Intel test"}
    assert folders == ["/work/data-2"]  # what the first left in its folder is no work of the second


def test_an_analysis_that_hangs_is_stopped_before_the_providers_limit(container, app, monkeypatch):
    monkeypatch.setitem(app.CPU, "timeout", 31)  # it stops 30 s before
    one = container("import time; time.sleep(600)")
    assert one.run(time.time() + 60)["code"] == "time_limit"
    assert one.process.wait(timeout=30) is not None


def test_a_program_that_cannot_start_is_a_code(app, monkeypatch, tmp_path):
    monkeypatch.setattr(app, "WORK", tmp_path)
    monkeypatch.setattr(app.subprocess, "Popen", lambda *args, **options: (_ for _ in ()).throw(OSError("no such file")))
    one = app.Cpu()
    one.start()
    assert one.run(time.time() + 60) == {"code": "analysis_process_ended", "loaded": app.LOADED, "calls": 1}
    one.stop()


RUNNER = '''
"""Synthetic: in the place of the runner of the image, of Cellpose and of Torch. It labels nothing."""
import json, os, time
from pathlib import Path

_NETWORK = {}
runtime_lock = lambda: json.loads(Path(__file__).with_name("gpu.lock.json").read_text("utf-8"))
selected_model = lambda lock, parameters: lock["model"]

def prepare_runtime(path):
    os.environ["CELLPOSE_LOCAL_MODELS_PATH"] = str(path.parent)  # Cellpose reads it when it is imported
    from cellpose import core
    return runtime_lock()["packages"]

def infer(parameters, image, nuclei, path, versions):
    from cellpose import core
    print("a library prints")
    if image.max() == 99:
        os._exit(1)
    if image.max() == 98 and not _NETWORK:  # the first time only
        _NETWORK["network"] = "loaded"
        raise RuntimeError("CUDA out of memory")
    if image.max() == 97:
        time.sleep(600)
    for tile in range(int(image.max())):
        assert core._forward("network", tile, last=True) == ("network", tile, True)
    return image if nuclei is None else nuclei, {"device": "cuda", "precision": "float32", "gpu": "Tesla L4",
                                                 "runtime_packages": versions}
'''
CORE = """
import os, time
assert os.environ["CELLPOSE_LOCAL_MODELS_PATH"]
def _forward(net, x, last=False):
    time.sleep(0.02)
    return net, x, last
"""


@pytest.fixture
def gpu_container(app, monkeypatch, tmp_path):
    """A GPU container on this machine: the server of this checkout, started as the container starts it, around RUNNER."""
    image, started, popen = tmp_path / "image", [], subprocess.Popen
    (image / "cellpose").mkdir(parents=True)
    for name, text in {"runner.py": RUNNER, "torch.py": "class cuda:\n    is_available = staticmethod(lambda: True)\n",
                       "cellpose/__init__.py": "", "cellpose/core.py": CORE}.items():
        (image / name).write_text(text, encoding="utf-8")
    shutil.copy(ROOT / "engines/cellpose/server.py", image)
    shutil.copy(ROOT / "engines/cellpose/requirements.lock", image)
    runner = baseline.digest((image / "runner.py").read_bytes())
    for name in ("gpu.lock.json", "runtime.lock.json"):  # the client accepts the answers of this runner only
        lock = json.loads((ROOT / "engines/cellpose" / name).read_text("utf-8"))
        (image / name).write_text(json.dumps({**lock, "runner_sha256": runner, "ncl_candidates": {}}), encoding="utf-8")
    monkeypatch.setenv("CYTELLECT_CELLPOSE_ASSETS", str(image))
    with ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as free:
        port = free.server_port
    monkeypatch.setitem(app.SERVER, "CYTELLECT_CELLPOSE_PORT", str(port))
    monkeypatch.setattr(tool, "GPU_SERVER", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("MODAL_TOKEN_SECRET", "must not be handed on")

    def start(command, env, user, group, cwd, **options):
        assert command == ["/opt/cellpose-runtime/bin/python", "-I", "/app/scripts/cloud_measure.py", "serve",
                           "/app/engines/cellpose/server.py"]
        assert user == group == 10001 and not any(name.startswith("MODAL") for name in env)
        program = [str(ROOT / "scripts/cloud_measure.py"), "serve", str(image / "server.py")]
        return popen([sys.executable, *program], env={**env, "PYTHONPATH": str(image)}, **options)

    monkeypatch.setattr(app.subprocess, "Popen", start)

    def begin():
        started.append(app.Gpu())
        started[-1].start()
        return started[-1]

    yield begin
    for one in started:
        one.stop()


def asked(**images):
    """What the product sends for these images. Synthetic: each is of a single value, and RUNNER calls its network that
    often."""
    return [(name, tool.through_the_client({**small_fields()[0], "image": np.full((2, 3), value, np.uint8)}))
            for name, value in images.items()]


def test_a_gpu_container_answers_with_its_times_and_the_raw_labels(gpu_container):
    """The product's client asks and reads, the real server answers, and the clock at the network counts what it runs."""
    one = gpu_container()
    answer = one.run(time.time() + 60, asked(model=0, A01=1, A06=3), 2)
    assert answer.keys() == {"runs", "calls", "server", "since_ready", "cpu"} and answer["calls"] == 1 and answer["server"] > 0
    assert len(answer["runs"]) == 2 and answer["since_ready"] >= sum(sum(run["parts"].values()) for run in answer["runs"])
    for run in answer["runs"]:
        assert {name: seen["calls"] for name, seen in run["network"].items()} == {"model": 0, "A01": 1, "A06": 3}
        assert run["parts"]["A06"] >= run["network"]["A06"]["seconds"] >= 0.05  # three times 0.02
        labels, who = tool.through_the_client({**small_fields()[0], "image": np.full((2, 3), 3, np.uint8)}, run["answers"]["A06"])
        assert labels.tolist() == [[3] * 3] * 2 and who["gpu"] == "Tesla L4"
    assert one.run(time.time() + 60, asked(model=0), 1)["calls"] == 2  # so that a warm one is noticed


def test_a_gpu_container_gives_the_nuclei_to_the_detector(gpu_container):
    field = small_fields()[3]
    run, = gpu_container().run(time.time() + 60, [("A01", tool.through_the_client(field))], 1)["runs"]
    assert tool.through_the_client(field, run["answers"]["A01"])[0].tolist() == field["nuclei"].tolist()


def test_the_clock_at_the_network_is_there_for_one_request_only(monkeypatch, tmp_path):
    """Else the clocks of all requests would lie one around the other."""
    core, said = types.ModuleType("cellpose.core"), []
    core._forward = plain = lambda net, x: x
    package = types.ModuleType("cellpose")
    package.core = core
    for name, module in (("cellpose", package), ("cellpose.core", core)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(tool, "answers", lambda: said.append)
    monkeypatch.setattr(sys, "argv", [*sys.argv])  # `serve` leaves it to the server
    core.seen = []
    (tmp_path / "server.py").write_text("""
import contextlib
from cellpose import core

class Service:
    def infer(self, tiles):
        for tile in tiles:
            core._forward("network", tile)
        1 / len(tiles)

def main():
    for tiles in ("ab", "", "abc"):
        with contextlib.suppress(ZeroDivisionError):
            Service().infer(tiles)
        core.seen.append(core._forward)
""", encoding="utf-8")
    assert tool.main(["serve", str(tmp_path / "server.py")]) == 0
    assert [line["calls"] for line in said] == [2, 0, 3] and core.seen == [plain] * 3


def test_an_answer_without_the_times_of_its_network_is_a_failure(server, monkeypatch):
    monkeypatch.setattr(tool, "GPU_SERVER", server(lambda handler: (200, {}, b"labels")))
    until = time.monotonic() + 60
    assert tool.detections([("A01", b"image")], lambda late: {"code": f"no_line_by_{late == until}".lower()}, until) == {
        "code": "no_line_by_true"}


def test_a_gpu_call_that_comes_again_after_its_time_does_nothing(gpu_container):
    assert gpu_container().run(time.time() - 1, asked(A01=1), 1) == {"code": "call_expired"}


@pytest.mark.parametrize(("value", "code"), [(98, "cellpose_memory_exhausted"), (99, "server_ended")])
def test_a_failure_of_the_gpu_server_is_a_code_and_ends_the_row(value, code, gpu_container):
    """Also one that would not come again: three times in a row is without a break."""
    one = gpu_container()
    assert one.run(time.time() + 60, asked(model=0, A01=value, A06=1), 3)["runs"] == [{"code": code}] * 3
    assert one.process.wait(timeout=30) is not None


def test_a_gpu_server_that_does_not_start_is_a_code(gpu_container, app, monkeypatch, tmp_path):
    (tmp_path / "image/torch.py").write_text("class cuda:\n    is_available = staticmethod(lambda: False)\n")
    assert gpu_container().run(time.time() + 60, asked(A01=1), 1) == {"code": "server_not_started"}
    monkeypatch.setattr(app.subprocess, "Popen", lambda *args, **options: (_ for _ in ()).throw(OSError("no such file")))
    assert gpu_container().run(time.time() + 60, asked(A01=1), 1) == {"code": "server_not_started"}


@pytest.mark.parametrize("hanging", ["start", "image"])
def test_a_gpu_server_that_hangs_is_stopped_before_the_providers_limit(hanging, gpu_container, app, monkeypatch, tmp_path):
    if hanging == "start":
        (tmp_path / "image/torch.py").write_text("import time\ntime.sleep(600)\n")
    one = gpu_container()
    if hanging == "image":
        assert "runs" in one.run(time.time() + 60, asked(A01=1), 1)  # it has started, however slow this machine is
    monkeypatch.setitem(app.CPU, "timeout", 31)  # it stops 30 s before
    begun = time.monotonic()
    answer = one.run(time.time() + 60, asked(A01=97), 4)
    if hanging == "start":
        assert answer == {"code": "server_not_started"}
    else:
        assert answer.get("runs") == [{"code": "time_limit"}] * 4, answer.get("code")
    assert one.process.wait(timeout=30) is not None and time.monotonic() - begun < 25


@pytest.mark.parametrize("error, code", [(TimeoutError(), "time_limit"), (ConnectionResetError(), "server_ended")])
def test_a_wait_that_ends_early_by_the_clock_is_a_time_limit_all_the_same(monkeypatch, error, code):
    """On Windows a wait of one second can end some milliseconds before the clock has moved on by one."""
    def request(*_, **__):
        raise error
    monkeypatch.setattr(tool.http.client.HTTPConnection, "request", request)
    monkeypatch.setattr(tool.time, "monotonic", lambda: 10.0)
    assert tool.detections([("A01", b"")], lambda until: {}, 10.01) == {"code": code}


def analysis(folder, fiji, paths=","):
    """The real analysis process of a container, on this machine."""
    return subprocess.Popen(
        [sys.executable, "-W", "ignore", str(ROOT / "scripts/cloud_measure.py"), "inside", str(time.time())], text=True,
        encoding="utf-8", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env={**os.environ, "TMPDIR": str(folder / "tmp"), "MPLCONFIGDIR": str(folder / "matplotlib"),
             "CYTELLECT_DATA_DIR": str(folder / "data"), "CYTELLECT_FIJI_EXECUTABLE": fiji, "CYTELLECT_FAST_PATHS": paths})


@pytest.mark.parametrize("paths, used", [(",", ""), ("", tool.FAST_PATHS), ("engine-start", "engine-start")])
def test_the_analysis_process_says_that_its_engine_did_not_start(tmp_path, paths, used):
    """And which ways it uses, not what the variable holds: an empty one means all of them."""
    process = analysis(tmp_path, str(tmp_path / "no-fiji"), paths)
    out, _ = process.communicate(timeout=120)
    answer, = [json.loads(line) for line in out.splitlines()]
    assert answer["code"] == "engine_not_started" and answer["fast_paths"] == used and process.returncode == 0


@pytest.mark.fiji
def test_a_container_measures_a_public_image_and_gets_the_baseline(tmp_path, monkeypatch):
    """What the paid containers run, on this machine with the real engine: a cold start in parts, then one registered
    image of `actd`, whose outlines and values are those of the baseline (E1-1)."""
    fiji = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not fiji:
        pytest.skip("Real Fiji runtime not configured; this check has NOT passed")
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import baseline

    dataset, prepared = baseline.images("actd", tmp_path / "cache")
    dataset = {**dataset, "scenario": {**dataset["scenario"], "background": "none"}}  # one image has no comparison
    process = analysis(tmp_path, fiji)
    try:
        boot = json.loads(process.stdout.readline())
        assert boot.get("code") is None and all(boot[name] > 0 for name in ("python", "fiji", "answer"))
        field = {**prepared[0], "files": {stain: str(path) for stain, path in prepared[0]["files"].items()}}
        process.stdin.write(json.dumps({"set": "actd", "dataset": dataset, "fields": [
            {key: field[key] for key in ("id", "metadata", "files")}]}) + "\n")
        process.stdin.flush()
        answer = json.loads(process.stdout.readline())
    finally:
        process.stdin.close()
        process.wait(timeout=60)
    assert answer.get("code") is None
    parts = answer["parts"]
    regions = [parts[region] for region in ("nuclei", "nucleoli", "nucleoplasm")]
    assert all(regions) and sum(regions) <= parts["in_a_row"] and parts["nuclei_cpu"] > 0 and answer["peak_rss_mb"] > 100
    summary, report = baseline.compare(baseline.load(baseline.BASELINE), baseline.load(Path(answer["result"])), "cpu", True)
    assert report.found == [] and summary["recorded fields"] == {"actd": "1 of 18"}
