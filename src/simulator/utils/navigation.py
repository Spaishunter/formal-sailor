"""Steering helpers that controllers share: they act on a running ``Simulation``."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from .angles import to_components

if TYPE_CHECKING:
    from ..engine.simulation import Simulation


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
