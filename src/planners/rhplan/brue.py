"""Optional simple-regret planner: BRUE and BRUE(alpha) (Feldman & Domshlak, JAIR 2014).

Uses MCTS^2e separation of exploration and estimation with reverse round-robin
switching depth ``sigma(n) = H - ((n - 1) mod H)``, updating empirical values
only at ``sigma`` with step size ``1 / n^(1 - alpha)`` under scalarized payoff
``J - (time_weight / H) * T - mu * 1[lost]``.
"""

from __future__ import annotations

import numpy as np

from simulator.engine.simulation import Simulation
from simulator.utils.navigation import hold_into_wind
from .abstraction import WindowModel
from .runner import Context, Controller, State
from .synth import Progress, WindowPlan, _order, solve_safety


class _RowSampler:
    def __init__(self, model: WindowModel):
        self.model = model
        self._cache: dict[tuple[int, int], tuple[np.ndarray, np.ndarray]] = {}

    def sample(self, t: int, row: int, rng: np.random.Generator) -> tuple[int, int, int] | None:
        entry = self._cache.get((t, row))
        if entry is None:
            r = self.model.T[t].getrow(row)
            tot = float(r.data.sum())
            cdf = np.cumsum(r.data / tot) if tot > 0.0 else np.ones_like(r.data)
            cdf[-1] = 1.0
            entry = (r.indices, cdf)
            self._cache[(t, row)] = entry
        idx, cdf = entry
        pos = min(int(np.searchsorted(cdf, rng.random(), side="right")), idx.size - 1)
        return self.model.outcome(int(idx[pos]))


def _tie_argmax(values: np.ndarray, order: np.ndarray, mask: np.ndarray) -> int:
    ord_valid = [int(a) for a in order if mask[a]]
    if not ord_valid:
        return int(order[0])
    return int(ord_valid[int(np.argmax([values[a] for a in ord_valid]))])


def brue_plan(
    model: WindowModel,
    prog: Progress,
    s0: tuple[int, int, int],
    n_samples: int = 2000,
    mu: float = 10.0,
    gamma: float = 1.0,
    time_weight: float = 0.0,
    alpha: float = 0.0,
    t0: int = 0,
    rng: np.random.Generator | None = None,
    sampler: _RowSampler | None = None,
) -> tuple[int, np.ndarray]:
    """Run BRUE / BRUE(alpha) from ``s0 = (k, d, c)`` at step ``t0``; returns ``(best_action, q_root)``."""
    rng = rng or np.random.default_rng()
    A, H = model.n_actions, model.horizon - t0
    k0, d0, c0 = s0
    order = _order(model)
    if k0 >= prog.n_cp or H <= 0:
        return int(model.wait), np.zeros(A)

    sampler = sampler or _RowSampler(model)
    step_cost = float(time_weight) / max(model.horizon, 1)
    root = (0, k0, d0, c0)
    counts: dict[tuple[int, int, int, int], np.ndarray] = {root: np.zeros(A, dtype=int)}
    q_hat: dict[tuple[int, int, int, int], np.ndarray] = {root: np.zeros(A, dtype=float)}

    for i in range(1, int(n_samples) + 1):
        sigma = (H - 1) - ((i - 1) % H)
        k, d, c = k0, d0, c0
        node_sigma, a_sigma, G, alive = None, 0, 0.0, True

        for rel_t in range(H):
            node = (rel_t, k, d, c)
            if rel_t < sigma:
                a = int(rng.integers(A))
            elif rel_t == sigma:
                cnt = counts.setdefault(node, np.zeros(A, dtype=int))
                q_hat.setdefault(node, np.zeros(A, dtype=float))
                a = int(rng.choice(np.flatnonzero(cnt == cnt.min())))
                node_sigma, a_sigma = node, a
            else:
                cnt = counts.get(node)
                a = int(rng.integers(A)) if cnt is None or cnt.sum() == 0 else _tie_argmax(q_hat[node], order, cnt > 0)

            out = sampler.sample(t0 + rel_t, model.row(a, d, c), rng)
            if rel_t >= sigma:
                G -= step_cost
            if out is None:
                if rel_t >= sigma:
                    G -= float(mu) + (H - 1 - rel_t) * step_cost
                alive = False
                break
            mask, d, c = out
            k = int(prog.kp[k, mask])
            if k >= prog.n_cp:
                if rel_t >= sigma:
                    G += gamma ** (rel_t + 1 - sigma)
                alive = False
                break

        if alive and node_sigma is not None:
            G += (gamma ** (H - sigma)) * float(prog.terminal[k, c])
        if node_sigma is not None:
            counts[node_sigma][a_sigma] += 1
            lr = 1.0 / (float(counts[node_sigma][a_sigma]) ** (1.0 - float(alpha)))
            q_hat[node_sigma][a_sigma] += lr * (G - q_hat[node_sigma][a_sigma])

    best_a = _tie_argmax(q_hat[root], order, counts[root] > 0) if counts[root].sum() > 0 else int(model.wait)
    return best_a, q_hat[root].copy()


