---
tags: [codedoc, rhplan]
source: src/planners/rhplan/base/runner.py
---

# rhplan.base.runner

Part of [rhplan](rhplan.md).

## Purpose

The receding-horizon loop in the continuous simulator (levels b and c): get the window MDP for the day's forecast, synthesise, execute one day, replan. The loop inside the MDPs (level a) is `RHSession.run_mission_mdp` ([rhplan.base.session](rhplan.base.session.md)). Any policy runs in it: the planner's ([rhplan.base.policy](rhplan.base.policy.md)), BRUE ([rhplan.extensions.brue](rhplan.extensions.brue.md)) or a baseline ([baselines](../baselines/baselines.md)).

## Public API

### RHContext

`RHContext(*, rs, session, ...)`: the `Context` of [baselines.base](../baselines/baselines.base.md#context) with the session ([rhplan.base.session](rhplan.base.session.md): `plan`, `safe_plan`, `model`, `expected_cells`, `prog`), its scenario `sc` (a property) and `windows` (the log of window plans; at the end of a mission, at both levels, `close_window` records whether the last window made its progress). `base_repair` and `time_limit_h` come from `sc`; `forecast_env()` is the forecast issued at `issue`, built once per issue, so the threshold rule reads the same forecast as the planner, not the recorded weather.

### Missions

`run()` runs a runner to the end; `RHSession.run_mission` builds one and does that.

| Class | Meaning |
|---|---|
| `RHMissionRunner(session, controller, start_time, seed=0, *, env=None, decision_s=600, keep_track=False)` | one mission of `session` with the policy `controller`, on `env` (default `session.env`, the recorded weather: level c; `forecast_truth`: level b) (a `MissionRunnerBase`, [planners.utils.mission](../planners-utils/planners.utils.mission.md)), advanced by `step()` (False once over; `done`, `result`; the drone is `sc.true_vessel()`, so `true_damage` applies here and not in the planner's model), so the viewer can draw it live ([viewer.app › Policy mode](../viewer/viewer.app.md#policy-mode)). Viewer hooks ([viewer.policies](../viewer/viewer.policies.md)): `info_lines()`, `brief_lines()` (action, ABORTED, the forecast's issue time), `risk_map()` (1 − V_safe of the current window at the drone's damage level), `risk_legend()` (δ and the label; `risk_threshold` is δ), `risk_key()`. `plan_records()`, for `eval-policy` ([evaluation.rollouts](../evaluation/evaluation.rollouts.md)): None for a controller that does not plan, else a typed `PlanRecords` ([viewer.planrecords](../viewer/viewer.planrecords.md)) with `windows` (the `WindowRecord`s of `ctx.windows`: predictions, cost and shape of each window MDP) and `monitor_steps`; with `record_plans` also `states` (`ExpectedCells`, p ≥ 0.001: where the plans expected the drone, kept for custom figures of the report) and `values` (`ValueMaps`: one map per MDP step of the mission, J of the plan in force at that window step for the drone's checkpoint progress and damage then, 0 where the window MDP cannot reach; `eval-policy` keeps eight for its weather series) |

`MissionResult`: `controller, start, outcome` (success, lost, aborted, timeout), `k_final`, `hours` (to success, else until the end), `lost_reason`, `windows`, `log`, `monitor_steps`, optional `track`; `as_row()` adds `pred_lost_exec_sum` (the planner's predicted loss probability for the executed days; its mean over missions should match the observed loss rate at level a).

## How it works

The drone departs moored in the base cell (with `base_repair`) at `start_time`; the runner calls `reset()` and `start()` of the policy. Every engine step the automaton advances if the drone is in the next checkpoint's cells. Every `replan_hours` the forecast issued at that time is put in force (`ctx.issue`) and the policy's `replan` is called; at every step boundary and every `decision_s` the policy acts with the `State` (step, k, d, cell, steps since the replan). The mission ends on success (all checkpoints), loss (`LOST_STATUSES` of [engine.simulation](../engine/engine.simulation.md#status): `LOST`, `OUT_OF_BOUNDS`, `GROUNDED`, `NO_DATA`), or after `max_days` (timeout, or aborted if the policy had aborted).

## Gotchas

- The runner's attribute is still called `controller` (the viewer and `MissionResult.controller` read it); it holds a `Policy`.
- Level (a) is defined for the MDP policy only: the baselines do not act on MDP states.

## Tests

`test_controllers_and_levels_run`, `test_windows_record_whether_they_made_progress`, `test_runner_records_where_the_plans_expect_the_drone`, `test_carry_budget_shrinks_the_window_bound`, `test_mission_runner_sails_the_true_damage_model`, `test_session_variants_share_the_store_only_outside_the_model`. See [testing](../reference/testing.md).

## Related

[rhplan.base.session](rhplan.base.session.md) · [rhplan.base.policy](rhplan.base.policy.md) · [rhplan.base.planner](rhplan.base.planner.md) · [rhplan.pipeline](rhplan.pipeline.md) · [engine.simulation](../engine/engine.simulation.md)
