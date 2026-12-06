---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/config.py
---

# evaluation.config

Part of [evaluation](evaluation.md).

## Purpose

The evaluation config: a YAML file validated with pydantic v2, so a mistake stops the run before anything sails, with the field path of every problem. The file says what the agents are evaluated on (maps, seeds, starts, metrics, report), never who sails: that comes from the `eval-policy` flags ([evaluation.agents](evaluation.agents.md)). The main file is `data/scenarios/eval_maps.yaml`: the 8 test maps (every departure, the telling case first), the 4 benchmarks and three real storms (four departures each, the telling case first): Hurricane Melissa, and the Imelda swell storm and the January 2025 Gulf Stream gale off Florida (`florida_imelda`, `florida_jan_gale`, built by `scripts/build_florida_storms.sh`), seeds 0..9. How many of those runs sail is the `--preset` flag, not the file. Stage 1 of the evaluation lives here too: each map file is checked against its sha256 (`MapSpec.path`).

## Public API

| Name | Meaning |
|---|---|
| `EvalConfig.load(path) -> EvalConfig` | read and validate a config file; `ConfigError` lists each problem as `maps.0.sha256: ...` |
| `EvalConfig.parse(data, where)` | the same from a dict (also how `config.resolved.yaml` is read back) |
| `EvalConfig.with_preset(preset)` | each map's `runs` from `PRESETS` = `{dev: 1, full: 10, all: None}` (`--preset`); `ConfigError` for an unknown preset or a map with fewer seeds than runs |
| `EvalConfig.select_maps(ids)` | only these maps (`--maps`); unknown ids raise `ConfigError` |
| `EvalConfig.map_files(log=print) -> {id: Path}` | every map checked (`MapSpec.path`); recorded by `EvalFolder.save_maps` ([evaluation.folder](evaluation.folder.md)) |
| `EvalConfig.map(map_id) -> MapSpec` | one map; `ConfigError` if there is none |
| `EvalConfig.config_hash()`, `dump()` | sha256 of the canonical JSON; the config as plain data |
| `MapSpec.path() -> Path` | the map file (absolute), checked against `sha256`; `MapError` if it is missing or differs |
| `MapSpec.episodes() -> [(start, seed)]` | the runs sailed on the map: with `runs` = n, run i departs at start i mod (number of starts) with the i-th seed, so `dev` sails the first start with the first seed and `full` cycles the starts with a new seed each run; with `runs` None every start with every seed |
| `ConfigError`, `MapError` | a bad config file or flag; a missing or changed map file |

```yaml
maps:
  - id: synthetic_season            # letters, digits, _ . -
    description: "..."              # optional: what the map tests (shown in the report)
    source: data/maps/synthetic_season.nc   # the map file
    sha256: 2a9d2d2b...             # 64 hex characters (utils.maps.sha256_file)
    time_limit_h: 240               # optional: stop a mission after this many hours (outcome timeout)
    seeds: "0..2"                   # inclusive range, or a list [0, 1, 2]
    starts: ["2025-10-01T00:00"]    # optional: departures (UTC); default the policy's own
    scenario: data/scenarios/rh_synthetic.json   # optional: scenario JSON for this map
forecast_per_seed: true             # optional, see below
metrics: [success_rate, loss_rate, time_to_goal, path_length, checkpoint_hits, final_damage, mean_sog, nogo_time]
report:
  title: "..."
  author: "..."
  worst_k: 5                        # worst policy episodes in the failure section
  worst_by: checkpoint_hits         # the metric that ranks them
```

## How it works

Every model forbids unknown keys, so a typo, or an agent key such as `baselines:`, is an error. Checks: unique map ids, sha256 format, seeds non-empty, distinct and ≥ 0, starts parse as ISO times (normalised to minutes), the scenario file exists, every metric name is in the registry ([evaluation.metrics](evaluation.metrics.md)).

**`forecast_per_seed`** (top level, default false): every seed also draws its own synthetic forecast errors (forecast seed = episode seed, `RunOptions.forecast_seed`). Without it, a map whose weather is deterministic and where nothing breaks gives the same track for every seed. Meant for development runs such as the `eval-maps` config.

## Gotchas

- Relative paths are relative to the working directory (the repo root), like the other commands, not to the config file. `config.resolved.yaml` stores them absolute, so the report can read it from `report/`.
- A checksum mismatch is a required-stage failure (exit 1), not a skipped map: results from a different map would be silently wrong. A rebuilt map changes the hash, so update the config (`eval-maps` rewrites its own).
- `starts` must lie in the map's time range and, for `sailor-rhplan` policies, on the replanning lattice of the cached models, or the models are built during the run ([rhplan.base.runner › Gotchas](../rhplan/rhplan.base.runner.md#gotchas)).

## Tests

`test_config_loads_and_expands_seed_ranges`, `test_config_errors_name_the_field`, `test_missing_config_and_unknown_map_filter`, `test_saved_config_reads_back_from_any_folder`, `test_presets_choose_the_runs`, `test_map_checksum`, `test_required_failures_exit_non_zero`.

## Related

[evaluation.agents](evaluation.agents.md) · [evaluation.cli](evaluation.cli.md) · [evaluation.rollouts](evaluation.rollouts.md)
