"""Twenty experiments as they really occur, and the three yardsticks of the researcher's flow, measured on a running
Cytellect.

    uv run python scripts/flow_yardsticks.py check
    uv run python scripts/flow_yardsticks.py build --cache <outside the checkout> [--id F09 …]
    uv run python scripts/flow_yardsticks.py run --cache <outside the checkout> --invitation <code> [--id F09 …]
    uv run python scripts/flow_yardsticks.py run --cache … --origin https://app.example --session-added
    uv run python scripts/flow_yardsticks.py judge --cache <outside the checkout>
    uv run python scripts/flow_yardsticks.py table <results.json>

`fixtures/public/flow/experiments.json` lists the experiments: the files a researcher would choose, the public image
behind each, and the truth. `run` plays each one in a browser (apps/web/scripts/flow-researcher.mjs) and says whether
the figure was reached, with how many operations, and what was wrong in a figure without a word beside it. `judge` says
it again from the records that `run` has kept. There is one judge, apps/web/scripts/flow-judge.mjs: the researcher asks it
while working, and this program at the end. docs/flow-yardsticks.md holds the rules and the results. Nothing is sent
anywhere but to the Cytellect at `--origin`.
"""
import argparse
import collections
import datetime
import hashlib
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LISTED = ROOT / "fixtures/public/flow/experiments.json"
CATALOG = ROOT / "fixtures/public/variety/catalog.json"
DRIVER = ROOT / "apps/web/scripts"
GRACE = 180  # Seconds the researcher has to end by himself, after the time of an experiment is over.
SCREENS = ("workspace",)  # The screens that can be measured, as flow-researcher.mjs knows them.
UNITS = {"run", "animal", "donor"}  # What one independent n is.
LICENCES = {"CC0", "CC BY 4.0"}
# The measures that need no colour: sizes and numbers of nuclei. Every other one is of a stain.
OF_NUCLEI = {"nuclear_area", "nuclei_count", "nuclei_density"}
NOTICES = {"exposure", "dates", "pixels"}  # What is so without being an error: a line about it is not idle.
SHOWN = {"wanted": "**出た**", "other": "別の図だけ", "images": "画像ごとの図だけ", None: "出ない", "unmeasured": "未測定"}


def load() -> dict:
    return json.loads(LISTED.read_text(encoding="utf-8"))


def parts(file: dict) -> list[dict]:
    """The images of a file: one, or one for every position."""
    return file.get("parts") or [file]


def colours(file: dict) -> list[str]:
    return [file["colour"]] if file.get("colour") else [colour["name"] for colour in file.get("colours", [])]


def fields(experiment: dict) -> dict[str, dict]:
    """The fields of an experiment with their truth: a field may lie in several files, and a file may hold several fields."""
    found: dict[str, dict] = {}
    for file in experiment["files"]:
        for part in parts(file):
            if part.get("field"):
                field = found.setdefault(part["field"], {"places": set(), "colours": set(), "nuclei": []})
                field["places"].add((part.get("group"), part.get("unit")))
                field["colours"] |= set(colours(file))
                field["nuclei"] += [part["nuclei"]] if "nuclei" in part else []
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
        name = experiment["id"]
        paths = [file["path"] for file in experiment["files"]]
        found += [f"{name}: {path} twice" for path, count in collections.Counter(paths).items() if count > 1]
        found += [f"{name}: {path} leaves its folder" for path in paths if path.startswith("/") or ".." in path.split("/")]
        described = all(experiment.get(key) for key in ("short", "line", "names", "images"))
        if not described or not set(experiment["has"]) <= set(listed["shapes"]):
            found.append(f"{name}: not described")
        for file in experiment["files"]:
            if file["as"] not in FORMS or not (len(file["pixels"]) == 16 and int(file["pixels"], 16) >= 0):
                found.append(f"{name}: {file['path']} is not said how to make")
            for part in parts(file):
                placed = [part.get("group") in experiment["groups"], bool(part.get("unit")), bool(part.get("field"))]
                # `beside`: a mask or an overlay is no image of its own.
                if any(placed) if file.get("beside") else not all(placed):
                    found.append(f"{name}: {file['path']} has no group, unit or field, or is said to have one")
                found += [f"{name}: no source {take[0]}" for take in part.get("of", []) if take[0] not in listed["sources"]]
        # Images are told apart by the hash of their file: two that are the same cannot be. A `copy` holds its own name.
        same = collections.Counter(file["pixels"] for file in experiment["files"] if file["as"] != "copy" and not file.get("body"))
        found += [f"{name}: {file['path']} holds what another file holds" for file in experiment["files"] if same[file["pixels"]] > 1]
        found += [f"{name}: {problem}" for problem in truth_problems(experiment)]
    for shape in listed["shapes"]:
        if not any(shape in experiment["has"] for experiment in listed["experiments"]):
            found.append(f"no experiment has the shape {shape}")
    return found


