---
tags: [codedoc, reference, dataset]
---

# Map dataset format

Back to [index](../README.md). Produced by [mapbuilder.build › build_map](../mapbuilder/mapbuilder.build.md#build_map) and read with [utils.maps › load_map](../utils/utils.maps.md). Format version **2** (`FORMAT_VERSION`).

Version history: **2** added the global `provider` attribute. Maps from the Copernicus provider ([mapbuilder.copernicus](../mapbuilder/mapbuilder.copernicus.md)) have no `weather_code`, and their attribution and licence differ. **1** is the original Open-Meteo layout; version 1 files have no `provider` attribute, so treat them as `open-meteo`.

This is the contract between the map builder and every later component ([architecture › Data flow between components](../guides/architecture.md#data-flow-between-components)). Change it deliberately: bump `FORMAT_VERSION` and update this note.

## File

One NetCDF4 file per map, written with h5netcdf, with float variables compressed (zlib). The default name is `data/maps/map_{lat:+.2f}_{lon:+.2f}_{cell}km_N{size}_{start}-{end}_{step}h.nc`, with `_copernicus` before `.nc` for Copernicus maps. A 30 × 30, 14-day, hourly map is about 14 MB.

```python
from simulator.utils.maps import load_map
ds = load_map("data/maps/map_+26.50_-91.00_5km_N30_20250301-20250314_1h.nc")
ds.wind_speed.isel(time=0)          # [y, x]
ds.land_mask.values                 # bool [y, x]
```

## Dimensions and coordinates

| Name | Dims | Units | Meaning |
|---|---|---|---|
| `time` | time | UTC | valid time; starts at `start` 00:00, spaced by `step_hours` |
| `y` | y | km | northing of the cell centre from the map centre (AEQD); row 0 = south |
| `x` | x | km | easting of the cell centre from the map centre (AEQD); column 0 = west |
| `lat` | y, x | degrees_north | cell-centre latitude |
| `lon` | y, x | degrees_east | cell-centre longitude |

Index order is always `[time, y, x]`; see [conventions › Array layout](conventions.md#array-layout).

## Land

| Name | Dims | Units | Meaning |
|---|---|---|---|
| `land_fraction` | y, x | 1 | share of the cell that is land (GLOBE 1 km, k × k sub-samples per cell; attribute `samples_per_cell`) |
| `land_mask` | y, x | bool | **impassable land**. Attribute `rule` = `land_fraction > <threshold>` |

How it's computed: [mapbuilder.landmask](../mapbuilder/mapbuilder.landmask.md).

## Wind and weather

Source: `ecmwf_ifs`. These are defined on **every** cell, land included.

| Name | Units | Meaning |
|---|---|---|
| `wind_speed` | m s-1 | wind speed at 10 m |
| `wind_direction` | degree | direction the wind comes **from**, clockwise from north |
| `wind_u`, `wind_v` | m s-1 | east / north components of the air motion (derived) |
| `wind_gusts` | m s-1 | gusts at 10 m |
| `pressure_msl` | hPa | mean sea-level pressure |
| `precipitation` | mm | total over the preceding step (the first step covers only 1 h when `step_hours > 1`) |
| `weather_code` | 1 | WMO weather interpretation code, taken from the nearest node (0 = clear … 95–99 = thunderstorm). **Open-Meteo maps only**: ERA5 has no such variable, so Copernicus maps omit it |

With the Copernicus provider the weather comes from ERA5 (0.25°): `source_model` is `era5`, and `wind_gusts` is the maximum over the preceding hour ([mapbuilder.copernicus › Sources](../mapbuilder/mapbuilder.copernicus.md#sources)).

## Waves, swell, currents

Sources: `meteofrance_wave`, `meteofrance_currents`. Values are **NaN on land cells**.

| Name | Units | Meaning |
|---|---|---|
| `wave_height` | m | significant wave height of the total sea |
| `wave_direction` | degree | mean direction waves come **from** |
| `wave_period` | s | mean wave period |
| `swell_height` | m | significant swell height |
| `swell_direction` | degree | mean direction the swell comes **from** |
| `swell_period` | s | mean swell period |
| `current_speed` | m s-1 | surface current speed |
| `current_direction` | degree | direction the current flows **to** |
| `current_u`, `current_v` | m s-1 | east / north current components (derived) |

## Fill masks

| Name | Dims | Meaning |
|---|---|---|
| `weather_filled`, `waves_filled`, `currents_filled` | y, x | bool: cell had at least one value filled from the nearest valid cell ([mapbuilder.interp › fill_nearest](../mapbuilder/mapbuilder.interp.md#fill_nearest)) |

## Per-variable attributes

| Attribute | On | Meaning |
|---|---|---|
| `units`, `long_name` | all | CF-style |
| `source_model`, `api_variable` | data variables | provenance |
| `interpolation` | data variables | `linear (Delaunay barycentric)…`, `vector components weighted by <magnitude>`, or `nearest source node` |
| `direction_convention` | directions | `direction the flow comes from` / `goes to` |
| `over_land` | marine | `NaN (undefined)` |
| `filled_cells`, `filled_cell_steps` | data variables | fill counts |
| `derived_from` | u/v | the speed and direction they come from |

## Global attributes

| Attribute | Content |
|---|---|
| `title`, `format_version`, `Conventions` | `formal-sailor map`, `3`, `CF-1.10` (3: maps can be rectangular, `grid_size_y`; a version-2 map reads the same) |
| `provider` | `open-meteo` or `copernicus` ([mapbuilder.build › build_map](../mapbuilder/mapbuilder.build.md#build_map)) |
| `build_params` | JSON: start, end, lat, lon, cell_km, size, step_hours, land_threshold |
| `time_step_hours` | int |
| `built_at` | UTC ISO time the dataset was assembled |
| `sources` | JSON per group (`weather`/`waves`/`currents`): endpoint, model, description, native_resolution_km, available_from, lattice_nodes_requested, native_nodes_used, requests, weighted_calls, `raw_fetched_at`, notes |
| `fill_report` | JSON per variable: `cells`, `cell_steps`, `unfillable_cell_steps` |
| `land_mask_source` | GLOBE via global-land-mask |
| `uv_convention` | u/v are geographic east/north components of the motion |
| `attribution`, `license` | Open-Meteo, CC BY 4.0 ([open-meteo › Attribution](open-meteo.md#attribution)); for Copernicus maps the C3S/ERA5 and Copernicus Marine credits and licences ([mapbuilder.copernicus › Functions](../mapbuilder/mapbuilder.copernicus.md#functions)) |
| `grid_projection`, `grid_crs_proj4`, `grid_crs_wkt` | projection |
| `grid_centre_lat`, `grid_centre_lon`, `grid_cell_km`, `grid_size`, `grid_extent_km`, `grid_index_convention`, and on a rectangular map `grid_size_y`, `grid_extent_y_km` (`grid_size` is then the columns, x) | grid geometry ([mapbuilder.grid › GridSpec](../mapbuilder/mapbuilder.grid.md#gridspec)) |

JSON attributes are strings: `json.loads(ds.attrs["fill_report"])`.

## Room for later components

- **Forecast layer:** a sibling file `<map>_forecasts.nc` with the same `time`, `y`, `x` and grid attributes and a `lead_day` dimension: `wind_speed`, `wind_direction`, `wind_gusts`, `wind_u`, `wind_v` `[lead_day, time, y, x]` ([mapbuilder.forecasts › The archive file](../mapbuilder/mapbuilder.forecasts.md#the-archive-file)). The ECMWF archive `<map>_forecasts_ecmwf.nc` adds `wave_height`, `wave_direction` and optionally the four current variables ([mapbuilder.ecmwf_forecasts](../mapbuilder/mapbuilder.ecmwf_forecasts.md#the-archive-file)). The map file itself is unchanged (no `FORMAT_VERSION` bump).
- **Storm cells:** can be derived on load from `wind_speed`, `wind_gusts` and `wave_height`; there is no need to store them unless thresholds are fixed. See [roadmap › Storm cells](../guides/roadmap.md#storm-cells).
