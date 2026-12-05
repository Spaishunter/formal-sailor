---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib.py
---

# evaluation.reportlib

Part of [evaluation](evaluation.md).

## Purpose

The tables and figures of the report, for the cells of `report.qmd`. Reads only the output folder.

## Public API

`Report(out)`: reads the output folder through an [EvalFolder](evaluation.folder.md) (`folder`): `run.json`, the resolved config as an `EvalConfig` (`cfg`), the agents (`by_name`), the map paths and `metrics/*.parquet`.

| Method | Returns |
|---|---|
| `run_table()`, `details_table()`, `maps_table()` | the run facts at the start; the details and maps of the appendix |
| `metric_table(map_id=None)` | policies × metrics (None = all maps): means, best bold, second best underlined, judged by the values as shown |
| `interval_table(map_id=None)` | the 0.95 intervals behind it |
| `outcomes_table()`, `episodes_table()`, `worst_table(k, by)` | outcome counts; every episode; the worst policy episodes |
| `worst(k, by)`, `crashes()` | the worst policy episodes; the crashed ones |
| `route_plot(map_id)` | five views over the land mask ([utils.plotting](../utils/utils.plotting.md)), three rows: (a) every agent once, on the `reference_mission`; (b) the `top_episodes` of the evaluated policy; (c) all its episodes; (d) the `hazard` at the `worst_hour` with its 10 most `exposure`d track points; (e) the `planned_states` of the reference mission with its track. The legend fills the sixth panel; the map credit below |
| `planned_states(map_id)` | `([y, x], episode)`: per cell the highest probability, over every replan and window step, that the evaluated policy's plans put the drone there on the reference mission (NaN where none did); None if it recorded no plans (a planner without window plans, or rollouts from before this view) |
| `reference_mission(map_id)` | (start, seed) of view (a): the map's first run (`MapSpec.episodes()[0]`, the run `--preset dev` sails) |
| `top_episodes(map_id, k=5)` | the policy's best episodes: successes, then most checkpoints, then shortest time |
| `hazard(map_id)`, `worst_hour(map_id)`, `exposure(map_id, k=10)` | Saildrone damage events per hour `[t, y, x]` from gusts and waves (`SaildroneHull.hazard_grid`, [engine.vessel](../engine/engine.vessel.md), beam term left out); the time index where the sea is most hazardous while episodes were out; the policy's `k` most exposed track points, one per episode and cell |
| `distribution_plots()` | per metric: box plot with points, or rate with its Wilson interval |

`own` = the policy folders of `agents.json` (the evaluated policy and the `--compare` configurations, `Agent.is_own`); `baselines` = the comparison controllers. Own policies come first in every table; `label(agent)` is `Agent.label` ([evaluation.agents](evaluation.agents.md)).

Helpers: `tabular` (booktabs table), `raw_latex`, `tex` (escape), `rank_marks` (which values are best and second; with only two different values the worse one is not marked), `HEADS` (short column heads of the built-in metrics), `PALETTE` (Okabe–Ito, policy first). `decimals` fixes the decimals per metric for the whole report: 2 for rates and values up to 1, else 1.

## Gotchas

- Every route figure carries the map's attribution, wrapped below the legend, as the data licences require.
- Time to goal averages the successes only, so agents with different successes are not compared on the same missions.

## Tests

`test_table_marks_best_and_second`, `test_route_plot_has_the_five_views`; the rest through `test_report_renders_to_pdf`.

## Related

[evaluation.report](evaluation.report.md) · [evaluation.stats](evaluation.stats.md)
