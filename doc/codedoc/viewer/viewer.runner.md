---
tags: [codedoc, viewer]
source: src/simulator/viewer/runner.py
---

# viewer.runner

Part of [engine](../engine/engine.md) (engine and viewer).

## Purpose

The interface of a mission runner, the object a planner's policy source builds ([viewer.policies](viewer.policies.md)) and the viewer and `eval-policy` step. It used to be a duck type described in prose, read at depth (`runner.rs.scenario.checkpoints[i].x_km`, `runner.mission.n_cp`, `runner.result.mission`). Now it is a `typing.Protocol` with two small values, so the simulator side never sees a planner's scenario, automaton or result types.

## Public API

| Name | Meaning |
|---|---|
| `MissionRunner` (Protocol, `runtime_checkable`) | `sim` (the `Simulation`, [engine.simulation](../engine/engine.simulation.md)), `done`, `controller` (`name`; optional `action` label), `step() -> bool` (one engine step, False once the mission is over), `status() -> MissionStatus`, `geometry() -> MissionGeometry` |
| `MissionStatus` | `visited` (checkpoints reached in order, never decreasing), `n_checkpoints`, `hours` (since departure; at the end the mission's hours), `done`, `outcome` ("" while under way, then the runner's word: success, home, lost, timeout, aborted, refused), `accomplished`, `lost_reason`, `failed` (a time window was missed: `sailor-plan`'s returning-without state) |
| `MissionGeometry` | `base_xy_km`, `checkpoints_xy_km` (km, x east, y north); optional `base_cell` (iy, ix) and `checkpoint_cells` (per checkpoint the [n, 2] accepted grid cells); `n_checkpoints` |

Optional members on top, looked up with `hasattr`: the viewer's `info_lines()`, `brief_lines()`, `risk_map()`, `risk_key()`, `risk_legend()` ([viewer.policies](viewer.policies.md)), and `eval-policy`'s `plan_records()` ([viewer.planrecords](viewer.planrecords.md)).

## How it works

`MissionRunnerBase` ([planners.utils.mission](../planners-utils/planners.utils.mission.md)) implements `status()` and `geometry()` for both planners' runners from their resolved scenario, checkpoint automaton and result. The viewer ([viewer.app](viewer.app.md), [viewer.multi](viewer.multi.md)) draws the mission from `geometry()` and its state from `status()`. `eval-policy` steps a runner with `episodes.record_episode` ([evaluation.episodes](../evaluation/evaluation.episodes.md)).

The status is current after each `step`: a checkpoint reached in an engine step is counted at the track point that step recorded, so the trajectory's `k` column needs no correction.

## Gotchas

- `visited` is not the automaton state: for `sailor-plan` a missed window moves the automaton to `n_cp + 1`, which `status()` reports as `failed` with `visited` unchanged.
- `outcome` is the runner's own word. `accomplished` is what counts as success (`sailor-plan`: home with every checkpoint; `sailor-rhplan`: every checkpoint).

## Tests

`test_recorder_sails_any_runner_without_a_map` (`tests/test_evaluation.py`, a scripted runner and a stand-in simulation); the evaluation's fake `StraightRunner` implements the protocol in a few lines; the planners' runners through `test_stored_policy_drives_runner_and_viewer` (`tests/test_planner.py`) and `test_controllers_and_levels_run` (`tests/test_rhplan.py`). See [testing](../reference/testing.md).

## Related

[viewer.policies](viewer.policies.md) · [viewer.app](viewer.app.md) · [evaluation.episodes](../evaluation/evaluation.episodes.md) · [planners.utils.mission](../planners-utils/planners.utils.mission.md)
