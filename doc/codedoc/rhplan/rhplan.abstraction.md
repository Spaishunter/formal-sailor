---
tags: [codedoc, rhplan]
source: src/planners/rhplan/abstraction.py
---

# rhplan.abstraction

Part of [rhplan](rhplan.md).

## Purpose

The time-varying MDP of one planning window, built from one forecast: P_t(c', d', visited | c, d, a) for every step t of the window.

## Public API

### build_window

`build_window(forecast, rs, sc, vessel=None, with_zero=True, horizon=None, log=None, device="numpy", gpu_chunk=3_000_000, origin=None) -> WindowModel`

`forecast` is a dataset whose first time step is the issue time ([rhplan.forecast](rhplan.forecast.md)); `rs` the resolved scenario; `horizon` defaults to `sc.window_steps`. `device`: `numpy` ([engine.batch](../engine/engine.batch.md), one window step per call) or a PyTorch device (`auto`, `cuda`, `xpu`, `mps`, `cpu`: [engine.batch_torch](../engine/engine.batch_torch.md), all steps of the window batched, up to `gpu_chunk` rollouts per call).

### Reachable states only

With `origin` (a cell index) only the states the drone can reach from that cell are built. `reachable_cells(forecast, sc, vessel, origin, H, cx, cy, cell_km) -> (reach [H, C], v_max)`: at step t a cell counts if its centre lies within t · Δ · v_max + √2 · `cell_km` of the origin's centre. The distance is a straight line (never longer than a path around land), √2 · `cell_km` covers where in the two cells the drone is, and v_max bounds the speed over ground: the vessel's top speed, or its best polar ratio times the strongest forecast wind if lower, plus the strongest forecast current. Rows of the other states go to *lost*.

Those states cannot be reached from the origin, so V_safe, the policy, μ, Pr(mission) and Pr(lost) at every reachable state are those of the full model (tested). `meta` records `origin`, `v_max_mps`, `rollouts` and `rollouts_full`. Savings, drone at the base on day 1: 2000 km map with 20 km cells 21.2 M → 5.3 M rollouts (22 s → 5 s); 200 km map with 5 km cells 8.1 M → 7.2 M (the reachable disc covers the map after 2 to 3 steps). The figures of [rhplan.pipeline](rhplan.pipeline.md) and the "share of R_δ" counts include the unreachable states as unsafe.

### WindowModel

| Member | Meaning |
|---|---|
| `T[t]` | CSR per step: rows `(a · D + d) · C + c`, columns `(mask · D + d') · C + c'` and a last column for *lost*; rows sum to 1 |
| `T0[t]` | the same with λ0 = 0 (optional), for [rhplan.synth › Almost-sure region](rhplan.synth.md#almost-sure-region) |
| `horizon`, `n_cells`, `n_damage`, `n_cp`, `n_mask` (= 2^m), `base` (−1 without repair), `headings_deg`, `wait` (= K) | model data |
| `row(a, d, c)`, `outcome(col)` → (mask, d', c') or None, `lost_col` | index helpers |
| `meta` | vessel, λ0, samples, `est_dt_s`, geometric loss share and mean expected events per step, build seconds |
| `save(path)`, `WindowModel.load(path)` | `.npz` |

Helpers: `n_damage_levels(vessel)` (= 1 / `damage_per_event`, 4 for the Saildrone), `checkpoint_bits(rs)` (int [y, x], bit i in the cells of checkpoint i).

## How it works

For every step t, action a (K headings, then wait), damage level d and cell c, `samples_side`² runs of [engine.batch](../engine/engine.batch.md) start at points spread evenly over the cell, at the forecast time t · Δ, and run for Δ with the heading held (wait: point into the wind, moored in the harbour).

- **Motion** is deterministic given the weather; the start points give the spread over end cells. A run that enters a non-water cell, comes within `land_margin_km` of one (outside the base and checkpoint cells), or comes within `edge_margin_km` of the map edge, is lost.
- **Damage**: `BatchSim.run(roll_damage=False)` integrates the hazard rate (equation (1) of the proposal, beam seas included) along each path, outside the harbour. The number of events is Poisson with that mean Λ: d' = d + n with probability e^−Λ Λⁿ / n!, and the tail n ≥ D − d is *lost*. With `T0` the background rate is left out.
- **Checkpoints**: `cell_bits` is OR-ed over every cell the run is in after each simulator step, so the column records which checkpoints the path passed (`mask`). The automaton advances in order through the passed checkpoints ([rhplan.synth › Mission automaton and terminal value](rhplan.synth.md#mission-automaton-and-terminal-value)).
- **Harbour** (`base_repair`): a run that ends in the base cell has d' = 0, unless the damage events before arriving destroyed it.

## Gotchas

- **Edge geofence.** The MDP forgets where in its cell the drone is. Without a margin, a drone sailing along the map edge 200 m inside it was predicted safe (all start points of its cell 1.25 km or more inside) and was lost off the map in the simulator; on the demo all 5 losses of the policy at level c were of this kind. `edge_margin_km` (default half a cell) makes the abstraction conservative at the edge; the simulator still loses the drone only at the real edge.
- **Coastline margin.** The same blind spot at coasts: all level-c losses of the planner on the island maps (Virgin Islands 2 March, Erin with GFS forecasts) were groundings where the drone cut the corner of a land cell between two water cells, and the start points of its cell had passed clear. `land_margin_km` counts a rollout as grounded once it comes that close to land. The default is the gap around each start point, `cell_km / (2 * samples_side)` (0.83 km for 5 km cells). Half a cell was too much: a harbour in a corner of the coast became unreachable, and the planner stayed in the base. The base and checkpoint cells are exempt, because the drone has to enter them even when they lie on a coast.

- Within one step the speed does not drop after a damage event (damage is fixed at the start level along the path). The effect is small (one event = 0.25 · `damage_speed_loss`) and only matters for the rest of that step.
- Within one step the order of passed checkpoints is lost: two checkpoints passed in the wrong order in the same step both count. Use shorter steps or farther-apart checkpoints if that matters.
- `est_dt_s` = 300 s is five times the evaluation step. The difference to the simulator is part of the abstraction error measured at level (b). Keep `est_dt_s × max speed` well below `cell_km`.
- Cost: `H · (K + 1) · D · C · samples_side²` runs of `Δ / est_dt_s` steps at ≈ 200 ns per particle-step ([rhplan › Cost](rhplan.md#cost)). Entries below 1e-15 are dropped.

## Tests

`test_batch_integrates_the_hazard_and_records_cells`, `test_land_margin_counts_paths_near_the_coast_as_grounded`, `test_land_margin_keeps_the_planner_off_the_coast`, `test_reachable_only_model_gives_the_same_plan`, `test_window_rows_are_distributions_and_checkpoints_are_marked`, `test_window_model_save_load`, `test_checkpoint_bits`. See [testing](../reference/testing.md).

## Related

[engine.batch](../engine/engine.batch.md) · [rhplan.synth](rhplan.synth.md) · [rhplan.runner › ModelStore](rhplan.runner.md#modelstore)
