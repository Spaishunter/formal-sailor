"""Two published sailing navigation methods, as comparison controllers for the
receding-horizon planner.

- ``IsochroneController``: weather routing by the isochrone method (Hagiwara 1989),
  the standard of commercial routing software, re-planned on every forecast issue.
  On the grid it is a time-dependent Dijkstra search: the cells popped in order of
  arrival time are the isochrones. It minimises the forecast sailing time to the
  next checkpoint and ignores the risk of loss.
- ``LineFollowingController``: the line-following controller of Jaulin and Le Bars
  (2013), widely used in robotic sailing. It follows the line between two
  waypoints, switches to close-hauled sailing with a hysteresis variable when the
  line points upwind, and tacks when it is more than ``r_km`` off the line. The
  waypoints come from the shortest path over water (geometry only, no weather),
  the usual setup where a path planner gives the line follower its lines.

Both read the vessel's polar through ``BatchSim`` (the planner's vectorised copy of
the engine physics), so they see the same boat as the planner.
"""

from __future__ import annotations

import heapq
import math

import numpy as np
import scipy.sparse as sp
from scipy.ndimage import distance_transform_edt
from scipy.sparse.csgraph import dijkstra

from simulator.engine.simulation import Simulation
from simulator.engine.batch import BatchSim
from ..planner.scenario import ResolvedScenario
from .runner import Context, Controller, State
from simulator.utils.angles import angle_diff
from simulator.utils.navigation import hold_into_wind

# 8 neighbours and the 8 knight moves: headings every 22.5 deg on average
MOVES = ((0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1),
         (1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))


# --- the grid graph --------------------------------------------------------------------
class Grid:
    """Moves between water cells of a resolved scenario. A move is allowed if a
    swath 0.4 cells wide along it stays in water (no cutting corners of land)."""

    def __init__(self, rs: ResolvedScenario, cell_km: float):
        self.rs, self.cell_km = rs, cell_km
        ny, nx = rs.index.shape
        iy, ix = rs.cells.T
        C, M = rs.n_cells, len(MOVES)
        self.nbr = np.full((C, M), -1, dtype=np.int64)
        self.heading = np.empty(M)          # compass deg of each move
        self.length_km = np.empty(M)
        s = np.linspace(0.0, 1.0, 21)
        for m, (dy, dx) in enumerate(MOVES):
            self.heading[m] = math.degrees(math.atan2(dx, dy)) % 360.0
            self.length_km[m] = cell_km * math.hypot(dy, dx)
            offs = {(int(np.floor(t * dy + 0.5 + ey)), int(np.floor(t * dx + 0.5 + ex)))
                    for t in s for ey in (-0.2, 0.2) for ex in (-0.2, 0.2)}
            ok = np.ones(C, dtype=bool)
            for oy, ox in offs:
                yy, xx = iy + oy, ix + ox
                inside = (yy >= 0) & (yy < ny) & (xx >= 0) & (xx < nx)
                j = np.where(inside, rs.index[np.clip(yy, 0, ny - 1), np.clip(xx, 0, nx - 1)], -1)
                ok &= j >= 0
            j = rs.index[np.clip(iy + dy, 0, ny - 1), np.clip(ix + dx, 0, nx - 1)]
            self.nbr[ok, m] = j[ok]

    def xy(self, env, c: int) -> tuple[float, float]:
        iy, ix = self.rs.cells[c]
        return float(env.x_km[ix]), float(env.y_km[iy])

    def clearance_km(self) -> np.ndarray:
        """float [C]: distance from each cell centre to the nearest land or off-map cell."""
        pad = np.pad(self.rs.water, 1, constant_values=False)
        d = distance_transform_edt(pad)[1:-1, 1:-1] * self.cell_km
        iy, ix = self.rs.cells.T
        return d[iy, ix]

    def shortest(self, src: int, targets: np.ndarray, clearance_km: float = 0.0) -> list[int]:
        """Cells of the shortest path over water from ``src`` to the nearest target.
        With ``clearance_km``, moves into cells closer than that to land or the map
        edge cost up to 20 times more, so the path keeps off coasts where it can."""
        rows = np.repeat(np.arange(self.nbr.shape[0]), self.nbr.shape[1])
        cols = self.nbr.reshape(-1)
        w = np.tile(self.length_km, self.nbr.shape[0])
        if clearance_km > 0:
            short = np.clip(1.0 - self.clearance_km() / clearance_km, 0.0, 1.0)
            w = w * (1.0 + 20.0 * short[np.maximum(cols, 0)])
        ok = cols >= 0
        g = sp.csr_matrix((w[ok], (rows[ok], cols[ok])), shape=(self.nbr.shape[0],) * 2)
        dist, pred = dijkstra(g, indices=src, return_predecessors=True)
        tg = np.flatnonzero(targets)
        if tg.size == 0 or not np.isfinite(dist[tg]).any():
            return []
        c = int(tg[np.argmin(dist[tg])])
        path = [c]
        while c != src:
            c = int(pred[c])
            path.append(c)
        return path[::-1]


