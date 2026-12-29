#!/usr/bin/env python3
"""The settings of an environment of the Web service: the files of this repository with the values of that environment
(docs/drafts/cloud-migration/units-operations.md, W20-1). The files are public, so a value that is not stands in them as
${NAME} and comes from the environment variable CLOUD_NAME. An error names the value and does not show it.

    python3 scripts/cloud_release.py render infra/cloud/run/api.json > api.json
    python3 scripts/cloud_release.py front --environment staging

`render` fills in a file. `front` writes services/app-worker/wrangler.toml, the settings of the entry.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    filling = commands.add_parser("render", help="Print a file of settings with the values of CLOUD_…")
    filling.add_argument("file", type=Path)
    entry = commands.add_parser("front", help="Write the settings of the entry, services/app-worker/wrangler.toml")
    entry.add_argument("--environment", choices=ENVIRONMENTS, required=True)
    arguments = parser.parse_args()
    try:
        if arguments.command == "render":
            document = json.loads(arguments.file.read_text(encoding="utf-8"))
            print(json.dumps(render(document, os.environ), ensure_ascii=False, indent=2))
        else:
            example = (ENTRY / "wrangler.toml.example").read_text(encoding="utf-8")
            (ENTRY / "wrangler.toml").write_text(front(arguments.environment, example), encoding="utf-8")
    except ReleaseError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
