"""Geometry over the water cells of a resolved scenario, shared by the policies
and the planners: water corridors, the routing grid, clearance from land, and
distances over water.
"""

from __future__ import annotations

import math

import numpy as np
import scipy.sparse as sp
from scipy.ndimage import distance_transform_edt
from scipy.sparse.csgraph import dijkstra

from simulator.utils.angles import bearing_deg
from ..planner.scenario import ResolvedScenario

# 8 neighbours and the 8 knight moves: headings every 22.5 deg on average
MOVES = ((0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1),
         (1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))


def corridor_clear(water: np.ndarray, env, p, q, half_w: float) -> bool:
    """True if a corridor of half-width ``half_w`` (km) from p to q (km) is all
    ``water`` and at least half a cell inside the map. Sampled every quarter cell
    along and across."""
    c, half, half_y = env.cell_km, env.half_extent_km, env.half_extent_y_km
    d = np.hypot(q[0] - p[0], q[1] - p[1])
    if d == 0:
        return True
    ux, uy = (q[0] - p[0]) / d, (q[1] - p[1]) / d
    t = np.arange(0.0, d + 1e-9, c / 4)
    sides = np.linspace(-half_w, half_w, max(3, int(2 * half_w / (c / 4)) + 1))
    x = p[0] + t[:, None] * ux + sides[None, :] * uy
    y = p[1] + t[:, None] * uy - sides[None, :] * ux
    if (np.abs(x) > half - c / 2).any() or (np.abs(y) > half_y - c / 2).any():
        return False
    ix = np.clip(np.floor((x + half) / c).astype(int), 0, env.x_km.size - 1)
    iy = np.clip(np.floor((y + half_y) / c).astype(int), 0, env.y_km.size - 1)
    return bool(water[iy, ix].all())


def clearance_km(rs: ResolvedScenario, cell_km: float) -> np.ndarray:
    """float [C]: distance from each MDP cell centre to the nearest cell outside
    the MDP (land, cells without marine data) or off the map."""
    d = distance_transform_edt(np.pad(rs.water, 1, constant_values=False))[1:-1, 1:-1] * cell_km
    iy, ix = rs.cells.T
    return d[iy, ix]


def water_distances(rs: ResolvedScenario, cell_km: float, cost: np.ndarray | None = None) -> np.ndarray:
    """float [m, C]: shortest distance over water (8-neighbour moves) from
    every MDP cell to the nearest cell of each checkpoint (inf if unreachable).
    ``cost`` (float [C], >= 1) multiplies the length of a move by the mean of its
    two cells' costs: a weighted distance (``RHSession.window_dist``)."""
    C = rs.n_cells
    iy, ix = rs.cells.T
    r, c, w = [], [], []
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        j = rs.index[np.clip(iy + dy, 0, rs.index.shape[0] - 1), np.clip(ix + dx, 0, rs.index.shape[1] - 1)]
        ok = (iy + dy < rs.index.shape[0]) & (ix + dx >= 0) & (ix + dx < rs.index.shape[1]) & (j >= 0)
        r.append(np.arange(C)[ok])
        c.append(j[ok])
        length = np.full(ok.sum(), cell_km * np.hypot(dy, dx))
        if cost is not None:
            length = length * 0.5 * (cost[np.arange(C)[ok]] + cost[j[ok]])
        w.append(length)
    g = sp.coo_matrix((np.concatenate(w), (np.concatenate(r), np.concatenate(c))), shape=(C, C)).tocsr()
    out = np.empty((len(rs.checkpoint_cells), C))
    for i, m in enumerate(rs.checkpoint_cells):
        out[i] = dijkstra(g, directed=False, indices=np.flatnonzero(m), min_only=True)
    return out


class Grid:
    """Moves (``MOVES``) between water cells of a resolved scenario. A move is
    allowed if a swath 0.4 cells wide along it stays in water (no cutting corners
    of land)."""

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
            self.heading[m] = bearing_deg(dx, dy)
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
        return clearance_km(self.rs, self.cell_km)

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
