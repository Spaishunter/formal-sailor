---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib/__init__.py
---

# evaluation.reportlib

Part of [evaluation](evaluation.md).

## Purpose

The tables and figures of the report, for the cells of `report.qmd` ([evaluation.report](evaluation.report.md)). Reads only the output folder. A package with one module per part of the report; `Report` puts them together.

## Public API

`Report(out)`: the evaluation in the output folder `out`. It is `ReportBase` (the data) with the methods of four mixins:

| Module | Class / names | Note |
|---|---|---|
| `base.py` | `ReportBase`, `loads`, `result_key`, `episode_key`, `PALETTE`, `RANKS` | [evaluation.reportlib.base](evaluation.reportlib.base.md): the folder read once, agents and groups, episodes, means, the orderings every table and figure shares |
| `tables.py` | `TablesMixin` | [evaluation.reportlib.tables](evaluation.reportlib.tables.md): the run, metric and review tables |
| `compute.py` | `ComputeMixin` | [evaluation.reportlib.compute](evaluation.reportlib.compute.md): what the window MDPs cost, on the compute map and per map |
| `mapviews.py` | `MapViewsMixin` | [evaluation.reportlib.mapviews](evaluation.reportlib.mapviews.md): the figures on a map (route page, wind and current, weather series, `map_axes`) |
| `charts.py` | `ChartsMixin` | [evaluation.reportlib.charts](evaluation.reportlib.charts.md): outcome bars, calibration, heatmap, plan timelines, distributions |
| `latex.py` | `tex`, `tabular`, `raw_latex`, `wrapped`, `vertical`, `rank_marks`, `num`, `prob`, `metric_head`, `HEADS` | [evaluation.reportlib.latex](evaluation.reportlib.latex.md): LaTeX text, tables and number formats |
| `settings.py` | `SETTING_NOTES`, `describe_settings` | [evaluation.reportlib.settings](evaluation.reportlib.settings.md): what the scenario settings mean |

Every name of the table is importable from `simulator.evaluation.reportlib` itself.

### Data for your own figures

For Python cells in `report/notes/*.qmd` ([evaluation.report](evaluation.report.md)), where `rep` is the `Report`:

| Name | Returns |
|---|---|
| `rep.agent_table()` | polars: `name, label, group, commit, color` of every agent |
| `rep.ep_metrics`, `rep.episodes` | polars: one row per finished episode with every metric; every meta row (also crashes) |
| `rep.episode(agent, map_id, start, seed)` | one meta row (dict) or None |
| `rep.trajectory(agent, map_id, start, seed)` | the track, one row per engine step (`TRAJ_COLUMNS`, [evaluation.rollouts](evaluation.rollouts.md)) |
| `rep.windows(agent, map_id, start, seed)` | the plan records, one row per replan, or None |
| `rep.reference_mission(map_id)`, `rep.env(map_id)` | (start, seed) of the map's first run; the map's `Environment` |
| `rep.map_axes(map_id, ax=None)` | an axis with land, base and numbered checkpoints; add the credit with `credit(fig, rep.env(map_id))` ([utils.plotting](../utils/utils.plotting.md)) |
| `rep.colors[agent]`, `rep.label(agent)` | the colour and the name of an agent |

```python
start, seed = rep.reference_mission("two_gaps")
w = rep.windows("policy", "two_gaps", start, seed)
fig, ax = plt.subplots(figsize=(4, 2.5))
ax.plot(range(w.height), w["edges"], "o-", color=rep.colors["policy"]); plt.show()
```

## How it works

The mixins hold no state: they read what `ReportBase.__init__` loaded (`folder`, `cfg`, the metric tables, the agents) and call each other through `self` (a table may use `compute_map`, a map figure `means`). A new table goes into `tables.py`, a new figure into `mapviews.py` (drawn on a map) or `charts.py`, and is a method of `Report` at once. Map figures draw through [utils.plotting](../utils/utils.plotting.md) (`draw_land`, `draw_marks`, `index_grid`, `credit`), like the planners' figures.

## Gotchas

- Every map figure carries the map's attribution, as the data licences require.
- The evaluated policy is written in bold everywhere: `tlabel` in tables, `_bold` on every figure a method returns. A new figure method must return `self._bold(fig)`.
- Time to goal averages the successes only, so agents with different successes are not compared on the same missions.

## Tests

`test_table_marks_best_and_second`, `test_route_plot_views_and_weather_series` (also the static fields and the damage points), `test_review_tables_and_figures`; the rest through `test_report_renders_to_pdf` (`tests/test_evaluation.py`).

## Related

[evaluation.report](evaluation.report.md) · [evaluation.stats](evaluation.stats.md) · [utils.plotting](../utils/utils.plotting.md)
