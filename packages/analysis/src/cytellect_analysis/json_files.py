"""Large JSON files, written as `json.dumps` would make them and without their text in memory: the result of a comparison
of a hundred thousand nuclei is 150 MB of it."""
from __future__ import annotations

import json
from itertools import islice
from pathlib import Path


def write_text_json(path: Path, value, *, sort_keys: bool = False, end: str = "") -> None:
    """Two spaces of indent, no NaN, as every saved result; the same characters whatever the size."""
    parts = json.JSONEncoder(ensure_ascii=False, indent=2, allow_nan=False, sort_keys=sort_keys).iterencode(value)
    with path.open("w", encoding="utf-8") as stream:
        while text := "".join(islice(parts, 20_000)):
            stream.write(text)
        stream.write(end)
