# formal-sailor

Sailing-drone simulator for the *Formal Methods in Robotics & AI* course project.

A sail drone patrols a bounded sea area, visits checkpoints inside time windows,
must never be lost, and returns to base for repair when a storm damages it. The
simulator runs on real historical weather and ocean data. On top of it we build
a simplified MDP and test a provably safe policy against it.

## Status

| Component | Status | Docs |
|---|---|---|
| Map builder: grid, land mask, wind, weather, waves, currents from Open-Meteo | done | [mapbuilder](doc/codedoc/mapbuilder.md) |
| Forecast layer: archived forecasts at several lead times | planned | [roadmap](doc/codedoc/roadmap.md) |
| Storm cells: thresholds on wind, gusts, waves | planned | [roadmap](doc/codedoc/roadmap.md) |
| Simulator engine and viewer: vessels, damage, manual control | first version | [engine](doc/codedoc/engine.md) |
| Planner: MDP abstraction, synthesis with a 95% return guarantee, runtime monitor, evaluation (original proposal) | first version | [planner](doc/codedoc/planner.md) |
| Receding-horizon planner: daily forecast MDP, loss bound δ, abort, GPU rollouts (updated proposal) | first version | [rhplan](doc/codedoc/rhplan.md) |

## Repository layout

```
src/simulator/          Python package (import name `simulator`)
  mapbuilder/           component 1: builds map datasets
  engine/               simulator engine: environment, vessels, simulation loop
  viewer/               interactive viewer and `sailor-sim` command
  planner/              MDP abstraction, synthesis, evaluation, `sailor-plan` command
  rhplan/               receding-horizon planner of the updated proposal, `sailor-rhplan` command
tests/                  pytest suite (network always mocked)
doc/codedoc/            code documentation (Markdown, Obsidian vault)
doc/reports/            course reports
scenarios/              mission scenarios for the planner (JSON)
results/                planner results (reports and figures)
scripts/                run_demo.sh, build_florida_2025.sh
data/                   gitignored: built maps (data/maps/) and the HTTP cache (data/cache/)
pyproject.toml          dependencies, `sailor-map`, `sailor-sim`, `sailor-plan`, `sailor-rhplan` commands, pytest config
CLAUDE.md               guidance for Claude Code in this repo
```

**New here?** The [user guide](doc/user-guide.md) walks from installation to a map, a
mission, a computed policy and watching it sail, step by step.

## Setup

Python 3.11 or newer.

```bash
python -m venv .venv            # or: uv venv
source .venv/bin/activate
pip install -e ".[dev]"         # or: uv pip install -e ".[dev]"
pytest                          # should pass without network access
```

## Quick start: build a map

A map is an N × N grid of square cells around a centre coordinate. It holds a
land/water mask and hourly wind, weather, waves, swell and ocean currents for a
date range (we use dates from 2025 onward). One cell is one future MDP state.

```bash
# Gulf of Mexico: 30 x 30 cells of 5 km, two weeks
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 26.5 --lon -91.0 --cell-km 5 --size 30
# Florida, Atlantic side (Gulf Stream on the east edge)
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 27.2 --lon -80.0 --cell-km 5 --size 30
# Virgin Islands
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 18.40 --lon -64.57 --cell-km 5 --size 30

# look at it
sailor-map preview data/maps/<map>.nc --time 2025-03-04T12:00
sailor-map animate data/maps/<map>.nc --every 3
```

Add `--dry-run` to see the fetch plan (number of API calls, extent, resolution
warning) without downloading anything. A first build of one of these maps
takes about 4 minutes. Rebuilding it is instant, because every API response is
cached in `data/cache/`.

From Python:

```python
from simulator.mapbuilder.build import build_map, load_map

ds = build_map("2025-03-01", "2025-03-14", lat=26.5, lon=-91.0, cell_km=5, size=30)
ds = load_map("data/maps/map_+26.50_-91.00_5km_N30_20250301-20250314_1h.nc")
ds.wind_speed.isel(time=0)      # xarray DataArray [y, x]
```

Every field in the output file is described in
[dataset-format](doc/codedoc/dataset-format.md).

## Quick start: sail a drone

```bash
sailor-sim view data/maps/<map>.nc            # Saildrone with a heading autopilot
sailor-sim view data/maps/<map>.nc --vessel saildrone-rudder --x -20 --y 10
sailor-sim view --synthetic                   # made-up map, no build needed
sailor-sim run data/maps/<map>.nc --heading 135 --hours 24   # headless
sailor-sim view data/maps/synthetic_season.nc --policy results/synthetic --start 2025-10-03   # the MDP policy sails
```

In the viewer, left/right steer (target heading or rudder), space pauses, `+`/`-`
change the simulation speed, `m` cycles wind/waves/current, `c` jumps to the
current and back, `h` shows the damage risk (and, with a policy, the return risk),
`r` restarts the run, and `z` zooms on the
vessel. With `--policy` the synthesised MDP policy of a `sailor-plan run` folder
sails a full mission instead: base, checkpoints, the runtime monitor's V_ret and
the policy's actions are shown live. Vessels, controls and the engine are described in
[engine](doc/codedoc/engine.md).

## Quick start: plan a mission

```bash
# synthetic season, no network (about 30 min per run on 6 cores)
sailor-plan synth-season data/maps/synthetic_season.nc
sailor-plan run data/maps/synthetic_season.nc --scenario scenarios/synthetic.json --out results/synthetic --workers 6

# the proposal's area off Florida: build 2025 month by month (one month per day of API quota)
scripts/build_florida_2025.sh
sailor-plan run data/maps/florida_2025.nc --scenario scenarios/florida.json --out results/florida --workers 6
```

`run` estimates the MDP from the map, synthesises the mission policy under the
return constraint, evaluates it against two baselines and writes
`report.md`, figures and `summary.json` into the output folder. See
[planner](doc/codedoc/planner.md).

## Documentation

The code documentation lives in [`doc/codedoc/`](doc/codedoc/index.md). It is
plain Markdown with Obsidian-style `[[links]]`: open `doc/codedoc` as a vault in
[Obsidian](https://obsidian.md) to follow links and see the graph, or read it
on GitHub.

| Start with | For |
|---|---|
| [index](doc/codedoc/index.md) | map of all notes |
| [architecture](doc/codedoc/architecture.md) | how the pieces fit, design decisions |
| [conventions](doc/codedoc/conventions.md) | array order, direction conventions, units, time. Read before working with the data |
| [dataset-format](doc/codedoc/dataset-format.md) | the map file, the contract between components |
| [open-meteo](doc/codedoc/open-meteo.md) | data sources, coverage, rate limits, API quirks |
| [testing](doc/codedoc/testing.md) | running and writing tests |

There is one note per Python module (for example
[mapbuilder.grid](doc/codedoc/mapbuilder.grid.md)). When you change a module,
update its note in the same commit.

## Tests

```bash
pytest                                   # everything, ~4 s
pytest tests/test_build.py -k cache      # a subset
```

The tests never touch the network: a fake Open-Meteo server
(`tests/conftest.py`) answers all requests. See
[testing](doc/codedoc/testing.md).

## Data and licence

Weather and marine data come from [Open-Meteo.com](https://open-meteo.com/)
(models: ECMWF IFS, Météo-France MFWAM and SMOC) under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Every map file
carries this attribution, and reports or slides that show the data must credit
Open-Meteo. The free API is for non-commercial use and is rate limited; the
builder stays at half the limits. Land/water comes from the GLOBE 1 km dataset
via [`global-land-mask`](https://pypi.org/project/global-land-mask/).
