"""Twenty experiments as they really occur, and the three yardsticks of the researcher's flow, measured on a running
Cytellect.

    uv run python scripts/flow_yardsticks.py check
    uv run python scripts/flow_yardsticks.py build --cache <outside the checkout> [--id F09 …]
    uv run python scripts/flow_yardsticks.py run --cache <outside the checkout> --invitation <code> [--id F09 …]
    uv run python scripts/flow_yardsticks.py table <results.json>

`fixtures/public/flow/experiments.json` lists the experiments: the files a researcher would choose, the public image
behind each, and the truth. `run` plays each one in a browser (apps/web/scripts/flow-researcher.mjs) and says whether
the figure was reached, with how many operations, and what was wrong in a figure without a word beside it.
docs/flow-yardsticks.md holds the rules and the results. Nothing is sent anywhere but to the Cytellect at `--origin`.
"""
import argparse
import collections
import datetime
import hashlib
import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LISTED = ROOT / "fixtures/public/flow/experiments.json"
CATALOG = ROOT / "fixtures/public/variety/catalog.json"
# One choice of files, press, selection, typed field or drag is one operation.
OPERATIONS = {"choose", "press", "select", "type", "drag"}
MEASURES = {"nuclear_area", "nuclear_mean", "nuclei_count", "nuclei_density", "positive_fraction", "spots_per_nucleus",
            "nucleus_cytoplasm_ratio", "stained_area_fraction", "tissue_mean", "cell_density", "fibre_area",
            "fused_nuclei_fraction"}
UNITS = {"run": "実験回", "animal": "個体", "donor": "人"}  # What one independent n is.
LICENCES = {"CC0", "CC BY 4.0"}
# What a line beside the figure speaks of, and the error it would tell of.
TOLD = {"groups": "groups", "n": "n", "pairs": "pairs", "exported": "colour", "nuclear": "nuclear", "count": "count",
        "missing": "missing"}
SHOWN = {"wanted": "**出た**", "other": "別の図だけ", "images": "画像ごとの図だけ", None: "出ない", "unmeasured": "測れていない"}


def load() -> dict:
    return json.loads(LISTED.read_text(encoding="utf-8"))


def fields(experiment: dict) -> dict[str, dict]:
    """The fields of an experiment with their truth; a file with several positions holds several fields."""
    found: dict[str, dict] = {}
    for file in experiment["files"]:
        for part in file.get("parts") or [file]:
            if part.get("field"):
                field = found.setdefault(part["field"], {"group": part.get("group"), "unit": part.get("unit"), "nuclei": None})
                field["nuclei"] = part.get("nuclei") or field["nuclei"]  # Said once, beside the nuclear colour.
    return found


def problems(listed: dict, catalog: dict | None = None) -> list[str]:
    """What is wrong with the list: names used twice, a truth that is not complete, an image nobody registered."""
    from flow_files import FORMS

    found, known = [], {image["id"] for image in (catalog or {"images": []})["images"]}
    for name, study in listed["studies"].items():
        if not all(study.get(key) for key in ("title", "page", "licence", "citation", "shows")):
            found.append(f"{name}: incomplete study")
        if study.get("licence") not in LICENCES:
            found.append(f"{name}: licence {study.get('licence')}")
    for name, source in listed["sources"].items():
        if source["study"] not in listed["studies"] and source["study"] not in known:
            found.append(f"{name}: an image of no registered study")
        if not source["url"].startswith("https://"):
            found.append(f"{name}: {source['url']}")
    for ident, count in collections.Counter(item["id"] for item in listed["experiments"]).items():
        if count > 1:
            found.append(f"{ident}: listed {count} times")
    for experiment in listed["experiments"]:
        name, groups, held = experiment["id"], experiment["groups"], fields(experiment)
        paths = [file["path"] for file in experiment["files"]]
        found += [f"{name}: {path} twice" for path, count in collections.Counter(paths).items() if count > 1]
        found += [f"{name}: {path} leaves its folder" for path in paths if path.startswith("/") or ".." in path.split("/")]
        if experiment["control"] not in groups or experiment["control"] != groups[0]:
            found.append(f"{name}: the control is not the first group")
        if experiment["unit"] not in UNITS or experiment["want"]["measure"] not in MEASURES:
            found.append(f"{name}: unit or measure")
        counted = {group: len({field["unit"] for field in held.values() if field["group"] == group}) for group in groups}
        if counted != experiment["n"]:
            found.append(f"{name}: n is said to be {experiment['n']}, and the files hold {counted}")
        shared = {unit for field in held.values() for unit in [field["unit"]]
                  if len({other["group"] for other in held.values() if other["unit"] == unit}) > 1}
        if bool(shared) != experiment["paired"]:
            found.append(f"{name}: paired")
        colours = {colour["name"] for colour in experiment["colours"]}
        for wanted in (experiment["nuclear"], experiment["want"].get("of")):
            if wanted and wanted not in colours:
                found.append(f"{name}: no colour {wanted}")
        described = all(experiment.get(key) for key in ("short", "line", "names", "images"))
        if not described or not set(experiment["has"]) <= set(listed["shapes"]):
            found.append(f"{name}: not described")
        for file in experiment["files"]:
            if file["as"] not in FORMS or not (len(file["pixels"]) == 16 and int(file["pixels"], 16) >= 0):
                found.append(f"{name}: {file['path']} is not said how to make")
            if file.get("colour") not in (None, *colours):
                found.append(f"{name}: {file['path']} has the colour {file.get('colour')}")
            for part in file.get("parts") or [file]:
                placed = [part.get("group") in groups, bool(part.get("unit")), bool(part.get("field"))]
                # `beside`: a mask or an overlay is no image of its own.
                if any(placed) if file.get("beside") else not all(placed):
                    found.append(f"{name}: {file['path']} has no group, unit or field, or is said to have one")
                found += [f"{name}: no source {take[0]}" for take in part.get("of", []) if take[0] not in listed["sources"]]
    for shape in listed["shapes"]:
        if not any(shape in experiment["has"] for experiment in listed["experiments"]):
            found.append(f"no experiment has the shape {shape}")
    return found


