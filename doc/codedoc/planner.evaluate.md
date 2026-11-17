---
tags: [codedoc, planner]
source: src/simulator/planner/evaluate.py
---

# planner.evaluate

Part of [[planner]].

## Purpose

Evaluation levels (b) and (c) of the proposal for every controller on the same weather and seed, and the summary metrics with 95% intervals. Level (a) is [[planner.solve#Checks and the almost-sure region]].

## Public API

| Name | Meaning |
|---|---|
| `EvalSetup(ds, env, rs, mission, levels, train, chain, controllers, decision_s=600)` | everything a mission needs |
| `evaluate_b(setup, n, workers=1)` | n missions; each draws w0 from the training occupancy and a map from [[planner.weather]] `chain_weather` |
| `evaluate_c(setup, test, every_h, workers=1)` | missions starting every `every_h` hours in the test period, with the whole horizon inside it |
| `test_starts(env, test, horizon_h, every_h)` | those start hours |
| `summarise(rows)` | per level and controller: n, mission, returned (refused counts as returned), lost, timeout, refused, intervals, MDP prediction, loss reasons |
| `wilson(k, n)` | Wilson interval (level b, independent missions) |
| `week_bootstrap(values, weeks)` | interval resampling whole start weeks (level c: runs through the same storm are not independent) |

## Gotchas

- `workers > 1` uses fork; the setup is shared through a module global.

## Tests

Covered through [[planner.pipeline]] runs; `test_controllers_run_missions`. See [[testing]].

## Related

[[planner.execute]] · [[planner.pipeline]]
