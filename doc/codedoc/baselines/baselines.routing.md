---
tags: [codedoc, baselines]
source: src/planners/baselines/routing.py
---

# baselines.routing

Part of [baselines](baselines.md).

## Purpose

Two published sailing navigation methods as comparison policies for the receding-horizon planner, beside the home-made baselines of [baselines](baselines.md):

- **Isochrone weather routing** (Hagiwara 1989), the standard of commercial routing software. It gets the same forecast and the same daily replanning as the planner, but minimises the forecast sailing time and ignores the risk of loss. The difference between the two isolates the value of the loss bound δ.
- **Line following of Jaulin & Le Bars** (IEEE Transactions on Robotics, 2013), the usual reactive controller in robotic sailing (e.g. the World Robotic Sailing Championship).

## Public API

| Name | What it does |
|---|---|
| `speed_table(fc_env, vessel_cls, grid, gust_mps=None, wave_m=None)` | float32 `[T, 16, C]`: speed over ground along each move from each cell at each forecast step |
| `isochrone_route(grid, table, dt_s, src, t0_s, targets, min_sog=0.05, penalty=None)` | earliest-arrival route `(cells, arrival times s)` |
| `RouteFollowingPolicy(lookahead=2, off_route_cells=3)` | parent of the policies that sail a route (a `CoursePolicy`, [baselines.course](baselines.course.md)): children give `plan_route(ctx, sim, s) -> (points km or None, times s from now, ETA h)`, stored as `route`, `times`, `eta_h`; it re-routes on each new forecast issue, at each checkpoint and off the route, and sails it (see [Isochrone routing](#isochrone-routing)) |
| `IsochronePolicy(lookahead=2, off_route_cells=3, gust_mps=None, wave_m=None, land_margin_cells=1.5)` | `isochrone`, a `RouteFollowingPolicy` |
| `line_following_heading(m, a, b, wind_from_deg, r, zeta_deg, q, gamma_inf_deg=45)` | the Jaulin & Le Bars control law: `(compass heading, q)` |
| `LineFollowingPolicy(r_km=None, zeta_margin_deg=5, gamma_inf_deg=45)` | `line-following`, a `CoursePolicy` (`zeta_margin_deg` is its tack margin) |

The routing grid (`Grid`) and the water corridor check (`corridor_clear`) are in [planners.utils.geometry](../planners-utils/planners.utils.geometry.md).

Both policies are in `CONTROLLERS` of [rhplan.pipeline](../rhplan/rhplan.pipeline.md) (and so in the default `--controllers` of [rhplan.cli](../rhplan/rhplan.cli.md)) and in `--baselines` of [viewer.cli](../viewer/viewer.cli.md).

## How it works

### Isochrone routing

- **Speeds.** For every forecast step, move and water cell: the boat speed with the bow on the move's direction (`BatchSim._target_speed`, the planner's copy of the polar, no-go cone and wave drag; [engine.batch](../engine/engine.batch.md)) plus the current along the move. The cross-current is neglected, and moves in the no-go cone have speed 0. With `gust_mps` / `wave_m`, moves from cells over those forecast limits also get speed 0 (the "routing with weather limits" variant; not registered by default).
- **Search.** Time-dependent Dijkstra from the drone's cell at the current time to the nearest cell of the next checkpoint. The travel time of a move uses the speeds at its departure time; past the end of the forecast, the last step is used. The cells popped in order of arrival time are the isochrones of the grid. Upwind legs zig-zag over the 16 move directions, so tacking falls out of the polar.
- **Land margin.** Moves into cells closer than `land_margin_cells` to land or the map edge take up to 4× longer (cells next to land: about 2×), the "safety distance from land" of routing software.
- **Steering.** Pure pursuit: aim at the farthest of the next `lookahead` route cells whose straight line from the drone has a clear water corridor of half a cell, otherwise at the next one. The drone steers into the current (crab angle, `utils.navigation.crab_heading`, [utils.navigation](../utils/utils.navigation.md)) to make good that course.
- **Wrong forecast.** If the recorded wind makes the route's course unsailable, it beats on the close-hauled tack (`pointing_angle_deg` + 5°) that gains more towards the target. It keeps the tack while two cells ahead are clear of land and the map edge, then tacks.
- **Re-routing.** The route is computed again on each new forecast issue (every `replan_hours`), at each checkpoint, and when the drone is more than `off_route_cells` from the route.

### Line following

The law, with m the position, the line from a to b, the wind direction ψ (where it blows to), cutoff distance r, close-hauled angle ζ and hysteresis q ∈ {−1, 1}:

- e = det((b − a)/‖b − a‖, m − a), the signed distance (+ left of the line). If |e| > r, then q = sign(e).
- φ = angle of the line, θ* = φ − (2γ∞/π) · atan(e/r), with γ∞ = 45°.
- If cos(ψ − θ*) + cos ζ < 0, or |e| < r and cos(ψ − φ) + cos ζ < 0, then θ = π + ψ − qζ (close-hauled); otherwise θ = θ*.

So it tacks only when it leaves the corridor of half-width r, never on a timer. Here ζ = `pointing_angle_deg` + `zeta_margin_deg`, and r = `r_km`, by default one cell.

**Lines.** The lines come from the shortest water path to the next checkpoint (geometry only, no weather). Its moves into cells closer than r + one cell to land cost up to 21× more, so the tacking corridor stays in open water where there is room. The path is then cut into the fewest straight lines whose corridor of half-width r is all water ("string pulling"). It switches to the next line once past the perpendicular through b. If it overshoots the last waypoint, it computes new lines from where it is.

Neither controller handles damage or returns to the base.

## Gotchas

- The paper defines angles mathematically (from east, anticlockwise), and so does the law here. `line_following_heading` converts at its interface.
- Without the land clearance, the shortest path hugs coasts, and a tacking corridor around it runs onto the island. That was the first failure in the tests.
- The isochrone route is on the grid, so its headings are the 16 move directions. Pure pursuit smooths them.
- Results so far, recorded weather (level c), 15 island and Caribbean missions: both controllers finished all 15. Isochrone routing was the fastest on every island mission (51 to 68 h, against 78 to 132 h for the planner, whose 2 losses were groundings). No mission ran into storm damage, so these runs measure navigation, not risk handling.

## Tests

`test_line_following_law_matches_the_paper`, `test_isochrone_route_stays_on_water_and_is_fastest_on_the_forecast`, `test_isochrone_and_line_following_sail_around_an_island_upwind`. See [testing](../reference/testing.md).

## Related

- [baselines.base](baselines.base.md): `Policy`, `Context`; [baselines](baselines.md): the other baselines
- [baselines.external](baselines.external.md), [baselines.opencpn](baselines.opencpn.md): third-party routers (GWeatherRouting, OpenCPN) whose routes are sailed by the same parent, `RouteFollowingPolicy`
- [engine.batch](../engine/engine.batch.md): the vectorised polar the speed table reads
- [rhplan](../rhplan/rhplan.md): the component note
