---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/playback.py
---

# evaluation.playback

Part of [evaluation](evaluation.md).

## Purpose

Show what a test map asks for: compute the expected best path on the true weather, sail it in the engine and animate it (`eval-maps --play NAME|all [--save FILE]`).

## Public API

| Name | Meaning |
|---|---|
| `best_path(env, base, checkpoints, start, limit_h, radius_km, max_wait_h, ...) -> BestPath or None` | fastest route on the true weather that nowhere exceeds `hazard_max` (0.02) damage events per hour; may wait up to `max_wait_h` in harbour first |
| `BestPath(xy, hours, wait_h)` | points (km), hours after the departure time, harbour wait; `total_h` |
| `informed_path(truth, belief, learn_h, base, checkpoints, start, limit_h, radius_km)` | the best path for someone who plans on `belief` and learns the truth `learn_h` hours later: on from there, or back to harbour, wait and out again (`BestPath.hold`) |
| `sail(env, path, start, ...) -> Simulation` | pure pursuit of the path in the engine, close-hauled where the wind shifted onto the course; still `running` if it arrived |
| `play(maps, save=None, ...)` | one map: a panel per departure; a list: a column per map, a row per departure. Window, or `.mp4`, `.gif`, `.png` |

## How it works

Time-dependent Dijkstra search on a half-cell lattice with 32 directions. Edge times use the vessel's polar, waves and current (crab angle) and are cached per half hour; edges keep 1.5 km from land and 2.5 km from damaging gusts (a cached boolean grid per time step, not `env.sample`, which made the search twice as slow). With `max_wait_h` every hourly departure is searched and the earliest arrival wins.

## Gotchas

- It knows the true weather, so it is a reference, not a policy. Checkpoints are aimed at their centre (or `checkpoint_radius_km`), while `eval-policy` counts the cell, so a policy can be a few tenths of an hour faster.
- It avoids all damaging weather rather than trading risk for time.
- `.mp4` needs ffmpeg. A panel freezes when its drone arrives.

## Tests

`tests/test_testmaps.py`: `test_two_gaps_needs_the_forecast`, `test_two_gaps_wrong_gap_misses_the_time_limit`, `test_wind_channel_best_path_stays_in_the_safe_strip`, `test_storm_maze_needs_the_gaps`, `test_turn_back_only_when_the_storm_blocks_the_way`.

## Related

[evaluation.testmaps](evaluation.testmaps.md) · [engine.simulation](../engine/engine.simulation.md)
