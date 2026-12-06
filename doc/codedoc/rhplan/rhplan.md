---
tags: [codedoc, rhplan, component]
source: src/planners/rhplan/
---

# Receding-horizon planner (updated proposal)

Back to [index](../README.md) · see also [planner](../planner/planner.md), [architecture](../guides/architecture.md), [roadmap](../guides/roadmap.md).

## Purpose

Implements the updated course proposal (`doc/reports/proposal2.tex`): take a sailing drone through checkpoints in order as fast as possible while keeping the probability of losing it below δ. Every day the planner turns the forecast issued that day into a **time-varying MDP over a window of x days**, solves max Pr(φ_mis within H) s.t. Pr(¬φ_safe) ≤ δ on its product with the checkpoint automaton, executes one day in the simulator and replans. It aborts and follows the safest policy when the bound cannot be met.

The first planner ([planner](../planner/planner.md), `sailor-plan`) implements the original proposal (weather as a Markov chain inside the state, time windows, return home with probability ≥ p). It is kept unchanged: the viewer's policy mode and the results in `data/results/synthetic*` use it.

The package has two parts and a front end:

- **`rhplan/base/`**: the planner of the proposal. Window MDPs over the states reachable from the drone's cell only, their synthesis, the MDP policy and the mission loop.
- **`rhplan/extensions/`**: what goes beyond it and is switched on by a setting or a subcommand: coarse states after the executed part (`coarsen`), the exact LP (`method: "lp"`, `plan --lp`), the Pareto sweep (`pareto`), the online planner BRUE (`--controllers brue`) and the single-goal benchmarks (`bench`). The base imports an extension only when it is used.
- front end: `pipeline.py`, `cli.py`, `figures.py`, `view.py`.

The baseline policies and the forecasts are shared with the first planner and live in [baselines](../baselines/baselines.md); every policy, the planner's included, is a child of `Policy` there.

Entry points:
- CLI: `sailor-rhplan plan | run` ([rhplan.cli](rhplan.cli.md))
- Python: `run_rh_pipeline(ds, scenario, out_dir)` ([rhplan.pipeline](rhplan.pipeline.md))

```bash
sailor-plan synth-season data/maps/synthetic_season.nc                       # demo map, no network
sailor-rhplan plan data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --issue 2025-10-03
sailor-rhplan run  data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --out data/results/rh_synthetic --workers 6 --deltas 0.005,0.02,0.05,0.2
sailor-sim view data/maps/synthetic_season.nc --policy data/results/rh_synthetic --start 2025-10-21   # watch it replan and sail
```

## The loop

```mermaid
flowchart LR
    MAP[(recorded weather)] --> FC[forecast issued on day k]
    FC --> W[window MDP: BatchSim rollouts per step t]
    W --> S[V_safe, R_δ shield, Lagrangian bisection on μ]
    S -->|abort if V_safe s0 < 1-δ| SAFE[π_safe]
    S --> X[execute one day in the simulator]
    SAFE --> X
    X -->|state k, d, c| FC
```

## Proposal → code