def operations(events: list[dict]) -> int:
    """How many operations the researcher made. Looking, scrolling and waiting are none."""
    made = [event["op"] for event in events if "op" in event]
    if unknown := set(made) - OPERATIONS:
        raise ValueError(f"not an operation: {sorted(unknown)}")
    return len(made)


def mistakes(experiment: dict, shown: dict) -> dict[str, str]:
    """What the figure says that is not so: its groups, its n, the colour it names, the nuclei it counts.

    A figure is judged for what it claims. One that shows every image by itself claims no groups. One that names a colour
    rightly is not wrong because the researcher wants another colour: that is a choice still to be made, not an error."""
    figure, found, truth = shown["figure"], {}, fields(experiment)
    holds = {field["id"]: field["holds"] for field in shown["fields"] if field["id"] in figure["fields"]}
    # Every field of the experiment in the figure: its true group and unit, and where the figure puts it.
    placed = {(truth[name]["group"], truth[name]["unit"], unit["group"], unit["unit"])
              for unit in figure["units"] for field in unit["fields"] for name in holds.get(field, [])}
    groups, units = {(true, put) for true, _, put, _ in placed}, {((a, b), (c, d)) for a, b, c, d in placed}
    if not one_to_one(groups):
        found["groups"] = "群が違う：" + told_apart(str(len({put for _, put in groups})), str(len({true for true, _ in groups})), "{} 群")
    elif not one_to_one(units):
        true, put = (numbers([group for group, _ in {pair[side] for pair in units}]) for side in (0, 1))
        found["n"] = "n が違う：" + told_apart(put, true, "{}")
    pairs: dict[str, set[str]] = collections.defaultdict(set)  # What it compares as one run or animal in several groups.
    for unit in figure["units"]:
        if unit.get("paired"):
            pairs[unit["unit"]] |= {truth[name]["unit"] for field in unit["fields"] for name in holds.get(field, [])}
    if "groups" not in found and "n" not in found and any(len(units) > 1 for units in pairs.values()):
        found["pairs"] = f"別の{UNITS[experiment['unit']]}を、対にした"
    for name, wrong in (("nuclear", named(experiment, shown, figure["nuclear"], experiment["nuclear"])),
                        ("colour", named(experiment, shown, figure["colour"]) if figure["colour"] else None)):
        if wrong:
            found[name] = wrong
    absent = set(truth) - {name for names in holds.values() for name in names}
    if absent:
        found["missing"] = f"{len(truth)} 視野のうち {len(absent)} 視野が、図にない"
    counted = {field: truth[names[0]]["nuclei"] for field, names in holds.items() if len(names) == 1 and truth[names[0]]["nuclei"]}
    wrong_count = [field for field, (low, high) in counted.items() if not low <= figure["nuclei"].get(field, 0) <= high]
    if wrong_count:
        found["count"] = f"核の数が違う（確かめた {len(counted)} 視野のうち {len(wrong_count)}）"
    return found


def told_apart(shown: str, true: str, what: str) -> str:
    return f"{what.format(shown)}（正しくは {what.format(true)}）" if shown != true else f"{what.format(shown)}、分け方が違う"


