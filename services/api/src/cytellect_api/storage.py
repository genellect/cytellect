import json
import math
from pathlib import Path

import numpy as np


def clean(value):
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, np.generic):
        return clean(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def write_json(path: Path, value):
    """The text of ``json.dumps``, written as it is made: in one piece, the tables of a large field would take several times
    their size in memory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        stream.writelines(json.JSONEncoder(ensure_ascii=False, indent=2, allow_nan=False).iterencode(clean(value)))


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))
