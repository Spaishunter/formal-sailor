---
tags: [codedoc, planner]
source: src/simulator/planner/cli.py
---

# planner.cli

Part of [[planner]].

## Purpose

The `sailor-plan` command.

## Public API

| Subcommand | Does |
|---|---|
| `synth-season OUT [--size 20 --cell-km 5 --days 183 --seed 3 --start 2025-06-01]` | writes a synthetic multi-month map ([[engine.environment#synthetic_season]]); no network |
| `concat OUT MAP...` | joins maps of the same grid along time (monthly builds); rejects different grids or gaps, takes overlapping hours once |
| `run MAP --scenario S.json --out DIR [--samples 100 --as-samples N --seed 0 --missions-b 60 --every-h 24 --workers 1 --no-reuse --skip-eval]` | [[planner.pipeline]] |

`concat_maps(maps)` is the Python function behind `concat`.

```bash
sailor-plan synth-season data/maps/synthetic_season.nc
sailor-plan run data/maps/synthetic_season.nc --scenario scenarios/synthetic.json --out results/synthetic --workers 6
scripts/build_florida_2025.sh          # monthly real builds + concat, resumable, one month per day of quota
```

## Tests

`test_cli_synth_season`, `test_concat_rejoins_split_maps`. See [[testing]].

## Related

[[planner.pipeline]] · [[mapbuilder.cli]]
