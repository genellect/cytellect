"""Check the 3-day dependency cooldown and its security-fix exceptions.

pnpm (``minimumReleaseAge`` in pnpm-workspace.yaml) and uv (``exclude-newer`` in pyproject.toml)
refuse releases younger than three days, and re-check the lockfiles on every frozen install. A
security fix that cannot wait is excepted in the package manager's own setting and listed in
scripts/dependency-cooldown-exceptions.json with its advisory. This check fails only when the two
disagree, an exception has no advisory, or the cooldown itself was changed: never because time
passed. An exception past its removal date is reported, not failed, on pull requests; the weekly
dependency scan passes --fail-on-expired so that the owner is told (CONTRIBUTING.md).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = "scripts/dependency-cooldown-exceptions.json"
PNPM_MINUTES = 4320
UV_SPAN = "3 days"
_GHSA = "[23456789cfghjmpqrvwx]{4}"
ADVISORY = re.compile(rf"^(GHSA-{_GHSA}-{_GHSA}-{_GHSA}|CVE-\d{{4}}-\d{{4,}}|PYSEC-\d{{4}}-\d+)$")
# An exact published version: pnpm also accepts ranges and patterns, which would except future releases.
EXACT_VERSION = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
NPM_NAME = re.compile(r"^(?:@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*$")
PYPI_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")
UTC_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class CooldownError(Exception):
    pass


def pnpm_settings(text: str) -> tuple[int | None, list[str]]:
    """Read the two top-level cooldown keys; pnpm-workspace.yaml is kept to this simple YAML."""
    age: int | None = None
    excludes: list[str] = []
    lines = text.splitlines()
    for line in lines:
        # Only the two bare top-level keys below are read; any other spelling pnpm would honor is refused.
        if "minimumReleaseAge" in line.split("#")[0] and not re.match(r"^minimumReleaseAge(?:Exclude)?:", line):
            raise CooldownError(f"write minimumReleaseAge settings as bare top-level keys, not {line.strip()!r}")
    for index, line in enumerate(lines):
        if match := re.match(r"^minimumReleaseAge:\s*([^\s#]+)\s*(?:#.*)?$", line):
            if not match.group(1).isdigit():
                raise CooldownError(f"minimumReleaseAge must be a number of minutes, not {match.group(1)!r}")
            age = int(match.group(1))
        elif match := re.match(r"^minimumReleaseAgeExclude:\s*([^#]*?)\s*(?:#.*)?$", line):
            if match.group(1) == "[]":
                continue
            if match.group(1):
                raise CooldownError("write minimumReleaseAgeExclude as a block list, one '- name@version' per line")
            for item in lines[index + 1:]:
                if not item.strip() or item.lstrip().startswith("#"):
                    continue
                if not item.startswith((" ", "\t", "-")):
                    break
                entry = re.match(r"^\s*-\s+(['\"]?)([^'\"#\s]+)\1\s*(?:#.*)?$", item)
                if not entry:
                    raise CooldownError(f"unreadable minimumReleaseAgeExclude entry: {item.strip()!r}")
                excludes.append(entry.group(2))
    return age, excludes


def split_npm(spec: str) -> tuple[str, str]:
    name, sep, version = spec.rpartition("@")
    if not sep or not name or not NPM_NAME.match(name) or not EXACT_VERSION.match(version):
        raise CooldownError(f"minimumReleaseAgeExclude entry {spec!r} must be one exact name@version")
    return name, version


def check(root: Path, today: dt.date) -> list[str]:
    """Raise CooldownError on a mismatch; return the notices for exceptions past their removal date."""
    workspace = (root / "pnpm-workspace.yaml").read_text(encoding="utf-8")
    for name in (".npmrc", "package.json"):
        other = root / name
        if other.is_file() and re.search(r"minimum-?release-?age", other.read_text(encoding="utf-8"), re.IGNORECASE):
            raise CooldownError(f"{name} sets a release-age option; keep the cooldown in pnpm-workspace.yaml only")
    age, pnpm_excludes = pnpm_settings(workspace)
    if age != PNPM_MINUTES:
        raise CooldownError(f"pnpm-workspace.yaml minimumReleaseAge must be {PNPM_MINUTES}, found {age}")
    uv = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8")).get("tool", {}).get("uv", {})
    if uv.get("exclude-newer") != UV_SPAN:
        raise CooldownError(f"pyproject.toml [tool.uv] exclude-newer must be {UV_SPAN!r}, found {uv.get('exclude-newer')!r}")
    uv_excludes = uv.get("exclude-newer-package", {})
    if not isinstance(uv_excludes, dict) or not all(isinstance(v, str) for v in uv_excludes.values()):
        raise CooldownError("[tool.uv] exclude-newer-package must map each package to one UTC timestamp")

    registry = json.loads((root / REGISTRY).read_text(encoding="utf-8"))
    if registry.get("schema") != 1 or not isinstance(registry.get("exceptions"), list):
        raise CooldownError(f"{REGISTRY} must have schema 1 and an exceptions list")
    npm: dict[str, str] = {}
    pypi: dict[str, str] = {}
    notices = []
    for number, entry in enumerate(registry["exceptions"], 1):
        where = f"{REGISTRY} exception {number}"
        if not isinstance(entry, dict):
            raise CooldownError(f"{where} must be an object")
        ecosystem, package = entry.get("ecosystem"), entry.get("package")
        fields = {"npm": "version", "pypi": "exclude_newer"}
        if ecosystem not in fields:
            raise CooldownError(f"{where}: ecosystem must be npm or pypi")
        expected = {"ecosystem", "package", fields[ecosystem], "advisory", "remove_after", "reason"}
        if set(entry) != expected:
            raise CooldownError(f"{where}: fields must be exactly {sorted(expected)}")
        if not isinstance(entry["advisory"], str) or not ADVISORY.match(entry["advisory"]):
            raise CooldownError(f"{where}: advisory must be a GHSA-, CVE- or PYSEC- identifier")
        if not isinstance(entry["reason"], str) or not entry["reason"].strip():
            raise CooldownError(f"{where}: reason must say why the fix cannot wait three days")
        try:
            remove_after = dt.date.fromisoformat(str(entry["remove_after"]))
        except ValueError:
            raise CooldownError(f"{where}: remove_after must be a YYYY-MM-DD date") from None
        if ecosystem == "npm":
            if not isinstance(package, str) or not NPM_NAME.match(package):
                raise CooldownError(f"{where}: package must be an npm package name")
            if not isinstance(entry["version"], str) or not EXACT_VERSION.match(entry["version"]):
                raise CooldownError(f"{where}: version must be one exact version")
            spec = f"{package}@{entry['version']}"
            if spec in npm:
                raise CooldownError(f"{where}: {spec} is listed twice")
            npm[spec] = entry["advisory"]
        else:
            if not isinstance(package, str) or not PYPI_NAME.match(package):
                raise CooldownError(f"{where}: package must be a PyPI project name")
            stamp = entry["exclude_newer"]
            if not isinstance(stamp, str) or not UTC_TIMESTAMP.match(stamp):
                raise CooldownError(f"{where}: exclude_newer must be a UTC timestamp like 2026-12-21T00:00:00Z")
            key = normalize_pypi(package)
            if key in pypi:
                raise CooldownError(f"{where}: {package} is listed twice")
            pypi[key] = stamp
        if remove_after < today:
            notices.append(f"{ecosystem} {package}: the cooldown exception for {entry['advisory']} was due for "
                           f"removal on {remove_after}; remove it once the release is older than three days")

    seen: set[str] = set()
    for spec in pnpm_excludes:
        split_npm(spec)
        if spec in seen:
            raise CooldownError(f"pnpm-workspace.yaml excepts {spec} twice")
        seen.add(spec)
        if spec not in npm:
            raise CooldownError(f"pnpm-workspace.yaml excepts {spec}, which {REGISTRY} does not list with an advisory")
    for spec in npm:
        if spec not in seen:
            raise CooldownError(f"{REGISTRY} lists {spec}, which pnpm-workspace.yaml minimumReleaseAgeExclude does not except")
    uv_normalized: dict[str, str] = {}
    for package, stamp in uv_excludes.items():
        key = normalize_pypi(package)
        if key in uv_normalized:
            raise CooldownError(f"pyproject.toml excepts {package} twice")
        uv_normalized[key] = stamp
        if key not in pypi:
            raise CooldownError(f"pyproject.toml excepts {package}, which {REGISTRY} does not list with an advisory")
        if pypi[key] != stamp:
            raise CooldownError(f"pyproject.toml excepts {package} until {stamp}, but {REGISTRY} records {pypi[key]}")
    for key in pypi:
        if key not in uv_normalized:
            raise CooldownError(f"{REGISTRY} lists {key}, which pyproject.toml exclude-newer-package does not except")
    return notices


def normalize_pypi(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--fail-on-expired", action="store_true",
                        help="fail when an exception is past its removal date (the weekly scan, not pull requests)")
    parser.add_argument("--today", type=dt.date.fromisoformat, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()
    today = args.today or dt.datetime.now(dt.timezone.utc).date()
    try:
        notices = check(args.repo, today)
    except (CooldownError, OSError, json.JSONDecodeError, tomllib.TOMLDecodeError) as error:
        sys.exit(f"Dependency cooldown check failed: {error}")
    level = "error" if args.fail_on_expired else "notice"
    prefix = f"::{level} title=Dependency cooldown exception::" if os.environ.get("GITHUB_ACTIONS") == "true" else f"{level}: "
    for notice in notices:
        print(prefix + notice)
    print(f"Dependency cooldown: pnpm {PNPM_MINUTES} minutes, uv {UV_SPAN}; "
          f"{len(json.loads((args.repo / REGISTRY).read_text(encoding='utf-8'))['exceptions'])} security exception(s)")
    if args.fail_on_expired and notices:
        sys.exit(f"{len(notices)} cooldown exception(s) past their removal date")


if __name__ == "__main__":
    main()