def segment_clear(rs: ResolvedScenario, env, p, q, half_w: float) -> bool:
    """True if a corridor of half-width ``half_w`` (km) from p to q is all water
    and at least half a cell inside the map."""
    c, half = env.cell_km, env.half_extent_km
    d = np.hypot(q[0] - p[0], q[1] - p[1])
    if d == 0:
        return True
    ux, uy = (q[0] - p[0]) / d, (q[1] - p[1]) / d
    t = np.arange(0.0, d + 1e-9, c / 4)
    sides = np.linspace(-half_w, half_w, max(3, int(2 * half_w / (c / 4)) + 1))
    x = p[0] + t[:, None] * ux + sides[None, :] * uy
    y = p[1] + t[:, None] * uy - sides[None, :] * ux
    if (np.abs(x) > half - c / 2).any() or (np.abs(y) > half - c / 2).any():
        return False
    ix = np.clip(np.floor((x + half) / c).astype(int), 0, env.x_km.size - 1)
    iy = np.clip(np.floor((y + half) / c).astype(int), 0, env.y_km.size - 1)
    return bool(rs.water[iy, ix].all())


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


def _crab(sim: Simulation, course: float) -> float:
    """Heading whose speed through water plus the current makes good ``course``."""
    smp = sim.sample()
    stw = sim.vessel.target_speed(smp, course)
    if stw <= 0.1:
        return course
    r = math.radians(course)
    across = smp.current_u * math.cos(r) - smp.current_v * math.sin(r)   # + to the right
    return (course - math.degrees(math.asin(max(-1.0, min(1.0, across / stw))))) % 360.0


class IsochroneController(Controller):
    """Fastest route to the next checkpoint on the day's forecast (isochrone
    method), followed by pure pursuit ``lookahead`` cells ahead. Re-routes when a
    new forecast is issued, when a checkpoint is reached, and when the drone is
    more than ``off_route_cells`` from the route. Like routing software it keeps a
    safety distance from land: moves into cells closer than ``land_margin_cells``
    to land or the map edge take up to twice as long (cells next to land: 2x). It
    steers into the current (crab angle) to make good its course. Ignores the risk
    of damage; with ``gust_mps`` / ``wave_m`` it avoids cells over those forecast
    limits."""

    name = "isochrone"

    def __init__(self, lookahead: int = 2, off_route_cells: float = 3.0,
                 gust_mps: float | None = None, wave_m: float | None = None,
                 land_margin_cells: float = 1.5):
        self.lookahead, self.off, self.margin = lookahead, off_route_cells, land_margin_cells
        self.gust, self.wave = gust_mps, wave_m
        self._grid = None
        self.reset()

    def reset(self) -> None:
        self.route, self.times, self.pi, self.route_k, self.side = None, None, 0, -1, 0
        self._table_key = None
        self.action = ""

    def _ensure(self, ctx: Context, sim: Simulation):
        if self._grid is None or self._grid.rs is not ctx.rs:
            self._grid = Grid(ctx.rs, sim.env.cell_km)
            short = np.clip(1.0 - self._grid.clearance_km() / (self.margin * sim.env.cell_km), 0.0, 1.0)
            self._penalty = 1.0 + 3.0 * short if self.margin > 0 else None
        fc = ctx.forecast_env()
        if self._table_key is not ctx.issue:
            self._table = speed_table(fc, type(sim.vessel), self._grid, self.gust, self.wave)
            self._table_key = ctx.issue
        return fc

    def _route(self, ctx: Context, sim: Simulation, s: State) -> None:
        fc = self._ensure(ctx, sim)
        dt = float(fc.t_s[1] - fc.t_s[0]) if fc.t_s.size > 1 else 3600.0
        t0 = float((np.datetime64(sim.time, "ns") - fc.times[0]) / np.timedelta64(1, "s"))
        cells, times = isochrone_route(self._grid, self._table, dt, s.c, t0,
                                       ctx.rs.checkpoint_cells[s.k], penalty=self._penalty)
        self.route = np.array([self._grid.xy(sim.env, c) for c in cells]) if cells else None
        self.times = times
        self.pi, self.route_k = 0, s.k
        self.eta_h = (times[-1] - t0) / 3600.0 if cells else float("inf")

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        if s.k >= len(ctx.sc.checkpoints):
            hold_into_wind(sim)
            self.action = "done"
            return
        new_issue = self._table_key is not ctx.issue
        if s.c >= 0 and (new_issue or self.route is None or s.k != self.route_k):
            self._route(ctx, sim, s)
        tgt = None
        if self.route is not None:
            hi = min(len(self.route), self.pi + 20)
            d = np.hypot(self.route[self.pi:hi, 0] - sim.x_km, self.route[self.pi:hi, 1] - sim.y_km)
            self.pi += int(np.argmin(d))
            if d.min() > self.off * sim.env.cell_km and s.c >= 0:
                self._route(ctx, sim, s)
            if self.route is not None:   # farthest of the next route points in clear water
                pos, last = (sim.x_km, sim.y_km), len(self.route) - 1
                ahead = range(min(self.pi + self.lookahead, last), self.pi, -1)
                tgt = next((tuple(self.route[j]) for j in ahead
                            if segment_clear(ctx.rs, sim.env, pos, self.route[j], sim.env.cell_km / 2)),
                           tuple(self.route[min(self.pi + 1, last)]))
        if tgt is None:                       # no route: head for the checkpoint
            tgt = ctx.sc.checkpoints[s.k]
            self.action = "no route"
        else:
            self.action = f"route, ETA {self.eta_h:.0f} h"
        bearing = float(np.degrees(np.arctan2(tgt[0] - sim.x_km, tgt[1] - sim.y_km)) % 360.0)
        wind = sim.sample().wind_from_deg
        h = _crab(sim, bearing)
        close = sim.vessel.pointing_angle_deg + 5.0
        if angle_diff(h, wind) < close - 3.0:      # the wind differs from the forecast: beat
            look = 2 * sim.env.cell_km
            pos = (sim.x_km, sim.y_km)

            def clear(hd):
                r = math.radians(hd)
                end = (pos[0] + look * math.sin(r), pos[1] + look * math.cos(r))
                return segment_clear(ctx.rs, sim.env, pos, end, sim.env.cell_km / 4)

            tacks = {sd: (wind + sd * close) % 360.0 for sd in (1, -1)}
            if self.side not in tacks or not clear(tacks[self.side]):
                gain = {sd: math.cos(math.radians(tacks[sd] - bearing)) for sd in tacks}
                ok = [sd for sd in tacks if clear(tacks[sd])] or list(tacks)
                self.side = max(ok, key=gain.get)
            h = tacks[self.side]
            self.action += f", beating {'port' if self.side > 0 else 'stbd'}"
        else:
            self.side = 0
        sim.moored = False
        sim.vessel.set_control("heading", float(h))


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


