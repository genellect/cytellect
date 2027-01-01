"""Which of the new ways to calculate are in use, before they become the only ones.

A new way gives the same result as the earlier one, in less time. All of them are in use. Both stay in the source for one
release: ``CYTELLECT_FAST_PATHS`` names the ones to use instead, and the test suite runs with none and with all of them.
"""
from __future__ import annotations

import os

PATHS = frozenset({"measurement", "engine-start", "corrections"})
DEFAULT = "measurement,engine-start,corrections"


def enabled() -> frozenset[str]:
    """The names in ``CYTELLECT_FAST_PATHS``, or the default when it is unset or empty (Windows makes no difference); ``,`` names none.

    Read on every call, so that one process can run both ways.
    """
    names = frozenset(name.strip() for name in (os.environ.get("CYTELLECT_FAST_PATHS") or DEFAULT).split(",")) - {""}
    if names - PATHS:
        raise ValueError("fast_path_unknown")
    return names


def fast(name: str) -> bool:
    if name not in PATHS:
        raise ValueError("fast_path_unknown")
    return name in enabled()
