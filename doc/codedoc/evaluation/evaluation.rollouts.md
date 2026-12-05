---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/rollouts.py
---

# evaluation.rollouts

Part of [evaluation](evaluation.md).

## Purpose

Stage 2: sail every agent (the policy and each baseline) on every run of each map (`MapSpec.episodes()`: the (start, seed) pairs the `--preset` chose, [evaluation.config](evaluation.config.md)) and save the raw trajectories. Nothing is measured here.

## Public API

| Name | Meaning |
|---|---|
| `Rollouts(cfg, agents, folder, registered=None, cache=None, log=print)` | the stage: `agents` ([evaluation.agents](evaluation.agents.md)) on an [EvalFolder](evaluation.folder.md) whose maps are resolved; `registered` replaces the installed policy sources (tests), `cache` the baseline cache folder |
| `Rollouts.run(workers=1) -> {ran, cached, errors}` | sail what is missing |
| `EpisodeCache(root)` | the baseline cache: `key(...)`, `load(...)`, `save(...)` |
| `Sailor` | what a worker needs (agents, maps, scenarios, time limits, folder), pickled once per worker; `sail((agent, map, start, seed)) -> meta`, never raises |
| `code_hash(source)` | provenance: sha256 of the engine and the source's package |
| `TRAJ_COLUMNS` | `t_s, hours, x_km, y_km, heading_deg, speed_mps, sog_mps, cog_deg, damage, twa_deg, k, action`; `twa_deg` is the true wind angle of the step that ended at the point (NaN at the start and while moored in the base, [engine.simulation](../engine/engine.simulation.md)) |

Plan records (`<start>_s<seed>_windows.parquet`, planning agents only): the runner's optional `episode_stats()` ([viewer.policies](../viewer/viewer.policies.md)), one row per replan with what the plan predicted (`pr_mis`, `pr_lost`, `pr_lost_exec`, `value`, `aborted`, `mu`, `delta`) and what its window MDP cost (`states`, `edges`, `rollouts`, `matrix_mb`, `build_s`, `device`, `cells`, `window_steps`, and the measured `synth_s`). `plan_summary(stats)` turns them into the meta row's `plan`: `replans`, `monitor_steps`, `aborted_windows`, `pred_loss` (1 − Π(1 − `pr_lost_exec`)), `device` and the means per window of `states`, `edges`, `rollouts`, `matrix_mb`, `build_s`, `synth_s`. None (no `plan` key) for a controller that does not plan.

Value maps (`<start>_s<seed>_values.parquet`, planning policy agents only): of the runner's optional `value_maps()` (`hours [S]`, `cells [C, 2]`, `values [S, C]`, one map per MDP step, [rhplan.base.runner](../rhplan/rhplan.base.runner.md)), `series_values(vm, hours)` keeps the steps the report's weather series shows (for each of the `SERIES_N` = 8 moments `series_hours(hours)`, evenly from departure to the end, the last step at or before it) as rows `hours, iy, ix, value`, cells with a value only. So a long mission stores eight maps, not one per step.

Planned states (`<start>_s<seed>_states.parquet`, policy agents only): the runner's `planned_states()` rows `hours, iy, ix, p` when it has any ([viewer.policies](../viewer/viewer.policies.md)); policy agents are built with `RunOptions(record_plans=True)`, controllers without. Not in the baseline cache.

Trajectory (`<start>_s<seed>.parquet`): one row per engine step from the simulator's `track` ([engine.simulation](../engine/engine.simulation.md)), with `hours` since departure, `k` the runner's checkpoint progress and `action` the controller's `action` label (if it has one).

Episode meta (`episodes.jsonl`): `agent, map, start, seed, status (ok/error), outcome, raw_outcome, lost_reason, k_final, n_checkpoints, hours, steps, pointing_deg (the vessel's no-go half angle), departure, checkpoints, base, events (last 5), error (traceback), traj, wall_s`, and `plan` for a planning agent (above); `imported_from` for the episodes of an earlier policy ([evaluation.history](evaluation.history.md)).

## How it works

- The worker loads the map (one per worker, cached), finds the policy source of the agent's folder, and builds a runner with `runner_factory(folder, env, RunOptions(scenario, start, seed), controller)` ([viewer.policies](../viewer/viewer.policies.md)). It steps the runner until it is done or `time_limit_h` has passed.
- Outcome: `success` when the runner's result says the mission was accomplished (`result.mission`), `timeout` when the time limit stopped it, otherwise the planner's own outcome (`lost`, `timeout`, `aborted`, `home`, `refused`). `k_final` is the highest checkpoint count reached (the original planner's "window missed" automaton state does not count).
- Checkpoints and base for the plots come from `runner.rs.scenario` (`checkpoints` with `x_km`/`y_km`, `base_xy_km`).
- Errors: any exception in an episode is caught and recorded (`status: error`, outcome `error`, traceback); the run goes on.
- Each (agent, map) folder records `key.json` (`Agent.key`, provenance only) = agent spec, hash of the policy's `summary.json`, map sha256, seeds, starts, `runs` (the preset), time limit, scenario file hash, `forecast_per_seed`, package version, `ROLLOUT_VERSION` (6: the value maps; 5: the plan records; 4: the trajectories have `twa_deg`) and a hash of the engine and planner source code. Every run starts the folder afresh: the policy always sails again, a baseline's episodes come from the cache below (a crashed episode is never cached, so it is sailed again). There used to be a second reuse of whole (agent, map) folders by this key; the episode cache covers it.
- **Baseline cache** (`EpisodeCache`, `cache` = `_baselines` beside the output folder, so `data/results/eval/_baselines` is shared by all evaluations and reruns): every finished baseline episode is saved at once as `<key hash>/<start>_s<seed>.parquet` and `.json`. The key is the one above without the agent's name, the seeds, the starts and `runs`, so another config, another name or more departures sail only what is new, and an interrupted run keeps its finished baselines. If the source sets `comparisons_scenario_only` ([viewer.policies](../viewer/viewer.policies.md)) and the map has `starts`, a `controller:` baseline is keyed by its scenario instead of the policy folder, so different policies share it.
- Tasks run map by map, in a fixed order; with `workers > 1` in a spawned pool ([utils.parallel](../utils/utils.parallel.md)). One log line per episode: agent, map, start, seed, outcome, hours, wall time.

## Gotchas

- The baseline cache does not notice a changed forecast archive with the same path, or changes in `rollouts.py` itself: raise `ROLLOUT_VERSION` (in `agents.py`), or delete `_baselines` (it is only a cache).
- `k_final` includes the checkpoint that ends the mission: the runner counts it after the last track point.
- Spawn, not fork: polars in the parent deadlocks forked workers. Each spawned worker imports the planner and loads the map once.
- An agent's `settings` write a scenario JSON into `out/scenarios/<agent>__<map>.json` (`Agent.scenario`). Its hash is part of the key, so each configuration has its own cache entries.

## Tests

`test_pipeline_end_to_end` (1 and 2 workers): a test policy source on a tiny synthetic map, an injected crash, the time limit, the baseline's episodes from the cache on the second run, its crashed one sailed again. `test_baselines_are_cached_across_evaluations`, `test_settings_configure_a_policy_baseline_on_the_map_scenario`, `test_success_counts_the_last_checkpoint`.

## Related

[evaluation.stats](evaluation.stats.md) · [rhplan.view](../rhplan/rhplan.view.md) · [planner.view](../planner/planner.view.md)
