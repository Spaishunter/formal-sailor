---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib/compute.py
---

# evaluation.reportlib.compute

Part of [evaluation.reportlib](evaluation.reportlib.md).

## Purpose

What the policies' window MDPs cost: the map the costs are measured on, its parameters, the compute and map-size tables, cost against result, cost per map.

## Public API

| Method | Returns |
|---|---|
| `compute_map()`, `COMPUTE_MAP` | the map every compute cost is measured on: `melissa`, else the map with the most cells at sea |
| `compute_params()` | one sentence (markdown) naming the compute map and its parameters: grid, cell size, cells at sea, data step; the policy's MDP step, window and steps, headings, rollouts per cell, engine step, device |
| `compute_table()` | per policy that recorded window MDPs on the compute map: states, edges, rollouts, MB, build and synthesis seconds per window, device |
| `map_size_table()` | per map its resolution and size against what this policy's window MDPs cost there: grid (cells east × north), cell size, water cells, data step, MDP step and window (the map's scenario with the policy's `--settings` over it), steps per window, states, edges, build + synthesis seconds per window |
| `tradeoff_plot()` | cost on the compute map against success rate and mean time over all maps, one point per policy of ours |
| `compute_bars(metric="edges_per_window")` | a compute metric per map and policy of ours (log scale) |

## How it works

The costs are the plan metrics of [evaluation.metrics](evaluation.metrics.md) (`states_per_window`, `edges_per_window`, ...), means over the windows of the compute map; the device comes from the episodes' `plan` meta.

## Gotchas

- Earlier policies that sailed before the plan records existed have no compute rows.
- `compute_params` falls back to the planner defaults (3 h step, 3-day window, 8 headings, 3 × 3 rollouts, 300 s) for keys the scenario leaves out.

## Tests

`test_review_tables_and_figures` (`tests/test_evaluation.py`).

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [rhplan.base.abstraction](../rhplan/rhplan.base.abstraction.md)
