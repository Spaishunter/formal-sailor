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
| `run_rollouts(cfg, policy, maps, out, workers=1, log=print, registered=None) -> {ran, reused, errors}` | the stage; `registered` replaces the installed policy sources (tests) |
| `run_episode((agent, map, start, seed)) -> dict` | one episode in a worker; never raises |
| `load_episodes(out, cfg)` | every meta row of the config's agents and maps; `FileNotFoundError` if a group was never sailed |
| `agents(cfg, policy)`, `Agent(name, folder, controller, cached_results)` | the agents |
| `rollout_key(...)`, `code_hash(dirs)`, `scenario_file(...)`, `episode_id(start, seed)` | cache key, scenario override |
| `TRAJ_COLUMNS` | `t_s, hours, x_km, y_km, heading_deg, speed_mps, sog_mps, cog_deg, damage, k, action` |

Trajectory (`<start>_s<seed>.parquet`): one row per engine step from the simulator's `track` ([engine.simulation](../engine/engine.simulation.md)), with `hours` since departure, `k` the runner's checkpoint progress and `action` the controller's `action` label (if it has one).

Episode meta (`episodes.jsonl`): `agent, map, start, seed, status (ok/error), outcome, raw_outcome, lost_reason, k_final, n_checkpoints, hours, steps, departure, checkpoints, base, events (last 5), error (traceback), traj, wall_s`.

## How it works

- The worker loads the map (one per worker, cached), finds the policy source of the agent's folder, and builds a runner with `runner_factory(folder, env, RunOptions(scenario, start, seed), controller)` ([viewer.policies](../viewer/viewer.policies.md)). It steps the runner until it is done or `time_limit_h` has passed.
- Outcome: `success` when the runner's result says the mission was accomplished (`result.mission`), `timeout` when the time limit stopped it, otherwise the planner's own outcome (`lost`, `timeout`, `aborted`, `home`, `refused`). `k_final` is the highest checkpoint count reached (the original planner's "window missed" automaton state does not count).
- Checkpoints and base for the plots come from `runner.rs.scenario`.
- Errors: any exception in an episode is caught and recorded (`status: error`, outcome `error`, traceback); the run goes on.
- Cache: each (agent, map) folder has `key.json` = agent spec, hash of the policy's `summary.json`, map sha256, seeds, starts, time limit, scenario file hash, package version and a hash of the engine and planner source code. The policy always sails again; a baseline is reused when its key matches, from this output folder or from its `cached_results` (copied in).
- Tasks run map by map, in a fixed order; with `workers > 1` in a spawned pool ([utils.parallel](../utils/utils.parallel.md)). One log line per episode: agent, map, start, seed, outcome, hours, wall time.

## Gotchas

- Spawn, not fork: polars in the parent deadlocks forked workers. Each spawned worker imports the planner and loads the map once.
- The checkpoints override writes a scenario JSON with the new checkpoints into `out/scenarios/` (from the map's `scenario` or the policy's `summary.json`). Planners whose policy is fixed to its checkpoints (`sailor-plan`) are not re-synthesised.
- `cached_results` points at `rollouts/<name>` of an earlier evaluation.

## Tests

`test_pipeline_end_to_end` (1 and 2 workers): a test policy source on a tiny synthetic map, an injected crash, the time limit, the baseline reused on the second run.

## Related

[evaluation.stats](evaluation.stats.md) · [rhplan.view](../rhplan/rhplan.view.md) · [planner.view](../planner/planner.view.md)