class LineFollowingController(Controller):
    """Jaulin & Le Bars line following along waypoints of the shortest water path to
    the next checkpoint. The path is cut into straight lines whose corridor of
    half-width ``r_km`` (default: one cell) is all water. Close-hauled at
    ``pointing_angle_deg + zeta_margin_deg``. No weather, no damage handling."""

    name = "line-following"

    def __init__(self, r_km: float | None = None, zeta_margin_deg: float = 5.0,
                 gamma_inf_deg: float = 45.0):
        self.r, self.margin, self.gamma = r_km, zeta_margin_deg, gamma_inf_deg
        self._grid = None
        self.reset()

    def reset(self) -> None:
        self.wps, self.leg, self.leg_k, self.q = None, 0, -1, 1
        self.action = ""

    def _plan(self, ctx: Context, sim: Simulation, s: State) -> None:
        if self._grid is None or self._grid.rs is not ctx.rs:
            self._grid = Grid(ctx.rs, sim.env.cell_km)
        r = self.r or sim.env.cell_km
        cells = (self._grid.shortest(s.c, ctx.rs.checkpoint_cells[s.k], r + sim.env.cell_km)
                 if s.c >= 0 else [])
        pts = [(sim.x_km, sim.y_km)] + [self._grid.xy(sim.env, c) for c in cells[1:]]
        if len(pts) < 2:
            pts.append(tuple(ctx.sc.checkpoints[s.k]))
        wps, i = [pts[0]], 0                 # string pulling
        while i < len(pts) - 1:
            j = len(pts) - 1
            while j > i + 1 and not segment_clear(ctx.rs, sim.env, pts[i], pts[j], r):
                j -= 1
            wps.append(pts[j])
            i = j
        self.wps, self.leg, self.leg_k = np.array(wps), 0, s.k

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        if s.k >= len(ctx.sc.checkpoints):
            hold_into_wind(sim)
            self.action = "done"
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
            b = np.asarray(ctx.sc.checkpoints[s.k], float)
        r = self.r or sim.env.cell_km
        zeta = sim.vessel.pointing_angle_deg + self.margin
        h, self.q = line_following_heading(m, a, b, sim.sample().wind_from_deg, r, zeta, self.q,
                                           self.gamma)
        self.action = f"leg {self.leg + 1}/{len(self.wps) - 1} {h:.0f} deg"
        sim.moored = False
        sim.vessel.set_control("heading", float(h))
