# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Sailing-drone simulator for a university course (Formal Methods in Robotics & AI), built by a team of three. Component 1, the **map builder** (`src/simulator/mapbuilder/`), is done. A first **simulator engine** (`src/simulator/engine/`: vessels, damage, base cell, simulation loop), **viewer** (`src/simulator/viewer/`, `sailor-sim`) and **planner** (`src/simulator/planner/`, `sailor-plan`: the original course proposal's MDP abstraction, synthesis, runtime monitor and evaluation) and **receding-horizon planner** (`src/simulator/rhplan/`, `sailor-rhplan`: the updated proposal `doc/reports/proposal2.tex`, daily forecast-driven window MDPs with a loss bound δ) exist. A **forecast layer** for wind (`sailor-map forecasts`, archived GFS runs) and a **Copernicus provider** for large maps (`sailor-map build --provider copernicus`) exist too. Optional later: forecasts for waves and currents, and storm cells. Avoid heavyweight frameworks (no ROS or Gazebo).

## Use the code documentation first

`doc/codedoc/` is an Obsidian vault documenting the code. Read the relevant notes **before** reading or changing source files. They are shorter than the code and record decisions and API facts that the code alone doesn't explain.

- `doc/codedoc/index.md`: entry point listing every note.
- Module notes are named after the import path below `simulator`: `src/simulator/mapbuilder/fetch.py` → `doc/codedoc/mapbuilder.fetch.md`. Each has Purpose, Public API, How it works, Gotchas, Tests and Related sections.
- Topic notes:
  - `architecture.md`: layout and design decisions.
  - `conventions.md`: array order, direction conventions, units, UTC.
  - `dataset-format.md`: the map file, which is the contract between components.
  - `open-meteo.md`: API facts verified against the live service.
  - `testing.md`: the fake API and fixtures.
  - `roadmap.md`: planned components and their hooks.
- Follow `[[note]]` / `[[note#Heading]]` links to related notes. A link `[[x]]` is the file `doc/codedoc/x.md`.

**Keep the docs in sync, in the same commit as the code change:**
- Changed a public function, parameter, default or behaviour? Update its module note.
- Changed the dataset layout? Update `dataset-format.md` and bump `FORMAT_VERSION` in `build.py`.
- New module? Add `doc/codedoc/<subpackage>.<module>.md` with the same sections and `source:` frontmatter, and link it from `index.md` and the component note (e.g. `mapbuilder.md`).
- Link with `[[note]]` or `[[note#Heading]]`, and make sure the target note and heading exist. Don't use `[[note|alias]]` inside Markdown tables.
- `README.md` is the general repo guide. Keep module-level detail in `doc/codedoc/`, not in the README.

## Commands

```bash
uv pip install --python .venv -e ".[dev]"   # or pip install -e ".[dev]" inside .venv (Python >= 3.11)
.venv/bin/pytest                            # all tests; the network is always mocked
.venv/bin/pytest tests/test_build.py::test_second_build_makes_zero_network_calls   # one test
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 26.5 --lon -91.0 --cell-km 5 --size 30 [--dry-run]
sailor-map build ... --provider copernicus   # bulk ERA5 + Copernicus Marine; needs ".[copernicus]" and credentials
sailor-map preview data/maps/<map>.nc --index 0
sailor-map animate data/maps/<map>.nc --every 3
sailor-sim view data/maps/<map>.nc [--vessel saildrone-rudder]   # interactive; --synthetic needs no map
sailor-sim view --synthetic --steps 120 --snapshot out.png        # headless check of the viewer
sailor-sim view data/maps/synthetic_season.nc --policy results/synthetic --start 2025-10-03   # policy sails a mission
sailor-plan synth-season data/maps/synthetic_season.nc             # planner demo map, no network
sailor-plan run data/maps/synthetic_season.nc --scenario scenarios/synthetic.json --out results/synthetic --workers 6
sailor-rhplan run data/maps/synthetic_season.nc --scenario scenarios/rh_synthetic.json --out results/rh_synthetic --workers 6   # updated proposal (proposal2.tex)
sailor-sim view data/maps/synthetic_season.nc --policy results/rh_synthetic --start 2025-10-21   # watch the receding-horizon planner
uv pip install --python .venv -e ".[gpu]"   # optional: PyTorch, GPU rollouts (Apple MPS / CUDA)
```

`data/` and `results/` are gitignored (results stay local). `data/` holds the built maps (`data/maps/`) and the permanent HTTP cache (`data/cache/open_meteo.sqlite`). A real build makes real API calls against rate-limited free quotas. Use `--dry-run` first, and prefer small maps when you only need to verify something.

## Rules that are easy to break

These are summarised from the docs. The details and the reasons are in the linked notes.

- Arrays are `[time, y, x]`, with row 0 the south and column 0 the west. Wind, waves and swell directions say where they come **from**; currents say where they flow **to**. Never interpolate raw angles. → `conventions.md`
- Open-Meteo behaviour was probed on the live API. Don't "fix" it from memory. → `open-meteo.md`
  - Use `cell_selection=nearest` for every source.
  - The marine API returns 200 with all-null data for out-of-coverage dates, so coverage is checked locally.
  - `wind_speed_unit=ms` also sets the unit of currents.
- Never fill data silently. Fills go through `fill_nearest` and are recorded in `*_filled` and `fill_report`. → `mapbuilder.interp.md`
- New data sources are entries in `SOURCES` (`sources.py`). The pipeline loops over them. → `mapbuilder.sources.md`
- Tests must not hit the network. Use the `fake_api` and `build_kwargs` fixtures, and pass `today=TODAY`. → `testing.md`
- Open-Meteo data is CC BY 4.0, and the attribution must stay in datasets and figures. Copernicus maps (`--provider copernicus`) carry the C3S/Copernicus Marine credit instead; keep it too.
- Large maps go through `--provider copernicus` (ERA5 + Copernicus Marine box downloads, no per-point quota). Its dataset IDs and variable names were checked against the live catalogues; don't change them from memory. → `mapbuilder.copernicus.md`
- A vessel's only output is `VesselOutput(heading, speed through water)`; the engine adds the current. New vessels = control mixin + class attributes, registered in `VESSELS`. → `engine.md`
- The planner's `BatchSim` copies the engine physics, and `TorchBatchSim` (GPU) copies it again. Change one, change all (`test_batch_matches_simulation` and `test_torch_batch_matches_numpy` must keep passing). → `planner.batch.md`, `planner.batch_torch.md`
