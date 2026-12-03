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
from scipy import ndimage
from scipy.ndimage import distance_transform_edt

from simulator.engine import VESSELS
from simulator.engine.environment import Environment
from simulator.engine.vessel import Vessel
from simulator.engine.batch import ALIVE, BatchSim
from simulator.utils.angles import bearing_deg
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


def step_times(sc: RHScenario, H: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Start hour of every window step plus the window end (int [H + 1]) and the
    step lengths in hours (int [H]), from ``sc.step_schedule``; a horizon longer
    than the schedule repeats its last step."""
    sched = list(sc.step_schedule)
    H = len(sched) if H is None else H
    sched = (sched + [sched[-1]] * max(0, H - len(sched)))[:H]
    durs = np.array(sched, dtype=int)
    return np.concatenate([[0], np.cumsum(durs)]).astype(int), durs


def reachable_cells(forecast: xr.Dataset, sc: RHScenario, vessel, origin: int, H: int,
                    cx: np.ndarray, cy: np.ndarray, cell_km: float) -> tuple[np.ndarray, float]:
    """bool [H, C]: the cells a drone that starts anywhere in cell ``origin`` can
    be in at the start of each window step, and the speed bound v_max (m/s).

    A cell counts at step t if its centre lies within (start hour of step t) *
    v_max + sqrt(2) * cell_km of the origin's centre: a straight line, never longer
    than a path around land; sqrt(2) * cell_km covers where in the two cells
    the drone is. v_max bounds the speed over ground: the vessel's top speed,
    or its best polar ratio times the strongest forecast wind if lower, plus the
    strongest forecast current."""
    starts, _ = step_times(sc, H)
    hours = int(starts[H]) + sc.step_hours
    f = forecast.isel(time=slice(0, hours + 1))
    wind = float(np.nanmax(f["wind_speed"].values))
    boat = min(vessel.max_speed_mps, float(np.max(vessel.polar_ratio)) * wind)
    cur = float(np.nanmax(np.hypot(f["current_u"].values, f["current_v"].values)))
    v_max = boat + (cur if np.isfinite(cur) else 0.0)
    dist = np.hypot(cx - cx[origin], cy - cy[origin])
    reach = dist[None, :] <= starts[:H, None] * v_max * 3.6 + np.sqrt(2) * cell_km + 1e-9
    return reach, v_max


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
    d_out = distance_transform_edt(np.pad(rs.water, 1))[1:-1, 1:-1][iy, ix] * cell_km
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


def _step_groups(labels: np.ndarray, reach: np.ndarray | None, S: int):
    """The groups of one window step: ``gid`` int [C] (-1: unreached), and
    ``gcell`` int [G, S], the cell of each of the S start points of a group
    (spread over its cells in index order; a one-cell group uses its cell S
    times, which is the fine model)."""
    lab = labels if reach is None else np.where(reach, labels, -1)
    ok = np.flatnonzero(lab >= 0)
    _, inv = np.unique(lab[ok], return_inverse=True)
    gid = np.full(labels.size, -1)
    gid[ok] = inv
    G = int(inv.max()) + 1 if inv.size else 0
    cells = ok[np.argsort(inv, kind="stable")]
    counts = np.bincount(inv, minlength=G)
    first = np.concatenate([[0], np.cumsum(counts)[:-1]]).astype(int)
    gcell = cells[first[:, None] + (np.arange(S)[None, :] * counts[:, None]) // S]
    return gid, gcell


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
    probabilities at every reachable state are those of the full model.

    With ``sc.coarsen`` and an ``origin``, the steps from
    ``sc.coarse_after_steps`` on are coarse: the cells of a group
    (``coarse_groups``) share one row, estimated from ``samples_side``² start
    points spread over the whole group. Columns stay fine cells. The rows of
    a group are identical, so values and policy are constant within it.

    With ``sc.late_step_hours`` the steps after the executed part are longer
    (``sc.step_schedule``) and their rollouts use ``sc.late_est_dt_s``; the
    weather is the full hourly forecast along each path, never averaged.
    ``meta["step_hours_list"]`` records the step lengths (the solver scales
    the time discount with them)."""
    t_start = time.time()
    vessel = vessel or VESSELS[sc.vessel]
    env = Environment(forecast)
    H = horizon or sc.window_steps
    C, K = rs.n_cells, sc.n_headings
    A, D, m = K + 1, n_damage_levels(vessel), len(rs.checkpoint_cells)
    base = rs.base if sc.base_repair else -1
    base_cell = rs.base_cell if sc.base_repair else None
    starts_h, durs_h = step_times(sc, H)
    late = bool(sc.late_step_hours) and sc.late_est_dt_s is not None
    est_dt = np.array([sc.late_est_dt_s if late and t >= sc.replan_steps else sc.est_dt_s
                       for t in range(H)], dtype=float)
    sims: dict[float, object] = {}
    for dt in np.unique(est_dt):
        if device == "numpy":
            sims[float(dt)] = BatchSim(env, vessel, rs.water, base_cell, float(dt))
        else:
            from simulator.engine.batch_torch import TorchBatchSim
            sims[float(dt)] = TorchBatchSim(env, vessel, rs.water, base_cell, float(dt), device=device)
    sim = sims[float(est_dt[0])]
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
    start_s, dur_s = starts_h[:H] * 3600.0, durs_h * 3600.0
    n_rows, n_cols = A * D * C, (1 << m) * D * C + 1
    lost_col = n_cols - 1
    reach, v_max = None, None
    if origin is not None:
        reach, v_max = reachable_cells(forecast, sc, vessel, origin, H, cx, cy, env.cell_km)
    # per step the groups of cells that share a row: one cell each on fine steps;
    # rollouts are enumerated (a, d, group, sample), rows of the group model are
    # (a * D + d) * G + group
    t_c = min(H, sc.coarse_after_steps) if sc.coarsen and origin is not None else H
    coarse = coarse_groups(rs, sc, origin, cx, cy, env.cell_km) if t_c < H else None
    steps = [_step_groups(np.arange(C) if t < t_c else coarse, None if reach is None else reach[t], S)
             for t in range(H)]
    sizes = [A * D * len(gc) * S for _, gc in steps]
    T, T0 = [], []
    geo_lost = np.zeros(H)
    mean_haz = np.zeros(H)

    def particles(t: int):
        gcell = steps[t][1]
        G = len(gcell)
        p = np.arange(sizes[t])
        kk, r = p % S, p // S
        return gcell[r % G, kk], kk, (r // G) % D, r // (G * D), r

    def rollouts(t_lo: int, t_hi: int):
        parts = [particles(t) for t in range(t_lo, t_hi)]
        cc, jj, dd, aa = (np.concatenate([q[i] for q in parts]) for i in range(4))
        tt = np.concatenate([np.full(sizes[t], t) for t in range(t_lo, t_hi)])
        return sims[float(est_dt[t_lo])].run(
                       start_s[tt], cx[cc] + ox[jj], cy[cc] + oy[jj], heading[aa],
                       dd * vessel.damage_per_event, dur_s[t_lo], None, roll_damage=False,
                       cell_bits=bits, edge_margin_km=margin, land_margin_km=land_margin,
                       margin_exempt=exempt)

    fine_rows = np.arange(n_rows)
    batch, b_lo, b_hi = None, 0, 0
    for t in range(H):
        if batch is None or t >= b_hi:       # numpy: one step per call; GPU: up to gpu_chunk
            b_lo, b_hi, n = t, t, 0
            # one call per step length and engine step; the GPU batches consecutive steps
            while b_hi < H and (b_hi == t or (device != "numpy" and n + sizes[b_hi] <= gpu_chunk
                                              and dur_s[b_hi] == dur_s[t] and est_dt[b_hi] == est_dt[t])):
                n += sizes[b_hi]
                b_hi += 1
            batch = rollouts(b_lo, b_hi)
        start = sum(sizes[b_lo:t])
        res = _Slice(batch, slice(start, start + sizes[t]))
        gid, gcell = steps[t]
        G = len(gcell)
        _, _, d0, _, row = particles(t)
        # fine row (a * D + d) * C + c reads group row (a * D + d) * G + gid[c]; rows of
        # cells that cannot be reached from the origin go to lost (they are never visited)
        g_of = gid[fine_rows % C]
        reached = g_of >= 0
        unreached = fine_rows[~reached]
        pick = sp.csr_matrix((np.ones(reached.sum()),
                              (fine_rows[reached], (fine_rows[reached] // C) * G + g_of[reached])),
                             shape=(n_rows, A * D * G))
        c_end = np.where(res.status == ALIVE, rs.index[res.iy, res.ix], -1)
        alive = c_end >= 0
        geo_lost[t] = 1 - alive.mean() if alive.size else 0.0
        mean_haz[t] = res.hazard_int.mean() if alive.size else 0.0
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
            Mg = sp.coo_matrix((np.concatenate(vals) / S, (np.concatenate(rows), np.concatenate(cols))),
                               shape=(A * D * G, n_cols)).tocsr()
            Mg.sum_duplicates()
            M = (pick @ Mg + sp.csr_matrix((np.ones(unreached.size),
                                            (unreached, np.full(unreached.size, lost_col))),
                                           shape=(n_rows, n_cols))).tocsr()
            M.sum_duplicates()
            M.sort_indices()
            out.append(M)
    meta = dict(vessel=vessel.__name__, lambda0=vessel.damage_base_per_h, edge_margin_km=margin,
                land_margin_km=land_margin, device=str(getattr(sim, "device", "numpy")),
                origin=origin, v_max_mps=None if v_max is None else round(v_max, 3),
                rollouts=int(sum(sizes)), rollouts_full=int(H * n_rows * S),
                coarse_after_steps=t_c if t_c < H else None,
                coarse_growth=sc.coarse_growth if t_c < H else None,
                groups=[len(gc) for _, gc in steps],
                samples=S, est_dt_s=sc.est_dt_s, window_steps=H,
                step_hours_list=durs_h.tolist(),
                late_est_dt_s=sc.late_est_dt_s if late else None,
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
