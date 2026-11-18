"""Synthesis on the product of the MDP with the mission automaton.

Product state (t, k, w, d, c): MDP step t, automaton state k (k checkpoints
visited, n_cp = all visited, n_cp + 1 = failed), weather level w, damage level
d and water cell c. Two absorbing outcomes sit outside the arrays: *lost*
(value 0) and *home*, entered by the dock action in the base cell. Docking
pays the terminal rewards: Pr(phi_ret) counts every dock, Pr(phi_mis) only a
dock with k = n_cp. At the horizon every state that is not home is worth 0.

Actions: 0..K-1 compass headings, K wait, K+1 dock (base cell only). Ties are
broken towards dock, then wait, then the headings in order.

All values come from backward induction from t = H to 0. P_W and P_CD are
applied as separate factors: first the expectation over the next weather
level, then one sparse product per level.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp

from .estimate import N_DAMAGE, TransitionModel
from .scenario import ResolvedScenario

LEXICOGRAPHIC = float("inf")    # mu = inf: maximise Pr(ret), then Pr(mis)
NEG = -1e9                      # value of an action that is not available


@dataclass
class Mission:
    """The DFA for phi_mis: checkpoints in order, each inside its window."""

    checkpoints: list[np.ndarray]           # bool [C] per checkpoint
    windows: list[tuple[int, int]]          # (open, close) step per checkpoint
    horizon: int                            # H

    @classmethod
    def from_scenario(cls, rs: ResolvedScenario) -> Mission:
        sc = rs.scenario
        return cls(rs.checkpoint_cells, sc.windows_steps(), sc.horizon_steps)

    @classmethod
    def return_only(cls, horizon: int) -> Mission:
        return cls([], [], horizon)

    @property
    def n_cp(self) -> int:
        return len(self.checkpoints)

    @property
    def n_k(self) -> int:
        return self.n_cp + 2

    @property
    def failed(self) -> int:
        return self.n_cp + 1

    def next_k(self, t: int, n_cells: int) -> np.ndarray:
        """int [n_k, C]: automaton state after arriving in cell c' at step t."""
        kk = np.tile(np.arange(self.n_k)[:, None], (1, n_cells))
        for k in range(self.n_cp):
            lo, hi = self.windows[k]
            if lo <= t <= hi:
                kk[k, self.checkpoints[k]] = k + 1
            elif t > hi:
                kk[k, :] = self.failed
        return kk

    def step_k(self, k: int, t: int, c: int) -> int:
        return int(self.next_k(t, c + 1)[k, c]) if c >= 0 else k


@dataclass
class Solution:
    mission: Mission
    mu: float
    policy: np.ndarray | None        # int8 [H, n_k, n_w, 4, C]
    V_mis: np.ndarray | None         # float32 [H + 1, n_k, n_w, 4, C]
    V_ret: np.ndarray | None
    v0_mis: np.ndarray               # [n_k, n_w, 4, C] at t = 0
    v0_ret: np.ndarray

    def at(self, k: int, w: int, d: int, c: int) -> tuple[float, float]:
        return float(self.v0_mis[k, w, d, c]), float(self.v0_ret[k, w, d, c])


@dataclass
class Shield:
    """Runtime monitor built into the policy: where the best achievable return
    probability V_ret*(t, w, d, c) is below p, follow the return policy."""

    V_ret: np.ndarray        # [H + 1, n_w, 4, C]
    pi_ret: np.ndarray       # int8 [H, n_w, 4, C]
    p: float

    def active(self, t: int) -> np.ndarray:
        return self.V_ret[t] < self.p - 1e-12


def goal_cost(rs: ResolvedScenario, mission: Mission) -> np.ndarray:
    """float [n_k, C]: distance in cells from each cell to the current goal of
    automaton state k (the next checkpoint's nearest cell; the base once all are
    visited or the mission has failed). The per-step cost of the tie-breaker."""
    yx = np.asarray(rs.cells, dtype=float)
    out = np.empty((mission.n_k, rs.n_cells))
    to_base = np.hypot(*(yx - yx[rs.base]).T)
    for k in range(mission.n_k):
        if k < mission.n_cp:
            tgt = yx[np.asarray(mission.checkpoints[k], dtype=bool)]
            out[k] = np.hypot(yx[:, None, 0] - tgt[None, :, 0], yx[:, None, 1] - tgt[None, :, 1]).min(1)
        else:
            out[k] = to_base
    return out


