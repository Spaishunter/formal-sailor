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
| `scenario(folder)`, `fingerprint(folder)` | for `eval-policy` ([viewer.policies](../viewer/viewer.policies.md)): the `scenario` of `summary.json`, and the sha256 of that file (scenario and the run's departures; the baseline cache's key since before the sources answered it). None without `summary.json` |
| `runner_factory(folder, env, opts, controller=None)` | a factory of `RHMissionRunner`s sailing `RHPolicy` (recording its plans with `opts.record_plans`) or, with `controller`, that comparison policy (`make_policy`; a `ValueError` for a name not in `comparisons`) |
| `setting_notes`, `describe_settings(settings)` | for `eval-policy`'s configuration table ([evaluation.reportlib.settings](../evaluation/evaluation.reportlib.settings.md)): one line per scenario setting of `--settings` (`SETTING_NOTES`, kept beside the fields in [rhplan.base.config › The settings in words](rhplan.base.config.md#the-settings-in-words)), and the settings in a few words (`describe_settings`, e.g. "5-day window, 16 headings, coarse states (growth 0.5), direct navigation"; unknown keys as `key = value`) |


## How it works

The scenario comes from `opts.scenario` or from `summary.json`. The runners share one `RHSession` ([rhplan.base.session](rhplan.base.session.md)), whose `ModelStore` reuses the window MDPs cached in `<folder>/models` and builds missing ones, on `opts.device`, else on the GPU when one is present (`utils.device.default_device`). `eval-policy --workers N` sets `opts.device = "numpy"`: it creates a runner in each of N spawned workers, and on a GPU they all allocated on the same device and ran out of its memory (every planner episode crashed with `UR_RESULT_ERROR_OUT_OF_DEVICE_MEMORY` on an Intel Arc GPU). `ModelStore`'s own check (a store made in the parent and used in a worker) does not cover this, because here the store is made in the worker. With `--workers 1` the GPU is used. The departure is `opts.start`, else the first mission start in `summary.json`, else the start of the test period.

## Tests

`tests/test_layout.py::test_find_source_by_folder`, `tests/test_rhplan.py::test_view_describes_the_scenario_settings`, `tests/test_evaluation.py::test_workers_build_on_numpy`. `tests/test_rhplan.py` drives `RHMissionRunner` in the viewer directly; the `--policy`/`--baselines` command line itself has no automated test.

## Related

[viewer.cli](../viewer/viewer.cli.md), [rhplan.base.runner](rhplan.base.runner.md), [planner.view](../planner/planner.view.md).
