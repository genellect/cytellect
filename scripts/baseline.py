"""Keep what a released edition measures on the registered public images, and compare later results with it.

    B="uv run python scripts/baseline.py"
    $B record --here --output DIR --cache DIR [--sets actd,plk1]     # in this process; needs CYTELLECT_FIJI_EXECUTABLE
    $B record --api http://127.0.0.1:8001 --origin http://127.0.0.1:3087 --invite CODE --output DIR --cache DIR  # Docker
    $B record --api http://127.0.0.1:PORT --local --output DIR --cache DIR              # an installed Windows edition
    $B pack DIR                                                      # DIR becomes fixtures/public/baseline
    $B compare fixtures/public/baseline DIR [--outlines exact|cpu|gpu] [--judge AB] [--partial]
    $B conclusion fixtures/public/baseline actd/comparison CSV_DIR
    python3 scripts/baseline.py csv A B                              # two CSV files or folders; standard library only

Levels: A identical, B rounding error, C nuclei detected again, D nucleoli or cells detected again, E the conclusion
of a comparison. Limits and use: docs/validation.md. ``csv`` is for private data: it prints counts and relative
differences, never a value, a group or a file or folder name. The set `cellpose` needs a GPU: scripts/cloud_measure.py
records it, and ``pack`` adds it to the others.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "fixtures/public"
BASELINE = PUBLIC / "baseline"
DATASETS = ROOT / "services/showcase/datasets"
SCHEMA = "cytellect-baseline/1"
FILES = ("outlines.npz", "values.json.gz", "results.json.gz")
ORIGIN = ("release", "software", "engine", "machine", "recorded", "changed")  # of a recording, in manifest.json
MAXIMUM_BYTES = 3_000_000
SHOWN = 60
MEASURED, COMPUTED = 1e-12, 1e-9  # level B: measured values, statistics
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

# How a set defines its nucleoli: the NPM1 stain, or the dark places of the nuclear stain. The suffix is part of the
# region's name (nucleoli-dark). A set without a definition measures its nuclei only.
NPM1 = {"": {"source": "marker", "marker": "npm1", "algorithm": None}}
DARK = {"-dark": {"source": "dapi_poor", "marker": "", "algorithm": None}}
# "list" is a dataset list of the public demo, or, with "files" (field, stain, TIFF), a folder of fixtures/public.
# The first stain is the nuclear one. CI measures the sets marked "ci" again from their saved nuclei.
SETS: dict[str, dict] = {
    "actd": {"list": "zenodo-6643470-nucleolar.json", "nucleoli": NPM1, "backgrounds": ("raw", "automatic"),
             "statistics": True, "ci": True},
    "cisplatin": {"list": "zenodo-6643470-cisplatin.json", "nucleoli": NPM1, "backgrounds": ("automatic",),
                  "statistics": True},
    "oxaliplatin": {"list": "zenodo-6643470-oxaliplatin.json", "nucleoli": NPM1, "backgrounds": ("automatic",),
                    "statistics": True},
    "plk1": {"list": "cpg0016-jump-source13-plk1.json", "backgrounds": ("raw", "automatic"), "statistics": True,
             "ci": True},
    "large": {"list": "zenodo-6643470.json", "nucleoli": {**NPM1, **DARK}, "backgrounds": ("raw",)},
    "bbbc013": {"list": "bbbc013", "backgrounds": ("raw",), "ci": True,
                "stains": {"dapi": "DRAQ (DNA)", "gfp": "FKHR-EGFP"},
                "files": {well: {"dapi": f"{well}-dapi.tif", "gfp": f"{well}-gfp.tif"} for well in ("A01", "A06", "A12")}},
    "bbbc039": {"list": "bbbc039", "backgrounds": ("raw",), "ci": True, "stains": {"dna": "Hoechst"},
                "files": {name: {"dna": f"image/{name}.tif"} for name in (
                    "IXMtest_A09_s1_w1CE70AD49-290D-4312-82E6-CDC717F32637",
                    "IXMtest_A12_s7_w1EAEEA614-51ED-43B3-A4FF-088730911E4C",
                    "IXMtest_A16_s2_w15AF20A10-82AE-48FA-AC50-7AE8AC3AA544",
                    "IXMtest_A22_s8_w1E2AFE190-831D-4D9C-961E-3AA2ECB3599D",
                    "IXMtest_B02_s9_w124B5080D-EBE1-47D2-B147-C0F342039EDF")}},
    "nuclear-scale": {"list": "nuclear-scale", "backgrounds": ("raw",), "ci": True, "stains": {"dna": "Hoechst"},
                      "pixel_um": 0.325, "files": {"ds6b-30min-cis100-294-nuclear-640": {
                          "dna": "ds6b-30min-cis100-294-nuclear-640.tif"}}},
    # The raw labels of Cellpose, before the analysis binds them to a nucleus or measures them: the cells in the nuclear
    # stain of bbbc013, and the nucleoli within the nuclei of the NCL image (fixtures/public/nucleolar) and of the first
    # field of `large`, untreated, and the fourth, ActD.
    "cellpose": {"gpu": True, "regions": {
        "A01": "cell", "A06": "cell", "A12": "cell", "4DNFI7FAWT6C": "nucleoli",
        "40x_1.4_Rep1_Untreated_20211201_01_05": "nucleoli", "40x_1.4_Rep1_ActD1_20211201_01_51": "nucleoli"}},
}
RECORDED = [name for name, entry in SETS.items() if not entry.get("gpu")]  # by ``record``, all in one recording


@dataclass
class Record:
    """One recording. Names are ``<set>/<field>/<region>`` (outlines), with ``/<background>`` (values), and
    ``<set>/<comparison>`` (results); no image, pixel, path or generated number."""
    # <set>/<field>: {stain: {"sha256": …}} of its TIFF. A digest next to a stain's name ("dapi") trips the secret scan.
    fields: dict[str, dict] = field(default_factory=dict)
    outlines: dict = field(default_factory=dict)
    values: dict[str, dict] = field(default_factory=dict)
    results: dict[str, dict] = field(default_factory=dict)
    recipes: dict[str, dict] = field(default_factory=dict)
    origin: dict = field(default_factory=dict)  # software and engine, as the server recorded them

    def add(self, other: Record) -> None:
        for name in ("fields", "outlines", "values", "results", "recipes", "origin"):
            getattr(self, name).update(getattr(other, name))

    def masks(self) -> dict[str, str]:
        """The SHA-256 of each outline, the same under every background."""
        return {key.rsplit("/", 1)[0]: value["mask_sha256"] for key, value in self.values.items()}

    def only(self, sets) -> Record:
        """What belongs to these sets."""
        return Record(*({key: part[key] for key in part if key.split("/")[0] in sets}
                        for part in (self.fields, self.outlines, self.values, self.results, self.recipes)))


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# --- compare (levels A to D) -----------------------------------------------------------------------------------------

class Report:
    """The differences found, in order, and how much was compared."""

    def __init__(self) -> None:
        self.found: list[tuple[str, str, str, object, object]] = []
        self.compared: Counter[str] = Counter()
        self.inexact, self.largest = 0, 0.0

    def differs(self, level: str, place: str, column: str, old, new) -> None:
        self.found.append((level, place, column, old, new))

    def exact(self, place: str, column: str, old, new) -> None:
        self.compared["A"] += 1
        if old != new or isinstance(old, bool) != isinstance(new, bool):
            self.differs("A", place, column, old, new)

    def number(self, place: str, column: str, old, new, limit: float, scale: float) -> None:
        self.compared["B"] += 1
        if old == new:
            return
        self.inexact += 1
        difference = abs(old - new)
        self.largest = max(self.largest, difference / scale)
        if not difference <= limit * scale:
            self.differs("B", place, column, old, new)


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def scale_of(column: str, old, new, rows: tuple[dict, dict]) -> float:
    """The size a difference is judged against: the larger value; for a value left after subtracting a background also
    the value before it, and 1 for a logarithm (both can be close to 0, where a ratio says nothing)."""
    if column.startswith("log2_"):
        return 1.0
    sizes = [abs(old), abs(new)]
    if column.endswith("_corrected"):
        sizes += [abs(row[raw]) for row in rows if is_number(row.get(raw := column.removesuffix("_corrected")))]
    return max(sizes)


def walk(old, new, place: str, column: str, limit: float, report: Report, rows: tuple[dict, dict] = ({}, {})) -> None:
    """Every value of ``old`` in ``new``: numbers with a fraction at level B, all others at level A. A value only
    ``new`` has is an addition, not a difference."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key, value in old.items():
            inner = f"{column}.{key}" if column else key
            if key in new:
                walk(value, new[key], place, inner, limit, report, (old, new))
            else:
                report.differs("A", place, inner, "recorded", "missing")
    elif isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for index, (left, right) in enumerate(zip(old, new)):
            walk(left, right, place, f"{column}[{index}]", limit, report)
    elif is_number(old) and is_number(new) and (isinstance(old, float) or isinstance(new, float)):
        report.number(place, column, old, new, limit, scale_of(column.rsplit(".", 1)[-1], old, new, rows))
    elif isinstance(old, list) and isinstance(new, list):
        report.differs("A", place, column, f"{len(old)} entries", f"{len(new)} entries")
    else:
        report.exact(place, column, old, new)


