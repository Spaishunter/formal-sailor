---
tags: [codedoc, index]
---

# Code documentation

Entry point for the code docs of **formal-sailor**, a sailing-drone simulator for the *Formal Methods in Robotics & AI* course. The notes are plain Markdown with relative links, so they read and click through on GitHub, in an editor, or as an [Obsidian](https://obsidian.md) vault.

## Layout

| Folder | Contents |
|---|---|
| [guides/](guides/) | user guide, architecture, roadmap, refactor plan |
| [reference/](reference/) | conventions, dataset format, Open-Meteo facts, testing |
| [mapbuilder/](mapbuilder/) | `src/simulator/mapbuilder/` |
| [engine/](engine/) | `src/simulator/engine/` |
| [mapgen/](mapgen/) | `src/simulator/mapgen/`: map generators without network (synthetic maps, test maps, best paths) |
| [viewer/](viewer/) | `src/simulator/viewer/` |
| [utils/](utils/) | `src/simulator/utils/`: helpers shared by the simulator and the planners |
| [evaluation/](evaluation/) | `src/simulator/evaluation/`: `eval-policy` |
| [planner/](planner/) | `src/planners/planner/` |
| [rhplan/](rhplan/) | `src/planners/rhplan/` |
| [baselines/](baselines/) | `src/planners/baselines/` |
| [planners-utils/](planners-utils/) | `src/planners/utils/` |

The code is two packages: `simulator` (map builder, map generators, engine, viewer, utils, evaluation) and `planners` (planner, rhplan, baselines, utils). Planners import the simulator; the simulator never imports a planner ([architecture › Two packages](guides/architecture.md#two-packages)).

## Start here

- [User guide](guides/user-guide.md): for first-time users, from installation to watching a policy sail.
- [architecture](guides/architecture.md): how the repository and the `simulator` package fit together.
- [roadmap](guides/roadmap.md): implemented components and planned ones, and the interfaces they will rely on.
- [refactor plan](guides/refactor-plan.md): agreed refactors that deepen shallow modules (not implemented yet), with their glossary.
- [conventions](reference/conventions.md): array index order, direction conventions, units, time. **Read this before touching any data array.**

## Components

| Component | Status | Note |
|---|---|---|
| Map builder | done | [mapbuilder](mapbuilder/mapbuilder.md) |
| Forecast layer | wind done (GFS archive), waves/currents not available | [roadmap › Forecast layer](guides/roadmap.md#forecast-layer) |
| Storm cells | planned | [roadmap › Storm cells](guides/roadmap.md#storm-cells) |
| Simulator engine and viewer: vessels, damage, manual control | done (first version) | [engine](engine/engine.md) |
| Map generators: synthetic maps, behaviour test maps, expected best paths (`eval-maps`) | done | [mapgen](mapgen/mapgen.md) |
| Planner: MDP abstraction, synthesis, runtime monitor, evaluation (original proposal) | done (first version) | [planner](planner/planner.md) |
| Receding-horizon planner: daily forecast MDP, loss bound δ, abort (updated proposal) | done (first version) | [rhplan](rhplan/rhplan.md) |
| Baseline policies shared by the planners (`Policy` class tree) | done | [baselines](baselines/baselines.md) |
| Planner utilities: forecasts, geometry over the water cells, mission runner base, sparse model files | done | [planners.utils](planners-utils/planners.utils.md) |
| Policy evaluation: maps × seeds, baselines, metrics registry, PDF report (`eval-policy`) | done (first version) | [evaluation](evaluation/evaluation.md) |

## Map builder modules

Each module of `src/simulator/mapbuilder/` has a note named after its import path:

- [mapbuilder.grid](mapbuilder/mapbuilder.grid.md): square map grid on a local projection (`GridSpec`)
- [mapbuilder.landmask](mapbuilder/mapbuilder.landmask.md): land fraction and impassable-land mask
- [mapbuilder.sources](mapbuilder/mapbuilder.sources.md): registry of the Open-Meteo models, variables, coverage and native lattices
- [mapbuilder.fetch](mapbuilder/mapbuilder.fetch.md): lattice planning, batching, cache, retries, rate limiting
- [mapbuilder.interp](mapbuilder/mapbuilder.interp.md): interpolation onto the grid and the nearest-valid fill
- [mapbuilder.build](mapbuilder/mapbuilder.build.md): `build_map`, the pipeline that ties it all together
- [mapbuilder.preview](mapbuilder/mapbuilder.preview.md): PNG preview and GIF/MP4 animation
- [mapbuilder.forecasts](mapbuilder/mapbuilder.forecasts.md): archived wind forecasts for a map (Open-Meteo Previous Runs, `lead_day`)
- [mapbuilder.ecmwf_forecasts](mapbuilder/mapbuilder.ecmwf_forecasts.md): archived ECMWF wind, gust and wave forecasts (optionally currents) for a map (ECMWF Open Data, `--provider ecmwf`)
- [mapbuilder.cli](mapbuilder/mapbuilder.cli.md): the `sailor-map` command
- [mapbuilder.copernicus](mapbuilder/mapbuilder.copernicus.md): bulk provider, ERA5 (CDS) and Copernicus Marine box downloads for large maps

## Engine and viewer modules

`src/simulator/engine/` and `src/simulator/viewer/`, overview in [engine](engine/engine.md):

- [engine.environment](engine/engine.environment.md): sample a map at any (t, x, y)
- [engine.vessel](engine/engine.vessel.md): `Vessel` base class, `VesselOutput`, `ControlSpec`, `ControlButton`, heading and rudder control schemes
- [engine.saildrone](engine/engine.saildrone.md): the Saildrone demo vessels and their control-area buttons
- [engine.simulation](engine/engine.simulation.md): the time-stepping loop, damage rolls, stop conditions
- [engine.batch](engine/engine.batch.md): vectorised copy of the engine physics for Monte Carlo rollouts (`BatchSim`)
- [engine.batch_torch](engine/engine.batch_torch.md): the same physics on the GPU (PyTorch: CUDA, Intel XPU, Apple MPS)
- [viewer.app](viewer/viewer.app.md): interactive viewer: overlay switches, the vessel's button/slider control area, keys, or a synthesised policy sailing a mission
- [viewer.multi](viewer/viewer.multi.md): several policies sailing one mission side by side in one window
- [viewer.policies](viewer/viewer.policies.md): the registry through which planners make their output folders viewable
- [viewer.runner](viewer/viewer.runner.md): the mission runner interface (`MissionRunner`, `MissionStatus`, `MissionGeometry`) the viewer and `eval-policy` step
- [viewer.planrecords](viewer/viewer.planrecords.md): the typed plan records a planning runner reports to `eval-policy`, their summary, metrics and side files
- [viewer.cli](viewer/viewer.cli.md): the `sailor-sim` command

## Map generator modules

`src/simulator/mapgen/`, overview in [mapgen](mapgen/mapgen.md):

- [mapgen.synthetic](mapgen/mapgen.synthetic.md): `synthetic_map`, `synthetic_season` and the dataset builder they share
- [mapgen.testmaps](mapgen/mapgen.testmaps.md): eight synthetic maps that each test one sailing behaviour, one module each, `eval-maps`
- [mapgen.paths.search](mapgen/mapgen.paths.search.md): the expected best path on a map's true weather (safe, within a loss bound, or learning on the way)
- [mapgen.paths.playback](mapgen/mapgen.paths.playback.md): a best path sailed in the engine and animated, `eval-maps --play`

## Shared utilities

`src/simulator/utils/`, overview in [utils](utils/utils.md):

- [utils.angles](utils/utils.angles.md): compass bearings, angle wrapping, speed/direction ↔ components
- [utils.maps](utils/utils.maps.md): `load_map`, `concat_maps`, `map_extent`
- [utils.timeutil](utils/utils.timeutil.md): `period_mask` on a map's time axis
- [utils.stats](utils/utils.stats.md): `wilson` and `week_bootstrap` intervals, grouping of mission rows
- [utils.navigation](utils/utils.navigation.md): `best_vmg_heading`, `hold_into_wind`
- [utils.device](utils/utils.device.md): PyTorch device detection
- [utils.parallel](utils/utils.parallel.md): process pools for fork (Linux, macOS) and spawn (Windows)
- [utils.jsonio](utils/utils.jsonio.md): `to_json` for numpy values in `summary.json`
- [utils.plotting](utils/utils.plotting.md): the map background of the result figures

## Evaluation modules

`src/simulator/evaluation/`, overview in [evaluation](evaluation/evaluation.md):

- [evaluation.config](evaluation/evaluation.config.md): the YAML config (maps, metrics, report), validated with pydantic; the maps' sha256 check
- [evaluation.agents](evaluation/evaluation.agents.md): who sails, from the `eval-policy` flags (`--compare`, `--settings`, `--baselines`)
- [evaluation.rollouts](evaluation/evaluation.rollouts.md): policy and baselines on every (map, start, seed), trajectories and plan records as parquet, baseline cache
- [evaluation.history](evaluation/evaluation.history.md): the earlier policies of other evaluations, absorbed into a review without sailing
- [evaluation.bestpaths](evaluation/evaluation.bestpaths.md): the expected best paths of the test maps, cached
- [evaluation.metrics](evaluation/evaluation.metrics.md): the metric registry (`@metric`)
- [evaluation.stats](evaluation/evaluation.stats.md): metrics, means, paired differences
- [evaluation.report](evaluation/evaluation.report.md): the generated Quarto document, rendered with LaTeX
- [evaluation.reportlib](evaluation/evaluation.reportlib.md): tables and figures of the report
  - [evaluation.reportlib.base](evaluation/evaluation.reportlib.base.md): `ReportBase`, the data and the shared orderings
  - [evaluation.reportlib.tables](evaluation/evaluation.reportlib.tables.md): the LaTeX tables
  - [evaluation.reportlib.compute](evaluation/evaluation.reportlib.compute.md): what the window MDPs cost
  - [evaluation.reportlib.mapviews](evaluation/evaluation.reportlib.mapviews.md): the figures on a map
  - [evaluation.reportlib.charts](evaluation/evaluation.reportlib.charts.md): the other figures
  - [evaluation.reportlib.latex](evaluation/evaluation.reportlib.latex.md): LaTeX text, tables and number formats
  - [evaluation.reportlib.settings](evaluation/evaluation.reportlib.settings.md): what the scenario settings mean
- [evaluation.cli](evaluation/evaluation.cli.md): the `eval-policy` command
- [evaluation.folder](evaluation/evaluation.folder.md): `EvalFolder`, the output folder of an evaluation that every stage reads and writes through
- [evaluation.episodes](evaluation/evaluation.episodes.md): an episode's meta schema, JSON columns and files; the store the rollouts, the baseline cache and the history copy through
- [evaluation.watch](evaluation/evaluation.watch.md): `watch.sh` of an evaluation, its runs re-sailed in the viewer (`sailor-sim view --eval`)

## Planner modules

`src/planners/planner/`, overview in [planner](planner/planner.md):

- [planner.scenario](planner/planner.scenario.md): mission scenario (base, checkpoints, windows, MDP settings) and its placement on a map
- [planner.weather](planner/planner.weather.md): weather levels and wind sectors, the chain P_W, chain-sampled weather
- [planner.estimate](planner/planner.estimate.md): the transition model P_CD
- [planner.solve](planner/planner.solve.md): mission automaton, backward induction, shield, Lagrangian synthesis, almost-sure region
- [planner.execute](planner/planner.execute.md): the policy and the return-home baselines (children of the shared ones) in the simulator
- [planner.evaluate](planner/planner.evaluate.md): evaluation levels b and c, metrics, intervals
- [planner.pipeline](planner/planner.pipeline.md): the whole proposal in one call, and the report
- [planner.figures](planner/planner.figures.md): result figures
- [planner.view](planner/planner.view.md): `sailor-sim view --policy` support for `sailor-plan run` folders
- [planner.cli](planner/planner.cli.md): the `sailor-plan` command

## Receding-horizon planner modules

`src/planners/rhplan/`, overview in [rhplan](rhplan/rhplan.md) (the updated proposal, `doc/reports/proposal2.tex`). `base/`, the planner of the proposal over the reachable states only:

- [rhplan.base.config](rhplan/rhplan.base.config.md): `RHScenario`
- [rhplan.base.abstraction](rhplan/rhplan.base.abstraction.md): the window MDP from one forecast over the states reachable from the drone (rollouts, Poisson damage, checkpoint masks)
- [rhplan.base.synth](rhplan/rhplan.base.synth.md): progress automaton, V_safe, shield, Lagrangian bisection, almost-sure region
- [rhplan.base.planner](rhplan/rhplan.base.planner.md): model store per (issue, drone cell)
- [rhplan.base.policy](rhplan/rhplan.base.policy.md): `MDPPolicy` and the planner's policy `RHPolicy`
- [rhplan.base.runner](rhplan/rhplan.base.runner.md): daily replanning, a mission in the simulator (levels b, c)
- [rhplan.base.session](rhplan/rhplan.base.session.md): one map + scenario: window synthesis, first window, missions at levels a, b, c, settings variants

`extensions/`, switched on by a setting or a subcommand:

- [rhplan.extensions.coarse](rhplan/rhplan.extensions.coarse.md): coarse states after the executed part (`coarsen`)
- [rhplan.extensions.lp](rhplan/rhplan.extensions.lp.md): the exact LP over occupation measures
- [rhplan.extensions.pareto](rhplan/rhplan.extensions.pareto.md): the risk / time / value Pareto sweep
- [rhplan.extensions.brue](rhplan/rhplan.extensions.brue.md): optional online simple-regret MCTS planner (`BRUE`, `BRUE(α)`)
- [rhplan.extensions.benchmark](rhplan/rhplan.extensions.benchmark.md): single-goal known-optimal synthetic benchmarks
- [rhplan.extensions.navigation](rhplan/rhplan.extensions.navigation.md): naive navigation: the policy's heading actions as pointers that a naive controller (`Controllers`: `DirectController`, `TackingController`, `VMGController`, `LineController`) sails, in the rollouts and in execution (`--naive_navigation`)

Front end:

- [rhplan.pipeline](rhplan/rhplan.pipeline.md): evaluation, metrics, figures and report
- [rhplan.view](rhplan/rhplan.view.md): `sailor-sim view --policy` support for `sailor-rhplan run` folders, with the comparison policies
- [rhplan.cli](rhplan/rhplan.cli.md): the `sailor-rhplan` command

## Baseline policies

`src/planners/baselines/`, overview in [baselines](baselines/baselines.md): shared by both planners.

- [baselines.base](baselines/baselines.base.md): `Policy` (parent of every policy), `State`, `Context`, the registry `POLICIES`
- [baselines.waypoint](baselines/baselines.waypoint.md): waypoint follower and gust-limit rule
- [baselines.course](baselines/baselines.course.md): `CoursePolicy` and the naive sailor
- [baselines.routing](baselines/baselines.routing.md): published comparison policies: isochrone weather routing, Jaulin & Le Bars line following
- [baselines.external](baselines/baselines.external.md): third-party routers as comparison policies: GWeatherRouting's router (`gweatherrouting`, optional extra `[routing]`) and the shared route following
- [baselines.opencpn](baselines/baselines.opencpn.md): OpenCPN's Weather Routing plugin in headless mode (`opencpn`, needs an OpenCPN install; untested here)

## Planner utilities

`src/planners/utils/`, overview in [planners.utils](planners-utils/planners.utils.md): reusable parts of the planners (notes named `planners.utils.*` so they do not clash with the simulator's `utils.*`).

- [planners.utils.forecast](planners-utils/planners.utils.forecast.md): perfect, synthetic and archived forecasts, `ForecastSpec`; the level (b) weather
- [planners.utils.geometry](planners-utils/planners.utils.geometry.md): water corridors, routing grid, clearance, distances over water
- [planners.utils.mission](planners-utils/planners.utils.mission.md): `MissionRunnerBase`, what the two planners' mission runners share
- [planners.utils.sparse](planners-utils/planners.utils.sparse.md): sparse transition matrices in `.npz` files

## Reference

- [dataset-format](reference/dataset-format.md): every variable, coordinate and attribute in a map file
- [open-meteo](reference/open-meteo.md): endpoints, models, coverage, limits, and API quirks verified against the live service
- [testing](reference/testing.md): the test suite and the fake Open-Meteo server

## Maintaining these notes

- One note per Python module, named `<subpackage>.<module>.md` after the import path below the top-level package (`simulator` or `planners`) and stored in the `<subpackage>/` folder (e.g. `mapbuilder/mapbuilder.grid.md`), with `source:` in the frontmatter pointing to the file. The component overview is `<subpackage>/<subpackage>.md`.
- Topic notes go in `guides/` (narrative) or `reference/` (facts to look up).
- Sections, in this order: *Purpose*, *Public API*, *How it works*, *Gotchas* (if any), *Tests*, *Related*.
- Link with standard relative Markdown links, not `[[wiki links]]`: `[mapbuilder.grid](mapbuilder/mapbuilder.grid.md)`, or with a heading `[conventions › Directions](reference/conventions.md#directions)`. Anchors use GitHub's heading slug: lower case, punctuation dropped, spaces to `-`.
- When code changes, update its note in the same commit.
