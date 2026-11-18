"""Compass angles: degrees, clockwise from north (see ``conventions.md``)."""

from __future__ import annotations

import numpy as np


def bearing_deg(east, north):
    """Compass bearing (deg in [0, 360), clockwise from north) of a vector given
    as east/north components. Works on scalars and arrays."""
    return np.degrees(np.arctan2(east, north)) % 360.0


def angle_diff(a: float, b: float) -> float:
    """Smallest difference between two compass angles, in [0, 180]."""
    return abs((a - b + 180.0) % 360.0 - 180.0)
