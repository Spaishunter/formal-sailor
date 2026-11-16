"""The time-varying MDP of one planning window, built from one forecast.

States (t, k, d, c): step t of the window, checkpoints visited k, damage level
d, water cell c; plus *lost* and *done*. Actions: K compass headings and wait.
The transition P_t(c', d', visited | c, d, a) is estimated by rollouts of the
batch simulator (``planner.batch.BatchSim``, the engine's physics) on the
forecast, starting at step t:

- motion: ``samples_side`` x ``samples_side`` start points spread evenly over
  the cell, each run for one step Delta with the heading held (or waiting).
  The physics is deterministic given the weather, so the start points are the
  only source of spread. A run that leaves the map or enters a non-water cell
  is lost;
- damage: instead of rolling dice, each run integrates the hazard rate along
  its path (``BatchSim.run(roll_damage=False)``). The number of damage events
  is Poisson with that mean, so P(d' = d + n) and P(lost) are exact given the
  path. Sampling would miss loss probabilities of 1e-4..1e-3, which is
  exactly the scale the bound delta is about. Approximation: within one step
  the speed does not drop after a damage event;
- checkpoints: every cell a run passes through is recorded as a bit mask of
  checkpoints (``cell_bits``), so a checkpoint counts when the drone passes it,
  not only when it is there at a step boundary. Within one step the order of
  visits is not kept (two checkpoints passed in the wrong order in the same
  step both count);
- harbour: with ``base_repair`` the base cell moors and repairs (as in the
  engine): a run that ends there has d' = 0, unless it was destroyed before.

Storage: per step t one CSR matrix, rows ``(a * D + d) * C + c``, columns
``(mask * D + d') * C + c'`` and a last column for *lost*. Rows sum to 1 (up to
dropped entries < 1e-15). ``T0`` is the same model with no background hazard
(lambda_0 = 0), for the almost-sure comparison; its zero pattern is exact,
because the Poisson weights are computed, not sampled.
"""

from __future__ import annotations

import ast
import time
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
import xarray as xr

from ..engine import VESSELS
from ..engine.environment import Environment
from ..engine.vessel import Vessel
from ..planner.batch import ALIVE, BatchSim
from ..planner.scenario import ResolvedScenario
from .config import RHScenario


def n_damage_levels(vessel: type[Vessel]) -> int:
    """Non-lost damage levels: events before the vessel is lost."""
    return max(1, int(round(1.0 / vessel.damage_per_event)))


def checkpoint_bits(rs: ResolvedScenario) -> np.ndarray:
    """int [y, x]: bit i set in the cells of checkpoint i."""
    bits = np.zeros(rs.water.shape, dtype=np.int64)
    for i, m in enumerate(rs.checkpoint_cells):
        iy, ix = rs.cells[m].T
        bits[iy, ix] |= 1 << i
    return bits


