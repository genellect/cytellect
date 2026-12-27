"""What results say now, and the saved ones of earlier versions do not. An export calculates every saved result again and compares
the two, so an older one is calculated without this, as it was then:

- how a brightness was decided for all images together, and which values were taken with other settings (comparison 3.0.0);
- how many of the regions have saturated pixels, and that the images hold different types of numbers."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

# How much results said: before images of all types were taken, with the types of their numbers, and with their brightness.
BEFORE_TYPES, BEFORE_BRIGHTNESS, NOW = range(3)
# What a saved result can have been, the newest first.
EARLIER = (BEFORE_BRIGHTNESS, BEFORE_TYPES)
_SAID: ContextVar[int] = ContextVar("said_beside_the_numbers", default=NOW)


def said_now() -> bool:
    return _SAID.get() > BEFORE_TYPES


def brightness_decided() -> bool:
    """Whether a comparison 3.0.0 decides for all its images together how their brightness is compared (brightness.py)."""
    return _SAID.get() > BEFORE_BRIGHTNESS


@contextmanager
def as_before(said: int = BEFORE_TYPES) -> Iterator[None]:
    token = _SAID.set(said)
    try:
        yield
    finally:
        _SAID.reset(token)
