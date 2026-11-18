---
tags: [codedoc, utils]
source: src/simulator/utils/stats.py
---

# utils.stats

Part of [utils](utils.md).

## Purpose

The confidence intervals both planners report for their success and loss rates, and the grouping of mission rows that both evaluations' `summarise` share ([planner.evaluate](../planner/planner.evaluate.md), [rhplan.pipeline](../rhplan/rhplan.pipeline.md)). The metrics themselves differ (return probability vs loss bound) and stay in each `summarise`.

## Public API

| Function | Returns |
|---|---|
| `wilson(k, n, z=1.96)` | Wilson score interval for k successes in n independent trials; `(nan, nan)` for n = 0 |
| `week_bootstrap(values, weeks, n_boot=2000, seed=0)` | 95 % interval of the mean, resampling whole start weeks |
| `by_level_and_controller(rows)` | yields `(level, controller, rows)`: levels sorted, controllers in order of first appearance |
| `start_weeks(rows)` | ISO week of each row's `start`, the resampling unit of `week_bootstrap` |
| `lost_reasons(rows)` | `{lost_reason: count}` over the lost missions |

A mission row is a dict with at least `level`, `controller`, `start` (ISO time), `outcome` and `lost_reason`.

## How it works

Missions that start in the same week sail through the same weather (the same storm), so they are not independent. Where they share weather (levels b and c of the receding-horizon planner, level c of the original one), the interval resamples whole weeks. Where they are independent draws (level a, the original planner's level b), it uses Wilson.

Moved from [planner.evaluate](../planner/planner.evaluate.md), which re-exports `wilson` and `week_bootstrap`; [rhplan.pipeline](../rhplan/rhplan.pipeline.md) imports them from here.

## Tests

`tests/test_layout.py::test_wilson_and_period_mask`; `tests/test_utils.py::test_stats_helpers`; the pipelines' summaries in `tests/test_planner.py` and `tests/test_rhplan.py`. See [testing](../reference/testing.md).

## Related

[planner.evaluate](../planner/planner.evaluate.md), [rhplan.pipeline](../rhplan/rhplan.pipeline.md).
