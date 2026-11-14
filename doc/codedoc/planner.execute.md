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

`MissionResult`: `controller, start, w0, outcome` (home, lost, timeout, refused), `mission` (home with all checkpoints), `k_final, lost_reason, hours, predicted` (Pr(mis), Pr(ret) at s0 for the policy), `log`, optional `track` ([n, 3] hours, x, y); `as_row()`.

### Controllers

| Class | Behaviour |
|---|---|
| `PolicyController(plans, V_ret, headings, p)` | acts at boundaries from `plans[w0].solution.policy`; refuses when the plan does not start; logs when V_ret*(s_t) drops below p (the policy itself already follows π_ret there) |
| `WaypointController()` | best velocity made good (incl. current) towards the next checkpoint, waits inside it until it counts, then home and dock |
| `ThresholdController(gust_mps=18, wave_m=4)` | the same, but only headings whose cell one cell ahead is below the limits; waits if none; returns to base whenever damaged and resumes after repair |

Waiting means pointing into the wind (no headway, drift with the current), moored inside the base cell.

## Gotchas

- Checkpoint visits count only at step boundaries, for all controllers, so the comparison uses the specification's time grid.
- Baselines may dock at any decision time; the policy only at boundaries.

## Tests

`test_controllers_run_missions`. See [[testing]].

## Related

[[planner.solve]] · [[planner.evaluate]]