def solve(model: TransitionModel, mission: Mission, mu: float = 0.0, objective: str = "lagrange",
          shield: Shield | None = None, store: bool = True,
          store_values: bool = False, tie_eps: float = 0.0,
          goal: np.ndarray | None = None) -> Solution:
    """Backward induction. ``objective``: "lagrange" maximises Pr(mis) + mu Pr(ret)
    (mu = inf: lexicographic, return first; ties always go to the higher Pr(ret));
    "return" maximises Pr(ret). ``store`` keeps the policy for every step,
    ``store_values`` also the value arrays (large).

    Near-ties (``tie_eps`` > 0 with ``goal`` from ``goal_cost``): among the
    actions whose objective is within ``tie_eps`` of the best, take the one with
    the smallest expected summed distance to the goal over the remaining steps
    (a lost drone costs the largest distance for every remaining step). Without
    it, actions that are equal up to Monte Carlo noise are chosen almost at random."""
    NW = model.n_w
    C, A, H = model.n_cells, model.n_actions, mission.horizon
    K = A - 1
    nk = mission.n_k
    D = N_DAMAGE
    PW = model.P_W
    Vm = np.zeros((nk, NW, D, C))
    Vr = np.zeros((nk, NW, D, C))
    pol = np.zeros((H, nk, NW, D, C), dtype=np.int8) if store else None
    VM = np.zeros((H + 1, nk, NW, D, C), dtype=np.float32) if store_values else None
    VR = np.zeros((H + 1, nk, NW, D, C), dtype=np.float32) if store_values else None
    order = np.array([K + 1, K] + list(range(K)))           # tie-break: dock, wait, headings
    use_goal = tie_eps > 0 and goal is not None and objective != "return"
    if use_goal:
        G = np.zeros((nk, NW, D, C))                         # expected summed goal distance
        gmax = float(goal.max())
    dock_m = (np.arange(nk) == mission.n_cp).astype(float)  # [nk]
    base = model.base
    for t in range(H - 1, -1, -1):
        kk = mission.next_k(t + 1, C)                        # [nk, C]
        idx = np.broadcast_to(kk[:, None, None, :], (nk, NW, D, C))
        EVm = np.take_along_axis(np.einsum("vu,kudc->kvdc", PW, Vm), idx, axis=0)
        EVr = np.take_along_axis(np.einsum("vu,kudc->kvdc", PW, Vr), idx, axis=0)
        if use_goal:
            # cost of arriving in (k', c') plus what follows; k' from the automaton
            arrive = np.take_along_axis(np.broadcast_to(goal[:, None, None, :], (nk, NW, D, C)),
                                        idx, axis=0)
            EG = np.take_along_axis(np.einsum("vu,kudc->kvdc", PW, G), idx, axis=0) + arrive
            newG = np.empty_like(G)
        newVm = np.empty_like(Vm)
        newVr = np.empty_like(Vr)
        act = np.empty((nk, NW, D, C), dtype=np.int8)
        sh = shield.active(t) if shield is not None else None
        for w in range(NW):
            U = np.concatenate([EVm[:, w].reshape(nk, D * C), EVr[:, w].reshape(nk, D * C)]).T
            U = np.vstack([U, np.zeros((1, 2 * nk))])        # lost row
            Q = np.asarray(model.T[w] @ U).reshape(A, D, C, 2, nk)
            Qm = np.moveaxis(Q[:, :, :, 0, :], -1, 1)        # [A, nk, D, C]
            Qr = np.moveaxis(Q[:, :, :, 1, :], -1, 1)
            dockm = np.full((1, nk, D, C), NEG)
            dockr = np.full((1, nk, D, C), NEG)
            dockm[0, :, :, base] = dock_m[:, None]
            dockr[0, :, :, base] = 1.0
            Qm = np.concatenate([Qm, dockm])                 # action K + 1 = dock
            Qr = np.concatenate([Qr, dockr])
            if use_goal:
                Ug = np.vstack([EG[:, w].reshape(nk, D * C).T,
                                np.full((1, nk), gmax * (H - t))])   # lost: worst for the rest
                Qg = np.moveaxis(np.asarray(model.T[w] @ Ug).reshape(A, D, C, nk), -1, 1)
                Qg = np.concatenate([Qg, np.zeros((1, nk, D, C))])  # docking ends the mission
            if objective == "return":
                J = Qr
            elif mu == LEXICOGRAPHIC:
                J = Qr + 1e-6 * np.maximum(Qm, 0.0)
            else:
                J = Qm + mu * Qr + 1e-9 * Qr
            if use_goal:
                Jo = J[order]
                near = Jo >= Jo.max(axis=0, keepdims=True) - tie_eps
                best = order[np.argmax(np.where(near, -Qg[order], -np.inf), axis=0)]
            else:
                best = order[np.argmax(J[order], axis=0)]    # [nk, D, C]
            if sh is not None:
                forced = np.broadcast_to(shield.pi_ret[t, w][None], best.shape)
                best = np.where(sh[w][None], forced, best)
            act[:, w] = best
            newVm[:, w] = np.take_along_axis(Qm, best[None].astype(int), axis=0)[0]
            newVr[:, w] = np.take_along_axis(Qr, best[None].astype(int), axis=0)[0]
            if use_goal:
                newG[:, w] = np.take_along_axis(Qg, best[None].astype(int), axis=0)[0]
        Vm, Vr = np.maximum(newVm, 0.0), np.maximum(newVr, 0.0)
        if use_goal:
            G = newG
        if store:
            pol[t] = act
        if store_values:
            VM[t], VR[t] = Vm, Vr
    return Solution(mission, mu, pol, VM, VR, Vm.copy(), Vr.copy())


