---
tags: [codedoc, rhplan]
source: src/planners/rhplan/base/config.py
---

# rhplan.base.config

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
| `step_hours` | 1 | Δ: a heading (or *wait*) is held this long. Was 3; see [rhplan › Decisions that go beyond the proposal](rhplan.md#decisions-that-go-beyond-the-proposal). Keep Δ × speed (≈ 7 km per hour at 2 m/s) at least about one cell: the 20 km maps (`rh_caribbean_20km*.json`) keep 3 |
| `window_days` | 3 | forecast window x; `window_steps` = x · 24 / Δ |
| `replan_hours` | 24 | executed per window, then replan (a multiple of Δ, at most the window) |
| `max_days` | 14 | mission time limit |
| `n_headings` | 8 | K |
| `samples_side` | 3 | rollouts per (t, a, d, c): side² start points spread over the cell |
| `edge_margin_km` | None | a rollout that comes this close to the map edge is lost (geofence); None = half a cell ([rhplan.base.abstraction › Gotchas](rhplan.base.abstraction.md#gotchas)) |
| `land_margin_km` | None | a rollout that comes this close to land is grounded, except in the base and checkpoint cells; None = `cell_km / (2 * samples_side)`, 0 = off ([rhplan.base.abstraction › Gotchas](rhplan.base.abstraction.md#gotchas)) |
| `coarsen` | false | coarse states after the executed part: from `coarse_after_hours` on, open-water cells share one row per log-polar group around the drone's cell ([rhplan.extensions.coarse](rhplan.extensions.coarse.md)) |
| `coarse_after_hours` | None | first coarse hour of the window, a multiple of Δ; None = `replan_hours` (`coarse_after_steps`) |
| `coarse_growth` | 0.5 | group size ÷ distance from the drone's cell; smaller = finer and closer to the full model |
| `coarse_keep_km` | None | cells this close to land, a non-MDP cell or the map edge stay fine; None = 1.5 cells |
| `late_step_hours` | () | longer window steps after the executed part: one length in hours per following day (multiples of `step_hours` that divide 24), the last repeats; `(6, 12)` = day 2 in 6 h steps, day 3 on in 12 h steps ([rhplan.base.abstraction › Longer steps after the executed part](rhplan.base.abstraction.md#longer-steps-after-the-executed-part)) |
| `late_est_dt_s` | None | rollout engine step on the late steps; None = `est_dt_s`. Only this makes the build cheaper: longer steps alone cost the same engine steps in total |
| `est_dt_s` | 300 | simulator step of the rollouts (the evaluation uses `dt_s`) |
| `naive_navigation` | `""` | naive navigation ([rhplan.extensions.navigation](rhplan.extensions.navigation.md)): the heading actions become pointers that this controller sails, in the rollouts and in execution: `TackingController` / `tacking`, `DirectController` / `direct`, `VMGController` / `vmg`, `LineController` / `line`; `""` = headings held. Checked by `check()`; its controller's parameters join the model cache key when set |
| `base_repair` | true | the base cell is a harbour that moors and repairs |
| `delta` | 0.05 | loss bound |
| `synth_delta` | None | bound used for synthesis (safety margin); None = `delta`; `plan_delta` |
| `budget` | `per_window` | `per_window`: δ per window (union bound N δ); `carry`: one budget for the mission, each window gets what is left |
| `abort_final` | false | false: an abort (V_safe(s0) < 1 − δ) lasts for its window, the next replan plans the mission again; true: the first abort ends the mission's planning, every later window sails π_safe (the behaviour before 2026-12-06) |
| `time_discount` | 0.995 | γ per `step_hours` in the objective J (a late step twice as long discounts γ²) |
| `terminal_weight` | 0.5 | weight θ of the end-of-window progress value (< 1, the value of *done*) |
| `time_weight` | 0.0 | step-time penalty weight w_t in J − (w_t / H)·E[T] − μ·Pr(lost) |
| `progress_mode` | `clip` | end-of-window progress shaping: `clip`, `potential` (`1 / (1 + dist / leg)`), `milestones` (4 bands), `subgoal` (reach the window's progress state, [rhplan.base.synth › Progress states](rhplan.base.synth.md#progress-states)), or `none` |
| `subgoal_km` | 0 | distance to a window's progress state: the water cells at least this much closer to the next checkpoint than the window's start; 0 = auto, `SUBGOAL_MPS` (1 m/s) for `replan_hours` (86 km a day). Every mode reports Pr(reaching it) |
| `subgoal_risk_km` | 0 | weather-aware progress states: > 0 measures the distance to the checkpoint with every km through a cell costing 1 + `subgoal_risk_km` × (expected damage events per km there, from the window's forecast), so a storm counts as this many km of detour per expected damage event ([rhplan.base.synth › Progress states](rhplan.base.synth.md#progress-states)); 0 = water distance only |
| `method` | `lagrange` | `lagrange` (bisection on μ) or `lp` (exact, small instances) |
| `forecast` | `ForecastSpec()` | see below |
| `test` | ("", "") | mission start dates (inclusive); "" = open end |
| `start_every_h` | 24 | spacing of mission starts; a multiple of `replan_hours` |
| `vessel`, `dt_s` | `saildrone`, 60 | vessel and evaluation step |
| `damage` | {} | damage-model overrides (`DAMAGE_PARAMS`, [engine](../engine/engine.md)) for the planner's model and the simulator; {} = the vessel's own values |
| `true_damage` | {} | overrides for the simulator only, applied on top of `damage`: the planner plans with a wrong damage model (misspecification) |

Derived: `subgoal_leg_km` (`subgoal_km` or its automatic value), `window_hours`, `step_schedule` (the length of every window step in hours), `step_starts_hours` (their start hours and the window end), `window_steps` (= `len(step_schedule)`), `replan_steps`, `coarse_after_steps` (the first step that starts at or after `coarse_after_hours`), `max_steps`, `headings_deg`, `plan_delta`, `navigation()` (the `naive_navigation` controller or None). `model_vessel()` is the vessel class the abstraction rolls out (`vessel_class(vessel, damage)`), `true_vessel()` the one the mission runner sails (`damage` updated with `true_damage`); `check()` builds both, so a bad override fails early.

### Model fields

Every field changes the window MDP, and so belongs to the model cache key ([rhplan.base.planner › ModelStore](rhplan.base.planner.md#modelstore)), except those in the class constant `NOT_MODEL`:

- `name`;
- the objective and risk settings: `delta`, `synth_delta`, `budget`, `abort_final`, `time_discount`, `terminal_weight`, `time_weight`, `progress_mode`, `method`;
- the mission starts and time limit: `test`, `start_every_h`, `max_days`;
- the simulator-only settings: `dt_s`, `true_damage`.

`model_key()` gives the model fields as JSON values. A field forgotten in `NOT_MODEL` costs a rebuild of the cached models, never a stale model. A field wrongly put there is caught by `test_only_model_fields_reach_the_window_mdp`, which records every field read while a window MDP is built.

`describe_schedule()` gives the window's steps in words, e.g. "8 x 3 h, 4 x 6 h, 2 x 12 h" (the pipeline's log and report).

### The settings in words

`SETTING_NOTES` holds one line per scenario setting that `eval-policy --settings` commonly sets, plus the obsolete `reachable_only`. `describe_settings(settings)` gives settings in a few words, e.g. "5-day window, 16 headings, coarse states (growth 0.5), direct navigation", with the settings it does not know as `key = value`. The policy source ([rhplan.view](rhplan.view.md)) hands both to `eval-policy`'s report.

### Reachable states

Every window MDP is built over the states reachable from the drone's cell, so models are per (issue, cell) ([rhplan.base.abstraction › Reachable states only](rhplan.base.abstraction.md#reachable-states-only)). The former key `reachable_only` is accepted with a warning and ignored.

`legacy()` gives a [planner.scenario](../planner/planner.scenario.md) `Scenario` with the same cells, so placement on the map (`resolve`) uses the same rules: land and cells without complete marine data are not MDP cells, and a base or checkpoint there moves to the nearest water cell with a note.

### ForecastSpec

The `forecast` field: a `ForecastSpec` of [planners.utils.forecast](../planners-utils/planners.utils.forecast.md#forecastspec) (kind, seed and error sizes of the synthetic forecasts, archive path).

## Gotchas

- The default error sizes are placeholders, not calibrated: the proposal draws errors from observed forecast errors, which needs the archived forecasts ([roadmap › Forecast layer](../guides/roadmap.md#forecast-layer)).
- Changing a model field (anything not in `NOT_MODEL`, see [Model fields](#model-fields)) changes the model cache folder ([rhplan.base.planner › ModelStore](rhplan.base.planner.md#modelstore)). Caches keyed before 2026-12-05 (a hand-written list) are taken over on first use ([rhplan.base.planner › ModelStore](rhplan.base.planner.md#modelstore)).
- A new field is a model field unless you add it to `NOT_MODEL`, and only add it there if building a window never reads it (the test checks this). `test_model_cache_key_covers_every_field_but_the_declared_ones` needs a sample value for every `NOT_MODEL` field.

## Tests

`test_scenario_round_trip`, `test_carry_budget_shrinks_the_window_bound`, `test_scenario_damage_overrides_round_trip_and_split_model_from_truth`, `test_only_model_fields_reach_the_window_mdp`, `test_model_cache_key_covers_every_field_but_the_declared_ones`, `test_an_abort_lasts_one_window_unless_abort_final`, `test_view_describes_the_scenario_settings`. See [testing](../reference/testing.md).

## Related

[planners.utils.forecast](../planners-utils/planners.utils.forecast.md) · [rhplan.pipeline](rhplan.pipeline.md)
