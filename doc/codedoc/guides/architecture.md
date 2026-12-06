---
tags: [codedoc, architecture]
---

# Architecture

Back to [index](../README.md).

## Repository layout

```
pyproject.toml          package metadata, dependencies, entry points, pytest config
src/simulator/          the simulator (import name `simulator`)
  mapbuilder/           component 1: map builder, `sailor-map`
  engine/               environment, vessels, simulation loop, batch copies of the physics
  mapgen/               map generators without network: synthetic maps, testmaps/ (one module per map, `eval-maps`), paths/ (expected best paths)
  viewer/               interactive viewer and `sailor-sim` command
  utils/                helpers shared by the simulator and the planners: angles, maps, statistics, process pools, JSON, figures
  evaluation/           policy evaluation against baselines over maps x seeds, PDF report, `eval-policy`
src/planners/           the planners (import name `planners`), built on the simulator
  planner/              MDP abstraction, synthesis, monitor, evaluation, `sailor-plan`
  rhplan/               receding-horizon planner (updated proposal), `sailor-rhplan`
    base/               the planner over the reachable states: window MDP, synthesis, policy, mission loop
    extensions/         coarse states, exact LP, Pareto sweep, BRUE, benchmarks
  baselines/            Policy (parent of every policy) and the baseline policies; shared by both planners
  utils/                reusable parts of the planners: forecasts, geometry over the water cells
tests/                  pytest suite, network mocked
doc/codedoc/            these notes (plain Markdown, one sub folder per package)
doc/reports/            course reports
scripts/                run_demo.sh (synthetic demo), build_florida_2025.sh (real map, monthly), damage_sweep.py (damage-model sensitivity on the test maps)
data/                   gitignored except scenarios/
  scenarios/            mission scenarios for the planners (JSON) and evaluation configs (YAML), tracked
  maps/                 built maps
  cache/                the HTTP cache
  results/              local only: planner results (report.md, figures, summary.json, models); eval/ for eval-policy
```

Notes per package: [mapbuilder](../mapbuilder/mapbuilder.md), [engine](../engine/engine.md), [viewer.app](../viewer/viewer.app.md), [utils](../utils/utils.md), [evaluation](../evaluation/evaluation.md), [planner](../planner/planner.md), [rhplan](../rhplan/rhplan.md), [baselines](../baselines/baselines.md), [planners.utils](../planners-utils/planners.utils.md); tests in [testing](../reference/testing.md), scenarios in [planner.scenario](../planner/planner.scenario.md).

## Two packages

The simulator (`simulator`: map builder, engine, viewer, utils, evaluation) and the planners (`planners`: `planner`, `rhplan`, `baselines`, `utils`) are separate top-level packages with a one-way dependency:

```mermaid
flowchart LR
    subgraph planners
        planner
        rhplan
        baselines
        putils[utils]
    end
    subgraph simulator
        mapbuilder
        engine
        viewer
        utils
        evaluation
    end
    rhplan --> planner
    rhplan --> baselines
    planner --> baselines
    rhplan --> putils
    baselines --> putils
    planners --> simulator
    viewer -. entry points .-> planners
    evaluation -. entry points .-> planners
```

- `planners` imports `simulator`; `simulator` never imports `planners`. `tests/test_layout.py` checks this.
- Code that more than one planner needs, or that is not about planning at all, goes into the simulator: the batch physics in [engine.batch](../engine/engine.batch.md) and [engine.batch_torch](../engine/engine.batch_torch.md), generic helpers in [utils](../utils/utils.md). `rhplan` still builds on the original planner's scenario (`planner.scenario`).
- Code both planners need that is about policies goes into `planners/baselines/`: the parent class `Policy` and the baseline policies ([baselines](../baselines/baselines.md)). Reusable parts that are not policies (forecasts, geometry over the water cells) go into `planners/utils/` ([planners.utils](../planners-utils/planners.utils.md)). Every policy is a child of `Policy`; a planner's own policies (`RHPolicy`, `BRUEPolicy`, `PlannerPolicy`) are too, so there is one copy of each baseline rule.
- The viewer sails a planner's policy without importing it: each planner registers a policy source under the entry-point group `sailor_sim.policies` in `pyproject.toml` ([viewer.policies](../viewer/viewer.policies.md)). `eval-policy` loads policies the same way ([evaluation](../evaluation/evaluation.md)), so a planner that the viewer can sail can also be evaluated. A source subclasses `PolicySource`; only it reads its planner's folders, and the evaluation asks it for the stored scenario and a fingerprint instead. A new planner adds a `view.py` and one entry point line; after changing entry points, reinstall (`uv pip install --python .venv -e ".[dev]"`).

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

