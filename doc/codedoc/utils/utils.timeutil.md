---
tags: [codedoc, utils]
source: src/simulator/utils/timeutil.py
---

# utils.timeutil

Part of [utils](utils.md).

## Purpose

Select hours on a map's time axis by date range: the train and test periods of a scenario.

## Public API

| Function | Returns |
|---|---|
| `period_mask(times, (start, end))` | bool per hour: `start` 00:00 to the end of `end` (inclusive dates); `""` leaves that end open |

## How it works

Was `planner.weather.period_mask(env, ...)`. It now takes the time array (`env.times`) so it needs no `Environment`. Times are UTC ([conventions › Time](../reference/conventions.md#time)).

## Tests

`tests/test_layout.py::test_wilson_and_period_mask`, `tests/test_planner.py` (train/test split).

## Related

[planner.pipeline](../planner/planner.pipeline.md), [rhplan.pipeline](../rhplan/rhplan.pipeline.md).
