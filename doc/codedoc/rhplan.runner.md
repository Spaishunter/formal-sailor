---
tags: [codedoc, rhplan]
source: src/simulator/rhplan/runner.py
---

# rhplan.runner

Part of [[rhplan]].

## Purpose

The receding-horizon loop: get the window MDP for the day's forecast, synthesise, execute one day, replan. In the continuous simulator (levels b and c) and inside the MDPs (level a).

## Public API

### ModelStore

`ModelStore(forecaster, rs, sc, cache_dir=None, with_zero=False, keep=4, log=None, device="numpy")`: `get(when)` returns the window MDP for the forecast issued at `when` ([[rhplan.abstraction]]), from memory (LRU of `keep`), from `cache_dir/<kind>_<hash>/<YYYYMMDDTHH>.npz`, or built. The hash covers every setting the model depends on (`settings()`), not δ, the budget, γ or θ. `forecast(when)` returns the forecast dataset (window + one step). `device` is passed to `build_window` ([[planner.batch_torch]]); in a forked worker the store builds with numpy, because a GPU context does not survive fork.

### RHPlanner

`RHPlanner(store, rs, sc, cell_km)`: `prog` ([[rhplan.synth#Mission automaton and terminal value]]); `plan(when, s0, delta)` (`synthesize` or, with `method = "lp"`, `solve_lp` with the shield); `safe_plan(when, s0, delta, reason)` (V_safe and π_safe only, after an abort).

### RHPolicyController

At each replanning time: δ_w = `plan_delta` (`per_window`) or what is left of it (`carry`: `plan_delta` minus the summed `pr_lost_exec` of the earlier windows), then `plan`. An abort is final: from then on every window is a `safe_plan`. At each step boundary: the plan's action for (t_window, k, d, c); `monitor_steps` counts boundaries outside R_δ, where the shield made the policy follow π_safe. `windows` (in the result) logs issue, δ_w, μ, Pr(mis), Pr(lost), `pr_lost_exec`, lowest loss and abort per window.

### Baselines

| Class | Behaviour |
|---|---|
| `WaypointController` | best velocity made good (incl. current, tacking) towards the next checkpoint, every `decision_s` |
| `ThresholdController(gust_mps=18, wave_m=4)` | the same, only headings whose point one cell ahead has forecast gusts and waves within the limits; waits if none; with a repairing base, returns there when damaged and waits until repaired |

The threshold rule reads the same forecast as the planner (the day's issue), not the recorded weather.

### Missions

| Function | Meaning |
|---|---|
| `RHMissionRunner(env, rs, sc, controller, store, planner, start_time, seed, decision_s=600, keep_track=False)` | one mission, advanced by `step()` (False once over; `done`, `result`), so the viewer can draw it live ([[viewer.app#Policy mode]]). Viewer hooks: `sim`, `rs`, `k`, `mission.n_cp`, `hours`, `state()`, `info_lines()`, `risk_map()` (1 − V_safe of the current window at the drone's damage level), `risk_threshold` (δ), `risk_key()` |
| `run_mission(env, rs, sc, controller, store, planner, start_time, seed, decision_s=600, keep_track=False)` | `RHMissionRunner` run to the end, on `env`: the recorded weather (level c) or `forecast_truth` (level b) |
| `run_mission_mdp(rs, sc, store, planner, start_time, seed)` | level (a): the same loop, each step drawn from the window MDP the plan was made on |

`MissionResult`: `controller, start, outcome` (success, lost, aborted, timeout), `k_final`, `hours` (to success, else until the end), `lost_reason`, `windows`, `log`, `monitor_steps`, optional `track`; `as_row()` adds `pred_lost_exec_sum` (the planner's predicted loss probability for the executed days; its mean over missions should match the observed loss rate at level a).

## How it works

The drone departs moored in the base cell (with `base_repair`) at `start_time`. Every engine step the automaton advances if the drone is in the next checkpoint's cells. Every `replan_hours` the forecast issued at that time is used (`ctx.issue`); every Δ the controller acts; baselines also between boundaries. The mission ends on success (all checkpoints), loss (`LOST`, `OUT_OF_BOUNDS`, `GROUNDED`, `NO_DATA`), or after `max_days` (timeout, or aborted if the policy had aborted).

## Gotchas

- Mission start times must lie on the replanning lattice of the other missions (`start_every_h` a multiple of `replan_hours`) for the models to be shared.
- With `budget = "carry"` the window bound shrinks with each day, so a long mission may end in an abort once the budget is spent; that is the intended behaviour of a whole-mission guarantee.

## Tests

`test_controllers_and_levels_run`, `test_carry_budget_shrinks_the_window_bound`. See [[testing]].

## Related

[[rhplan.synth]] · [[rhplan.pipeline]] · [[engine.simulation]]
