---
tags: [codedoc, planner]
source: src/planners/planner/figures.py
---

# planner.figures

Part of [planner](planner.md).

## Purpose

The result figures of [planner.pipeline](planner.pipeline.md), drawn headless with matplotlib (Agg). Every figure that shows map data carries the dataset's attribution ([open-meteo › Attribution](../reference/open-meteo.md#attribution)).

## Public API

| Function | Figure |
|---|---|
| `value_maps(env, rs, V_ret0, p, path)` | V_ret at t = 0 per weather level (rows) and damage level (columns), R_p outlined |
| `region_compare(env, rs, Rp, AS, p, path)` | R_p vs the almost-sure region at damage 0, per weather level |
| `tradeoff(curve, path)` | Pr(mission) against p, per departure level |
| `policy_map(env, rs, policy, headings, t, k, path, title)` | arrows (headings), crosses (wait), diamonds (dock) at step t, automaton state k, damage 0 and 0.5 |
| `tracks(env, rs, results, path, title)` | example tracks of several controllers over the current speed |

Base: black square; checkpoints: numbered red dots; land: grey. The map extent, land layer, per-cell images, policy arrows and the attribution line come from [utils.plotting](../utils/utils.plotting.md), shared with the receding-horizon figures.

## Tests

Run in the demo pipeline (`scripts/run_demo.sh`).

## Related

[planner.pipeline](planner.pipeline.md)
