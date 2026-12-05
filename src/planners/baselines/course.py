"""Policies that steer their own course to the next checkpoint.

- ``CoursePolicy``: the parent. It knows the close-hauled angle
  (``pointing_angle_deg + tack_margin_deg``), the two close-hauled headings, and
  whether a heading is clear of land and the map edge for a look-ahead
  distance; ``grid`` gives the routing grid of the scenario (built once).
- ``NaivePolicy`` (``naive``): the naive sailor. Straight at the next
  checkpoint; if that lies in the no-go cone, close-hauled on one tack, tacking
  every ``tack_hours``. Looking ``look_km`` ahead (default two cells): if land
  or the map edge is that close, it tacks early when beating, otherwise it
  turns to the nearest clear heading that can be sailed. It ignores the
  weather risk; no forecast, no damage handling.

The route followers (``baselines.routing``) are children of ``CoursePolicy`` too.
"""

from __future__ import annotations

import math

from simulator.engine.simulation import Simulation
from simulator.utils.angles import angle_diff, bearing_deg
from .base import Context, Policy, State, register
from ..utils.geometry import Grid, corridor_clear


class CoursePolicy(Policy):
    """Parent of the policies that steer a course of their own (see the module)."""

    def __init__(self, tack_margin_deg: float = 5.0):
        self.margin = tack_margin_deg
        self._grid: Grid | None = None

    def close_hauled_deg(self, sim: Simulation) -> float:
        """Angle off the wind sailed when beating."""
        return sim.vessel.pointing_angle_deg + self.margin

    def tacks(self, sim: Simulation, wind_from_deg: float) -> dict[int, float]:
        """The two close-hauled headings: +1 = wind on port, -1 = starboard."""
        close = self.close_hauled_deg(sim)
        return {sd: (wind_from_deg + sd * close) % 360.0 for sd in (1, -1)}

    def heading_clear(self, ctx: Context, sim: Simulation, h: float, look_km: float,
                      half_w: float, skip_km: float = 0.0) -> bool:
        """No land or map edge in a corridor of half-width ``half_w`` along heading
        ``h`` from ``skip_km`` to ``look_km`` ahead of the drone."""
        r = math.radians(h)
        fx, fy = math.sin(r), math.cos(r)
        p = (sim.x_km + skip_km * fx, sim.y_km + skip_km * fy)
        q = (sim.x_km + look_km * fx, sim.y_km + look_km * fy)
        return corridor_clear(ctx.rs.water, sim.env, p, q, half_w)

    def bearing_to(self, sim: Simulation, xy) -> float:
        return float(bearing_deg(xy[0] - sim.x_km, xy[1] - sim.y_km))

    def grid(self, ctx: Context, sim: Simulation) -> Grid:
        """The routing grid of the scenario (built once per scenario)."""
        if self._grid is None or self._grid.rs is not ctx.rs:
            self._grid = Grid(ctx.rs, sim.env.cell_km)
        return self._grid


@register
class NaivePolicy(CoursePolicy):
    """The naive sailor (see the module)."""

    name = "naive"

    def __init__(self, tack_hours: float = 2.0, look_km: float | None = None,
                 tack_margin_deg: float = 5.0):
        super().__init__(tack_margin_deg)
        self.tack_hours, self.look = tack_hours, look_km
        self.reset()

    def reset(self) -> None:
        self.side = 0              # +1: wind on port (heading = wind + angle), -1: starboard
        self.last_tack_s = None
        self.action = ""

    def _clear(self, ctx: Context, sim: Simulation, h: float, look: float) -> bool:
        """A corridor half a cell wide on each side (a single line would let it
        graze a coast), from a quarter cell ahead."""
        c = sim.env.cell_km
        return self.heading_clear(ctx, sim, h, look, c / 2, skip_km=c / 4)

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        if self.finished(ctx, sim, s):
            return
        bearing = self.bearing_to(sim, ctx.checkpoints_xy[s.k])
        wind = sim.sample().wind_from_deg
        close = self.close_hauled_deg(sim)
        look = self.look or 2 * sim.env.cell_km
        if angle_diff(bearing, wind) < close:            # upwind: beat
            tacks = self.tacks(sim, wind)
            if self.side == 0:   # start on the tack that points closer to the checkpoint
                self.side = 1 if angle_diff(tacks[1], bearing) <= angle_diff(tacks[-1], bearing) else -1
                self.last_tack_s = sim.t_s
            due = sim.t_s - self.last_tack_s >= self.tack_hours * 3600.0
            h = tacks[self.side]
            if due or not self._clear(ctx, sim, h, look):
                other = tacks[-self.side]
                if due or self._clear(ctx, sim, other, look):
                    self.side, h, self.last_tack_s = -self.side, other, sim.t_s
            action = f"tack {'port' if self.side > 0 else 'stbd'} {h:.0f} deg"
        else:
            self.side, h = 0, bearing
            action = f"direct {h:.0f} deg"
        if not self._clear(ctx, sim, h, look):     # land or the edge ahead: nearest clear heading
            for dev in range(10, 190, 10):
                cands = [(h + sgn * dev) % 360.0 for sgn in (1, -1)]
                cands = [c for c in cands if angle_diff(c, wind) >= close and self._clear(ctx, sim, c, look)]
                if cands:
                    h = min(cands, key=lambda c: angle_diff(c, bearing))
                    action = f"avoid land {h:.0f} deg"
                    break
        self.steer(sim, h, action)
