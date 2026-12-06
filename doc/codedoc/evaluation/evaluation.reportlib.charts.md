---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib/charts.py
---

# evaluation.reportlib.charts

Part of [evaluation.reportlib](evaluation.reportlib.md).

## Purpose

The review's figures that are not maps.

## Public API

| Method | Returns |
|---|---|
| `outcome_bars(k=5)` | outcome shares of the policy and the `best_others`, with each one's number of episodes (`OUTCOME_COLORS`) |
| `calibration_plot()` | observed against predicted loss per policy of ours and map, with the diagonal and the bound δ |
| `heatmap(metric="success_rate")` | agents × maps of a metric with the number of episodes |
| `plan_timelines()` | per map, on its first run: Pr(mission), plan value and Pr(lost, log) per replan against the hours since departure; aborts and the mission's end marked |
| `distribution_plots()` | per metric: box plot with the episodes as points, or the rate as a bar |

## How it works

Each method returns a matplotlib figure through `_bold` ([evaluation.reportlib.base](evaluation.reportlib.base.md)); the report's cells show it.

## Gotchas

- `plan_timelines` and `calibration_plot` need the plan records (the runner's `plan_records()`); without them they say so in the panel.

## Tests

`test_review_tables_and_figures` (`tests/test_evaluation.py`).

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [evaluation.metrics](evaluation.metrics.md)
