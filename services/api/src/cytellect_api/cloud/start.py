"""What comes before every command of the Web service (cli.main)."""

import json
import os
import re

from ..config import check_cloud_settings

# Keys and addresses arrive as the text of two JSON objects, {"CYTELLECT_DATABASE_URL": "…"}, so that values which belong
# together change together. The second has those that only the jobs use.
SECRETS = ("CYTELLECT_SECRETS", "CYTELLECT_JOB_SECRETS")
NAME = re.compile(r"(CYTELLECT|MODAL)_[A-Z0-9_]+")


def read_secrets() -> None:
    """Makes environment variables of their contents, but for a name that is set already, and removes the two."""
    for variable in SECRETS:
        try:
            values = json.loads(os.environ.get(variable) or "{}")
            if not isinstance(values, dict) or not all(
                    NAME.fullmatch(name) and isinstance(value, str) for name, value in values.items()):
                raise ValueError
            for name, value in values.items():
                os.environ.setdefault(name, value)
        except ValueError:  # Also of a text that no environment variable can hold. The first error can show it.
            raise ValueError(f"cloud_secrets_invalid: {variable}") from None
    for variable in SECRETS:
        os.environ.pop(variable, None)


def prepare() -> None:
    read_secrets()
    check_cloud_settings()
