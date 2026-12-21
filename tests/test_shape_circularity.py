"""Circularity (2026-12-21): 4πA/P² with the perimeter of the smoothed sub-pixel outline (docs/methods.md)."""
import math

import numpy as np
import pytest
from cytellect_analysis.nuclear_features import nuclear_shapes
from cytellect_analysis.nucleolar_shape import CIRCULARITY_MINIMUM_AREA_PX, nucleolar_eccentricity
from cytellect_analysis.shape_circularity import circularity


def _grid(size=200):
    return np.mgrid[:size, :size]


def test_known_shapes_read_as_their_geometry():
    yy, xx = _grid()
    disk = (yy - 100) ** 2 + (xx - 100) ** 2 < 60 ** 2
    ellipse = ((yy - 100) / 70) ** 2 + ((xx - 100) / 25) ** 2 < 1
    square = (abs(yy - 100) < 50) & (abs(xx - 100) < 50)
    assert circularity(disk) > 0.98
    # A 70 × 25 ellipse is 4π·πab / P² = 0.695 (Ramanujan's perimeter).
    assert circularity(ellipse) == pytest.approx(0.695, abs=0.02)
    # A square is π/4 = 0.785; the smoothing rounds its corners slightly.
    assert 0.78 < circularity(square) < 0.87
    assert circularity(np.zeros((5, 5), bool)) is None


def test_the_same_shape_at_half_the_resolution_keeps_its_circularity():
    # The pixel-edge perimeter grows with a jagged outline; the smoothed outline does not.
    rng = np.random.default_rng(3)
    yy, xx = _grid(400)
    angle = np.arctan2(yy - 200, xx - 200)
    radius = 120 + 6 * np.sin(5 * angle) + rng.normal(0, 0.6, angle.shape)
    blob = np.hypot(yy - 200, xx - 200) < radius
    assert abs(circularity(blob) - circularity(blob[1::2, 1::2])) < 0.03


def test_nuclear_shapes_add_circularity_with_the_same_exclusions():
    labels = np.zeros((120, 120), np.int32)
    yy, xx = _grid(120)
    labels[(yy - 60) ** 2 + (xx - 60) ** 2 < 30 ** 2] = 1
    labels[:5, :5] = 2  # touches the border
    labels[100:105, 100:105] = 3  # below the minimum area
    rows = nuclear_shapes(labels)
    assert rows[1]["circularity"] > 0.97 and rows[1]["missing_reason"] is None
    assert rows[2]["circularity"] is None and rows[2]["missing_reason"] == "touches_border"
    assert rows[3]["circularity"] is None and rows[3]["missing_reason"] == "below_minimum_area"


def test_nucleolar_circularity_is_the_area_weighted_mean_of_the_measurable_nucleoli():
    yy, xx = _grid()
    nuclei = np.zeros((200, 200), np.int32)
    nuclei[(yy - 100) ** 2 + (xx - 100) ** 2 < 80 ** 2] = 1
    nuclei[(yy - 20) ** 2 + (xx - 20) ** 2 < 15 ** 2] = 2
    nucleoli = np.zeros_like(nuclei)
    round_one = (yy - 80) ** 2 + (xx - 80) ** 2 < 9 ** 2
    long_one = ((yy - 130) / 14) ** 2 + ((xx - 120) / 5) ** 2 < 1
    nucleoli[round_one] = 1
    nucleoli[long_one] = 2
    nucleoli[(yy - 100) ** 2 + (xx - 140) ** 2 < 2 ** 2] = 3  # below the minimum: not part of the mean
    nucleoli[(yy - 20) ** 2 + (xx - 20) ** 2 < 3 ** 2] = 4  # the only nucleolus of nucleus 2, too small
    assert int(round_one.sum()) >= CIRCULARITY_MINIMUM_AREA_PX and int(long_one.sum()) >= CIRCULARITY_MINIMUM_AREA_PX
    shapes = nucleolar_eccentricity(nuclei, nucleoli)
    first = shapes[1]
    assert first["circularity_measured_objects"] == 2 and first["objects"] == 3
    from cytellect_analysis.shape_circularity import circularity as one
    expected = (one(round_one) * round_one.sum() + one(long_one) * long_one.sum()) / (round_one.sum() + long_one.sum())
    assert math.isclose(first["nucleolar_circularity"], expected, rel_tol=1e-12)
    assert shapes[2]["nucleolar_circularity"] is None
    assert shapes[2]["circularity_missing_reason"] == "nucleoli_below_minimum_area"