def one_to_one(pairs: set) -> bool:
    return len({first for first, _ in pairs}) == len({second for _, second in pairs}) == len(pairs)


def numbers(groups: list[str]) -> str:
    """How many units the groups have: 「3」, or 「2・3」 when they differ. A group is named once for each of its units."""
    return "・".join(str(count) for count in sorted(set(collections.Counter(groups).values())))


def named(experiment: dict, shown: dict, channel: str | None, must: str | None = None) -> str | None:
    """What is wrong with the colour the figure measures: a mixture of several, another one than its name says, or, for
    the nuclei (`must`), not the nuclear stain."""
    files = {file["path"]: file for file in experiment["files"]}
    for field in shown["fields"]:
        position = next((index for index, colour in enumerate(field["colours"]) if colour["id"] == channel), None)
        if position is None or field["id"] not in shown["figure"]["fields"]:
            continue
        colour = field["colours"][position]
        file = files.get(colour.get("path") or "") or {}
        inside = file.get("colours") or []
        if field["mixed"] and len(inside) > 1:
            return f"{len(inside)} 色が混ざった{'画像で、核を探した' if must else '明るさを測った'}"
        place = [other for other in field["colours"] if other.get("path") == colour.get("path")].index(colour)
        true = file.get("colour") or (inside[place]["name"] if place < len(inside) else None)
        if not true:
            continue
        if must and true != must:
            return f"{true} の色で、核を探した（正しくは {must}）"
        called = next((item["name"] for item in inside if item["label"].lower() == colour["label"].lower()), None)
        if called and called != true:
            return f"{called} と書いて、{true} を測った"
    return None


def judged(experiment: dict, record: dict) -> dict:
    """One experiment by the three yardsticks: the figure, the operations, and the errors nobody tells of."""
    events = record["events"]
    shown = [index for index, event in enumerate(events) if "figure" in event]
    grouped = [index for index in shown if events[index]["figure"]["units"]]
    refused = "、".join(event["says"] for event in events if "refused" in event) or None
    silent: dict[str, str] = {}
    idle: set[str] = set()
    for index in shown:
        wrong, lines = mistakes(experiment, events[index]), events[index]["figure"]["beside"]
        told = {TOLD.get(line["about"]) for line in lines} | ({"missing"} if refused else set())
        silent.update({kind: text for kind, text in wrong.items() if kind not in told})
        idle |= {line["text"] for line in lines if line["about"] != "other"
                 and line["about"] not in experiment.get("notices", []) and TOLD.get(line["about"]) not in wrong}
    figure = "wanted" if record.get("reached") == "wanted" else "other" if grouped else "images" if shown else None
    end = {} if figure == "wanted" else {"stopped": record.get("stopped"), "says": record.get("says")}
    if "broken" in record:  # The researcher's part failed, not the product: nothing is measured.
        figure, end = "unmeasured", {"says": record["broken"]}
    return {"id": experiment["id"], "figure": figure, "operations": operations(events),
            "first_figure": operations(events[:grouped[0]]) if grouped else None,
            "groups_read": next((event["read"] for event in events if "read" in event), None),
            "silent_errors": silent, "idle_notices": sorted(idle), **end, "refused": refused, "seconds": record["seconds"]}


def table(results: dict, listed: dict) -> str:
    """The results as they stand in the document."""
    lines = ["| 番号 | 実験 | 測りたいものの図 | 操作 | 知らせずに出た誤り | 止まった所 |", "|---|---|---|---|---|---|"]
    short, found = {experiment["id"]: experiment["short"] for experiment in listed["experiments"]}, results["experiments"]
    for result in found:
        wrong = "。".join(result["silent_errors"].values()) or "—"
        cells = [result["id"], short[result["id"]], SHOWN[result["figure"]], result["operations"], wrong, result.get("says", "—")]
        lines.append(f"| {' | '.join(str(cell) for cell in cells)} |")
    done = sorted(result["operations"] for result in found if result["figure"] == "wanted")
    unmeasured = sum(result["figure"] == "unmeasured" for result in found)
    lines += ["", f"図が出た実験：{len(found)} 通りのうち {len(done)} 通り。"
              f"操作の数：{'、'.join(str(count) for count in done) or '—'}。"
              f"知らせずに出た誤り：{sum(len(result['silent_errors']) for result in found)}。"
              f"誤りがないのに出た行：{sum(len(result['idle_notices']) for result in found)}。"
              + (f"測れていない実験：{unmeasured}。" if unmeasured else "")]
    return "\n".join(lines)


