"""Compass angles: degrees clockwise from north (doc/codedoc/conventions.md).

Wind, waves and swell directions say where they come FROM, currents where they
flow TO; ``convention`` is ``"from"`` or ``"to"``. Never interpolate raw angles:
go through components (``to_components``) and back (``bearing_deg``).
"""

from __future__ import annotations

import numpy as np


def bearing_deg(east, north):
    """Compass bearing in [0, 360) of a vector given by its east and north
    components (scalars or arrays). NaN components give NaN."""
    return np.degrees(np.arctan2(east, north)) % 360.0


def wrap180(deg):
    """Normalise an angle (difference) to [-180, 180)."""
    return (deg + 180.0) % 360.0 - 180.0


def angle_diff(a, b):
    """Smallest difference between two compass angles, in [0, 180]."""
    return np.abs(wrap180(a - b))


def to_components(deg, magnitude=1.0):
    """East and north components of ``magnitude`` along compass bearing ``deg``."""
    rad = np.radians(deg)
    return magnitude * np.sin(rad), magnitude * np.cos(rad)


def direction_to_uv(speed, deg, convention: str):
    """Eastward (u) and northward (v) components of the motion.

    ``convention='from'`` (wind, waves): the angle is where the flow comes from,
    so the motion points the opposite way.
    """
    sign = -1.0 if convention == "from" else 1.0
    e, n = to_components(deg, speed)
    return sign * e, sign * n


def uv_to_speed_dir(u, v, convention: str):
    """Speed and compass direction (``convention`` 'from' or 'to') of the motion
    with east/north components u, v; the inverse of ``direction_to_uv``."""
    sign = -1.0 if convention == "from" else 1.0
    return np.hypot(u, v), bearing_deg(sign * u, sign * v)
