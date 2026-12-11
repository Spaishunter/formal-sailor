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

| Module | Contents | Used by |
|---|---|---|
| [utils.angles](utils.angles.md) | `bearing_deg(east, north)`, `wrap180`, `angle_diff(a, b)`, `to_components`, `direction_to_uv`, `uv_to_speed_dir` | engine, map builder, both planners |
| [utils.maps](utils.maps.md) | `load_map(path)`, `concat_maps(maps)`, `centred_axis(size, cell_km)`, `hourly_times(start, hours)`, `map_extent(half_extent_km, half_extent_y_km=None)`, `sha256_file(path)` | viewer, both planners, evaluation, mapgen, map builder |
| [utils.timeutil](utils.timeutil.md) | `period_mask(times, (start, end))`, `minute_str(t)` | both planners, evaluation report |
| [utils.stats](utils.stats.md) | `wilson(k, n)`, `week_bootstrap(values, weeks)`, `by_level_and_controller`, `start_weeks`, `lost_reasons` | [planner.evaluate](../planner/planner.evaluate.md), [rhplan.pipeline](../rhplan/rhplan.pipeline.md) |
| [utils.navigation](utils.navigation.md) | `best_vmg_heading(sim, target_xy)`, `hold_into_wind(sim)`, `crab_heading(vessel, sample, course)`, `track_length_km(x, y)` | both planners' controllers, mapgen best paths, evaluation metrics, multi-policy viewer |
| [utils.device](utils.device.md) | `available()`, `resolve_device()`, `supports_float64()`, `default_device()` | [engine.batch_torch](../engine/engine.batch_torch.md), `rhplan` |
| [utils.parallel](utils.parallel.md) | `shared`, `pool(workers)`, `pmap(fn, items, workers)`: process pools for fork (Linux, macOS) and spawn (Windows) | [planner.evaluate](../planner/planner.evaluate.md), [rhplan.pipeline](../rhplan/rhplan.pipeline.md) |
| [utils.jsonio](utils.jsonio.md) | `read_json`, `write_json`, `stable_hash`, and `to_json`, the `json.dump` default for numpy values | both planners (scenarios, summaries, model store), evaluation (folder, agents, episode cache, config), map builder (Copernicus file names), mapgen, OpenCPN baseline |
| [utils.plotting](utils.plotting.md) | `cell_grid`, `draw_land`, `action_arrows`, `attribution`, `credit`, `save_figure`: the map background of the result figures, and the data credit of every figure | [planner.figures](../planner/planner.figures.md), `rhplan/figures.py`, evaluation report, viewers, map previews, playback |

## How it works

- Each module stands alone. They import numpy/xarray and the standard library only (`plotting` reuses `maps.map_extent` and imports `matplotlib.pyplot` inside `save_figure` alone, `navigation` uses `angles`); `navigation` refers to `engine.simulation.Simulation` for type hints alone. None imports `mapbuilder`, `viewer` or anything in `planners`.
- Helpers take plain values (a time array, a half extent) rather than an `Environment` where that is enough, so they work on any dataset.

## Gotchas

- Put a helper here only when two packages need it or it has nothing to do with planning. Code that only one planner uses stays in that planner.
- Report formatting (`_pct`) looks alike in the two planners but is not identical (`50.0%` vs `50.0 %`), so it was left where it is. The JSON default and the per-cell figure grid were shared: [utils.jsonio](utils.jsonio.md), `cell_grid` in [utils.plotting](utils.plotting.md).

## What stays duplicated on purpose

- **The physics copies.** [engine.batch](../engine/engine.batch.md) and [engine.batch_torch](../engine/engine.batch_torch.md) repeat the engine physics in vectorised numpy and in PyTorch. They are tested against the engine and each other (`test_batch_matches_simulation`, `test_torch_batch_matches_numpy`), so a change to one must be made in all. The batch drag and beam terms keep their own `atan2` without `% 360`, so their results stay bit-identical to the torch copy.
- **Longitude wrapping** in [mapbuilder.grid](../mapbuilder/mapbuilder.grid.md) (`_unwrap_lon` around a reference longitude) is not a compass angle.

## Old names that still work

`engine.vessel.wrap180`, `planner.evaluate.wilson` and `week_bootstrap` are re-exported from their new home, so existing imports keep working. New code imports from `simulator.utils`.

## Tests

`tests/test_layout.py`: angles, `wilson`, `period_mask`, and the rule that `simulator` never imports `planners`. `tests/test_utils.py`: bearings and wrapping, speed/direction round trips, the stats helpers, `to_json`, `pmap` with fork and spawn workers; the spawn path end to end in `test_spawned_workers_give_the_serial_missions` (`tests/test_rhplan.py`). The other helpers are covered through the planner tests (`concat_maps` in `tests/test_planner.py`).

## Related

[architecture](../guides/architecture.md), [engine](../engine/engine.md), [planner](../planner/planner.md), [rhplan](../rhplan/rhplan.md), [conventions](../reference/conventions.md).
