---
tags: [codedoc, mapgen]
source: src/simulator/mapgen/paths/search.py
---

# mapgen.paths.search

Part of [mapgen](mapgen.md).

## Purpose

The expected best path on a map, on its true weather: what a test map asks for ([mapgen.testmaps](mapgen.testmaps.md) `BehaviourMap.best_paths`), and a reference for any other map.

## Public API

| Name | Meaning |
|---|---|
| `best_path(env, base, checkpoints, start, limit_h, radius_km, max_wait_h, ...) -> BestPath or None` | fastest route on the true weather that nowhere exceeds `hazard_max` (0.02) damage events per hour; may wait up to `max_wait_h` in harbour first |
| `risk_paths(env, base, checkpoints, start, limit_h, radius_km, deltas=(0.05,), ..., static=False) -> [BestPath or None]` | per loss bound: the fastest route whose expected damage events lose the drone with probability at most that bound; `static=True` when the weather does not change during the mission (each move is evaluated once, much faster) |
| `risk_path(..., delta=0.05, **kw)` | the same for one bound (used by `BehaviourMap.best_paths` when the map has a `delta`) |
| `p_lost(events, vessel=None)` | P(loss) for a Poisson number of damage events with this mean (4 events lose the Saildrone) |
| `BestPath(xy, hours, wait_h, hold=None, events=0.0)` | points (km), hours after the departure time, harbour wait; `events` = expected damage events (`risk_paths`); `total_h` |
| `informed_path(truth, belief, learn_h, base, checkpoints, start, limit_h, radius_km)` | the best path for someone who plans on `belief` and learns the truth `learn_h` hours later: on from there, or back to harbour, wait and out again (`BestPath.hold`) |

## How it works

Time-dependent Dijkstra search on a half-cell lattice with 32 directions. Edge times use the vessel's polar, waves and current (crab angle) and are cached per half hour; edges keep 1.5 km from land and 2.5 km from damaging gusts (`Vessel.hazard_grid(gusts, base=False)` above `hazard_max`, a cached boolean grid per time step, not `env.sample`, which made the search twice as slow). With `max_wait_h` every hourly departure is searched and the earliest arrival wins.

`risk_paths` searches the same lattice without the hazard limit. Each move carries its expected damage events (hazard rate × time), and a Lagrangian Dijkstra minimises hours + λ × events. λ is bisected per bound (from λ = 0, the fastest route, upwards) for the fastest route that keeps P(loss) ≤ δ; all bounds share one lattice and one memo of searches. The crab angle of each move comes from `utils.navigation.crab_heading` ([utils.navigation](../utils/utils.navigation.md)), shared with the isochrone baseline.

## Gotchas

- It knows the true weather, so it is a reference, not a policy. Checkpoints are aimed at their centre (or `checkpoint_radius_km`), while `eval-policy` counts the cell, so a policy can be a few tenths of an hour faster.
- `best_path` avoids all damaging weather rather than trading risk for time; `risk_paths` trades it. The Lagrangian search only finds routes on the convex hull of the time-risk front: a route between two hull points can be missed (on `wind_channel` departures 1, 2 the bound gives only a slight trim), and two bounds can give the same route. It ignores that damage slows the drone, so a route that meets damage arrives a little later in the engine.

## Tests

`tests/test_testmaps.py`: `test_two_gaps_needs_the_forecast`, `test_two_gaps_wrong_gap_misses_the_time_limit`, `test_wind_channel_trades_time_for_risk`, `test_storm_maze_needs_the_gaps`, `test_turn_back_only_when_the_storm_blocks_the_way`.

## Related

[mapgen.paths.playback](mapgen.paths.playback.md) · [mapgen.testmaps](mapgen.testmaps.md) · [engine.environment](../engine/engine.environment.md)
