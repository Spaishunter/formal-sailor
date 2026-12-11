---
tags: [codedoc, mapbuilder, forecast]
source: src/simulator/mapbuilder/ecmwf_forecasts.py
---

# mapbuilder.ecmwf_forecasts

Part of [mapbuilder](mapbuilder.md); read by [planners.utils.forecast](../planners-utils/planners.utils.forecast.md) (`ArchivedForecast`). The second source of the [forecast layer](mapbuilder.forecasts.md), next to the Open-Meteo wind archive.

## Purpose

Download, for an existing map's box and dates, the real **ECMWF IFS forecasts of wind, gusts and waves** (and optionally surface currents) from the public ECMWF Open Data archive, and write them in the same `(lead_day, time, y, x)` layout as [mapbuilder.forecasts](mapbuilder.forecasts.md#the-archive-file). The planner then plans on real wave forecasts too. The Open-Meteo archive has wind only, lead days 0..3 and a call quota; this one has no quota and reaches 7 days or more.

## Public API

| Name | Meaning |
|---|---|
| `build_ecmwf_forecasts(map_path, *, max_lead_day=7, out=None, cache_dir=None, session=None, fetch=fetch_fields, workers=8, dry_run=False, currents=False, log=print)` | download (8 threads), interpolate, fill and save the archive (default `<map>_forecasts_ecmwf.nc`); returns the dataset, None for `dry_run`. `fetch` is injectable (tests) |
| `fetch_fields(session, run, stream, step, params)` | global `[721, 1440]` fields of `params` from one archived file: the JSON-lines `.index`, then one HTTP Range request per field; a param missing from the index is left out |
| `fetch_run(session, run, steps, rows, cols, cache, fetch=..., workers=8)` | one run on the node box: `u10`, `v10`, `gust`, `cur_u`, `cur_v`, `swh`, `mwd` `[steps, rows, cols]` and `lsm`; cached as one npz per run |
| `run_to_hours(raw, steps, hours)` | the run's fields at `hours` after its start (linear in time; wave direction through height-weighted components; currents NaN where `lsm` > 0.5) |
| `decode_grib(data)` | one GRIB2 message to `[721, 1440]`, NaN where the bitmap says missing (needs `eccodes`) |
| `available_steps(max_step)`, `node_box(grid)`, `node_latlon(rows, cols)`, `default_path(map_path)` | helpers |
| `BASE_URL`, `FIRST_RUN` (2023-01-18), `RUN_HOUR` (12), `PARAMS`, `FIELDS`, `CURRENT_FIELDS`, `DEFAULT_MAX_LEAD_DAY` (7), `ATTRIBUTION` | constants |

