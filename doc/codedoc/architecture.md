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
  engine/               simulator engine: environment, vessels, simulation loop → [[engine]]
  viewer/               interactive viewer and `sailor-sim` command → [[viewer.app]]
  planner/              MDP abstraction, synthesis, monitor, evaluation, `sailor-plan` → [[planner]]
  rhplan/               receding-horizon planner (updated proposal), `sailor-rhplan` → [[rhplan]]
tests/                  pytest suite, network mocked → [[testing]]
doc/codedoc/            these notes (Obsidian vault)
doc/reports/            course reports
scenarios/              mission scenarios for the planner (JSON) → [[planner.scenario]]
results/                planner results: report.md, figures, summary.json (models and plans are gitignored)
scripts/                run_demo.sh (synthetic demo), build_florida_2025.sh (real map, monthly)
data/                   gitignored: built maps (data/maps/) and the HTTP cache (data/cache/)
```

## Data flow between components

```mermaid
flowchart LR
    OM[(Open-Meteo APIs)] -->|cached HTTP, point batches| MB[map builder]
    COP[(ERA5 CDS + Copernicus Marine)] -->|bulk box files, cached| MB
    GLOBE[(GLOBE land mask)] --> MB
    MB -->|one NetCDF per map| DS[(map dataset)]
    DS --> SIM[engine: vessel, damage, simulation loop]
    SIM --> VIEW[viewer: manual control]
    DS -. planned .-> FC[forecast layer]
    DS -. planned .-> ST[storm cells]
    SIM --> MDP[planner: MDP abstraction, synthesis, monitor, evaluation]
    DS --> MDP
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
| Large maps | second provider downloading bounding boxes from ERA5 and Copernicus Marine ([[mapbuilder.copernicus]]) | Open-Meteo's per-point quota makes maps of thousands of km impractical; both providers produce the same `RawField`, so the rest of the pipeline is shared |
| Source definitions | a registry of `Source` objects ([[mapbuilder.sources]]) | a new data source is one new entry; the pipeline loops over `SOURCES` |
| Frameworks | none (no ROS or Gazebo) | course scope; plain numpy, scipy and xarray |
| Vessel interface | a vessel outputs only heading + speed through water; the engine adds the current ([[engine]]) | vessels stay swappable; current moves every vessel alike |
| Vessel variants | control mixin + class attributes ([[engine.vessel]]) | steering (heading vs rudder) and hull/damage parameters vary independently |
| Viewer | matplotlib `FuncAnimation`, key bindings from `ControlSpec` ([[viewer.app]]) | no extra GUI dependency; any vessel works without viewer changes |
| MDP estimation | vectorised copy of the engine physics ([[planner.batch]]), tested against `Simulation` | millions of one-step runs in minutes instead of days |
| Runtime monitor | built into the policy as a shield ([[planner.solve]]) | the computed probabilities are those of the controller that runs |

## Dependencies

Runtime: numpy, scipy, xarray, h5netcdf, h5py, pyproj, requests, requests-cache, global-land-mask (pinned to 1.0.0), matplotlib. Dev: pytest, responses. Optional `copernicus` extra: copernicusmarine, cdsapi ([[mapbuilder.copernicus]]). All are declared in `pyproject.toml`.
