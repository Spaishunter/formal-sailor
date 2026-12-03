---
tags: [codedoc, rhplan]
source: src/planners/rhplan/config.py
---

# rhplan.config

Part of [rhplan](rhplan.md).

## Purpose

The mission and every setting of the receding-horizon planner, as a JSON scenario (`data/scenarios/rh_*.json`).

## Public API

### RHScenario

Frozen dataclass; `RHScenario.load(path)`, `from_dict` (rejects unknown keys, ignores `comment`), `to_dict`, `replace(**kw)`, `check()`, `resolve(env)`.

| Field | Default | Meaning |
|---|---|---|
| `base_xy_km` | – | departure (and harbour, with `base_repair`), km from the map centre |
| `checkpoints` | – | `[{x_km, y_km}, ...]`, visited in order; no time windows; at most 10 |
| `checkpoint_pass_km`, `checkpoint_radius_km` | 1, 0 | which cells count as a checkpoint ([planner.scenario › Scenario](../planner/planner.scenario.md#scenario)) |
| `step_hours` | 3 | Δ |
| `window_days` | 3 | forecast window x; `window_steps` = x · 24 / Δ |
| `replan_hours` | 24 | executed per window, then replan (a multiple of Δ, at most the window) |
| `max_days` | 14 | mission time limit |
| `n_headings` | 8 | K |
| `samples_side` | 3 | rollouts per (t, a, d, c): side² start points spread over the cell |
| `edge_margin_km` | None | a rollout that comes this close to the map edge is lost (geofence); None = half a cell ([rhplan.abstraction › Gotchas](rhplan.abstraction.md#gotchas)) |
| `land_margin_km` | None | a rollout that comes this close to land is grounded, except in the base and checkpoint cells; None = `cell_km / (2 * samples_side)`, 0 = off ([rhplan.abstraction › Gotchas](rhplan.abstraction.md#gotchas)) |
| `reachable_only` | false | build each window MDP only over the states reachable from the drone's cell: same plan, fewer rollouts (4× fewer on the 2000 km map), but one model per (issue, cell) instead of one shared by all missions ([rhplan.abstraction › Reachable states only](rhplan.abstraction.md#reachable-states-only)) |
| `est_dt_s` | 300 | simulator step of the rollouts (the evaluation uses `dt_s`) |
| `base_repair` | true | the base cell is a harbour that moors and repairs |
| `delta` | 0.05 | loss bound |
| `synth_delta` | None | bound used for synthesis (safety margin); None = `delta`; `plan_delta` |
| `budget` | `per_window` | `per_window`: δ per window (union bound N δ); `carry`: one budget for the mission, each window gets what is left |
| `time_discount` | 0.995 | γ per step in the objective J |
| `terminal_weight` | 0.5 | weight θ of the end-of-window progress value (< 1, the value of *done*) |
| `time_weight` | 0.0 | step-time penalty weight w_t in J − (w_t / H)·E[T] − μ·Pr(lost) |
| `progress_mode` | `clip` | end-of-window progress shaping: `clip`, `potential` (`1 / (1 + dist / leg)`), `milestones` (4 bands), or `none` |
| `method` | `lagrange` | `lagrange` (bisection on μ) or `lp` (exact, small instances) |
| `forecast` | `ForecastSpec()` | see below |
| `test` | ("", "") | mission start dates (inclusive); "" = open end |
| `start_every_h` | 24 | spacing of mission starts; a multiple of `replan_hours` |
| `vessel`, `dt_s` | `saildrone`, 60 | vessel and evaluation step |

`legacy()` gives a [planner.scenario](../planner/planner.scenario.md) `Scenario` with the same cells, so placement on the map (`resolve`) uses the same rules: land and cells without complete marine data are not MDP cells, and a base or checkpoint there moves to the nearest water cell with a note.

### ForecastSpec

| Field | Default | Meaning |
|---|---|---|
| `kind` | `synthetic` | `perfect`, `synthetic` or `archive` ([rhplan.forecast](rhplan.forecast.md)) |
| `seed` | 0 | forecasts are seeded by (seed, issue time) |
| `wind_speed_sd` | (0.05, 0.05) | log-factor sd at lead 0 and its growth per lead day |
| `wind_dir_sd_deg` | (5, 5) | rotation of the wind vector, degrees |
| `wave_sd` | (0.05, 0.05) | log-factor on wave and swell heights |
| `current_sd_mps` | (0.03, 0.03) | additive, each component |
| `timing_sd_h_per_day` | 2 | storm timing error per lead day |
| `corr_h` | 12 | correlation time of the errors along lead time |
| `spatial` | 0.5 | weight of a linear gradient across the map |
| `archive` | "" | path of the archived-forecast dataset (`kind = archive`) |

## Gotchas

- The default error sizes are placeholders, not calibrated: the proposal draws errors from observed forecast errors, which needs the archived forecasts ([roadmap › Forecast layer](../guides/roadmap.md#forecast-layer)).
- Changing any setting that affects the window MDP (forecast, Δ, window, headings, samples, vessel, cells, …) changes the model cache folder ([rhplan.runner › ModelStore](rhplan.runner.md#modelstore)); δ, budget, γ and θ do not.

## Tests

`test_scenario_round_trip`, `test_carry_budget_shrinks_the_window_bound`. See [testing](../reference/testing.md).

## Related

[rhplan.forecast](rhplan.forecast.md) · [rhplan.pipeline](rhplan.pipeline.md)
