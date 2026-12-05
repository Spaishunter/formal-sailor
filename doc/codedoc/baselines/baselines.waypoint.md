---
tags: [codedoc, baselines]
source: src/planners/baselines/waypoint.py
---

# baselines.waypoint

Part of [baselines](baselines.md).

## Purpose

The two baselines of the proposal: a waypoint follower and the gust-limit rule. One copy serves both planners; the first planner's return-home variants are children ([planner.execute](../planner/planner.execute.md)).

## Public API

| Class | Behaviour |
|---|---|
| `WaypointPolicy()` (`waypoint`) | best velocity made good (incl. current, tacking; `utils.navigation.best_vmg_heading`) towards `target()`, the next checkpoint; holds when there is none |
| `ThresholdPolicy(gust_mps=18, wave_m=4, look_km=None)` (`threshold`) | the same, only on headings whose point `look_km` ahead (default one cell) has expected gusts and waves within the limits (`safe`, `allowed`); waits if none is left; with a repairing base (`ctx.base_repair`) it sails there when damaged and waits until repaired |

Hooks for children: `target(ctx, sim, s)` (where to sail, None = hold) and `allowed(ctx, sim, s)` (a heading filter, None = all).

## How it works

"Expected" weather is `ctx.weather_at` ([baselines.base](baselines.base.md#context)): the forecast in force under `rhplan`, the simulated weather under `planner`. A missing wave height counts as calm; a missing gust value (off the map) fails the check.

## Tests

`test_controllers_and_levels_run`, `test_multi_viewer_sails_the_planner_and_baselines_side_by_side`, `test_controllers_run_missions`. See [testing](../reference/testing.md).

## Related

[baselines.course](baselines.course.md) · [utils.navigation](../utils/utils.navigation.md)
