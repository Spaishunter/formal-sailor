"""Steering helpers that controllers share: they act on a running ``Simulation``."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np

from .angles import to_components

if TYPE_CHECKING:
    from ..engine.environment import EnvSample
    from ..engine.simulation import Simulation
    from ..engine.vessel import Vessel


def hold_into_wind(sim: Simulation) -> None:
    """Wait: point into the wind (least drift) and moor if inside the base."""
    sim.vessel.set_control("heading", sim.sample().wind_from_deg)
    sim.moored = sim.in_base


def best_vmg_heading(sim: Simulation, target_xy: tuple[float, float],
                     allowed=None, n: int = 36) -> float | None:
    """Heading with the best speed made good towards the target (tacks upwind).
    ``allowed(h)`` can rule headings out; ``n`` headings are tried."""
    s = sim.sample()
    dx, dy = target_xy[0] - sim.x_km, target_xy[1] - sim.y_km
    dist = float(np.hypot(dx, dy))
    if dist < 1e-6:
        return None
    ux, uy = dx / dist, dy / dist
    best, best_v = None, -np.inf
    for h in np.arange(n) * 360.0 / n:
        if allowed is not None and not allowed(h):
            continue
        sp = sim.vessel.target_speed(s, h)
        e, n_ = to_components(h, sp)
        v = (e + s.current_u) * ux + (n_ + s.current_v) * uy
        if v > best_v:
            best, best_v = float(h), v
    return best


def crab_heading(vessel: Vessel, s: EnvSample, course: float) -> tuple[float, float]:
    """(heading, speed over ground in m/s) that makes good ``course`` in sample ``s``:
    the heading whose speed through water plus the current points along ``course``
    (three fixed-point steps, as the polar speed depends on the heading). Where the
    cross current is stronger than the boat, (course, 0)."""
    r = math.radians(course)
    across = s.current_u * math.cos(r) - s.current_v * math.sin(r)      # + to the right
    along = s.current_u * math.sin(r) + s.current_v * math.cos(r)
    h, stw = course, vessel.target_speed(s, course)
    for _ in range(3):
        if stw <= abs(across) + 1e-6:
            return course, 0.0 if abs(across) > 1e-6 else max(0.0, stw + along)
        h = course - math.degrees(math.asin(across / stw))
        stw = vessel.target_speed(s, h)
    if stw <= abs(across):
        return h % 360.0, 0.0
    return h % 360.0, max(0.0, math.sqrt(stw ** 2 - across ** 2) + along)


def track_length_km(x_km, y_km) -> float:
    """Distance sailed along a track of points (km): the sum of the straight legs."""
    x, y = np.asarray(x_km, float), np.asarray(y_km, float)
    return float(np.hypot(np.diff(x), np.diff(y)).sum()) if x.size > 1 else 0.0
