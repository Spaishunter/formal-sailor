"""Two published sailing navigation methods, as baseline policies.

- ``RouteFollowingPolicy``: the parent of the weather routers. A child gives a
  route to the next checkpoint (``route``); this class sails it: pure pursuit
  ``lookahead`` route points ahead, crab angle into the current, beating when
  the wind differs from the forecast so the course cannot be sailed. It
  re-routes on each new forecast issue, at each checkpoint, and when the drone
  is more than ``off_route_cells`` from the route.
- ``IsochronePolicy`` (``isochrone``): weather routing by the isochrone method
  (Hagiwara 1989), the standard of commercial routing software. On the grid it
  is a time-dependent Dijkstra search: the cells popped in order of arrival
  time are the isochrones. It minimises the forecast sailing time to the next
  checkpoint and ignores the risk of loss.
- ``LineFollowingPolicy`` (``line-following``): the line-following controller
  of Jaulin and Le Bars (2013), widely used in robotic sailing. It follows the
  line between two waypoints, switches to close-hauled sailing with a
  hysteresis variable when the line points upwind, and tacks when it is more
  than ``r_km`` off the line. The waypoints come from the shortest path over
  water (geometry only, no weather), the usual setup where a path planner
  gives the line follower its lines.

Both read the vessel's polar through ``BatchSim`` (the planner's vectorised copy
of the engine physics), so they see the same boat as the planner. The
third-party routers (``baselines.external``, ``baselines.opencpn``) are
children of ``RouteFollowingPolicy``.
"""

from __future__ import annotations

import heapq
import math

import numpy as np

from simulator.engine.batch import BatchSim
from simulator.engine.simulation import Simulation
from simulator.utils.angles import angle_diff
from simulator.utils.navigation import crab_heading
from .base import Context, State, register
from .course import CoursePolicy
from ..utils.geometry import MOVES, Grid, corridor_clear  # noqa: F401  (MOVES, Grid: part of the API)


# --- isochrone weather routing -------------------------------------------------------
def speed_table(fc_env, vessel_cls, grid: Grid, gust_mps: float | None = None,
                wave_m: float | None = None) -> np.ndarray:
    """float32 [T, M, C]: speed over ground (m/s) along move m from cell c at forecast
    time step T: boat speed with the bow on the move's direction, plus the current
    along it (the cross-current is neglected). 0 where the move cannot be sailed
    (no-go cone, or over the optional gust and wave limits)."""
    rs = grid.rs
    iy, ix = rs.cells.T
    bs = BatchSim(fc_env, vessel_cls, rs.water)
    T, (C, M) = fc_env.t_s.size, grid.nbr.shape
    out = np.zeros((T, M, C), dtype=np.float32)
    for k, t in enumerate(fc_env.t_s):
        s = bs._sample(np.full(C, t), iy, ix)
        for m, h in enumerate(grid.heading):
            r = np.radians(h)
            stw = bs._target_speed(s, h, np.zeros(C))
            sog = stw + s["current_u"] * np.sin(r) + s["current_v"] * np.cos(r)
            sog = np.where(stw > 0, sog, 0.0)
            if gust_mps is not None:
                sog = np.where(s["wind_gusts"] > gust_mps, 0.0, sog)
            if wave_m is not None:
                sog = np.where(np.nan_to_num(s["wave_height"]) > wave_m, 0.0, sog)
            out[k, m] = np.maximum(sog, 0.0)
    return out


