---
tags: [codedoc, index]
---

# Code documentation

Entry point for the code docs of **formal-sailor**, a sailing-drone simulator for the *Formal Methods in Robotics & AI* course. The folder is meant to be opened as an [Obsidian](https://obsidian.md) vault (or any folder of the repo as a vault): `[[note]]` links connect the notes. They also read fine as plain Markdown on GitHub, except that the wiki links are not clickable there.

## Start here

- [[architecture]]: how the repository and the `simulator` package fit together.
- [[roadmap]]: implemented components and planned ones, and the interfaces they will rely on.
- [[conventions]]: array index order, direction conventions, units, time. **Read this before touching any data array.**

## Components

| Component | Status | Note |
|---|---|---|
| Map builder | done | [[mapbuilder]] |
| Forecast layer | planned | [[roadmap#Forecast layer]] |
| Storm cells | planned | [[roadmap#Storm cells]] |
| Simulator engine and viewer: vessels, damage, manual control | done (first version) | [[engine]] |
| Checkpoints, MDP | planned | [[roadmap#Simulator and MDP]] |

## Map builder modules

Each module of `src/simulator/mapbuilder/` has a note named after its import path:

- [[mapbuilder.grid]]: square map grid on a local projection (`GridSpec`)
- [[mapbuilder.landmask]]: land fraction and impassable-land mask
- [[mapbuilder.sources]]: registry of the Open-Meteo models, variables, coverage and native lattices
- [[mapbuilder.fetch]]: lattice planning, batching, cache, retries, rate limiting
- [[mapbuilder.interp]]: interpolation onto the grid and the nearest-valid fill
- [[mapbuilder.build]]: `build_map` / `load_map`, the pipeline that ties it all together
- [[mapbuilder.preview]]: PNG preview and GIF/MP4 animation
- [[mapbuilder.cli]]: the `sailor-map` command
- [[mapbuilder.copernicus]]: bulk provider, ERA5 (CDS) and Copernicus Marine box downloads for large maps

## Engine and viewer modules

`src/simulator/engine/` and `src/simulator/viewer/`, overview in [[engine]]:

- [[engine.environment]]: sample a map at any (t, x, y); `synthetic_map` for tests and demos
- [[engine.vessel]]: `Vessel` base class, `VesselOutput`, `ControlSpec`, `ControlButton`, heading and rudder control schemes
- [[engine.saildrone]]: the Saildrone demo vessels and their control-area buttons
- [[engine.simulation]]: the time-stepping loop, damage rolls, stop conditions
- [[viewer.app]]: interactive viewer: overlay switches, the vessel's button/slider control area, keys
- [[viewer.cli]]: the `sailor-sim` command

## Reference

- [[dataset-format]]: every variable, coordinate and attribute in a map file
- [[open-meteo]]: endpoints, models, coverage, limits, and API quirks verified against the live service
- [[testing]]: the test suite and the fake Open-Meteo server

## Maintaining these notes

- One note per Python module, named `<subpackage>.<module>.md`, with `source:` in the frontmatter pointing to the file.
- Sections, in this order: *Purpose*, *Public API*, *How it works*, *Gotchas* (if any), *Tests*, *Related*.
- Link to other notes with `[[note]]` or `[[note#Heading]]`. Avoid `[[note|alias]]` inside tables, because the `|` breaks the table.
- When code changes, update its note in the same commit.