def by_region(rows: list[dict]) -> dict[str, dict]:
    return {f"region {row['region_id']} {row['channel_id']}": row for row in rows}


def same_values(old: dict, new: dict, place: str, report: Report) -> None:
    """One region of one field under one background, measured from the same outline."""
    left, right = by_region(old["rows"]), by_region(new["rows"])
    report.exact(place, "regions in one only", sorted(left.keys() - right.keys()), sorted(right.keys() - left.keys()))
    for key in left:
        if key in right:
            walk(left[key], right[key], f"{place} {key}", "", MEASURED, report)
    # Raw values that said that nothing looked for a background, and beside which its level is recorded now (measurement
    # policy 1.3.0): the level is an addition, and so is what is said of it. A record of a detection alone has no backgrounds.
    levels = {cid for cid, record in (new.get("backgrounds") or {}).items() if (record or {}).get("background_source") == "automatic_level"}
    said = {key: value for key, value in old.items() if key != "rows"}
    if "backgrounds" in said:
        said["backgrounds"] = {cid: {} if cid in levels and (record or {}).get("reason") == "raw_measurement_only" else record
                               for cid, record in said["backgrounds"].items()}
    walk(said, new, place, "", MEASURED, report)


def overlap(old, new) -> dict:
    """Outlines of two label images paired one to one, the largest overlap (shared / joined pixels) first."""
    import numpy as np

    old_ids, old_at = np.unique(old, return_inverse=True)
    new_ids, new_at = np.unique(new, return_inverse=True)
    shared = np.bincount(old_at.ravel() * len(new_ids) + new_at.ravel(),
                         minlength=len(old_ids) * len(new_ids)).reshape(len(old_ids), len(new_ids))
    old_area, new_area = shared.sum(axis=1), shared.sum(axis=0)
    rows, columns = np.nonzero(shared * np.outer(old_ids != 0, new_ids != 0))
    common = shared[rows, columns]
    joined = old_area[rows] + new_area[columns] - common
    pairs: list[tuple[int, int]] = []
    used_old, used_new = {i for i, v in enumerate(old_ids) if v == 0}, {i for i, v in enumerate(new_ids) if v == 0}
    for index in np.argsort(-common / joined, kind="stable"):
        row, column = int(rows[index]), int(columns[index])
        if row not in used_old and column not in used_new:
            used_old.add(row)
            used_new.add(column)
            pairs.append((int(common[index]), int(joined[index])))
    alone = (sum(int(area) for i, area in enumerate(old_area) if i not in used_old)
             + sum(int(area) for i, area in enumerate(new_area) if i not in used_new))
    return {"pairs": pairs, "alone": alone,
            "old_count": int((old_ids != 0).sum()), "old_area": int(old_area[old_ids != 0].sum()),
            "new_count": int((new_ids != 0).sum()), "new_area": int(new_area[new_ids != 0].sum())}


def detected_nuclei(fields: dict[str, dict], report: Report) -> dict:
    """Level C: per field the same number of nuclei and a total area within 0.02 %, and over all fields 99 % of the
    baseline's nuclei overlapping their partner by 0.99 or more. Whole numbers, so a limit is met exactly."""
    for place, item in fields.items():
        if item["old_count"] != item["new_count"]:
            report.differs("C", place, "number of nuclei", item["old_count"], item["new_count"])
        if abs(item["new_area"] - item["old_area"]) * 10_000 > 2 * item["old_area"]:
            report.differs("C", place, "total area_px", item["old_area"], item["new_area"])
    total = sum(item["old_count"] for item in fields.values())
    close = sum(100 * common >= 99 * joined for item in fields.values() for common, joined in item["pairs"])
    if 100 * close < 99 * total:
        report.differs("C", "all fields", "nuclei overlapping by 0.99 or more", f"{total} nuclei", close)
    return {"fields": len(fields), "nuclei": total, "overlapping by 0.99 or more": close}


def detected_objects(fields: dict[str, dict], report: Report, kind: str) -> dict:
    """Level D: the changes of the number per field add up to at most 1 % of the baseline's number, and the shared
    pixels of the pairs are 0.99 or more of the joined pixels plus those without a partner, over all fields."""
    total = sum(item["old_count"] for item in fields.values())
    changed = sum(abs(item["new_count"] - item["old_count"]) for item in fields.values())
    common = sum(pair[0] for item in fields.values() for pair in item["pairs"])
    covered = sum(item["alone"] + sum(pair[1] for pair in item["pairs"]) for item in fields.values())
    if 100 * changed > total:
        report.differs("D", f"all {kind}", "changes of the number per field", f"{total} regions", changed)
    if 100 * common < 99 * covered:
        report.differs("D", f"all {kind}", "overlap agreement", ">= 0.99", round(common / covered, 6))
    return {"fields": len(fields), "regions": total, "changes of the number per field": changed,
            "overlap agreement": common / covered if covered else 1.0}


# The level that judges a region's outline when it was detected again; every other outline is compared at level A.
DETECTED = {"exact": {}, "cpu": {"nuclei": "C"}, "gpu": {"nucleoli": "D", "cell": "D"}}
MADE_FROM = {"nucleoli": ("nuclei",), "nucleoplasm": ("nuclei", "nucleoli")}


def region_kind(outline: str) -> str:
    """nucleoli for <set>/<field>/nucleoli-dark"""
    return outline.rsplit("/", 1)[1].partition("-")[0]


