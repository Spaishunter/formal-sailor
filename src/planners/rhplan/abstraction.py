"""The time-varying MDP of one planning window, built from one forecast.

States (t, k, d, c): step t of the window, checkpoints visited k, damage level
d, water cell c; plus *lost* and *done*. Actions: K compass headings and wait.
The transition P_t(c', d', visited | c, d, a) is estimated by rollouts of the
batch simulator (``engine.batch.BatchSim``, the engine's physics) on the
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

from simulator.engine import VESSELS
from simulator.engine.environment import Environment
from simulator.engine.vessel import Vessel
from simulator.engine.batch import ALIVE, BatchSim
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


def reachable_cells(forecast: xr.Dataset, sc: RHScenario, vessel, origin: int, H: int,
                    cx: np.ndarray, cy: np.ndarray, cell_km: float) -> tuple[np.ndarray, float]:
    """bool [H, C]: the cells a drone that starts anywhere in cell ``origin`` can
    be in at the start of each window step, and the speed bound v_max (m/s).

    A cell counts at step t if its centre lies within t * step * v_max +
    sqrt(2) * cell_km of the origin's centre: a straight line, never longer
    than a path around land; sqrt(2) * cell_km covers where in the two cells
    the drone is. v_max bounds the speed over ground: the vessel's top speed,
    or its best polar ratio times the strongest forecast wind if lower, plus the
    strongest forecast current."""
    hours = (H + 1) * sc.step_hours
    f = forecast.isel(time=slice(0, hours + 1))
    wind = float(np.nanmax(f["wind_speed"].values))
    boat = min(vessel.max_speed_mps, float(np.max(vessel.polar_ratio)) * wind)
    cur = float(np.nanmax(np.hypot(f["current_u"].values, f["current_v"].values)))
    v_max = boat + (cur if np.isfinite(cur) else 0.0)
    dist = np.hypot(cx - cx[origin], cy - cy[origin])
    step_km = v_max * sc.step_hours * 3.6
    reach = dist[None, :] <= np.arange(H)[:, None] * step_km + np.sqrt(2) * cell_km + 1e-9
    return reach, v_max


def _poisson(n: int, lam: np.ndarray) -> np.ndarray:
    from math import factorial
    return np.exp(-lam) * lam ** n / factorial(n)


def build_window(forecast: xr.Dataset, rs: ResolvedScenario, sc: RHScenario,
                 vessel: type[Vessel] | None = None, with_zero: bool = True,
                 horizon: int | None = None, log=None, device: str = "numpy",
                 gpu_chunk: int = 3_000_000, origin: int | None = None) -> WindowModel:
    """The window MDP from a forecast dataset whose first time step is the
    issue time. ``horizon`` defaults to the scenario's window.

    ``device``: ``numpy`` (``BatchSim``, one step of the window at a time) or a
    PyTorch device (``auto``, ``cuda``, ``xpu``, ``mps``, ``cpu``: ``TorchBatchSim``,
    the steps of the window batched together, up to ``gpu_chunk`` rollouts
    per call).

    ``origin`` (a cell index): build only the states the drone can reach from
    that cell (``reachable_cells``). Rows of the other states go to *lost*;
    they cannot be reached from the origin, so values, policy and
    probabilities at every reachable state are those of the full model."""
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
        from simulator.engine.batch_torch import TorchBatchSim
        sim = TorchBatchSim(env, vessel, rs.water, base_cell, sc.est_dt_s, device=device)
    bits = checkpoint_bits(rs)
    s = sc.samples_side
    margin = env.cell_km / 2 if sc.edge_margin_km is None else sc.edge_margin_km
    land_margin = (env.cell_km / (2 * sc.samples_side) if sc.land_margin_km is None
                   else sc.land_margin_km)
    exempt = np.zeros(rs.water.shape, dtype=bool)        # base and checkpoints: entering is allowed
    for k in [rs.base] + [j for m_ in rs.checkpoint_cells for j in np.flatnonzero(m_)]:
        exempt[tuple(rs.cells[k])] = True
    off = ((np.arange(s) + 0.5) / s - 0.5) * env.cell_km
    ox, oy = (a.ravel() for a in np.meshgrid(off, off))
    S = ox.size
    cx, cy = env.x_km[rs.cells[:, 1]], env.y_km[rs.cells[:, 0]]
    heading = np.append(sc.headings_deg, np.nan)
    step_s = sc.step_hours * 3600.0
    n_rows, n_cols = A * D * C, (1 << m) * D * C + 1
    lost_col = n_cols - 1
    # particle enumeration for one step: (a, d, c, sample); per step only the
    # reachable cells when an origin is given
    idx_all = np.arange(n_rows * S)
    reach, v_max = None, None
    if origin is not None:
        reach, v_max = reachable_cells(forecast, sc, vessel, origin, H, cx, cy, env.cell_km)
    sels = [idx_all if reach is None else idx_all[reach[t][(idx_all // S) % C]] for t in range(H)]
    T, T0 = [], []
    geo_lost = np.zeros(H)
    mean_haz = np.zeros(H)

    def rollouts(t_lo: int, t_hi: int):
        sel = np.concatenate(sels[t_lo:t_hi])
        tt = np.concatenate([np.full(sels[t].size, t) for t in range(t_lo, t_hi)])
        r, jj = sel // S, sel % S
        cc, dd, aa = r % C, (r // C) % D, r // (C * D)
        return sim.run(tt * step_s, cx[cc] + ox[jj], cy[cc] + oy[jj], heading[aa],
                       dd * vessel.damage_per_event, step_s, None, roll_damage=False,
                       cell_bits=bits, edge_margin_km=margin, land_margin_km=land_margin,
                       margin_exempt=exempt)

    batch, b_lo, b_hi = None, 0, 0
    for t in range(H):
        if batch is None or t >= b_hi:       # numpy: one step per call; GPU: up to gpu_chunk
            b_lo, b_hi, n = t, t, 0
            while b_hi < H and (b_hi == t or (device != "numpy" and n + sels[b_hi].size <= gpu_chunk)):
                n += sels[b_hi].size
                b_hi += 1
            batch = rollouts(b_lo, b_hi)
        start = sum(sels[u].size for u in range(b_lo, t))
        res = _Slice(batch, slice(start, start + sels[t].size))
        row = sels[t] // S
        c0 = row % C
        d0 = (row // C) % D
        unreached = (np.zeros(0, int) if reach is None
                     else np.flatnonzero(~reach[t][np.arange(n_rows) % C]))
        c_end = np.where(res.status == ALIVE, rs.index[res.iy, res.ix], -1)
        alive = c_end >= 0
        geo_lost[t] = 1 - alive.mean() if alive.size else 0.0
        mean_haz[t] = res.hazard_int.mean() if alive.size else 0.0
        repaired = alive & (c_end == base)
        for lam, out in ((res.hazard_int, T), (res.weather_hazard_int, T0 if with_zero else None)):
            if out is None:
                continue
            rows, cols, vals = [row[~alive]], [np.full((~alive).sum(), lost_col)], [np.ones((~alive).sum())]
            # states that cannot be reached from the origin: lost (they are never visited)
            rows.append(unreached)
            cols.append(np.full(unreached.size, lost_col))
            vals.append(np.full(unreached.size, float(S)))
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
                land_margin_km=land_margin, device=str(getattr(sim, "device", "numpy")),
                origin=origin, v_max_mps=None if v_max is None else round(v_max, 3),
                rollouts=int(sum(x.size for x in sels)), rollouts_full=int(H * idx_all.size),
                samples=S, est_dt_s=sc.est_dt_s, window_steps=H,
                geometric_loss=np.round(geo_lost, 6).tolist(),
                mean_events=np.round(mean_haz, 8).tolist(),
                forecast=forecast.attrs.get("forecast_kind", ""),
                seconds=round(time.time() - t_start, 2))
    if log:
        log(f"  window {forecast.attrs.get('forecast_issue', '')}: {meta['rollouts']:,} runs "
            f"({meta['rollouts'] / meta['rollouts_full']:.0%} of the full model) "
            f"in {meta['seconds']:.1f} s")
    return WindowModel(str(forecast.attrs.get("forecast_issue", "")), sc.step_hours, C, D, m, base,
                       np.asarray(sc.headings_deg, float), T, T0 if with_zero else None, meta)
