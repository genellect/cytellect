"""What results say now beside their numbers, and the saved ones of earlier versions do not: how many of the regions have saturated
pixels, and that the images hold different types of numbers. An export calculates every saved result again and compares the two, so
an older one is calculated without this, as it was then."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_SAID: ContextVar[bool] = ContextVar("said_beside_the_numbers", default=True)


def said_now() -> bool:
    return _SAID.get()


@contextmanager
def as_before() -> Iterator[None]:
    token = _SAID.set(False)
    try:
        yield
    finally:
        _SAID.reset(token)