def parents(outline: str) -> list[str]:
    """The outlines a region is made from: nucleoplasm-dark from nuclei and nucleoli-dark."""
    place, region = outline.rsplit("/", 1)
    variant = region.removeprefix(region_kind(outline))
    return [f"{place}/{parent}{'' if parent == 'nuclei' else variant}"
            for parent in MADE_FROM.get(region_kind(outline), ())]


def in_set(names, name: str) -> list[str]:
    return [other for other in names if other.startswith(f"{name}/")]


def compare_outlines(base: Record, new: Record, outlines: str, report: Report) -> tuple[dict, dict, set[str]]:
    """Which outlines are the same, the levels C and D of those detected again, and the outlines whose values can be
    compared: the same ones, made from the same ones."""
    masks = [{key.rsplit("/", 1)[0]: value for key, value in record.values.items()} for record in (base, new)]
    same = {name: masks[0][name]["mask_sha256"] == masks[1][name]["mask_sha256"] for name in masks[0] if name in masks[1]}
    again: dict[str, dict[str, dict]] = {"C": {}, "D": {}}
    comparable, skipped = set(), 0
    for name, equal in same.items():
        level = DETECTED[outlines].get(region_kind(name), "A")
        if level != "A":
            again[level][name] = overlap(base.outlines[name], new.outlines[name])
        if outlines != "exact" and not all(same.get(parent, True) for parent in parents(name)):
            skipped += 1  # made from an outline that was detected differently
        elif equal:
            comparable.add(name)
        elif level == "A":
            report.differs("A", name, "outline", *(f"{len({row['region_id'] for row in side[name]['rows']})} regions, "
                                                   f"{side[name]['mask_sha256'][:12]}" for side in masks))
    levels: dict[str, dict] = {"A": {"same outlines": f"{sum(same.values())} of {len(same)}"}}
    if skipped:
        levels["A"]["outlines made from another outline, not compared"] = skipped
    if again["C"]:
        levels["C"] = detected_nuclei(again["C"], report)
    # Each kind by itself: cells cover so many more pixels that they would hide what changed in the nucleoli.
    for kind in dict.fromkeys(region_kind(name) for name in again["D"]):
        levels.setdefault("D", {})[kind] = detected_objects(
            {name: item for name, item in again["D"].items() if region_kind(name) == kind}, report, kind)
    return same, levels, comparable


def compare(base: Record, new: Record, outlines: str = "exact", partial: bool = False) -> tuple[dict, Report]:
    """What ``new`` recorded, against the baseline at every level but E. A set, region or background it did not record
    at all is listed; one it recorded for some of its fields only is a difference. ``partial``: fields were left out on
    purpose, so they are only counted."""
    report = Report()
    sets, all_sets = ([*dict.fromkeys(place.split("/")[0] for place in record.fields)] for record in (new, base))
    for place in base.fields:
        if not partial and place not in new.fields and place.split("/")[0] in sets:
            report.differs("A", place, "images", "recorded", "missing")
    for place, inputs in new.fields.items():
        if place in base.fields:
            walk(base.fields[place], inputs, place, "image", COMPUTED, report)
        else:
            report.differs("A", place, "images", "not in the baseline", "recorded")
    same, levels, comparable = compare_outlines(base, new, outlines, report)

    def recording(key: str) -> str:
        """<set>/<region>/<background>"""
        name, _, region, background = key.split("/")
        return f"{name}/{region}/{background}"

    recorded, left_out = {recording(key) for key in new.values}, set(all_sets) - set(sets)
    for key, value in base.values.items():
        if key.rsplit("/", 2)[0] not in new.fields:
            continue
        if key not in new.values and recording(key) not in recorded:
            left_out.add(recording(key))
        elif key not in new.values:
            report.differs("A", key, "values", "recorded", "missing")
        elif key.rsplit("/", 1)[0] in comparable:
            same_values(value, new.values[key], key, report)
    for key in new.values:
        if key not in base.values and key.rsplit("/", 2)[0] in base.fields:
            report.differs("A", key, "values", "not in the baseline", "recorded")

    compared, not_compared = 0, []
    recipes = Report()  # what a difference may come from; not judged itself
    for name in sets:
        walk(base.recipes.get(name, {}), new.recipes.get(name, {}), name, "", COMPUTED, recipes)
        # A comparison is made from every field of its set, so it is compared only when all their outlines are the same.
        whole = set(in_set(base.fields, name)) <= new.fields.keys() and set(in_set(same, name)) <= comparable
        for key in in_set(base.results, name):
            if whole and key in new.results:
                compared += 1
                walk(base.results[key], new.results[key], key, "", COMPUTED, report)
            elif whole and in_set(new.results, name):
                report.differs("A", key, "result", "recorded", "missing")
            else:
                not_compared.append(key)
    levels["A"]["compared"] = report.compared["A"]
    levels["B"] = {"fields": len({name.rsplit("/", 1)[0] for name in comparable}), "values": report.compared["B"],
                   "not identical": report.inexact, "largest relative difference": report.largest,
                   "comparisons": compared, "comparisons not compared": not_compared}
    counts = Counter(found[0] for found in report.found)
    return {"recorded fields": {name: f"{len(in_set(new.fields, name))} of {len(in_set(base.fields, name))}"
                                for name in sets},
            "not recorded": sorted(left_out),
            "recipes changed": [f"{place} {column}: {old} | {new}" for _, place, column, old, new in recipes.found],
            **{level: {**levels[level], "differences": counts[level]} for level in sorted(levels)}}, report


def print_differences(found: list) -> None:
    for level, place, column, old, new in found[:SHOWN]:
        print(f"{level} {place} {column}: {old} | {new}")
    if len(found) > SHOWN:
        print(f"… {len(found) - SHOWN} more")


def compare_command(args) -> int:
    judged = set(args.judge)
    if not judged <= set("ABCD") or (judged & set("CD")) - set(DETECTED[args.outlines].values()):
        raise SystemExit("--judge takes A and B, C with --outlines cpu and D with --outlines gpu")
    base, new = load(args.baseline), load(args.folder)
    summary, report = compare(base, new, args.outlines, args.partial)
    found = sorted(report.found, key=lambda item: (item[0] not in judged, item[0]))
    passed = bool(new.values) and not any(item[0] in judged for item in found)
    print(json.dumps({**summary, "judged": "".join(sorted(judged)), "passed": passed}, ensure_ascii=False, indent=1))
    print_differences(found)
    return 0 if passed else 1


# --- conclusion (level E) --------------------------------------------------------------------------------------------

def sign(value: float) -> int:
    return (value > 0) - (value < 0)


