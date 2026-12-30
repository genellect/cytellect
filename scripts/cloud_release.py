#!/usr/bin/env python3
"""The settings of an environment of the Web service: the files of this repository with the values of that environment
(docs/drafts/cloud-migration/units-operations.md, W20-1). The files are public, so a value that is not stands in them as
${NAME} and comes from the environment variable CLOUD_NAME. An error names the value and does not show it.

    python3 scripts/cloud_release.py render infra/cloud/run/api.json > api.json
    python3 scripts/cloud_release.py front --environment staging

`render` fills in a file. `front` writes services/app-worker/wrangler.toml, the settings of the entry.

The others answer the questions of a release (W20-2; .github/workflows/cloud-staging.yml and scripts/cloud_place.sh ask them).
`decide` says whether a commit is to be placed, `fetched` whether the files of a version are whole. READERS take what a maker's
tool says on the standard input, which can hold names and addresses of people, and print the one value that is needed of it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import cloud_check
from ci_changes import areas_for

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "services/app-worker"

# What the environment decides (contracts.md §1.1). A setting without a value is left out of the list of settings.
ENVIRONMENTS = {
    "staging": {"RETENTION_MODE": "ttl", "RETENTION_SECONDS": "2592000"},
    "production": {"RETENTION_MODE": "manual", "RETENTION_SECONDS": ""},
}
# What stands in no file and is not passed here either: the containers get it from Secret Manager, as one JSON object each of
# names and values. The jobs get both. runbooks.md §4 says how each value is made and changed.
SECRETS = {
    "cytellect-api": ("CYTELLECT_DATABASE_URL", "CYTELLECT_IDENTITY_KEYS", "CYTELLECT_OBJECT_ENDPOINT", "CYTELLECT_OBJECT_BUCKET",
                      "CYTELLECT_OBJECT_ACCESS_KEY_ID", "CYTELLECT_OBJECT_SECRET_ACCESS_KEY", "CYTELLECT_TICKET_KEY", "CYTELLECT_BUDGET_USD",
                      "CYTELLECT_MAINTENANCE_CALLERS"),
    "cytellect-jobs": ("CYTELLECT_DATABASE_DIRECT_URL",),
}
# The names of staging in the example of the entry's settings: the Worker's, and that of the relay it is bound to.
ENTRY_NAMES = ('name = "cytellect-app-staging"', 'service = "cytellect-proposal-staging"')
COMMIT = re.compile(r"[0-9a-f]{40}")
STAGING = ".github/workflows/cloud-staging.yml"  # the only workflow whose artifacts are placed
STARTED_BY = ("workflow_run", "workflow_dispatch")  # and never by a pull request, whose branch and commit can be those of main
# The number that Cloudflare gives a version of a Worker.
WORKER_VERSION = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# Of `Verify`, what has to have passed on a commit. A failure on Windows alone does not hold the Web service back.
CHECKS = ("python", "web", "fiji-browser", "browser-e2e")


class ReleaseError(Exception):
    """The text is what the command shows: a code, and the name of a value."""


def value(name: str, given: Mapping[str, str]) -> str:
    if name in ENVIRONMENTS["staging"]:
        return ENVIRONMENTS[environment(given)][name]
    found = given.get(f"CLOUD_{name}", "")
    if not found:
        raise ReleaseError(f"cloud_release_value_missing: {name}")
    return found


def environment(given: Mapping[str, str]) -> str:
    name = value("ENVIRONMENT", given)
    if name not in ENVIRONMENTS:
        raise ReleaseError("cloud_release_value_invalid: ENVIRONMENT")
    return name


def filled(part: Any, given: Mapping[str, str]) -> Any:
    """The names are replaced in the texts of the file once it is read, so a value stays one text whatever it holds."""
    if isinstance(part, dict):
        return {key: filled(item, given) for key, item in part.items()}
    if isinstance(part, list):
        return [item for item in (filled(item, given) for item in part)
                if not (isinstance(item, dict) and item.get("name") and item.get("value") == "")]
    if isinstance(part, str):
        return re.sub(r"\$\{([A-Z_]+)\}", lambda name: value(name[1], given), part)
    return part


def render(document: Any, given: Mapping[str, str]) -> Any:
    document = filled(document, given)
    if document.get("kind") == "Service":
        # The version that people use now keeps them until the new one has been tried. For the first version there is none.
        serving = value("SERVING", given)
        document["spec"]["traffic"] = [{"latestRevision": True, "percent": 100} if serving == "none"
                                       else {"revisionName": serving, "percent": 100}]
    return document


def front(name: str, example: str) -> str:
    """The settings of the entry in an environment. A name that is not where it was, or one of staging that is new, would send
    the people of production to staging."""
    for line in ENTRY_NAMES:
        if example.splitlines().count(line) != 1:
            raise ReleaseError("cloud_release_front_example_changed")
        if name == "production":
            example = example.replace(line, line.replace("-staging", ""))
    settings = [line for line in example.splitlines() if not line.startswith("#")]
    if name == "production" and any("staging" in line for line in settings):
        raise ReleaseError("cloud_release_front_example_changed")
    return example


# Whether a commit is placed


def git(*arguments: str, root: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *arguments], capture_output=True, text=True, encoding="utf-8", check=False)


def main_history(root: Path = ROOT) -> set[str]:
    """The commits that main itself had. Whoever may push can give a tag the name main, but cannot put a commit in here."""
    listed = git("rev-list", "--first-parent", "refs/remotes/origin/main", root=root)
    if listed.returncode:
        raise ReleaseError("cloud_release_history_unreadable")
    return set(listed.stdout.split())


def screens_version(origin: str) -> str | None:
    """The commit of the screens that people get now. After a release that was cancelled it is not that of the API."""
    answer = cloud_check.ask(origin, "/version.json")
    commit = answer.field("commit") if answer and answer.status == 200 else ""
    return commit if COMMIT.fullmatch(commit) else None


def live_version(origin: str) -> str | None:
    """The commit of the API that people use now, or None where it does not say so: it was never placed, or is broken."""
    if not cloud_check.ADDRESS.fullmatch(origin):
        raise ReleaseError("cloud_release_value_invalid: APP_ORIGIN")
    for wait in (cloud_check.PAUSE_SECONDS, cloud_check.PAUSE_SECONDS, None):
        answer = cloud_check.ask(origin, "/v1/ready")
        if answer and answer.version and COMMIT.fullmatch(answer.version):
            return answer.version
        if wait is not None:
            time.sleep(wait)
    return None


def decide(commit: str, live: str | None, asked: bool, root: Path = ROOT, screens: str | None = None) -> dict[str, str]:
    """What to do with a commit of main, the version that is live (`found`), and the one to put back when it fails (`before`): `release`; `same`, which is placed again, for
    instance after a key was changed; `nothing`, only documents differ; `older`, the version that is live came later. A commit that
    a person asked for by its number is placed in each case."""
    def contains(later: str, earlier: str) -> bool:
        return git("merge-base", "--is-ancestor", earlier, later, root=root).returncode == 0

    def known(version: str | None) -> bool:
        return version is not None and git("cat-file", "-e", f"{version}^{{commit}}", root=root).returncode == 0

    if commit not in main_history(root):
        raise ReleaseError("cloud_release_commit_not_on_main")
    if live is None or not known(live):
        return {"answer": "release", "commit": commit, "before": "", "found": live or ""}
    if live == commit:  # There is no other version to go back to.
        return {"answer": "same", "commit": commit, "before": "", "found": live}
    answer = "release"
    if not asked and contains(live, commit):
        answer = "older"
    elif not asked:
        paths: list[str] = []
        for version in {live, screens} if known(screens) else {live}:
            changed = git("diff", "--name-only", "--no-renames", "-z", version, commit, root=root)
            if changed.returncode:
                raise ReleaseError("cloud_release_changes_unreadable")
            paths += [path for path in changed.stdout.split("\0") if path]
        # Screens that do not say which version they are can be old ones.
        answer = "release" if any(map(areas_for, paths)) or not known(screens) else "nothing"
    return {"answer": answer, "commit": commit, "before": live, "found": live}


# What the tools of the makers and GitHub say


def checks(jobs: str, _: str) -> str:
    """Of the jobs of all attempts of `Verify` on the commit, a line of JSON each: whether the last of each one needed passed."""
    last: dict[str, dict[str, Any]] = {}
    for job in map(json.loads, jobs.splitlines()):
        if job["name"] not in last or job["run_attempt"] >= last[job["name"]]["run_attempt"]:
            last[job["name"]] = job
    if missing := [name for name in CHECKS if last.get(name, {}).get("conclusion") != "success"]:
        raise ReleaseError(f"cloud_release_checks_not_passed: {', '.join(missing)}")
    return "passed"


def github(path: str, fields: str) -> list[Any]:
    """What GitHub answers, by `gh`: the `fields`, a line of JSON for each."""
    asked = subprocess.run(["gh", "api", "--paginate", f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/{path}", "--jq", fields],
                           capture_output=True, text=True, encoding="utf-8", check=False)
    if asked.returncode:
        raise ReleaseError("cloud_release_github_unreachable")
    return [json.loads(line) for line in asked.stdout.splitlines()]


def artifact(name: str, history: set[str]) -> str:
    """The number of the newest artifact of this name that cloud-staging.yml left when it ran on main. A pull request can leave one
    of the same name, also from a fork whose branch is called main: its run has the number of another repository. A run that somebody
    starts from a tag called main names the same branch, but does what the commit of the tag says: it has to be one of main's."""
    def on_main(one: dict[str, Any]) -> bool:
        run = one.get("workflow_run") or {}
        return (one["name"] == name and one["expired"] is False and run.get("head_branch") == "main" and run.get("head_sha") in history
                and isinstance(run.get("repository_id"), int) and run.get("head_repository_id") == run["repository_id"]
                and github(f"runs/{run['id']}", "{path, event}") in [[{"path": STAGING, "event": event}] for event in STARTED_BY])

    usable = [one for one in github(f"artifacts?name={name}&per_page=100", ".artifacts[]") if on_main(one)]
    if not usable:
        raise ReleaseError(f"cloud_release_artifact_missing: {name}")
    return str(max(usable, key=lambda one: (one["created_at"], one["id"]))["id"])


