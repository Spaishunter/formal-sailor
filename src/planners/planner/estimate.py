"""Monte Carlo estimate of the motion-and-damage kernel P_CD.

For every weather level w, action a (K headings, then wait), damage level d
and water cell c, ``n_samples`` runs of one MDP step start at a random point
in c, at a random training hour whose regional level is w, and replay the real
conditions from there with the batch simulator. Each run ends in a cell c' with
a damage level d', or is lost. Motion and damage are counted together.

Storage: per level w one CSR matrix with rows ordered (a, d, c) and columns
``d' * C + c'`` plus a last column for *lost*. Rows sum to 1. d' is the damage
at the end of the step, so it is 0 whenever the step ends in the base cell.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp

from simulator.engine import VESSELS
from simulator.engine.environment import Environment
from simulator.engine.vessel import Vessel
from simulator.engine.batch import ALIVE, BatchSim
from .scenario import ResolvedScenario
from .weather import WeatherChain, block_starts

N_DAMAGE = 4            # non-lost damage levels 0, 0.25, 0.5, 0.75
DAMAGE_STEP = 0.25


@dataclass
class TransitionModel:
    n_cells: int
    base: int
    headings_deg: np.ndarray
    step_hours: int
    P_W: np.ndarray                     # [n_w, n_w]
    T: list[sp.csr_matrix]              # per weather state: [(A * 4 * C), (4 * C + 1)]
    observed: np.ndarray                # [n_w] bool: state had training data
    support: list[sp.csr_matrix] | None = None   # optional "possible" outcomes (bool)
    meta: dict = field(default_factory=dict)

    @property
    def n_w(self) -> int:
        return len(self.T)

    @property
    def n_actions(self) -> int:
        """Moving actions: K headings and wait (dock is handled by the solver)."""
        return len(self.headings_deg) + 1

    @property
    def lost_col(self) -> int:
        return N_DAMAGE * self.n_cells

    def row(self, a: int, d: int, c: int) -> int:
        return (a * N_DAMAGE + d) * self.n_cells + c

    def outcome(self, col: int) -> tuple[int, int] | None:
        """(c', d') for a column, None for lost."""
        if col == self.lost_col:
            return None
        return col % self.n_cells, col // self.n_cells

    # --- persistence -------------------------------------------------------------
    def save(self, path) -> None:
        arrays = dict(n_cells=self.n_cells, base=self.base, headings_deg=self.headings_deg,
                      step_hours=self.step_hours, P_W=self.P_W, observed=self.observed,
                      meta=np.array(repr(self.meta)))
        for w, m in enumerate(self.T):
            arrays.update({f"T{w}_data": m.data, f"T{w}_indices": m.indices,
                           f"T{w}_indptr": m.indptr, f"T{w}_shape": np.array(m.shape)})
        if self.support is not None:
            for w, m in enumerate(self.support):
                arrays.update({f"S{w}_indices": m.indices, f"S{w}_indptr": m.indptr,
                               f"S{w}_shape": np.array(m.shape)})
        np.savez_compressed(path, **arrays)

    @classmethod
    def load(cls, path) -> TransitionModel:
        z = np.load(path, allow_pickle=False)
        nw = int(z["P_W"].shape[0])
        T = [sp.csr_matrix((z[f"T{w}_data"], z[f"T{w}_indices"], z[f"T{w}_indptr"]),
                           shape=tuple(z[f"T{w}_shape"])) for w in range(nw)]
        support = None
        if "S0_indices" in z:
            support = [sp.csr_matrix((np.ones(z[f"S{w}_indices"].size, bool), z[f"S{w}_indices"],
                                      z[f"S{w}_indptr"]), shape=tuple(z[f"S{w}_shape"]))
                       for w in range(nw)]
        import ast
        return cls(int(z["n_cells"]), int(z["base"]), z["headings_deg"], int(z["step_hours"]),
                   z["P_W"], T, z["observed"], support, ast.literal_eval(str(z["meta"])))


def estimate(env: Environment, rs: ResolvedScenario, states: np.ndarray, train: np.ndarray,
             chain: WeatherChain, n_samples: int = 100, seed: int = 0,
             vessel: type[Vessel] | None = None, collect_support: bool = False,
             min_starts: int = 5, chunk: int = 300_000,
             log: Callable[[str], None] = print) -> TransitionModel:
    """Estimate P_CD on the training hours. See the module docstring.

    A weather state with fewer than ``min_starts`` usable start hours draws its
    starts from all states of the same level (other wind sectors); a level with
    none at all borrows the nearest observed level, worse first."""
    sc = rs.scenario
    vessel = vessel or VESSELS[sc.vessel]
    rng = np.random.default_rng(seed)
    space = chain.space
    nw = space.n
    C, K = rs.n_cells, sc.n_headings
    A = K + 1
    step_s = sc.step_hours * 3600.0
    sim = BatchSim(env, vessel, rs.water, rs.base_cell, sc.dt_s)
    heading_of_action = np.append(sc.headings_deg, np.nan)
    starts = block_starts(states, train, sc.step_hours, nw)
    if not any(s.size for s in starts):
        raise ValueError("no training hours with a complete following step: check the train period")
    level_pool = [np.concatenate([starts[w] for w in range(nw) if space.level(w) == lv])
                  for lv in range(3)]
    observed = np.array([s.size > 0 for s in starts])
    notes: list[str] = []
    use: list[np.ndarray | None] = []
    for w in range(nw):
        if starts[w].size >= min_starts:
            use.append(starts[w])
        elif level_pool[space.level(w)].size:
            use.append(level_pool[space.level(w)])
            notes.append(f"{space.name(w)}: {starts[w].size} start hours; pooled its level")
        else:
            use.append(None)
    cx = env.x_km[rs.cells[:, 1]]
    cy = env.y_km[rs.cells[:, 0]]
    n_rows = A * N_DAMAGE * C
    T: list[sp.csr_matrix | None] = [None] * nw
    S: list[sp.csr_matrix | None] = [None] * nw
    reasons = np.zeros((nw, 4))
    t_start = time.time()
    for w in range(nw):
        if use[w] is None:
            continue
        rows_all, cols_all, extra_r, extra_c = [], [], [], []
        total = n_rows * n_samples
        for lo in range(0, total, chunk):
            k = np.arange(lo, min(total, lo + chunk))
            row = k // n_samples
            c = row % C
            d = (row // C) % N_DAMAGE
            a = row // (C * N_DAMAGE)
            h0 = rng.choice(use[w], size=k.size)
            t0 = env.t_s[h0]
            x0 = cx[c] + (rng.random(k.size) - 0.5) * env.cell_km
            y0 = cy[c] + (rng.random(k.size) - 0.5) * env.cell_km
            res = sim.run(t0, x0, y0, heading_of_action[a], d * DAMAGE_STEP, step_s, rng)
            alive = res.status == ALIVE
            c_end = np.where(alive, rs.index[res.iy, res.ix], -1)
            alive &= c_end >= 0
            d_end = np.clip(np.round(res.damage / DAMAGE_STEP).astype(int), 0, N_DAMAGE - 1)
            col = np.where(alive, d_end * C + c_end, N_DAMAGE * C)
            rows_all.append(row)
            cols_all.append(col)
            np.add.at(reasons[w], res.status, 1)
            if collect_support:
                # a damage event was possible on this path: add the outcome one level worse
                m = alive & res.hazard_seen & (c_end != rs.base)
                worse = d_end[m] + 1
                extra_r.append(row[m])
                extra_c.append(np.where(worse >= N_DAMAGE, N_DAMAGE * C, worse * C + c_end[m]))
        r = np.concatenate(rows_all)
        cc = np.concatenate(cols_all)
        m = sp.coo_matrix((np.full(r.size, 1.0 / n_samples), (r, cc)),
                          shape=(n_rows, N_DAMAGE * C + 1)).tocsr()
        m.sum_duplicates()
        T[w] = m
        if collect_support:
            er = np.concatenate([r] + extra_r)
            ec = np.concatenate([cc] + extra_c)
            S[w] = sp.coo_matrix((np.ones(er.size, bool), (er, ec)),
                                 shape=m.shape).tocsr().astype(bool)
        log(f"  {space.name(w)}: {total:,} runs from {use[w].size} start hours, "
            f"{time.time() - t_start:.0f} s so far")
    for w in range(nw):
        if T[w] is None:
            lv = space.level(w)
            src_lv = min((u for u in range(3) if level_pool[u].size), key=lambda u: (abs(u - lv), -u))
            src = next(u for u in range(nw) if T[u] is not None and space.level(u) == src_lv)
            T[w], S[w] = T[src], S[src]
            notes.append(f"{space.name(w)}: no training data at this level; using {space.name(src)}")
    for n in notes:
        log("  " + n)
    lost_share = reasons / np.maximum(reasons.sum(axis=1, keepdims=True), 1)
    meta = dict(n_samples=n_samples, seed=seed, vessel=vessel.__name__, dt_s=sc.dt_s,
                lambda0=vessel.damage_base_per_h, sectors=space.sectors, notes=notes,
                outcome_share={space.name(w): dict(zip(("alive", "destroyed", "out_of_bounds",
                                                         "grounded"),
                                                        np.round(lost_share[w], 5).tolist()))
                               for w in range(nw)},
                seconds=round(time.time() - t_start, 1))
    return TransitionModel(C, rs.base, np.asarray(sc.headings_deg, float), sc.step_hours,
                           chain.P, T, observed, S if collect_support else None, meta)