The **map dataset** is the contract between the map builder and everything after it. Its format is documented in [dataset-format](../reference/dataset-format.md), and every component reads it with `load_map` ([utils.maps › load_map](../utils/utils.maps.md)). The planned components only read the dataset, so they don't depend on Open-Meteo or the network.

## Design decisions

| Decision | Choice | Why |
|---|---|---|
| Storage | one NetCDF4 file per map, written with xarray and h5netcdf | self-contained, loads with one call, attributes carry units and metadata, room for an extra `lead_time` dimension later |
| Grid | local azimuthal equidistant projection ([mapbuilder.grid](../mapbuilder/mapbuilder.grid.md)) | cells exactly square in km; one cell is one MDP state |
| Land mask | GLOBE 1 km via `global-land-mask`, sub-sampled per cell ([mapbuilder.landmask](../mapbuilder/mapbuilder.landmask.md)) | small dependency, resolves small islands; the data is static |
| HTTP client | `requests` + `requests-cache` + urllib3 `Retry`, JSON responses ([mapbuilder.fetch](../mapbuilder/mapbuilder.fetch.md)) | readable cache, simple mocking in tests, retries on 429 with `Retry-After` |
| Fetch strategy | sample each model's native grid, then interpolate ([mapbuilder.interp](../mapbuilder/mapbuilder.interp.md)) | never one request per cell; the call count doesn't depend on the cell size |
| Large maps | second provider downloading bounding boxes from ERA5 and Copernicus Marine ([mapbuilder.copernicus](../mapbuilder/mapbuilder.copernicus.md)) | Open-Meteo's per-point quota makes maps of thousands of km impractical; both providers produce the same `RawField`, so the rest of the pipeline is shared |
| Source definitions | a registry of `Source` objects ([mapbuilder.sources](../mapbuilder/mapbuilder.sources.md)) | a new data source is one new entry; the pipeline loops over `SOURCES` |
| Frameworks | none (no ROS or Gazebo) | course scope; plain numpy, scipy and xarray |
| Vessel interface | a vessel outputs only heading + speed through water; the engine adds the current ([engine](../engine/engine.md)) | vessels stay swappable; current moves every vessel alike |
| Vessel variants | control mixin + class attributes ([engine.vessel](../engine/engine.vessel.md)) | steering (heading vs rudder) and hull/damage parameters vary independently |
| Viewer | matplotlib `FuncAnimation`, key bindings from `ControlSpec` ([viewer.app](../viewer/viewer.app.md)) | no extra GUI dependency; any vessel works without viewer changes |
| MDP estimation | vectorised copy of the engine physics ([engine.batch](../engine/engine.batch.md)), tested against `Simulation` | millions of one-step runs in minutes instead of days |
| Runtime monitor | built into the policy as a shield ([planner.solve](../planner/planner.solve.md)) | the computed probabilities are those of the controller that runs |
| Shared helpers | one `simulator.utils` package that never imports `planners` ([utils](../utils/utils.md)) | one copy of angle maths, pools and statistics instead of one per component; no import cycles |
| Parallel evaluation | fork where available, spawn on Windows, setup shared once per worker ([utils.parallel](../utils/utils.parallel.md)) | the same `--workers` on every platform |

## Dependencies

Runtime: numpy, scipy, xarray, h5netcdf, h5py, pyproj, requests, requests-cache, global-land-mask (pinned to 1.0.0), matplotlib. Dev: pytest, responses. Optional `copernicus` extra: copernicusmarine, cdsapi ([mapbuilder.copernicus](../mapbuilder/mapbuilder.copernicus.md)). All are declared in `pyproject.toml`.
