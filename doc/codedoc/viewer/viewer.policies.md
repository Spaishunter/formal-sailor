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
| `RunOptions(scenario, start, seed, forecast_seed=None, record_plans=False)` | what the command line says about the mission: scenario JSON override, departure time (ISO, UTC), seed; `forecast_seed` (set by `eval-policy` with `forecast_per_seed`) replaces the seed of the planner's synthetic forecast errors; `record_plans` (set by `eval-policy` for policy agents) asks the runner to record where its plans expect the drone |
| `PolicySource` (protocol) | `name`; `comparisons` (controllers `--baselines` sails beside the policy); optional `comparisons_scenario_only` (True = these controllers depend on the scenario only, so `eval-policy` shares their cached episodes between policies, [evaluation.rollouts](../evaluation/evaluation.rollouts.md)); `matches(folder) -> bool`; `runner_factory(folder, env, opts, controller=None) -> new_runner` |
| `sources()` | the installed sources, in entry-point order |
| `find_source(folder, registered=None)` | the one source that recognises the folder; `ValueError` if none or several do |

Registered sources (`pyproject.toml`):

```toml
[project.entry-points."sailor_sim.policies"]
planner = "planners.planner.view:SOURCE"   # sailor-plan run folders
rhplan = "planners.rhplan.view:SOURCE"     # sailor-rhplan run folders
```

## How it works

[viewer.cli](viewer.cli.md) loads the map with `utils.maps.load_map`, asks `find_source` for each `--policy` folder, and calls `runner_factory`. It returns a function that builds a fresh mission runner (the viewer calls it again on restart). With `--baselines`, the viewer calls `runner_factory(..., controller=c)` for each `c` in the first matching source's `comparisons`.

A runner is duck-typed. [viewer.app](viewer.app.md), [viewer.multi](viewer.multi.md) and [evaluation.rollouts](../evaluation/evaluation.rollouts.md) use `step() -> bool`, `sim`, `done`, `k`, `hours`, `mission` (`n_cp`, optional `failed`), `rs` (`base_cell`, `checkpoint_cells`, `scenario.checkpoints` with `x_km`/`y_km`, `scenario.base_xy_km`), `controller` (optional `action`) and `result` (`outcome`, `mission`, `hours`, `lost_reason`).

Everything the viewer shows about the planner comes from the runner, so the viewer knows no planner's internals (no V_ret, weather states or plans). All optional:

| Hook | Used for |
|---|---|
| `info_lines() -> [str]` | the mission block of the single viewer's info panel (default: mission time and checkpoints) |
| `brief_lines() -> [str]` | the planner's lines in each boat's block of the multi-policy viewer, e.g. action, monitor, weather (default: the controller's `action`) |
| `risk_map() -> [y, x] or None` | the `return risk` background; without it the background is not offered |
| `risk_key()` | hashable; the risk map is redrawn when it changes |
| `risk_legend() -> (threshold, label)` | the colour scale runs 0 to 2 × threshold, so the threshold is mid-scale; the colour-bar label |

 `eval-policy` also reads an optional `planned_states()` (rows `hours, iy, ix, p`, or None) and `value_maps()` (`hours`, `cells`, `values [S, C]`: the value per cell of the plan in force at each MDP step, or None) for the figures of its report, and an optional `episode_stats()` (a dict with `windows`, one record per replan with what the plan predicted and what it cost, and `monitor_steps`; or None for a controller that does not plan) for the predictions and compute of the review ([evaluation.rollouts](../evaluation/evaluation.rollouts.md)). `planner.execute.MissionRunner` and `rhplan.base.runner.RHMissionRunner` provide every hook.

## Gotchas

- Entry points are read from the installed package metadata. After adding or renaming one in `pyproject.toml`, reinstall (`uv pip install --python .venv -e ".[dev]"`), or `sources()` will not see it.
- `matches` must be cheap and specific: a folder that two sources accept is an error.

## Tests

`tests/test_layout.py`: both planners are registered and recognise their folders, unknown folders fail, and nothing in `simulator` imports `planners`. `tests/test_planner.py` sails `sailor-plan` folders through `sailor-sim view --policy` (one, and two side by side).

## Related

[viewer.cli](viewer.cli.md), [planner.view](../planner/planner.view.md), [rhplan.view](../rhplan/rhplan.view.md).
