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
| `RunOptions(scenario, start, seed, forecast_seed=None, record_plans=False)` | what the command line says about the mission: scenario JSON override, departure time (ISO, UTC), seed; `forecast_seed` (set by `eval-policy` with `forecast_per_seed`) replaces the seed of the planner's synthetic forecast errors; `record_plans` (set by `eval-policy` for policy agents) asks the runner to record where its plans expect the drone and their value maps; `device` ("numpy" or a PyTorch device; None = the source's default, the GPU if there is one) is set to "numpy" by `eval-policy --workers N`, whose workers would all allocate on the one GPU |
| `PolicySource` | the parent class of every source. To override: `matches(folder) -> bool` and `runner_factory(folder, env, opts, controller=None) -> new_runner`. With defaults: `name`; `comparisons` (controllers `--baselines` sails beside the policy, default none); `comparisons_scenario_only` (default False; True = these controllers depend on the scenario only, so `eval-policy` shares their cached episodes between policies, [evaluation.rollouts](../evaluation/evaluation.rollouts.md)); `scenario(folder) -> dict or None` (the scenario stored with the folder's policy, default None); `fingerprint(folder) -> str or None` (a hash of what the folder's episodes depend on, `eval-policy`'s cache key; default the hash of `scenario`); `setting_notes` (setting → one line on what it does, default empty) and `describe_settings(settings) -> str` (default `key = value, ...`) for the configuration table of `eval-policy`'s report ([evaluation.reportlib.settings](../evaluation/evaluation.reportlib.settings.md)) |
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

A runner is a `MissionRunner` ([viewer.runner](viewer.runner.md)): `step() -> bool`, `sim`, `done`, `controller` (optional `action`), `status()` and `geometry()`. [viewer.app](viewer.app.md), [viewer.multi](viewer.multi.md) and [evaluation.episodes](../evaluation/evaluation.episodes.md) read nothing else.

Everything the viewer shows about the planner comes from the runner, so the viewer knows no planner's internals (no V_ret, weather states or plans). All optional:

| Hook | Used for |
|---|---|
| `info_lines() -> [str]` | the mission block of the single viewer's info panel (default: mission time and checkpoints) |
| `brief_lines() -> [str]` | the planner's lines in each boat's block of the multi-policy viewer, e.g. action, monitor, weather (default: the controller's `action`) |
| `risk_map() -> [y, x] or None` | the `return risk` background; without it the background is not offered |
| `risk_key()` | hashable; the risk map is redrawn when it changes |
| `risk_legend() -> (threshold, label)` | the colour scale runs 0 to 2 × threshold, so the threshold is mid-scale; the colour-bar label |

 `eval-policy` also reads one optional `plan_records()`: None for a controller that does not plan, else a typed `PlanRecords` ([viewer.planrecords](viewer.planrecords.md)) with `windows` (one `WindowRecord` per replan with what the plan predicted, what its window MDP cost and its shape), `monitor_steps`, and with `record_plans` `states` (where the plans expected the drone) and `values` (the value per cell of the plan in force at each MDP step), for the predictions, compute and figures of its report ([evaluation.rollouts](../evaluation/evaluation.rollouts.md)). `rhplan.base.runner.RHMissionRunner` provides it.

Only a planner reads its own folders. `eval-policy` never opens one: it asks the folder's source for the stored scenario (`scenario`, laid under `--settings`) and for the cache key (`fingerprint`), [evaluation.agents](../evaluation/evaluation.agents.md).

## Gotchas

- Entry points are read from the installed package metadata. After adding or renaming one in `pyproject.toml`, reinstall (`uv pip install --python .venv -e ".[dev]"`), or `sources()` will not see it.
- `matches` must be cheap and specific: a folder that two sources accept is an error.
- Both planner sources keep the sha256 of `summary.json` as their `fingerprint`, the value the baseline cache was keyed by before the sources answered it, so cached baseline episodes stay valid. A new fingerprint makes `eval-policy` sail those episodes again.

## Tests

`tests/test_layout.py`: both planners are registered and recognise their folders, unknown folders fail, nothing in `simulator` imports `planners`, the sources answer `scenario` and `fingerprint` and the base class's defaults hold, and no evaluation module names `summary.json` (`test_the_sources_answer_for_their_folders`). `tests/test_planner.py` sails `sailor-plan` folders through `sailor-sim view --policy` (one, and two side by side).

## Related

[viewer.cli](viewer.cli.md), [planner.view](../planner/planner.view.md), [rhplan.view](../rhplan/rhplan.view.md).
