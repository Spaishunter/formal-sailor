"""Interpolation from scattered source nodes onto the map grid.

* Scalars: piecewise-linear (barycentric) interpolation on a Delaunay
  triangulation of the source nodes, in the map's projected km coordinates.
  This works for both the regular 1/12 deg marine grid and the reduced
  Gaussian IFS grid. A target whose triangle has a missing (NaN) vertex gets
  NaN; it is never averaged from fewer vertices.
* Directions: interpolated as vector components (magnitude-weighted
  north/east components), never as raw angles, so 350 deg and 10 deg give
  0 deg rather than 180 deg.
* Categorical fields (WMO weather code): nearest source node.
* ``fill_nearest`` fills remaining NaNs in allowed cells from the nearest valid
  cell of the same time step and reports exactly what it filled.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import Delaunay, cKDTree
from scipy.sparse import csr_matrix


class Interpolator:
    def __init__(self, src_xy: np.ndarray, dst_xy: np.ndarray):
        src_xy = np.asarray(src_xy, float)
        dst_xy = np.asarray(dst_xy, float)
        self.n_src, self.n_dst = len(src_xy), len(dst_xy)
        tri = Delaunay(src_xy)
        simplex = tri.find_simplex(dst_xy)
        # Targets outside the convex hull of the source nodes get NaN; callers
        # decide whether that is an error or a gap to fill.
        self.outside = simplex < 0
        simplex = np.where(self.outside, 0, simplex)
        T = tri.transform[simplex]  # [M, 3, 2]
        b = np.einsum("mij,mj->mi", T[:, :2], dst_xy - T[:, 2])
        weights = np.c_[b, 1.0 - b.sum(axis=1)]
        weights[np.abs(weights) < 1e-12] = 0.0
        weights[self.outside] = 0.0
        verts = tri.simplices[simplex]  # [M, 3]
        rows = np.repeat(np.arange(self.n_dst), 3)
        self.W = csr_matrix((weights.ravel(), (rows, verts.ravel())), shape=(self.n_dst, self.n_src))
        self.used = csr_matrix(((weights.ravel() != 0).astype(float), (rows, verts.ravel())),
                               shape=(self.n_dst, self.n_src))
        self.nearest = cKDTree(src_xy).query(dst_xy)[1]

    def scalar(self, values: np.ndarray) -> np.ndarray:
        """values [T, P] -> [T, M]; NaN where any contributing vertex is NaN."""
        v = np.asarray(values, float)
        missing = np.isnan(v)
        out = (self.W @ np.where(missing, 0.0, v).T).T
        bad = (self.used @ missing.T.astype(float)).T > 0
        out[bad] = np.nan
        out[:, self.outside] = np.nan
        return out

    def categorical(self, values: np.ndarray) -> np.ndarray:
        out = np.asarray(values, float)[:, self.nearest]
        out[:, self.outside] = np.nan
        return out

    def direction(self, deg: np.ndarray, magnitude: np.ndarray | None = None) -> np.ndarray:
        """Interpolate compass directions (deg clockwise from north) via components."""
        rad = np.deg2rad(np.asarray(deg, float))
        m = np.ones_like(rad) if magnitude is None else np.asarray(magnitude, float)
        # Calm (zero-magnitude) nodes carry no direction information.
        east = self.scalar(m * np.sin(rad))
        north = self.scalar(m * np.cos(rad))
        return components_to_direction(east, north)


def components_to_direction(east: np.ndarray, north: np.ndarray) -> np.ndarray:
    out = np.rad2deg(np.arctan2(east, north)) % 360.0
    return np.where(np.isnan(east) | np.isnan(north), np.nan, out)


def direction_to_uv(speed: np.ndarray, deg: np.ndarray, convention: str) -> tuple[np.ndarray, np.ndarray]:
    """Eastward (u) and northward (v) components of the motion.

    ``convention='from'`` (wind, waves): the angle is where the flow comes from,
    so the motion points the opposite way.
    """
    rad = np.deg2rad(deg)
    sign = -1.0 if convention == "from" else 1.0
    return sign * speed * np.sin(rad), sign * speed * np.cos(rad)


@dataclass
class FillReport:
    cells: int  # distinct cells filled at least once
    cell_steps: int  # (cell, time) values filled
    unfillable_cell_steps: int  # still NaN: no valid cell at that time step

    def as_dict(self) -> dict:
        return {"cells": self.cells, "cell_steps": self.cell_steps,
                "unfillable_cell_steps": self.unfillable_cell_steps}


def fill_nearest(field: np.ndarray, allowed: np.ndarray, xy: np.ndarray
                 ) -> tuple[np.ndarray, np.ndarray, FillReport]:
    """Fill NaNs in ``allowed`` cells from the nearest valid allowed cell.

    field: [T, N, N]; allowed: [N, N] bool; xy: [N*N, 2] cell coordinates.
    Returns (filled field, [N, N] mask of cells filled at least once, report).
    Cells outside ``allowed`` are left untouched.
    """
    out = np.array(field, float, copy=True)
    T = out.shape[0]
    flat = out.reshape(T, -1)
    allow = allowed.ravel()
    filled_any = np.zeros(allow.shape, bool)
    n_steps = n_unfillable = 0
    trees: dict[bytes, tuple[cKDTree, np.ndarray]] = {}
    for t in range(T):
        nan = np.isnan(flat[t])
        holes = nan & allow
        if not holes.any():
            continue
        valid = ~nan & allow
        if not valid.any():
            n_unfillable += int(holes.sum())
            continue
        key = valid.tobytes()
        if key not in trees:
            idx = np.flatnonzero(valid)
            trees[key] = (cKDTree(xy[idx]), idx)
        tree, idx = trees[key]
        hole_idx = np.flatnonzero(holes)
        donor = idx[tree.query(xy[hole_idx])[1]]
        flat[t, hole_idx] = flat[t, donor]
        filled_any[hole_idx] = True
        n_steps += len(hole_idx)
    report = FillReport(int(filled_any.sum()), n_steps, n_unfillable)
    return out, filled_any.reshape(allowed.shape), report
