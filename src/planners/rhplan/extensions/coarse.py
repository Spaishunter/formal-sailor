"""Coarse states after the executed part of a window (scenario key ``coarsen``).

From ``coarse_after_hours`` on, the open-water cells of a window MDP are lumped
into log-polar groups around the drone's cell that share one transition row
(``base.abstraction.build_window`` asks ``coarse_groups`` for them). The later
steps of a window are never executed, only valued: fewer rollouts, at the price
of a lumping error in the values.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

from simulator.utils.angles import bearing_deg
from ...utils.geometry import clearance_km
from ...planner.scenario import ResolvedScenario
from ..base.config import RHScenario


def coarse_groups(rs: ResolvedScenario, sc: RHScenario, origin: int, cx: np.ndarray,
                  cy: np.ndarray, cell_km: float) -> np.ndarray:
    """int [C]: the group of every MDP cell on the coarse steps of a window.

    Log-polar groups around the centre of cell ``origin``: ring i spans
    [r_s (1 + g)^i, r_s (1 + g)^(i+1)) with g = ``coarse_growth`` and
    r_s = 1.5 cell_km / g (where a group would be 1.5 cells wide), split into
    sectors about as wide as the ring is deep. A group is a connected piece
    (8-neighbours) of one ring sector, so an island never joins the water on
    both sides of it. Cells that stay fine keep their own index as their group
    (labels < C): within r_s of the origin, within ``coarse_keep_km`` of land,
    a non-MDP cell or the map edge, the base, checkpoint cells and the origin.
    Coarse groups get labels >= C."""
    C, g = rs.n_cells, sc.coarse_growth
    keep_km = 1.5 * cell_km if sc.coarse_keep_km is None else sc.coarse_keep_km
    iy, ix = rs.cells[:, 0], rs.cells[:, 1]
    # distance to the nearest cell outside the MDP; the padding is the map edge
    d_out = clearance_km(rs, cell_km)
    keep = d_out <= keep_km + 1e-9
    keep[[rs.base, origin]] = True
    for m_ in rs.checkpoint_cells:
        keep |= m_
    dx, dy = cx - cx[origin], cy - cy[origin]
    r = np.hypot(dx, dy)
    r_s = 1.5 * cell_km / g
    keep |= r < r_s
    ring = np.floor(np.log(np.maximum(r, r_s) / r_s) / np.log1p(g) + 1e-9).astype(int)
    n_sec = max(4, int(round(2 * np.pi * (1 + g / 2) / g)))
    sec = np.floor(bearing_deg(dx, dy) / 360.0 * n_sec).astype(int) % n_sec
    key = np.where(keep, -1, ring * n_sec + sec)
    img = np.full(rs.water.shape, -1)
    img[iy, ix] = key
    labels = np.arange(C)
    nxt = C
    for k in np.unique(key[key >= 0]):
        lab, n = ndimage.label(img == k, structure=np.ones((3, 3), dtype=bool))
        cl = lab[iy, ix]
        sel = cl > 0
        labels[sel] = nxt + cl[sel] - 1
        nxt += n
    return labels
