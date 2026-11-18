---
tags: [codedoc, planner]
source: src/planners/planner/pipeline.py
---

# planner.pipeline

Part of [planner](planner.md).

## Purpose

The proposal in one call: weather chain, MDP estimation, synthesis, regions, evaluation, figures and a written report.

## Public API

`run_pipeline(ds, scenario, out_dir, samples=100, as_samples=None, seed=0, missions_b=60, every_h=24, workers=1, reuse=True, skip_eval=False, log=print) -> dict`

Writes into `out_dir`:

| File | Content |
|---|---|
| `model.npz`, `model_as.npz` | the main model and the λ0 = 0 model with supports ([planner.estimate](planner.estimate.md)); reused when samples, seed, cells, λ0, weather states, headings and step length match |
| `plan.npz` | V_ret*, π_ret, R_p, almost-sure region, weather states per hour, the policy per departure state |
| `summary.json` | every number of the report |
| `missions.csv` | one row per mission and controller |
| `value_maps.png`, `regions.png`, `tradeoff.png`, `policy.png`, `tracks.png` | [planner.figures](planner.figures.md) |
| `report.md` | results in tables and prose |

`P_GRID` holds the thresholds of the trade-off curve (0.8 … 0.99).

## How it works

1. Resolve the scenario, label the weather, fit P_W on the training period.
2. Estimate P_CD (or reuse it).
3. `solve_return`, then `synthesize_all` at `synth_p` (or p), the trade-off curve, and the regions: R_p of the main model, and the almost-sure region and R_p of a λ0 = 0 model.
4. Level (a): `simulate_mdp` (5000 runs) and `forward_eval` per departure state.
5. Levels (b) and (c) for the policy and both baselines, example tracks of one test mission.
6. Figures, `summary.json`, `report.md`.

With wind sectors, maps and the trade-off curve are averaged over the sectors of each level, weighted by how often they occur; the policy and region figures show the most frequent sector.

## Tests

The steps are tested individually in `tests/test_planner.py`; `scripts/run_demo.sh` runs the whole pipeline. See [testing](../reference/testing.md).

## Related

[planner.cli](planner.cli.md) · [planner.figures](planner.figures.md)