@dataclass
class WindowModel:
    issue: str
    step_hours: int
    n_cells: int
    n_damage: int
    n_cp: int
    base: int                      # MDP cell of the harbour, -1 without repair
    headings_deg: np.ndarray
    T: list[sp.csr_matrix]         # per step
    T0: list[sp.csr_matrix] | None = None
    meta: dict = field(default_factory=dict)

    @property
    def horizon(self) -> int:
        return len(self.T)

    @property
    def n_actions(self) -> int:
        return len(self.headings_deg) + 1          # headings, then wait

    @property
    def wait(self) -> int:
        return len(self.headings_deg)

    @property
    def n_mask(self) -> int:
        return 1 << self.n_cp

    @property
    def lost_col(self) -> int:
        return self.n_mask * self.n_damage * self.n_cells

    def row(self, a: int, d: int, c: int) -> int:
        return (a * self.n_damage + d) * self.n_cells + c

    def outcome(self, col: int) -> tuple[int, int, int] | None:
        """(mask, d', c') of a column, None for lost."""
        if col == self.lost_col:
            return None
        C, D = self.n_cells, self.n_damage
        return col // (D * C), (col // C) % D, col % C

    def save(self, path) -> None:
        arrays = dict(issue=np.array(self.issue), step_hours=self.step_hours, n_cells=self.n_cells,
                      n_damage=self.n_damage, n_cp=self.n_cp, base=self.base,
                      headings_deg=self.headings_deg, meta=np.array(repr(self.meta)),
                      horizon=self.horizon, has_T0=self.T0 is not None)
        for name, mats in (("T", self.T), ("Z", self.T0 or [])):
            for t, m in enumerate(mats):
                arrays.update({f"{name}{t}_data": m.data.astype(np.float64),
                               f"{name}{t}_indices": m.indices, f"{name}{t}_indptr": m.indptr,
                               f"{name}{t}_shape": np.array(m.shape)})
        np.savez_compressed(path, **arrays)

    @classmethod
    def load(cls, path) -> WindowModel:
        z = np.load(path, allow_pickle=False)
        H = int(z["horizon"])

        def mats(name):
            return [sp.csr_matrix((z[f"{name}{t}_data"], z[f"{name}{t}_indices"],
                                   z[f"{name}{t}_indptr"]), shape=tuple(z[f"{name}{t}_shape"]))
                    for t in range(H)]
        return cls(str(z["issue"]), int(z["step_hours"]), int(z["n_cells"]), int(z["n_damage"]),
                   int(z["n_cp"]), int(z["base"]), z["headings_deg"], mats("T"),
                   mats("Z") if bool(z["has_T0"]) else None, ast.literal_eval(str(z["meta"])))


class _Slice:
    """One step's rows of a batched ``BatchResult``."""

    def __init__(self, res, sl):
        self._r, self._s = res, sl

    def __getattr__(self, name):
        v = getattr(self._r, name)
        return v[self._s] if isinstance(v, np.ndarray) else v


def _poisson(n: int, lam: np.ndarray) -> np.ndarray:
    from math import factorial
    return np.exp(-lam) * lam ** n / factorial(n)


