"""What results say now, and the saved ones of earlier versions do not. An export calculates every saved result again and compares the
two, so an older one is calculated as it was then. ``TIMES`` names what came when, the latest last."""
from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

# Beside the numbers: how many of the regions have saturated pixels, and that the images hold different types of numbers (#425).
SAID = 1
# The type of the numbers is that of each image and not of its plane, and a threshold given by hand is asked of the images that are
# compared (#442).
TYPES_OF_IMAGES = 2
# No mean of values on different scales (#417).
MEANS_OF_ONE_SCALE = 3
# The brightness of a comparison 3.0.0 is decided for all images together (brightness.py), and its hollow points.
BRIGHTNESS_DECIDED = 4
TIMES = (0, SAID, TYPES_OF_IMAGES, MEANS_OF_ONE_SCALE, BRIGHTNESS_DECIDED)
_TIME: ContextVar[int] = ContextVar("time_of_the_result", default=TIMES[-1])


def said_now() -> bool:
    return _TIME.get() >= SAID


def types_of_images() -> bool:
    return _TIME.get() >= TYPES_OF_IMAGES


def means_of_one_scale() -> bool:
    return _TIME.get() >= MEANS_OF_ONE_SCALE


def brightness_decided() -> bool:
    return _TIME.get() >= BRIGHTNESS_DECIDED


@contextmanager
def as_before(time: int = 0) -> Iterator[None]:
    """As results were calculated at one of the ``TIMES``."""
    token = _TIME.set(time)
    try:
        yield
    finally:
        _TIME.reset(token)


def times_of(result: Mapping[str, Any]) -> tuple[int, ...]:
    """The times at which a saved result can have been calculated, the latest first. A comparison 3.0.0 says how its brightness was
    decided, or it was saved before that; nothing else has changed with this and with the means."""
    if result.get("region_comparison_version") != "3.0.0":
        return TIMES[-1], SAID, 0
    return TIMES[-1:] if "brightness" in result else (MEANS_OF_ONE_SCALE, TYPES_OF_IMAGES, SAID, 0)


def latest_time_of(result: Mapping[str, Any]) -> int:
    return times_of(result)[0]
