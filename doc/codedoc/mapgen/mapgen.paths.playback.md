---
tags: [codedoc, mapgen]
source: src/simulator/mapgen/paths/playback.py
---

# mapgen.paths.playback

Part of [mapgen](mapgen.md).

## Purpose

Show what a map asks for: sail its expected best paths ([mapgen.paths.search](mapgen.paths.search.md)) in the engine and animate them (`eval-maps --play NAME|all [--save FILE]`).

## Public API

| Name | Meaning |
|---|---|
| `sail(env, path, start, ...) -> Simulation` | pure pursuit of the path in the engine, close-hauled where the wind shifted onto the course; still `running` if it arrived |
| `play(maps, save=None, ...)` | one map: a panel per departure; a list: a column per map, a row per departure. Window, or `.mp4`, `.gif`, `.png`. Damaging gusts are shaded red, darker with the excess over the gust limit (full at +14 m/s) |

## How it works

`sail` follows the path's points by pure pursuit with the shared helpers of [utils.navigation](../utils/utils.navigation.md) (`crab_heading` into the current, `hold_into_wind` while waiting in harbour), close-hauled on the nearer tack where the wind has shifted onto the course. `play` steps every panel to the same number of hours after its departure; the attribution comes from `utils.plotting.credit`.

## Gotchas

- `.mp4` needs ffmpeg. A panel freezes when its drone arrives.
- It sails the true weather's best path, so it is a reference, not a policy.

## Tests

`tests/test_testmaps.py` sails the best paths with `sail` (`test_two_gaps_needs_the_forecast`, `test_turn_back_only_when_the_storm_blocks_the_way`).

## Related

[mapgen.paths.search](mapgen.paths.search.md) · [mapgen.testmaps](mapgen.testmaps.md) · [engine.simulation](../engine/engine.simulation.md)
