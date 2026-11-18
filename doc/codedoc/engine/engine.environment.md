---
tags: [codedoc, engine]
source: src/simulator/engine/environment.py
---

# engine.environment

Part of [engine](engine.md).

## Purpose

Wraps a map dataset ([dataset-format](../reference/dataset-format.md)) so the simulator can ask "what are the conditions at time t and position (x, y)?" quickly, without going through xarray on every step.

## Public API

### Environment

`Environment(ds)` copies the needed variables into numpy arrays once.

| Member | Meaning |
|---|---|
| `sample(t_s, x_km, y_km) -> EnvSample` | conditions at seconds `t_s` after the first time step, at a position in km from the map centre |
| `cell_of(x_km, y_km) -> (iy, ix, in_bounds)` | cell index; out-of-bounds positions are clamped to the edge cell and `in_bounds` is False |
| `time_at(t_s)`, `time_index(t_s)`, `seconds_since_start(when)` | conversions between simulation seconds, `datetime64` and the time index (step at or before `t_s`) |
| `duration_s`, `half_extent_km`, `cell_km` | geometry and time span |
| `land` | bool `[y, x]`, the dataset's `land_mask` |
| `attribution` | the dataset's `attribution` attribute, shown by the viewer |
| `wind_speed`, `wave_height`, `current_u`, … | the raw arrays `[time, y, x]` (read-only use) |

### EnvSample

Frozen dataclass: `time, iy, ix, in_bounds, is_land, wind_speed, wind_from_deg, wind_gusts, wave_height, wave_from_deg, wave_period, swell_height, swell_from_deg, swell_period, current_u, current_v`. Properties: `current_speed`, `current_to_deg`, `has_marine_data` (False if a marine value is NaN, which happens on land).

Directions follow [conventions › Directions](../reference/conventions.md#directions): wind, waves and swell say where they come **from**; the current is given as east/north components of the water motion.

### synthetic_map

`synthetic_map(size=30, cell_km=5, hours=72, wind_speed=7, wind_from_deg=45, start=...)` returns a made-up dataset with the same variable names: wind veering 90° and strengthening over the period, a storm (high gusts and waves) in the north-east, a 4 × 4-cell island west of the centre, and a uniform current. Marine values are NaN on the island. It has no Open-Meteo data, so its `attribution` says "synthetic". Used by the tests and by `sailor-sim --synthetic`.

### synthetic_season

`synthetic_season(size=20, cell_km=5, days=60, seed=0, start="2025-06-01T00:00", storm_every_days=6, coast_cells=2, jet_at=0.7, jet_speed=1.6)` returns a long made-up map that resembles the proposal's area: a wavy coast along the western edge, a northward jet like the Gulf Stream at `jet_at` of the width, trade-like background wind (Ornstein–Uhlenbeck speed and direction), and storms larger than the map that arrive on average every `storm_every_days` days, build up over about a day and cross with counter-clockwise flow. Waves follow the wind with a 4 h lag and are higher where the wind blows against the jet. Same variables as a real map, float32, seeded. Used by the planner's tests and demo ([planner](../planner/planner.md)).

## How it works

- **Space:** nearest cell (the cell containing the point). A cell is one future MDP state, and this keeps land and the NaN-on-land marine fields exact.
- **Time:** linear between the two surrounding steps; clamped to the first/last step outside the range.
- **Directions:** never interpolated as angles ([conventions › Directions](../reference/conventions.md#directions)). Wind direction comes from the interpolated `-wind_u`/`-wind_v`; wave and swell directions from height-weighted unit vectors (`H·sin`, `H·cos`). Speeds and heights are interpolated as scalars.

## Gotchas

- Positions are on the grid's projected km. The engine treats `x`/`y` as east/north, which is exact only at the centre (under 1° off at the corners; see [mapbuilder.grid › Gotchas](../mapbuilder/mapbuilder.grid.md#gotchas)).
- Nothing is filled here. A NaN reaching a vessel means the cell is land or the build could not fill it; [engine.simulation](engine.simulation.md) stops with `NO_DATA` in that case.

## Tests

`tests/test_engine.py`: sampled values equal the cell values; linear time interpolation; directions across 350°/10° interpolate to 0°, not 180°; out-of-bounds clamping. See [testing](../reference/testing.md).

## Related

[engine.simulation](engine.simulation.md) · [dataset-format](../reference/dataset-format.md) · [conventions](../reference/conventions.md)
