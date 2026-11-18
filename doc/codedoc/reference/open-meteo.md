---
tags: [codedoc, reference, data-source]
---

# Open-Meteo

Back to [index](../README.md). Used through [mapbuilder.sources](../mapbuilder/mapbuilder.sources.md) and [mapbuilder.fetch](../mapbuilder/mapbuilder.fetch.md).

The facts on this page were verified against the official docs and the live API on 2026-11-13. Re-verify them before changing behaviour; don't rely on memory.

## Endpoints and models in use

| Group | Endpoint | Model | Native grid | Time step | Available from |
|---|---|---|---|---|---|
| wind, weather | `archive-api.open-meteo.com/v1/archive` | `ecmwf_ifs` (ECMWF IFS HRES) | ~9 km, O1280 reduced Gaussian | hourly | 2017 |
| waves, swell | `marine-api.open-meteo.com/v1/marine` | `meteofrance_wave` (MFWAM) | 1/12° (~9 km) | 3-hourly; served hourly | Oct 2021 |
| currents | `marine-api.open-meteo.com/v1/marine` | `meteofrance_currents` (SMOC) | 1/12° (~9 km) | hourly | Jan 2022 |

Other marine models: ECMWF WAM 9 km hourly (from Nov 2025), ECMWF WAM 0.25° (from Mar 2024), and GFS Wave (from Jun 2024). ERA5-Ocean goes back to 1940 but is only 0.5°. The project uses dates from **2025 onward**.

## Limits (free, non-commercial)

- 600 calls/min, 5,000/hour, 10,000/day, 300,000/month, per IP.
- A call is weighted: `locations × days/14 × variables/10`. We floor each factor at 1 (`request_weight` in [mapbuilder.fetch › Weights](../mapbuilder/mapbuilder.fetch.md#weights)).
- `DEFAULT_BUDGET` uses half of each limit.
- A real build of a 30 × 30 map with 5 km cells over 14 days took 15 requests, cost 1,336 weighted calls, and ran in about 4 minutes. A second build made 0 calls.

## Quirks

These were found by probing the live API:

- **`cell_selection`:** the archive default (`land`) moves sea points onto land nodes, and the marine option `sea` moves land points onto sea nodes. Both create duplicate nodes. We use `nearest`, so each lattice point is its own node. Marine nodes that the model treats as land come back as `null`.
- **Out-of-coverage dates on the marine API return HTTP 200 with all-null values**, not an error. The archive API returns HTTP 400 with a `reason` field. That's why coverage is checked locally ([mapbuilder.build › check_dates](../mapbuilder/mapbuilder.build.md#check_dates)) and an all-null variable raises `CoverageError`.
- **Future dates on the marine API return forecasts.** The builder only allows end dates up to yesterday (UTC).
- `wind_speed_unit=ms` also sets the unit of `ocean_current_velocity`. There is no separate velocity unit parameter.
- The **marine models' land masks are coarse** (~9 km). Along coasts, many water cells in our mask have no wave or current data and are filled ([mapbuilder.interp › fill_nearest](../mapbuilder/mapbuilder.interp.md#fill_nearest)). In a 3 km Florida test map, 122 of about 194 water cells needed filling for waves.
- **Multi-location requests:** comma-separated `latitude`/`longitude` values. The response is a JSON list in request order (a single object for one location). Each element carries the coordinates of the native node actually used.
- Open-Meteo states that the ~8 km current models are **not suitable for coastal navigation**.

## Forecast APIs

These are for the planned [roadmap › Forecast layer](../guides/roadmap.md#forecast-layer):

| API | Endpoint | What | From |
|---|---|---|---|
| Previous Runs | `previous-runs-api.open-meteo.com/v1/forecast` | weather variables as forecast N days earlier: `<var>_previous_day1` … `_previous_day7` | Jan 2024 (most models); GFS from 2021, JMA from 2018 |
| Historical Forecast | `historical-forecast-api.open-meteo.com/v1/forecast` | the first hours of each run, stitched into one continuous series | ~2022 |
| Single Runs | `run=` parameter | full horizon of one run | ECMWF IFS from Mar 2024 |

Previous Runs, probed live on 2026-11-16 at 18.4 N, −64.57 for 2025-08-16 (used by [mapbuilder.forecasts](../mapbuilder/mapbuilder.forecasts.md)):

| Model | `_previous_dayN` |
|---|---|
| `ecmwf_ifs` (archive model of the maps) | all null |
| `ecmwf_ifs025` | wind speed yes, gusts null |
| `gfs_seamless`, `gfs_global` | wind speed, direction, gusts; regular 360/3072° (0.1171875°) grid there |
| `best_match` | previous days come from ICON, not the model of the current value |
| marine API, `meteofrance_wave` / `meteofrance_currents`: `wave_height_previous_day1`, `ocean_current_velocity_previous_day1` | 200 with all nulls: **no archived wave or current forecasts** |

`_previous_dayN` at valid time t is the run started about N × 24 h before t; the archive stores lead day L = `_previous_day(L + 1)` to avoid look-ahead ([mapbuilder.forecasts › Gotchas](../mapbuilder/mapbuilder.forecasts.md#gotchas)).

## Attribution

All data is licensed under **CC BY 4.0**. Every dataset carries `sources.ATTRIBUTION` in its `attribution` attribute, and previews print it. Reports and slides that show the data must credit Open-Meteo.com.

## Related

[mapbuilder.sources](../mapbuilder/mapbuilder.sources.md) · [mapbuilder.fetch](../mapbuilder/mapbuilder.fetch.md) · [dataset-format](dataset-format.md) · [roadmap](../guides/roadmap.md)
