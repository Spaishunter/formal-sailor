"""The trade-off of one window between the risk of loss, the mission time and
the value: a sweep over the Lagrange weight mu and the time weight
(``sailor-rhplan pareto``, the benchmarks' Pareto plots)."""

from __future__ import annotations

import numpy as np

from ..base.abstraction import WindowModel
from ..base.synth import INF, Progress, solve_lagrange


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
