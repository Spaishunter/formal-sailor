---
tags: [codedoc, planner]
source: src/planners/planner/evaluate.py
---

# planner.evaluate

Part of [planner](planner.md).

## Purpose

Evaluation levels (b) and (c) of the proposal for every controller on the same weather and seed, and the summary metrics with 95% intervals. Level (a) is [planner.solve › Checks and the almost-sure region](planner.solve.md#checks-and-the-almost-sure-region).

## Public API

| Name | Meaning |
|---|---|
| `EvalSetup(ds, env, rs, mission, levels, train, chain, controllers, decision_s=600)` | everything a mission needs |
| `evaluate_b(setup, n, workers=1)` | n missions; each draws w0 from the training occupancy and a map from [planner.weather](planner.weather.md) `chain_weather` |
| `evaluate_c(setup, test, every_h, workers=1)` | missions starting every `every_h` hours in the test period, with the whole horizon inside it |
| `test_starts(env, test, horizon_h, every_h)` | those start hours |
| `summarise(rows)` | per level and controller: n, mission, returned (refused counts as returned), lost, timeout, refused, intervals, MDP prediction, loss reasons |
| `wilson(k, n)`, `week_bootstrap(values, weeks)` | imported from [utils.stats](../utils/utils.stats.md): Wilson interval for level b, start-week bootstrap for level c |

## Gotchas

- `workers > 1` uses fork; the setup is shared through a module global.

## Tests

Covered through [planner.pipeline](planner.pipeline.md) runs; `test_controllers_run_missions`. See [testing](../reference/testing.md).

## Related

[planner.execute](planner.execute.md) · [planner.pipeline](planner.pipeline.md)
