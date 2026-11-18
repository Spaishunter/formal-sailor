---
tags: [codedoc, utils]
source: src/simulator/utils/navigation.py
---

# utils.navigation

Part of [utils](utils.md).

## Purpose

Steering moves that the controllers of both planners share. They act on a running [engine.simulation](../engine/engine.simulation.md) `Simulation`.

## Public API

| Function | Does |
|---|---|
| `best_vmg_heading(sim, target_xy, allowed=None, n=36)` | heading (of `n` evenly spaced) with the best speed made good towards the target, current included; `allowed(h)` can rule headings out; `None` at the target. Tacks upwind by itself |
| `hold_into_wind(sim)` | wait: point into the wind (least drift) and moor if inside the base |

## How it works

`best_vmg_heading` was `planner.execute._best_vmg_heading` (also imported by `rhplan.runner`). `hold_into_wind` replaces the identical `_wait` / `_point_into_wind` in [planner.execute](../planner/planner.execute.md) and [rhplan.runner](../rhplan/rhplan.runner.md). Speeds come from the vessel's `target_speed`, so a new vessel works without changes.

## Tests

Covered by the controller tests in `tests/test_planner.py` and `tests/test_rhplan.py`.

## Related

[planner.execute](../planner/planner.execute.md), [rhplan.runner](../rhplan/rhplan.runner.md), [rhplan.routing](../rhplan/rhplan.routing.md).
