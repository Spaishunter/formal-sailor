---
tags: [codedoc, index]
---

# Code documentation

Entry point for the code docs of **formal-sailor**, a sailing-drone simulator for the *Formal Methods in Robotics & AI* course. The notes are plain Markdown with relative links, so they read and click through on GitHub, in an editor, or as an [Obsidian](https://obsidian.md) vault.

## Layout

| Folder | Contents |
|---|---|
| [guides/](guides/) | user guide, architecture, roadmap |
| [reference/](reference/) | conventions, dataset format, Open-Meteo facts, testing |
| [mapbuilder/](mapbuilder/) | `src/simulator/mapbuilder/` |
| [engine/](engine/) | `src/simulator/engine/` |
| [viewer/](viewer/) | `src/simulator/viewer/` |
| [utils/](utils/) | `src/simulator/utils/`: helpers shared by the simulator and the planners |
| [evaluation/](evaluation/) | `src/simulator/evaluation/`: `eval-policy` |
| [planner/](planner/) | `src/planners/planner/` |
| [rhplan/](rhplan/) | `src/planners/rhplan/` |

The code is two packages: `simulator` (map builder, engine, viewer, utils, evaluation) and `planners` (planner, rhplan). Planners import the simulator; the simulator never imports a planner ([architecture › Two packages](guides/architecture.md#two-packages)).

## Start here

- [User guide](guides/user-guide.md): for first-time users, from installation to watching a policy sail.
- [architecture](guides/architecture.md): how the repository and the `simulator` package fit together.
- [roadmap](guides/roadmap.md): implemented components and planned ones, and the interfaces they will rely on.
- [conventions](reference/conventions.md): array index order, direction conventions, units, time. **Read this before touching any data array.**

## Components

| Component | Status | Note |
|---|---|---|
| Map builder | done | [mapbuilder](mapbuilder/mapbuilder.md) |
| Forecast layer | wind done (GFS archive), waves/currents not available | [roadmap › Forecast layer](guides/roadmap.md#forecast-layer) |
| Storm cells | planned | [roadmap › Storm cells](guides/roadmap.md#storm-cells) |
| Simulator engine and viewer: vessels, damage, manual control | done (first version) | [engine](engine/engine.md) |
| Planner: MDP abstraction, synthesis, runtime monitor, evaluation (original proposal) | done (first version) | [planner](planner/planner.md) |
| Receding-horizon planner: daily forecast MDP, loss bound δ, abort (updated proposal) | done (first version) | [rhplan](rhplan/rhplan.md) |
| Policy evaluation: maps × seeds, baselines, metrics registry, PDF report (`eval-policy`) | done (first version) | [evaluation](evaluation/evaluation.md) |

## Map builder modules

Each module of `src/simulator/mapbuilder/` has a note named after its import path:

- [mapbuilder.grid](mapbuilder/mapbuilder.grid.md): square map grid on a local projection (`GridSpec`)
- [mapbuilder.landmask](mapbuilder/mapbuilder.landmask.md): land fraction and impassable-land mask
- [mapbuilder.sources](mapbuilder/mapbuilder.sources.md): registry of the Open-Meteo models, variables, coverage and native lattices
- [mapbuilder.fetch](mapbuilder/mapbuilder.fetch.md): lattice planning, batching, cache, retries, rate limiting
- [mapbuilder.interp](mapbuilder/mapbuilder.interp.md): interpolation onto the grid and the nearest-valid fill
- [mapbuilder.build](mapbuilder/mapbuilder.build.md): `build_map` / `load_map`, the pipeline that ties it all together
- [mapbuilder.preview](mapbuilder/mapbuilder.preview.md): PNG preview and GIF/MP4 animation
- [mapbuilder.forecasts](mapbuilder/mapbuilder.forecasts.md): archived wind forecasts for a map (Open-Meteo Previous Runs, `lead_day`)
- [mapbuilder.cli](mapbuilder/mapbuilder.cli.md): the `sailor-map` command
- [mapbuilder.copernicus](mapbuilder/mapbuilder.copernicus.md): bulk provider, ERA5 (CDS) and Copernicus Marine box downloads for large maps

## Engine and viewer modules

`src/simulator/engine/` and `src/simulator/viewer/`, overview in [engine](engine/engine.md):

- [engine.environment](engine/engine.environment.md): sample a map at any (t, x, y); `synthetic_map` for tests and demos
- [engine.vessel](engine/engine.vessel.md): `Vessel` base class, `VesselOutput`, `ControlSpec`, `ControlButton`, heading and rudder control schemes
- [engine.saildrone](engine/engine.saildrone.md): the Saildrone demo vessels and their control-area buttons
- [engine.simulation](engine/engine.simulation.md): the time-stepping loop, damage rolls, stop conditions
- [engine.batch](engine/engine.batch.md): vectorised copy of the engine physics for Monte Carlo rollouts (`BatchSim`)
- [engine.batch_torch](engine/engine.batch_torch.md): the same physics on the GPU (PyTorch: CUDA, Intel XPU, Apple MPS)
- [viewer.app](viewer/viewer.app.md): interactive viewer: overlay switches, the vessel's button/slider control area, keys, or a synthesised policy sailing a mission
- [viewer.multi](viewer/viewer.multi.md): several policies sailing one mission side by side in one window
- [viewer.policies](viewer/viewer.policies.md): the registry through which planners make their output folders viewable
- [viewer.cli](viewer/viewer.cli.md): the `sailor-sim` command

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

- [evaluation.config](evaluation/evaluation.config.md): the YAML config, validated with pydantic
- [evaluation.maps](evaluation/evaluation.maps.md): maps to verified local files (sha256, download)
- [evaluation.rollouts](evaluation/evaluation.rollouts.md): policy and baselines on every (map, start, seed), trajectories as parquet, baseline cache
- [evaluation.metrics](evaluation/evaluation.metrics.md): the metric registry (`@metric`)
- [evaluation.stats](evaluation/evaluation.stats.md): metrics, 95 % intervals, paired tests
- [evaluation.report](evaluation/evaluation.report.md): the generated Quarto document, rendered with LaTeX
- [evaluation.reportlib](evaluation/evaluation.reportlib.md): tables and figures of the report
- [evaluation.cli](evaluation/evaluation.cli.md): the `eval-policy` command
- [evaluation.playback](evaluation/evaluation.playback.md): the expected best path on the test maps and its animation, `eval-maps --play`
- [evaluation.testmaps](evaluation/evaluation.testmaps.md): eight synthetic maps that each test one sailing behaviour, `eval-maps`

## Planner modules

`src/planners/planner/`, overview in [planner](planner/planner.md):

- [planner.scenario](planner/planner.scenario.md): mission scenario (base, checkpoints, windows, MDP settings) and its placement on a map
- [planner.weather](planner/planner.weather.md): weather levels and wind sectors, the chain P_W, chain-sampled weather
- [planner.estimate](planner/planner.estimate.md): the transition model P_CD
- [planner.solve](planner/planner.solve.md): mission automaton, backward induction, shield, Lagrangian synthesis, almost-sure region
- [planner.execute](planner/planner.execute.md): policy and baseline controllers in the simulator
- [planner.evaluate](planner/planner.evaluate.md): evaluation levels b and c, metrics, intervals
- [planner.pipeline](planner/planner.pipeline.md): the whole proposal in one call, and the report
- [planner.figures](planner/planner.figures.md): result figures
- [planner.view](planner/planner.view.md): `sailor-sim view --policy` support for `sailor-plan run` folders
- [planner.cli](planner/planner.cli.md): the `sailor-plan` command

## Receding-horizon planner modules

`src/planners/rhplan/`, overview in [rhplan](rhplan/rhplan.md) (the updated proposal, `doc/reports/proposal2.tex`):

- [rhplan.config](rhplan/rhplan.config.md): `RHScenario` and `ForecastSpec`
- [rhplan.forecast](rhplan/rhplan.forecast.md): perfect, synthetic and archived forecasts; the level (b) weather
- [rhplan.abstraction](rhplan/rhplan.abstraction.md): the window MDP from one forecast (rollouts, Poisson damage, checkpoint masks)
- [rhplan.synth](rhplan/rhplan.synth.md): progress automaton, V_safe, shield, Lagrangian bisection, LP, Pareto sweep, almost-sure region
- [rhplan.benchmark](rhplan/rhplan.benchmark.md): single-goal known-optimal synthetic benchmarks
- [rhplan.brue](rhplan/rhplan.brue.md): optional online simple-regret MCTS planner (`BRUE`, `BRUE(α)`)
- [rhplan.runner](rhplan/rhplan.runner.md): model store, daily replanning, controllers, missions at levels a, b, c
- [rhplan.routing](rhplan/rhplan.routing.md): published comparison policies: isochrone weather routing, Jaulin & Le Bars line following
- [rhplan.external](rhplan/rhplan.external.md): third-party routers as comparison policies: GWeatherRouting's router (`gweatherrouting`, optional extra `[routing]`) and the shared route following
- [rhplan.opencpn](rhplan/rhplan.opencpn.md): OpenCPN's Weather Routing plugin in headless mode (`opencpn`, needs an OpenCPN install; untested here)
- [rhplan.pipeline](rhplan/rhplan.pipeline.md): evaluation, metrics, figures and report
- [rhplan.view](rhplan/rhplan.view.md): `sailor-sim view --policy` support for `sailor-rhplan run` folders, with the comparison policies
- [rhplan.cli](rhplan/rhplan.cli.md): the `sailor-rhplan` command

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
