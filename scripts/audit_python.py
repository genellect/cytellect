"""Run pip-audit, leaving out only the advisories excepted in dependency-audit-exceptions.json.

An advisory without a fixed release stops every release, also when the vulnerable feature is never used
here. The owner can except one such advisory for a time. An exception applies only while all of this holds:

- uv.lock still has the exact version it was judged on;
- today is not past its last day (``expires``, UTC), which is at most 31 days away;
- the feature named in ``unused`` appears in no Python file of this repository or of an installed package
  other than the excepted one.

Otherwise the exception is reported and not applied, so the audit fails as it would without it. Every
other advisory is judged as before (CONTRIBUTING.md).

Usage: audit_python.py [pip-audit arguments]
"""
from __future__ import annotations

import datetime as dt
import importlib.metadata
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from check_dependency_cooldown import ADVISORY, normalize_pypi

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = "scripts/dependency-audit-exceptions.json"
FIELDS = {"package", "version", "advisory", "unused", "expires", "reason"}
SOURCES = ("packages", "services", "scripts", "engines", "infra", "packaging")
# An exception is judged again at least this often.
LONGEST = dt.timedelta(days=31)
# This file may name a feature it looks for.
SELF = {"scripts/audit_python.py"}


class ExceptionError(Exception):
    pass


def read(root: Path) -> list[dict[str, str]]:
    registry = json.loads((root / REGISTRY).read_text(encoding="utf-8"))
    if registry.get("schema") != 1 or not isinstance(registry.get("exceptions"), list):
        raise ExceptionError(f"{REGISTRY} must have schema 1 and an exceptions list")
    for number, entry in enumerate(registry["exceptions"], 1):
        where = f"{REGISTRY} exception {number}"
        if not isinstance(entry, dict) or set(entry) != FIELDS or not all(isinstance(v, str) and v.strip() for v in entry.values()):
            raise ExceptionError(f"{where}: fields must be exactly {sorted(FIELDS)}, each a non-empty text")
        if not ADVISORY.match(entry["advisory"]):
            raise ExceptionError(f"{where}: advisory must be a GHSA-, CVE- or PYSEC- identifier")
        if not re.fullmatch(r"\w{4,}", entry["unused"]):
            raise ExceptionError(f"{where}: unused must be the one name (module, class or function) the advisory is about")
        try:
            dt.date.fromisoformat(entry["expires"])
        except ValueError:
            raise ExceptionError(f"{where}: expires must be a YYYY-MM-DD date") from None
    return registry["exceptions"]


def locked(root: Path, package: str) -> set[str]:
    lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    return {value["version"] for value in lock.get("package", []) if normalize_pypi(value["name"]) == normalize_pypi(package) and "version" in value}


def users(root: Path, name: str, package: str) -> list[str]:
    """Python files that name the feature: this repository's, and those of every other installed package."""
    word, found = re.compile(rf"\b{re.escape(name)}\b".encode()), []
    for folder in SOURCES:
        for path in sorted((root / folder).rglob("*.py")) if (root / folder).is_dir() else []:
            relative = path.relative_to(root).as_posix()
            if relative not in SELF and "node_modules" not in path.parts and word.search(path.read_bytes()):
                found.append(relative)
    for distribution in importlib.metadata.distributions():
        if normalize_pypi(distribution.metadata["Name"] or "") == normalize_pypi(package):
            continue
        if distribution.files is None:
            found.append(f"{distribution.metadata['Name']}: unknown (no file list)")
        for file in distribution.files or []:
            if file.suffix == ".py":
                path = Path(str(distribution.locate_file(file)))
                if path.is_file() and word.search(path.read_bytes()):
                    found.append(f"{distribution.metadata['Name']}: {file}")
    return found


def refusal(root: Path, entry: dict[str, str], today: dt.date) -> str | None:
    """Why an exception does not apply, or None when it does."""
    versions = locked(root, entry["package"])
    if versions != {entry["version"]}:
        return f"uv.lock has {', '.join(sorted(versions)) or 'no such package'}, not {entry['version']}; remove the exception"
    if dt.date.fromisoformat(entry["expires"]) - today > LONGEST:
        return f"{entry['expires']} is more than {LONGEST.days} days away"
    if today > dt.date.fromisoformat(entry["expires"]):
        return f"it expired after {entry['expires']}; update {entry['package']} or ask the owner again"
    if found := users(root, entry["unused"], entry["package"]):
        return f"{entry['unused']} is, or may be, used in {', '.join(found[:5])}"
    return None


def main(arguments: list[str], root: Path = ROOT, today: dt.date | None = None) -> int:
    today = today or dt.datetime.now(dt.timezone.utc).date()
    try:
        entries = read(root)
    except (ExceptionError, OSError, json.JSONDecodeError) as error:
        print(f"Dependency audit exceptions: {error}", file=sys.stderr)
        return 1
    actions, ignored = os.environ.get("GITHUB_ACTIONS") == "true", []
    for entry in entries:
        name = f"{entry['advisory']} ({entry['package']} {entry['version']})"
        if reason := refusal(root, entry, today):
            print(("::warning title=Dependency audit exception::" if actions else "warning: ") + f"{name} is not excepted: {reason}", flush=True)
        else:
            print(("::notice title=Dependency audit exception::" if actions else "notice: ")
                  + f"{name} is excepted until {entry['expires']}: {entry['reason']}", flush=True)
            ignored += ["--ignore-vuln", entry["advisory"]]
    return subprocess.run(["pip-audit", *arguments, *ignored]).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