def truth_problems(experiment: dict) -> list[str]:
    """What is wrong with the truth of one experiment: a figure would be judged by it."""
    groups, held, found = experiment["groups"], fields(experiment), []
    if experiment["control"] not in groups or experiment["control"] != groups[0]:
        found.append("the control is not the first group")
    if experiment["unit"] not in UNITS:
        found.append(f"a unit {experiment['unit']}")
    for name, field in held.items():
        if len(field["places"]) > 1:
            found.append(f"{name} is in two groups or units: {sorted(map(str, field['places']))}")
        if len(field["nuclei"]) > 1 or any(not 0 <= low <= high for low, high in field["nuclei"]):
            found.append(f"{name} has the numbers of nuclei {field['nuclei']}")
        if experiment["nuclear"] and experiment["nuclear"] not in field["colours"]:
            found.append(f"{name} has no {experiment['nuclear']}")
    places = {place for field in held.values() for place in field["places"]}
    counted = {group: len({unit for own, unit in places if own == group}) for group in groups}
    if counted != experiment["n"]:
        found.append(f"n is said to be {experiment['n']}, and the files hold {counted}")
    # None: nobody has written whether the runs of two groups belong together.
    if experiment["paired"] is not None and (len({unit for _, unit in places}) < len(places)) != experiment["paired"]:
        found.append("paired")
    stains, want = {colour["name"] for colour in experiment["colours"]}, experiment["want"]
    named = {experiment["nuclear"], want.get("of"), *experiment["saturated"], *itertools.chain(*map(colours, experiment["files"]))} - {None}
    found += [f"no colour {colour}" for colour in sorted(named - stains)]
    if not want.get("of") and want["measure"] not in OF_NUCLEI:
        found.append(f"{want['measure']} of no colour")
    if (want["measure"] == "positive_fraction") != ("limit" in want):
        found.append(f"a limit for {want['measure']}, or none")
    if want.get("of") and {place for field in held.values() if want["of"] in field["colours"] for place in field["places"]} != places:
        found.append(f"a run or animal without {want['of']}")
    if unknown := set(experiment.get("may", [])) - NOTICES:
        found.append(f"no line is ever about {sorted(unknown)}")
    levels = experiment.get("differences")
    if levels and not set(groups) <= {" ".join(one) for one in itertools.product(*levels)}:
        found.append("the differences do not make up the groups")
    if unknown := set(experiment.get("called", {})) - {*groups, *stains, *itertools.chain(*(levels or []))}:
        found.append(f"another name for {sorted(unknown)}, which is none")
    for file in experiment["files"]:
        if experiment.get("units_named") and any((re.findall(r"\w+", part["unit"]) or [""])[-1] not in file["path"] for part in parts(file) if part.get("unit")):
            found.append(f"{file['path']} does not name its run or animal")
        channels = [channel["rgb"] for channel in file.get("how", {}).get("channels", []) if "rgb" in channel]
        # The crops of a picture stand in the order of the colours of the experiment; the picture holds red, green, blue.
        if "colours" in file and channels and colours(file) != [experiment["colours"][at]["name"] for at in sorted(range(len(channels)), key=lambda at: channels[at].index(1))]:
            found.append(f"{file['path']} says its colours in another order than red, green, blue")
        if "samples" in file and channels and file["samples"] != [at for at in range(3) if any(rgb[at] for rgb in channels)]:
            found.append(f"{file['path']} has its stain not in {file['samples']}")
    return found


