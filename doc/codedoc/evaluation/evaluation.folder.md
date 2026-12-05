---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/folder.py
---

# evaluation.folder

Part of [evaluation](evaluation.md).

## Purpose

The output folder of one evaluation. Every stage reads and writes through `EvalFolder`, so the layout lives in one place: the maps stage ([evaluation.config](evaluation.config.md)), the agents ([evaluation.agents](evaluation.agents.md)), the rollouts ([evaluation.rollouts](evaluation.rollouts.md)), the statistics ([evaluation.stats](evaluation.stats.md)), the report ([evaluation.report](evaluation.report.md), [evaluation.reportlib](evaluation.reportlib.md)) and the viewer runs ([evaluation.watch](evaluation.watch.md)).

## Public API

`EvalFolder(root)`, a frozen dataclass.

| Member | Meaning |
|---|---|
| `config_file`, `agents_file`, `run_file`, `maps_file`, `rollouts`, `report_dir`, `watch_file` | `config.resolved.yaml`, `agents.json`, `run.json`, `maps/resolved.json`, `rollouts/`, `report/`, `watch.sh` |
| `group(agent, map_id)` | `rollouts/<agent>/<map>/`: one agent's episodes on one map |
| `scenario_path(agent, map_id)`, `table_path(name)` | `scenarios/<agent>__<map>.json`; `metrics/<name>.parquet` |
| `episode_id(start, seed)` (static) | `<start>_s<seed>`, `default` for the policy's own departure |
| `trajectory_rel(agent, map_id, start, seed)`, `states_file(rel)` | a trajectory's path below `rollouts/` (as the meta rows store it); the planned-states file beside it |
| `is_eval()`, `config()`, `save_config(cfg)` | whether the folder holds an evaluation; its resolved `EvalConfig` (`ValueError` if it is none); saved with absolute map and scenario paths, so it reads back from any working directory (Quarto renders from `report/`) |
| `agents()`, `save_agents(agents)` | who sails, `agents.json` (`FileNotFoundError` before the first run) |
| `run_info()`, `save_run_info(info)` | `run.json` ({} before the first run) |
| `maps()`, `save_maps(cfg, paths)` | map id → verified local file; `MapError` if the maps stage never ran (`--skip-run` too early) |
| `episodes(cfg)` | every meta row of the agents on the config's maps, in a fixed order; `FileNotFoundError` if a group was never sailed |
| `trajectory(rel, columns=None)`, `table(name)`, `save_table(name, df)` | read a trajectory; read and write `metrics/*.parquet` |

## How it works

Paths are derived from `root` only; nothing is cached. The readers return what the stages wrote earlier, so a stage can run on its own on an existing folder (`eval-policy --skip-run`, `Report(out)`, `sailor-sim view --eval out`).

## Gotchas

- `root` is kept as given (relative or absolute). The worker processes of the rollouts get a resolved copy, because they may not share the working directory.

## Tests

Through `tests/test_evaluation.py` (every stage uses it).

## Related

[evaluation](evaluation.md) · [evaluation.cli](evaluation.cli.md)