def conclusion(base: dict, new: dict) -> tuple[dict, list]:
    """Level E for one comparison of two groups: the difference moved by at most a tenth of the baseline's spread between
    runs, and the direction of every run, the side of 0.05 of a p value and whether an interval holds 0 are the same."""
    found: list[tuple[str, str, str, object, object]] = []

    def check(column: str, old, now) -> None:
        if old != now:
            found.append(("E", "comparison", column, old, now))

    sides = [result["estimates"] for result in (base, new)]
    for key in ("design", "control", "treatment"):
        check(key, sides[0][key], sides[1][key])
    if sides[0]["design"] == "paired":
        runs = [{run["pair"]: run["difference"] for run in side["runs"]} for side in sides]
        check("runs", sorted(runs[0]), sorted(runs[1]))
        spread = statistics.stdev(runs[0].values()) if len(runs[0]) > 1 else None
        centres = [statistics.fmean(run.values()) if run else math.nan for run in runs]
        for pair in runs[0].keys() & runs[1].keys():
            check(f"direction of run {pair}", sign(runs[0][pair]), sign(runs[1][pair]))
    else:
        groups = [{group["condition"]: group for group in side["groups"]} for side in sides]
        spreads = [group["sd"] for group in groups[0].values()]
        spread = None if None in spreads else min(spreads)
        centres = [group[side["treatment"]]["mean"] - group[side["control"]]["mean"]
                   if {side["treatment"], side["control"]} <= group.keys() else math.nan
                   for group, side in zip(groups, sides)]
        check("direction", sign(centres[0]), sign(centres[1]))
    change = abs(centres[1] - centres[0])
    if spread is None:
        found.append(("E", "comparison", "spread between runs", "one run", "cannot be judged"))
    elif not change <= spread / 10:
        found.append(("E", "comparison", "change of the difference / spread between runs", "<= 0.1",
                      change / spread if spread else math.inf))
    tests = [{(row["group_a"], row["group_b"]): row for row in result["comparisons"]} for result in (base, new)]
    check("tests", sorted(tests[0]), sorted(tests[1]))
    for pair in tests[0].keys() & tests[1].keys():
        for column in ("p_value", "p_holm"):
            check(f"{column} below 0.05", *(None if test[pair].get(column) is None else test[pair][column] < 0.05
                                            for test in tests))
    check("95% interval holds 0", *(None if side["difference"]["ci_low"] is None
                                    else side["difference"]["ci_low"] <= 0 <= side["difference"]["ci_high"] for side in sides))
    return {"difference": centres, "spread between runs": spread, "tests": len(tests[0]), "passed": not found}, found


def saved_tables(folder: Path) -> dict:
    """The result's estimates and comparisons, read back from the CSV files saved with it (UTF-8 with a byte-order mark)."""
    def rows(name: str, *numbers: str) -> list[dict]:
        path = folder / f"{name}.csv"
        if not path.is_file():
            return []  # a table without rows is not saved
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return [{**row, **{key: as_number(row[key]) for key in numbers}} for row in csv.DictReader(stream)]

    difference = next((row for row in rows("estimates", "ci_low", "ci_high") if row["quantity"] == "difference"), None)
    if difference is None:
        raise SystemExit("estimates.csv, with the difference of two groups, is missing in the folder")
    runs = rows("estimates-runs", "difference")
    return {"estimates": {"design": "paired" if runs else "independent", "difference": difference, "runs": runs,
                          "control": difference["control"], "treatment": difference["treatment"],
                          "groups": rows("estimates-groups", "mean", "sd")},
            "comparisons": rows("comparisons", "p_value", "p_holm")}


def conclusion_command(args) -> int:
    results = load(args.baseline).results
    if args.name not in results:
        raise SystemExit(f"{args.name} is not one of the baseline's comparisons: {', '.join(sorted(results))}")
    summary, found = conclusion(results[args.name], saved_tables(args.folder))
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print_differences(found)
    return 1 if found else 0


# --- csv (private data, standard library only) -----------------------------------------------------------------------

# The CSV files the product saves. Any other file is "other": neither its name nor its column names are printed.
KINDS = frozenset("""associations comparisons compartment-missing counts differences estimates estimates-groups
    estimates-runs excluded-failed-fields experimental-units field-outcomes field-summary graphical-summary missingness
    model-coefficients model-predictions nucleus-table columns observations omnibus pair-ledger plot-data positive-limits
    positive-nuclei region-partition regions repeat-trend sample-summary selection sensitivity-comparisons
    sensitivity-counts sensitivity-status source-fields unit-ledger unit-summary""".split())
# The number columns of those files. Any other column is printed by its position: its name may be that of a group.
COLUMNS = frozenset("""acquisition_saturation_fraction area_px area_um2 background_median bandwidth bin_left bin_right brightness
    ci_high ci_low coefficient complete_pairs confidence_level control corrected_k corrected_log2_k count
    degrees_of_freedom difference effect estimate excluded excluded_fields excluded_nucleoli excluded_observations
    experimental_units explicitly_excluded_units fields found gate_selected gate_unselected gfp_gate_maximum
    gfp_gate_threshold grid_points input_fields input_observations input_rows input_units integrated
    integrated_corrected largest_nucleolus_area_px largest_nucleolus_fraction limit max maximum mean mean_corrected measured median
    median_corrected min minimum missing missing_fraction missing_metric_selected missing_observations n n_a n_b n_units
    nuclei nucleolar_area_fraction nucleolar_area_px nucleolar_area_um2 nucleolar_circularity nucleolar_count
    nucleolar_eccentricity nucleus_area_px nucleus_area_um2 observations p_holm p_value pair pixel_size_x_um
    pixel_size_y_um positive q1 q3 ratio raw_k raw_log2_k reference_area_px reference_area_um2 reference_corrected_integrated
    reference_corrected_mean reference_raw_integrated reference_raw_mean resolved run sample samples scale sd selected_fields
    selected_observations selected_rows standard_error statistic storage_limit_fraction target_area_px target_area_um2
    target_corrected_integrated target_corrected_mean target_raw_integrated target_raw_mean treatment units value
    whisker_high whisker_low zero""".split())


def as_number(text: str | None) -> float | None:
    try:
        value = float(text or "")
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def kind_of(name: str) -> str:
    """The product's name of a table, without what a browser or a download adds; x- and y- are an association's axes."""
    stem = re.sub(r"( \(\d+\)|-[0-9a-f-]{36})$", "", Path(name).stem)
    return stem if re.sub("^[xy]-", "", stem) in KINDS else "other"


def column_kind(name: str, values: list[str]) -> str:
    """How a column is used: generated numbers, hashes, lists and the methods text differ between any two editions
    ("skip"), text pairs the rows, numbers are compared. A region's own number (…_id) and a date pair the rows too."""
    filled = [value for value in values if value]
    if (name == "methods" or any(UUID.search(value) or re.fullmatch("[0-9a-f]{64}", value) for value in filled)
            or (filled and all(value[0] in "[{" for value in filled))):
        return "skip"
    if filled and all(as_number(value) is not None for value in filled) and not name.endswith(("_id", "_date")):
        return "number"
    return "text"


