---
tags: [codedoc, planner]
source: src/simulator/planner/execute.py
---

# planner.execute

Part of [[planner]].

## Purpose

Runs a mission in the continuous simulator ([[engine.simulation]]) with a controller: the synthesised policy or a baseline.

## Public API

### run_mission

`run_mission(env, rs, mission, controller, states, start_time, seed=0, decision_s=600, keep_track=False) -> MissionResult`

Starts the drone moored in the base cell. At every MDP step boundary it updates the automaton from the drone's cell (same semantics as the MDP, for every controller) and asks the controller to act; between boundaries it asks every `decision_s`. `states` is the weather state per map hour.

`run_mission` is `MissionRunner(...)` stepped to the end.

### MissionRunner

`MissionRunner(env, rs, mission, controller, states, start_time, seed=0, decision_s=600, keep_track=False)` sets up the mission (calls `controller.start`); `step()` advances one engine step and returns False once the mission is over (`done`, `result`). Members a viewer reads: `sim`, `k` (automaton state), `hours`, `state(boundary)`, `ctx.log`. Used by [[viewer.app#Policy mode]].

`MissionResult`: `controller, start, w0, outcome` (home, lost, timeout, refused), `mission` (home with all checkpoints), `k_final, lost_reason, hours, predicted` (Pr(mis), Pr(ret) at s0 for the policy), `log`, optional `track` ([n, 3] hours, x, y); `as_row()`.

### Controllers

| Class | Behaviour |
|---|---|
| `PolicyController(plans, V_ret, headings, p)` | acts at boundaries from `plans[w0].solution.policy`; refuses when the plan does not start; logs when V_ret*(s_t) drops below p (the policy itself already follows π_ret there) |
| `WaypointController()` | best velocity made good (incl. current) towards the next checkpoint, waits inside it until it counts, then home and dock |
| `ThresholdController(gust_mps=18, wave_m=4)` | the same, but only headings whose cell one cell ahead is below the limits; waits if none; returns to base whenever damaged and resumes after repair |

`PolicyController` also keeps `action` (the last policy action as text), `v_ret` (V_ret* at the last boundary) and `below` (monitor active) for display.

### load_policy

`load_policy(out_dir, scenario=None) -> LoadedPolicy(controller, levels, state_names, scenario)`: a `PolicyController` rebuilt from a [[planner.pipeline]] output folder (`plan.npz`: `V_ret`, `levels`, `policy_w*`; `summary.json`: `scenario`, `chain.states`, `synthesis`). The scenario defaults to the stored one; the monitor uses its `p`. Plans without a stored policy refuse to start.

Waiting means pointing into the wind (no headway, drift with the current), moored inside the base cell.

## Gotchas

- Checkpoint visits count only at step boundaries, for all controllers, so the comparison uses the specification's time grid.
- Baselines may dock at any decision time; the policy only at boundaries.
- A heading action is held for the whole step Δ: the policy cannot tack within a step. When the wind turns against the chosen heading the drone stalls in the no-go cone. On the synthetic test period (16 headings) that is about 39 % of the policy's sailing time with one wind sector and 25 % with four (8 headings: 43 % and 29 %). A course-made-good action with automatic tacking would remove it, but [[planner.batch]] and the estimate would have to follow.

## Tests

`test_controllers_run_missions`, `test_stored_policy_drives_runner_and_viewer` (stepping the runner gives the same result as `run_mission`). See [[testing]].

## Related

[[planner.solve]] · [[planner.evaluate]]