def solve_return(model: TransitionModel, horizon: int) -> tuple[Shield, Solution]:
    """V_ret* and pi_ret (independent of the automaton state). Shield uses p=0."""
    sol = solve(model, Mission.return_only(horizon), objective="return", store_values=True)
    V = sol.V_ret[:, 0]                                       # [H + 1, n_w, D, C]
    pi = sol.policy[:, 0]                                     # [H, n_w, D, C]
    return Shield(V.astype(float), pi, 0.0), sol


@dataclass
class Synthesis:
    w0: int
    p: float
    feasible: bool
    v_ret_max: float                       # V_ret*(s0); 1 whenever docking at once is allowed
    v_ret_depart: float = 0.0              # best return probability over actions that leave
    mu: float | None = None
    pr_mis: float | None = None
    pr_ret: float | None = None
    solution: Solution | None = None
    mis_max: float | None = None           # Pr(mis) at mu = 0 (shielded), an upper bound
    start: bool = False                    # the planner lets the drone depart
    reason: str = ""


def depart_value(model: TransitionModel, V_ret: np.ndarray, w0: int) -> float:
    """Best return probability at t = 0 over the moving actions from the base
    (V_ret(s0) itself is trivially 1, because the drone may dock at once)."""
    C, D = model.n_cells, N_DAMAGE
    nxt = np.einsum("u,udc->dc", model.P_W[w0], V_ret[1]).reshape(D * C)
    nxt = np.append(nxt, 0.0)
    rows = [model.row(a, 0, model.base) for a in range(model.n_actions)]
    return float((model.T[w0][rows] @ nxt).max())


MU_GRID = (0.0,) + tuple(np.logspace(-3, 4, 15))


class _Evaluator:
    """Shielded Lagrangian solves, cached by mu; one solve gives every s0."""

    def __init__(self, model, mission, shield, k0, tie: dict | None = None):
        self.model, self.mission, self.shield, self.k0 = model, mission, shield, k0
        self.tie = tie or {}
        self.cache: dict[float, tuple[np.ndarray, np.ndarray]] = {}

    def __call__(self, mu: float) -> tuple[np.ndarray, np.ndarray]:
        """(Pr mis, Pr ret) at s0 for every departure state w0."""
        if mu not in self.cache:
            sol = solve(self.model, self.mission, mu, shield=self.shield, store=False, **self.tie)
            b = self.model.base
            self.cache[mu] = (sol.v0_mis[self.k0, :, 0, b].copy(), sol.v0_ret[self.k0, :, 0, b].copy())
        return self.cache[mu]


