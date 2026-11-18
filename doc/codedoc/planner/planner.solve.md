---
tags: [codedoc, planner]
source: src/planners/planner/solve.py
---

# planner.solve

Part of [planner](planner.md).

## Purpose

Backward induction on the product of the MDP with the mission automaton: return values, the recoverable region, the shielded Lagrangian synthesis, the almost-sure region, and two independent checks of the result.

## Public API

### Mission

The DFA for φ_mis: `Mission(checkpoints, windows, horizon)`, `from_scenario(rs)`, `return_only(H)`. States `k = 0 .. n_cp` (checkpoints visited), `failed = n_cp + 1`. `next_k(t, C)` gives the state after arriving in each cell at step t: advance if the cell belongs to the next checkpoint and t is inside its window, fail once that window has closed.

### solve

`solve(model, mission, mu=0, objective="lagrange", shield=None, store=True, store_values=False, tie_eps=0, goal=None) -> Solution`

Maximises Pr(mis) + μ Pr(ret) (μ = `LEXICOGRAPHIC` = ∞: return first), or Pr(ret) with `objective="return"`. Docking pays 1 to Pr(ret) and, with k = n_cp, 1 to Pr(mis); *lost* and the horizon pay 0. Ties go to the higher Pr(ret), then dock, wait, headings. `Solution`: `policy` (int8 [H, n_k, n_w, 4, C], action ids 0..K−1 headings, K wait, K+1 dock), optional value arrays, `v0_mis`, `v0_ret` at t = 0, `at(k, w, d, c)`.

### Near-tie breaking

With `tie_eps` > 0 and `goal = goal_cost(rs, mission)` (distance in cells from each cell to the goal of automaton state k: the next checkpoint, or the base), the solver also propagates the expected summed goal distance over the remaining steps (lost: the largest distance for every remaining step; docking: 0). Among the actions whose objective is within `tie_eps` of the best it takes the one with the smallest expected distance.

Why: the objective only asks whether each checkpoint is reached inside its window, not how fast. With time to spare, many actions are equal up to the Monte Carlo noise of P_CD (≈ 10⁻³); on the 8-sector demo a median 7 of 17 actions were within 10⁻³ at the policy's into-the-wind choices. A plain argmax then picks among them almost at random, which shows as aimless zig-zag and headings into the wind. The values (`v0_mis`, `v0_ret`) are those of the policy actually chosen, so the return constraint is still checked exactly; Pr(mis) can lose at most `tie_eps` per step (in practice far less).

Effect on the 8-sector demo (`tie_eps` = 0.001): with the earlier 6 km checkpoint radius, Pr(mis) predicted 0.5–1 point lower, simulated level b 95/99 % vs 93/97 %, level c 62/85 % vs 62/83 %; with the 1 km pass rule, level b 95/99 % vs 93/95 %, level c 57/77 % vs 66/79 % (47 test missions, so ±14 points). It does **not** reduce the time spent pointing into the wind (23.5 % vs 21.5 % of sailing time): ranking by goal distance prefers headings aimed at an upwind goal, and holding station in the checkpoint with a no-go heading. Most of the remaining stalling comes from the 45° wind sector being too coarse ([planner.execute › Gotchas](planner.execute.md#gotchas)).

### Return values and shield

`solve_return(model, H) -> (Shield, Solution)`: V_ret*[t, w, d, c] and π_ret. `Shield(V_ret, pi_ret, p)` is the runtime monitor: in states with V_ret* < p the policy is π_ret.

### Synthesis

| Function | Meaning |
|---|---|
| `synthesize_all(model, mission, p, k0, ret, min_mission=1e-3, tie=None)` | per departure state w0: smallest μ (grid `MU_GRID`, then bisection) whose **shielded** policy has Pr(ret) ≥ p at s0 = (0, k0, w0, 0, base); returns `Synthesis` objects. `tie = dict(tie_eps=…, goal=…)` goes to every `solve` ([Near-tie breaking](#near-tie-breaking)) |
| `synthesize(...)` | the same for one w0 |
| `depart_value(model, V_ret, w0)` | best return probability over actions that leave the base |
| `tradeoff(model, mission, ps, k0, ret)` | Pr(mis) [p, w0] at the smallest grid μ meeting each p |

`Synthesis`: `feasible`, `v_ret_max` (= V_ret(s0)), `v_ret_depart`, `mu`, `pr_mis`, `pr_ret`, `mis_max` (Pr(mis) at μ = 0), `start`, `reason`, `solution`.

### Checks and the almost-sure region

| Function | Meaning |
|---|---|
| `forward_eval(model, sol, w0, k0)` | exact Pr(mission/home/lost/timeout) by pushing the distribution forward; equals the backward values |
| `simulate_mdp(model, sol, w0, k0, n, rng)` | Monte Carlo inside the MDP (evaluation level a) |
| `almost_sure_region(model, H)` | bool [n_w, 4, C] at t = 0: some policy returns with probability 1, as a graph fixed point on `model.support` (or the non-zeros of T); a state is safe only if it is safe for every next weather state |

## How it works

Per step t: E[V_{t+1}] over the next weather state (P_W), remap by `next_k(t + 1)`, then one sparse product `T[w] @ U` per weather state for all actions, damage levels, cells and automaton states at once (Pr(mis) and Pr(ret) side by side). The shield replaces the chosen action where V_ret* < p. One backward pass gives the values for every s0, so `synthesize_all` caches solves by μ and shares them across departure states.

## Gotchas

- V_ret(s0) is 1 whenever the drone may dock at departure, so the proposal's feasibility test never fails on its own. The planner refuses to start when the constrained Pr(mission) is not above `min_mission`; `v_ret_depart` shows the return probability of actually leaving.
- The policy is deterministic; the exact optimum of the constrained problem may randomise between two policies, so the result is slightly conservative (as stated in the proposal).
- The monitor is per state, not latched: if V_ret* climbs back above p (for example after a repair), the mission policy resumes.

## Tests

`test_return_values_on_a_line`, `test_mission_values_and_lagrangian_tradeoff`, `test_solver_matches_dense_reference` (an independent dense implementation), `test_solver_matches_pymdptoolbox` (skipped unless `pymdptoolbox` is installed), `test_almost_sure_region_on_a_line`, `test_mission_automaton`, `test_synthesis_meets_the_constraint_exactly`, `test_near_tie_breaking_keeps_the_guarantee`. See [testing](../reference/testing.md).

## Related

[planner.estimate](planner.estimate.md) · [planner.execute](planner.execute.md)
