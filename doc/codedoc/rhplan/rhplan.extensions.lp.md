---
tags: [codedoc, rhplan]
source: src/planners/rhplan/extensions/lp.py
---

# rhplan.extensions.lp

Part of [rhplan](rhplan.md).

## Purpose

The exact randomised optimum of one window: max J s.t. Pr(lost) ≤ δ as a linear program over the occupation measures x(t, s, a) of the states reachable from s0. Used with `method: "lp"` in the scenario ([rhplan.base.planner › RHPlanner](rhplan.base.planner.md#rhplanner)) and by `sailor-rhplan plan --lp`, as the cross-check of the Lagrangian synthesis ([rhplan.base.synth](rhplan.base.synth.md)).

## Public API

`solve_lp(model, prog, s0, delta, gamma=1, shield=False, exec_steps=None, max_vars=3_000_000, p_min=1e-10, lp_method="highs", time_weight=0) -> WindowPlan`: `probs` [H, n_k, D, C, A] (a randomised policy), `value`, `pr_mis`, `pr_lost`, `expected_steps`, `pr_lost_exec`, `info["lp_vars"]`. `shield=True` restricts shielded states to π_safe (the same controller class as `synthesize`). The time discount is `step_discounts` of [rhplan.base.synth](rhplan.base.synth.md#values-and-policy).

## Gotchas

- The Lagrangian policy is deterministic, so it may stay below the bound where the exact optimum mixes two policies; `solve_lp` spends the whole budget (`test_synthesis_meets_the_bound_and_lp_is_exact`).
- Slow at scale (≈ 5 s for 26 k variables with HiGHS), so use it for small windows. `p_min` drops flow coefficients below 1e-10 (badly conditioned); loss coefficients stay exact. More than `max_vars` variables raise.

## Tests

`test_synthesis_meets_the_bound_and_lp_is_exact`, `test_step_discounts_scale_with_the_step_length`, the weighted LP in `tests/test_rhplan_feedback.py`. See [testing](../reference/testing.md).

## Related

[rhplan.base.synth](rhplan.base.synth.md) · [rhplan.extensions.pareto](rhplan.extensions.pareto.md)