CLI: `sailor-map forecasts MAP --provider ecmwf [--max-lead-day 7] [--with-currents] [--out F] [--cache DIR] [--dry-run]` ([mapbuilder.cli](mapbuilder.cli.md#sailor-map-forecasts-map)). Needs the optional extra `.[ecmwf]` (`eccodes`, whose wheel bundles the library).

### The archive file

As [mapbuilder.forecasts › The archive file](mapbuilder.forecasts.md#the-archive-file), with more variables: `wind_speed`, `wind_direction` (from), `wind_gusts`, `wind_u`, `wind_v`, `wave_height`, `wave_direction` (from), with `currents` also `current_u`, `current_v`, `current_speed`, `current_direction` (to); `forecast_filled`. Attributes: `lead_day_definition`, `source` (provider, URL, params, runs, steps, node box, what is not archived, fetch time), `fill_report`, `attribution` (ECMWF, CC BY 4.0), the map's `grid_*`.

**Lead day L** at hour h of day D + L is the **12 UTC run of day D − 1** at step 12 + 24 L + h: the newest run published by the issue time, 00 UTC of day D.

## How it works

1. One run per map day (12 UTC of the day before), steps 0 … 12 + 24 (max_lead_day + 1) h: every 3 h to 144 h, then every 6 h (59 steps for 7 lead days).
2. Per run and step, two files (`oper`, `wave`); per file the index and one Range request per field (~1 MB each, global). Only the box of 0.25° nodes around the map's bbox (plus 2 nodes) is kept, and each run is cached as `data/cache/ecmwf_open_data/<run>_s<last step>_r<rows>_c<cols>.npz`: a second build downloads nothing.
3. Per lead day, the map hours of day D + L are interpolated in time from the run's steps, then in space onto the cells ([mapbuilder.interp](mapbuilder.interp.md)): scalars and vector components, never raw angles ([conventions › Directions](../reference/conventions.md#directions)).
4. Holes are filled with `fill_nearest`, wind over every cell, waves and currents over the map's water cells only, and recorded in `forecast_filled` and `fill_report`. Cells near the coast, where the ECMWF wave grid is land, are the usual holes.

## Gotchas

- **The source.** The archive is mirrored in `s3://ecmwf-forecasts` (AWS, `eu-central-1`) and `gs://ecmwf-open-data` (Google). AWS answered our bursts with HTTP 503 "SlowDown" within a dozen requests; Google served the same files without throttling, so `BASE_URL` is Google's. Checked live on 2026-12-06: runs from 2023-01-18, 00 and 12 UTC to 360 h, global 0.25° grid with the first longitude at 180° (column i is longitude 180 + 0.25 i, wrapped) and latitude 90 to −90.
- **No look-ahead.** The 00 UTC run of day D is published hours after 00 UTC, when the planner already replans, so the forecast issued on day D is the 12 UTC run of the day before.
- **Gusts change meaning with the step.** The archive stores the maximum 10 m gust since the previous output step, as `10fg` at steps 0..90 (the last 1 h, like the map's ERA5 `fg10`) and from 150 (the last 6 h), as `10fg3` at steps 93..144 (the last 3 h); the same in 2025 and 2026 runs. Both feed one `gust` field, interpolated like the rest. From lead day 3, 06 UTC on, the gusts are a 3 h and then a 6 h maximum and lean high.
- **Currents are a different quantity.** The maps' currents are Copernicus SMOC `utotal` (ocean current + tides + Stokes drift), the IFS `sve`/`svn` the ocean model's current alone, about 0 over land with no bitmap (masked with `lsm`). On the Atlantic → Med map in the storm of 24 Jan 2026, the 12 h forecast had a mean east component of −0.03 m/s where the map has 0.22 m/s (correlation 0.3), while wind, gusts and wave height matched at 0.98–0.99. So currents are opt-in (`currents=True`) and stay synthetic by default.
- **Not archived:** the wave period (the maps carry VTM10, Tm−1,0, which the open set lacks; `mwp` is Tm01, a lower period) and the swell (no separate swell fields in the open set). The planner takes them from the synthetic fallback.
- Different model from the Open-Meteo archive (GFS), and the same family as the maps' ERA5 weather, so the forecast error is not partly a model difference.

## Tests

`tests/test_ecmwf_forecasts.py` on a fake archive (no network, no GRIB): `test_available_steps_follow_the_archive`, `test_lead_day_L_is_the_run_of_the_day_before_at_step_12_plus_24L` (both gust names, wind direction, waves, no currents by default), `test_currents_opt_in_masked_on_ecmwf_land_and_cached`, `test_archived_forecaster_uses_the_ecmwf_waves`, `test_dry_run_fetches_nothing`. See [testing](../reference/testing.md).

## Related

[mapbuilder.forecasts](mapbuilder.forecasts.md) (the Open-Meteo wind archive, the file layout), [planners.utils.forecast](../planners-utils/planners.utils.forecast.md) (`ArchivedForecast` uses every variable it finds), [mapbuilder.copernicus](mapbuilder.copernicus.md) (the maps' weather), [roadmap › Forecast layer](../guides/roadmap.md#forecast-layer).
