"""How the scanners fetch their pinned tool: a connection that is lost for a moment does not end a check.

Only what says nothing about the file is tried again: a connection that fails or breaks off, a time limit, and a fault of the
server (5xx). Whoever asks compares the hash of what came, once: a wrong one is never fetched again.
"""

from __future__ import annotations

import http.client
import sys
import time
import urllib.error
from collections.abc import Callable
from typing import Any

from fiji_setup import TRANSIENT_ERRORS

PAUSES = (2, 5, 10)  # seconds before the second, third and fourth attempt
FAILURES = (OSError, http.client.HTTPException)  # all that a fetch raises when it is given up


def whole(response: Any, limit: int) -> bytes:
    """The body, of which at most one byte more than `limit` is read. One that ends before the length that the server gave was
    broken off: `read` with a size does not say so by itself."""
    body: bytes = response.read(limit + 1)
    if len(body) <= limit and response.length:
        raise http.client.IncompleteRead(body, response.length)
    return body


def patiently(fetch: Callable[[], bytes]) -> bytes:
    """What `fetch` returns, which is asked again after a connection failure, a time limit or a 5xx answer."""
    for pause in PAUSES:
        try:
            return fetch()
        except TRANSIENT_ERRORS as error:
            if isinstance(error, urllib.error.HTTPError) and error.code < 500:
                raise
            reason = f"HTTP {error.code}" if isinstance(error, urllib.error.HTTPError) else type(error).__name__
        print(f"Tool download failed for a moment: {reason}; again in {pause} s", file=sys.stderr, flush=True)
        time.sleep(pause)
    return fetch()
