---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib/tables.py
---

# evaluation.reportlib.tables

Part of [evaluation.reportlib](evaluation.reportlib.md).

## Purpose

The LaTeX tables of the report, for `output: asis` cells: the run facts, the metric tables and the review's tables.

## Public API

| Method | Returns |
|---|---|
| `run_table()`, `details_table()`, `maps_table()` | the run facts at the start; the details and maps of the appendix |
| `metric_table(map_id=None)` | policies × metrics (None = all maps): means, best bold, second best underlined, judged by the values as shown (`rank_marks`) |
| `outcomes_table()`, `episodes_table()`, `worst_table(k, by)` | outcome counts; every episode; the worst policy episodes |
| `headline_table()` | this policy, the best earlier policy, the best other policy sailed now and the best baseline (`result_key`) over all maps: success, loss, predicted loss, time, paired Δ time (pairs), states, edges and seconds per window, episodes |
| `rank_table()` | per map: this policy's success and time, its rank among the agents that sailed the map, the best agent there |
| `settings_table()` | every policy of ours, one row each: a few words on what it is (`describe_settings` with the folder's planner, [evaluation.reportlib.settings](evaluation.reportlib.settings.md)), its folder, commit, the evaluation its episodes come from and each setting laid over the maps' scenarios (– = the scenario's value). The heads except Policy and What it is stand vertical (`vertical`); below it a line per setting (`setting_note`) |
| `history_table()` | the earlier evaluations absorbed and left out |
| `safety_table()` | observed against predicted loss, δ, replans, shield steps, aborted windows, per policy that recorded plans |
| `paired_table()`, `paired_map_table(metric)` | mean paired difference against this policy with the number of pairs, over all maps; per map |
| `best_table()` | per test map and departure: the expected best path's hours (`bestpaths.json`), this policy's mean time on that departure, the ratio |

## How it works

Each table is built from `means` / `paired` ([evaluation.reportlib.base](evaluation.reportlib.base.md)) and written with the helpers of [evaluation.reportlib.latex](evaluation.reportlib.latex.md) (`tabular`, `num`, `prob`, `metric_head`). `_rules()` puts a rule between the groups (now, earlier, baselines).

## Gotchas

- The marks of `metric_table` judge the values as shown, so two means that round alike share their mark.
- No confidence intervals or p-values: plain means, differences and counts.

## Tests

`test_table_marks_best_and_second`, `test_review_tables_and_figures` (`tests/test_evaluation.py`).

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [evaluation.reportlib.latex](evaluation.reportlib.latex.md) · [evaluation.stats](evaluation.stats.md)
