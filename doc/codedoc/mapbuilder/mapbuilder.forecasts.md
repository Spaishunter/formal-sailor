---
tags: [codedoc, mapbuilder, forecast]
source: src/simulator/mapbuilder/forecasts.py
---

# mapbuilder.forecasts

Part of [mapbuilder](mapbuilder.md); read by [planners.utils.forecast](../planners-utils/planners.utils.forecast.md) (`ArchivedForecast`). The first piece of the [roadmap › Forecast layer](../guides/roadmap.md#forecast-layer).

## Purpose

Fetch, for an existing map's grid and dates, the wind that was **forecast** one, two, … days earlier (Open-Meteo Previous Runs API), so the receding-horizon planner plans on the real forecast and sails through the recorded weather.

## Public API

| Name | Meaning |
|---|---|
| `build_forecasts(map_path, *, max_lead_day=3, model="gfs_seamless", out=None, cache_path=None, batch_size=100, budget=None, session=None, dry_run=False, log=print)` | fetch, interpolate, fill and save the archive (default `<map>_forecasts.nc`); returns the dataset, None for `dry_run` |
| `forecast_source(max_lead_day=3, model="gfs_seamless")` | the `Source` ([mapbuilder.sources › Source](mapbuilder.sources.md#source)): `wind_speed_10m`, `wind_direction_10m`, `wind_gusts_10m` with `_previous_day1` … `_previous_day(max_lead_day + 1)` |
| `default_path(map_path)` | `<map stem>_forecasts.nc` next to the map |
| `PREVIOUS_RUNS_URL`, `GFS_STEP_DEG` (360/3072°), `DEFAULT_MODEL`, `FIELDS` | constants |

CLI: `sailor-map forecasts MAP [--max-lead-day 3] [--out F] [--cache F] [--dry-run]` ([mapbuilder.cli](mapbuilder.cli.md)). For real wave forecasts, longer leads and no quota see [mapbuilder.ecmwf_forecasts](mapbuilder.ecmwf_forecasts.md) (`--provider ecmwf`).

### The archive file

Dims `(lead_day, time, y, x)`, with `time`, `y` and `x` exactly the map's. Variables: `wind_speed`, `wind_direction` (from), `wind_gusts`, `wind_u`, `wind_v` (motion components, as in the map, [conventions](../reference/conventions.md)), and `forecast_filled` `(lead_day, y, x)`. Attributes: `lead_day_definition`, `source` (endpoint, model, nodes, requests, weighted calls, fetch times), `fill_report`, `attribution` (CC BY 4.0), the map's `grid_*`.

**Lead day L** at a valid time on day D + L is the forecast available at 00 UTC of day D: API `_previous_day(L + 1)`.

## How it works

The map's `grid_*` attributes rebuild its `GridSpec`, and `build_params` gives the dates. The fetch reuses [mapbuilder.fetch](mapbuilder.fetch.md) (plan, cache, rate limiter, budget check) on a regular 0.1171875° lattice (GFS's grid there, probed live), [mapbuilder.build](mapbuilder.build.md)'s time resampling and interpolation (directions from components), and [mapbuilder.interp › fill_nearest](mapbuilder.interp.md#fill_nearest) (recorded in `forecast_filled` and `fill_report`). u and v come from speed and direction.

## Gotchas

- **No look-ahead.** `_previous_dayN` at valid time t comes from the run started about N × 24 h before t. For an hour h of day D + L that is D + L + h/24 − N days; N = L + 1 keeps it at or before D 00 UTC. The forecast is up to a day staler than the newest run, which also covers the hours a real run takes to be published.
- **Model.** `ecmwf_ifs` (the 9 km model of the maps) has no archived runs; `ecmwf_ifs025` has wind speed but no gusts. Only GFS gives speed, direction and gusts, so the forecast comes from a different model than the recorded weather. On the Erin map GFS gusts are ≈ 3 m/s lower than the ECMWF gusts even on calm days: part of the forecast error the planner sees is this model difference. [open-meteo › Forecast APIs](../reference/open-meteo.md#forecast-apis)
- **Waves and currents** have no archived forecasts (the marine API returns nulls for `_previous_dayN`). The planner keeps them as recorded weather + synthetic errors.
- The cache is the map builder's (`data/cache/open_meteo.sqlite`, next to the map's folder), so a second fetch costs nothing.

## Tests

`tests/test_forecasts.py`: lead day L = `_previous_day(L+1)`, u/v from direction, second fetch from the cache, dry run, model check, and `ArchivedForecast` reading the archive by lead day. The fake server answers the Previous Runs API ([testing › Fixtures](../reference/testing.md#fixtures-testsconftestpy)).

## Related

[mapbuilder.sources](mapbuilder.sources.md) · [planners.utils.forecast](../planners-utils/planners.utils.forecast.md) · [open-meteo](../reference/open-meteo.md) · [roadmap › Forecast layer](../guides/roadmap.md#forecast-layer)
