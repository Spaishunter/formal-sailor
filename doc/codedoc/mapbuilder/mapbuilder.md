---
tags: [codedoc, mapbuilder, component]
source: src/simulator/mapbuilder/
---

# Map builder

Back to [index](../README.md) · see also [architecture](../guides/architecture.md).

## Purpose

Takes a date range, a centre coordinate, a cell size and a map size N, and produces one self-contained dataset: an N × N grid of square cells with a land/water mask and time series of wind, weather, waves, swell and ocean currents. The field reference is in [dataset-format](../reference/dataset-format.md).

Entry points:
- Python: `build_map(...)` in [mapbuilder.build](mapbuilder.build.md); read a map with `load_map(path)` from [utils.maps](../utils/utils.maps.md)
- CLI: `sailor-map build | preview | animate` in [mapbuilder.cli](mapbuilder.cli.md)

Two providers deliver the data: **open-meteo** (default; point API with a call budget, [open-meteo](../reference/open-meteo.md)) and **copernicus** (bulk bounding-box downloads from ERA5 and Copernicus Marine with no per-point quota, for large maps; [mapbuilder.copernicus](mapbuilder.copernicus.md)). Both feed the same interpolation, fill and output steps.

## Pipeline

```mermaid
flowchart TD
    A[check_dates] --> B[GridSpec]
    B --> C[land_fraction / land_mask]
    B --> D[plan_source per Source]
    D --> E[mark_cached + print plan]
    E -->|dry_run| X((stop))
    E --> F[fetch_source]
    F --> G[_resample_time]
    G --> H[Interpolator: scalar / direction / categorical]
    H --> I[NaN on land for marine sources]
    I --> J[fill_nearest + fill report]
    C --> I
    J --> K[_assemble → save_map]
```

| Step | Function | Note |
|---|---|---|
| Validate dates against each source's coverage | `check_dates` | [mapbuilder.build › check_dates](mapbuilder.build.md#check_dates) |
| Projection and cell centres | `GridSpec` | [mapbuilder.grid](mapbuilder.grid.md) |
| Land fraction and mask | `land_fraction`, `land_mask` | [mapbuilder.landmask](mapbuilder.landmask.md) |
| Native-grid lattice, batches, call weights | `plan_source` | [mapbuilder.fetch › Planning](mapbuilder.fetch.md#planning) |
| Cached, paced HTTP requests | `fetch_source`, `RateLimiter` | [mapbuilder.fetch › Fetching](mapbuilder.fetch.md#fetching) |
| Time step (sample / accumulate) | `_resample_time` | [mapbuilder.build › Time step](mapbuilder.build.md#time-step) |
| Interpolation onto cell centres | `Interpolator` | [mapbuilder.interp](mapbuilder.interp.md) |
| Fill coastal gaps, report them | `fill_nearest` | [mapbuilder.interp › fill_nearest](mapbuilder.interp.md#fill_nearest) |
| Write NetCDF | `_assemble`, `save_map` | [mapbuilder.build › Assembly](mapbuilder.build.md#assembly), [dataset-format](../reference/dataset-format.md) |

## Module dependency graph

```mermaid
flowchart LR
    cli --> build
    cli --> preview
    build --> grid
    build --> landmask
    build --> fetch
    build --> interp
    build --> sources
    fetch --> grid
    fetch --> sources
    landmask --> grid
```

`grid`, `sources` and `interp` don't depend on the network or on each other, so they can be reused by later components (for example, an MDP that needs `GridSpec.project`).

## Extending

- **New data source:** add a `Source` to [mapbuilder.sources](mapbuilder.sources.md).
- **New bulk provider:** follow [mapbuilder.copernicus](mapbuilder.copernicus.md): produce a `RawField` per source and add the provider to `PROVIDERS` in [mapbuilder.build](mapbuilder.build.md).
- **Forecast layer:** [mapbuilder.forecasts](mapbuilder.forecasts.md) (`sailor-map forecasts`) fetches archived wind forecasts for an existing map into a sibling file with a `lead_day` dimension; [mapbuilder.ecmwf_forecasts](mapbuilder.ecmwf_forecasts.md) (`--provider ecmwf`) the ECMWF wind, gust and wave forecasts (optionally currents) from ECMWF Open Data, no quota. See [roadmap › Forecast layer](../guides/roadmap.md#forecast-layer).
- **New output variable from an existing model:** add a `Variable` to that source. [mapbuilder.build › Assembly](mapbuilder.build.md#assembly) picks it up automatically. Directions also need `magnitude` and `convention`.
- **Bump `FORMAT_VERSION`** in [mapbuilder.build](mapbuilder.build.md) whenever the dataset layout changes incompatibly, and update [dataset-format](../reference/dataset-format.md).
