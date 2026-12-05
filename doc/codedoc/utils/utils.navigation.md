---
tags: [codedoc, utils]
source: src/simulator/utils/navigation.py
---

# utils.navigation

Part of [utils](utils.md).

## Purpose

Steering moves that the controllers of both planners and the best-path search ([mapgen.paths.search](../mapgen/mapgen.paths.search.md)) share. They act on a running [engine.simulation](../engine/engine.simulation.md) `Simulation`.

## Public API

| Function | Does |
|---|---|
| `best_vmg_heading(sim, target_xy, allowed=None, n=36)` | heading (of `n` evenly spaced) with the best speed made good towards the target, current included; `allowed(h)` can rule headings out; `None` at the target. Tacks upwind by itself |
| `hold_into_wind(sim)` | wait: point into the wind (least drift) and moor if inside the base |
| `track_length_km(x_km, y_km) -> float` | distance along a track of points, the sum of its straight legs; the `path_length` metric ([evaluation.metrics](../evaluation/evaluation.metrics.md)) and the multi-policy viewer ([viewer.multi](../viewer/viewer.multi.md)) |
| `crab_heading(vessel, sample, course) -> (heading, sog)` | the heading whose speed through water plus the current makes good `course`, and the speed over ground along it; three fixed-point steps, because the polar speed depends on the heading; `(course, 0)` where the cross current is stronger than the boat |

## How it works

`best_vmg_heading` was `planner.execute._best_vmg_heading` (also imported by `rhplan.base.runner`). `hold_into_wind` replaces the identical `_wait` / `_point_into_wind` in [planner.execute](../planner/planner.execute.md) and [rhplan.base.runner](../rhplan/rhplan.base.runner.md). `crab_heading` was `evaluation.playback.crab_heading`; the isochrone baseline ([baselines.routing](../baselines/baselines.routing.md)) used a one-step copy (`_crab`) and now calls it too. Speeds come from the vessel's `target_speed`, so a new vessel works without changes.

## Tests

Covered by the controller tests in `tests/test_planner.py` and `tests/test_rhplan.py`, and `crab_heading` by the best paths of `tests/test_testmaps.py`.

## Related

[planner.execute](../planner/planner.execute.md), [rhplan.base.runner](../rhplan/rhplan.base.runner.md), [baselines.routing](../baselines/baselines.routing.md).
