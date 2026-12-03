---
tags: [codedoc, rhplan]
source: src/planners/rhplan/synth.py
---

# rhplan.synth

Part of [rhplan](rhplan.md).

## Purpose

Synthesis within one window (proposal, "Synthesis within one window"): safety values and the abort test, the risk-bounded region as a shield, the Lagrangian policy with bisection on μ, the exact LP, the almost-sure region, and an exact forward check.

## Public API

### Mission automaton and terminal value

`Progress.build(rs, sc, cell_km, start_cell=None)`: `kp` (int [m + 1, 2^m]: automaton state after passing the checkpoints of a mask, in order), `terminal` (float [m + 1, C]), `start_k` (the start cell may already be checkpoint 1), `n_k = m + 1`. k = m is *done*: absorbing, value 1, no further risk.

The terminal value scores where a window ends, so the planner does not trade away progress beyond its forecast: θ · (k + frac_k(c)) / m, with dist_k the distance **over water** (8-neighbour Dijkstra, `water_distances`) to checkpoint k + 1 and leg_k the length of that leg. `sc.progress_mode` selects `frac_k(c)`: `clip` (`clip(1 − dist_k / leg_k, 0, 1)`), `potential` (`1 / (1 + dist_k / leg_k)`, non-zero even past `leg_k`), `milestones` (`potential` quantized into 4 intermediate bands), or `none` (0 for all k < m). θ = `terminal_weight` < 1, so finishing always beats being close.

### Values and policy

| Function | Meaning |
|---|---|
| `solve_safety(model)` | V_safe [H + 1, D, C] = max Pr(not lost until the window ends) and π_safe (ties: wait) |
| `solve_lagrange(model, prog, mu, gamma, shield)` | backward induction maximising J − μ Pr(lost) (μ = ∞: Pr(lost) first); J = E[γ^τ_done] + γ^H · terminal, with γ per `step_hours`: `step_discounts(model, gamma)` gives γ^(length / `step_hours`) per step, so longer late steps discount more ([rhplan.abstraction › Longer steps after the executed part](rhplan.abstraction.md#longer-steps-after-the-executed-part)); `solve_lp` uses the same discounts. Returns the policy [H, n_k, D, C] and J, Pr(mis), Pr(lost) at t = 0 |
| `synthesize(model, prog, s0, delta, gamma, exec_steps)` | the plan for s0 = (k, d, c) at t = 0 |
| `solve_lp(model, prog, s0, delta, gamma, shield, exec_steps, p_min, lp_method)` | the exact randomised optimum (HiGHS) |
| `forward_eval(model, prog, plan, steps)` | exact Pr(done), Pr(lost) within `steps` by pushing the distribution forward |
| `pareto_sweep(model, prog, s0, mus, time_weights, gamma, step_hours)` | sweeps `(mu, time_weight)` and returns deduplicated points marked `dominated` over `(min pr_lost, min expected_steps, max value)` |
| `almost_sure_safe(model)` | bool [H + 1, D, C] on the support of `T0` |
| `sample_step(model, t, a, d, c, rng)` | one transition inside the MDP (level a) |

`WindowPlan`: `policy` or `probs` (LP), `V_safe`, `pi_safe`, `delta`, `s0`, `mu`, `aborted`, `reason`, `pr_mis`, `pr_lost`, `value`, `expected_steps`, `pr_lost_exec` (Pr(lost) during the executed part, for the carried budget), `lowest_loss` (= 1 − V_safe(s0)), `info` (Pr(mis) and Pr(lost) at μ = 0, plus `weighted_value`). `action(t, k, d, c, rng)` gives π_safe after an abort; `in_region(t, d, c)` tells whether the state is in R_δ.

### Shield

R_δ = {V_safe ≥ 1 − δ} is not invariant (every action carries some risk), so it is used as the runtime monitor and built into the policy: wherever V_safe(t, d, c) < 1 − δ the action is π_safe. The probabilities reported are those of the shielded policy, i.e. of the controller that runs.

### Synthesis steps

1. `solve_safety`; if V_safe(s0) < 1 − δ: **abort** (`aborted`, π_safe, `pr_lost` = lowest achievable loss).
2. Smallest μ on `MU_GRID` (0, 10⁻² … 10⁶) with Pr(lost) ≤ δ, then 14 geometric bisection steps. μ = ∞ always meets the bound once step 1 passed.
3. The policy at that μ; `pr_lost_exec` by `forward_eval` over `exec_steps`.

### Almost-sure region

With λ0 = 0 a damage event is possible only where the weather hazard is positive, and the Poisson weights of `T0` are computed, not sampled, so its zero pattern is exact. A state is almost-surely safe if some action keeps every possible successor non-lost and almost-surely safe until the end of the window (graph fixed point). Almost-sure ⇒ V_safe = 1 under λ0 = 0; with λ0 > 0 R_δ may be larger (it accepts risk ≤ δ) or smaller (background risk).

## Gotchas

- The Lagrangian policy is deterministic, so it may stay below the bound where the exact optimum mixes two policies: it is slightly conservative. `solve_lp` gives the exact optimum and spends the whole budget (`test_synthesis_meets_the_bound_and_lp_is_exact`).
- `solve_lp` builds the LP on the states reachable from s0. It is slow at scale (≈ 5 s for 26 k variables), so use it for small windows. `p_min` drops flow coefficients below 1e-10 (badly conditioned); loss coefficients stay exact.
- V_safe ignores *done* (a finished mission takes no more risk), so it is a lower bound for those states.

## Tests

`test_lagrange_matches_dense_reference` (an independent recursion over explicit states, μ ∈ {0, 0.5, 5, ∞}), `test_safety_values_on_the_line`, `test_synthesis_meets_the_bound_and_lp_is_exact`, `test_abort_when_the_bound_cannot_be_met`, `test_shield_follows_the_safest_policy_outside_r_delta`, `test_almost_sure_region_on_the_line`, `test_progress_counter_and_terminal_value`, `test_step_discounts_scale_with_the_step_length`. See [testing](../reference/testing.md).

## Related

[rhplan.abstraction](rhplan.abstraction.md) · [rhplan.runner](rhplan.runner.md) · [planner.solve](../planner/planner.solve.md)