def build_window(forecast: xr.Dataset, rs: ResolvedScenario, sc: RHScenario,
                 vessel: type[Vessel] | None = None, with_zero: bool = True,
                 horizon: int | None = None, log=None, device: str = "numpy",
                 gpu_chunk: int = 3_000_000) -> WindowModel:
    """The window MDP from a forecast dataset whose first time step is the
    issue time. ``horizon`` defaults to the scenario's window.

    ``device``: ``numpy`` (``BatchSim``, one step of the window at a time) or a
    PyTorch device (``auto``, ``mps``, ``cuda``, ``cpu``: ``TorchBatchSim``,
    the steps of the window batched together, up to ``gpu_chunk`` rollouts
    per call)."""
    t_start = time.time()
    vessel = vessel or VESSELS[sc.vessel]
    env = Environment(forecast)
    H = horizon or sc.window_steps
    C, K = rs.n_cells, sc.n_headings
    A, D, m = K + 1, n_damage_levels(vessel), len(rs.checkpoint_cells)
    base = rs.base if sc.base_repair else -1
    base_cell = rs.base_cell if sc.base_repair else None
    if device == "numpy":
        sim = BatchSim(env, vessel, rs.water, base_cell, sc.est_dt_s)
    else:
        from ..planner.batch_torch import TorchBatchSim
        sim = TorchBatchSim(env, vessel, rs.water, base_cell, sc.est_dt_s, device=device)
    bits = checkpoint_bits(rs)
    s = sc.samples_side
    margin = env.cell_km / 2 if sc.edge_margin_km is None else sc.edge_margin_km
    off = ((np.arange(s) + 0.5) / s - 0.5) * env.cell_km
    ox, oy = (a.ravel() for a in np.meshgrid(off, off))
    S = ox.size
    cx, cy = env.x_km[rs.cells[:, 1]], env.y_km[rs.cells[:, 0]]
    heading = np.append(sc.headings_deg, np.nan)
    step_s = sc.step_hours * 3600.0
    n_rows, n_cols = A * D * C, (1 << m) * D * C + 1
    lost_col = n_cols - 1
    # particle enumeration for one step: (a, d, c, sample)
    idx = np.arange(n_rows * S)
    row = idx // S
    j = idx % S
    c0 = row % C
    d0 = (row // C) % D
    a0 = row // (C * D)
    T, T0 = [], []
    geo_lost = np.zeros(H)
    mean_haz = np.zeros(H)
    def rollouts(t_lo: int, t_hi: int):
        nt = t_hi - t_lo
        tt = np.repeat(np.arange(t_lo, t_hi), idx.size)
        return sim.run(tt * step_s, np.tile(cx[c0] + ox[j], nt), np.tile(cy[c0] + oy[j], nt),
                       np.tile(heading[a0], nt), np.tile(d0 * vessel.damage_per_event, nt),
                       step_s, None, roll_damage=False, cell_bits=bits, edge_margin_km=margin)

    per_call = 1 if device == "numpy" else max(1, gpu_chunk // idx.size)
    batch, b_lo = None, 0
    for t in range(H):
        if batch is None or t >= b_lo + per_call:
            b_lo = t
            batch = rollouts(t, min(H, t + per_call))
        sl = slice((t - b_lo) * idx.size, (t - b_lo + 1) * idx.size)
        res = _Slice(batch, sl)
        c_end = np.where(res.status == ALIVE, rs.index[res.iy, res.ix], -1)
        alive = c_end >= 0
        geo_lost[t] = 1 - alive.mean()
        mean_haz[t] = res.hazard_int.mean()
        repaired = alive & (c_end == base)
        for lam, out in ((res.hazard_int, T), (res.weather_hazard_int, T0 if with_zero else None)):
            if out is None:
                continue
            rows, cols, vals = [row[~alive]], [np.full((~alive).sum(), lost_col)], [np.ones((~alive).sum())]
            for n in range(D):
                ok = alive & (d0 + n < D)
                p = _poisson(n, lam[ok])
                keep = p > 1e-15
                dn = np.where(repaired[ok], 0, d0[ok] + n)
                col = (res.bits[ok] * D + dn) * C + c_end[ok]
                rows.append(row[ok][keep])
                cols.append(col[keep])
                vals.append(p[keep])
            # destroyed by damage: the Poisson tail
            ok = alive
            tail = 1.0 - sum(_poisson(n, lam[ok]) * (d0[ok] + n < D) for n in range(D))
            keep = tail > 1e-15
            rows.append(row[ok][keep])
            cols.append(np.full(keep.sum(), lost_col))
            vals.append(tail[keep])
            M = sp.coo_matrix((np.concatenate(vals) / S, (np.concatenate(rows), np.concatenate(cols))),
                              shape=(n_rows, n_cols)).tocsr()
            M.sum_duplicates()
            out.append(M)
    meta = dict(vessel=vessel.__name__, lambda0=vessel.damage_base_per_h, edge_margin_km=margin,
                device=str(getattr(sim, "device", "numpy")),
                samples=S, est_dt_s=sc.est_dt_s, window_steps=H,
                geometric_loss=np.round(geo_lost, 6).tolist(),
                mean_events=np.round(mean_haz, 8).tolist(),
                forecast=forecast.attrs.get("forecast_kind", ""),
                seconds=round(time.time() - t_start, 2))
    if log:
        log(f"  window {forecast.attrs.get('forecast_issue', '')}: {H} steps x {n_rows * S:,} "
            f"runs in {meta['seconds']:.1f} s")
    return WindowModel(str(forecast.attrs.get("forecast_issue", "")), sc.step_hours, C, D, m, base,
                       np.asarray(sc.headings_deg, float), T, T0 if with_zero else None, meta)
