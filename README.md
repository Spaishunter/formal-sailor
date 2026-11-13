# formal-sailor

Sailing-drone simulator for the *Formal Methods in Robotics & AI* final project.
A sail drone patrols a bounded sea area, visits checkpoints inside time windows,
must never be lost, and returns to base for repair after storm damage. A
simplified MDP and a provably safe policy will be built on top of the simulator.

This README covers component 1, the **map builder**: it turns a centre
coordinate, a cell size, a map size and a date range into one self-contained
NetCDF dataset with a land/water mask and hourly wind, weather, waves, swell and
ocean currents from [Open-Meteo](https://open-meteo.com/).

## Install

Python 3.11 or newer.

```bash
python -m venv .venv            # or: uv venv
source .venv/bin/activate
pip install -e ".[dev]"         # or: uv pip install -e ".[dev]"
pytest                          # 47 tests, network fully mocked
```

## Build a map

```bash
sailor-map build --start 2025-03-01 --end 2025-03-14 \
                 --lat <LAT> --lon <LON> --cell-km 5 --size 30 [--step-hours 1]
```

Starter regions (30 x 30 cells of 5 km = 150 km square, 14 days):

```bash
# Gulf of Mexico
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 26.5 --lon -91.0 --cell-km 5 --size 30
# Florida, Atlantic side (Gulf Stream on the east edge)
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 27.2 --lon -80.0 --cell-km 5 --size 30
# Virgin Islands
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 18.40 --lon -64.57 --cell-km 5 --size 30
```

The same thing from Python:

```python
from simulator.mapbuilder.build import build_map, load_map

ds = build_map("2025-03-01", "2025-03-14", lat=26.5, lon=-91.0, cell_km=5, size=30)
ds = load_map("data/maps/map_+26.50_-91.00_5km_N30_20250301-20250314_1h.nc")
```

Useful options: `--dry-run` prints the fetch plan without fetching anything,
`--out PATH` picks the file name (default `data/maps/<auto>.nc`),
`--land-threshold` changes the mixed-cell rule (default 0.5), and `--step-hours`
sets the time step (default 1 h, the native resolution).

Before fetching, the builder prints the plan: grid extent, the number of API
requests and weighted calls still needed (cached ones excluded), and the ratio
of cell size to source resolution. If your cells are finer than the source data
(below 1), it prints a warning.

### Preview and animation

```bash
sailor-map preview data/maps/<map>.nc --time 2025-03-05T12:00   # or --index 100
sailor-map animate data/maps/<map>.nc --every 3                 # .gif; use --out x.mp4 if ffmpeg is installed
```

Panels: land fraction and mask boundary, wind speed and direction, significant
wave height and propagation direction, surface current speed and direction.

## Data sources and limits

| Group | API | Model | Native grid | Available from |
|---|---|---|---|---|
| wind, weather | `archive-api.open-meteo.com/v1/archive` | `ecmwf_ifs` (ECMWF IFS HRES) | ~9 km (O1280 reduced Gaussian) | 2017-01-01 |
| waves, swell | `marine-api.open-meteo.com/v1/marine` | `meteofrance_wave` (MFWAM) | 1/12 deg (~9 km), natively 3-hourly | 2021-10-01 |
| currents | `marine-api.open-meteo.com/v1/marine` | `meteofrance_currents` (SMOC) | 1/12 deg (~9 km), hourly | 2022-01-01 |

The project uses dates from 2025 onward. Only past days can be requested: the
end date must be at most yesterday (UTC). Dates outside a source's coverage
fail before any network call, with a message naming the variables and the
available range. The marine API itself returns empty data rather than an error
in that case, which is why the builder checks coverage itself.

**How fetching works**

* We never make one request per cell. Each source is sampled on a lattice that
  matches its native grid, covering the map plus one node of margin. Then the
  lattice is interpolated onto the cell centres.
* Each HTTP request carries up to 100 locations.
* Responses are cached forever in `data/cache/open_meteo.sqlite`, so
  rebuilding the same map makes zero network calls. Delete the file to refetch.
* Failed requests are retried with exponential backoff on 429/5xx, honouring
  `Retry-After`.
* Calls are paced to half the free non-commercial limits: 300/min, 2,500/h and
  5,000/day weighted calls.
* Open-Meteo weighs each request as locations × max(1, days/14) ×
  max(1, variables/10). A 30 × 30 map of 5 km cells over 14 days costs about
  1,350 weighted calls (15 requests, about 4 minutes of pacing). Weight grows
  with the square of the map extent, so 20 km cells (600 km square) need about
  16,000 calls. The builder refuses that and asks for a smaller map or a
  shorter period.
* Currents: Open-Meteo states the ~8 km current models are "not suitable for
  coastal navigation".

**Attribution:** weather and marine data by [Open-Meteo.com](https://open-meteo.com/),
licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Every
dataset carries this in its `attribution` attribute, and the preview images
include it too.

## Output dataset

One NetCDF4 file per map; `load_map(path)` returns an `xarray.Dataset`.

**Dimensions**

* `time`: valid time in UTC, starting at `start` 00:00 and spaced by `step_hours`.
* `y`, `x`: cell rows and columns. Row 0 is the southernmost row and column 0
  the westernmost, so arrays are indexed `[time, y, x]`.

### Coordinates

| Name | Dims | Units | Meaning |
|---|---|---|---|
| `time` | time | UTC | valid time |
| `x`, `y` | x / y | km | cell-centre position east / north of the map centre in the map projection |
| `lat`, `lon` | y, x | degrees | cell-centre latitude / longitude |

**Grid and projection.** The grid is drawn on an azimuthal equidistant (AEQD)
projection centred on the map centre (WGS84), so every cell is exactly
`cell_km` × `cell_km` in projected km. The tests check that the spacing
between neighbouring centres measured on the ellipsoid is within 0.5% of
`cell_km`, even for a 600 km map.

The attributes `grid_crs_proj4`, `grid_crs_wkt`, `grid_cell_km`,
`grid_size`, `grid_extent_km`, `grid_centre_lat` and `grid_centre_lon` describe
the grid. Use `GridSpec(lat0, lon0, cell_km, size).project(lat, lon)` to map a
position to km.

### Land

| Name | Dims | Units | Meaning |
|---|---|---|---|
| `land_fraction` | y, x | 1 | share of the cell that is land. Sampled on a k × k sub-grid per cell from the GLOBE 1 km mask, with sample spacing ≤ 0.5 km and 5 ≤ k ≤ 40 |
| `land_mask` | y, x | bool | **impassable land**: `land_fraction > land_threshold` (default 0.5, i.e. majority land). The rule is stored in the variable's `rule` attribute |

### Wind and weather (ECMWF IFS, defined on every cell)

| Name | Units | Meaning |
|---|---|---|
| `wind_speed` | m s-1 | wind speed at 10 m |
| `wind_direction` | degree | direction the wind comes **from**, clockwise from north |
| `wind_u`, `wind_v` | m s-1 | eastward / northward components of the air motion, derived from speed and direction |
| `wind_gusts` | m s-1 | wind gusts at 10 m |
| `pressure_msl` | hPa | mean sea-level pressure |
| `precipitation` | mm | total over the preceding step. With `step_hours > 1`, the first step only covers the hour ending at 00:00 |
| `weather_code` | WMO code | weather interpretation code (0 clear … 95–99 thunderstorm). Taken from the nearest source node, never interpolated |

### Waves, swell, currents (Météo-France, water cells only)

| Name | Units | Meaning |
|---|---|---|
| `wave_height` | m | significant height of the total sea (wind waves + swell) |
| `wave_direction` | degree | mean direction waves come **from**, clockwise from north |
| `wave_period` | s | mean wave period |
| `swell_height` | m | significant swell height |
| `swell_direction` | degree | direction the swell comes **from** |
| `swell_period` | s | mean swell period |
| `current_speed` | m s-1 | surface current speed |
| `current_direction` | degree | direction the current flows **to**, clockwise from north (oceanographic convention, the opposite of wind) |
| `current_u`, `current_v` | m s-1 | eastward / northward current components |
| `waves_filled`, `currents_filled`, `weather_filled` | bool [y, x] | cell had at least one value filled from the nearest valid cell |

Marine values are `NaN` on land cells. Near coasts the wave and current models
often have no data, because their own land masks are coarser than ours. Water
cells that end up without a value are filled from the nearest valid water cell
at the same time step. The number of cells filled is printed during the build
and stored three ways:

* in each variable's `filled_cells` and `filled_cell_steps` attributes;
* in the `*_filled` masks;
* in the global `fill_report` attribute (JSON).

Nothing is filled silently. If a variable has no data anywhere on the map, the
build fails.

**Interpolation**

* Scalars use linear (barycentric) interpolation on a Delaunay triangulation
  of the native nodes, in projected km. A cell whose triangle touches a
  missing node becomes missing and then goes through the fill above.
* Directions are interpolated as vector components weighted by their magnitude
  (wind speed, wave height, swell height, current speed), never as raw angles.
  Between 350° and 10° this gives 0°, not 180°.
* All u/v components are geographic east/north components.

### Global attributes (metadata)

| Attribute | Content |
|---|---|
| `build_params` | JSON of every input: start, end, lat, lon, cell_km, size, step_hours, land_threshold |
| `sources` | JSON per group: endpoint, model, description, native resolution, coverage start, lattice nodes, requests, weighted calls, `raw_fetched_at` (when the raw responses were downloaded), notes |
| `built_at` | UTC time the dataset was assembled |
| `fill_report` | JSON per variable: `cells`, `cell_steps`, `unfillable_cell_steps` |
| `land_mask_source` | GLOBE 1 km via `global-land-mask` |
| `attribution`, `license` | Open-Meteo CC BY 4.0 notice |
| `grid_*` | projection and geometry (see above) |
| `format_version` | dataset format version (currently `1`) |

## Code layout

```
src/simulator/mapbuilder/
  grid.py      GridSpec: AEQD projection, cell centres, bbox
  landmask.py  land fraction and mask
  sources.py   registry of Open-Meteo sources: endpoint, model, variables, units, coverage, native lattice
  fetch.py     lattice planning, batching, cache, retry, rate limiting
  interp.py    Delaunay interpolation, vector directions, nearest-valid fill
  build.py     build_map / load_map / save_map
  preview.py   PNG preview and GIF/MP4 animation
  cli.py       `sailor-map` command
tests/         pytest; tests/conftest.py fakes the Open-Meteo API
```

## Planned extensions (not built yet)

* **Forecast layer.** Open-Meteo's
  [Previous Runs API](https://open-meteo.com/en/docs/previous-runs-api) serves
  weather variables as they were forecast 1–7 days ahead (`*_previous_dayN`),
  for most models from January 2024. Wave and current variables are not listed
  there, so marine forecasts may be unavailable. This is a new `Source` in
  `sources.py`, stored with an extra `lead_time` dimension.
* Storm cells derived from thresholds on wind, gusts or wave height. The boat
  model, damage model, checkpoints and the MDP abstraction also come later.
