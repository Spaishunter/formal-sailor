---
tags: [codedoc, rhplan]
source: src/planners/rhplan/runner.py
---

# rhplan.runner

Part of [rhplan](rhplan.md).

## Purpose

The receding-horizon loop: get the window MDP for the day's forecast, synthesise, execute one day, replan. In the continuous simulator (levels b and c) and inside the MDPs (level a).

## Public API

### ModelStore

`ModelStore(forecaster, rs, sc, cache_dir=None, with_zero=False, keep=4, log=None, device="numpy")`: `get(when, origin=None)` returns the window MDP for the forecast issued at `when` ([rhplan.abstraction](rhplan.abstraction.md)), from memory (LRU of `keep`), from `cache_dir/<kind>_<hash>/<YYYYMMDDTHH>.npz`, or built. The hash covers every setting the model depends on (`settings()`, including `late_step_hours` and `late_est_dt_s` when set, and `damage` when not empty; `true_damage` is not in the key, since the model does not use it), not δ, the budget, γ or θ; for synthetic and archived forecasts it includes the version of the synthetic draws (`forecast.SYNTHETIC_DRAWS`), so models built from older draws are rebuilt. `forecast(when)` returns the forecast dataset (window + one step). `device` is passed to `build_window` ([engine.batch_torch](../engine/engine.batch_torch.md)); in a worker process (fork or spawn) the store builds with numpy, because a GPU context does not survive fork. Pickled for spawned workers, the store leaves its memory LRU behind (`__getstate__`); the worker reloads models from the disk cache. With `reachable_only` or `coarsen` ([rhplan.config](rhplan.config.md), `per_cell_models`) and an `origin` cell, only the states reachable from that cell are built (coarse after the executed part with `coarsen`, [rhplan.abstraction › Coarse states after the executed part](rhplan.abstraction.md#coarse-states-after-the-executed-part)) ([rhplan.abstraction › Reachable states only](rhplan.abstraction.md#reachable-states-only)) and the key is `<YYYYMMDDTHH>_c<cell>`; `RHPlanner` and level (a) pass the drone's cell.

### RHPlanner

`RHPlanner(store, rs, sc, cell_km)`: `prog` ([rhplan.synth › Mission automaton and terminal value](rhplan.synth.md#mission-automaton-and-terminal-value)); `plan(when, s0, delta)` (`synthesize` or, with `method = "lp"`, `solve_lp` with the shield); `safe_plan(when, s0, delta, reason)` (V_safe and π_safe only, after an abort).

### RHPolicyController

At each replanning time: δ_w = `plan_delta` (`per_window`) or what is left of it (`carry`: `plan_delta` minus the summed `pr_lost_exec` of the earlier windows), then `plan`. An abort is final: from then on every window is a `safe_plan`. At each step boundary: the plan's action for (t_window, k, d, c); `monitor_steps` counts boundaries outside R_δ, where the shield made the policy follow π_safe. `windows` (in the result) logs issue, δ_w, μ, Pr(mis), Pr(lost), `pr_lost_exec`, lowest loss and abort per window.

### Baselines

| Class | Behaviour |
|---|---|
| `WaypointController` | best velocity made good (incl. current, tacking) towards the next checkpoint, every `decision_s` |
| `ThresholdController(gust_mps=18, wave_m=4)` | the same, only headings whose point one cell ahead has forecast gusts and waves within the limits; waits if none; with a repairing base, returns there when damaged and waits until repaired |

| `NaiveController(tack_hours=2, look_km=None, tack_margin_deg=5)` | the naive sailor: straight at the next checkpoint; if it lies in the no-go cone, close-hauled (`pointing_angle_deg` + margin off the wind) on one tack, tacking every `tack_hours` (starting on the tack closer to the checkpoint); looks `look_km` ahead (default two cells) in a corridor half a cell wide each side: land or the map edge there makes it tack early when beating, otherwise turn to the nearest clear sailable heading. No forecast, no damage handling. `action` shows `direct`, `tack port/stbd` or `avoid land` |

The threshold rule reads the same forecast as the planner (the day's issue), not the recorded weather. The naive sailor reads only the wind where it is. The published comparison methods (isochrone weather routing, Jaulin & Le Bars line following) are in [rhplan.routing](rhplan.routing.md).

### Missions

| Function | Meaning |
|---|---|
| `RHMissionRunner(env, rs, sc, controller, store, planner, start_time, seed, decision_s=600, keep_track=False)` | one mission, advanced by `step()` (False once over; the drone is `sc.true_vessel()`, so `true_damage` applies here and not in the planner's model; `done`, `result`), so the viewer can draw it live ([viewer.app › Policy mode](../viewer/viewer.app.md#policy-mode)). Viewer hooks: `sim`, `rs`, `k`, `mission.n_cp`, `hours`, `state()`, `info_lines()`, `risk_map()` (1 − V_safe of the current window at the drone's damage level), `risk_threshold` (δ), `risk_key()` |
| `run_mission(env, rs, sc, controller, store, planner, start_time, seed, decision_s=600, keep_track=False)` | `RHMissionRunner` run to the end, on `env`: the recorded weather (level c) or `forecast_truth` (level b) |
| `run_mission_mdp(rs, sc, store, planner, start_time, seed)` | level (a): the same loop, each step drawn from the window MDP the plan was made on |

`MissionResult`: `controller, start, outcome` (success, lost, aborted, timeout), `k_final`, `hours` (to success, else until the end), `lost_reason`, `windows`, `log`, `monitor_steps`, optional `track`; `as_row()` adds `pred_lost_exec_sum` (the planner's predicted loss probability for the executed days; its mean over missions should match the observed loss rate at level a).

## How it works

The drone departs moored in the base cell (with `base_repair`) at `start_time`. Every engine step the automaton advances if the drone is in the next checkpoint's cells. Every `replan_hours` the forecast issued at that time is used (`ctx.issue`); every Δ the controller acts; baselines also between boundaries. The mission ends on success (all checkpoints), loss (`LOST`, `OUT_OF_BOUNDS`, `GROUNDED`, `NO_DATA`), or after `max_days` (timeout, or aborted if the policy had aborted).

## Gotchas

- The disk cache is safe for concurrent writers: a model is saved to a temporary file per process (`<key>.<pid>.tmp.npz`) and renamed, so workers that build the same model at the same time (e.g. `eval-policy --workers N` without prebuilt models) do not trip over each other. On Windows the rename fails (PermissionError) when another worker saved the same model and has the file open; the store then drops its temporary file and keeps its own copy in memory.
- Mission start times must lie on the replanning lattice of the other missions (`start_every_h` a multiple of `replan_hours`) for the models to be shared.
- With `budget = "carry"` the window bound shrinks with each day, so a long mission may end in an abort once the budget is spent; that is the intended behaviour of a whole-mission guarantee.

## Tests

`test_controllers_and_levels_run`, `test_carry_budget_shrinks_the_window_bound`, `test_store_keys_reachable_models_by_cell`, `test_coarse_settings_are_checked_and_key_the_store`, `test_damage_overrides_change_the_model_and_its_cache_key`, `test_mission_runner_sails_the_true_damage_model`, `test_store_keeps_its_model_when_another_process_saved_it`, `test_naive_tacks_upwind_on_a_timer`, `test_naive_sails_around_an_island`. See [testing](../reference/testing.md).

## Related

[rhplan.synth](rhplan.synth.md) · [rhplan.pipeline](rhplan.pipeline.md) · [engine.simulation](../engine/engine.simulation.md)
