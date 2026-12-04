---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/rollouts.py
---

# evaluation.rollouts

Part of [evaluation](evaluation.md).

## Purpose

Stage 2: sail every agent (the policy and each baseline) on every (map, start, seed) and save the raw trajectories. Nothing is measured here.

## Public API

| Name | Meaning |
|---|---|
| `run_rollouts(cfg, policy, maps, out, workers=1, log=print, registered=None, cache=None) -> {ran, reused, cached, errors}` | the stage; `registered` replaces the installed policy sources (tests) |
| `run_episode((agent, map, start, seed)) -> dict` | one episode in a worker; never raises |
| `load_episodes(out, cfg)` | every meta row of the config's agents and maps; `FileNotFoundError` if a group was never sailed |
| `agents(cfg, policy)`, `Agent(name, folder, controller, cached_results, settings)` | the agents |
| `rollout_key(...)`, `code_hash(dirs)`, `scenario_file(...)`, `episode_id(start, seed)` | cache key, scenario override |
| `TRAJ_COLUMNS` | `t_s, hours, x_km, y_km, heading_deg, speed_mps, sog_mps, cog_deg, damage, k, action` |

Trajectory (`<start>_s<seed>.parquet`): one row per engine step from the simulator's `track` ([engine.simulation](../engine/engine.simulation.md)), with `hours` since departure, `k` the runner's checkpoint progress and `action` the controller's `action` label (if it has one).

Episode meta (`episodes.jsonl`): `agent, map, start, seed, status (ok/error), outcome, raw_outcome, lost_reason, k_final, n_checkpoints, hours, steps, departure, checkpoints, base, events (last 5), error (traceback), traj, wall_s`.

## How it works

- The worker loads the map (one per worker, cached), finds the policy source of the agent's folder, and builds a runner with `runner_factory(folder, env, RunOptions(scenario, start, seed), controller)` ([viewer.policies](../viewer/viewer.policies.md)). It steps the runner until it is done or `time_limit_h` has passed.
- Outcome: `success` when the runner's result says the mission was accomplished (`result.mission`), `timeout` when the time limit stopped it, otherwise the planner's own outcome (`lost`, `timeout`, `aborted`, `home`, `refused`). `k_final` is the highest checkpoint count reached (the original planner's "window missed" automaton state does not count).
- Checkpoints and base for the plots come from `runner.rs.scenario`.
- Errors: any exception in an episode is caught and recorded (`status: error`, outcome `error`, traceback); the run goes on.
- Reuse inside one evaluation: each (agent, map) folder has `key.json` = agent spec, hash of the policy's `summary.json`, map sha256, seeds, starts, time limit, scenario file hash, `forecast_per_seed`, package version, `ROLLOUT_VERSION` (3) and a hash of the engine and planner source code. The policy always sails again; a baseline is reused when its key matches, from this output folder or from its `cached_results` (copied in).
- **Baseline cache** (`EpisodeCache`, `cache` = `_baselines` beside the output folder, so `data/results/eval/_baselines` is shared by all evaluations): every finished baseline episode is saved at once as `<key hash>/<start>_s<seed>.parquet` and `.json`. The key is the one above without the agent's name, the seeds and the starts, so another config, another name or more departures sail only what is new, and an interrupted run keeps its finished baselines. If the source sets `comparisons_scenario_only` ([viewer.policies](../viewer/viewer.policies.md)) and the map has `starts`, a `controller:` baseline is keyed by its scenario instead of the policy folder, so different policies share it.
- Tasks run map by map, in a fixed order; with `workers > 1` in a spawned pool ([utils.parallel](../utils/utils.parallel.md)). One log line per episode: agent, map, start, seed, outcome, hours, wall time.

## Gotchas

- The baseline cache does not notice a changed forecast archive with the same path, or changes in `rollouts.py` itself: raise `ROLLOUT_VERSION`, or delete `_baselines` (it is only a cache).
- `k_final` includes the checkpoint that ends the mission: the runner counts it after the last track point.
- Spawn, not fork: polars in the parent deadlocks forked workers. Each spawned worker imports the planner and loads the map once.
- The checkpoints override and a baseline's `settings` write a scenario JSON into `out/scenarios/<agent>__<map>.json`: the map's `scenario` (else the policy's `summary.json`), with the settings laid over it and the new checkpoints. Its hash is part of the key, so each configuration has its own cache entries. Planners whose policy is fixed to its checkpoints (`sailor-plan`) are not re-synthesised.
- `cached_results` points at `rollouts/<name>` of an earlier evaluation.

## Tests

`test_pipeline_end_to_end` (1 and 2 workers): a test policy source on a tiny synthetic map, an injected crash, the time limit, the baseline reused on the second run. `test_baselines_are_cached_across_evaluations`, `test_settings_configure_a_policy_baseline_on_the_map_scenario`, `test_success_counts_the_last_checkpoint`.

## Related

[evaluation.stats](evaluation.stats.md) · [rhplan.view](../rhplan/rhplan.view.md) · [planner.view](../planner/planner.view.md)
