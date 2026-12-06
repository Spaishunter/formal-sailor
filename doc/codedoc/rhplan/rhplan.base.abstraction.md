---
tags: [codedoc, rhplan]
source: src/planners/rhplan/base/abstraction.py
---

# rhplan.base.abstraction

Part of [rhplan](rhplan.md).

## Purpose

The time-varying MDP of one planning window, built from one forecast: P_t(c', d', visited | c, d, a) for every step t of the window.

## Public API

### build_window

`build_window(forecast, rs, sc, vessel=None, with_zero=True, horizon=None, log=None, device="numpy", gpu_chunk=3_000_000, *, origin) -> WindowModel`

The model covers only the states reachable from the cell `origin` ([Reachable states only](#reachable-states-only)). With `sc.coarsen` the steps from `sc.coarse_after_steps` on are coarse ([Coarse states after the executed part](#coarse-states-after-the-executed-part)).

`forecast` is a dataset whose first time step is the issue time ([planners.utils.forecast](../planners-utils/planners.utils.forecast.md)); `rs` the resolved scenario; `horizon` defaults to `sc.window_steps`. `device`: `numpy` ([engine.batch](../engine/engine.batch.md), one window step per call) or a PyTorch device (`auto`, `cuda`, `xpu`, `mps`, `cpu`: [engine.batch_torch](../engine/engine.batch_torch.md), all steps of the window batched, up to `gpu_chunk` rollouts per call).

### Reachable states only

This is the base version of the planner: only the states the drone can reach from `origin` (a cell index) are built; a model over all cells is no longer offered (the scenario key `reachable_only` is ignored). `reachable_cells(forecast, sc, vessel, origin, H, cx, cy, cell_km) -> (reach [H, C], v_max)`: at step t a cell counts if its centre lies within h_t · v_max + √2 · `cell_km` of the origin's centre, with h_t the start hour of step t (t · Δ with equal steps). The distance is a straight line (never longer than a path around land), √2 · `cell_km` covers where in the two cells the drone is, and v_max bounds the speed over ground: the vessel's top speed, or its best polar ratio times the strongest forecast wind if lower, plus the strongest forecast current. Rows of the other states go to *lost*.

Those states cannot be reached from the origin, so V_safe, the policy, μ, Pr(mission) and Pr(lost) at every reachable state are those of a model over all cells (tested by building one with every cell marked reachable). `meta` records `origin`, `v_max_mps`, `rollouts` and `rollouts_full`. Savings, drone at the base on day 1: 2000 km map with 20 km cells 21.2 M → 5.3 M rollouts (22 s → 5 s); 200 km map with 5 km cells 8.1 M → 7.2 M (the reachable disc covers the map after 2 to 3 steps). The figures of [rhplan.pipeline](rhplan.pipeline.md) and the "share of R_δ" counts include the unreachable states as unsafe.

### Longer steps after the executed part

With `late_step_hours` the steps after the executed part (`replan_hours`) are longer: one length per following day, e.g. `(6, 12)` turns the 24 steps of 3 h of a 3-day window into 8 × 3 h, 4 × 6 h, 2 × 12 h (`sc.step_schedule`; `step_times(sc, H) -> (start hours [H + 1], lengths [H])`). The executed part is unchanged, entry for entry, so the controller and the executed-part checks (`exec_steps`) are too. On a late step a rollout holds its heading for the whole step, and its rollouts run with `late_est_dt_s` (default `est_dt_s`). `meta["step_hours_list"]` records the lengths; [rhplan.base.synth › Values and policy](rhplan.base.synth.md#values-and-policy) scales the time discount with them.

- **States.** The window has fewer time steps, so fewer (t, k, d, c) states, transition matrices and backward passes: half the matrix memory and synthesis time for `(6, 12)`.
- **Cost.** A rollout's cost is its engine steps, (step length) / `est_dt_s`. Half as many steps twice as long cost the same, so the build only gets cheaper with a larger `late_est_dt_s`. Keep `late_est_dt_s` × top speed well below `cell_km` (600 s × 4 m/s = 2.4 km for 5 km cells).
- **Weather.** The rollouts sample the full hourly forecast along their paths; it is never averaged over a step. The weather is not part of the state, so averaging would remove no states, and it would flatten gust peaks: the hazard grows with the square of the gust excess, so an averaged forecast understates storm risk.
- **The price.** A heading held for 6 to 12 h cannot tack or turn within the step, so legs overshoot checkpoints and run towards coasts. On the demo map (`rh_synthetic.json`, issue 2025-10-03, drone at the base):

| case | steps | build numpy / cuda | synthesis | matrices | Pr(mission in window) | Pr(lost in window) | day-1 policy as normal |
|---|---|---|---|---|---|---|---|
| normal | 24 × 3 h | 27.8 s / 2.2 s | 0.20 s | 22 MB | 0.997 | 0.00002 | 100 % |
| `late_step_hours` (6, 12) | 8 × 3 h, 4 × 6 h, 2 × 12 h | 24.2 s / 2.2 s | 0.11 s | 12 MB | 0.835 | 0.011 | 82 % |
| + `late_est_dt_s` 600 | same | 16.6 s / 1.6 s | 0.11 s | 12 MB | 0.840 | 0.004 | 82 % |
| + `coarsen` | same | 10.1 s / 1.3 s | 2.1 s | 16 MB | 0.373 | 0.017 | 68 % |

In closed loop (10 level-c missions, policy only, `late_est_dt_s` 600): 9/10 successes with `(6,)` and with `(6, 12)`, against 10/10 with normal steps; no losses; mean mission time 95 h and 90 h against 84 h. Each run had one abort, in a state where the normal model's V_safe is the same (an edge cell, V_safe 2/3; a drone at damage level 3, V_safe 0.963), so the paths that led there differ, not the safety values.

### Coarse states after the executed part

With `sc.coarsen`, the steps from `sc.coarse_after_steps` on are built on coarse groups of cells around the origin: an extension, in [rhplan.extensions.coarse](rhplan.extensions.coarse.md).

### WindowModel

| Member | Meaning |
|---|---|
| `T[t]` | CSR per step: rows `(a · D + d) · C + c`, columns `(mask · D + d') · C + c'` and a last column for *lost*; rows sum to 1 |
| `T0[t]` | the same with λ0 = 0 (optional), for [rhplan.base.synth › Almost-sure region](rhplan.base.synth.md#almost-sure-region) |
| `horizon`, `n_cells`, `n_damage`, `n_cp`, `n_mask` (= 2^m), `base` (−1 without repair), `headings_deg`, `wait` (= K) | model data |
| `row(a, d, c)`, `outcome(col)` → (mask, d', c') or None, `lost_col` | index helpers |
| `meta` | vessel, λ0, samples, `est_dt_s`, geometric loss share and mean expected events per step, build seconds |
| `stats()` | what the model costs, computed once and kept on it: `states` (Σ over steps of (N+1)·D·groups, + lost and done; every cell without coarse groups), `edges` (nonzeros of the step matrices), `rollouts`, `matrix_mb`, `build_s` and `device` (from `meta`, also for a model loaded from the cache), and its shape: `cells`, `window_steps`, `step_hours` (the first step), `window_h` (all steps), `n_headings`, `samples_side` and `est_dt_s` of the rollouts (None where a model from before did not record them); recorded per replan for `eval-policy` ([rhplan.base.policy](rhplan.base.policy.md)) |
| `save(path)`, `WindowModel.load(path)` | `.npz` (matrices through [planners.utils.sparse](../planners-utils/planners.utils.sparse.md)) |

Helpers: `n_damage_levels(vessel)` (= 1 / `damage_per_event`, 4 for the Saildrone), `checkpoint_bits(rs)` (int [y, x], bit i in the cells of checkpoint i).

## How it works

For every step t, action a (K headings, then wait), damage level d and cell c, `samples_side`² runs of [engine.batch](../engine/engine.batch.md) start at points spread evenly over the cell, at the forecast time t · Δ, and run for Δ with the heading held (wait: point into the wind, moored in the harbour).

- **Naive navigation** (`naive_navigation`): the K headings are pointers, steered every rollout engine step by the scenario's controller (`steer=` of the batch simulators, [rhplan.extensions.navigation](rhplan.extensions.navigation.md)); `meta["navigation"]` records it.
- **Motion** is deterministic given the weather; the start points give the spread over end cells. A run that enters a non-water cell, comes within `land_margin_km` of one (outside the base and checkpoint cells), or comes within `edge_margin_km` of the map edge, is lost.
- **Damage**: `BatchSim.run(roll_damage=False)` integrates the hazard rate (equation (1) of the proposal, beam seas included) along each path, outside the harbour. The number of events is Poisson with that mean Λ: d' = d + n with probability e^−Λ Λⁿ / n!, and the tail n ≥ D − d is *lost*. With `T0` the background rate is left out.
- **Checkpoints**: `cell_bits` is OR-ed over every cell the run is in after each simulator step, so the column records which checkpoints the path passed (`mask`). The automaton advances in order through the passed checkpoints ([rhplan.base.synth › Mission automaton and terminal value](rhplan.base.synth.md#mission-automaton-and-terminal-value)).
- **Harbour** (`base_repair`): a run that ends in the base cell has d' = 0, unless the damage events before arriving destroyed it.

## Gotchas

- **Edge geofence.** The MDP forgets where in its cell the drone is. Without a margin, a drone sailing along the map edge 200 m inside it was predicted safe (all start points of its cell 1.25 km or more inside) and was lost off the map in the simulator; on the demo all 5 losses of the policy at level c were of this kind. `edge_margin_km` (default half a cell) makes the abstraction conservative at the edge; the simulator still loses the drone only at the real edge.
- **Coastline margin.** The same blind spot at coasts: all level-c losses of the planner on the island maps (Virgin Islands 2 March, Erin with GFS forecasts) were groundings where the drone cut the corner of a land cell between two water cells, and the start points of its cell had passed clear. `land_margin_km` counts a rollout as grounded once it comes that close to land. The default is the gap around each start point, `cell_km / (2 * samples_side)` (0.83 km for 5 km cells). Half a cell was too much: a harbour in a corner of the coast became unreachable, and the planner stayed in the base. The base and checkpoint cells are exempt, because the drone has to enter them even when they lie on a coast.

- Within one step the speed does not drop after a damage event (damage is fixed at the start level along the path). The effect is small (one event = 0.25 · `damage_speed_loss`) and only matters for the rest of that step.
- Within one step the order of passed checkpoints is lost: two checkpoints passed in the wrong order in the same step both count. Use shorter steps or farther-apart checkpoints if that matters.
- `est_dt_s` = 300 s is five times the evaluation step. The difference to the simulator is part of the abstraction error measured at level (b). Keep `est_dt_s × max speed` well below `cell_km`.
- Cost: `H · (K + 1) · D · C · samples_side²` runs of `Δ / est_dt_s` steps at ≈ 200 ns per particle-step ([rhplan › Cost](rhplan.md#cost)). Entries below 1e-15 are dropped.

## Tests

`test_batch_integrates_the_hazard_and_records_cells`, `test_land_margin_counts_paths_near_the_coast_as_grounded`, `test_land_margin_keeps_the_planner_off_the_coast`, `test_reachable_model_gives_the_plan_of_the_model_over_all_cells`, `test_step_schedule_and_its_checks`, `test_late_steps_keep_the_executed_part_and_cover_the_window`, `test_window_rows_are_distributions_and_checkpoints_are_marked`, `test_window_model_save_load`, `test_checkpoint_bits`. See [testing](../reference/testing.md).

## Related

[engine.batch](../engine/engine.batch.md) · [rhplan.base.synth](rhplan.base.synth.md) · [rhplan.base.planner › ModelStore](rhplan.base.planner.md#modelstore)