def isochrone_route(grid: Grid, table: np.ndarray, dt_s: float, src: int, t0_s: float,
                    targets: np.ndarray, min_sog: float = 0.05, penalty: np.ndarray | None = None):
    """Earliest-arrival search from cell ``src`` at forecast time ``t0_s`` (s after
    the forecast's first step) to the nearest cell of ``targets``. Speeds past the
    end of the forecast stay at its last step. ``penalty`` [C] multiplies the time
    of every move into a cell (a land margin). Returns (cells, arrival times in s)
    or ([], []) if no target can be reached."""
    C, M = grid.nbr.shape[0], grid.nbr.shape[1]
    T = table.shape[0]
    best = np.full(C, np.inf)
    pred = np.full(C, -1, dtype=np.int64)
    best[src] = t0_s
    heap = [(t0_s, src)]
    done = np.zeros(C, dtype=bool)
    length_m = grid.length_km * 1000.0
    while heap:
        t, c = heapq.heappop(heap)
        if done[c]:
            continue
        done[c] = True
        if targets[c]:
            path, times = [c], [t]
            while pred[path[-1]] >= 0:
                path.append(int(pred[path[-1]]))
                times.append(best[path[-1]])
            return path[::-1], times[::-1]
        k = min(max(int(t // dt_s), 0), T - 1)
        sog = table[k, :, c]
        dur = np.where(sog > min_sog, length_m / np.maximum(sog, min_sog), np.inf)
        if penalty is not None:
            dur = dur * penalty[np.maximum(grid.nbr[c], 0)]
        arrive = t + dur
        for m in range(M):
            j = grid.nbr[c, m]
            if j >= 0 and arrive[m] < best[j]:
                best[j], pred[j] = arrive[m], c
                heapq.heappush(heap, (arrive[m], int(j)))
    return [], []


class RouteFollowingPolicy(CoursePolicy):
    """Parent of the weather routers: sails the route a child computes (see the
    module). A child implements ``route`` and may keep its own per-issue state."""

    def __init__(self, lookahead: int = 2, off_route_cells: float = 3.0):
        super().__init__(tack_margin_deg=5.0)
        self.lookahead, self.off = lookahead, off_route_cells
        self.reset()

    def reset(self) -> None:
        self.route, self.times, self.pi, self.route_k, self.side = None, None, 0, -1, 0
        self.eta_h = float("inf")
        self._route_issue = None          # the forecast the route was made on
        self.action = ""

    def plan_route(self, ctx: Context, sim: Simulation, s: State):
        """(points [N, 2] km from the drone to the checkpoint, or None if there is
        no route; arrival times at the points in s, on the child's clock; ETA in
        hours) on the day's forecast."""
        raise NotImplementedError

    def _reroute(self, ctx: Context, sim: Simulation, s: State) -> None:
        self.route, self.times, self.eta_h = self.plan_route(ctx, sim, s)
        self.pi, self.route_k = 0, s.k
        self._route_issue = ctx.issue

    def _clear(self, ctx: Context, sim: Simulation, h: float) -> bool:
        c = sim.env.cell_km
        return self.heading_clear(ctx, sim, h, 2 * c, c / 4)

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        if self.finished(ctx, sim, s):
            return
        new_issue = self._route_issue is not ctx.issue
        if s.c >= 0 and (new_issue or self.route is None or s.k != self.route_k):
            self._reroute(ctx, sim, s)
        tgt = None
        if self.route is not None:
            hi = min(len(self.route), self.pi + 20)
            d = np.hypot(self.route[self.pi:hi, 0] - sim.x_km, self.route[self.pi:hi, 1] - sim.y_km)
            self.pi += int(np.argmin(d))
            if d.min() > self.off * sim.env.cell_km and s.c >= 0:
                self._reroute(ctx, sim, s)
            if self.route is not None:   # farthest of the next route points in clear water
                pos, last = (sim.x_km, sim.y_km), len(self.route) - 1
                ahead = range(min(self.pi + self.lookahead, last), self.pi, -1)
                tgt = next((tuple(self.route[j]) for j in ahead
                            if corridor_clear(ctx.rs.water, sim.env, pos, self.route[j], sim.env.cell_km / 2)),
                           tuple(self.route[min(self.pi + 1, last)]))
        if tgt is None:                       # no route: head for the checkpoint
            tgt = ctx.checkpoints_xy[s.k]
            action = "no route"
        else:
            action = f"route, ETA {self.eta_h:.0f} h"
        bearing = self.bearing_to(sim, tgt)
        wind = sim.sample().wind_from_deg
        h = crab_heading(sim.vessel, sim.sample(), bearing)[0]
        if angle_diff(h, wind) < self.close_hauled_deg(sim) - 3.0:   # the wind differs from the forecast: beat
            tacks = self.tacks(sim, wind)
            if self.side not in tacks or not self._clear(ctx, sim, tacks[self.side]):
                gain = {sd: math.cos(math.radians(tacks[sd] - bearing)) for sd in tacks}
                ok = [sd for sd in tacks if self._clear(ctx, sim, tacks[sd])] or list(tacks)
                self.side = max(ok, key=gain.get)
            h = tacks[self.side]
            action += f", beating {'port' if self.side > 0 else 'stbd'}"
        else:
            self.side = 0
        self.steer(sim, h, action)


@register
class IsochronePolicy(RouteFollowingPolicy):
    """Fastest route to the next checkpoint on the day's forecast (isochrone
    method), sailed as ``RouteFollowingPolicy`` does. Like routing software it
    keeps a safety distance from land: moves into cells closer than
    ``land_margin_cells`` to land or the map edge take up to four times as long
    (cells next to land the most). Ignores the risk of damage; with ``gust_mps``
    / ``wave_m`` it avoids cells over those forecast limits."""

    name = "isochrone"

    def __init__(self, lookahead: int = 2, off_route_cells: float = 3.0,
                 gust_mps: float | None = None, wave_m: float | None = None,
                 land_margin_cells: float = 1.5):
        self.land_margin = land_margin_cells
        self.gust, self.wave = gust_mps, wave_m
        self._penalty = None
        super().__init__(lookahead, off_route_cells)

    def reset(self) -> None:
        super().reset()
        self._table_key = None

    def _ensure(self, ctx: Context, sim: Simulation):
        if self._grid is None or self._grid.rs is not ctx.rs:
            grid = self.grid(ctx, sim)
            short = np.clip(1.0 - grid.clearance_km() / (self.land_margin * sim.env.cell_km), 0.0, 1.0)
            self._penalty = 1.0 + 3.0 * short if self.land_margin > 0 else None
        fc = ctx.forecast_env()
        if self._table_key is not ctx.issue:
            self._table = speed_table(fc, type(sim.vessel), self._grid, self.gust, self.wave)
            self._table_key = ctx.issue
        return fc

    def plan_route(self, ctx, sim, s):
        fc = self._ensure(ctx, sim)
        dt = float(fc.t_s[1] - fc.t_s[0]) if fc.t_s.size > 1 else 3600.0
        t0 = float((np.datetime64(sim.time, "ns") - fc.times[0]) / np.timedelta64(1, "s"))
        cells, times = isochrone_route(self._grid, self._table, dt, s.c, t0,
                                       ctx.rs.checkpoint_cells[s.k], penalty=self._penalty)
        if not cells:
            return None, times, float("inf")
        pts = np.array([self._grid.xy(sim.env, c) for c in cells])
        return pts, times, (times[-1] - t0) / 3600.0


# --- Jaulin & Le Bars line following -------------------------------------------------
def line_following_heading(m, a, b, wind_from_deg: float, r: float, zeta_deg: float,
                           q: int, gamma_inf_deg: float = 45.0) -> tuple[float, int]:
    """The control law of Jaulin & Le Bars (2013) for the heading. ``m`` the
    position, the line from ``a`` to ``b`` (km, x east, y north), ``r`` the cutoff
    distance, ``zeta`` the close-hauled angle, ``q`` the hysteresis variable (+-1).
    Returns (compass heading, q). Angles inside are mathematical (from east,
    anticlockwise), as in the paper."""
    a, b, m = np.asarray(a, float), np.asarray(b, float), np.asarray(m, float)
    u = (b - a) / np.linalg.norm(b - a)
    e = u[0] * (m[1] - a[1]) - u[1] * (m[0] - a[0])       # det(u, m - a): + left of the line
    if abs(e) > r:
        q = 1 if e > 0 else -1
    phi = math.atan2(u[1], u[0])
    theta_star = phi - 2.0 * math.radians(gamma_inf_deg) / math.pi * math.atan(e / r)
    psi = math.radians(90.0 - (wind_from_deg + 180.0))    # direction the wind blows to
    zeta = math.radians(zeta_deg)
    if (math.cos(psi - theta_star) + math.cos(zeta) < 0
            or (abs(e) < r and math.cos(psi - phi) + math.cos(zeta) < 0)):
        theta = math.pi + psi - q * zeta                   # close-hauled
    else:
        theta = theta_star
    return (90.0 - math.degrees(theta)) % 360.0, q


@register
class LineFollowingPolicy(CoursePolicy):
    """Jaulin & Le Bars line following along waypoints of the shortest water path to
    the next checkpoint. The path is cut into straight lines whose corridor of
    half-width ``r_km`` (default: one cell) is all water. Close-hauled at
    ``pointing_angle_deg + zeta_margin_deg``. No weather, no damage handling."""

    name = "line-following"

    def __init__(self, r_km: float | None = None, zeta_margin_deg: float = 5.0,
                 gamma_inf_deg: float = 45.0):
        super().__init__(tack_margin_deg=zeta_margin_deg)
        self.r, self.gamma = r_km, gamma_inf_deg
        self.reset()

    def reset(self) -> None:
        self.wps, self.leg, self.leg_k, self.q = None, 0, -1, 1
        self.action = ""

    def _plan(self, ctx: Context, sim: Simulation, s: State) -> None:
        grid = self.grid(ctx, sim)
        r = self.r or sim.env.cell_km
        cells = (grid.shortest(s.c, ctx.rs.checkpoint_cells[s.k], r + sim.env.cell_km)
                 if s.c >= 0 else [])
        pts = [(sim.x_km, sim.y_km)] + [grid.xy(sim.env, c) for c in cells[1:]]
        if len(pts) < 2:
            pts.append(tuple(ctx.checkpoints_xy[s.k]))
        wps, i = [pts[0]], 0                 # string pulling
        while i < len(pts) - 1:
            j = len(pts) - 1
            while j > i + 1 and not corridor_clear(ctx.rs.water, sim.env, pts[i], pts[j], r):
                j -= 1
            wps.append(pts[j])
            i = j
        self.wps, self.leg, self.leg_k = np.array(wps), 0, s.k

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        if self.finished(ctx, sim, s):
            return
        if self.wps is None or s.k != self.leg_k:
            self._plan(ctx, sim, s)
        m = np.array([sim.x_km, sim.y_km])
        while self.leg < len(self.wps) - 2:  # next leg once past the perpendicular through b
            a, b = self.wps[self.leg], self.wps[self.leg + 1]
            if np.dot(b - a, b - m) < 0 or np.hypot(*(b - m)) < sim.env.cell_km / 2:
                self.leg += 1
            else:
                break
        a, b = self.wps[self.leg], self.wps[self.leg + 1]
        if np.dot(b - a, b - m) < 0 and s.c >= 0:     # overshot the last waypoint: new lines
            self._plan(ctx, sim, s)
            a, b = self.wps[self.leg], self.wps[self.leg + 1]
        if np.allclose(a, b):
            b = np.asarray(ctx.checkpoints_xy[s.k], float)
        r = self.r or sim.env.cell_km
        h, self.q = line_following_heading(m, a, b, sim.sample().wind_from_deg, r,
                                           self.close_hauled_deg(sim), self.q, self.gamma)
        self.steer(sim, h, f"leg {self.leg + 1}/{len(self.wps) - 1} {h:.0f} deg")
