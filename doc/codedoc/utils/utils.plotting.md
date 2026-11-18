---
tags: [codedoc, utils]
source: src/simulator/utils/plotting.py
---

# utils.plotting

Part of [utils](utils.md).

## Purpose

The map background shared by the planners' result figures ([planner.figures](../planner/planner.figures.md) and `rhplan/figures.py`, see [rhplan.pipeline](../rhplan/rhplan.pipeline.md)). Each figure module keeps its own styling (marker colours, checkpoint labels); only the common pieces live here.

## Public API

| Function | Does |
|---|---|
| `cell_grid(rs, values)` | values per MDP cell (`rs.cells` order) as a `[y, x]` image, NaN elsewhere |
| `draw_land(ax, env, vmax=1.5, **kw)` | land cells in grey; `vmax` sets the shade |
| `action_arrows(ax, x, y, actions, headings_deg, color="tab:blue", **quiver_kw)` | one arrow per cell for heading actions (`action < len(headings_deg)`); returns that mask, so the caller can draw wait/dock actions. `color` may be one colour or one per cell |
| `credit(fig, env, left=False)` | the map's attribution in small grey text at the bottom |

The extent comes from `map_extent(env.half_extent_km)` in [utils.maps](utils.maps.md), which this module imports.

`env` is an [engine.environment](../engine/engine.environment.md) `Environment` and `rs` a `ResolvedScenario` ([planner.scenario](../planner/planner.scenario.md)), duck-typed so the module imports neither.

## Gotchas

- Every figure must carry the data attribution (Open-Meteo CC BY 4.0, or the Copernicus credit): call `credit`.
- Arrays are `[y, x]` with row 0 in the south: `imshow(..., origin="lower")` ([conventions › Array layout](../reference/conventions.md#array-layout)).

## Tests

Exercised by the pipelines' figure output (`sailor-plan run`, `sailor-rhplan run`). See [testing](../reference/testing.md).

## Related

[planner.figures](../planner/planner.figures.md) · [rhplan.pipeline](../rhplan/rhplan.pipeline.md)
