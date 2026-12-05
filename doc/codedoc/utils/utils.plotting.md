---
tags: [codedoc, utils]
source: src/simulator/utils/plotting.py
---

# utils.plotting

Part of [utils](utils.md).

## Purpose

The map background shared by the result figures: the planners' ([planner.figures](../planner/planner.figures.md) and `rhplan/figures.py`, see [rhplan.pipeline](../rhplan/rhplan.pipeline.md)), the evaluation report ([evaluation.reportlib](../evaluation/evaluation.reportlib.md)), the viewers ([viewer.app](../viewer/viewer.app.md)), the test-map playback ([mapgen.paths.playback](../mapgen/mapgen.paths.playback.md)) and the map previews ([mapbuilder.preview](../mapbuilder/mapbuilder.preview.md)). Each figure module keeps its own styling (marker colours, checkpoint labels); only the common pieces live here.

## Public API

| Function | Does |
|---|---|
| `index_grid(shape, iy, ix, values)` | a `[y, x]` image with `values` at the cells (`iy`, `ix`), NaN elsewhere (the report's value maps and planned states) |
| `cell_grid(rs, values)` | values per MDP cell (`rs.cells` order) as a `[y, x]` image, NaN elsewhere (`index_grid` over `rs.cells`) |
| `draw_marks(ax, checkpoints, base=None, ms=11, numbers=True, z=5)` | a mission's checkpoints as white circles of size `ms` (numbered from 1 with `numbers`) and the base as a black square, in km ([evaluation.reportlib.mapviews](../evaluation/evaluation.reportlib.mapviews.md)) |
| `draw_land(ax, env, vmax=1.5, **kw)` | land cells in grey; `vmax` sets the shade |
| `action_arrows(ax, x, y, actions, headings_deg, color="tab:blue", **quiver_kw)` | one arrow per cell for heading actions (`action < len(headings_deg)`); returns that mask, so the caller can draw wait/dock actions. `color` may be one colour or one per cell |
| `attribution(env)` | the credit the map carries: `env.attribution` of an `Environment`, or the `attribution` attribute of a map dataset |
| `save_figure(fig, path, env=None, dpi=110, left=False, **savefig_kw)` | save and close a figure; with `env`, first add its `credit` (bottom left or right). Plots that show no map (trade-off curves) pass no `env` |
| `credit(fig, env, left=False, width=None, fontsize=6) -> int` | that credit in small grey text at the bottom, wrapped at `width` characters if given; returns the number of lines (the report leaves room for them) |

The extent comes from `map_extent(env.half_extent_km)` in [utils.maps](utils.maps.md), which this module imports.

`env` is an [engine.environment](../engine/engine.environment.md) `Environment` and `rs` a `ResolvedScenario` ([planner.scenario](../planner/planner.scenario.md)), duck-typed so the module imports neither.

## Gotchas

- Every figure must carry the data attribution (Open-Meteo CC BY 4.0, or the Copernicus credit): call `credit`, which shows the text the map builder wrote into the map. Don't write a credit by hand.
- Arrays are `[y, x]` with row 0 in the south: `imshow(..., origin="lower")` ([conventions › Array layout](../reference/conventions.md#array-layout)).

## Tests

Exercised by the pipelines' figure output (`sailor-plan run`, `sailor-rhplan run`). See [testing](../reference/testing.md).

## Related

[planner.figures](../planner/planner.figures.md) · [rhplan.pipeline](../rhplan/rhplan.pipeline.md)