def synthesize_all(model: TransitionModel, mission: Mission, p: float, k0: int, ret: Shield,
                   min_mission: float = 1e-3, iters: int = 12, keep_policy: bool = True,
                   log: Callable[[str], None] = lambda s: None,
                   tie: dict | None = None) -> dict[int, Synthesis]:
    """For every departure weather state w0: the smallest Lagrange weight mu
    (searched on ``MU_GRID``, then bisected) whose shielded policy returns with
    probability >= p from s0 = (t 0, k0, w0, d 0, base).

    V_ret(s0) is 1 whenever docking at departure is allowed, so the feasibility
    test of the proposal cannot fail on its own; the planner instead refuses to
    start when the constrained Pr(mission) is not above ``min_mission``.
    ``tie`` (``dict(tie_eps=..., goal=...)``) is passed to every ``solve``.
    """
    b = model.base
    shield = Shield(ret.V_ret, ret.pi_ret, p)
    ev = _Evaluator(model, mission, shield, k0, tie)
    out: dict[int, Synthesis] = {}
    m0, _ = ev(0.0)
    for w0 in range(model.n_w):
        v0 = float(ret.V_ret[0, w0, 0, b])
        s = Synthesis(w0, p, v0 >= p, v0, depart_value(model, ret.V_ret, w0), mis_max=float(m0[w0]))
        out[w0] = s
        if v0 < p:
            s.reason = f"infeasible: V_ret(s0) = {v0:.4f} < p = {p}"
            continue
        lo, hi = None, None
        for mu in MU_GRID:
            if ev(mu)[1][w0] >= p:
                hi = mu
                break
            lo = mu
        if hi is None:
            s.mu = LEXICOGRAPHIC
        elif lo is None:
            s.mu = hi
        else:
            for _ in range(iters):
                mid = 0.5 * (lo + hi)
                if ev(mid)[1][w0] >= p:
                    hi = mid
                else:
                    lo = mid
            s.mu = hi
    for w0, s in out.items():
        if s.mu is None:
            continue
        sol = solve(model, mission, s.mu, shield=shield, store=keep_policy, **(tie or {}))
        s.pr_mis, s.pr_ret = sol.at(k0, w0, 0, b)
        s.solution = sol if keep_policy else None
        s.start = s.pr_mis > min_mission
        if not s.start:
            s.reason = (f"no mission can succeed (Pr(mis) = {s.pr_mis:.4f}) while returning "
                        f"with probability >= {p}")
    return out


def synthesize(model: TransitionModel, mission: Mission, p: float, w0: int, k0: int,
               ret: Shield, min_mission: float = 1e-3, **kw) -> Synthesis:
    """``synthesize_all`` for one departure state."""
    return synthesize_all(model, mission, p, k0, ret, min_mission, **kw)[w0]


def tradeoff(model: TransitionModel, mission: Mission, ps, k0: int, ret: Shield) -> np.ndarray:
    """Pr(mission) at s0 for each p (rows) and departure state (columns), using
    the smallest grid mu that meets p (no bisection: a slight underestimate)."""
    out = np.zeros((len(ps), model.n_w))
    for i, p in enumerate(ps):
        ev = _Evaluator(model, mission, Shield(ret.V_ret, ret.pi_ret, p), k0)
        todo = np.ones(model.n_w, dtype=bool)
        for mu in MU_GRID + (LEXICOGRAPHIC,):
            m, r = ev(mu)
            hit = todo & (r >= p)
            out[i, hit] = m[hit]
            todo &= ~hit
            if not todo.any():
                break
    return out


