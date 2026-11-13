---
tags: [codedoc, architecture]
---

# Architecture

Back to [[index]].

## Repository layout

```
pyproject.toml          package metadata, dependencies, `sailor-map` entry point, pytest config
src/simulator/          the Python package (import name `simulator`)
  mapbuilder/           component 1: map builder → [[mapbuilder]]
  main.py               placeholder for the simulator entry point (empty)
tests/                  pytest suite, network mocked → [[testing]]
doc/codedoc/            these notes (Obsidian vault)
doc/reports/            course reports
scripts/                helper scripts (empty so far)
data/                   gitignored: built maps (data/maps/) and the HTTP cache (data/cache/)
```

## Data flow between components

```mermaid
flowchart LR
    OM[(Open-Meteo APIs)] -->|cached HTTP| MB[map builder]
    GLOBE[(GLOBE land mask)] --> MB
    MB -->|one NetCDF per map| DS[(map dataset)]
    DS --> SIM[simulator: boat, damage, checkpoints]
    DS -. planned .-> FC[forecast layer]
    DS -. planned .-> ST[storm cells]
    SIM --> MDP[MDP abstraction + safe policy]
```

The **map dataset** is the contract between the map builder and everything after it. Its format is documented in [[dataset-format]], and every component reads it with `load_map` ([[mapbuilder.build#load_map]]). The planned components only read the dataset, so they don't depend on Open-Meteo or the network.

## Design decisions

| Decision | Choice | Why |
|---|---|---|
| Storage | one NetCDF4 file per map, written with xarray and h5netcdf | self-contained, loads with one call, attributes carry units and metadata, room for an extra `lead_time` dimension later |
| Grid | local azimuthal equidistant projection ([[mapbuilder.grid]]) | cells exactly square in km; one cell is one MDP state |
| Land mask | GLOBE 1 km via `global-land-mask`, sub-sampled per cell ([[mapbuilder.landmask]]) | small dependency, resolves small islands; the data is static |
| HTTP client | `requests` + `requests-cache` + urllib3 `Retry`, JSON responses ([[mapbuilder.fetch]]) | readable cache, simple mocking in tests, retries on 429 with `Retry-After` |
| Fetch strategy | sample each model's native grid, then interpolate ([[mapbuilder.interp]]) | never one request per cell; the call count doesn't depend on the cell size |
| Source definitions | a registry of `Source` objects ([[mapbuilder.sources]]) | a new data source is one new entry; the pipeline loops over `SOURCES` |
| Frameworks | none (no ROS or Gazebo) | course scope; plain numpy, scipy and xarray |

## Dependencies

Runtime: numpy, scipy, xarray, h5netcdf, h5py, pyproj, requests, requests-cache, global-land-mask (pinned to 1.0.0), matplotlib. Dev: pytest, responses. All are declared in `pyproject.toml`.