def node(program: str, *arguments: str) -> list[str]:
    return [shutil.which("node") or sys.exit("node is not installed; see CONTRIBUTING.md"), str(DRIVER / program), *arguments]


def judged(experiments: list[dict], records: dict[str, dict]) -> list[dict]:
    """The records by the three yardsticks, as the one judge says it."""
    asked = [{"experiment": experiment, "record": records[experiment["id"]]} for experiment in experiments if experiment["id"] in records]
    answer = subprocess.run(node("flow-judge.mjs"), input=json.dumps(asked).encode(), capture_output=True)
    if answer.returncode:
        raise SystemExit(f"The judge failed: {answer.stderr.decode(errors='replace')}")
    return json.loads(answer.stdout)


def table(results: dict, listed: dict) -> str:
    """The results as they stand in the document."""
    lines = ["| 番号 | 実験 | 測りたいものの図 | 操作 | 知らせずに出た誤り | 止まった所 |", "|---|---|---|---|---|---|"]
    short, found = {experiment["id"]: experiment["short"] for experiment in listed["experiments"]}, results["experiments"]
    for result in found:
        wrong, says, refused = "。".join(result["silent_errors"].values()), result.get("says") or "", result.get("refused") or ""
        end = "。".join(text for text in (says, refused and refused not in says and f"登録できなかった：{refused}") if text)
        cells = [result["id"], short[result["id"]], SHOWN[result["figure"]], result["operations"], wrong or "—", end or "—"]
        lines.append(f"| {' | '.join(str(cell) for cell in cells)} |")
    done = sorted(result["operations"] for result in found if result["figure"] == "wanted")
    unmeasured, unknown = sum(result["figure"] == "unmeasured" for result in found), sum(len(result.get("unknown_lines", [])) for result in found)
    lines += ["", f"図が出た実験：{len(found)} 通りのうち {len(done)} 通り。"
              f"操作の数：{'、'.join(str(count) for count in done) or '—'}。"
              f"知らせずに出た誤り：{sum(len(result['silent_errors']) for result in found)}。"
              f"誤りがないのに出た行：{sum(len(result['idle_notices']) for result in found)}。"
              f"書くはずなのに、ない行：{sum(len(result['lacking_notices']) for result in found)}。"
              + (f"道具が知らない行：{unknown}。" if unknown else "")
              + (f"未測定の実験：{unmeasured}。" if unmeasured else "")]
    return "\n".join(lines)


def outside(path: Path) -> Path:
    path = path.expanduser().resolve()
    if path == ROOT or ROOT in path.parents:
        raise SystemExit("The cache must be outside the checkout: no image is kept in the repository")
    return path


def version() -> str:
    """The commit of this checkout, and, where files are edited, which edits: two states are never counted as one. The product
    says no commit of its own, so it has to be started from this very checkout."""
    def git(*arguments: str) -> bytes:
        return subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, check=True).stdout

    head, edited = git("rev-parse", "HEAD").decode().strip(), git("diff", "HEAD", "--binary")
    for name in sorted(filter(None, git("ls-files", "--others", "--exclude-standard", "-z").split(b"\0"))):
        edited += name + hashlib.sha256((ROOT / name.decode()).read_bytes()).digest()
    return f"{head}+{hashlib.sha256(edited).hexdigest()[:8]}" if edited else head