def almost_sure_region(model: TransitionModel, horizon: int) -> np.ndarray:
    """bool [n_w, 4, C]: states at t = 0 from which some policy returns home with
    probability 1, as a graph fixed point on the support of the transitions
    (``model.support`` if present, else the non-zero entries of T)."""
    NW = model.n_w
    C, A = model.n_cells, model.n_actions
    D = N_DAMAGE
    supp = model.support if model.support is not None else [m.astype(bool) for m in model.T]
    supp = [sp.csr_matrix(m, dtype=np.int32) for m in supp]
    reach_w = model.P_W > 0
    AS = np.zeros((NW, D, C), dtype=bool)                       # at t = H nothing is home
    for _ in range(horizon):
        new = np.zeros_like(AS)
        for w in range(NW):
            good = AS[reach_w[w]].all(axis=0).reshape(D * C)   # safe for every next level
            bad = np.append(~good, True).astype(np.int32)      # lost is bad
            unsafe = (supp[w] @ bad).reshape(A, D, C) > 0
            new[w] = (~unsafe).any(axis=0)
        new[:, :, model.base] = True                           # dock
        AS = new
    return AS


def forward_eval(model: TransitionModel, sol: Solution, w0: int, k0: int) -> dict:
    """Exact Pr(mission), Pr(home), Pr(lost) of the stored policy from s0, by
    pushing the state distribution forward. Must agree with the backward values."""
    NW = model.n_w
    mission = sol.mission
    C, A, D = model.n_cells, model.n_actions, N_DAMAGE
    K, nk = A - 1, mission.n_k
    dist = np.zeros((nk, NW, D, C))
    dist[k0, w0, 0, model.base] = 1.0
    home = mis = lost = 0.0
    for t in range(mission.horizon):
        pol = sol.policy[t].astype(int)                         # [nk, n_w, D, C]
        dock = pol == K + 1
        home += dist[dock].sum()
        mis += dist[mission.n_cp][dock[mission.n_cp]].sum()
        nxt = np.zeros_like(dist)
        kk = mission.next_k(t + 1, C)
        for w in range(NW):
            weights = np.zeros((nk, A * D * C))
            for k in range(nk):
                a = pol[k, w]                                   # [D, C]
                m = np.where(dock[k, w], 0.0, dist[k, w])
                rows = (np.minimum(a, K) * D + np.arange(D)[:, None]) * C + np.arange(C)[None]
                np.add.at(weights[k], rows.ravel(), m.ravel())
            out = (sp.csr_matrix(weights) @ model.T[w]).toarray()   # [nk, 4C + 1]
            lost += out[:, -1].sum()
            arr = out[:, :-1].reshape(nk, D, C)
            for k in range(nk):
                for wn in range(NW):
                    contrib = model.P_W[w, wn] * arr[k]               # [D, C]
                    for d in range(D):
                        np.add.at(nxt[:, wn, d], (kk[k], np.arange(C)), contrib[d])
        dist = nxt
    return {"mission": float(mis), "home": float(home), "lost": float(lost),
            "timeout": float(dist.sum())}


def simulate_mdp(model: TransitionModel, sol: Solution, w0: int, k0: int, n: int,
                 rng: np.random.Generator) -> dict:
    """Run the stored policy inside the MDP (evaluation level a)."""
    mission = sol.mission
    C, A = model.n_cells, model.n_actions
    K = A - 1
    D = N_DAMAGE
    res = {"home": 0, "mission": 0, "lost": 0, "timeout": 0}
    T = model.T
    for _ in range(n):
        k, w, d, c = k0, w0, 0, model.base
        outcome = "timeout"
        for t in range(mission.horizon):
            a = int(sol.policy[t, k, w, d, c])
            if a == K + 1:
                outcome = "home"
                res["mission"] += int(k == mission.n_cp)
                break
            row = T[w].getrow((a * D + d) * C + c)
            col = int(rng.choice(row.indices, p=row.data / row.data.sum()))
            w = int(rng.choice(model.n_w, p=model.P_W[w]))
            if col == D * C:
                outcome = "lost"
                break
            c, d = col % C, col // C
            k = int(mission.next_k(t + 1, C)[k, c])
        res[outcome] += 1
    return {key: v / n for key, v in res.items()}
