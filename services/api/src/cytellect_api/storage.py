import json
import math
from pathlib import Path

import numpy as np
from cytellect_analysis.json_files import write_text_json


def clean(value):
    """The value as JSON takes it: NumPy numbers as numbers, what is not finite as null. What needs no change is returned as
    it is and not copied: a result can hold a hundred thousand regions."""
    if isinstance(value, dict):
        changed = {str(k): clean(v) for k, v in value.items()}
        same = all(type(k) is str and changed[k] is v for k, v in value.items())
        return value if same else changed
    if isinstance(value, (list, tuple)):
        items = [clean(v) for v in value]
        return value if type(value) is list and all(new is old for new, old in zip(items, value)) else items
    if isinstance(value, np.generic):
        return clean(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def write_json(path: Path, value):
    """The text of ``json.dumps``, written as it is made: in one piece, the tables of a large field would take several times
    their size in memory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_json(path, clean(value))


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))
