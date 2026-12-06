---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/episodes.py
---

# evaluation.episodes

Part of [evaluation](evaluation.md).

## Purpose

Owns an episode, one sailed mission: the schema of its meta row, the JSON columns of the `episodes` table, and the files (trajectory and the side files of its plan records) that are written, read and copied. Before this module the meta schema sat in the sailor, the JSON encoding in `stats` and its decoding in the report, and the baseline cache and the history import copied episodes in two ways (the cache left the side files behind).

## Public API

| Name | Meaning |
|---|---|
| `new_meta(agent, map_id, start, seed, traj)` | the meta row of an episode before it sails: who, where, the run (`start` None = `"default"`), `traj`, and the result fields at the values of an episode that never finished (`status`, `outcome`, `raw_outcome`, `lost_reason`, `k_final`, `n_checkpoints`, `hours`, `steps`, `departure`, `checkpoints`, `base`, `events`, `error`, `wall_s`). The sailor fills it ([evaluation.rollouts](evaluation.rollouts.md)) |
| `META_OPTIONAL` | keys only some episodes have: `plan` (planning agents), `pointing_deg` (episodes that sailed), `imported_from` (earlier policies, [evaluation.history](evaluation.history.md)) |
| `JSON_COLUMNS`, `encode_row(meta)`, `decode(v)` | `checkpoints`, `base`, `events`, `plan`: lists and dicts (and None) are JSON text in the `episodes` table (`encode_row`, [evaluation.stats](evaluation.stats.md)); `decode` parses one back (the report's `loads`, [evaluation.reportlib.base](evaluation.reportlib.base.md)) |
| `record_episode(runner, limit_h=None) -> Recording` | steps a `MissionRunner` ([viewer.runner](../viewer/viewer.runner.md)) to its end or `limit_h`: `trajectory` (`TRAJ_COLUMNS`, `k` = the status's `visited` at each track point, `action` = the controller's label), `meta` (outcome, raw_outcome, lost_reason, k_final, n_checkpoints, hours, steps, pointing_deg, departure, checkpoints and base from `geometry()`, the last five events) and `hours` unrounded. Outcome: `success` if the status says accomplished, `timeout` at the limit, else the runner's word |
| `TRAJ_COLUMNS` | `t_s, hours, x_km, y_km, heading_deg, speed_mps, sog_mps, cog_deg, damage, twa_deg, k, action` ([evaluation.rollouts](evaluation.rollouts.md) for what they mean) |
| `EpisodeStore(root)` | the episodes' files below `root`, each addressed by its trajectory's path `rel` below it |
| `path(rel)`, `side_file(rel, kind)`, `has(rel)` | the trajectory; the `<stem>_<kind>.parquet` beside it (`kind` in `planrecords.SIDES`, else `ValueError`); whether the trajectory exists |
| `write(rel, trajectory, records=None, hours=0)` | the trajectory and, with `PlanRecords` ([viewer.planrecords](../viewer/viewer.planrecords.md)), its side files |
| `trajectory(rel, columns=None)` | read it (polars) |
| `copy(rel, to, to_rel) -> bool` | the episode to `to_rel` of the store `to`: the side files first (one the source lacks is removed at the target), the trajectory last. False, and nothing copied, without the trajectory |

## How it works

Two stores exist. An evaluation's `rollouts/` is `EvalFolder.store` ([evaluation.folder](evaluation.folder.md)), with `rel` = `<agent>/<map>/<start>_s<seed>.parquet`. The baseline cache (`EpisodeCache`, [evaluation.rollouts](evaluation.rollouts.md)) is a store at its root, with `rel` = `<key hash>/<start>_s<seed>.parquet`. The cache's `save` and `load` and the history's import all call `copy`, so an episode moves with its side files whichever way it goes.

The meta rows are not files of the store: the evaluation keeps them per (agent, map) in `episodes.jsonl` (`EvalFolder.read_group`, `write_group`), the cache per episode in `<start>_s<seed>.json`, written after the copy so that it marks a complete episode.

## Gotchas

- `copy` writes the trajectory last: an interrupted copy leaves side files without a trajectory, which `has` reports as no episode.
- A baseline records no plans today, so its cached episodes have no side files; the cache keeps them once one does.

## Tests

`test_recorder_sails_any_runner_without_a_map` (a scripted runner, no map); `test_episode_store_round_trip_through_the_cache_and_the_history` (`tests/test_evaluation.py`): written, saved to the cache and loaded under another name, copied over an episode with a stale side file, and the JSON columns encoded and decoded. See [testing](../reference/testing.md).

## Related

[evaluation.folder](evaluation.folder.md) · [evaluation.rollouts](evaluation.rollouts.md) · [evaluation.history](evaluation.history.md) · [viewer.planrecords](../viewer/viewer.planrecords.md)