def serving(services: str, _: str) -> str:
    """The version of the API that gets all requests, or `none` where none ever did. Any other state is for a person to look at:
    a wrong name would send people to a version that nobody has tried."""
    found = [one for one in json.loads(services) if one["metadata"]["name"] == "cytellect-api"]
    status = found[0].get("status", {}) if found else {}
    if not status.get("traffic") and not status.get("latestReadyRevisionName"):
        return "none"
    for part in status.get("traffic") or []:
        if part.get("percent") == 100 and part.get("revisionName"):
            return str(part["revisionName"])
    raise ReleaseError("cloud_release_serving_unknown")


def kept(revisions: str, commit: str) -> str:
    """The newest version of the API of this commit that started. One commit can have several, made when a key was changed. One with
    `-off-` in its name was made to stop everything (runbooks.md §9)."""
    def started(one: dict[str, Any]) -> bool:
        return any(state["type"] == "Ready" and state["status"] == "True" for state in one.get("status", {}).get("conditions", []))

    usable = [one["metadata"] for one in json.loads(revisions)
              if one["metadata"].get("labels", {}).get("commit") == commit and "-off-" not in one["metadata"]["name"] and started(one)]
    if not usable:
        raise ReleaseError("cloud_release_version_not_kept")
    return str(max(usable, key=lambda one: one["creationTimestamp"])["name"])


