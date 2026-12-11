"""Synthesis within one window (proposal, "Synthesis within one window").

The DFA of phi_mis = F(cp1 & F(cp2 & ... F cp_m)) is a progress counter
k = 0..m; k = m is *done* (absorbing, value 1, no further risk). The product
with the window MDP has states (t, k, d, c) plus *lost*. All values come from
backward induction over the window's H steps.

1. Safety values V_safe(t, d, c) = max Pr(G !lost within the window) and the
   safest policy pi_safe (``solve_safety``). If V_safe(s0) < 1 - delta the
   mission is aborted: the drone follows pi_safe and the planner reports the
   lowest achievable loss probability 1 - V_safe(s0). Opt-in fallbacks
   (``fallback``) replace pi_safe there by steps 2-3 with the bound relaxed to
   that lowest loss + ``slack``: the best mission policy among the (near-)safest
   ("lexicographic"), or the best way to the harbour ("harbour",
   ``Progress.for_harbour``).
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
   (``rhplan.extensions.lp.solve_lp``) is the exact, randomised optimum; use
   it for small instances and as a check.

With lambda_0 = 0, ``almost_sure_safe`` gives the probability-one safe region
as a graph fixed point on the support of the lambda_0 = 0 model, for comparison.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace

import numpy as np
import scipy.sparse as sp

from ...utils.geometry import water_distances
from ...planner.scenario import ResolvedScenario
from .abstraction import WindowModel
from .config import RHScenario

INF = float("inf")
MU_GRID = (0.0,) + tuple(np.logspace(-2, 6, 17))


# --- the mission automaton and the terminal value ----------------------------------------
@dataclass
class Progress:
    """The progress counter (DFA) and the end-of-window value."""

    n_cp: int
    kp: np.ndarray              # int [m + 1, 2^m]: k after passing the checkpoints in a mask
    terminal: np.ndarray        # float [m + 1, C]: value of ending a window in (k, c)
    start_k: int                # k at departure (the start cell may be a checkpoint)
    dist: np.ndarray | None = None      # float [m, C]: distance over water to checkpoint k
    leg: np.ndarray | None = None       # float [m]: length of leg k (from the previous checkpoint)
    theta: float = 0.0                  # terminal_weight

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
        legs = np.full(m, float(cell_km))
        for k in range(m):
            prev = (np.array([start]) if k == 0 else np.flatnonzero(rs.checkpoint_cells[k - 1]))
            leg = max(float(np.min(dist[k][prev])), cell_km)
            legs[k] = leg if np.isfinite(leg) else cell_km
        if sc.progress_mode != "none":
            for k in range(m):
                leg = legs[k]
                # "subgoal" scores like "clip"; for_window replaces the row of the window's k
                if sc.progress_mode in ("clip", "subgoal"):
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
        return cls(m, kp, term, int(kp[0, mask0]), dist, legs, float(sc.terminal_weight))

    def subgoal(self, k: int, c: int, leg_km: float, dist: np.ndarray | None = None) -> np.ndarray:
        """bool [C]: the progress state of a window that starts in (k, c): the cells at
        least ``leg_km`` closer over water to checkpoint k than c (at least the
        checkpoint itself). All False when k is past the last checkpoint. ``dist``
        ([m, C]) replaces the water distances (the weather-aware ones of
        ``RHSession.window_dist``)."""
        if k >= self.n_cp:
            return np.zeros(self.terminal.shape[1], dtype=bool)
        d = (self.dist if dist is None else dist)[k]
        return np.isfinite(d) & (d <= max(float(d[c]) - leg_km, 0.0))

    def for_window(self, k: int, c: int, leg_km: float, dist: np.ndarray | None = None) -> Progress:
        """The progress of a window from (k, c) with the end-of-window value of the
        progress state (``progress_mode = "subgoal"``): ending the window anywhere in it
        is worth SUBGOAL_VALUE of a leg, elsewhere SUBGOAL_SHAPING times the "clip"
        fraction (at most SUBGOAL_SHAPING), so the plan maximises Pr(reaching it) and
        only then the distance. Passing checkpoint k is worth a whole leg, more than any
        cell of the row (rows > k unchanged). ``dist`` as in ``subgoal``, for both."""
        if k >= self.n_cp:
            return self
        d = self.dist if dist is None else dist
        goal = self.subgoal(k, c, leg_km, d)
        frac = np.nan_to_num(np.clip(1.0 - d[k] / self.leg[k], 0.0, 1.0), nan=0.0)
        row = np.where(goal, SUBGOAL_VALUE, SUBGOAL_SHAPING * frac)
        term = self.terminal.copy()
        term[k] = self.theta * (k + row) / max(self.n_cp, 1)
        return replace(self, terminal=term)

    def for_harbour(self, base: int, dist: np.ndarray, c: int) -> Progress:
        """The progress of a "harbour" fallback window from cell c: ending the window in
        the base cell is worth HARBOUR_VALUE, elsewhere HARBOUR_SHAPING times the share of
        the way from c to the base covered (``dist``: [C], water distance to the base);
        *done* keeps its value 1. So the plan maximises Pr(in harbour at the window's end),
        then the distance to it."""
        d0 = max(float(dist[c]), 1e-9) if np.isfinite(dist[c]) else 1e-9
        frac = np.nan_to_num(np.clip(1.0 - dist / d0, 0.0, 1.0), nan=0.0)
        row = HARBOUR_SHAPING * frac
        row[base] = HARBOUR_VALUE
        term = self.terminal.copy()
        term[:self.n_cp] = row
        return replace(self, terminal=term)


#: end-of-window value (in legs) of the progress state, and the weight of the "clip"
#: fraction outside it (``Progress.for_window``): SUBGOAL_SHAPING < SUBGOAL_VALUE < 1
SUBGOAL_VALUE = 0.5
SUBGOAL_SHAPING = 0.1
#: the same for the "harbour" fallback (``Progress.for_harbour``): the base cell, and the
#: weight of the share of the way to it (HARBOUR_SHAPING < HARBOUR_VALUE < 1)
HARBOUR_VALUE = 0.5
HARBOUR_SHAPING = 0.1

#: what an aborted window sails (``synthesize(fallback=...)``, scenario ``abort_fallback``)
FALLBACKS = ("safe", "lexicographic", "harbour")


def pr_progress(model: WindowModel, prog: Progress, plan: WindowPlan, goal: np.ndarray,
                steps: int | None = None) -> float:
    """Pr(the drone is in the progress state ``goal`` or past checkpoint k0 after ``steps``
    steps (default: the end of the window), alive), under the plan (aborted plans: pi_safe)."""
    k0 = plan.s0[0]
    if k0 >= prog.n_cp:
        return 1.0
    dist = forward_eval(model, prog, plan, steps)["dist"]        # [n_k, D, C]
    return float(dist[k0 + 1:].sum() + dist[k0][:, goal].sum())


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
    pr_progress: float | None = None            # Pr(progress state or next checkpoint by the window's end)
    pr_progress_exec: float | None = None       # the same by the end of the executed part (the next replan)
    goal: np.ndarray | None = None              # bool [C]: the progress state pr_progress is about
    method: str = "lagrange"
    #: "" or "safe": an aborted plan sails pi_safe; "lexicographic" / "harbour": it sails
    #: ``policy``, synthesised with the bound relaxed to ``info["fallback_bound"]``
    fallback: str = ""
    info: dict = field(default_factory=dict)
    #: float32 [keep, n_k, D, C]: J of the policy at the first window steps (``synthesize`` with
    #: ``keep``; 0 where the window MDP cannot reach), None otherwise
    J_steps: np.ndarray | None = None
    #: what the plan cost (``plan_cost``): ``synth_s`` and the window MDP's ``WindowModel.stats()``
    cost: dict = field(default_factory=dict)

    @property
    def follows_safe(self) -> bool:
        """The plan sails pi_safe: aborted without a fallback policy."""
        return self.aborted and self.fallback in ("", "safe")

    @property
    def lowest_loss(self) -> float:
        k, d, c = self.s0
        return float(1.0 - self.V_safe[0, d, c])

    def action(self, t: int, k: int, d: int, c: int, rng: np.random.Generator | None = None) -> int:
        """Action at window step t; pi_safe after an abort or past the window."""
        H = self.pi_safe.shape[0]
        t = min(t, H - 1)
        if self.follows_safe:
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
    Js: np.ndarray | None = None    # float32 [keep, nk, D, C]: J at the first ``keep`` steps


def _gather(V: np.ndarray, kp: np.ndarray) -> np.ndarray:
    """[nk, D, C] -> [n_mask * D * C, nk]: the value after a transition into
    (mask, d', c') from automaton state k."""
    G = V[kp]                                   # [nk, n_mask, D, C]
    return G.reshape(kp.shape[0], -1).T


def solve_lagrange(model: WindowModel, prog: Progress, mu: float, gamma: float = 1.0,
                   shield: tuple[np.ndarray, np.ndarray, float] | None = None,
                   H: int | None = None, time_weight: float = 0.0, keep: int = 0) -> _Sol:
    """Maximise J - (time_weight / H) * E[T] - mu Pr(lost) (mu = inf: Pr(lost)
    first, then J - (time_weight / H) * E[T]). ``shield`` = (V_safe, pi_safe,
    threshold): where V_safe < threshold the action is pi_safe. ``keep`` > 0 also keeps
    J at the first ``keep`` window steps (``Js``)."""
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
    keep = min(keep, H)
    Js = np.empty((keep, nk, D, C), dtype=np.float32) if keep else None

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
        if t < keep:
            Js[t] = J
    return _Sol(pol, J, M, L, T_exp, Js)


def plan_cost(model: WindowModel, t0: float) -> dict:
    """What a window plan cost: ``synth_s``, the seconds since ``perf_counter()`` was ``t0``
    (the synthesis, the model already built or loaded), and the model's ``stats()``."""
    return dict(synth_s=round(time.perf_counter() - t0, 4), **model.stats())


def synthesize(model: WindowModel, prog: Progress, s0: tuple[int, int, int], delta: float,
               gamma: float = 1.0, iters: int = 14, shield: bool = True,
               exec_steps: int | None = None, time_weight: float = 0.0, keep: int = 0,
               fallback: str = "safe", slack: float = 0.01,
               harbour: Progress | None = None) -> WindowPlan:
    """The constrained policy for one window from s0 = (k, d, c) at t = 0: the
    smallest mu on ``MU_GRID`` (then bisected) whose shielded policy has
    Pr(lost) <= delta. Aborts when V_safe(s0) < 1 - delta; the aborted window sails
    ``fallback``: "safe" = pi_safe; "lexicographic" = the same synthesis with the bound
    (and the shield) relaxed to the lowest achievable loss 1 - V_safe(s0) + ``slack``, so
    the best mission policy among the (near-)safest; "harbour" = that, with the progress
    ``harbour`` (``Progress.for_harbour``: reach the base) instead of ``prog``. ``keep``
    > 0 also keeps J of the chosen policy at the first ``keep`` window steps
    (``plan.J_steps``, one more solve with the chosen mu)."""
    if fallback not in FALLBACKS:
        raise ValueError(f"unknown fallback: {fallback!r}")
    k0, d0, c0 = s0
    V, pi = solve_safety(model)
    plan = WindowPlan(model.issue, delta, s0, V, pi)
    if k0 >= prog.n_cp:
        plan.policy = np.full((model.horizon, prog.n_k, model.n_damage, model.n_cells), model.wait,
                              dtype=np.int8)
        plan.pr_mis, plan.value = 1.0, 1.0
        return plan
    bound = delta
    if V[0, d0, c0] < 1.0 - delta:
        lowest = float(1 - V[0, d0, c0])
        plan.aborted = True
        plan.reason = (f"bound cannot be met: lowest loss probability "
                       f"{lowest:.4f} > delta = {delta}")
        if fallback == "safe":
            plan.pr_lost = lowest
            plan.pr_lost_exec = loss_within(model, prog, plan, exec_steps)
            return plan
        if fallback == "harbour":
            if harbour is None:
                raise ValueError("fallback 'harbour' needs the harbour progress")
            prog = harbour
        bound = min(lowest + slack, 1.0)
        plan.fallback = fallback
        plan.info["fallback_bound"] = bound
        plan.reason += f"; {fallback} fallback within loss {bound:.4f}"
    _constrained(model, prog, plan, bound, gamma, iters, shield, exec_steps, time_weight, keep)
    return plan


def _constrained(model: WindowModel, prog: Progress, plan: WindowPlan, bound: float, gamma: float,
                 iters: int, shield: bool, exec_steps: int | None, time_weight: float, keep: int) -> None:
    """Steps 2-3 of the synthesis into ``plan``: the shielded Lagrangian policy with the
    smallest mu whose Pr(lost) from s0 is at most ``bound`` (the shield: pi_safe where
    V_safe < 1 - bound)."""
    k0, d0, c0 = plan.s0
    V, pi = plan.V_safe, plan.pi_safe
    sh = (V, pi, 1.0 - bound) if shield else None
    cache: dict[float, _Sol] = {}

    def run(mu: float) -> _Sol:
        if mu not in cache:
            cache[mu] = solve_lagrange(model, prog, mu, gamma, sh, time_weight=time_weight)
        return cache[mu]

    def loss(mu: float) -> float:
        return float(run(mu).L[k0, d0, c0])

    lo, hi = None, None
    for mu in MU_GRID:
        if loss(mu) <= bound:
            hi = mu
            break
        lo = mu
    if hi is None:
        hi = INF
    elif lo is not None:
        a = max(lo, hi * 1e-3)
        for _ in range(iters):
            mid = np.sqrt(a * hi) if a > 0 else 0.5 * hi
            if loss(mid) <= bound:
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
    plan.pr_lost_exec = loss_within(model, prog, plan, exec_steps)
    if keep:
        plan.J_steps = solve_lagrange(model, prog, hi, gamma, sh, time_weight=time_weight, keep=keep).Js


# --- checks ------------------------------------------------------------------------------
def forward_eval(model: WindowModel, prog: Progress, plan: WindowPlan,
                 steps: int | None = None, cells: bool = False) -> dict:
    """Exact Pr(done), Pr(lost) of the plan from s0 within ``steps`` (default
    the window), by pushing the state distribution forward. With ``cells``,
    also ``"cells"``: [steps + 1, C], the probability that the drone is in each
    MDP cell at each step (alive or done; the plan's planned whereabouts)."""
    D, C, A, nk, m = model.n_damage, model.n_cells, model.n_actions, prog.n_k, prog.n_cp
    H = model.horizon if steps is None else min(steps, model.horizon)
    k0, d0, c0 = plan.s0
    dist = np.zeros((nk, D, C))
    dist[k0, d0, c0] = 1.0
    lost = 0.0
    exp_steps = 0.0
    where = [dist.sum(axis=(0, 1))] if cells else None
    for t in range(H):
        exp_steps += 1.0 - float(dist[m].sum())
        W = np.zeros((m, A, D, C))
        if plan.follows_safe:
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
        if where is not None:
            where.append(dist.sum(axis=(0, 1)))
    out = {"mission": float(dist[m].sum()), "lost": float(lost),
           "alive": float(dist[:m].sum()), "expected_steps": float(exp_steps), "dist": dist}
    if where is not None:
        out["cells"] = np.array(where)
    return out


def loss_within(model, prog, plan, steps) -> float:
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
