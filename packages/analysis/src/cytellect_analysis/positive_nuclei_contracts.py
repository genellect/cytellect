"""Positive nuclei by the brightness inside the nucleus (positive-nuclei/1.0.0): what is asked for, and what was decided.

The rule is in positive_nuclei.py; definitions: docs/methods.md, "Positive nuclei 1.0.0".
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, FiniteFloat

from .contracts import StrictModel
from .regions import Id, RegionModel

VERSION: Literal["positive-nuclei/1.0.0"] = "positive-nuclei/1.0.0"
Source = Literal["own", "all_units", "control", "undivided"]
# How far the slider goes: a limit 1,000 times lower or higher than the one that was found.
Shift = Annotated[FiniteFloat, Field(ge=-10, le=10)]


class PositiveNucleiFilter(StrictModel):
    """The nuclei that are brighter in a colour than the limit of their experiment. The limits follow from all nuclei that are
    compared, so only a comparison 3.0.0 can ask for them."""
    gate_protocol: Literal["positive-nuclei/1.0.0"]
    channel_id: Id
    # What the slider says: every limit is multiplied by 2 to the power of this, counted from the background. 0 is where the
    # rule puts the limits, and says that the researcher agrees with them; None: the researcher has not set the slider.
    shift: Shift | None = None
    # The group without the first antibody (secondary antibody only), by its name in the experiment. It says how bright negative
    # nuclei are, and is itself no group of the comparison. A group without nuclei is named beside the figure and says nothing.
    negative_control: Annotated[str, Field(min_length=1, max_length=200)] | None = Field(default=None, exclude_if=lambda value: value is None)


class PositiveUnit(RegionModel):
    """The limit of one experiment or animal, and its histogram on the axis that all of them share."""
    unit: str
    # The groups whose nuclei it holds. Animals of two groups can have the same number.
    conditions: list[str]
    nuclei: int
    # None while nothing tells the positive nuclei from the negative ones (``PositiveDecision.measured``).
    positive: int | None
    # A nucleus is positive when it is brighter than ``limit`` = zero + (found - zero) * 2^shift.
    limit: FiniteFloat
    found: FiniteFloat
    zero: FiniteFloat
    # "own": between its two populations. "all_units": at one place between the populations that the nuclei of all units make
    # together, for every unit by how strongly it was stained. "control": from the control without the first
    # antibody. "undivided": it is not known which of its nuclei are positive, and here the slider starts.
    found_from: Source
    # Whether its nuclei make two populations.
    divided: bool
    # How many nuclei lie in every bin of the axis, and where on it the limit stands, counted in bins from its left end. A
    # limit that was moved beyond all nuclei stands at the end.
    counts: list[int]
    limit_at: FiniteFloat


class AxisTick(RegionModel):
    value: FiniteFloat
    at: FiniteFloat


class BrightnessAxis(RegionModel):
    """The common axis of the histograms: ``edges`` are the brightnesses at the ends of its bins, which are drawn equally wide."""
    edges: Annotated[list[FiniteFloat], Field(min_length=2)]
    ticks: list[AxisTick]


class PositiveDecision(RegionModel):
    version: Literal["positive-nuclei/1.0.0"] = VERSION
    shift: FiniteFloat | None
    # False: the nuclei of a unit make one population ("undivided"), no control says which, and the researcher has not set the
    # limit. Whether all of them are positive or none is not known, and no share is given.
    measured: bool
    # One limit for all: no experiment or animal holds several of the groups, so only one limit compares them.
    one_limit: bool
    units: Annotated[list[PositiveUnit], Field(min_length=1)]
    axis: BrightnessAxis
