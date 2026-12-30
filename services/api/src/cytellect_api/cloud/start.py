"""What comes before every command of the Web service (cli.main)."""

import json
import os
import re
from typing import Any

from ..config import check_cloud_settings
from . import logs

# Keys and addresses arrive as the text of two JSON objects, {"CYTELLECT_DATABASE_URL": "…"}, so that values which belong
# together change together. The second has those that only the jobs use.
SECRETS = ("CYTELLECT_SECRETS", "CYTELLECT_JOB_SECRETS")
NAME = re.compile(r"(CYTELLECT|MODAL)_[A-Z0-9_]+")


class Entries(list[tuple[str, Any]]):
    """An object of JSON as it is written. A dictionary would keep the last of two entries with one name, and say nothing."""


def read_secrets() -> None:
    """Makes environment variables of their contents, but for a name that is set already, and removes the two."""
    names: list[str] = []
    for variable in SECRETS:
        try:
            entries = json.loads(os.environ.get(variable) or "{}", object_pairs_hook=Entries)
            if not isinstance(entries, Entries) or not all(
                    NAME.fullmatch(name) and isinstance(value, str) for name, value in entries):
                raise ValueError
            for name, value in entries:
                names.append(name)
                os.environ.setdefault(name, value)
        # Also of a text that no environment variable can hold. The first error can show it.
        except (ValueError, RecursionError):
            raise ValueError(f"cloud_secrets_invalid: {variable}") from None
    for variable in SECRETS:
        os.environ.pop(variable, None)
    for name in names:
        if names.count(name) > 1:  # In one of them or in both: nobody can say which value is meant.
            raise ValueError(f"cloud_secrets_name_twice: {name}")


def prepare() -> None:
    logs.install()
    read_secrets()
    logs.connect()  # Its address is among the secrets.
    check_cloud_settings()