def play(listed: dict, experiment: dict, args: argparse.Namespace, cache: Path, session=None, account: str | None = None) -> dict:
    """Builds the files, lets the researcher work in the browser, and takes the files away again."""
    from flow_files import build

    name, records = experiment["id"], cache / "records" / args.view
    folder, task_file, written = cache / "now" / name, records / "task.json", records / f"{name}.json"
    records.mkdir(parents=True, exist_ok=True)
    for old in (written, *records.glob(f"{name}-*.png")):
        old.unlink(missing_ok=True)
    shutil.rmtree(folder, ignore_errors=True)
    root = folder / experiment["folder"] if experiment.get("folder") else folder
    try:
        made = build(listed, experiment, root, cache)
        files = [{**{key: value for key, value in file.items() if key not in ("of", "how", "as", "pixels")}, "at": path.as_posix(),
                  "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "values": values}
                 for file, (path, values) in zip(experiment["files"], made, strict=True)]
        alone = collections.Counter(file["sha256"] for file in files if not file.get("body"))
        if twice := [file["path"] for file in files if alone[file["sha256"]] > 1]:
            raise SystemExit(f"{name}: files with the same bytes cannot be told apart: {twice}")
        task = {"origin": args.origin.rstrip("/"), "invitation": args.invitation, "state": (cache / "session.json").as_posix(),
                "view": args.view, "folder": root.as_posix() if experiment.get("folder") else None, "keep": args.keep,
                "minutes": args.minutes, "account": account, "picture": (records / name).as_posix(),
                "experiment": {**{key: value for key, value in experiment.items() if key != "forms"}, "files": files}}
        task_file.write_text(json.dumps(task, ensure_ascii=False), encoding="utf-8")
        # The researcher ends by himself when the time is over. He is ended only when that fails, too.
        environment = {**os.environ, **(session.environment() if session else {})}
        with subprocess.Popen(node("flow-researcher.mjs", str(task_file), str(written)), env=environment) as researcher:
            for wait, end in ((args.minutes * 60 + GRACE, researcher.terminate), (30, researcher.kill)):
                try:
                    researcher.wait(wait)
                    break
                except subprocess.TimeoutExpired:
                    end()
        # Every event is on the disk as soon as it happened: what was seen before an end like this one is not lost.
        record = json.loads(written.read_text(encoding="utf-8")) if written.is_file() else {"id": name, "events": [], "broken": "記録がない", "seconds": 0}
        record.update(measured=datetime.date.today().isoformat(), version=args.version)
        written.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        return record
    finally:
        task_file.unlink(missing_ok=True)  # It holds the invitation.
        if not args.keep:
            shutil.rmtree(folder, ignore_errors=True)


def results(listed: dict, cache: Path, view: str, only: str | None = None) -> dict:
    """What the records of one state of the product say, judged anew: of `only`, or of the newest record."""
    found = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted((cache / "records" / view).glob("F*.json"), key=lambda path: path.stat().st_mtime)}
    if not found:
        raise SystemExit(f"No records of {view} in {cache}")
    if older := [name for name, record in found.items() if "version" not in record or "measured" not in record]:
        raise SystemExit(f"Records of a version of the tool that did not say which product it measured: {'、'.join(sorted(older))}")
    state = only or list(found.values())[-1]["version"]
    if others := [name for name, record in found.items() if record["version"] != state]:
        print(f"Measured on another state, and left out: {'、'.join(sorted(others))}", file=sys.stderr)
    same = {name: record for name, record in found.items() if record["version"] == state}
    said = {"measured": max(record["measured"] for record in same.values()), "version": state, "view": view, "experiments": judged(listed["experiments"], same)}
    (cache / f"results-{view}.json").write_text(json.dumps(said, ensure_ascii=False, indent=1), encoding="utf-8")
    return said


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    for name in ("build", "run", "judge"):
        command = commands.add_parser(name)
        command.add_argument("--cache", type=Path, required=True)
        if name != "judge":
            command.add_argument("--id", action="append", default=[])
        if name != "build":
            command.add_argument("--view", choices=SCREENS, default="workspace", help="which screen is measured")
        if name == "run":
            command.add_argument("--origin", default="http://localhost:3000")
            command.add_argument("--invitation", default="", help="the code `dev.py serve` prints; needed once")
            command.add_argument("--session-added", action="store_true", help="the test environment, as the check person alone: the proxy of the development environment adds its session to every request for the host of --origin (docs/varied-images.md)")
            command.add_argument("--session-file", type=Path, help="the stack of this computer (scripts/cloud_stack.py --session-file): the file with the session of its made-up person; or the variable CYTELLECT_WEB_SESSION holds it")
            command.add_argument("--minutes", type=float, default=15, help="the longest one experiment may take; after that the product has failed")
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
    cache = outside(args.cache)
    if args.command == "judge":
        print(table(results(listed, cache, args.view), listed))
        return 0
    if unknown := set(args.id) - {experiment["id"] for experiment in listed["experiments"]}:
        raise SystemExit(f"No such experiment: {sorted(unknown)}")
    chosen = [experiment for experiment in listed["experiments"] if not args.id or experiment["id"] in args.id]
    if args.command == "build":
        from flow_files import build

        for experiment in chosen:
            made = build(listed, experiment, cache / "built" / experiment["id"] / experiment.get("folder", ""), cache)
            print(experiment["id"], len(made), "files", f"{sum(path.stat().st_size for path, _ in made) / 1e6:.0f} MB", flush=True)
        return 0
    # What takes a session with it needs the environment of the product, and nothing else here does.
    session, local = None, urllib.parse.urlsplit(args.origin).hostname in ("localhost", "127.0.0.1")
    if not local and not args.session_added:  # The proxy of the environment would add the session all the same, and nobody would have asked whose it is.
        raise SystemExit("Without --session-added the tool goes to a Cytellect of this computer alone. The test environment is entered with --session-added, as the check person")
    if args.session_added or args.session_file or "CYTELLECT_WEB_SESSION" in os.environ:
        import web_access

        session = web_access.given(args.origin, args.session_file, args.session_added)
    args.version, service = version(), None
    if session:  # It asks as the tool does, and first of all who it is there: some services refuse a program that says no more than its language.
        service = web_access.web_api(session)

        def now() -> str | None:
            """The version of the service; None while it does not answer."""
            try:
                return service.version()
            except web_access.Away:
                return None

        says = args.version = now()
        if says is None:
            raise SystemExit("The service does not answer")
        if not web_access.known(says):  # Nobody can tell which state that is: its records are not put together with those of another run.
            args.version = f"{says} ({datetime.datetime.now().isoformat(timespec='seconds')})"
    else:
        try:  # A local address is never asked through a proxy.
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(args.origin, timeout=60).close()
        except OSError as error:
            raise SystemExit(f"No Cytellect answers at the address of --origin ({type(error).__name__}); start one first, see CONTRIBUTING.md") from None

    def changed() -> str | None:
        """Why nothing more may be asked of the service, or None."""
        try:
            return "The session is that of somebody else now. Nothing more is sent" if service is not None and service.who() != service.account else None
        except web_access.Away as problem:
            return f"Stopped: {problem}"

    for experiment in chosen:
        if why := changed():
            raise SystemExit(why)
        record = play(listed, experiment, args, cache, session, service and service.account)
        if service is not None and (then := now()) != says:
            (cache / "records" / args.view / f"{experiment['id']}.json").unlink(missing_ok=True)
            raise SystemExit(f"The service {'does not answer' if then is None else 'has another version now'}: {experiment['id']} is not recorded. Run it again")
        if why := changed():
            (cache / "records" / args.view / f"{experiment['id']}.json").unlink(missing_ok=True)
            raise SystemExit(f"{why}. {experiment['id']} is not recorded")
        print(json.dumps(judged([experiment], {experiment["id"]: record})[0], ensure_ascii=False), flush=True)
    print(table(results(listed, cache, args.view, args.version), listed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