| Proposal | Code |
|---|---|
| forecast issued on day k for days k..k+x | [planners.utils.forecast](../planners-utils/planners.utils.forecast.md): `PerfectForecast`, `SyntheticForecast` (recorded + lead-time errors), `ArchivedForecast` (`lead_day` dataset) |
| finite MDP with time-indexed P_t, Monte Carlo rollouts under the forecast | [rhplan.base.abstraction](rhplan.base.abstraction.md): `build_window`, one CSR matrix per step |
| state (c, d, t) with *lost* and *done*; K headings + wait; Δ; damage levels; repair at base | [rhplan.base.abstraction](rhplan.base.abstraction.md), `RHScenario` ([rhplan.base.config](rhplan.base.config.md)) |
| DFA for φ_mis = progress counter k | `Progress` ([rhplan.base.synth › Mission automaton and terminal value](rhplan.base.synth.md#mission-automaton-and-terminal-value)) |
| terminal value scoring where a window ends | `Progress.terminal`: progress towards the next checkpoint, distance over water |
| V_safe, abort when V_safe(s0) < 1 − δ | `solve_safety`, `synthesize` ([rhplan.base.synth](rhplan.base.synth.md)) |
| R_δ as a runtime monitor switching to the safest policy | shield inside the synthesised policy ([rhplan.base.synth › Shield](rhplan.base.synth.md#shield)); `monitor_steps` counts its use |
| Lagrange weight μ with bisection; LP over occupation measures as exact fallback | `synthesize`; `solve_lp` ([rhplan.extensions.lp](rhplan.extensions.lp.md)) |
| almost-sure region with λ0 = 0 for comparison | `almost_sure_safe` on the λ0 = 0 twin model `T0` |
| per-window bound, union bound over N windows, or carried budget | `budget` = `per_window` or `carry` ([rhplan.base.policy › RHPolicy](rhplan.base.policy.md#rhpolicy)) |
| safety margin (δ = 0.03 to achieve 0.05) | `synth_delta` |
| evaluation levels a, b, c | `RHSession.run_mission_mdp`; `RHSession.run_mission` on stitched forecasts (b) or recorded weather (c) ([rhplan.base.session](rhplan.base.session.md)) |
| baselines: waypoint follower, gust-limit rule | `WaypointPolicy`, `ThresholdPolicy` ([baselines.waypoint](../baselines/baselines.waypoint.md)); plus `NaivePolicy` (timed tacks, land avoidance, [baselines.course](../baselines/baselines.course.md)) and the published methods `IsochronePolicy` (weather routing on the same forecasts) and `LineFollowingPolicy` (Jaulin & Le Bars) ([baselines.routing](../baselines/baselines.routing.md)); opt-in, third-party routers on the same forecasts: GWeatherRouting's router ([baselines.external](../baselines/baselines.external.md)) and OpenCPN's Weather Routing plugin ([baselines.opencpn](../baselines/baselines.opencpn.md)) |
| success, loss rate with week-resampled CIs, mission time; trade-off over δ | [rhplan.pipeline](rhplan.pipeline.md) |
| three areas | `data/scenarios/rh_coastal.json`, `rh_offshore.json`, `rh_island.json` (maps to be built), `rh_synthetic.json` |

## Decisions that go beyond the proposal

| Decision | Why |
|---|---|
| **Δ = 1 h** (`step_hours`; the proposal allowed 3-6 h and the code used 3 h) | a heading held for 3 h carries the drone about 20 km, more than the 15-20 km passages of the test maps (`maze`, `upwind_channel`, `reef_current`), so almost every action of the window MDP ended in a grounding: the planner froze, wandered or aborted, and the safest fallback still lost about a third of its rollouts. On `maze` the predicted and observed loss at levels a/b/c went from 0.21/0.11/0.24 predicted vs 0.23/0.33/0.67 observed (3 h) to 0.0002 predicted vs 0/0/0 observed (1 h). Over the eight test maps at level c (`data/scenarios/eval_step_hours.yaml`, 5 seeds): success 0.57 → 0.95, loss 0.15 → 0.025, ahead of every comparison controller; the per-hour equivalent time discount gives the same (0.95 / 0.05). Cost on the 60 × 60 Melissa map, one 3-day window on an Intel Arc GPU: build 62.5 s → 98.3 s, synthesis 1.4 s → 4.6 s. Maps with cells much larger than an hour's sail keep longer steps (the 20 km Caribbean scenarios: 3 h) |
| **Progress states** (`progress_mode: subgoal`, `subgoal_km`; the instructor's suggestion of intermediate goals for long missions) | a window cannot see a checkpoint days away, and the clip value only rewards expected distance. Each window instead gets a reachable goal, the water cells `subgoal_km` closer to the next checkpoint, and maximises the probability of reaching it within the loss bound, so a long mission is a chain of legs with a probability each (`pr_progress`, reported in every mode). Opt-in: on the test maps it did not beat `clip` by water distance; weighted by the forecast's damage rate (`subgoal_risk_km`) it removes the `maze` failure and matches `clip` ([rhplan.base.synth › Progress states](rhplan.base.synth.md#progress-states)) |
| **Damage from the integrated hazard**, not from sampled rolls: each rollout integrates the rate along its path and the number of events is Poisson ([rhplan.base.abstraction](rhplan.base.abstraction.md)) | loss probabilities of 1e-4..1e-3 are what δ is about; a few samples per cell would round them to 0. The zero pattern of the λ0 = 0 model is then exact, which the almost-sure analysis needs |
| **Checkpoints count when passed** (any engine step in one of their cells), recorded as a bit mask per rollout | at 2 m/s a 3 h step covers ≈ 4 cells of 5 km; counting only at step boundaries would make the drone loiter |
| **Coastline margin** (`land_margin_km`, default `cell_km / (2 * samples_side)`): a rollout that comes that close to land is grounded, outside the base and checkpoint cells | the planner's level-c losses on the island maps were groundings at land-cell corners between two water cells ([rhplan.base.abstraction › Gotchas](rhplan.base.abstraction.md#gotchas)) |
| **Edge geofence** (`edge_margin_km`, default half a cell): a rollout that comes that close to the map edge is lost | the MDP forgets where in its cell the drone is; without it, drones sailing along the edge were predicted safe and lost off the map ([rhplan.base.abstraction › Gotchas](rhplan.base.abstraction.md#gotchas)) |
| **Reachable states only**, always: each window MDP over the states reachable from the drone's cell under a speed bound | same plan (tested), 4× fewer rollouts on the 2000 km map. It is the base version; the former model over all cells (one shared by all missions) and its switch `reachable_only` are gone ([rhplan.base.abstraction › Reachable states only](rhplan.base.abstraction.md#reachable-states-only)) |
| **Coarse states after the executed part** (`coarsen`): log-polar groups of open-water cells around the drone share one row from `coarse_after_hours` on | the later steps of a window are never executed, only valued; fewer rollouts (55 % on the demo at the default growth), at the price of a lumping error in the values ([rhplan.extensions.coarse](rhplan.extensions.coarse.md)); off by default |
| **Longer steps after the executed part** (`late_step_hours`, `late_est_dt_s`): e.g. 3 h steps for the executed day, then 6 h, then 12 h | fewer time steps to value the days that never run; half the memory and synthesis time, a 40 % cheaper build with a 600 s engine step, at the price of headings held for longer ([rhplan.base.abstraction › Longer steps after the executed part](rhplan.base.abstraction.md#longer-steps-after-the-executed-part)); off by default |
| **Naive navigation** (`naive_navigation`, `--naive_navigation [CONTROLLER]`): the heading actions become pointers that a naive controller sails every engine step, in the rollouts and in execution; off by default | a held heading stalls in the no-go cone when the wind turns, for the rest of the step; the controller beats or sails close-hauled instead, and the MDP predicts it ([rhplan.extensions.navigation](rhplan.extensions.navigation.md)) |
| **Naive baseline** (`NaivePolicy`): straight at the checkpoint, timed tacks, steers clear of land | a comparison that sails sensibly without any planning ([baselines](../baselines/baselines.md)) |
| **GPU rollouts** (PyTorch: CUDA, Intel XPU or Apple MPS) | the window MDP is rebuilt every day; 6.6 × faster on an M1 Pro ([engine.batch_torch](../engine/engine.batch_torch.md)) |
| Motion rollouts are **deterministic** (`samples_side`² evenly spread start points per cell) | the physics has no randomness besides damage; spread start points give the distribution over end cells reproducibly |
| **Shield inside the policy** (as in [planner](../planner/planner.md)) | the computed Pr(lost) is that of the policy that runs, monitor included |
| **Policies as a class tree** (`Policy` → `MDPPolicy` → `RHPolicy`, `BRUEPolicy`; the baselines beside them) with one registry | one copy of each rule for both planners; the pipeline, viewer and `eval-policy` find every policy by name ([baselines](../baselines/baselines.md)) |
| **One window MDP per issue time and drone cell**, shared by all missions and δ values that replan there, cached on disk | the model depends only on the forecast and where the drone is ([rhplan.base.planner › ModelStore](rhplan.base.planner.md#modelstore)) |
| `time_discount` γ per step in J | "as quickly as possible": among equally likely plans, prefer reaching checkpoints sooner |
| Synthetic forecast errors (wind speed and direction, waves, currents, storm timing) until archived forecasts are in the dataset | the map builder does not fetch the Previous Runs API yet ([roadmap › Forecast layer](../guides/roadmap.md#forecast-layer)) |

## Modules

`rhplan/base/`:

- [rhplan.base.config](rhplan.base.config.md): `RHScenario`
- [rhplan.base.abstraction](rhplan.base.abstraction.md): `WindowModel`, `build_window`, `reachable_cells`
- [rhplan.base.synth](rhplan.base.synth.md): `Progress`, `solve_safety`, `solve_lagrange`, `synthesize`, `forward_eval`, `almost_sure_safe`
- [rhplan.base.planner](rhplan.base.planner.md): `ModelStore`
- [rhplan.base.policy](rhplan.base.policy.md): `MDPPolicy`, `RHPolicy`
- [rhplan.base.runner](rhplan.base.runner.md): `RHContext`, `RHMissionRunner`, `MissionResult`
- [rhplan.base.session](rhplan.base.session.md): `RHSession` (one map + scenario: `plan`, `first_window`, `run_mission`, `run_mission_mdp`, `with_settings`), `FirstWindow`

`rhplan/extensions/`:

- [rhplan.extensions.coarse](rhplan.extensions.coarse.md): `coarse_groups` (coarse states after the executed part)
- [rhplan.extensions.lp](rhplan.extensions.lp.md): `solve_lp`, the exact LP
- [rhplan.extensions.pareto](rhplan.extensions.pareto.md): `pareto_sweep`
- [rhplan.extensions.brue](rhplan.extensions.brue.md): optional online simple-regret minimization planner (`brue_plan`, `BRUEPolicy`)
- [rhplan.extensions.navigation](rhplan.extensions.navigation.md): `Controllers` and its naive pointer controllers (`DirectController`, `TackingController`, `VMGController`, `LineController`), `make_navigation`
- [rhplan.extensions.benchmark](rhplan.extensions.benchmark.md): single-goal known-optimal synthetic maps (`channel`, `storm_barrier`, `moving_front`, `upwind`)

Front end:

- [rhplan.pipeline](rhplan.pipeline.md): `run_rh_pipeline`, metrics, report, figures
- [rhplan.cli](rhplan.cli.md): `sailor-rhplan`
- [rhplan.view](rhplan.view.md): the viewer's policy source

Used from elsewhere: [baselines](../baselines/baselines.md) (forecasts, baseline policies, `Policy`), [engine.batch_torch](../engine/engine.batch_torch.md) (GPU rollouts).

## Cost

`BatchSim` runs ≈ 200 ns per particle and step on one core. A 3-day window (24 steps of 3 h) on the 20 × 20 demo map (360 water cells), 8 headings + wait, 4 damage levels, 9 start points per cell and `est_dt_s` = 300 s is 2.8 M rollouts: 16.9 s with numpy, **2.6 s on the M1 Pro GPU** ([engine.batch_torch](../engine/engine.batch_torch.md), `--device`). Synthesis (≈ 20 backward passes for the bisection) ≈ 0.1 s. The LP is exact but slow (HiGHS needs ≈ 5 s for 26 k variables), so it is the cross-check for small windows, not the default.

## Tests

`tests/test_rhplan.py`, see [testing](../reference/testing.md).

## Related

[planner](../planner/planner.md) · [engine](../engine/engine.md) · [engine.batch](../engine/engine.batch.md)