def compare_tables(first: list[dict], second: list[dict], kind: str) -> dict:
    """Pair the rows whose text columns agree, in the order of their numbers, and compare the numbers of each pair."""
    names = [list(dict.fromkeys(key for row in rows for key in row)) for rows in (first, second)]
    shared = [name for name in names[0] if name in names[1]]
    used = {name: column_kind(name, [row.get(name) or "" for rows in (first, second) for row in rows]) for name in shared}
    text = [name for name in shared if used[name] == "text"]
    numbers = [name for name in shared if used[name] == "number"]

    def grouped(rows: list[dict]) -> dict[tuple, list[list[float | None]]]:
        groups = defaultdict(list)
        for row in rows:
            groups[tuple(row.get(name) or "" for name in text)].append([as_number(row.get(name)) for name in numbers])
        # Six digits: rows that differ by rounding only are still sorted alike.
        return {key: sorted(group, key=lambda row: [(value is None, float(f"{value or 0:.6g}")) for value in row])
                for key, group in groups.items()}

    left, right = grouped(first), grouped(second)
    matched, over, largest = 0, 0, dict.fromkeys(numbers, 0.0)
    for key in left.keys() & right.keys():
        for one, other in zip(left[key], right[key]):
            matched += 1
            for name, a, b in zip(numbers, one, other):
                if a == b:
                    continue
                difference = math.inf if a is None or b is None else abs(a - b) / max(abs(a), abs(b))
                largest[name] = max(largest[name], difference)
                over += difference > COMPUTED
    stains = list(dict.fromkeys(name.split("__")[0] for name in names[0] if "__" in name))

    def shown(name: str) -> str:
        # A column of the per-nucleus table starts with its stain: print which one, not what it is called.
        stain, _, measure = name.partition("__")
        if kind == "other" or (measure or name) not in COLUMNS:
            return f"column {names[0].index(name) + 1}"
        return f"stain {stains.index(stain) + 1} {measure}" if measure else name

    return {"csv": kind, "rows": [len(first), len(second)], "matched": matched, "over 1e-9": over,
            "columns in one file only": len(set(names[0]) ^ set(names[1])),
            "largest relative difference": {
                shown(name): value if math.isfinite(value) else "a value is missing in one file"
                for name in numbers if (value := largest[name])}}


def csv_command(args) -> int:
    def files(path: Path) -> dict[str, Path]:
        return ({found.relative_to(path).as_posix(): found for found in path.rglob("*.csv")} if path.is_dir()
                else {"": path})

    def table(path: Path) -> list[dict]:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if any(None in row for row in rows):
            raise csv.Error("a row is longer than the header")
        return rows

    def by_name(found: dict[str, Path]) -> dict[str, list[Path]]:
        """A generated number in a name (region-partition-<field>.csv) differs between two editions."""
        names = defaultdict(list)
        for name in sorted(found):
            names[UUID.sub("*", name)].append(found[name])
        return names

    try:
        first, second = files(args.first), files(args.second)
        if ("" in first) != ("" in second):
            raise SystemExit("give two files or two folders")
        left, right = by_name(first), by_name(second)
        compared, passed = 0, len(first) == len(second)
        for name in sorted(left.keys() & right.keys(), key=lambda name: (kind_of(left[name][0].name), name)):
            sides = [[table(path) for path in found[name]] for found in (left, right)]
            # Of several files with one name, those that agree best are compared with each other.
            results = [(compare_tables(one, other, kind_of(left[name][0].name)), i, j)
                       for i, one in enumerate(sides[0]) for j, other in enumerate(sides[1])]
            used: tuple[set[int], set[int]] = (set(), set())
            for result, i, j in sorted(results, key=lambda item: (sum(item[0]["rows"]) - 2 * item[0]["matched"],
                                                                 item[0]["over 1e-9"])):
                if i in used[0] or j in used[1]:
                    continue
                used[0].add(i)
                used[1].add(j)
                compared += 1
                passed &= (result["rows"] == [result["matched"]] * 2 and not result["over 1e-9"]
                           and not result["columns in one file only"])
                print(json.dumps(result))
    except (OSError, UnicodeError, csv.Error) as error:
        # The message of the error would name the file.
        raise SystemExit(f"a CSV file could not be read ({type(error).__name__}); it has to be UTF-8") from None
    passed = passed and compared == len(first) > 0
    print(json.dumps({"compared": compared, "in one folder only": len(first) + len(second) - 2 * compared, "passed": passed}))
    return 0 if passed else 1


# --- record and pack -------------------------------------------------------------------------------------------------

def listed(name: str) -> list[str]:
    """The fields of a set, as its list names them."""
    entry = SETS[name]
    own = entry.get("files") or entry.get("regions")
    return list(own) if own else [item["id"] for item in read_json(DATASETS / entry["list"])["fields"]]


def published(name: str) -> list[dict]:
    """The datasets a set is made from, with their source and license."""
    entry = SETS[name]
    if entry.get("gpu"):
        return [*published("bbbc013"), read_json(PUBLIC / "nucleolar/manifest.json"), *published("large")]
    return [read_json(PUBLIC / entry["list"] / "manifest.json") if "files" in entry
            else read_json(DATASETS / entry["list"])["dataset"]]


def images(name: str, cache: Path) -> tuple[dict, list[dict]]:
    """The set's dataset list and its 2D TIFFs, as ``build.prepare`` returns them."""
    from cytellect_showcase import build

    entry = SETS[name]
    if "files" in entry:
        folder = PUBLIC / entry["list"]
        channels = [{"channel_id": stain, "stain": label, "role": "measure" if index else "nuclear"}
                    for index, (stain, label) in enumerate(entry["stains"].items())]
        size = entry.get("pixel_um")
        dataset = {"id": name, "channels": channels,
                   "calibration": {"pixel_size_x_um": size, "pixel_size_y_um": size} if size else None}
        return dataset, [{"id": key, "metadata": {}, "files": {stain: folder / file for stain, file in files.items()}}
                         for key, files in entry["files"].items()]
    dataset = read_json(DATASETS / entry["list"])
    folder, demo = cache / "prepared" / name, build.PUBLIC / "manifest.json"
    scenes = {scene["id"]: scene for scene in read_json(demo)["scenes"]} if demo.is_file() else {}
    if dataset["id"] not in scenes:
        return dataset, build.prepare(dataset, cache, folder)
    # The published demo holds the TIFFs `prepare` made from this list: the same bytes, and nothing to download.
    derived = {item["id"]: item["derivation"] for item in scenes[dataset["id"]]["fields"]}
    folder.mkdir(parents=True, exist_ok=True)
    wanted: dict[str, Path] = {}
    prepared = []
    for item in dataset["fields"]:
        files = {}
        for stain, plane in item["planes"].items():
            made = derived[item["id"]][stain]
            source = dataset["sources"][plane["source"]].get("sha256", made["source_sha256"])
            if (made["source"], made["source_sha256"]) != (plane["source"], source):
                raise SystemExit(f"{name}: the published demo was made from another image of {item['id']}")
            files[stain] = wanted[made["tiff_sha256"]] = folder / f"{item['id']}-{stain}.tif"
        prepared.append({"id": item["id"], "files": files, "metadata": item["metadata"]})
    with zipfile.ZipFile(build.PUBLIC / "seed.zip") as archive:
        for member in archive.namelist():
            if wanted and re.fullmatch(r"workspaces/[^/]+/fields/[^/]+/ch\d\.tif", member):
                data = archive.read(member)
                if path := wanted.pop(digest(data), None):
                    path.write_bytes(data)
    if wanted:
        raise SystemExit(f"{name}: {len(wanted)} images of the dataset list are not in the published demo")
    return dataset, prepared


def named(value, names: dict[str, str]):
    """A field's generated number written as its name in the dataset list; the other numbers (revisions) left out."""
    if isinstance(value, dict):
        return {key: named(inner, names) for key, inner in value.items()
                if not (isinstance(inner, str) and UUID.fullmatch(inner) and inner not in names)}
    if isinstance(value, list):
        return [named(inner, names) for inner in value]
    return UUID.sub(lambda found: names.get(found.group(0), "*"), value) if isinstance(value, str) else value


