"""Synthesis within one window (proposal, "Synthesis within one window").

The DFA of phi_mis = F(cp1 & F(cp2 & ... F cp_m)) is a progress counter
k = 0..m; k = m is *done* (absorbing, value 1, no further risk). The product
with the window MDP has states (t, k, d, c) plus *lost*. All values come from
backward induction over the window's H steps.

1. Safety values V_safe(t, d, c) = max Pr(G !lost within the window) and the
   safest policy pi_safe (``solve_safety``). If V_safe(s0) < 1 - delta the
   mission is aborted: the drone follows pi_safe and the planner reports the
   lowest achievable loss probability 1 - V_safe(s0).
2. Risk-bounded region R_delta = {V_safe >= 1 - delta}. It is not invariant;
   it is the runtime monitor, built into the policy as a shield: wherever
   V_safe(t, d, c) < 1 - delta the policy is pi_safe. Because the shield is
   part of the policy that is evaluated, the computed probabilities are those
   of the controller that actually runs.
3. Constrained policy: for a Lagrange weight mu, maximise J - mu Pr(lost),
   where J = E[gamma^tau_done] + gamma^H * terminal value (progress towards the
   next checkpoint at the end of the window; gamma per ``step_hours``, so longer
   late steps discount more, ``step_discounts``); bisect on mu for the smallest mu
   with Pr(lost) <= delta (``synthesize``). The occupation-measure LP
   (``solve_lp``) is the exact, randomised optimum; use it for small
   instances and as a check.

With lambda_0 = 0, ``almost_sure_safe`` gives the probability-one safe region
as a graph fixed point on the support of the lambda_0 = 0 model, for comparison.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import dijkstra

from ..planner.scenario import ResolvedScenario
from .abstraction import WindowModel
from .config import RHScenario

INF = float("inf")
MU_GRID = (0.0,) + tuple(np.logspace(-2, 6, 17))


# --- the mission automaton and the terminal value ----------------------------------------
def water_distances(rs: ResolvedScenario, cell_km: float) -> np.ndarray:
    """float [m, C]: shortest distance over water (8-neighbour moves) from
    every MDP cell to the nearest cell of each checkpoint (inf if unreachable)."""
    C = rs.n_cells
    iy, ix = rs.cells.T
    r, c, w = [], [], []
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        j = rs.index[np.clip(iy + dy, 0, rs.index.shape[0] - 1), np.clip(ix + dx, 0, rs.index.shape[1] - 1)]
        ok = (iy + dy < rs.index.shape[0]) & (ix + dx >= 0) & (ix + dx < rs.index.shape[1]) & (j >= 0)
        r.append(np.arange(C)[ok])
        c.append(j[ok])
        w.append(np.full(ok.sum(), cell_km * np.hypot(dy, dx)))
    g = sp.coo_matrix((np.concatenate(w), (np.concatenate(r), np.concatenate(c))), shape=(C, C)).tocsr()
    out = np.empty((len(rs.checkpoint_cells), C))
    for i, m in enumerate(rs.checkpoint_cells):
        out[i] = dijkstra(g, directed=False, indices=np.flatnonzero(m), min_only=True)
    return out


@dataclass
class Progress:
    """The progress counter (DFA) and the end-of-window value."""

    n_cp: int
    kp: np.ndarray              # int [m + 1, 2^m]: k after passing the checkpoints in a mask
    terminal: np.ndarray        # float [m + 1, C]: value of ending a window in (k, c)
    start_k: int                # k at departure (the start cell may be a checkpoint)

    @property
    def n_k(self) -> int:
        return self.n_cp + 1

    @classmethod
    def build(cls, rs: ResolvedScenario, sc: RHScenario, cell_km: float,
              start_cell: int | None = None) -> Progress:
        m, C = len(rs.checkpoint_cells), rs.n_cells
        kp = np.zeros((m + 1, 1 << m), dtype=np.int64)
        for k in range(m + 1):
            for mask in range(1 << m):
                kk = k
                while kk < m and (mask >> kk) & 1:
                    kk += 1
                kp[k, mask] = kk
        start = rs.base if start_cell is None else start_cell
        dist = water_distances(rs, cell_km)
        term = np.zeros((m + 1, C))
        if sc.progress_mode != "none":
            for k in range(m):
                prev = (np.array([start]) if k == 0 else np.flatnonzero(rs.checkpoint_cells[k - 1]))
                leg = max(float(np.min(dist[k][prev])), cell_km)
                if not np.isfinite(leg):
                    leg = cell_km
                if sc.progress_mode == "clip":
                    frac = np.clip(1.0 - dist[k] / leg, 0.0, 1.0)
                elif sc.progress_mode == "potential":
                    frac = np.where(np.isfinite(dist[k]), 1.0 / (1.0 + dist[k] / leg), 0.0)
                elif sc.progress_mode == "milestones":
                    raw = np.where(np.isfinite(dist[k]), 1.0 / (1.0 + dist[k] / leg), 0.0)
                    frac = np.floor(raw * 4) / 4
                else:
                    raise ValueError(f"unknown progress_mode: {sc.progress_mode!r}")
                term[k] = sc.terminal_weight * (k + np.nan_to_num(frac, nan=0.0)) / max(m, 1)
        term[m] = 1.0
        mask0 = sum(1 << i for i, cp in enumerate(rs.checkpoint_cells) if cp[start])
        return cls(m, kp, term, int(kp[0, mask0]))


# --- plans ---------------------------------------------------------------------------
@dataclass
class WindowPlan:
    issue: str
    delta: float
    s0: tuple[int, int, int]                    # (k, d, c) at the window start
    V_safe: np.ndarray                          # [H + 1, D, C]
    pi_safe: np.ndarray                         # int8 [H, D, C]
    policy: np.ndarray | None = None            # int8 [H, n_k, D, C] (deterministic)
    probs: np.ndarray | None = None             # float32 [H, n_k, D, C, A] (LP, randomised)
    mu: float | None = None
    aborted: bool = False
    reason: str = ""
    pr_mis: float = 0.0                         # Pr(all checkpoints within the window)
    pr_lost: float = 0.0                        # Pr(lost within the window)
    value: float = 0.0                          # J at s0
    expected_steps: float = 0.0                 # E[active steps] within the window
    pr_lost_exec: float = 0.0                   # Pr(lost) during the executed part
    method: str = "lagrange"
    info: dict = field(default_factory=dict)

    @property
    def lowest_loss(self) -> float:
        k, d, c = self.s0
        return float(1.0 - self.V_safe[0, d, c])

    def action(self, t: int, k: int, d: int, c: int, rng: np.random.Generator | None = None) -> int:
        """Action at window step t; pi_safe after an abort or past the window."""
        H = self.pi_safe.shape[0]
        t = min(t, H - 1)
        if self.aborted:
            return int(self.pi_safe[t, d, c])
        if self.probs is not None:
            p = self.probs[t, k, d, c]
            if p.sum() <= 0:
                return int(self.pi_safe[t, d, c])
            rng = rng or np.random.default_rng()
            return int(rng.choice(p.size, p=p / p.sum()))
        return int(self.policy[t, k, d, c])

    def in_region(self, t: int, d: int, c: int) -> bool:
        """The state is in R_delta (the monitor does not intervene)."""
        t = min(t, self.V_safe.shape[0] - 1)
        return bool(self.V_safe[t, d, c] >= 1.0 - self.delta - 1e-12)


# --- backward induction ----------------------------------------------------------------
def step_discounts(model: WindowModel, gamma: float) -> np.ndarray:
    """float [H]: the time discount of each window step, gamma per
    ``model.step_hours``, so a step twice as long discounts gamma**2
    (``meta["step_hours_list"]``; models without it have equal steps)."""
    hrs = np.asarray(model.meta.get("step_hours_list") or [model.step_hours] * model.horizon, float)
    return gamma ** (hrs[:model.horizon] / model.step_hours)


def _order(model: WindowModel) -> np.ndarray:
    """Tie-break order: wait first, then the headings."""
    return np.array([model.wait] + list(range(model.wait)))


def solve_safety(model: WindowModel, H: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """V_safe [H + 1, D, C] and pi_safe int8 [H, D, C] (done is ignored, so
    the values are a lower bound for states that have finished)."""
    H = H or model.horizon
    D, C, A = model.n_damage, model.n_cells, model.n_actions
    V = np.ones((H + 1, D, C))
    pi = np.zeros((H, D, C), dtype=np.int8)
    order = _order(model)
    for t in range(H - 1, -1, -1):
        U = np.append(np.tile(V[t + 1].ravel(), model.n_mask), 0.0)
        Q = (model.T[t] @ U).reshape(A, D, C)
        Qo = Q[order]
        best = order[np.argmax(Qo >= Qo.max(axis=0, keepdims=True) - 1e-12, axis=0)]
        pi[t] = best
        V[t] = np.take_along_axis(Q, best[None], axis=0)[0]
    return V, pi


@dataclass
class _Sol:
    policy: np.ndarray      # int8 [H, nk, D, C]
    J: np.ndarray           # [nk, D, C] at t = 0
    M: np.ndarray
    L: np.ndarray
    T_exp: np.ndarray       # [nk, D, C] expected active steps at t = 0


def _gather(V: np.ndarray, kp: np.ndarray) -> np.ndarray:
    """[nk, D, C] -> [n_mask * D * C, nk]: the value after a transition into
    (mask, d', c') from automaton state k."""
    G = V[kp]                                   # [nk, n_mask, D, C]
    return G.reshape(kp.shape[0], -1).T


def solve_lagrange(model: WindowModel, prog: Progress, mu: float, gamma: float = 1.0,
                   shield: tuple[np.ndarray, np.ndarray, float] | None = None,
                   H: int | None = None, time_weight: float = 0.0) -> _Sol:
    """Maximise J - (time_weight / H) * E[T] - mu Pr(lost) (mu = inf: Pr(lost)
    first, then J - (time_weight / H) * E[T]). ``shield`` = (V_safe, pi_safe,
    threshold): where V_safe < threshold the action is pi_safe."""
    H = H or model.horizon
    D, C, A, nk, m = model.n_damage, model.n_cells, model.n_actions, prog.n_k, prog.n_cp
    J = np.broadcast_to(prog.terminal[:, None, :], (nk, D, C)).copy()
    M = np.zeros((nk, D, C))
    M[m] = 1.0
    L = np.zeros((nk, D, C))
    T_exp = np.zeros((nk, D, C))
    pol = np.zeros((H, nk, D, C), dtype=np.int8)
    pol[:, m] = model.wait
    order = _order(model)

    g = step_discounts(model, gamma)
    lost_row = np.concatenate([np.zeros(nk), np.zeros(nk), np.ones(nk)])[None]
    for t in range(H - 1, -1, -1):
        lost_row = np.concatenate([np.zeros(nk), np.zeros(nk), np.ones(nk),
                                   np.full(nk, float(H - 1 - t))])[None]
        U = np.vstack([np.hstack([_gather(J, prog.kp), _gather(M, prog.kp),
                                  _gather(L, prog.kp), _gather(T_exp, prog.kp)]),
                       lost_row])
        
        Q = np.asarray(model.T[t] @ U).reshape(A, D, C, 4, nk)
        Qj = g[t] * np.moveaxis(Q[:, :, :, 0, :m], -1, 1)         # [A, m, D, C]

        Qm = np.moveaxis(Q[:, :, :, 1, :m], -1, 1)
        Ql = np.moveaxis(Q[:, :, :, 2, :m], -1, 1)
        Qt = 1.0 + np.moveaxis(Q[:, :, :, 3, :m], -1, 1)
        Qeff = Qj - (time_weight / H) * Qt if time_weight != 0.0 else Qj
        if mu == INF:
            score = -Ql + 1e-6 * Qeff
        else:
            score = Qeff - mu * Ql - 1e-9 * Ql
        so = score[order]
        best = order[np.argmax(so, axis=0)]                       # [m, D, C]
        if shield is not None:
            Vs, pis, thr = shield
            forced = Vs[t] < thr - 1e-12                           # [D, C]
            best = np.where(forced[None], pis[t][None], best)
        pol[t, :m] = best
        b = best[None].astype(int)
        J[:m] = np.take_along_axis(Qj, b, axis=0)[0]
        M[:m] = np.take_along_axis(Qm, b, axis=0)[0]
        L[:m] = np.take_along_axis(Ql, b, axis=0)[0]
        T_exp[:m] = np.take_along_axis(Qt, b, axis=0)[0]
    return _Sol(pol, J, M, L, T_exp)


def synthesize(model: WindowModel, prog: Progress, s0: tuple[int, int, int], delta: float,
               gamma: float = 1.0, iters: int = 14, shield: bool = True,
               exec_steps: int | None = None, time_weight: float = 0.0) -> WindowPlan:
    """The constrained policy for one window from s0 = (k, d, c) at t = 0: the
    smallest mu on ``MU_GRID`` (then bisected) whose shielded policy has
    Pr(lost) <= delta. Aborts (pi_safe) when V_safe(s0) < 1 - delta."""
    k0, d0, c0 = s0
    V, pi = solve_safety(model)
    plan = WindowPlan(model.issue, delta, s0, V, pi)
    if k0 >= prog.n_cp:
        plan.policy = np.full((model.horizon, prog.n_k, model.n_damage, model.n_cells), model.wait,
                              dtype=np.int8)
        plan.pr_mis, plan.value = 1.0, 1.0
        return plan
    if V[0, d0, c0] < 1.0 - delta:
        plan.aborted = True
        plan.reason = (f"bound cannot be met: lowest loss probability "
                       f"{1 - V[0, d0, c0]:.4f} > delta = {delta}")
        plan.pr_lost = float(1 - V[0, d0, c0])
        plan.pr_lost_exec = _loss_within(model, prog, plan, exec_steps)
        return plan
    sh = (V, pi, 1.0 - delta) if shield else None
    cache: dict[float, _Sol] = {}

    def run(mu: float) -> _Sol:
        if mu not in cache:
            cache[mu] = solve_lagrange(model, prog, mu, gamma, sh, time_weight=time_weight)
        return cache[mu]

    def loss(mu: float) -> float:
        return float(run(mu).L[k0, d0, c0])

    lo, hi = None, None
    for mu in MU_GRID:
        if loss(mu) <= delta:
            hi = mu
            break
        lo = mu
    if hi is None:
        hi = INF
    elif lo is not None:
        a = max(lo, hi * 1e-3)
        for _ in range(iters):
            mid = np.sqrt(a * hi) if a > 0 else 0.5 * hi
            if loss(mid) <= delta:
                hi = mid
            else:
                a = mid
    sol = run(hi)
    plan.policy, plan.mu = sol.policy, hi
    plan.pr_mis, plan.pr_lost = float(sol.M[k0, d0, c0]), float(sol.L[k0, d0, c0])
    plan.value = float(sol.J[k0, d0, c0])
    plan.expected_steps = float(sol.T_exp[k0, d0, c0])
    plan.info["weighted_value"] = float(plan.value - time_weight * plan.expected_steps / model.horizon)
    plan.info["mis_unconstrained"] = float(run(0.0).M[k0, d0, c0])
    plan.info["lost_unconstrained"] = float(run(0.0).L[k0, d0, c0])
    plan.pr_lost_exec = _loss_within(model, prog, plan, exec_steps)
    return plan


# --- exact randomised optimum: LP over occupation measures -----------------------------------
def solve_lp(model: WindowModel, prog: Progress, s0: tuple[int, int, int], delta: float,
             gamma: float = 1.0, shield: bool = False, exec_steps: int | None = None,
             max_vars: int = 3_000_000, p_min: float = 1e-10,
             lp_method: str = "highs", time_weight: float = 0.0) -> WindowPlan:
    """The exact optimum of max J s.t. Pr(lost) <= delta over randomised
    policies, by linear programming on the occupation measures x(t, s, a) of
    the states reachable from s0. ``shield=True`` restricts shielded states to
    pi_safe (the same controller class as ``synthesize``).

    Transitions below ``p_min`` into non-lost states are left out of the flow
    constraints (they only make the LP badly conditioned; the mass is at most
    p_min per entry); loss probabilities are always kept exactly."""
    from scipy.optimize import linprog
    k0, d0, c0 = s0
    V, pi = solve_safety(model)
    plan = WindowPlan(model.issue, delta, s0, V, pi, method="lp")
    D, C, A, m, H = model.n_damage, model.n_cells, model.n_actions, prog.n_cp, model.horizon
    if k0 >= m:
        plan.policy = np.full((H, prog.n_k, D, C), model.wait, dtype=np.int8)
        plan.pr_mis = plan.value = 1.0
        return plan
    if V[0, d0, c0] < 1.0 - delta:
        plan.aborted, plan.pr_lost = True, float(1 - V[0, d0, c0])
        plan.reason = f"bound cannot be met: lowest loss probability {plan.pr_lost:.4f}"
        return plan
    lost_col = model.lost_col
    states = [np.array([(k0 * D + d0) * C + c0])]            # keys (k * D + d) * C + c, k < m
    blocks = []                                              # per t: (keys, sub COO)
    for t in range(H):
        keys = states[t]
        k, d, c = keys // (D * C), (keys // C) % D, keys % C
        rows = ((np.arange(A)[None, :] * D + d[:, None]) * C + c[:, None]).ravel()   # (state, a)
        allowed = np.ones((keys.size, A), dtype=bool)
        if shield:
            forced = V[t, d, c] < 1.0 - delta - 1e-12
            allowed[forced] = False
            allowed[forced, pi[t, d[forced], c[forced]]] = True
        sub = model.T[t][rows].tocoo()
        keep = (sub.data >= p_min) | (sub.col == lost_col)
        sub = sp.coo_matrix((sub.data[keep], (sub.row[keep], sub.col[keep])), shape=sub.shape)
        src = sub.row                                         # index into (state, a)
        kk = k[src // A]
        is_lost = sub.col == lost_col
        col = np.where(is_lost, 0, sub.col)
        mask, dn, cn = col // (D * C), (col // C) % D, col % C
        kn = prog.kp[kk, mask]
        done = ~is_lost & (kn == m)
        nxt = ~is_lost & ~done
        nkeys = (kn * D + dn) * C + cn
        uniq, inv = np.unique(nkeys[nxt], return_inverse=True)
        blocks.append(dict(keys=keys, allowed=allowed.ravel(), src=src, p=sub.data, is_lost=is_lost,
                           done=done, nxt=nxt, inv=inv, nkeys=nkeys, kn=kn, dn=dn, cn=cn))
        states.append(uniq if t < H - 1 else uniq)
    disc = np.cumprod(step_discounts(model, gamma))          # discount at the end of step t
    n_t = [b["keys"].size * A for b in blocks]
    off = np.concatenate([[0], np.cumsum(n_t)])
    n_var = int(off[-1])
    if n_var > max_vars:
        raise ValueError(f"LP too large: {n_var:,} variables > max_vars")
    obj = np.zeros(n_var)
    lossc = np.zeros(n_var)
    misc = np.zeros(n_var)
    timec = np.ones(n_var)
    eq_r, eq_c, eq_v = [], [], []
    # t = 0: sum_a x = 1
    eq_r.append(np.zeros(A, int))
    eq_c.append(np.arange(A))
    eq_v.append(np.ones(A))
    b_eq = [1.0]
    row0 = 1
    for t, b in enumerate(blocks):
        o = off[t]
        np.add.at(lossc, o + b["src"][b["is_lost"]], b["p"][b["is_lost"]])
        np.add.at(timec, o + b["src"][b["is_lost"]], (H - 1 - t) * b["p"][b["is_lost"]])
        np.add.at(misc, o + b["src"][b["done"]], b["p"][b["done"]])
        np.add.at(obj, o + b["src"][b["done"]], disc[t] * b["p"][b["done"]])
        if t == H - 1:
            tv = prog.terminal[b["kn"][b["nxt"]], b["cn"][b["nxt"]]]
            np.add.at(obj, o + b["src"][b["nxt"]], disc[H - 1] * b["p"][b["nxt"]] * tv)
            continue
        # flow into the states of t + 1 (their order is states[t + 1] = uniq)
        nb = blocks[t + 1]
        n_next = nb["keys"].size
        # + sum_a x[t+1, s', a]
        eq_r.append(row0 + np.repeat(np.arange(n_next), A))
        eq_c.append(off[t + 1] + np.arange(n_next * A))
        eq_v.append(np.ones(n_next * A))
        # - sum P x[t, s, a]
        eq_r.append(row0 + b["inv"])
        eq_c.append(o + b["src"][b["nxt"]])
        eq_v.append(-b["p"][b["nxt"]])
        b_eq += [0.0] * n_next
        row0 += n_next
    allowed = np.concatenate([b["allowed"] for b in blocks])
    A_eq = sp.csr_matrix((np.concatenate(eq_v), (np.concatenate(eq_r), np.concatenate(eq_c))),
                         shape=(row0, n_var))
    bounds = np.column_stack([np.zeros(n_var), np.where(allowed, np.inf, 0.0)])
    lp_obj = obj - (time_weight / H) * timec if time_weight != 0.0 else obj
    res = linprog(-lp_obj, A_ub=lossc[None], b_ub=[delta], A_eq=A_eq, b_eq=b_eq, bounds=bounds,
                  method=lp_method)
    if res.status != 0:
        raise RuntimeError(f"LP failed: {res.message}")
    x = res.x
    probs = np.zeros((H, prog.n_k, D, C, A), dtype=np.float32)
    for t, b in enumerate(blocks):
        keys = b["keys"]
        xt = x[off[t]:off[t + 1]].reshape(keys.size, A)
        k, d, c = keys // (D * C), (keys // C) % D, keys % C
        tot = xt.sum(1, keepdims=True)
        p = np.where(tot > 1e-12, xt / np.maximum(tot, 1e-300), 0.0)
        probs[t, k, d, c] = p
    plan.probs = probs
    plan.value = float(obj @ x)
    plan.expected_steps = float(timec @ x)
    plan.pr_mis = float(misc @ x)
    plan.pr_lost = float(lossc @ x)
    plan.pr_lost_exec = _loss_within(model, prog, plan, exec_steps)
    plan.info["weighted_value"] = float(-res.fun)
    plan.info["lp_vars"] = n_var
    return plan


# --- checks ------------------------------------------------------------------------------
def forward_eval(model: WindowModel, prog: Progress, plan: WindowPlan,
                 steps: int | None = None) -> dict:
    """Exact Pr(done), Pr(lost) of the plan from s0 within ``steps`` (default
    the window), by pushing the state distribution forward."""
    D, C, A, nk, m = model.n_damage, model.n_cells, model.n_actions, prog.n_k, prog.n_cp
    H = model.horizon if steps is None else min(steps, model.horizon)
    k0, d0, c0 = plan.s0
    dist = np.zeros((nk, D, C))
    dist[k0, d0, c0] = 1.0
    lost = 0.0
    exp_steps = 0.0
    for t in range(H):
        exp_steps += 1.0 - float(dist[m].sum())
        W = np.zeros((m, A, D, C))
        if plan.aborted:
            a = np.broadcast_to(plan.pi_safe[t], (m, D, C))
            np.put_along_axis(W, a[:, None].astype(int), dist[:m, None], axis=1)
        elif plan.probs is not None:
            W = np.moveaxis(plan.probs[t, :m], -1, 1) * dist[:m, None]
        else:
            np.put_along_axis(W, plan.policy[t, :m, None].astype(int), dist[:m, None], axis=1)
        out = sp.csr_matrix(W.reshape(m, A * D * C)) @ model.T[t]
        out = out.toarray()
        lost += out[:, -1].sum()
        arr = out[:, :-1].reshape(m, model.n_mask, D, C)
        new = np.zeros_like(dist)
        new[m] = dist[m]
        for k in range(m):
            for mask in range(model.n_mask):
                new[prog.kp[k, mask]] += arr[k, mask]
        dist = new
    return {"mission": float(dist[m].sum()), "lost": float(lost),
            "alive": float(dist[:m].sum()), "expected_steps": float(exp_steps), "dist": dist}


def _loss_within(model, prog, plan, steps) -> float:
    if steps is None:
        return plan.pr_lost
    return forward_eval(model, prog, plan, steps)["lost"]


def almost_sure_safe(model: WindowModel, H: int | None = None) -> np.ndarray:
    """bool [H + 1, D, C]: some policy avoids *lost* with probability 1 until
    the end of the window, on the support of the lambda_0 = 0 model ``T0``."""
    if model.T0 is None:
        raise ValueError("the window model has no lambda_0 = 0 part (with_zero=False)")
    H = H or model.horizon
    D, C, A = model.n_damage, model.n_cells, model.n_actions
    AS = np.ones((H + 1, D, C), dtype=bool)
    for t in range(H - 1, -1, -1):
        bad = np.append(np.tile(~AS[t + 1].ravel(), model.n_mask), True).astype(np.int32)
        supp = model.T0[t].copy()
        supp.data = (supp.data > 0).astype(np.int32)
        unsafe = (supp @ bad).reshape(A, D, C) > 0
        AS[t] = (~unsafe).any(axis=0)
    return AS


def sample_step(model: WindowModel, t: int, a: int, d: int, c: int,
                rng: np.random.Generator) -> tuple[int, int, int] | None:
    """One transition inside the MDP: (mask, d', c'), or None for lost."""
    r = model.T[t].getrow(model.row(a, d, c))
    p = r.data / r.data.sum()
    col = int(rng.choice(r.indices, p=p))
    return model.outcome(col)


def pareto_sweep(
    model: WindowModel,
    prog: Progress,
    s0: tuple[int, int, int],
    mus: tuple[float, ...] | None = None,
    time_weights: tuple[float, ...] = (0.0, 0.1, 0.5, 2.0, 5.0),
    gamma: float = 1.0,
    step_hours: float = 3.0,
) -> list[dict]:
    """Sweep (mu, time_weight) scalarizations and return sorted, deduplicated
    points with ``dominated`` marked over (min pr_lost, min expected_steps, max value)."""
    mus = mus or ((0.0,) + tuple(float(x) for x in np.logspace(-2, 5, 15)) + (INF,))
    k0, d0, c0 = s0
    raw = []
    for wt in time_weights:
        for mu in mus:
            sol = solve_lagrange(model, prog, float(mu), gamma=gamma, time_weight=float(wt))
            steps = float(sol.T_exp[k0, d0, c0])
            raw.append(dict(
                mu=float(mu), time_weight=float(wt), pr_lost=float(sol.L[k0, d0, c0]),
                expected_steps=steps, expected_hours=steps * float(step_hours),
                pr_mis=float(sol.M[k0, d0, c0]), value=float(sol.J[k0, d0, c0]), dominated=False,
            ))
    tol = 1e-12
    pts: list[dict] = []
    for p in sorted(raw, key=lambda p: (p["pr_lost"], p["expected_steps"], -p["value"], p["time_weight"], p["mu"])):
        if not any(
            abs(p["pr_lost"] - q["pr_lost"]) <= tol
            and abs(p["expected_steps"] - q["expected_steps"]) <= tol
            and abs(p["value"] - q["value"]) <= tol
            for q in pts
        ):
            pts.append(p)
    for i, b in enumerate(pts):
        b["dominated"] = any(
            i != j
            and a["pr_lost"] <= b["pr_lost"] + tol
            and a["expected_steps"] <= b["expected_steps"] + tol
            and a["value"] >= b["value"] - tol
            and (a["pr_lost"] < b["pr_lost"] - tol or a["expected_steps"] < b["expected_steps"] - tol
                 or a["value"] > b["value"] + tol)
            for j, a in enumerate(pts)
        )
    return pts
