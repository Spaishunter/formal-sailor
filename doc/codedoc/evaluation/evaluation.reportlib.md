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
| `metadata()` | Markdown table of the run metadata |
| `summary_table()`, `per_map_tables()`, `metric_table(df)` | metrics × agents: mean (95 % interval), best bold, test marker |
| `tests_table()`, `outcomes_table()` | paired tests; outcome counts per agent |
| `worst(k, by)`, `crashes()` | the worst policy episodes; the crashed ones |
| `route_plot(map_id, episodes=None, size)` | tracks of every agent over the land mask ([utils.plotting](../utils/utils.plotting.md)), checkpoints numbered, base, crosses at losses, map credit |
| `distribution_plots()` | per metric: box plot with points, or rate with its Wilson interval |

Helpers: `md_table(pl.DataFrame)` (pipe table), `md_escape`, `fmt` (rates in %, three significant digits otherwise), `PALETTE` (Okabe–Ito, policy first).

## Gotchas

- Every route figure carries the map's attribution (`credit`), as the data licences require.

## Tests

Through `test_report_renders_to_pdf`.

## Related

[evaluation.report](evaluation.report.md) · [evaluation.stats](evaluation.stats.md)
