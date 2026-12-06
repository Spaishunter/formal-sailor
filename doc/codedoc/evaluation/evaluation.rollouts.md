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
| `EpisodeCache(root)` | the baseline cache, an `EpisodeStore` at `root` ([evaluation.episodes](evaluation.episodes.md)): `key(...)`; `load(...)` and `save(...)` copy an episode with its side files (`EpisodeStore.copy`) |
| `Sailor` | what a worker needs (agents, maps, scenarios, time limits, folder, `device`: `"numpy"` when the episodes sail in a pool of workers, passed on as `RunOptions.device`), pickled once per worker; `sail((agent, map, start, seed)) -> meta`, never raises |
| `code_hash(source)` | provenance: sha256 of the engine and the source's package |
| `TRAJ_COLUMNS` (in [evaluation.episodes](evaluation.episodes.md)) | `t_s, hours, x_km, y_km, heading_deg, speed_mps, sog_mps, cog_deg, damage, twa_deg, k, action`; `twa_deg` is the true wind angle of the step that ended at the point (NaN at the start and while moored in the base, [engine.simulation](../engine/engine.simulation.md)) |

The runner's one optional hook `plan_records()` ([viewer.policies](../viewer/viewer.policies.md)) gives everything about the plans as a typed `PlanRecords` ([viewer.planrecords](../viewer/viewer.planrecords.md)). The sailor calls its `write`, one file per kind of `SIDES` beside the trajectory, and stores its `summary()` as the meta row's `plan`:

Plan records (`<start>_s<seed>_windows.parquet`, planning agents only): one row per replan, the fields of `WindowRecord`: what the plan predicted (`pr_mis`, `pr_lost`, `pr_lost_exec`, `value`, `aborted`, `mu`, `delta`) and what its window MDP cost and looked like (`states`, `edges`, `rollouts`, `matrix_mb`, `build_s`, `synth_s`, `device`, and the shape `cells`, `window_steps`, `step_hours`, `window_h`, `n_headings`, `samples_side`, `est_dt_s`). The meta row's `plan` is `PlanRecords.summary()`: `replans`, `monitor_steps`, `aborted_windows`, `pred_loss` (1 − Π(1 − `pr_lost_exec`)), `device`, the means per window of the costs and the window MDP's shape of the first replan. None (no `plan` key) for a controller that does not plan.

Value maps (`<start>_s<seed>_values.parquet`, planning policy agents only): of the records' `values` (one map per MDP step, [rhplan.base.runner](../rhplan/rhplan.base.runner.md)), `ValueMaps.series(hours)` keeps the steps the report's weather series shows (for each of the `SERIES_N` = 8 moments `series_hours(hours)`, evenly from departure to the end, the last step at or before it) as rows `moment` (the moment's index), `hours, iy, ix, value`, cells with a value only. So a long mission stores eight maps, not one per step, and the report finds each by its index.

Planned states (`<start>_s<seed>_states.parquet`, policy agents only): the records' `states`, columns `hours, iy, ix, p`; policy agents are built with `RunOptions(record_plans=True)`, controllers without.

Trajectory (`<start>_s<seed>.parquet`): one row per engine step from the simulator's `track` ([engine.simulation](../engine/engine.simulation.md)), with `hours` since departure, `k` the runner's checkpoint progress and `action` the controller's `action` label (if it has one).

Episode meta (`episodes.jsonl`, schema `episodes.new_meta`): `agent, map, start, seed, status (ok/error), outcome, raw_outcome, lost_reason, k_final, n_checkpoints, hours, steps, pointing_deg (the vessel's no-go half angle), departure, checkpoints, base, events (last 5), error (traceback), traj, wall_s`, and `plan` for a planning agent (above); `imported_from` for the episodes of an earlier policy ([evaluation.history](evaluation.history.md)).

## How it works

- The worker loads the map (one per worker, cached) and builds the agent's runner with `Agent.runner_factory` ([evaluation.agents](evaluation.agents.md)). `episodes.record_episode` ([evaluation.episodes](evaluation.episodes.md)) steps it until it is done or `time_limit_h` has passed, through the runner interface alone ([viewer.runner](../viewer/viewer.runner.md)).
- Outcome: `success` when the runner's status says the mission was accomplished, `timeout` when the time limit stopped it, otherwise the planner's own outcome (`lost`, `timeout`, `aborted`, `home`, `refused`). `k_final` is the status's `visited`, the checkpoints reached in order (the original planner's "window missed" automaton state does not count).
- Checkpoints and base for the plots come from the runner's `geometry()`.
- Errors: any exception in an episode is caught and recorded (`status: error`, outcome `error`, traceback); the run goes on.
- Each (agent, map) folder records `key.json` (`Agent.key`, provenance only) = agent spec, the policy folder's fingerprint (its source's `fingerprint`, [viewer.policies](../viewer/viewer.policies.md)), map sha256, seeds, starts, `runs` (the preset), time limit, scenario file hash, `forecast_per_seed`, package version, `ROLLOUT_VERSION` (6: the value maps; 5: the plan records; 4: the trajectories have `twa_deg`) and a hash of the engine and planner source code. Every run starts the folder afresh: the policy always sails again, a baseline's episodes come from the cache below (a crashed episode is never cached, so it is sailed again). There used to be a second reuse of whole (agent, map) folders by this key; the episode cache covers it.
- **Baseline cache** (`EpisodeCache`, `cache` = `_baselines` beside the output folder, so `data/results/eval/_baselines` is shared by all evaluations and reruns): every finished baseline episode is saved at once as `<key hash>/<start>_s<seed>.parquet` and `.json`. The key is the one above without the agent's name, the seeds, the starts and `runs`, so another config, another name or more departures sail only what is new, and an interrupted run keeps its finished baselines. If the source sets `comparisons_scenario_only` ([viewer.policies](../viewer/viewer.policies.md)) and the map has `starts`, a `controller:` baseline is keyed by its scenario (the scenario file, else the source's `scenario` of the folder) instead of the policy folder, so different policies share it.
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