def open_set(api, name: str, dataset: dict, prepared: list[dict]):
    """A new workspace with the set's images, stains and declared experiment."""
    from cytellect_showcase import build

    space = build.Workspace(api, api.post("/v1/workspaces", {"title": name})["id"])
    space.selection()
    build.import_fields(space, dataset, prepared)
    space.assignments_version = api.put(f"/v1/workspaces/{space.wid}/channel-assignments", {
        "version": 0, "assignments": [{key: channel.get(key) for key in ("channel_id", "stain", "role")}
                                      for channel in dataset["channels"]]})["version"]
    space.experiment = build.experiment_design(dataset, space.fields)
    return space


def measure(space, name: str, dataset: dict, outlines: bool = True) -> Record:
    """Run the set as the workspace does and collect what it saved. Without ``outlines`` the label images are not
    fetched; every value still carries the SHA-256 of its outline."""
    entry, api, record = SETS[name], space.api, Record()
    names = {item["id"]: item["key"] for item in space.fields}
    for item in api.get(f"/v1/workspaces/{space.wid}/region-fields"):
        inputs = item["image_info"]["inputs"]
        record.fields[f"{name}/{names[item['id']]}"] = {
            channel["channel_id"]: {"sha256": inputs[f"ch{index}"]["sha256"]}
            for index, channel in enumerate(dataset["channels"])}
    masks: dict[str, str] = {}
    for background in entry["backgrounds"]:
        space.settings["background"] = background
        fetch = []
        for variant, definition in entry.get("nucleoli", {"": None}).items():
            if definition:
                space.settings["nucleolarDefinition"].update(definition)
            space.run("nucleoplasm" if definition else "nuclei")
            for region in ("nuclei", "nucleoli", "nucleoplasm") if definition else ("nuclei",):
                shown = region if region == "nuclei" else region + variant
                for fid, revision in sorted(space.adopted(region).items(), key=lambda pair: names[pair[0]]):
                    place = f"{name}/{names[fid]}/{shown}"
                    if f"{place}/{background}" in record.values:
                        continue  # the nuclei of the second definition are those of the first
                    value, recipe, policy = region_values(api, revision, fid, region, names)
                    record.values[f"{place}/{background}"] = value
                    recipes = record.recipes.setdefault(name, {"measurement": {}})
                    recipes.setdefault(shown, recipe)
                    recipes["measurement"].setdefault(background, policy)
                    if masks.setdefault(place, value["mask_sha256"]) != value["mask_sha256"]:
                        raise SystemExit(f"{place}: the outline depends on the background")
                    if place not in record.outlines and outlines:
                        fetch.append((place, revision, fid))
        for start in range(0, len(fetch), 8):  # the API accepts ten waiting jobs
            save_outlines(space, fetch[start:start + 8], masks, record)
        if entry.get("statistics") and background == dataset["scenario"].get("background", "raw"):
            for key, result in comparisons(space, dataset["scenario"], names).items():
                record.results[f"{name}/{key}"] = result
    return record


def region_values(api, revision: str, fid: str, region: str, names: dict[str, str]) -> tuple[dict, dict, dict]:
    """One region of one field as the API returns it, the recipe that made it and the versions that measured it."""
    report = api.get(f"/v1/revisions/{revision}/region-measurements")
    table = report["field_tables"][fid]
    summary = None
    if region == "nucleoplasm":
        summary = api.get(f"/v1/revisions/{revision}/compartment-summary?field_id={fid}")
    value = {"mask_sha256": report["field_masks"][fid]["mask_sha256"], "status": report["field_outcomes"][fid],
             "failure": next((item["reason"] for item in report["field_failures"] if item["field_id"] == fid), None),
             "rows": [{key: inner for key, inner in row.items() if key != "field_id"} for row in table["rows"]],
             "backgrounds": {item["channel"]["channel_id"]: item["background"] for item in table["channel_provenance"]},
             "summary": summary, "exclusions": report["exclusions"]}
    recipe = {key: inner for key, inner in report["recipe"].items() if inner is not None}
    return named(value, names), named(recipe, names), {"protocol": report["protocol_version"], **report["measurement"]}


def save_outlines(space, fetch: list[tuple[str, str, str]], masks: dict[str, str], record: Record) -> None:
    """The label images, from the analysis ZIP a researcher can save, each checked against its recorded SHA-256."""
    import numpy as np
    from cytellect_analysis.regions import _array_hash
    from cytellect_showcase import build

    jobs = [space.api.post(f"/v1/revisions/{revision}/export")["job_id"] for _, revision, _ in fetch]
    for job, (place, _, fid) in zip(jobs, fetch):
        build.wait_job(space.api, space.wid, job)
        response = space.api.client.get(f"/v1/jobs/{job}/files/analysis.zip")
        response.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            labels = np.load(io.BytesIO(archive.read(f"masks/{fid}/labels.npy")), allow_pickle=False)
            provenance = json.loads(archive.read("provenance.json"))
            environment = json.loads(archive.read("environment.json"))
        if _array_hash(labels, "<u4") != masks[place]:
            raise SystemExit(f"{place}: the exported outline is not the measured one")
        record.outlines[place] = labels.astype(np.uint32)
        software = {key: value for key, value in provenance["software"].items() if key != "source_files"}
        record.origin["software"] = {**software, "packages": environment["packages"]}
        if place.endswith("/nuclei"):
            engine = provenance["fields"][fid]["detector"]["engine"]
            record.origin["engine"] = {key: engine.get(key) for key in (
                "engine", "model", "model_sha256", "runtime_lock_sha256", "bridge_sha256", "java_version")}


def comparisons(space, plan: dict, names: dict[str, str]) -> dict[str, dict]:
    """The dataset's planned comparisons, calculated and named as ``build.scenario`` does."""
    planned = {"comparison": plan["statistics"]["comparison"],
               **{f"companion-{item['metric']}": item for item in plan.get("companions", [])}}
    found = {}
    for key, analysis in planned.items():
        result = named(space.calculate(
            "comparison", analysis["target"], analysis["metric"], analysis.get("channel"), plan["unit_definition"],
            paired=analysis.get("design") == "paired", pairing=plan.get("pairing_basis", ""))["result"], names)
        # These two are listed in the order of generated numbers.
        found[key] = {"estimates": result["estimates"], "comparisons": result["comparisons"], "counts": result["counts"],
                      **{part: sorted(result[part], key=lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False))
                         for part in ("unit_summary", "missingness")}}
    return found


