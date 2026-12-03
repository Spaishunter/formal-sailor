---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/config.py
---

# evaluation.config

Part of [evaluation](evaluation.md).

## Purpose

The evaluation config: a YAML file validated with pydantic v2, so a mistake stops the run before anything sails, with the field path of every problem.

## Public API

| Name | Meaning |
|---|---|
| `load_config(path) -> EvalConfig` | read and validate; `ConfigError` lists each problem as `maps.0.sha256: ...` |
| `parse_config(data, where)` | the same from a dict |
| `EvalConfig.select_maps(ids)` | only these maps (`--maps`); unknown ids raise `ConfigError` |
| `EvalConfig.config_hash()` | sha256 of the canonical JSON of the validated config |
| `EvalConfig.dump()` | the validated config as plain data |
| `POLICY = "policy"` | the agent name of the evaluated policy (reserved) |

```yaml
maps:
  - id: synthetic_season            # letters, digits, _ . -
    description: "..."              # optional: what the map tests (shown in the report)
    source: data/maps/synthetic_season.nc   # path, file:// or http(s):// URL
    sha256: 2a9d2d2b...             # 64 hex characters
    time_limit_h: 240               # optional: stop a mission after this many hours (outcome timeout)
    seeds: "0..2"                   # inclusive range, or a list [0, 1, 2]
    starts: ["2025-10-01T00:00"]    # optional: departures (UTC); default the policy's own
    checkpoints:                    # optional: override the scenario's checkpoints (x_km, y_km)
      - {x_km: -10, y_km: 30}
    scenario: data/scenarios/rh_synthetic.json   # optional: scenario JSON for this map
baselines:
  - {name: waypoint, controller: waypoint}       # a comparison controller of the policy's planner
  - {name: other, policy: data/results/rh_other, cached_results: data/results/eval/old/rollouts/other}
metrics: [success_rate, loss_rate, time_to_goal, path_length, checkpoint_hits, final_damage, mean_sog]
report:
  title: "..."
  author: "..."
  output: pdf
  notes_space: after_section        # or margin
  worst_k: 5                        # worst policy episodes in the failure section
  worst_by: checkpoint_hits         # the metric that ranks them
```

## How it works

Every model forbids unknown keys (a typo is an error). Checks: unique map ids and baseline names, sha256 format, seeds non-empty, distinct and ≥ 0, starts parse as ISO times (normalised to minutes), the scenario file and baseline policy folders exist, exactly one of `policy` and `controller` per baseline, the name `policy` is reserved, every metric name is in the registry ([evaluation.metrics](evaluation.metrics.md)).

## Gotchas

- Relative paths are relative to the working directory (the repo root), like the other commands, not to the config file.
- `starts` must lie in the map's time range and, for `sailor-rhplan` policies, on the replanning lattice of the cached models, or the models are built during the run ([rhplan.runner › Gotchas](../rhplan/rhplan.runner.md#gotchas)).

## Tests

`test_config_loads_and_expands_seed_ranges`, `test_config_errors_name_the_field`, `test_missing_config_and_unknown_map_filter`.

## Related

[evaluation.cli](evaluation.cli.md) · [evaluation.rollouts](evaluation.rollouts.md)
