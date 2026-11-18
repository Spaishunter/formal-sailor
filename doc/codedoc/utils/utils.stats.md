---
tags: [codedoc, utils]
source: src/simulator/utils/stats.py
---

# utils.stats

Part of [utils](utils.md).

## Purpose

The confidence intervals both planners report for their success and loss rates.

## Public API

| Function | Returns |
|---|---|
| `wilson(k, n, z=1.96)` | Wilson score interval for k successes in n trials; `(nan, nan)` for n = 0. Used for level b (independent missions) |
| `week_bootstrap(values, weeks, n_boot=2000, seed=0)` | 95 % interval of the mean resampling whole start weeks. Used for level c, where missions in the same week sail through the same storms and are not independent |

## How it works

Moved from [planner.evaluate](../planner/planner.evaluate.md), which still imports them for `summarise`; [rhplan.pipeline](../rhplan/rhplan.pipeline.md) imports them from here.

## Tests

`tests/test_layout.py::test_wilson_and_period_mask`; the pipelines' summaries in `tests/test_planner.py` and `tests/test_rhplan.py`.

## Related

[planner.evaluate](../planner/planner.evaluate.md), [rhplan.pipeline](../rhplan/rhplan.pipeline.md).