def gpu_fields(cache: Path) -> list[dict]:
    """The fields of `cellpose` with what their detector is given: one plane as it is, the nuclei to look for nucleoli in,
    and the product's own settings. The NCL image may not be kept in the repository: it comes from its publisher, checked
    against its SHA-256, and Fiji finds its nuclei here unless the baseline has them. The other nuclei are the baseline's."""
    import tifffile
    from cytellect_analysis.cellpose_engine import CellposeDetectorSpec, NclParentCellposeDetectorSpec
    from cytellect_showcase import build

    saved, found = load(BASELINE), []
    ncl = read_json(PUBLIC / "nucleolar/manifest.json")
    place, fiji = f"cellpose/{ncl['accession']}/nuclei", os.environ.get("CYTELLECT_FIJI_EXECUTABLE", "")
    if place not in saved.outlines and not fiji:
        raise SystemExit("set CYTELLECT_FIJI_EXECUTABLE (python3 scripts/dev.py doctor): the nuclei of the NCL image need it")

    for name, files in SETS["bbbc013"]["files"].items():
        path = PUBLIC / SETS["bbbc013"]["list"] / files["dapi"]
        found.append({"id": name, "image": tifffile.imread(path), "nuclei": None,
                      "inputs": {"dapi": {"sha256": digest(path.read_bytes())}}})
    source = {"url": ncl["download_url"], **{key: ncl[key] for key in ("bytes", "md5", "sha256")}}
    array, axes = build.read_source(build.download(source, cache), source)
    planes = {stain: build.select_plane(array, axes, {"C": index})
              for stain, index in ncl["schema"]["channel_map"].items()}
    found.append({"id": ncl["accession"], "image": planes["ncl"], "inputs": {stain: {"sha256": ncl["sha256"]} for stain in planes},
                  "nuclei": saved.outlines[place] if place in saved.outlines else nuclei_of(planes["dapi"], fiji)})
    dataset = read_json(DATASETS / SETS["large"]["list"])
    dataset["fields"] = [item for item in dataset["fields"] if item["id"] in SETS["cellpose"]["regions"]]
    with tempfile.TemporaryDirectory(prefix="cytellect-baseline-") as work:
        for item in build.prepare(dataset, cache, Path(work)):
            inputs = {stain: {"sha256": digest(path.read_bytes())} for stain, path in item["files"].items()}
            if inputs != saved.fields[f"large/{item['id']}"]:
                raise SystemExit(f"{item['id']}: the baseline's nuclei were found in another image")
            found.append({"id": item["id"], "image": tifffile.imread(item["files"]["npm1"]), "inputs": inputs,
                          "nuclei": saved.outlines[f"large/{item['id']}/nuclei"]})
    detectors = {"cell": CellposeDetectorSpec(), "nucleoli": NclParentCellposeDetectorSpec()}
    return [{**given, "detector": detectors[SETS["cellpose"]["regions"][given["id"]]]} for given in found]


def nuclei_of(image, fiji: str):
    """The nuclei StarDist finds, at the size the product chooses by itself."""
    from cytellect_analysis.engine import detect_nuclei, needs_tiles
    from cytellect_analysis.nuclear_detection import detect_sized_nuclei
    from cytellect_analysis.region_contracts import NuclearDetectorSpec

    with tempfile.TemporaryDirectory(prefix="cytellect-baseline-", ignore_cleanup_errors=True) as work:
        return detect_sized_nuclei(image, lambda side, number: detect_nuclei(
            image, NuclearDetectorSpec(), Path(work) / f"engine-{number}", fiji, detection_max_side=side,
            in_tiles=needs_tiles(image.shape, side)))[0]


def nuclei_given(fields: list[dict]) -> dict[str, str]:
    """The nuclei of ``gpu_fields`` as ``Record.masks`` of what a GPU made of them names them."""
    from cytellect_analysis.regions import _array_hash

    return {f"cellpose/{given['id']}/nuclei": _array_hash(given["nuclei"], "<u4") for given in fields
            if given["nuclei"] is not None}


def gpu_record(fields: list[dict], found: list[tuple]) -> Record:
    """What a GPU made of ``gpu_fields``: for each its raw labels and what the server says of the run."""
    import numpy as np
    from cytellect_analysis.regions import _array_hash

    record = Record()
    for given, (labels, run) in zip(fields, found, strict=True):
        place, region = f"cellpose/{given['id']}", SETS["cellpose"]["regions"][given["id"]]
        record.fields[place] = given["inputs"]
        record.recipes.setdefault("cellpose", {})[region] = given["detector"].model_dump(mode="json")
        for name, outline in ((region, labels), ("nuclei", given["nuclei"])):
            if outline is not None:
                record.outlines[f"{place}/{name}"] = outline.astype(np.uint32)
                record.values[f"{place}/{name}/raw"] = {"mask_sha256": _array_hash(outline, "<u4"), "rows": []}
        record.origin["engine"] = {**run["service"], "precision": run["precision"], "packages": run["runtime_packages"]}
    return record


def git(*arguments: str) -> str:
    return subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def machine() -> dict:
    """The processor and system the numbers came from: the server runs on the machine that records."""
    cpu, flags, info = platform.processor(), [], Path("/proc/cpuinfo")
    if info.is_file():
        lines = dict(re.findall(r"^(model name|flags)\s*:\s*(.*)$", info.read_text(encoding="utf-8"), re.M))
        cpu, flags = lines.get("model name", cpu), lines.get("flags", "").split()
    return {"cpu": cpu, "flags": sorted(flag for flag in flags if re.match("sse|ssse|avx|fma|f16c|bmi|amx", flag)),
            "os": f"{platform.system()} {platform.machine()}"}


def packed(value):
    """Lists of rows written as columns: the same values, in about 40 % less space."""
    if isinstance(value, dict):
        return {key: packed(inner) for key, inner in value.items()}
    if (isinstance(value, list) and value
            and all(isinstance(row, dict) and row and row.keys() == value[0].keys() for row in value)):
        return {"columns": {key: [row[key] for row in value] for key in value[0]}}
    return value


def unpacked(value):
    if not isinstance(value, dict):
        return value
    if value.keys() == {"columns"}:
        return [dict(zip(value["columns"], row)) for row in zip(*value["columns"].values())]
    return {key: unpacked(inner) for key, inner in value.items()}


def write(record: Record, folder: Path, manifest: dict) -> None:
    """The four files; the same record gives the same bytes."""
    import numpy as np

    folder.mkdir(parents=True, exist_ok=True)
    # np.load reads it like any .npz; LZMA takes half the space of np.savez_compressed.
    with zipfile.ZipFile(folder / FILES[0], "w", zipfile.ZIP_LZMA) as archive:
        for name, labels in sorted(record.outlines.items()):
            with archive.open(f"{name}.npy", "w") as stream:
                np.save(stream, labels, allow_pickle=False)
    for name, value in zip(FILES[1:], (packed(record.values), record.results)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        (folder / name).write_bytes(gzip.compress(text.encode("utf-8"), 9, mtime=0))
    manifest = {"schema": SCHEMA, **manifest, "recipes": record.recipes, "fields": record.fields,
                "files": {name: digest((folder / name).read_bytes()) for name in FILES}}
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                                          newline="\n")


def load(folder: Path) -> Record:
    import numpy as np

    manifest = read_json(folder / "manifest.json")
    if manifest.get("schema") != SCHEMA:
        raise SystemExit(f"manifest.json is not {SCHEMA}")
    for name in FILES:
        if digest((folder / name).read_bytes()) != manifest["files"][name]:
            raise SystemExit(f"{name} is not the file its manifest describes")
    values, results = (json.loads(gzip.decompress((folder / name).read_bytes())) for name in FILES[1:])
    # The label images are read from the archive when a level needs them.
    return Record(manifest["fields"], np.load(folder / FILES[0], allow_pickle=False), unpacked(values), results,
                  manifest["recipes"])


