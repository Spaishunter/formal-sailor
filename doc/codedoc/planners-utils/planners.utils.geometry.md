---
tags: [codedoc, planners-utils]
source: src/planners/utils/geometry.py
---

# planners.utils.geometry

Part of [planners.utils](planners.utils.md).

## Purpose

Geometry over the water cells of a resolved scenario, shared by the policies and the planner: water corridors, the routing grid, clearance from land and distances over water. Each existed twice before (the naive sailor's and the routers' corridor checks, the routers' and the coarse groups' clearance maps).

## Public API

| Function / class | Meaning |
|---|---|
| `corridor_clear(water, env, p, q, half_w) -> bool` | a corridor of half-width `half_w` km from p to q is all `water` and at least half a cell inside the map (sampled every quarter cell along and across) |
| `clearance_km(rs, cell_km) -> [C]` | distance from each MDP cell centre to the nearest cell outside the MDP or off the map |
| `water_distances(rs, cell_km, cost=None) -> [m, C]` | shortest distance over water (8-neighbour moves) from every cell to each checkpoint; the terminal value of the window MDP ([rhplan.base.synth](../rhplan/rhplan.base.synth.md#mission-automaton-and-terminal-value)). `cost` (float [C], ≥ 1) multiplies each move by the mean of its two cells' costs: the weather-aware distance of the progress states (`RHPlanner.window_dist`) |
| `MOVES` | the 8 neighbours and the 8 knight moves (headings every 22.5° on average) |
| `Grid(rs, cell_km)` | moves between water cells whose swath 0.4 cells wide stays in water; `nbr [C, M]`, `heading`, `length_km`, `xy(env, c)`, `clearance_km()`, `shortest(src, targets, clearance_km=0)` (Dijkstra; with a clearance, moves into cells near land cost up to 20 times more) |

## Gotchas

- `water_distances` and `Grid` are different graphs on purpose: the terminal value uses plain 8-neighbour moves, the routers knight moves without corner cutting.

## Tests

`test_isochrone_route_stays_on_water_and_is_fastest_on_the_forecast`, `test_weighted_water_distances` (`tests/test_rhplan.py`), `test_naive_sails_around_an_island`, `test_coarse_groups_are_connected_ring_sectors_that_grow`. See [testing](../reference/testing.md).

## Related

[baselines.routing](../baselines/baselines.routing.md) · [baselines.course](../baselines/baselines.course.md) · [rhplan.extensions.coarse](../rhplan/rhplan.extensions.coarse.md)
