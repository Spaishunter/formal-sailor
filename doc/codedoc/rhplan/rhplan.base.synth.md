---
tags: [codedoc, rhplan]
source: src/planners/rhplan/base/synth.py
---

# rhplan.base.synth

Part of [rhplan](rhplan.md).

## Purpose

Synthesis within one window (proposal, "Synthesis within one window"): safety values and the abort test, the risk-bounded region as a shield, the Lagrangian policy with bisection on μ, the almost-sure region, and an exact forward check. The exact LP and the Pareto sweep are extensions ([rhplan.extensions.lp](rhplan.extensions.lp.md), [rhplan.extensions.pareto](rhplan.extensions.pareto.md)).

## Public API

### Mission automaton and terminal value

`Progress.build(rs, sc, cell_km, start_cell=None)`: `kp` (int [m + 1, 2^m]: automaton state after passing the checkpoints of a mask, in order), `terminal` (float [m + 1, C]), `start_k` (the start cell may already be checkpoint 1), `n_k = m + 1`. k = m is *done*: absorbing, value 1, no further risk.

The terminal value scores where a window ends, so the planner does not trade away progress beyond its forecast: θ · (k + frac_k(c)) / m, with dist_k the distance **over water** (8-neighbour Dijkstra, `water_distances` of [planners.utils.geometry](../planners-utils/planners.utils.geometry.md)) to checkpoint k + 1 and leg_k the length of that leg. `sc.progress_mode` selects `frac_k(c)`: `clip` (`clip(1 − dist_k / leg_k, 0, 1)`), `potential` (`1 / (1 + dist_k / leg_k)`, non-zero even past `leg_k`), `milestones` (`potential` quantized into 4 intermediate bands), or `none` (0 for all k < m). θ = `terminal_weight` < 1, so finishing always beats being close. `Progress` keeps `dist` (float [m, C]), `leg` (float [m]) and `theta` for the progress states.

### Progress states

The professor's suggestion for long missions: give every window an intermediate goal it can reach, instead of only a nudge towards a checkpoint it cannot see. The **progress state** of a window that starts in (k, c) is `subgoal(k, c, leg_km)`: the water cells at least `leg_km` (`sc.subgoal_leg_km`) closer over water to checkpoint k than c, and at least the checkpoint itself (empty when k = m). With `progress_mode = "subgoal"`, `for_window(k, c, leg_km)` replaces row k of `terminal`: ending the window in the progress state is worth θ · (k + `SUBGOAL_VALUE`) / m (half a leg), elsewhere θ · (k + `SUBGOAL_SHAPING` · clip frac) / m (at most a tenth of a leg), and rows > k (checkpoint k passed) keep their "clip" values, which are higher. So within the loss bound the plan maximises Pr(reaching the progress state by the window's end), and only then the distance to go. A window is one leg of the mission: the whole mission is a chain of such legs, each with its own probability.