def open_server(args, work: Path):
    """The API to record: in this process, or a running edition reached as its own screen reaches it."""
    from cytellect_showcase import build

    if args.here:
        from cytellect_analysis.engine import configure_bridge_cache

        fiji = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
        if not fiji:
            raise SystemExit("set CYTELLECT_FIJI_EXECUTABLE (python3 scripts/dev.py doctor)")
        # The commit is kept only for the source as committed. One left in the shell would name another version.
        os.environ.pop("CYTELLECT_CODE_REVISION", None)
        if not git("status", "--porcelain", "--", "packages", "services"):
            os.environ["CYTELLECT_CODE_REVISION"] = git("rev-parse", "HEAD")
        # As a worker does. Without it, CYTELLECT_FAST_PATHS=engine-start would leave the start of the engine as it is.
        configure_bridge_cache(work / "engine-cache")
        return build.open_api(work / "data", "http://127.0.0.1", fiji), "checkout"
    import httpx

    # A server on this machine: the proxy settings of the environment do not apply.
    client = httpx.Client(base_url=args.api, timeout=600, trust_env=False)
    api = build.Api(client, None, None, args.origin or args.api)
    if args.local:
        if not api.get("/v1/local/setup")["ready"]:
            raise SystemExit("the installed edition is not ready")
        api.post("/v1/local/session", {})
        return api, "installed"
    api.post("/v1/invitations/redeem", {"token": args.invite})
    # Only the Docker Desktop edition has this route.
    docker = client.post("/v1/desktop/session", headers={**build.HEADERS, "origin": api.origin}).status_code != 404
    return api, "docker" if docker else "server"


def record_command(args) -> int:
    from cytellect_showcase import build

    output, cache = build.outside_checkout(args.output), build.outside_checkout(args.cache)
    names = args.sets.split(",") if args.sets else RECORDED
    if set(names) - set(RECORDED):
        raise SystemExit(f"--sets takes {', '.join(RECORDED)}")
    if not args.here and not args.local and not args.invite:
        raise SystemExit("--api needs --invite, or --local for an installed Windows edition")
    record = Record()
    with tempfile.TemporaryDirectory(prefix="cytellect-baseline-", ignore_cleanup_errors=True) as work:
        api, edition = open_server(args, Path(work))
        try:
            for name in names:
                started = time.perf_counter()
                dataset, prepared = images(name, cache)
                space = open_set(api, name, dataset, prepared)
                record.add(measure(space, name, dataset))
                api.client.delete(f"/v1/workspaces/{space.wid}", headers={**build.HEADERS, "origin": api.origin})
                software = {"edition": edition, **record.origin["software"]}
                commit = software.pop("git_commit")
                tag = git("describe", "--tags", "--exact-match", commit) if commit else ""
                # Written after every set: a recording that stops keeps the finished ones.
                write(record, output, {
                    "release": {"tag": tag or None, "commit": commit}, "software": software,
                    "engine": record.origin["engine"], "machine": machine(),
                    "recorded": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
                build.log(name, f"{len(prepared)} fields, {time.perf_counter() - started:.0f} s")
        finally:
            api.client.close()
    return 0


def pack_command(args) -> int:
    """Put a recording into the repository and register its outlines as a public file (scripts/check_public_tree.py).

    The baseline has two parts, each from one recording: the sets of ``record``, and `cellpose` from a GPU. A recording
    replaces its own part, whole; the other stays as it is.
    """
    record, manifest = load(args.folder), read_json(args.folder / "manifest.json")
    gpu = all(place.startswith("cellpose/") for place in record.fields)
    part = {"cellpose"} if gpu else set(RECORDED)
    missing = [place for name in SETS if name in part for key in listed(name)
               if (place := f"{name}/{key}") not in record.fields]
    if missing:
        raise SystemExit(f"the recording lacks {len(missing)} fields, the first of them {missing[0]}; "
                         "the baseline holds every field of every set")
    record, origin = record.only(part), {key: manifest[key] for key in ORIGIN if key in manifest}
    if (BASELINE / "manifest.json").is_file():
        kept, before = load(BASELINE).only(set(SETS) - part), read_json(BASELINE / "manifest.json")
        if gpu:
            origin = {**{key: before[key] for key in ORIGIN if key in before}, "cellpose": origin}
        elif "cellpose" in before:
            origin["cellpose"] = before["cellpose"]
        first, second = (kept, record) if gpu else (record, kept)
        first.add(second)
        record = first
    with tempfile.TemporaryDirectory(prefix="cytellect-baseline-") as work:
        write(record, Path(work), origin)
        size = sum((Path(work) / name).stat().st_size for name in (*FILES, "manifest.json"))
        if size > MAXIMUM_BYTES:
            raise SystemExit(f"the baseline would have {size:,} bytes, more than {MAXIMUM_BYTES:,}")
        BASELINE.mkdir(parents=True, exist_ok=True)
        for name in (*FILES, "manifest.json"):
            shutil.copyfile(Path(work) / name, BASELINE / name)
    known = [item for name in dict.fromkeys(place.split("/")[0] for place in record.fields) for item in published(name)]
    registry = BASELINE.parent / "allowlist.json"
    allowed = read_json(registry)
    allowed[f"fixtures/public/baseline/{FILES[0]}"] = {
        "sha256": digest((BASELINE / FILES[0]).read_bytes()),
        "source": " ; ".join(sorted({item["source"] for item in known})),
        "license": " ; ".join(sorted({item["license"] for item in known})),
        "note": "Outlines Cytellect detected on these public images (scripts/baseline.py); the adjacent manifest.json "
                "lists the fields and the SHA-256 of every image"}
    registry.write_text(json.dumps(allowed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"fields": len(record.fields), "bytes": size}))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="run the sets on a server and write the four files")
    server = record.add_mutually_exclusive_group(required=True)
    server.add_argument("--here", action="store_true", help="the API and the analysis in this process")
    server.add_argument("--api", help="the address of a running edition on this machine")
    record.add_argument("--origin", help="the address of that edition's screen, when it differs from --api")
    record.add_argument("--invite", help="an invitation (cytellect invite)")
    record.add_argument("--local", action="store_true", help="enter as the owner of an installed Windows edition")
    record.add_argument("--output", type=Path, required=True, help="outside the checkout")
    record.add_argument("--cache", type=Path, required=True, help="where public images are kept, outside the checkout")
    record.add_argument("--sets", help=f"comma-separated: {','.join(RECORDED)} (default: all)")
    record.set_defaults(run=record_command)
    pack = commands.add_parser("pack", help="put a recording into fixtures/public/baseline")
    pack.add_argument("folder", type=Path)
    pack.set_defaults(run=pack_command)
    comparison = commands.add_parser("compare", help="levels A to D")
    comparison.add_argument("baseline", type=Path)
    comparison.add_argument("folder", type=Path)
    comparison.add_argument("--outlines", choices=list(DETECTED), default="exact", help=(
        "exact: the outlines were kept; cpu: the nuclei were detected again; gpu: the nucleoli or cells were"))
    comparison.add_argument("--judge", default="AB", help=(
        "the levels that decide the exit code (default: AB); the others are only reported"))
    comparison.add_argument("--partial", action="store_true", help=(
        "fields of a set were left out on purpose: count them instead of reporting each as a difference"))
    comparison.set_defaults(run=compare_command)
    concluded = commands.add_parser("conclusion", help="level E, from saved CSV files")
    concluded.add_argument("baseline", type=Path)
    concluded.add_argument("name", help="<set>/<comparison>, for example actd/comparison")
    concluded.add_argument("folder", type=Path)
    concluded.set_defaults(run=conclusion_command)
    tables = commands.add_parser("csv", help="two saved CSV files or folders, without printing a value or a name")
    tables.add_argument("first", type=Path)
    tables.add_argument("second", type=Path)
    tables.set_defaults(run=csv_command)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
