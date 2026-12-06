# formal-sailor

Sailing-drone simulator for the *Formal Methods in Robotics & AI* course project.

A sail drone patrols a bounded sea area, visits checkpoints inside time windows,
must never be lost, and returns to base for repair when a storm damages it. The
simulator runs on real historical weather and ocean data. On top of it we build
a simplified MDP and test a provably safe policy against it.

## Status

| Component | Status | Docs |
|---|---|---|
| Map builder: grid, land mask, wind, weather, waves, currents from Open-Meteo or Copernicus (ERA5 + Copernicus Marine) | done | [mapbuilder](doc/codedoc/mapbuilder/mapbuilder.md) |
| Forecast layer: archived GFS wind forecasts at lead days 0–3 (`sailor-map forecasts`); waves and currents planned | first version | [mapbuilder.forecasts](doc/codedoc/mapbuilder/mapbuilder.forecasts.md) |
| Storm cells: thresholds on wind, gusts, waves | planned | [roadmap](doc/codedoc/guides/roadmap.md) |
| Simulator engine and viewer: vessels, damage, manual control | first version | [engine](doc/codedoc/engine/engine.md) |
| Planner: MDP abstraction, synthesis with a 95% return guarantee, runtime monitor, evaluation (original proposal) | first version | [planner](doc/codedoc/planner/planner.md) |
| Receding-horizon planner: daily forecast MDP, loss bound δ, abort, GPU rollouts (updated proposal) | first version | [rhplan](doc/codedoc/rhplan/rhplan.md) |
| Policy evaluation: policy vs baselines over maps × seeds, metrics registry, PDF report (`eval-policy`) | first version | [evaluation](doc/codedoc/evaluation/evaluation.md) |

## Repository layout

```
src/simulator/          the simulator (import name `simulator`)
  mapbuilder/           component 1: builds map datasets, `sailor-map` command
  engine/               environment, vessels, simulation loop, batch/GPU copies of the physics
  mapgen/               map generators, no network: synthetic maps, test maps (`eval-maps`), best paths
  viewer/               interactive viewer and `sailor-sim` command
  utils/                helpers shared by the simulator and the planners (angles, process pools, statistics, ...)
  evaluation/           policy evaluation and PDF report, `eval-policy` command
src/planners/           the planners (import name `planners`); they use the simulator, never the reverse
  planner/              MDP abstraction, synthesis, evaluation, `sailor-plan` command
  rhplan/               receding-horizon planner of the updated proposal, `sailor-rhplan` command (base/, extensions/)
  baselines/            policy parent class and baseline policies, shared by the planners
  utils/                reusable parts of the planners: forecasts, geometry
tests/                  pytest suite (network always mocked)
doc/codedoc/            code documentation (Markdown, one sub folder per package)
doc/reports/            course reports
scripts/                run_demo.sh, build_florida_2025.sh
data/                   gitignored except scenarios/
  scenarios/            mission scenarios for the planners (JSON, tracked)
  maps/                 built maps
  cache/                the HTTP cache
  results/              planner results (reports, figures, models), local only
pyproject.toml          dependencies, `sailor-map`, `sailor-sim`, `sailor-plan`, `sailor-rhplan`, `eval-policy` commands, pytest config
CLAUDE.md               guidance for Claude Code in this repo
```

**New here?** The [user guide](doc/codedoc/guides/user-guide.md) walks from installation to a map, a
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
from simulator.mapbuilder.build import build_map
from simulator.utils.maps import load_map

ds = build_map("2025-03-01", "2025-03-14", lat=26.5, lon=-91.0, cell_km=5, size=30)
ds = load_map("data/maps/map_+26.50_-91.00_5km_N30_20250301-20250314_1h.nc")
ds.wind_speed.isel(time=0)      # xarray DataArray [y, x]
```

Every field in the output file is described in
[dataset-format](doc/codedoc/reference/dataset-format.md).

### Large maps: Copernicus bulk download

Open-Meteo charges per location, so maps of thousands of km exceed its free
quota. `--provider copernicus` instead downloads whole boxes: ERA5 for weather
(0.25°) and Copernicus Marine for waves and currents (the same models
Open-Meteo serves). It needs the optional packages and two free accounts:

```bash
uv pip install -e ".[copernicus]"
copernicusmarine login                      # Copernicus Marine account
# CDS account: accept the ERA5 licence, then put url + key into ~/.cdsapirc
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 18.40 --lon -64.57 \
    --cell-km 20 --size 100 --provider copernicus     # 2000 x 2000 km, 3 downloads
```

Copernicus maps have no `weather_code` and carry the Copernicus attribution.
Details: [mapbuilder.copernicus](doc/codedoc/mapbuilder/mapbuilder.copernicus.md).

## Quick start: sail a drone

```bash
sailor-sim view data/maps/<map>.nc            # Saildrone with a heading autopilot
sailor-sim view data/maps/<map>.nc --vessel saildrone-rudder --x -20 --y 10
sailor-sim view --synthetic                   # made-up map, no build needed
sailor-sim run data/maps/<map>.nc --heading 135 --hours 24   # headless
sailor-sim view data/maps/synthetic_season.nc --policy data/results/synthetic --start 2025-10-03   # the MDP policy sails
```

The viewer has switches for the background field (wind, waves, current, damage
risk, none) and for each overlay (track, no-go cone, cell grid, damage risk, ...),
and a control area with the buttons and sliders the vessel defines (for the
Saildrone: heading −/+5°, tack, N/E/S/W). Keys: left/right steer, `t` tacks, space
pauses, `+`/`-` change the simulation speed, `m` cycles the background, `c` jumps
to the current and back, `h` shows the damage risk (and, with a policy, the return
risk), `r` restarts the run, `z` zooms. With `--policy` the synthesised policy of a
`sailor-plan run` or `sailor-rhplan run` folder sails a full mission instead: base,
checkpoints, the runtime monitor and the policy's actions are shown live. Vessels,
controls and the engine are described in [engine](doc/codedoc/engine/engine.md) and the
viewer in [viewer.app](doc/codedoc/viewer/viewer.app.md).

## Quick start: plan a mission

```bash
# synthetic season, no network (about 30 min per run on 6 cores)
sailor-plan synth-season data/maps/synthetic_season.nc
sailor-plan run data/maps/synthetic_season.nc --scenario data/scenarios/synthetic.json --out data/results/synthetic --workers 6