`pr_progress(model, prog, plan, goal, steps=None) -> float`: Pr(the drone is alive after `steps` steps (default: the window's end) and in `goal` or past checkpoint k0), by `forward_eval` (an aborted plan: π_safe). `RHSession` stores it as `WindowPlan.pr_progress` for every progress mode, so the modes can be compared on the same events, and over the executed part (`replan_steps`) as `WindowPlan.pr_progress_exec`: the probability of the leg the mission actually sails before the next replan. The missions record whether each leg made it (`progressed`, [rhplan.base.policy](rhplan.base.policy.md)); `scripts/progress_calibration.py` compares the two ([evaluation › Per-leg progress calibration](../evaluation/evaluation.md#per-leg-progress-calibration)).

**Measured (8 test maps × 5 seeds, level c):** `subgoal` is not the default because it did not beat `clip` there. With 2-day windows the two modes gave the same outcomes on every map (success 0.95). With 1-day windows `subgoal` lost more (success 0.875, loss 0.125, against 0.90 and 0.075): better on `reef_current` (0.6 vs 0.2), worse on `maze` (0.4 vs 1.0; 0.8 with `subgoal_km: 43`). The progress state is defined by water distance and ignores the weather, so on `maze` it pulls the drone onto the short route past the walls and the squall instead of the longer safe one. A weather-aware progress state (below) addresses this.

**Weather-aware progress states** (`subgoal_risk_km` > 0, `RHSession.window_dist`): the distance to the checkpoint is measured with every km through a cell costing 1 + `subgoal_risk_km` · λ(c) / v, where λ(c) is the planner's damage rate (events per hour, `hazard_grid` of the model vessel, beam factor ½) under the window's forecast, averaged over the window, and v = `SUBGOAL_MPS`. A storm thus counts as `subgoal_risk_km` km of detour per expected damage event, and the progress state lies along the safe route. On `maze` (squall cells λ ≈ 1.6 per hour) the progress state moves from the cells past the squall to the rooms of the long route. Measured on the same maps and seeds with `subgoal_risk_km: 100`: 1-day windows, success 0.925 and loss 0.075 (water-distance `subgoal` 0.875 and 0.125, `clip` 0.90 and 0.075): `maze` 1.0 (0.4 before), `reef_current` 0.6 (`clip` 0.2), `storm_window` 0.8 (one drone lost to damage that `clip` brought through); 2-day windows unchanged at 0.95. So weighting by the weather removes the `maze` failure, but the gain over `clip` (one mission in 40) is within noise on these short missions; `subgoal` stays opt-in.

### Values and policy

| Function | Meaning |
|---|---|
| `solve_safety(model)` | V_safe [H + 1, D, C] = max Pr(not lost until the window ends) and π_safe (ties: wait) |
| `solve_lagrange(model, prog, mu, gamma, shield)` | backward induction maximising J − μ Pr(lost) (μ = ∞: Pr(lost) first); J = E[γ^τ_done] + γ^H · terminal, with γ per `step_hours`: `step_discounts(model, gamma)` gives γ^(length / `step_hours`) per step, so longer late steps discount more ([rhplan.base.abstraction › Longer steps after the executed part](rhplan.base.abstraction.md#longer-steps-after-the-executed-part)); the LP uses the same discounts. Returns the policy [H, n_k, D, C] and J, Pr(mis), Pr(lost) at t = 0 |
| `synthesize(model, prog, s0, delta, gamma, exec_steps)` | the plan for s0 = (k, d, c) at t = 0 |
| `forward_eval(model, prog, plan, steps, cells=False)` | exact Pr(done), Pr(lost) within `steps` by pushing the distribution forward; with `cells`, also `cells` `[steps + 1, C]`: the probability of the drone being in each MDP cell at each step (alive or done) |
| `loss_within(model, prog, plan, steps)` | Pr(lost) within the first `steps` steps under a plan (the executed part; `plan.pr_lost` when `steps` is None); used by the LP too |
| `almost_sure_safe(model)` | bool [H + 1, D, C] on the support of `T0` |
| `sample_step(model, t, a, d, c, rng)` | one transition inside the MDP (level a) |

`WindowPlan`: `policy` or `probs` (the LP of [rhplan.extensions.lp](rhplan.extensions.lp.md)), `V_safe`, `pi_safe`, `delta`, `s0`, `mu`, `aborted`, `reason`, `pr_mis`, `pr_lost`, `value`, `expected_steps`, `pr_lost_exec` (Pr(lost) during the executed part, for the carried budget), `lowest_loss` (= 1 − V_safe(s0)), `info` (Pr(mis) and Pr(lost) at μ = 0, plus `weighted_value`), `J_steps` (float32 `[keep, n_k, D, C]`: J of the policy at the first `keep` window steps, 0 where the model cannot reach; `synthesize(..., keep=keep)` solves once more with the chosen μ and the same shield, None otherwise, for aborted or finished plans and the LP; `RHPolicy` records it for `eval-policy`'s value maps), `cost` (`plan_cost(model, t0)`: `synth_s`, the seconds since `t0`, and the model's `stats()`). `action(t, k, d, c, rng)` gives π_safe after an abort; `in_region(t, d, c)` tells whether the state is in R_δ.

### Shield

R_δ = {V_safe ≥ 1 − δ} is not invariant (every action carries some risk), so it is used as the runtime monitor and built into the policy: wherever V_safe(t, d, c) < 1 − δ the action is π_safe. The probabilities reported are those of the shielded policy, i.e. of the controller that runs.

### Synthesis steps

1. `solve_safety`; if V_safe(s0) < 1 − δ: **abort** (`aborted`, π_safe, `pr_lost` = lowest achievable loss).
2. Smallest μ on `MU_GRID` (0, 10⁻² … 10⁶) with Pr(lost) ≤ δ, then 14 geometric bisection steps. μ = ∞ always meets the bound once step 1 passed.
3. The policy at that μ; `pr_lost_exec` by `forward_eval` over `exec_steps`.

### Almost-sure region

With λ0 = 0 a damage event is possible only where the weather hazard is positive, and the Poisson weights of `T0` are computed, not sampled, so its zero pattern is exact. A state is almost-surely safe if some action keeps every possible successor non-lost and almost-surely safe until the end of the window (graph fixed point). Almost-sure ⇒ V_safe = 1 under λ0 = 0; with λ0 > 0 R_δ may be larger (it accepts risk ≤ δ) or smaller (background risk).

## Gotchas

- The Lagrangian policy is deterministic, so it may stay below the bound where the exact optimum mixes two policies: it is slightly conservative ([rhplan.extensions.lp](rhplan.extensions.lp.md) gives the exact optimum).
- V_safe ignores *done* (a finished mission takes no more risk), so it is a lower bound for those states.

## Tests

`test_lagrange_matches_dense_reference` (an independent recursion over explicit states, μ ∈ {0, 0.5, 5, ∞}), `test_safety_values_on_the_line`, `test_synthesis_meets_the_bound_and_lp_is_exact`, `test_abort_when_the_bound_cannot_be_met`, `test_shield_follows_the_safest_policy_outside_r_delta`, `test_almost_sure_region_on_the_line`, `test_progress_counter_and_terminal_value`, `test_step_discounts_scale_with_the_step_length`, `test_progress_state_is_a_water_distance_level_set`, `test_subgoal_value_ranks_checkpoint_over_progress_state_over_the_rest`, `test_pr_progress_is_exact_on_the_line` (two of three moves at p = 0.8). See [testing](../reference/testing.md).

## Related

[rhplan.base.abstraction](rhplan.base.abstraction.md) · [rhplan.base.planner](rhplan.base.planner.md) · [planner.solve](../planner/planner.solve.md)
