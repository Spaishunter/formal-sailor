---
tags: [codedoc, rhplan]
source: src/planners/rhplan/extensions/coarse.py
---

# rhplan.extensions.coarse

Part of [rhplan](rhplan.md).

## Purpose

The planner executes only the first `replan_hours` of a window. The later steps never run: they only give the values the executed day is planned against, and they use the oldest part of the forecast. With `coarsen`, the steps from `coarse_after_steps` (default `replan_steps`) on are built on coarse groups of cells.

## Public API

`coarse_groups(rs, sc, origin, cx, cy, cell_km) -> int [C]`: the group of each MDP cell. Log-polar around the centre of the origin cell: ring i spans [r_s (1 + g)^i, r_s (1 + g)^(i+1)) with g = `coarse_growth` and r_s = 1.5 · `cell_km` / g (where a group would be 1.5 cells wide), split into round(2π (1 + g/2) / g) sectors (16 for g = 0.5). A group is about as wide as it is deep, and its size is about g times its distance from the drone. A group is one 8-connected piece of a ring sector, so an island never joins the water on its two sides. Cells stay fine (their own index as label; coarse labels are ≥ C) within r_s of the origin, within `coarse_keep_km` (default 1.5 cells) of land, a non-MDP cell or the map edge, and in the base, checkpoint and origin cells.

## How it works

On a coarse step the `samples_side`² start points of a group are spread over its cells (in index order, one sub-cell offset each) and give **one row for the whole group**. The columns stay fine cells, so checkpoint bits, repair, the terminal value and the next step's cells are unchanged. A one-cell group uses its cell for all start points, which is the fine model entry for entry. Implementation: rollouts are enumerated (a, d, group, sample), the group model has rows `(a · D + d) · G + g`, and a 0/1 selection matrix copies them to the fine rows `(a · D + d) · C + c`. `T[t]` keeps its shape, so [rhplan.base.synth](rhplan.base.synth.md) is unchanged. Identical rows give identical Q-values, so V and the policy are constant within a group. `meta` records `coarse_after_steps`, `coarse_growth` and `groups` (states per step).

## Gotchas

The cost is the **lumping error**: within a group the model assumes the drone may be anywhere in it. A cell next to a storm or the coast shares the group's average risk, and headings that only work from part of the group look worse. On the demo map (`rh_synthetic.json`, issue 2025-10-03, drone at the base, numpy):

| `coarse_growth` | rollouts (share of full) | build | states per coarse step | Pr(mission in window) | Pr(lost in window) |
|---|---|---|---|---|---|
| off (reachable only) | 95 % | 28.3 s | 360 | 0.997 | 0.00002 |
| 0.15 | 81 % | 23.5 s | 284 | 0.970 | 0.004 |
| 0.25 | 66 % | 18.4 s | 205 | 0.760 | 0.007 |
| 0.5 | 55 % | 14.5 s | 145 | 0.515 | 0.028 |

The predictions converge to the fine model as the groups shrink. In closed loop the gap is much smaller: 10 level-c missions with the policy alone (`--levels c --controllers rh-policy --max-missions 10`) succeeded 10/10 with the fine model (median 73 h), 10/10 at g = 0.5 (median 71 h, mean 91 h vs 84 h) and 8/10 at g = 0.25 (one loss by damage; one abort after the drone drifted into an edge cell, where the fine model's V_safe is 2/3 as well). Ten missions cannot separate these rates.

Coarse models depend on the drone's cell, so the pipeline builds them during the missions, in the worker processes, and a worker cannot use the GPU ([rhplan.base.planner › ModelStore](rhplan.base.planner.md#modelstore)). To build them on the GPU, run with `--workers 1`. The gain is largest on big maps where most of the reachable disc is open water far from the drone; on small coastal maps keep g small or leave it off.

## Tests

`test_coarse_groups_are_connected_ring_sectors_that_grow`, `test_coarse_window_shares_rows_after_the_switch_and_is_fine_before`, `test_coarse_settings_are_checked_and_key_the_store`. See [testing](../reference/testing.md).

## Related

[rhplan.base.abstraction](rhplan.base.abstraction.md) · [rhplan.base.config](rhplan.base.config.md) · [planners.utils.geometry](../planners-utils/planners.utils.geometry.md)
