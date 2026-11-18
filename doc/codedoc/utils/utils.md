---
tags: [codedoc, utils, component]
source: src/simulator/utils/
---

# utils

Back to [index](../README.md).

## Purpose

Small helpers that more than one package needs: the simulator itself (engine, viewer) and both planners. Before, they were private functions copied between modules or imported across packages (`rhplan` reached into `planner.execute._best_vmg_heading`, the viewer into `planner.cli._load`). Now they have one home inside the simulator, so the planners can use them without the simulator depending on a planner ([architecture › Two packages](../guides/architecture.md#two-packages)).

## Public API

Import from the module, e.g. `from simulator.utils.maps import load_map`. The package `__init__` exports nothing.

| Module | Contents |
|---|---|
| [utils.angles](utils.angles.md) | `bearing_deg(east, north)`, `angle_diff(a, b)` |
| [utils.maps](utils.maps.md) | `load_map(path)`, `concat_maps(maps)`, `map_extent(half_extent_km)` |
| [utils.timeutil](utils.timeutil.md) | `period_mask(times, (start, end))` |
| [utils.stats](utils.stats.md) | `wilson(k, n)`, `week_bootstrap(values, weeks)` |
| [utils.navigation](utils.navigation.md) | `best_vmg_heading(sim, target_xy)`, `hold_into_wind(sim)` |
| [utils.device](utils.device.md) | `available()`, `resolve_device()`, `default_device()` |

## How it works

- Each module stands alone. They import numpy/xarray only; `navigation` refers to `engine.simulation.Simulation` for type hints alone. None imports `mapbuilder`, `viewer` or anything in `planners`.
- Helpers take plain values (a time array, a half extent) rather than an `Environment` where that is enough, so they work on any dataset.

## Gotchas

- Put a helper here only when two packages need it or it has nothing to do with planning. Code that only one planner uses stays in that planner.
- Report formatting (`_pct`, `_json`) and figure helpers (`_grid`) look alike in the two planners but are not identical (`50.0%` vs `50.0 %`), so they were left where they are.

## Tests

`tests/test_layout.py`: angles, `wilson`, `period_mask`, and the rule that `simulator` never imports `planners`. The other helpers are covered through the planner tests (`concat_maps` in `tests/test_planner.py`).

## Related

[engine](../engine/engine.md), [planner](../planner/planner.md), [rhplan](../rhplan/rhplan.md), [conventions](../reference/conventions.md).