def entry_live(deployment: str, _: str) -> str:
    """The version of the entry that gets all requests."""
    for one in json.loads(deployment)["versions"]:
        if one["percentage"] == 100 and WORKER_VERSION.fullmatch(one["version_id"]):
            return str(one["version_id"])
    raise ReleaseError("cloud_release_entry_unknown")


def entry_commit(deployment: str, _: str) -> str:
    """The commit of that version, or `unknown`: cloud_place.sh gives each deployment of the entry the number of the commit that
    people get. Another one, such as Wrangler's own after a key was changed, has none."""
    message = (json.loads(deployment).get("annotations") or {}).get("workers/message") or ""
    return message if COMMIT.fullmatch(message) else "unknown"


def entry_new(written: str, _: str) -> str:
    """The version that Wrangler has just uploaded, from the file that it writes for programs (WRANGLER_OUTPUT_FILE_PATH)."""
    for line in map(json.loads, written.splitlines()):
        if line["type"] == "version-upload" and WORKER_VERSION.fullmatch(line["version_id"] or ""):
            return str(line["version_id"])
    raise ReleaseError("cloud_release_entry_unknown")


# Each gets the text and the one argument of the command.
READERS: dict[str, tuple[Callable[[str, str], str], str]] = {
    "checks": (checks, "Whether the checks of a commit passed"),
    "serving": (serving, "The version of the API that people use"),
    "kept": (kept, "The version of the API that was kept of this commit"),
    "entry-live": (entry_live, "The version of the entry that people use"),
    "entry-commit": (entry_commit, "The commit of the entry that people use"),
    "entry-new": (entry_new, "The version of the entry that was just uploaded"),
}


