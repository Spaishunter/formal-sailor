---
tags: [codedoc, viewer]
source: src/simulator/viewer/policies.py
---

# viewer.policies

Part of [engine](../engine/engine.md) (engine and viewer).

## Purpose

Lets `sailor-sim view --policy FOLDER` sail a planner's policy without the viewer importing any planner. Planners plug in through Python entry points, which keeps the dependency one-way ([architecture › Two packages](../guides/architecture.md#two-packages)).

## Public API

| Name | Meaning |
|---|---|
| `GROUP = "sailor_sim.policies"` | the entry-point group planners register under |
| `RunOptions(scenario, start, seed, forecast_seed=None)` | what the command line says about the mission: scenario JSON override, departure time (ISO, UTC), seed; `forecast_seed` (set by `eval-policy` with `forecast_per_seed`) replaces the seed of the planner's synthetic forecast errors |
| `PolicySource` (protocol) | `name`; `comparisons` (controllers `--baselines` sails beside the policy); optional `comparisons_scenario_only` (True = these controllers depend on the scenario only, so `eval-policy` shares their cached episodes between policies, [evaluation.rollouts](../evaluation/evaluation.rollouts.md)); `matches(folder) -> bool`; `runner_factory(folder, env, opts, controller=None) -> (new_runner, state_names)` |
| `sources()` | the installed sources, in entry-point order |
| `find_source(folder, registered=None)` | the one source that recognises the folder; `ValueError` if none or several do |

Registered sources (`pyproject.toml`):

```toml
[project.entry-points."sailor_sim.policies"]
planner = "planners.planner.view:SOURCE"   # sailor-plan run folders
rhplan = "planners.rhplan.view:SOURCE"     # sailor-rhplan run folders
```

## How it works

[viewer.cli](viewer.cli.md) loads the map with `utils.maps.load_map`, asks `find_source` for each `--policy` folder, and calls `runner_factory`. The factory returns a function that builds a fresh mission runner (the viewer calls it again on restart) and the weather state names for the side panel (or `None`). With `--baselines`, the viewer calls `runner_factory(..., controller=c)` for each `c` in the first matching source's `comparisons`.

A runner is duck-typed. [viewer.app](viewer.app.md) and [viewer.multi](viewer.multi.md) use `step() -> bool`, `sim`, `done`, `k`, `mission`, `rs` (base and checkpoints), `state`, `controller` and `result`. Optionally they also use `risk_map`, `risk_key`, `risk_threshold` and `info_lines` for the risk overlays and the panel. `planner.execute.MissionRunner` and `rhplan.runner.RHMissionRunner` both provide them.

## Gotchas

- Entry points are read from the installed package metadata. After adding or renaming one in `pyproject.toml`, reinstall (`uv pip install --python .venv -e ".[dev]"`), or `sources()` will not see it.
- `matches` must be cheap and specific: a folder that two sources accept is an error.

## Tests

`tests/test_layout.py`: both planners are registered and recognise their folders, unknown folders fail, and nothing in `simulator` imports `planners`. `tests/test_planner.py` sails `sailor-plan` folders through `sailor-sim view --policy` (one, and two side by side).

## Related

[viewer.cli](viewer.cli.md), [planner.view](../planner/planner.view.md), [rhplan.view](../rhplan/rhplan.view.md).
