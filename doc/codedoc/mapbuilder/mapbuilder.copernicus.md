---
tags: [codedoc, mapbuilder, data-source]
source: src/simulator/mapbuilder/copernicus.py
---

# mapbuilder.copernicus

Part of [mapbuilder](mapbuilder.md).

## Purpose

The bulk provider (`--provider copernicus`). It downloads each dataset as **one bounding-box file** instead of point batches:

- weather from **ERA5** through the Copernicus Climate Data Store (CDS);
- waves and currents from **Copernicus Marine**.

There is no per-point quota, so large maps become practical. A 100 × 100 map of 20 km cells over 14 days is 3 downloads of about 350 MB; with [open-meteo](../reference/open-meteo.md) it would be 171,217 weighted calls. The files are converted to the same `RawField` as the Open-Meteo path ([mapbuilder.fetch › Fetching](mapbuilder.fetch.md#fetching)). Time resampling, interpolation, coastal fill and the saved dataset are therefore shared ([mapbuilder.build › How it works](mapbuilder.build.md#how-it-works)).

## Setup (once per machine)

```bash
uv pip install --python .venv -e ".[copernicus]"     # copernicusmarine + cdsapi
```

1. **CDS (ERA5):** create a free account at https://cds.climate.copernicus.eu, open the "ERA5 hourly data on single levels" download page and accept its licence. Then write `~/.cdsapirc`:
   ```
   url: https://cds.climate.copernicus.eu/api
   key: <personal access token from your CDS profile>
   ```
2. **Copernicus Marine:** create a free account at https://data.marine.copernicus.eu and run `copernicusmarine login` once; it stores the credentials in `~/.copernicusmarine/`.

Without credentials the build stops with a `CopernicusError` that says which step is missing.

## Public API

### Sources

`COPERNICUS_SOURCES = (ERA5_WEATHER, CMEMS_WAVES, CMEMS_CURRENTS)`. These are ordinary `Source` objects ([mapbuilder.sources › Source](mapbuilder.sources.md#source)) with the same output names, units and long names as the Open-Meteo variables.

| Source | Dataset | Grid, step | From | Variables → output |
|---|---|---|---|---|
| `ERA5_WEATHER` (`era5`) | CDS `reanalysis-era5-single-levels` | 0.25°, hourly | 1940-01-01, `lag_days=6` | `u10`, `v10` → `wind_speed`, `wind_direction`; `fg10` (`10m_wind_gust_since_previous_post_processing`) → `wind_gusts`; `msl` → `pressure_msl` (Pa → hPa); `tp` → `precipitation` (m → mm) |
| `CMEMS_WAVES` (`mfwam (cmems)`) | `cmems_mod_glo_wav_anfc_0.083deg_PT3H-i` (product `GLOBAL_ANALYSISFORECAST_WAV_001_027`) | 1/12°, 3-hourly | 2022-11-02 | `VHM0`, `VMDR`, `VTM10` → `wave_*`; `VHM0_SW1`, `VMDR_SW1`, `VTM01_SW1` → `swell_*` (primary swell) |
| `CMEMS_CURRENTS` (`smoc (cmems)`) | `cmems_mod_glo_phy_anfc_merged-uv_PT1H-i` (product `GLOBAL_ANALYSISFORECAST_PHY_001_024`) | 1/12°, hourly | 2020-11-01 | `utotal`, `vtotal` → `current_speed`, `current_direction` (flows **to**) |

These are the same Météo-France / Mercator wave and current models that the Open-Meteo marine API serves ([open-meteo › Endpoints and models in use](../reference/open-meteo.md#endpoints-and-models-in-use)). Weather differs: ERA5 at 0.25° replaces ECMWF IFS HRES at ~9 km, and ERA5 has **no `weather_code`**, so that variable is absent from Copernicus maps ([dataset-format › Wind and weather](../reference/dataset-format.md#wind-and-weather)).

### Functions

| Name | Meaning |
|---|---|
| `plan_downloads(grid, start, end, cache_dir) -> list[Download]` | one ERA5 file per calendar month, one waves file, one currents file. Nothing is downloaded |
| `summary(downloads)` | plan lines: files per source, how many are cached, estimated MB |
| `download(d, cds_client=None, cmems_subset=None, log=print) -> Path` | downloads into the cache unless the file exists; the clients can be injected (tests) |
| `to_raw(source, paths, start, end) -> RawField` | reads the files and returns hourly values at every native node |
| `source_meta(source, downloads, raw)` | the entry for the dataset's `sources` attribute (files, timestamps, notes) |
| `Download(source, service, request, path, est_mb)`, `.cached` | one planned file |
| `CopernicusError` | missing package or credentials, licence not accepted, service error |
| `ATTRIBUTION`, `LICENSE` | written to Copernicus maps |

## How it works

- **Box:** the grid's bbox ([mapbuilder.grid › GridSpec](mapbuilder.grid.md#gridspec)) padded by two native steps and snapped outward to the native grid (0.25° or 1/12°). Copernicus Marine also uses `coordinates_selection_method="outside"`, so every cell centre lies inside the triangulation.
- **ERA5 requests:** `product_type=reanalysis`, all 24 hours, `data_format=netcdf`, `download_format=unarchived`, `area=[N, W, S, E]`, one request per calendar month (CDS requests are a product of year × month × day). The CDS may still return a **zip** when variables have different step types (instantaneous vs accumulated). `_merge_zip` merges the parts into one file.
- **Copernicus Marine requests:** `copernicusmarine.subset` with the box and time range. Currents take depth 0–1 m (the surface level). Waves run to 00:00 of the day after `end`, so 22:00 and 23:00 lie between two 3-hourly values.
- **Cache:** `data/cache/copernicus/<prefix>_<sha1 of the request>.nc`. A file is written under a `partial_` name and renamed only when complete, so a failed download leaves nothing behind. A second build downloads nothing.
- **Conversion** (`to_raw`):
  - Dimensions are renamed (`valid_time`, `latitude`, `longitude` → `time`, `lat`, `lon`), and `depth`, `number` and `expver` are dropped.
  - The grid is flattened to native nodes.
  - Values are computed in float32 to keep large maps in memory.
  - Wind and current speed and direction come from the u/v components ([conventions › Directions](../reference/conventions.md#directions): wind *from*, current *to*).
- **Time:** ERA5 and the currents are already hourly. Waves are interpolated **linearly in time** from 3-hourly values; directions go through height-weighted vector components, never raw angles. Targets outside the downloaded times become NaN, never extrapolated (`_hourly`). ERA5 precipitation and gusts at time t cover the hour ending at t, which matches the Open-Meteo convention ([mapbuilder.build › Time step](mapbuilder.build.md#time-step)).
- **Land:** Copernicus Marine values are NaN on its land points; they are handled like Open-Meteo's null marine nodes (interpolation gives NaN, then `fill_nearest` fills water cells and reports it; [mapbuilder.interp › fill_nearest](mapbuilder.interp.md#fill_nearest)).

## Gotchas

- These facts were checked on 2026-11-13: the dataset IDs, variable names and time ranges against the Copernicus Marine catalogue (`copernicusmarine.describe`), and the ERA5 variable names and request options against the CDS request form. ERA5 then ended at 2026-11-07, hence `lag_days=6`.
- The `anfc` (analysis and forecast) products also contain **forecasts** for future dates. The builder still only allows past dates ([mapbuilder.build › check_dates](mapbuilder.build.md#check_dates)).
- `wave_period` is `VTM10` (energy period). Open-Meteo's `wave_period` may use another definition, so don't compare the two directly.
- The ERA5 wind is a reanalysis at 0.25° (~28 km), coarser than Open-Meteo's ~9 km IFS. Cells smaller than ~28 km get a resolution warning for weather.
- Maps crossing the antimeridian raise `ValueError` (the box would wrap).
- The attribution and licence differ from Open-Meteo ([dataset-format › Global attributes](../reference/dataset-format.md#global-attributes)); figures must credit Copernicus ([mapbuilder.preview](mapbuilder.preview.md) does so automatically).

## Tests

`tests/test_copernicus.py`, with a fake CDS client and a fake `subset` that write files in each service's layout:
- end-to-end values and unit conversions, the hourly wave ramp, and metadata;
- the request box covers the map;
- a second build downloads nothing;
- a zipped CDS response is merged;
- ERA5 requests are split at a month boundary;
- dry runs and coverage errors download nothing;
- missing credentials give a hint and leave no partial file;
- `_hourly` never extrapolates;
- CLI dry run.

See [testing](../reference/testing.md).

## Related

[mapbuilder.build](mapbuilder.build.md) · [mapbuilder.sources](mapbuilder.sources.md) · [open-meteo](../reference/open-meteo.md) · [dataset-format](../reference/dataset-format.md)
