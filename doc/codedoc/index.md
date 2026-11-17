---
tags: [codedoc, index]
---

# Code documentation

Entry point for the code docs of **formal-sailor**, a sailing-drone simulator for the *Formal Methods in Robotics & AI* course. The folder is meant to be opened as an [Obsidian](https://obsidian.md) vault (or any folder of the repo as a vault): `[[note]]` links connect the notes. They also read fine as plain Markdown on GitHub, except that the wiki links are not clickable there.

## Start here

- [User guide](../user-guide.md): for first-time users, from installation to watching a policy sail (outside the vault, plain Markdown).
- [[architecture]]: how the repository and the `simulator` package fit together.
- [[roadmap]]: implemented components and planned ones, and the interfaces they will rely on.
- [[conventions]]: array index order, direction conventions, units, time. **Read this before touching any data array.**

## Components

| Component | Status | Note |
|---|---|---|
| Map builder | done | [[mapbuilder]] |
| Forecast layer | wind done (GFS archive), waves/currents not available | [[roadmap#Forecast layer]] |
| Storm cells | planned | [[roadmap#Storm cells]] |
| Simulator engine and viewer: vessels, damage, manual control | done (first version) | [[engine]] |
| Planner: MDP abstraction, synthesis, runtime monitor, evaluation (original proposal) | done (first version) | [[planner]] |
| Receding-horizon planner: daily forecast MDP, loss bound δ, abort (updated proposal) | done (first version) | [[rhplan]] |

## Map builder modules

Each module of `src/simulator/mapbuilder/` has a note named after its import path:

- [[mapbuilder.grid]]: square map grid on a local projection (`GridSpec`)
- [[mapbuilder.landmask]]: land fraction and impassable-land mask
- [[mapbuilder.sources]]: registry of the Open-Meteo models, variables, coverage and native lattices
- [[mapbuilder.fetch]]: lattice planning, batching, cache, retries, rate limiting
- [[mapbuilder.interp]]: interpolation onto the grid and the nearest-valid fill
- [[mapbuilder.build]]: `build_map` / `load_map`, the pipeline that ties it all together
- [[mapbuilder.preview]]: PNG preview and GIF/MP4 animation
- [[mapbuilder.forecasts]]: archived wind forecasts for a map (Open-Meteo Previous Runs, `lead_day`)
- [[mapbuilder.cli]]: the `sailor-map` command
- [[mapbuilder.copernicus]]: bulk provider, ERA5 (CDS) and Copernicus Marine box downloads for large maps

## Engine and viewer modules

`src/simulator/engine/` and `src/simulator/viewer/`, overview in [[engine]]:

- [[engine.environment]]: sample a map at any (t, x, y); `synthetic_map` for tests and demos
- [[engine.vessel]]: `Vessel` base class, `VesselOutput`, `ControlSpec`, `ControlButton`, heading and rudder control schemes
- [[engine.saildrone]]: the Saildrone demo vessels and their control-area buttons
- [[engine.simulation]]: the time-stepping loop, damage rolls, stop conditions
- [[viewer.app]]: interactive viewer: overlay switches, the vessel's button/slider control area, keys, or a synthesised policy sailing a mission
- [[viewer.multi]]: several policies sailing one mission side by side in one window
- [[viewer.cli]]: the `sailor-sim` command

## Planner modules

`src/simulator/planner/`, overview in [[planner]]:

- [[planner.scenario]]: mission scenario (base, checkpoints, windows, MDP settings) and its placement on a map
- [[planner.weather]]: weather levels and wind sectors, the chain P_W, chain-sampled weather
- [[planner.batch]]: vectorised engine physics for the Monte Carlo estimate
- [[planner.batch_torch]]: the same physics on the GPU (PyTorch: Apple MPS, CUDA)
- [[planner.estimate]]: the transition model P_CD
- [[planner.solve]]: mission automaton, backward induction, shield, Lagrangian synthesis, almost-sure region
- [[planner.execute]]: policy and baseline controllers in the simulator
- [[planner.evaluate]]: evaluation levels b and c, metrics, intervals
- [[planner.pipeline]]: the whole proposal in one call, and the report
- [[planner.figures]]: result figures
- [[planner.cli]]: the `sailor-plan` command

## Receding-horizon planner modules

`src/simulator/rhplan/`, overview in [[rhplan]] (the updated proposal, `doc/reports/proposal2.tex`):

- [[rhplan.config]]: `RHScenario` and `ForecastSpec`
- [[rhplan.forecast]]: perfect, synthetic and archived forecasts; the level (b) weather
- [[rhplan.abstraction]]: the window MDP from one forecast (rollouts, Poisson damage, checkpoint masks)
- [[rhplan.synth]]: progress automaton, V_safe, shield, Lagrangian bisection, LP, almost-sure region
- [[rhplan.runner]]: model store, daily replanning, controllers, missions at levels a, b, c
- [[rhplan.routing]]: published comparison policies: isochrone weather routing, Jaulin & Le Bars line following
- [[rhplan.pipeline]]: evaluation, metrics, figures and report
- [[rhplan.cli]]: the `sailor-rhplan` command

## Reference

- [[dataset-format]]: every variable, coordinate and attribute in a map file
- [[open-meteo]]: endpoints, models, coverage, limits, and API quirks verified against the live service
- [[testing]]: the test suite and the fake Open-Meteo server

## Maintaining these notes

- One note per Python module, named `<subpackage>.<module>.md`, with `source:` in the frontmatter pointing to the file.
- Sections, in this order: *Purpose*, *Public API*, *How it works*, *Gotchas* (if any), *Tests*, *Related*.
- Link to other notes with `[[note]]` or `[[note#Heading]]`. Avoid `[[note|alias]]` inside tables, because the `|` breaks the table.
- When code changes, update its note in the same commit.
