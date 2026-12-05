---
tags: [codedoc, planner]
source: src/planners/planner/execute.py
---

# planner.execute

Part of [planner](planner.md).

## Purpose

Runs a mission in the continuous simulator ([engine.simulation](../engine/engine.simulation.md)) with a controller: the synthesised policy or a baseline.

## Public API

### run_mission

`run_mission(env, rs, mission, controller, states, start_time, seed=0, decision_s=600, keep_track=False) -> MissionResult`

Starts the drone moored in the base cell. At every MDP step boundary it updates the automaton from the drone's cell (same semantics as the MDP, for every controller) and asks the controller to act; between boundaries it asks every `decision_s`. `states` is the weather state per map hour.

`run_mission` is `MissionRunner(...).run()`, stepped to the end.

### MissionRunner

`MissionRunner(env, rs, mission, controller, states, start_time, seed=0, decision_s=600, keep_track=False, state_names=None)`, a `MissionRunnerBase` ([planners.utils.mission](../planners-utils/planners.utils.mission.md): departure, counters, track, `hours`, `run()`), sets up the mission (calls `controller.start`); `step()` advances one engine step and returns False once the mission is over (`done`, `result`). Viewer hooks ([viewer.policies](../viewer/viewer.policies.md)): `info_lines()` (mission time and MDP step, goal, weather state name from `state_names`, the V_ret monitor and the predicted probabilities), `brief_lines()` (action, V_ret, RETURN, weather), `risk_map()` (1 − V_ret* for the current step, weather state and damage; None for a controller without `V_ret`), `risk_key()`, `risk_legend()` (threshold 1 − p). Used by [viewer.app › Policy mode](../viewer/viewer.app.md#policy-mode).

`MissionResult`: `controller, start, w0, outcome` (home, lost, timeout, refused), `mission` (home with all checkpoints), `k_final, lost_reason, hours, predicted` (Pr(mis), Pr(ret) at s0 for the policy), `log`, optional `track` ([n, 3] hours, x, y); `as_row()`.

### Policies

All are children of `Policy` ([baselines.base](../baselines/baselines.base.md)); the waypoint and threshold rules are the shared ones of [baselines.waypoint](../baselines/baselines.waypoint.md), with this planner's mission (out to every checkpoint and home) added.

| Class | Behaviour |
|---|---|
| `PlannerPolicy(plans, V_ret, headings, p)` | acts at boundaries from `plans[w0].solution.policy`; refuses when the plan does not start; logs when V_ret*(s_t) drops below p (the policy itself already follows π_ret there) |
| `ReturnWaypointPolicy()` (a `WaypointPolicy`) | best velocity made good (incl. current) towards the next checkpoint, waits inside it until it counts, then home and dock |
| `ReturnThresholdPolicy(gust_mps=18, wave_m=4, lookahead_km=None)` (a `ReturnWaypointPolicy` and `ThresholdPolicy`) | the same, but only headings whose point one cell ahead is below the limits (the simulated weather: this planner has no forecasts); stays in port or heaves to if none; returns to base whenever damaged and resumes after repair |

`PlannerPolicy` also keeps `action` (the last policy action as text), `v_ret` (V_ret* at the last boundary) and `below` (monitor active) for display.

`PlannerContext(*, rs, env, mission, levels, ...)`: the `Context` of this planner (weather level per map hour, the mission's checkpoints and base).

### load_policy

`load_policy(out_dir, scenario=None) -> LoadedPolicy(controller, levels, state_names, scenario)`: a `PlannerPolicy` rebuilt from a [planner.pipeline](planner.pipeline.md) output folder (`plan.npz`: `V_ret`, `levels`, `policy_w*`; `summary.json`: `scenario`, `chain.states`, `synthesis`). The scenario defaults to the stored one; the monitor uses its `p`. Plans without a stored policy refuse to start.

Waiting means pointing into the wind (no headway, drift with the current), moored inside the base cell.

## Gotchas

- Checkpoint visits count only at step boundaries, for all controllers, so the comparison uses the specification's time grid.
- Baselines may dock at any decision time; the policy only at boundaries.
- A heading action is held for the whole step Δ, and there is no automatic tacking: the policy tacks only by choosing headings on alternate sides of the wind in successive steps. It can only do that when the weather state tells it where the wind comes from (`wind_sectors`). On the synthetic test period with 16 headings (measured with the earlier 6 km checkpoint radius), 1 / 4 / 8 sectors give 39 / 25 / 21.5 % of the sailing time stalled in the no-go cone, 25 / 38 / 45 % of upwind legs close-hauled (45–70°) and 3.8 / 6.1 / 7.4 tacks per mission. The rest of the stalling is the wind changing during a step and the local wind differing from the map-mean sector.

## Tests

`test_controllers_run_missions`, `test_stored_policy_drives_runner_and_viewer` (stepping the runner gives the same result as `run_mission`). See [testing](../reference/testing.md).

## Related

[planner.solve](planner.solve.md) · [planner.evaluate](planner.evaluate.md)
