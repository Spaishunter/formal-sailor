"""Optional simple-regret planner: BRUE and BRUE(alpha) (Feldman & Domshlak, JAIR 2014).

Uses MCTS^2e separation of exploration and estimation with reverse round-robin
switching depth ``sigma(n) = H - ((n - 1) mod H)``, updating empirical values
only at ``sigma`` with step size ``1 / n^(1 - alpha)`` under scalarized payoff
``J - (time_weight / H) * T - mu * 1[lost]``.
"""

from __future__ import annotations

import time

import numpy as np

from ...baselines.base import State, register
from ..base.abstraction import WindowModel
from ..base.policy import MDPPolicy
from ..base.synth import Progress, WindowPlan, _order, plan_cost, solve_safety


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


@register(baseline=False)
class BRUEPolicy(MDPPolicy):
    """Online BRUE / BRUE(alpha) on the daily window MDP: a child of ``MDPPolicy``.
    The window plan holds only the safety values (shield and abort); the action
    comes from ``brue_plan`` at every MDP step."""

    name = "brue"

    def __init__(self, n_samples: int = 2000, mu: float = 10.0, alpha: float = 0.0,
                 shield: bool = True, seed: int = 0):
        self.n_samples, self.mu, self.alpha = int(n_samples), float(mu), float(alpha)
        self.shield = bool(shield)
        super().__init__(seed)

    def reset(self) -> None:
        super().reset()
        self._model = None
        self._sampler = None

    def window_plan(self, ctx, s: State, s0):
        model = ctx.session.model(ctx.issue, s0[2])
        t0 = time.perf_counter()
        V, pi = solve_safety(model)
        delta = ctx.sc.plan_delta
        lowest = float(1.0 - V[0, s0[1], s0[2]])
        aborted = (self._aborted and ctx.sc.abort_final) or bool(V[0, s0[1], s0[2]] < 1.0 - delta)
        self._model, self._sampler = model, _RowSampler(model)
        plan = WindowPlan(model.issue, delta, s0, V, pi, mu=self.mu, aborted=aborted, method="brue",
                          reason=f"bound cannot be met: lowest loss probability {lowest:.4f} > delta = {delta}"
                          if aborted else "")
        plan.pr_lost = lowest
        plan.cost = plan_cost(model, t0)
        return plan

    def choose(self, ctx, s: State) -> int:
        p = self.plan
        t_w = min(s.t_window, p.pi_safe.shape[0] - 1)
        if p.aborted or (self.shield and not p.in_region(t_w, s.d, s.c)):
            return int(p.pi_safe[t_w, s.d, s.c])
        a, _ = brue_plan(self._model, ctx.session.prog, (s.k, s.d, s.c), n_samples=self.n_samples,
                         mu=self.mu, gamma=ctx.sc.time_discount, time_weight=ctx.sc.time_weight,
                         alpha=self.alpha, t0=t_w, rng=self.rng, sampler=self._sampler)
        return a
