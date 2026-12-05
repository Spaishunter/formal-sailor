---
tags: [codedoc, baselines]
source: src/planners/baselines/external.py
---

# baselines.external

Part of [baselines](baselines.md).

## Purpose

Published third-party weather routers as comparison policies for the receding-horizon planner, beside our own implementations of the published methods in [baselines.routing](baselines.routing.md). Where `isochrone` is our implementation of the isochrone method, these call someone else's router, so a difference to `rh-policy` cannot come from a mistake in our copy of the method.

- **`gweatherrouting`**: the routing library of [GWeatherRouting](https://github.com/dakk/gweatherrouting) (Davide Gessa; PyPI `weatherrouting`, GPL-3), the `LinearBestIsoRouter` that the desktop app runs. It is called in process. This module holds it.
- **`opencpn`**: the Weather Routing plugin of OpenCPN, run as a separate program, in [baselines.opencpn](baselines.opencpn.md). It reuses `ExternalRoutePolicy`, `MapGeo` and `polar_text` from here.

The library is an optional extra and is imported only when a route is computed. None of its code is copied into this repository:

```bash
uv pip install --python .venv -e ".[routing]"     # or: pip install -e ".[routing]"  (weatherrouting 0.2.x)
sailor-rhplan run data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json \
    --out data/results/rh_baselines --levels bc --controllers rh-policy,gweatherrouting,isochrone,line-following --workers 6
```

## Public API

| Name | What it does |
|---|---|
| `available()` | True if `weatherrouting` can be imported |
| `EXTRA_HINT` | the install hint in the `ImportError` when it cannot |
| `MPS_TO_KN`, `KM_PER_NM` | 3600 / 1852 and 1.852 |
| `polar_text(vessel_cls, tws_kn=None, twa_deg=None)` | the vessel's flat-water polar as a `.pol` table (see [Units](#units)) |
| `MapGeo(env)` | km on the map grid ↔ lat/lon: `latlon(x_km, y_km)`, `xy(lat, lon)`; `grid` is the map's `GridSpec` ([mapbuilder.grid](../mapbuilder/mapbuilder.grid.md)) |
| `ForecastWind(fc_env, geo)` | the forecast as the library's `Grib`: `get_wind_at(t, lat, lon)` → (TWD °, TWS m/s), None off the map |
| `gweather_route(fc_env, rs, env, vessel_cls, start_xy, start_time, target_xy, step_hours=1, max_hours=240, reach_km=None, land_margin_km=None, geo=None)` | one leg with the library: `(xy [N, 2] km, times datetime64[s] [N], reached)` |
| `densify(xy, times, spacing_km)` | points at most `spacing_km` apart along the route, times interpolated |
| `ExternalRoutePolicy(lookahead=2, off_route_cells=3)` | base class of the third-party routers: subclasses give `leg(ctx, sim, s, fc, start, target)` |
| `GWeatherRoutingPolicy(lookahead=2, off_route_cells=3, step_hours=1, max_hours=None, reach_cells=1, land_margin_cells=0.5)` | controller `gweatherrouting`; `max_hours` defaults to the mission time limit (`ctx.time_limit_h`, the scenario's `max_days`); `require()` raises the `ImportError` with `EXTRA_HINT` |

`gweatherrouting` and `opencpn` are in `CONTROLLERS` of [rhplan.pipeline](../rhplan/rhplan.pipeline.md), but not in `DEFAULT_CONTROLLERS`: ask for them with `--controllers` ([rhplan.cli](../rhplan/rhplan.cli.md)). The viewer offers them in `--baselines` when they are installed ([rhplan.view](../rhplan/rhplan.view.md)).

## How it works

### What the router gets

The same inputs as `isochrone`, as far as the library can take them:

- **Wind**: the day's forecast (`ctx.forecast_env()`, the forecast the planner sees), sampled at the isochrone points through `ForecastWind`. Past the last forecast step the wind stays at that step, as in `isochrone_route`. The library has no waves and no currents.
- **Polar**: `Vessel.polar_speed` (undamaged, no waves) for TWS 0 to 50 kn in steps of 2 and TWA every 5°, plus the edge of the no-go cone (`pointing_angle_deg − 0.1°` and `pointing_angle_deg`) so the library's linear interpolation does not smear the jump from 0 to sailing speed over 5°.
- **Land**: our water mask, as the library's point and line validity. A point must be a water cell at least half a cell inside the map. A segment between two isochrone points needs a water corridor of half-width `land_margin_cells` (default half a cell) (`corridor_clear` of [planners.utils.geometry](../planners-utils/planners.utils.geometry.md)). If no isochrone survives (for example when the drone starts next to land), the leg is routed again with no margin.
- **Positions**: lat/lon from the map's own AEQD projection (`MapGeo`; synthetic maps sit at 0° N 0° E).

### One leg

`Routing(LinearBestIsoRouter, polar, [target], ForecastWind, start time, start position)` is stepped in steps of `step_hours` until the library moves past its only waypoint (`wp >= len(track)`), until the isochrones die out, or for `max_hours`. The library's `min_increase` (how close an isochrone point must come to the waypoint) is set to `reach_cells` cells, converted to nautical miles. Its default, 10 nm (18.5 km), is almost four of our 5 km cells. The route is the library's path, then a straight line to the checkpoint itself, with the time from the mean speed of the path. If the target is not reached, the route goes to the isochrone point closest to it, then straight on, and `reached` is False (the ETA shown in the viewer is then ∞).

### Sailing the route

`ExternalRoutePolicy` is a `RouteFollowingPolicy` ([baselines.routing](baselines.routing.md)), like `IsochronePolicy`; its `plan_route` calls `leg` for the next checkpoint. The route is densified to one point per cell and then sailed exactly like `isochrone` ([baselines.routing › Isochrone routing](baselines.routing.md#isochrone-routing)): pure pursuit `lookahead` points ahead in clear water, crab angle into the current, beating on the better tack when the recorded wind makes the course unsailable. It re-routes on each new forecast issue (every `replan_hours`), at each checkpoint, and when the drone is more than `off_route_cells` from the route. The attribute `routes` counts the calls to the router.

### Units

Checked in the source of `weatherrouting` 0.2.3:

| Interface | Unit |
|---|---|
| `Grib.get_wind_at(t, lat, lon)` | (TWD in degrees, where the wind comes **from**; TWS in **m/s**). The router converts TWS to knots (`utils.ms_to_knots`, 1.94384) before it reads the polar |
| `.pol` file | first line `TWA\TWS` and the wind speeds in **knots**; then one line per TWA in **degrees** with the boat speeds in **knots**; whitespace separated |
| `Polar.get_speed(tws, twa)` | knots, radians → knots |
| `Routing.step(timedelta)` | **hours**; the step in distance is speed × hours in nautical miles |
| `min_increase` | **nautical miles** |
| `IsoPoint.speed` | knots |

## Gotchas

- **Wind only.** The router knows neither waves (no wave drag in its polar) nor currents, nor the risk of damage. Currents still act on the drone while it follows the route, and the route follower steers into them. Against `isochrone`, which reads the currents, the difference shows how much the currents matter.
- **The library only approaches.** It keeps an isochrone point only if it is closer to the waypoint than the point it came from, and keeps one point per degree of bearing from the start. A route that must first sail away from the checkpoint, around a long coast, is not found; the leg then ends at the closest point and goes straight on (`reached` False), and the route follower handles land as `isochrone` does. On the synthetic island (`test_gweatherrouting_sails_around_an_island_upwind`) the route goes around it.
- **Headings every 5°** relative to the wind (the library's fixed TWA step), against 16 move directions in `isochrone`.
- `min_increase` is a **class-level** parameter of `LinearBestIsoRouter`, so it is shared by every router in a process. Each call sets it before stepping, and the pipeline's worker processes each have their own copy.
- **Cost.** The library is pure Python: a route on the 20 × 20 demo map took 1.5 to 7 s (a whole `isochrone` mission, routes and simulation, about 1 s). With re-routing at every forecast issue and checkpoint, a level b and c evaluation with many missions is noticeably slower, which is why the third-party routers are opt-in.
- **Smoke test** (`synthetic_season.nc`, `rh_synthetic.json`, level c, `--max-missions 2`): departure 2025-10-01, all three finished the 5 checkpoints without damage: `rh-policy` 45.5 h, `gweatherrouting` 58.5 h (7 routes), `isochrone` 44.2 h. Departure 2025-11-16: `rh-policy` 129.7 h, success; `gweatherrouting` lost off the north edge after 75.5 h (3 of 5 checkpoints) and `isochrone` after 84.4 h (2 of 5). Neither router knows the edge geofence or the risk, and the wind-only router cannot see the jet in the east that carries the drone north.
- The library imports `latlon3`, whose regular expressions raise a `SyntaxWarning` on Python 3.12. `_require` silences it during the import.
- **Licence.** `weatherrouting` is GPL-3. It is a separate optional dependency, imported at run time, and no code of it is in this repository.

## Tests

`test_polar_file_is_the_vessel_polar_in_knots` (the `.pol` file read by the library's own `Polar` gives the vessel's polar in knots), `test_forecast_wind_is_where_it_comes_from_in_mps`, `test_missing_weatherrouting_gives_the_install_hint` (and the default controllers need no extra), `test_gweatherrouting_sails_around_an_island_upwind`, `test_gweatherrouting_replans_on_each_forecast_and_checkpoint`. The tests that need the library skip without it (`pytest.importorskip`). See [testing](../reference/testing.md).

## Related

- [baselines.opencpn](baselines.opencpn.md): the second third-party router, on the same base class
- [baselines.routing](baselines.routing.md): `RouteFollowingPolicy`, the shared route following
- [baselines.base](baselines.base.md): `Policy`, `Context`
- [conventions](../reference/conventions.md): wind directions are where the wind comes from
