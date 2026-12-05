"""The two simplest baselines of the proposal.

- ``WaypointPolicy`` (``waypoint``): straight to the next checkpoint, tacking by
  the best velocity made good (``utils.navigation.best_vmg_heading``).
- ``ThresholdPolicy`` (``threshold``): the same, but never on a heading whose
  cell one look-ahead away has expected gusts or waves over a limit (it heaves
  to if none is left); with a repairing base it sails there when damaged and
  stays until repaired. "Expected" is the forecast in force, or the simulated
  weather where a planner gives no forecast (``Context.weather_at``).

The first planner's return-home variants are children of these
(``planner.execute``).
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from simulator.engine.simulation import Simulation
from simulator.utils.angles import to_components
from simulator.utils.navigation import best_vmg_heading
from .base import Context, Policy, State, register


@register
class WaypointPolicy(Policy):
    name = "waypoint"

    def target(self, ctx: Context, sim: Simulation, s: State) -> tuple[float, float] | None:
        """Where to sail (km); None = nowhere (hold)."""
        if s.k >= ctx.n_cp:
            return None
        return ctx.checkpoints_xy[s.k]

    def allowed(self, ctx: Context, sim: Simulation, s: State) -> Callable[[float], bool] | None:
        """Which headings may be sailed; None = all."""
        return None

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        tgt = self.target(ctx, sim, s)
        h = None if tgt is None else best_vmg_heading(sim, tgt, self.allowed(ctx, sim, s))
        if h is None:
            self.hold(sim, "wait")
            return
        self.steer(sim, h, f"heading {h:.0f} deg")


@register
class ThresholdPolicy(WaypointPolicy):
    """Avoid headings whose cell one step ahead (``look_km``, default one cell)
    has expected gusts above ``gust_mps`` or waves above ``wave_m``; wait if none
    is left. With a repairing base, sail there when damaged and stay until
    repaired."""

    name = "threshold"

    def __init__(self, gust_mps: float = 18.0, wave_m: float = 4.0, look_km: float | None = None):
        self.gust, self.wave, self.look = gust_mps, wave_m, look_km

    def target(self, ctx, sim, s):
        if ctx.base_repair and sim.vessel.damage > 0:
            return ctx.base_xy(sim.env)
        return super().target(ctx, sim, s)

    def safe(self, ctx: Context, sim: Simulation, x_km: float, y_km: float) -> bool:
        """The expected weather at (x, y) is within the limits."""
        smp = ctx.weather_at(sim, x_km, y_km)
        wave = smp.wave_height if np.isfinite(smp.wave_height) else 0.0
        return bool(smp.wind_gusts <= self.gust and wave <= self.wave)

    def allowed(self, ctx, sim, s):
        look = self.look or sim.env.cell_km

        def ok(h: float) -> bool:
            dx, dy = to_components(h, look)
            return self.safe(ctx, sim, sim.x_km + dx, sim.y_km + dy)
        return ok

    def act(self, ctx, sim, s) -> None:
        if sim.in_base and sim.vessel.damage > 0:
            self.hold(sim, "repair")                   # being repaired
            return
        super().act(ctx, sim, s)
