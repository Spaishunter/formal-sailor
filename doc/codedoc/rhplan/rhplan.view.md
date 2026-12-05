---
tags: [codedoc, rhplan]
source: src/planners/rhplan/view.py
---

# rhplan.view

Part of [rhplan](rhplan.md).

## Purpose

Makes `sailor-rhplan run` output folders viewable: the receding-horizon planner replans live every day in `sailor-sim view`, and its comparison policies can sail beside it (`--baselines`). It is the `rhplan` entry of the `sailor_sim.policies` group ([viewer.policies](../viewer/viewer.policies.md)).

## Public API

`SOURCE = RHPolicies()`, a `PolicySource`:

| Member | Value |
|---|---|
| `name` | `"sailor-rhplan"` |
| `comparisons` | the registered baselines whose `available()` is true ([baselines](../baselines/baselines.md)): `waypoint`, `threshold`, `naive`, `isochrone`, `line-following`; plus `gweatherrouting` when `weatherrouting` is installed and `opencpn` when OpenCPN and its profile are set up. A property, checked each time it is read |
| `forecast_seed` | with `RunOptions.forecast_seed`, a `synthetic` forecast (or an `archive`'s synthetic fallback) gets that seed, for the planner and its comparison controllers alike |
| `comparisons_scenario_only` | True: the controllers read the forecasts and the map, never the window MDPs ([viewer.policies](../viewer/viewer.policies.md)) |
| `matches(folder)` | `summary.json` whose scenario has `window_days` |
| `runner_factory(folder, env, opts, controller=None)` | a factory of `RHMissionRunner`s sailing `RHPolicy` (recording its plans with `opts.record_plans`) or, with `controller`, that comparison policy (`make_policy`; a `ValueError` for a name not in `comparisons`) |

## How it works

The scenario comes from `opts.scenario` or from `summary.json`. A `ModelStore` reuses the window MDPs cached in `<folder>/models` and builds missing ones, on the GPU when one is present (`utils.device.default_device`). The departure is `opts.start`, else the first mission start in `summary.json`, else the start of the test period.

## Tests

`tests/test_layout.py::test_find_source_by_folder`. `tests/test_rhplan.py` drives `RHMissionRunner` in the viewer directly; the `--policy`/`--baselines` command line itself has no automated test.

## Related

[viewer.cli](../viewer/viewer.cli.md), [rhplan.base.runner](rhplan.base.runner.md), [planner.view](../planner/planner.view.md).