def fetched(folder: Path, commit: str, owner: str) -> None:
    """Whether what was fetched is this version of the service: images of our own, each by its digest, and the screens."""
    for path in sorted(folder.glob("*/*.txt")):
        if path.stem == path.parent.name and not re.fullmatch(
                rf"ghcr\.io/{re.escape(owner.lower())}/cytellect-cloud-{path.stem}@sha256:[0-9a-f]{{64}}\n?", path.read_text(encoding="utf-8")):
            raise ReleaseError(f"cloud_release_image_invalid: {path.stem}")
    if json.loads((folder / "screen/version.json").read_text(encoding="utf-8")) != {"commit": commit}:
        raise ReleaseError("cloud_release_screens_of_another_version")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    filling = commands.add_parser("render", help="Print a file of settings with the values of CLOUD_…")
    filling.add_argument("file", type=Path)
    entry = commands.add_parser("front", help="Write the settings of the entry, services/app-worker/wrangler.toml")
    entry.add_argument("--environment", choices=ENVIRONMENTS, required=True)
    deciding = commands.add_parser("decide", help="Whether to place a commit, as lines for GITHUB_OUTPUT")
    deciding.add_argument("--commit", required=True)
    deciding.add_argument("--asked", action="store_true", help="A person gave the number of the commit")
    again = commands.add_parser("unchanged", help="Whether the version that `decide` found is still the live one")
    again.add_argument("found", help="Empty where it was not known")
    commands.add_parser("artifact", help="The number of the artifact of this name").add_argument("name")
    whole = commands.add_parser("fetched", help="Whether the files of a version are whole")
    whole.add_argument("folder", type=Path)
    whole.add_argument("--commit", required=True)
    for name, (_, text) in READERS.items():
        commands.add_parser(name, help=text).add_argument("argument", nargs="?", default="")
    arguments = parser.parse_args()
    try:
        if arguments.command == "render":
            document = json.loads(arguments.file.read_text(encoding="utf-8"))
            print(json.dumps(render(document, os.environ), ensure_ascii=False, indent=2))
        elif arguments.command == "decide":
            origin = value("APP_ORIGIN", os.environ)
            decided = decide(arguments.commit, live_version(origin), arguments.asked, screens=screens_version(origin))
            print("\n".join(f"{name}={text}" for name, text in decided.items()))
        elif arguments.command == "unchanged":
            if (live_version(value("APP_ORIGIN", os.environ)) or "") != arguments.found:
                raise ReleaseError("cloud_release_live_version_changed: start a new run")
        elif arguments.command == "artifact":
            print(artifact(arguments.name, main_history()))
        elif arguments.command == "fetched":
            fetched(arguments.folder, arguments.commit, os.environ["GITHUB_REPOSITORY"].split("/")[0])
        elif arguments.command in READERS:
            print(READERS[arguments.command][0](sys.stdin.read(), arguments.argument))
        else:
            example = (ENTRY / "wrangler.toml.example").read_text(encoding="utf-8")
            (ENTRY / "wrangler.toml").write_text(front(arguments.environment, example), encoding="utf-8")
    except ReleaseError as error:
        print(error, file=sys.stderr)
        return 1
    except (AttributeError, LookupError, OSError, TypeError, ValueError):  # Not what the tool has said so far. Its text is not shown.
        print(f"cloud_release_answer_unreadable: {arguments.command}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
