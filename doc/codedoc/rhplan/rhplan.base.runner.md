---
tags: [codedoc, rhplan]
source: src/planners/rhplan/base/runner.py
---

# rhplan.base.runner

Part of [rhplan](rhplan.md).

## Purpose

The receding-horizon loop: get the window MDP for the day's forecast, synthesise, execute one day, replan. In the continuous simulator (levels b and c) and inside the MDPs (level a). Any policy runs in it: the planner's ([rhplan.base.policy](rhplan.base.policy.md)), BRUE ([rhplan.extensions.brue](rhplan.extensions.brue.md)) or a baseline ([baselines](../baselines/baselines.md)).

## Public API

### RHContext

`RHContext(*, rs, sc, planner, store, ...)`: the `Context` of [baselines.base](../baselines/baselines.base.md#context) with the scenario `sc`, the `RHPlanner` and `ModelStore` ([rhplan.base.planner](rhplan.base.planner.md)) and `windows` (the log of window plans). `base_repair` and `time_limit_h` come from `sc`; `forecast_env()` is the forecast issued at `issue`, built once per issue, so the threshold rule reads the same forecast as the planner, not the recorded weather.

### Missions

| Function | Meaning |
|---|---|
| `RHMissionRunner(env, rs, sc, controller, store, planner, start_time, seed, decision_s=600, keep_track=False)` | one mission with the policy `controller` (a `MissionRunnerBase`, [planners.utils.mission](../planners-utils/planners.utils.mission.md)), advanced by `step()` (False once over; `done`, `result`; the drone is `sc.true_vessel()`, so `true_damage` applies here and not in the planner's model), so the viewer can draw it live ([viewer.app › Policy mode](../viewer/viewer.app.md#policy-mode)). Viewer hooks ([viewer.policies](../viewer/viewer.policies.md)): `info_lines()`, `brief_lines()` (action, ABORTED, the forecast's issue time), `risk_map()` (1 − V_safe of the current window at the drone's damage level), `risk_legend()` (δ and the label; `risk_threshold` is δ), `risk_key()`. `planned_states()`: the recorded plans as rows `hours, iy, ix, p` (p ≥ 0.001), None without `record_plans`; `eval-policy` saves them for custom figures of its report ([evaluation.reportlib](../evaluation/evaluation.reportlib.md)). `value_maps()`: `hours [S]`, `cells [C, 2]` (iy, ix) and `values` float32 `[S, C]`, one map per MDP step of the mission: J of the plan in force at that window step for the drone's checkpoint progress and damage then (0 where the window MDP cannot reach); None without `record_plans`. `eval-policy` keeps eight of them for its weather series ([evaluation.rollouts](../evaluation/evaluation.rollouts.md)). `episode_stats()`: `windows` (the plan records of `ctx.windows`), and `monitor_steps`; None for a controller that does not plan; `eval-policy` saves them for the predictions and compute of its review ([evaluation.rollouts](../evaluation/evaluation.rollouts.md)) |
| `run_mission(env, rs, sc, controller, store, planner, start_time, seed, decision_s=600, keep_track=False)` | `RHMissionRunner` run to the end, on `env`: the recorded weather (level c) or `forecast_truth` (level b) |
| `run_mission_mdp(rs, sc, store, planner, start_time, seed)` | level (a): the same loop with `RHPolicy`, each step drawn from the window MDP the plan was made on |

`MissionResult`: `controller, start, outcome` (success, lost, aborted, timeout), `k_final`, `hours` (to success, else until the end), `lost_reason`, `windows`, `log`, `monitor_steps`, optional `track`; `as_row()` adds `pred_lost_exec_sum` (the planner's predicted loss probability for the executed days; its mean over missions should match the observed loss rate at level a).

## How it works

The drone departs moored in the base cell (with `base_repair`) at `start_time`; the runner calls `reset()` and `start()` of the policy. Every engine step the automaton advances if the drone is in the next checkpoint's cells. Every `replan_hours` the forecast issued at that time is put in force (`ctx.issue`) and the policy's `replan` is called; at every step boundary and every `decision_s` the policy acts with the `State` (step, k, d, cell, steps since the replan). The mission ends on success (all checkpoints), loss (`LOST_STATUSES` of [engine.simulation](../engine/engine.simulation.md#status): `LOST`, `OUT_OF_BOUNDS`, `GROUNDED`, `NO_DATA`), or after `max_days` (timeout, or aborted if the policy had aborted).

## Gotchas

- The runner's attribute is still called `controller` (the viewer and `MissionResult.controller` read it); it holds a `Policy`.
- Level (a) is defined for the MDP policy only: the baselines do not act on MDP states.

## Tests

`test_controllers_and_levels_run`, `test_runner_records_where_the_plans_expect_the_drone`, `test_carry_budget_shrinks_the_window_bound`, `test_mission_runner_sails_the_true_damage_model`. See [testing](../reference/testing.md).

## Related

[rhplan.base.policy](rhplan.base.policy.md) · [rhplan.base.planner](rhplan.base.planner.md) · [rhplan.pipeline](rhplan.pipeline.md) · [engine.simulation](../engine/engine.simulation.md)