def outside(path: Path) -> Path:
    path = path.expanduser().resolve()
    if path == ROOT or ROOT in path.parents:
        raise SystemExit("The cache must be outside the checkout: no image is kept in the repository")
    return path


def play(listed: dict, experiment: dict, args: argparse.Namespace, cache: Path) -> dict:
    """Builds the files, lets the researcher work in the browser, and takes the files away again."""
    from flow_files import build

    folder, records = cache / "now" / experiment["id"], cache / "records"
    records.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(folder, ignore_errors=True)
    root = folder / experiment["folder"] if experiment.get("folder") else folder
    try:
        made = build(listed, experiment, root, cache)
        told = ("path", "group", "unit", "field", "colour", "colours", "beside", "parts")
        files = [{**{key: file[key] for key in told if key in file}, "at": str(path),
                  "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                 for file, path in zip(experiment["files"], made, strict=True)]
        task = {"origin": args.origin.rstrip("/"), "invitation": args.invitation, "state": str(cache / "session.json"),
                "files": files, "folder": str(root) if experiment.get("folder") else None, "keep": args.keep,
                "picture": str(records / experiment["id"]),
                "experiment": {key: experiment.get(key) for key in ("id", "groups", "nuclear", "want")}}
        (records / "task.json").write_text(json.dumps(task, ensure_ascii=False), encoding="utf-8")
        written = records / f"{experiment['id']}.json"
        written.unlink(missing_ok=True)
        node = shutil.which("node") or sys.exit("node is not installed; see CONTRIBUTING.md")
        subprocess.run([node, str(ROOT / "apps/web/scripts/flow-researcher.mjs"), str(records / "task.json"), str(written)],
                       timeout=args.minutes * 60, check=True)
        return json.loads(written.read_text(encoding="utf-8"))
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as error:
        return {"events": [], "broken": f"{type(error).__name__} ({args.minutes:g} min)", "seconds": 0}
    finally:
        (records / "task.json").unlink(missing_ok=True)  # It holds the invitation.
        if not args.keep:
            shutil.rmtree(folder, ignore_errors=True)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    for name in ("build", "run"):
        command = commands.add_parser(name)
        command.add_argument("--cache", type=Path, required=True)
        command.add_argument("--id", action="append", default=[])
        if name == "run":
            command.add_argument("--origin", default="http://localhost:3000")
            command.add_argument("--invitation", default="", help="the code `dev.py serve` prints; needed once")
            command.add_argument("--minutes", type=float, default=15, help="the longest one experiment may take")
            command.add_argument("--keep", action="store_true", help="leave the built files in the cache and the workspaces in the product")
    commands.add_parser("table").add_argument("results", type=Path)
    args = parser.parse_args(arguments)
    listed = load()
    if args.command == "check":
        found = problems(listed, json.loads(CATALOG.read_text(encoding="utf-8")))
        print("\n".join(found) or f"{len(listed['experiments'])} experiments")
        return bool(found)
    if args.command == "table":
        print(table(json.loads(args.results.read_text(encoding="utf-8")), listed))
        return 0
    if unknown := set(args.id) - {experiment["id"] for experiment in listed["experiments"]}:
        raise SystemExit(f"No such experiment: {sorted(unknown)}")
    cache = outside(args.cache)
    chosen = [experiment for experiment in listed["experiments"] if not args.id or experiment["id"] in args.id]
    if args.command == "build":
        from flow_files import build

        for experiment in chosen:
            made = build(listed, experiment, cache / "built" / experiment["id"] / experiment.get("folder", ""), cache)
            print(experiment["id"], len(made), "files", f"{sum(path.stat().st_size for path in made) / 1e6:.0f} MB", flush=True)
        return 0
    try:  # A local address is never asked through a proxy.
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(args.origin, timeout=60).close()
    except OSError as error:
        raise SystemExit(f"No Cytellect answers at {args.origin} ({error}); start one first, see CONTRIBUTING.md") from None
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    results, before = cache / "results.json", {}
    if results.is_file():  # A measurement of the same commit goes on: one experiment can be measured at a time.
        before = json.loads(results.read_text(encoding="utf-8"))
    done = {result["id"]: result for result in before.get("experiments", [])} if before.get("commit") == head else {}
    for experiment in chosen:
        done[experiment["id"]] = judged(experiment, play(listed, experiment, args, cache))
        print(json.dumps(done[experiment["id"]], ensure_ascii=False), flush=True)
        measured = {"measured": datetime.date.today().isoformat(), "commit": head,
                    "experiments": [done[item["id"]] for item in listed["experiments"] if item["id"] in done]}
        results.write_text(json.dumps(measured, ensure_ascii=False, indent=1), encoding="utf-8")
    print(table(measured, listed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