class BRUEController(Controller):
    """Online BRUE / BRUE(alpha) controller operating on the daily window MDP."""

    name = "brue"

    def __init__(self, n_samples: int = 2000, mu: float = 10.0, alpha: float = 0.0,
                 shield: bool = True, seed: int = 0):
        self.n_samples, self.mu, self.alpha = int(n_samples), float(mu), float(alpha)
        self.shield, self.rng = bool(shield), np.random.default_rng(seed)
        self.reset()

    def reset(self) -> None:
        self.plan: WindowPlan | None = None
        self._model = None
        self._sampler = None
        self._aborted = False
        self.monitor_steps = 0
        self.action, self.mode = "", "wait"

    @property
    def aborted(self) -> bool:
        return self._aborted

    def replan(self, ctx: Context, s: State) -> None:
        s0 = (s.k, s.d, max(s.c, 0))
        model = ctx.store.get(ctx.issue, s0[2])
        V, pi = solve_safety(model)
        delta = ctx.sc.plan_delta
        aborted = self._aborted or (V[0, s0[1], s0[2]] < 1.0 - delta)
        if aborted:
            self._aborted = True
        self._model, self._sampler = model, _RowSampler(model)
        self.plan = WindowPlan(model.issue, delta, s0, V, pi, mu=self.mu, aborted=aborted, method="brue")
        ctx.windows.append(dict(issue=str(ctx.issue)[:16], step=s.step, k=s.k, d=s.d, delta=delta,
                                mu=self.mu, pr_mis=0.0, pr_lost=float(1.0 - V[0, s0[1], s0[2]]),
                                pr_lost_exec=0.0, lowest_loss=self.plan.lowest_loss,
                                aborted=aborted, value=0.0))

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        if not s.boundary:
            if self.mode == "wait":
                hold_into_wind(sim)
            return
        if s.c < 0:
            self.mode, self.action = "wait", "wait (outside the MDP cells)"
            hold_into_wind(sim)
            return
        p = self.plan
        t_w = min(s.t_window, p.pi_safe.shape[0] - 1)
        if not p.in_region(t_w, s.d, s.c):
            self.monitor_steps += 1
        if p.aborted or (self.shield and not p.in_region(t_w, s.d, s.c)):
            a = int(p.pi_safe[t_w, s.d, s.c])
        else:
            a, _ = brue_plan(self._model, ctx.planner.prog, (s.k, s.d, s.c), n_samples=self.n_samples,
                             mu=self.mu, gamma=ctx.sc.time_discount, time_weight=ctx.sc.time_weight,
                             alpha=self.alpha, t0=t_w, rng=self.rng, sampler=self._sampler)
        if a == ctx.sc.n_headings:
            self.mode, self.action = "wait", "wait"
            hold_into_wind(sim)
        else:
            h = float(ctx.sc.headings_deg[a])
            self.mode, self.action = "heading", f"heading {h:.0f} deg"
            sim.moored = False
            sim.vessel.set_control("heading", h)
