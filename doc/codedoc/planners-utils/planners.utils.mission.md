---
tags: [codedoc, planners-utils]
source: src/planners/utils/mission.py
---

# planners.utils.mission

Part of [planners.utils](planners.utils.md).

## Purpose

What the two planners' mission runners share: [planner.execute › MissionRunner](../planner/planner.execute.md#missionrunner) and `RHMissionRunner` ([rhplan.base.runner › Missions](../rhplan/rhplan.base.runner.md#missions)). Both had their own copy of the drone's departure, the step counters, the track recording, the viewer's grid and log lines and the run-to-the-end loop.

## Public API

`MissionRunnerBase`, the parent class of both runners:

| Member | Does |
|---|---|
| `_start(env, rs, sc, start_time, seed, decision_s, keep_track, base_cell, moored, vessel_cls=None) -> Simulation` | the `Simulation` of a `sc.vessel` (or of `vessel_cls`: `RHMissionRunner` passes `sc.true_vessel()`) in the centre of `rs.base_cell` (`base_cell` is the simulation's harbour, None for none; `moored` departs moored); sets `t0`, `per` (engine steps per MDP step), `every` (engine steps between decisions), `track` and `i` |
| `hours` | mission time since departure |
| `n_cp`, `k`, `visited`, `_set_k(k)` | the checkpoints; the automaton's state (`n_cp + 1`: failed, a missed window); the checkpoints reached in order (kept when the mission fails); set the state |
| `status()`, `geometry()` | the mission runner interface ([viewer.runner](../viewer/viewer.runner.md)): `MissionStatus` from `visited`, `result` (`outcome`, `mission`, `lost_reason`, `hours`) and `done`; `MissionGeometry` from `rs` (base and checkpoints in km, base cell, accepted cells) |
| `_advance()` | one engine step; records `(hours, x, y)` at decision steps when keeping the track |
| `_close() -> False` | ends the mission: `hours` and `track` into `result`, `done = True` |
| `cell_map(values)` | per-cell values (`rs.cells` order) on the grid, NaN outside the MDP cells (`cell_grid` of [utils.plotting](../utils/utils.plotting.md)); the runners' `risk_map()` |
| `log_lines(n=3)` | the last `n` log messages as info-panel lines |
| `run()` | `step()` until the mission is over; the `result` |

A child sets `rs`, `ctx`, `controller`, `result` and `done`, sets the automaton's state with `_set_k`, and defines `step()`. Both runners move the automaton right after the engine step (`_advance`) that reached a checkpoint, so `status()` counts it at the track point that step recorded.

## Gotchas

- Only the mechanics are shared. The mission automaton (checkpoints at MDP step boundaries in the first planner, at every engine step in the receding-horizon one), the outcomes and the results stay in each runner, because the two planners define them differently.
- Which statuses count as lost is `LOST_STATUSES` of [engine.simulation](../engine/engine.simulation.md#status).

## Tests

Through the runners: `test_controllers_run_missions`, `test_stored_policy_drives_runner_and_viewer` (`tests/test_planner.py`), `test_controllers_and_levels_run` (`tests/test_rhplan.py`). See [testing](../reference/testing.md).

## Related

[planner.execute](../planner/planner.execute.md) · [rhplan.base.runner](../rhplan/rhplan.base.runner.md) · [viewer.policies](../viewer/viewer.policies.md)
