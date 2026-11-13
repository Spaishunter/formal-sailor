# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Sailing-drone simulator for a university course (Formal Methods in Robotics & AI), built by a team of three. Component 1, the **map builder** (`src/simulator/mapbuilder/`), is done. It writes one NetCDF dataset per map: grid, land mask, and hourly wind, weather, waves, swell and currents from Open-Meteo. Planned next: a forecast layer, storm cells, the boat and damage model, checkpoints, and an MDP with a provably safe policy. Keep the dataset format and module layout open for these, and avoid heavyweight frameworks (no ROS or Gazebo).

## Commands

```bash
uv pip install --python .venv -e ".[dev]"   # or pip install -e ".[dev]" inside .venv (Python >= 3.11)
.venv/bin/pytest                            # all tests; the network is always mocked
.venv/bin/pytest tests/test_build.py::test_second_build_makes_zero_network_calls   # one test
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 26.5 --lon -91.0 --cell-km 5 --size 30 [--dry-run]
sailor-map preview data/maps/<map>.nc --index 0
sailor-map animate data/maps/<map>.nc --every 3
```

`data/` is gitignored. It holds the built maps (`data/maps/`) and the permanent HTTP cache (`data/cache/open_meteo.sqlite`).

## Architecture (map builder)

`build_map` in `build.py` runs this pipeline:

1. `check_dates` fails on dates outside a source's coverage before any network call.
2. `GridSpec` (`grid.py`) is an AEQD projection centred on the map, so cells are exactly square in km. Arrays are indexed `[time, y, x]`, with row 0 the southernmost and column 0 the westernmost.
3. `land_fraction` (`landmask.py`) samples the GLOBE 1 km mask on a sub-grid per cell. A cell is land if its fraction is above the threshold (default 0.5).
4. `fetch.plan_source` builds, for each `Source` in `sources.py`, a lattice on that model's **native** grid: ECMWF IFS O1280 reduced Gaussian, or Météo-France 1/12° with nodes at (k+0.5)/12. It batches 100 locations per request and prints the plan before fetching.
5. `fetch.fetch_source` makes requests through a `requests-cache` session that never expires, with urllib3 retries and a `RateLimiter` that budgets Open-Meteo's weighted calls.
6. `interp.Interpolator` interpolates on a Delaunay triangulation of the returned nodes in projected km. Directions are interpolated as magnitude-weighted vector components, and the weather code by nearest node. `fill_nearest` then fills remaining water-cell gaps and reports every fill.
7. `_assemble` writes the dataset with CF-style attributes. Metadata such as `build_params`, `sources` and `fill_report` is stored as JSON-string attributes.

Adding a data source (e.g. the forecast layer) means adding a `Source` to `sources.py`. The pipeline iterates over `SOURCES`.

## Open-Meteo facts verified against the live API (do not "fix" these from memory)

- Use `cell_selection=nearest` for every source. The defaults (`land` for the archive, `sea` for the marine API) relocate points and create duplicate nodes.
- The marine API returns HTTP 200 with all-null values for dates outside coverage. Coverage is therefore checked locally (`Source.available_from`), and an all-null variable raises `CoverageError`.
- `wind_speed_unit=ms` also sets the unit of `ocean_current_velocity`.
- MFWAM is natively 3-hourly. The API returns it already interpolated to hourly.
- Free limits are 600/min, 5,000/h and 10,000/day weighted calls, with weight = locations × max(1, days/14) × max(1, vars/10). `DEFAULT_BUDGET` uses half of each limit.
- Data must carry the CC BY 4.0 attribution (`sources.ATTRIBUTION`).

## Testing conventions

`tests/conftest.py` provides the `fake_api` fixture, a `responses`-based fake for both endpoints. Marine values are null on GLOBE land points, and the fake's `value` function can be overridden. Pass `today=TODAY` (via `build_kwargs`) so date checks stay deterministic. Don't add tests that hit the real network.

Directions follow two conventions: wind, waves and swell give the direction they come **from**; currents give the direction they flow **to**. `u`/`v` are geographic east/north components of the motion.
