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
# Which colours of the images are one is decided in one place (one_colour.py), and the stains of the nuclei are compared (#424).
ONE_COLOUR = 4
# The brightness of a comparison 3.0.0 is decided for all images together (brightness.py), and its hollow points.
BRIGHTNESS_DECIDED = 5
TIMES = (0, SAID, TYPES_OF_IMAGES, MEANS_OF_ONE_SCALE, ONE_COLOUR, BRIGHTNESS_DECIDED)
_TIME: ContextVar[int] = ContextVar("time_of_the_result", default=TIMES[-1])


def said_now() -> bool:
    return _TIME.get() >= SAID


def types_of_images() -> bool:
    return _TIME.get() >= TYPES_OF_IMAGES


def means_of_one_scale() -> bool:
    return _TIME.get() >= MEANS_OF_ONE_SCALE


def one_colour_read() -> bool:
    return _TIME.get() >= ONE_COLOUR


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


# How the legend and Methods of a figure are worded. Figures 2.0.0 and 2.1.0 that are drawn again keep their words.
_WORDS: ContextVar[bool] = ContextVar("words_of_today", default=True)


def words_of_now() -> bool:
    """Whether a figure is worded as from 2.2.0 on: every reason for a missing P value with the differences that it is about and their
    sizes, the test named once, saturated pixels only of the groups that have some, after the tests."""
    return _WORDS.get()


@contextmanager
def in_the_words_of(figure_version: str) -> Iterator[None]:
    token = _WORDS.set(figure_version not in ("2.0.0", "2.1.0"))
    try:
        yield
    finally:
        _WORDS.reset(token)


def times_of(result: Mapping[str, Any]) -> tuple[int, ...]:
    """The times at which a saved result can have been calculated, the latest first. A comparison 3.0.0 says how its brightness was
    decided, or it was saved before that; nothing else has changed with this and with the means."""
    if result.get("region_comparison_version") != "3.0.0":
        return TIMES[-1], MEANS_OF_ONE_SCALE, SAID, 0
    return TIMES[-1:] if "brightness" in result else (ONE_COLOUR, MEANS_OF_ONE_SCALE, TYPES_OF_IMAGES, SAID, 0)


def latest_time_of(result: Mapping[str, Any]) -> int:
    return times_of(result)[0]
