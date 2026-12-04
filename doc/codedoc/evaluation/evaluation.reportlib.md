---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib.py
---

# evaluation.reportlib

Part of [evaluation](evaluation.md).

## Purpose

The tables and figures of the report, for the cells of `report.qmd`. Reads only the output folder.

## Public API

`Report(out)`: loads `run.json`, `config.resolved.yaml`, `maps/resolved.json` and `metrics/*.parquet`.

| Method | Returns |
|---|---|
| `run_table()`, `details_table()`, `maps_table()` | the run facts at the start; the details and maps of the appendix |
| `metric_table(map_id=None)` | policies × metrics (None = all maps): means, best bold, second best underlined, judged by the values as shown |
| `interval_table(map_id=None)` | the 0.95 intervals behind it |
| `outcomes_table()`, `episodes_table()`, `worst_table(k, by)` | outcome counts; every episode; the worst policy episodes |
| `worst(k, by)`, `crashes()` | the worst policy episodes; the crashed ones |
| `best(map_id, agents)`, `route_agents(map_id)` | best of some agents on a map (most successes, then fewest losses, then shortest mean time); the best own policy and the best baseline |
| `route_plot(map_id)` | four views over the land mask ([utils.plotting](../utils/utils.plotting.md)): (a) every agent once, on the `reference_mission`; (b) the `top_episodes` of the evaluated policy; (c) all its episodes; (d) the `hazard` at the `worst_hour` with its 10 most `exposure`d track points. One legend and the map credit below |
| `reference_mission(map_id)` | (start, seed) of view (a): the config's first departure and first seed |
| `top_episodes(map_id, k=5)` | the policy's best episodes: successes, then most checkpoints, then shortest time |
| `hazard(map_id)`, `worst_hour(map_id)`, `exposure(map_id, k=10)` | Saildrone damage events per hour `[t, y, x]` from gusts and waves (beam term left out); the time index where the sea is most hazardous while episodes were out; the policy's `k` most exposed track points, one per episode and cell |
| `distribution_plots()` | per metric: box plot with points, or rate with its Wilson interval |

`own` = the evaluated policy and the baselines given as `policy:` folders; `baselines` = the `controller:` baselines. Own policies come first in every table.

Helpers: `tabular` (booktabs table), `raw_latex`, `tex` (escape), `rank_marks` (which values are best and second; with only two different values the worse one is not marked), `HEADS` (short column heads of the built-in metrics), `PALETTE` (Okabe–Ito, policy first). `decimals` fixes the decimals per metric for the whole report: 2 for rates and values up to 1, else 1.

## Gotchas

- Every route figure carries the map's attribution, wrapped below the legend, as the data licences require.
- Time to goal averages the successes only, so agents with different successes are not compared on the same missions.

## Tests

`test_table_marks_best_and_second`; the rest through `test_report_renders_to_pdf`.

## Related

[evaluation.report](evaluation.report.md) · [evaluation.stats](evaluation.stats.md)
