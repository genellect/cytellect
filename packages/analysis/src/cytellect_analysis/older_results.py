"""What results say now, and the saved ones of earlier versions do not. An export calculates every saved result again and compares the
two, so an older one is calculated as it was then. ``TIMES`` names what came when, the latest last."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

# Beside the numbers: how many of the regions have saturated pixels, and that the images hold different types of numbers (#425).
SAID = 1
# The type of the numbers is that of each image and not of its plane, and a threshold given by hand is asked of the images that are
# compared (#442).
TYPES_OF_IMAGES = 2
# No mean of values on different scales (#417).
MEANS_OF_ONE_SCALE = 3
# A comparison 3.0.0 decides for all its images together how their brightness is compared (brightness.py), and names the values that were
# taken with other settings.
BRIGHTNESS = 4
# The type of the planes behind a sum along Z is the recorded one, and not the first that has sums of this type.
PLANES = 5
# The description of a set of images lists them as the screen does, and not by their numbers (list_order.py).
LISTED = 6
TIMES = (0, SAID, TYPES_OF_IMAGES, MEANS_OF_ONE_SCALE, BRIGHTNESS, PLANES, LISTED)
_TIME: ContextVar[int] = ContextVar("time_of_the_result", default=TIMES[-1])


def said_now() -> bool:
    return _TIME.get() >= SAID


def types_of_images() -> bool:
    return _TIME.get() >= TYPES_OF_IMAGES


def means_of_one_scale() -> bool:
    return _TIME.get() >= MEANS_OF_ONE_SCALE


def brightness_decided() -> bool:
    return _TIME.get() >= BRIGHTNESS


def planes_recorded() -> bool:
    return _TIME.get() >= PLANES


def images_listed() -> bool:
    return _TIME.get() >= LISTED


@contextmanager
def as_before(time: int = 0) -> Iterator[None]:
    """As results were calculated at one of the ``TIMES``."""
    token = _TIME.set(time)
    try:
        yield
    finally:
        _TIME.reset(token)
