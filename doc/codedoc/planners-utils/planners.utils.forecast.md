---
tags: [codedoc, planners-utils]
source: src/planners/utils/forecast.py
---

# planners.utils.forecast

Part of [planners.utils](planners.utils.md).

## Purpose

What a planner or policy may see at decision time: a forecast issued at a given hour, as an hourly dataset on the map's grid with the map's variables, valid from the issue time on. The simulator replays the recorded weather (level c) or the stitched forecasts (level b).

## Public API

| Name | Meaning |
|---|---|
| `Forecaster.issue(when, hours)` | dataset of `hours + 1` steps from `when` (fewer at the end of the map); attrs `forecast_issue`, `forecast_kind` |
| `PerfectForecast(truth)` | the recorded weather |
| `SyntheticForecast(truth, spec)` | recorded weather + errors that grow with lead time ([ForecastSpec](#forecastspec)) |
| `ArchivedForecast(truth, archive, fallback)` | archived runs from a dataset with dims `(lead_day, time, y, x)`; missing variables, hours or lead days come from `fallback` |
| `make_forecaster(truth, spec)` | by `spec.kind` |
| `forecast_truth(fc, issues, replan_h)` | level (b) map: hours [issue, issue + replan_h) are the forecast issued at `issue` |

### ForecastSpec

The `forecast` field of a receding-horizon scenario ([rhplan.base.config](../rhplan/rhplan.base.config.md)); `ForecastSpec.from_dict`, `to_dict`.

| Field | Default | Meaning |
|---|---|---|
| `kind` | `synthetic` | `perfect`, `synthetic` or `archive` (below) |
| `seed` | 0 | forecasts are seeded by (seed, issue time) |
| `wind_speed_sd` | (0.05, 0.05) | log-factor sd at lead 0 and its growth per lead day |
| `wind_dir_sd_deg` | (5, 5) | rotation of the wind vector, degrees |
| `wave_sd` | (0.05, 0.05) | log-factor on wave and swell heights |
| `current_sd_mps` | (0.03, 0.03) | additive, each component |
| `timing_sd_h_per_day` | 2 | storm timing error per lead day |
| `corr_h` | 12 | correlation time of the errors along lead time |
| `spatial` | 0.5 | weight of a linear gradient across the map |
| `archive` | "" | path of the archived-forecast dataset (`kind = archive`) |

## How it works

- **Synthetic errors.** Per issue time and per error field (one random stream each, seeded by `seed`, the issue hour and the field: storm timing, wind speed, wind direction, waves, current u, current v), each error is a field sd(L) · (z0(L) + g · (z1(L) X + z2(L) Y)) over lead time L, with X, Y ∈ [−1, 1] across the map, z an AR(1) process with correlation time `corr_h`, and sd(L) = a + b · L / 24 h. Wind: the (u, v) vector is scaled by exp(e) and rotated; gusts and speed are scaled the same; `wind_direction` is recomputed from the vector. Waves and swell: heights scaled by exp(e). Currents: additive.
- **Storm timing.** The forecast valid at lead L shows the truth at L + ε L / 24 h (ε ~ N(0, `timing_sd_h_per_day`)): storms arrive early or late, more so at long leads.
- **Directions** are never interpolated as angles ([conventions › Directions](../reference/conventions.md#directions)): wind from (u, v), waves and swell from height-weighted components.
- NaN marine values (land, missing data) stay NaN where the truth has them.
- **Archive** (`sailor-map forecasts`, [mapbuilder.forecasts](../mapbuilder/mapbuilder.forecasts.md)): `var[lead_day, time, y, x]` at a valid time on day D + L is the forecast available at 00 UTC of day D (API `_previous_day(L + 1)`, no look-ahead). The forecast issued on day k uses lead day j for valid day k + j. Every variable the archive holds replaces the synthetic one; the rest, and any NaN, come from the synthetic fallback. The Open-Meteo archive holds wind only (GFS); the ECMWF one ([mapbuilder.ecmwf_forecasts](../mapbuilder/mapbuilder.ecmwf_forecasts.md)) wind, gusts and wave height and direction, optionally currents, so wave period, swell and (by default) currents stay synthetic. Use it with `"forecast": {"kind": "archive", "archive": "<map>_forecasts.nc"}` in the scenario (e.g. `data/scenarios/rh_virgin_islands_erin_gfs.json`).

## Gotchas

- The same issue time always gives the same forecast. That is what lets every mission replanning on that day share one window MDP ([rhplan.base.planner › ModelStore](../rhplan/rhplan.base.planner.md#modelstore)).
- A shorter forecast is the first part of a longer one issued at the same time, because every error field has its own random stream. `forecast_truth` cuts 24 h from each day's forecast while the planner plans on the whole window, so level (b) replays exactly the forecast the planner saw. With one shared stream (before), the length of the wind-speed draw shifted every later field: on the synthetic demo, wind direction differed by 8.8° on average (up to 47°), currents by 0.08 m/s and waves by 0.09 m between the two, about as much as the forecast error itself, and level (b) lost a mission and sailed 14 h slower on average. Changing the draws changes `SYNTHETIC_DRAWS`, which is part of the model cache key.
- Issue times must be time steps of the map.
- The default error sizes are not calibrated ([rhplan.base.config › Gotchas](../rhplan/rhplan.base.config.md#gotchas)).

## Tests

`test_archived_forecaster_uses_the_archive_by_lead_day` (in `tests/test_forecasts.py`), `test_perfect_forecast_is_the_truth`, `test_synthetic_forecast_errors_grow_and_are_reproducible`, `test_forecast_truth_stitches_each_days_forecast`, `test_level_b_weather_is_the_forecast_the_planner_saw`. See [testing](../reference/testing.md).

## Related

[rhplan.base.abstraction](../rhplan/rhplan.base.abstraction.md) · [rhplan.base.config](../rhplan/rhplan.base.config.md) · [rhplan.pipeline](../rhplan/rhplan.pipeline.md)