# the proposal's area off Florida: build 2025 month by month (one month per day of API quota)
scripts/build_florida_2025.sh
sailor-plan run data/maps/florida_2025.nc --scenario data/scenarios/florida.json --out data/results/florida --workers 6
```

`run` estimates the MDP from the map, synthesises the mission policy under the
return constraint, evaluates it against two baselines and writes
`report.md`, figures and `summary.json` into the output folder. See
[planner](doc/codedoc/planner/planner.md).

## Evaluate a policy against baselines

```bash
uv pip install --python .venv -e ".[eval]"     # the PDF also needs quarto (https://quarto.org) and LaTeX (quarto install tinytex)
eval-policy --policy data/results/coarse_test/fine --config data/scenarios/eval_maps.yaml --baselines waypoint,isochrone,naive --workers 6
POLICY=data/results/coarse_test/coarse050 scripts/eval_policies.sh review   # review one policy (dev)
scripts/eval_policies.sh            # every receding-horizon configuration on eval_maps.yaml, one run each (dev)
scripts/eval_policies.sh full       # the same with 10 runs per policy and map
bash data/results/eval/eval_maps-dev/watch.sh two_gaps 0   # watch a run in the viewer
```

The YAML config lists what to evaluate on: the maps (with sha256), seeds,
start times and metrics (`data/scenarios/eval_maps.yaml`: the test maps, the
four known-optimal benchmarks and Melissa). The flags choose who sails: `--policy`, more policy configurations
with `--compare NAME=FOLDER` and `--settings "NAME={window_days: 5}"`, and the
comparison controllers with `--baselines` (or `all`), and `--preset` how many
runs: `dev` (default) one per agent and map, `full` ten (the departures in
turn, a new seed each). Every run can be re-sailed in the viewer with all agents
side by side: `bash <output folder>/watch.sh MAP_ID RUN`. Trajectories and metrics
go to `data/results/eval/<config name>-<policy folder>/`, the PDF report to
`doc/reports/policyreport/<that folder name>.pdf`. The report reviews the policy:
how it behaves, how much compute it needs, how it compares with every policy
an earlier evaluation in `data/results/eval/` sailed (absorbed automatically,
labelled with their commit) and how it works inside. Write notes, and your own
Python figures, in `report/notes/*.qmd` of the output folder; each appears in
the section it is about. Rerun with `--skip-run` to
regenerate the PDF. Baselines are sailed once and cached in
`data/results/eval/_baselines/` for every later evaluation. See
[evaluation](doc/codedoc/evaluation/evaluation.md).

`eval-maps` writes twelve synthetic maps that each test one sailing behaviour
(route choice from the forecast, risk, storm timing, beating upwind, keeping off
a reef, cutting bends as far as the loss bound allows, slaloming between storms, turning back on news,
and the four known-optimal benchmarks of the receding-horizon planner)
with their scenarios and `data/scenarios/eval_testmaps.yaml`, a development
benchmark: every departure of a map and seeds 0..9 (`--preset dev` sails one run per map). `eval-maps --play all` shows
every map with its expected best path; see [mapgen.testmaps](doc/codedoc/mapgen/mapgen.testmaps.md).

## Documentation

The code documentation lives in [`doc/codedoc/`](doc/codedoc/README.md). It is
plain Markdown with relative links, one sub folder per package plus `guides/`
and `reference/`. Read it on GitHub or in any editor, or open `doc/codedoc` as a
vault in [Obsidian](https://obsidian.md) to see the graph.

| Start with | For |
|---|---|
| [index](doc/codedoc/README.md) | map of all notes |
| [architecture](doc/codedoc/guides/architecture.md) | how the pieces fit, the simulator/planners split, design decisions |
| [conventions](doc/codedoc/reference/conventions.md) | array order, direction conventions, units, time. Read before working with the data |
| [dataset-format](doc/codedoc/reference/dataset-format.md) | the map file, the contract between components |
| [open-meteo](doc/codedoc/reference/open-meteo.md) | data sources, coverage, rate limits, API quirks |
| [testing](doc/codedoc/reference/testing.md) | running and writing tests |

There is one note per Python module (for example
[mapbuilder.grid](doc/codedoc/mapbuilder/mapbuilder.grid.md)). When you change a module,
update its note in the same commit.

## Tests

```bash
pytest                                   # the fast tests (skips @pytest.mark.slow)
pytest -m slow                           # the slow ones (~6 min); pytest -m "" runs everything
pytest tests/test_build.py -k cache      # a subset
```

The tests never touch the network: a fake Open-Meteo server
(`tests/conftest.py`) answers all requests. See
[testing](doc/codedoc/reference/testing.md).

## Data and licence

Weather and marine data come from [Open-Meteo.com](https://open-meteo.com/)
(models: ECMWF IFS, Météo-France MFWAM and SMOC) under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Every map file
carries this attribution, and reports or slides that show the data must credit
Open-Meteo. The free API is for non-commercial use and is rate limited; the
builder stays at half the limits. Land/water comes from the GLOBE 1 km dataset
via [`global-land-mask`](https://pypi.org/project/global-land-mask/).
