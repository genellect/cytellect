"""Where a stain is (stain-place/1.0.0): what a comparison is asked for, and what was decided. The rule is in stain_place.py;
definitions: docs/methods.md, "The place of a stain 1.0.0".
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, FiniteFloat

from .regions import RegionModel

VERSION: Literal["stain-place/1.0.0"] = "stain-place/1.0.0"
Place = Literal["nucleus", "cell"]
# What a comparison is asked for: "automatic" is what the images say, a place what the researcher chose by one press.
PlaceAsked = Literal["automatic", "nucleus", "cell"]


class PlaceDecision(RegionModel):
    version: Literal["stain-place/1.0.0"] = VERSION
    place: Place
    # "researcher": chosen by one press. "unknown": neither the pixels nor the name say it, and it is measured in the nucleus.
    # "not_measured": the images were measured before there were rings; the nucleus stands in until they are measured again.
    found_from: Literal["pixels", "name", "researcher", "unknown", "not_measured"]
    # The inside over the ring, of the nuclei that have the stain. None where no background was subtracted or no ring was found,
    # and where the ring is as dark as the background.
    ratio: Annotated[FiniteFloat, Field(ge=0)] | None
    # How many nuclei it was read from, and how many have a ring.
    read: int
    nuclei: int
