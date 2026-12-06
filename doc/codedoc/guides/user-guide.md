# User guide: from zero to a sailing policy

This guide is for people who have never used formal-sailor. It walks through the whole
workflow with commands you can copy:

1. [Install](#1-install-once) (once)
2. [A first look without internet](#2-a-first-look-without-internet)
3. [Get a map](#3-get-a-map) (download real weather, or make a synthetic one)
4. [Describe a task](#4-describe-a-task-the-scenario-file) (base and checkpoints)
5. [Compute a policy](#5-compute-a-policy)
6. [Watch the policy sail](#6-watch-the-policy-sail-in-the-viewer)
7. [A complete example](#7-a-complete-example-hurricane-erin)
8. [Troubleshooting](#8-troubleshooting)

The code documentation in [`doc/codedoc/`](../README.md) explains how everything
works inside. You don't need it to use the tools.

## What the tools do

A **sailing drone** (modelled on a Saildrone) must visit a list of **checkpoints** in
order, starting from a **base**, without being lost. The drone is lost if storm damage
destroys it, or if it runs aground or leaves the map. The weather is real: hourly wind,
gusts, waves, swell and currents downloaded for a sea area and a date range.

A **policy** is the drone's decision rule: which way to sail, given where it is, how
damaged it is and how far along the mission it is. The project has four commands:

| Command | What it does |
|---|---|
| `sailor-map` | downloads weather for a sea area into a **map file** (`.nc`), and shows it |
| `sailor-rhplan` | computes the **receding-horizon policy** (the updated proposal): every day it plans the next days on that day's forecast, keeping the chance of losing the drone below a bound δ |
| `sailor-plan` | the **original planner** (first proposal): one plan for the whole mission, with checkpoint time windows and a weather model learned from past weather |
| `sailor-sim` | the **viewer**: sail the drone yourself, or watch one or several policies sail a mission |

Positions are always given in **km from the centre of the map**: x to the east, y to the
north. On every map image the axes show these coordinates.

## 1. Install (once)

You need Python 3.11 or newer. In the repository folder:

```bash
python -m venv .venv
source .venv/bin/activate          # on Windows: .venv\Scripts\activate
pip install -e ".[dev]"            # installs the four commands
pytest                             # optional check: all tests should pass
```

Optional, for planning on the graphics card (much faster on Apple Silicon Macs and on
NVIDIA cards; Intel Arc and Core Ultra graphics work through PyTorch's XPU build):

```bash
pip install -e ".[gpu]"            # installs PyTorch (Apple MPS, NVIDIA CUDA)
pip install torch --index-url https://download.pytorch.org/whl/xpu   # Intel GPUs instead
```

Every new terminal needs `source .venv/bin/activate` again before the commands work.

## 2. A first look without internet

Open the viewer on a small made-up map and sail the drone yourself:

```bash
sailor-sim view --synthetic
```

A window opens with the map on the left (land in brown, arrows for the wind) and the
drone's state on the right. Steer with the keys:

| Key | Action |
|---|---|
| ← / → | turn the target heading 5° left / right |
| space | pause / resume |
| `+` / `-` | faster / slower simulation |
| `m` | change the background: wind, waves, current, risk |
| `c` | show the current (again: back) |
| `h` | risk overlays (damage risk; with a policy also the planner's loss risk) |
| `z` | zoom on the drone, or back to the whole map |
| `r` | restart |

The red cone in the polar plot (top right) is the **no-go zone**: the drone cannot sail
closer than 45° to the wind. To go upwind it has to zig-zag (tack).

## 3. Get a map

A map is a square of N × N cells around a centre point, for a range of days, with hourly
weather in every cell.

### Option A: a synthetic map (no internet, good for trying things out)

```bash
sailor-plan synth-season data/maps/synthetic_season.nc --size 20 --days 183
```

This makes a 20 × 20 map of 5 km cells for 183 days from 1 June 2025, with a coast in the
west and storms. The ready-made scenarios `data/scenarios/rh_synthetic.json` and
`data/scenarios/synthetic.json` are written for it.

### Option B: real weather from Open-Meteo

1. **Choose** a centre (latitude, longitude), a cell size, a size N and dates. The map
   covers N × cell size km in each direction.
2. **Check the cost first** with `--dry-run`. It downloads nothing and prints how many API
   calls the map needs:

   ```bash
   sailor-map build --start 2025-08-10 --end 2025-08-23 --lat 18.4 --lon -64.57 \
       --cell-km 5 --size 40 --dry-run
   ```

   The free Open-Meteo quota is limited (the tool keeps below 2 500 calls per hour and
   5 000 per day). The cost grows with the **area** and the **number of days**, not with
   the cell size: a 300 km map costs about twice a 200 km one.
3. **Build** it (the same command without `--dry-run`). A 200 km map of two weeks takes a
   few minutes. The file appears in `data/maps/`, with a name like
   `map_+18.40_-64.57_5km_N40_20250810-20250823_1h.nc`. Every download is cached in
   `data/cache/`, so building the same map again is instant and free.
4. **Look at it**:

   ```bash
   sailor-map preview data/maps/<map>.nc --time 2025-08-16T12:00   # one PNG next to the map
   sailor-map animate data/maps/<map>.nc --every 3                  # a GIF of the whole period
   ```

   Use the preview image to choose your base and checkpoints: read the km coordinates off
   its axes.

Tips:

- Marine data exists from October 2021 (waves) and January 2022 (currents). Use dates from 2022 or later.
- **Cell size**: 5 km resolves islands and channels; 20 km suits areas of 1 000 km or more.
  The planner's cost grows with the number of water cells. Up to about 3 500 cells (60 × 60)
  is comfortable.
- A drone makes roughly **100 to 200 km a day**. Plan missions that fit into the map's
  dates.

### Optional: real forecasts

By default the planner plans on **made-up forecasts**: the real weather plus errors that
grow with the lead time. To plan on the wind forecasts that were really issued at the
time (NOAA GFS, available from 2024), download them for your map:

```bash
sailor-map forecasts data/maps/<map>.nc --dry-run     # cost (a few hundred calls)
sailor-map forecasts data/maps/<map>.nc               # writes <map>_forecasts.nc
```

and point the scenario at that file (see the `forecast` field below). Waves and currents
have no archived forecasts; they stay made-up.

## 4. Describe a task: the scenario file

A **scenario** is a small JSON file in `data/scenarios/` that says where the drone starts, which
checkpoints it must visit, and how to plan. Copy an existing one, for example
`data/scenarios/rh_virgin_islands_erin.json`, and change it:

```json
{
  "comment": "anything you like, ignored by the program",
  "name": "my first mission",
  "base_xy_km": [-32.5, -17.5],
  "checkpoints": [
    {"x_km": -12.5, "y_km": 22.5},
    {"x_km": 47.5, "y_km": 37.5},
    {"x_km": 52.5, "y_km": -7.5}
  ],
  "window_days": 2,
  "max_days": 7,
  "delta": 0.05,
  "forecast": {"kind": "synthetic", "seed": 0},
  "test": ["2025-08-13", "2025-08-15"],
  "start_every_h": 24
}
```

| Field | Meaning | Good first value |
|---|---|---|
| `base_xy_km` | start (and harbour, where damage is repaired), km from the map centre | a sea cell near land |
| `checkpoints` | visited **in this order**; at most 10 | 3 to 5, in the sea |
| `window_days` | how many days ahead each daily plan looks | 2 or 3 |
| `max_days` | the mission fails after this many days | 7 to 10 |
| `delta` | the accepted chance of losing the drone per planning window | 0.05 (5 %) |
| `test` | first and last **departure** date of the missions to evaluate | inside the map's dates |
| `start_every_h` | hours between departures in that period | 24 |
| `forecast` | `{"kind": "synthetic"}` (made-up errors), `{"kind": "perfect"}` (the forecast is exactly right) or `{"kind": "archive", "archive": "data/maps/<map>_forecasts.nc"}` (real forecasts) | `synthetic` |

Rules of thumb:

- A base or checkpoint on land is **moved to the nearest sea cell**. The program prints a
  `note:` when it does.
- Each departure needs `max_days + window_days` days of map after it. If the `test` dates
  are too late, fewer missions are run, or the run stops with an error. Example: a 14-day map with
  `max_days: 7` and `window_days: 2` allows departures in the first 4 to 5 days.
- Upwind legs are slow: the drone has to tack. Downwind legs are fast.
- All other settings (headings, step length, rollouts, the safety margin `synth_delta`,
  `coarsen`, …) have sensible defaults. They are listed in
  [`rhplan.base.config`](../rhplan/rhplan.base.config.md).

## 5. Compute a policy

### Quick check: one planning window

Before the full run, check that the task makes sense:

```bash
sailor-rhplan plan data/maps/<map>.nc --scenario data/scenarios/my_first_mission.json --issue 2025-08-13
```

This builds and solves the plan for the forecast issued on that day (seconds to a minute).
It prints, among others:

- `V_safe(s0)`: the best possible chance of not losing the drone. If it is below 1 − δ,
  the planner would **abort** (stay safe instead of pursuing the mission).
- `Pr(mission in window)`: the chance to finish within this window. 0 is normal for long
  missions: the plan then heads for the reachable spot closest to the next checkpoint.
- `Pr(lost in window)`: must be at most the bound shown.

### The full run: policy plus evaluation

```bash
sailor-rhplan run data/maps/<map>.nc --scenario data/scenarios/my_first_mission.json \
    --out data/results/my_first_mission --workers 6
```

What happens:

1. One plan model is built for every day's forecast (with a GPU, 2 to 30 s each).
2. For every departure in `test`, the drone sails the whole mission with daily replanning,
   at three levels: **a** inside the planner's own model, **b** with the forecast as the
   weather, **c** in the real recorded weather (the one that matters).
3. The same missions are sailed by the **comparison policies**: `waypoint` (straight to the
   checkpoint), `threshold` (avoids forecast gusts and big waves), `isochrone` (the fastest
   route on the same forecast, as routing software computes it), `line-following` (the standard
   controller from robotic sailing, Jaulin & Le Bars) and `naive` (straight to
   the checkpoint, tacks every 2 hours, steers clear of land).
   Two published routers can join on request: `--controllers rh-policy,gweatherrouting,isochrone`
   after `pip install -e ".[routing]"` (GWeatherRouting's router), and `opencpn` with an
   OpenCPN install (see [baselines.opencpn](../baselines/baselines.opencpn.md)).

Typical times on a laptop: 2 to 20 minutes. The results folder contains:

| File | Content |
|---|---|
| `report.md` | **start here**: success and loss rates per policy and level, mission times, notes |
| `missions.csv` | one line per mission: outcome, checkpoints reached, hours, why it was lost |
| `tracks.png` | the routes of the first mission, one colour per policy |
| `value_maps.png`, `regions.png`, `policy.png` | where the planner thinks it is safe, and what it does there |
| `summary.json` | all numbers, and the scenario used (the viewer reads it) |
| `models/` | the cached plan models (large; rebuilt when missing) |

The whole `data/results/` folder is gitignored: results stay on your machine. Share a run by sending its folder (without `models/`), or by its scenario file and command, which reproduce it.

Useful options: `--controllers rh-policy,naive` (only these policies), `--levels c` (only
the real weather; much faster), `--max-missions 2` (fewer departures),
`--deltas 0.01,0.05,0.2` (also compare several loss bounds).

## 6. Watch the policy sail in the viewer

```bash
sailor-sim view data/maps/<map>.nc --policy data/results/my_first_mission --start 2025-08-13
```

The map must be the one the policy was computed on. `--start` picks the departure; without
it the first test departure is used. The info panel shows the mission time, the next
checkpoint, the forecast in use, the policy's action, the **monitor** (whether the drone is
in the planner's safe region, or following the safest policy) and the plan's chances.
Press `h` to see the planner's loss risk on the map.

**Compare policies side by side** in one window, one coloured boat each:

```bash
# the planner and the five comparison policies
sailor-sim view data/maps/<map>.nc --policy data/results/my_first_mission --baselines --start 2025-08-13

# two planner runs (e.g. made-up vs real forecasts), plus the comparison policies
sailor-sim view data/maps/<map>.nc --policy data/results/run_a --policy data/results/run_b --baselines
```

A boat turns pale when its mission has ended. `r` restarts all boats.

**Save a picture instead of opening a window** (e.g. on a server):

```bash
sailor-sim view data/maps/<map>.nc --policy data/results/my_first_mission --steps 3000 --snapshot out.png
```

`--steps` counts simulator steps of 60 s (3 000 steps ≈ 50 hours).

### Review a change to the policy

Changed the planner or one of its settings? `eval-policy` sails the changed policy on 13 fixed maps (the eight behaviour test maps, the four known-optimal benchmarks and Hurricane Melissa) beside the comparison policies, and writes a PDF review: how the policy behaves, how much compute it needs, how it compares with every policy tested before, and how it works inside. It needs `.[eval]`, Quarto and LaTeX (`quarto install tinytex`).

```bash
eval-maps                                           # once: the test maps
POLICY=data/results/coarse_test/coarse050 scripts/eval_policies.sh review         # 13 episodes (one per map)
POLICY=data/results/coarse_test/fine SETTINGS="{window_days: 3}" NAME=w3 \
    scripts/eval_policies.sh review full --workers 4                            # 130 episodes
```

Policies of earlier evaluations in `data/results/eval/` join the report without sailing again, labelled with the commit they sailed with. Write what changed in `report/notes/change.qmd` and your verdict in `notes/verdict.qmd` of the output folder, add your own Python figures to `notes/inside.qmd`, then rerun with `--skip-run` to remake the PDF. Details: [evaluation](../evaluation/evaluation.md).

## 7. A complete example: Hurricane Erin

Hurricane Erin passed north of the Virgin Islands on 16 to 17 August 2025. These commands
reproduce the comparison in `data/results/rh_virgin_islands_erin_storm`:

```bash
source .venv/bin/activate

# 1. map: 200 x 200 km around the Virgin Islands, 10-23 Aug 2025 (about 2 200 API calls)
sailor-map build --start 2025-08-10 --end 2025-08-23 --lat 18.4 --lon -64.57 --cell-km 5 --size 40 --dry-run
sailor-map build --start 2025-08-10 --end 2025-08-23 --lat 18.4 --lon -64.57 --cell-km 5 --size 40
sailor-map preview data/maps/map_+18.40_-64.57_5km_N40_20250810-20250823_1h.nc --time 2025-08-16T12:00

# 2. task: data/scenarios/rh_virgin_islands_erin.json (already in the repository)

# 3. policy and evaluation (about 2 minutes with a GPU)
sailor-rhplan run data/maps/map_+18.40_-64.57_5km_N40_20250810-20250823_1h.nc \
    --scenario data/scenarios/rh_virgin_islands_erin.json --out data/results/my_erin --workers 6

# 4. watch it sail through the storm next to the comparison policies
sailor-sim view data/maps/map_+18.40_-64.57_5km_N40_20250810-20250823_1h.nc \
    --policy data/results/my_erin --baselines --start 2025-08-13

# optional: the same with the real GFS forecasts of that week
sailor-map forecasts data/maps/map_+18.40_-64.57_5km_N40_20250810-20250823_1h.nc
sailor-rhplan run data/maps/map_+18.40_-64.57_5km_N40_20250810-20250823_1h.nc \
    --scenario data/scenarios/rh_virgin_islands_erin_gfs.json --out data/results/my_erin_gfs --workers 6
```

Without internet, use the synthetic map instead:

```bash
sailor-plan synth-season data/maps/synthetic_season.nc --size 20 --days 183
sailor-rhplan run data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --out data/results/my_demo --workers 6
sailor-sim view data/maps/synthetic_season.nc --policy data/results/my_demo --baselines --start 2025-10-21
```

### The original planner

The first proposal's planner works the same way, with its own scenario format (checkpoints
have time windows `open_h` / `close_h`, and the drone must return home):

```bash
sailor-plan run data/maps/synthetic_season.nc --scenario data/scenarios/synthetic.json --out data/results/my_plan --workers 6
sailor-sim view data/maps/synthetic_season.nc --policy data/results/my_plan
```

It learns its weather model from a training period (`train` in the scenario), so the map
needs months of data. Its model is much larger, so expect tens of minutes to hours. Both
planners can sail side by side in the viewer (repeat `--policy`).

## 8. Troubleshooting

| Problem | What to do |
|---|---|
| `command not found: sailor-map` | activate the environment: `source .venv/bin/activate` |
| the build stops with a quota or `BudgetExceeded` message | the map is too large for the daily quota: make it smaller, use fewer days, or split the dates over two days (finished parts stay cached) |
| `requested dates are outside the data coverage` | choose later dates (marine data from late 2021; real forecasts from 2024); the end date must be before today |
| `note: base at (…) is not a water cell; moved to …` | not an error: the point was on land and was moved to the nearest sea cell |
| `no mission fits into the test period and the map` | the `test` dates leave no room: each departure needs `max_days + window_days` days of map after it |
| every mission ends in `timeout` | the mission is too long for `max_days`; the drone makes about 100 to 200 km a day, less upwind |
| `start time is outside the map's time range` | `--start` must lie inside the map's dates |
| `--policy needs the map the policy was synthesised on` | open the viewer with the same map as the run |
| plan models take long to build | install the GPU extra (`pip install -e ".[gpu]"`); or reduce the map, `samples_side`, or `window_days` |
| a policy runs aground right next to an island | a known limit: the planner only knows which cell the drone is in, not where inside it. Smaller cells help |
| the viewer window does not open | run it from a normal terminal on your desktop (not over SSH), or use `--snapshot` |

## Data licence

Open-Meteo data is CC BY 4.0 and Copernicus data has its own licence terms. The
attribution is stored in every map and shown on every figure. Keep it when you share
results.
