---
tags: [codedoc, rhplan, component]
source: src/planners/rhplan/
---

# Receding-horizon planner (updated proposal)

Back to [index](../README.md) · see also [planner](../planner/planner.md), [architecture](../guides/architecture.md), [roadmap](../guides/roadmap.md).

## Purpose

Implements the updated course proposal (`doc/reports/proposal2.tex`): take a sailing drone through checkpoints in order as fast as possible while keeping the probability of losing it below δ. Every day the planner turns the forecast issued that day into a **time-varying MDP over a window of x days**, solves max Pr(φ_mis within H) s.t. Pr(¬φ_safe) ≤ δ on its product with the checkpoint automaton, executes one day in the simulator and replans. It aborts and follows the safest policy when the bound cannot be met.

The first planner ([planner](../planner/planner.md), `sailor-plan`) implements the original proposal (weather as a Markov chain inside the state, time windows, return home with probability ≥ p). It is kept unchanged: the viewer's policy mode and the results in `data/results/synthetic*` use it.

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
| forecast issued on day k for days k..k+x | [rhplan.forecast](rhplan.forecast.md): `PerfectForecast`, `SyntheticForecast` (recorded + lead-time errors), `ArchivedForecast` (`lead_day` dataset) |
| finite MDP with time-indexed P_t, Monte Carlo rollouts under the forecast | [rhplan.abstraction](rhplan.abstraction.md): `build_window`, one CSR matrix per step |
| state (c, d, t) with *lost* and *done*; K headings + wait; Δ; damage levels; repair at base | [rhplan.abstraction](rhplan.abstraction.md), `RHScenario` ([rhplan.config](rhplan.config.md)) |
| DFA for φ_mis = progress counter k | `Progress` ([rhplan.synth › Mission automaton and terminal value](rhplan.synth.md#mission-automaton-and-terminal-value)) |
| terminal value scoring where a window ends | `Progress.terminal`: progress towards the next checkpoint, distance over water |
| V_safe, abort when V_safe(s0) < 1 − δ | `solve_safety`, `synthesize` ([rhplan.synth](rhplan.synth.md)) |
| R_δ as a runtime monitor switching to the safest policy | shield inside the synthesised policy ([rhplan.synth › Shield](rhplan.synth.md#shield)); `monitor_steps` counts its use |
| Lagrange weight μ with bisection; LP over occupation measures as exact fallback | `synthesize`, `solve_lp` |
| almost-sure region with λ0 = 0 for comparison | `almost_sure_safe` on the λ0 = 0 twin model `T0` |
| per-window bound, union bound over N windows, or carried budget | `budget` = `per_window` or `carry` ([rhplan.runner › RHPolicyController](rhplan.runner.md#rhpolicycontroller)) |
| safety margin (δ = 0.03 to achieve 0.05) | `synth_delta` |
| evaluation levels a, b, c | `run_mission_mdp`; `run_mission` on stitched forecasts (b) or recorded weather (c) ([rhplan.runner](rhplan.runner.md)) |
| baselines: waypoint follower, gust-limit rule | `WaypointController`, `ThresholdController`; plus `NaiveController` (timed tacks, land avoidance) and the published methods `IsochroneController` (weather routing on the same forecasts) and `LineFollowingController` (Jaulin & Le Bars) ([rhplan.routing](rhplan.routing.md)); opt-in, third-party routers on the same forecasts: GWeatherRouting's router ([rhplan.external](rhplan.external.md)) and OpenCPN's Weather Routing plugin ([rhplan.opencpn](rhplan.opencpn.md)) |
| success, loss rate with week-resampled CIs, mission time; trade-off over δ | [rhplan.pipeline](rhplan.pipeline.md) |
| three areas | `data/scenarios/rh_coastal.json`, `rh_offshore.json`, `rh_island.json` (maps to be built), `rh_synthetic.json` |

## Decisions that go beyond the proposal

| Decision | Why |
|---|---|
| **Δ = 1 h** (`step_hours`; the proposal allowed 3-6 h and the code used 3 h) | a heading held for 3 h carries the drone about 20 km, more than the 15-20 km passages of the test maps (`maze`, `upwind_channel`, `reef_current`), so almost every action of the window MDP ended in a grounding: the planner froze, wandered or aborted, and the safest fallback still lost about a third of its rollouts. On `maze` the predicted and observed loss at levels a/b/c went from 0.21/0.11/0.24 predicted vs 0.23/0.33/0.67 observed (3 h) to 0.0002 predicted vs 0/0/0 observed (1 h). Over the eight test maps at level c (`data/scenarios/eval_step_hours.yaml`, 5 seeds): success 0.57 → 0.95, loss 0.15 → 0.025, ahead of every comparison controller; the per-hour equivalent time discount gives the same (0.95 / 0.05). Cost on the 60 × 60 Melissa map, one 3-day window on an Intel Arc GPU: build 62.5 s → 98.3 s, synthesis 1.4 s → 4.6 s. Maps with cells much larger than an hour's sail keep longer steps (the 20 km Caribbean scenarios: 3 h) |
| **Damage from the integrated hazard**, not from sampled rolls: each rollout integrates the rate along its path and the number of events is Poisson ([rhplan.abstraction](rhplan.abstraction.md)) | loss probabilities of 1e-4..1e-3 are what δ is about; a few samples per cell would round them to 0. The zero pattern of the λ0 = 0 model is then exact, which the almost-sure analysis needs |
| **Checkpoints count when passed** (any engine step in one of their cells), recorded as a bit mask per rollout | at 2 m/s a 3 h step covers ≈ 4 cells of 5 km; counting only at step boundaries would make the drone loiter |
| **Coastline margin** (`land_margin_km`, default `cell_km / (2 * samples_side)`): a rollout that comes that close to land is grounded, outside the base and checkpoint cells | the planner's level-c losses on the island maps were groundings at land-cell corners between two water cells ([rhplan.abstraction › Gotchas](rhplan.abstraction.md#gotchas)) |
| **Edge geofence** (`edge_margin_km`, default half a cell): a rollout that comes that close to the map edge is lost | the MDP forgets where in its cell the drone is; without it, drones sailing along the edge were predicted safe and lost off the map ([rhplan.abstraction › Gotchas](rhplan.abstraction.md#gotchas)) |
| **Reachable states only** (`reachable_only`): each window MDP over the states reachable from the drone's cell under a speed bound | same plan (tested), 4× fewer rollouts on the 2000 km map; off by default, because the shared models are cheaper for evaluations with many missions ([rhplan.abstraction › Reachable states only](rhplan.abstraction.md#reachable-states-only)) |
| **Coarse states after the executed part** (`coarsen`): log-polar groups of open-water cells around the drone share one row from `coarse_after_hours` on | the later steps of a window are never executed, only valued; fewer rollouts (55 % on the demo at the default growth), at the price of a lumping error in the values ([rhplan.abstraction › Coarse states after the executed part](rhplan.abstraction.md#coarse-states-after-the-executed-part)); off by default |
| **Longer steps after the executed part** (`late_step_hours`, `late_est_dt_s`): e.g. 3 h steps for the executed day, then 6 h, then 12 h | fewer time steps to value the days that never run; half the memory and synthesis time, a 40 % cheaper build with a 600 s engine step, at the price of headings held for longer ([rhplan.abstraction › Longer steps after the executed part](rhplan.abstraction.md#longer-steps-after-the-executed-part)); off by default |
| **Naive baseline** (`NaiveController`): straight at the checkpoint, timed tacks, steers clear of land | a comparison that sails sensibly without any planning ([rhplan.runner › Baselines](rhplan.runner.md#baselines)) |
| **GPU rollouts** (PyTorch: CUDA, Intel XPU or Apple MPS) | the window MDP is rebuilt every day; 6.6 × faster on an M1 Pro ([engine.batch_torch](../engine/engine.batch_torch.md)) |
| Motion rollouts are **deterministic** (`samples_side`² evenly spread start points per cell) | the physics has no randomness besides damage; spread start points give the distribution over end cells reproducibly |
| **Shield inside the policy** (as in [planner](../planner/planner.md)) | the computed Pr(lost) is that of the controller that runs, monitor included |
| **One window MDP per issue time, shared** by all missions and δ values, cached on disk | the model depends only on the forecast; the daily rebuild is paid once per day, not per mission |
| `time_discount` γ per step in J | "as quickly as possible": among equally likely plans, prefer reaching checkpoints sooner |
| Synthetic forecast errors (wind speed and direction, waves, currents, storm timing) until archived forecasts are in the dataset | the map builder does not fetch the Previous Runs API yet ([roadmap › Forecast layer](../guides/roadmap.md#forecast-layer)) |

## Modules

- [rhplan.config](rhplan.config.md): `RHScenario`, `ForecastSpec`
- [rhplan.forecast](rhplan.forecast.md): forecasters, `forecast_truth` (level b)
- [rhplan.abstraction](rhplan.abstraction.md): `WindowModel`, `build_window`
- [engine.batch_torch](../engine/engine.batch_torch.md): GPU rollouts
- [rhplan.synth](rhplan.synth.md): `Progress`, `solve_safety`, `solve_lagrange`, `synthesize`, `solve_lp`, `pareto_sweep`, `forward_eval`, `almost_sure_safe`
- [rhplan.benchmark](rhplan.benchmark.md): single-goal known-optimal synthetic maps (`channel`, `storm_barrier`, `moving_front`, `upwind`)
- [rhplan.brue](rhplan.brue.md): optional online simple-regret minimization planner (`brue_plan`, `BRUEController`)
- [rhplan.runner](rhplan.runner.md): `ModelStore`, `RHPlanner`, controllers, `run_mission`, `run_mission_mdp`
- [rhplan.routing](rhplan.routing.md): isochrone weather routing and Jaulin & Le Bars line following, the published comparison policies
- [rhplan.external](rhplan.external.md): third-party routers: `gweatherrouting` (GWeatherRouting's `weatherrouting` library, optional extra `[routing]`), `ExternalRouteController`
- [rhplan.opencpn](rhplan.opencpn.md): `opencpn`, OpenCPN's Weather Routing plugin in headless mode (needs OpenCPN; untested here)
- [rhplan.pipeline](rhplan.pipeline.md): `run_rh_pipeline`, metrics, report, figures
- [rhplan.cli](rhplan.cli.md): `sailor-rhplan`

## Cost

`BatchSim` runs ≈ 200 ns per particle and step on one core. A 3-day window (24 steps of 3 h) on the 20 × 20 demo map (360 water cells), 8 headings + wait, 4 damage levels, 9 start points per cell and `est_dt_s` = 300 s is 2.8 M rollouts: 16.9 s with numpy, **2.6 s on the M1 Pro GPU** ([engine.batch_torch](../engine/engine.batch_torch.md), `--device`). Synthesis (≈ 20 backward passes for the bisection) ≈ 0.1 s. The LP is exact but slow (HiGHS needs ≈ 5 s for 26 k variables), so it is the cross-check for small windows, not the default.

## Tests

`tests/test_rhplan.py`, see [testing](../reference/testing.md).

## Related

[planner](../planner/planner.md) · [engine](../engine/engine.md) · [engine.batch](../engine/engine.batch.md)
