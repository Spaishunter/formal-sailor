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
| `compute_map()` | the map every compute cost is measured on: the one with the most cells at sea (Melissa in `eval_maps.yaml`) |
| `compute_params()` | one sentence (markdown) naming the compute map and its parameters: grid, cell size, cells at sea, data step; the policy's MDP step, window and steps, headings, rollouts per cell, engine step, device, as its plans recorded them there (`plan_shape`) |
| `compute_table()` | per policy that recorded window MDPs on the compute map: states, edges, rollouts, MB, build and synthesis seconds per window, device |
| `map_size_table()` | per map its resolution and size against what this policy's window MDPs cost there: grid (cells east × north), cell size, water cells, data step, MDP step, window and steps per window (as the policy's plans recorded them, – without), states, edges, build + synthesis seconds per window |
| `tradeoff_plot()` | cost on the compute map against success rate and mean time over all maps, one point per policy of ours |
| `compute_bars(metric="edges_per_window")` | a compute metric per map and policy of ours (log scale) |

## How it works

The costs are the plan metrics of [evaluation.metrics](evaluation.metrics.md) (`states_per_window`, `edges_per_window`, ...), means over the windows of the compute map; the device comes from the episodes' `plan` meta.

## Gotchas

- Earlier policies that sailed before the plan records existed have no compute rows.
- The window MDP's shape comes from the plan records (`WindowModel.stats()`, [rhplan.base.abstraction](../rhplan/rhplan.base.abstraction.md)), never from a planner's scenario defaults; episodes sailed before they were recorded show –. The window is `window_h` / 24, so longer late steps (`late_step_hours`) count at their length.

## Tests

`test_review_tables_and_figures` (`tests/test_evaluation.py`).

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [rhplan.base.abstraction](../rhplan/rhplan.base.abstraction.md)
