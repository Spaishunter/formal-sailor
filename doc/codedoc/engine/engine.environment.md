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

`Environment(ds)` copies the needed variables into numpy arrays once; `Environment.from_file(path)` opens a map file first (`utils.maps.load_map`).

| Member | Meaning |
|---|---|
| `sample(t_s, x_km, y_km) -> EnvSample` | conditions at seconds `t_s` after the first time step, at a position in km from the map centre |
| `cell_of(x_km, y_km) -> (iy, ix, in_bounds)` | cell index; out-of-bounds positions are clamped to the edge cell and `in_bounds` is False |
| `time_at(t_s)`, `time_index(t_s)`, `seconds_since_start(when)` | conversions between simulation seconds, `datetime64` and the time index (step at or before `t_s`) |
| `duration_s`, `half_extent_km`, `half_extent_y_km`, `extent`, `cell_km` | geometry and time span: half the west-east and the north-south extent (equal on a square map; every bounds check uses `half_extent_y_km` for y), `extent` = `[-hx, hx, -hy, hy]` for `imshow` |
| `land` | bool `[y, x]`, the dataset's `land_mask` |
| `attribution` | the dataset's `attribution` attribute, shown by the viewer; for a dataset without one the map builder's Open-Meteo credit (`ATTRIBUTION`, imported from [mapbuilder.sources](../mapbuilder/mapbuilder.sources.md)) |
| `wind_speed`, `wave_height`, `current_u`, … | the raw arrays `[time, y, x]` (read-only use) |

### EnvSample

Frozen dataclass: `time, iy, ix, in_bounds, is_land, wind_speed, wind_from_deg, wind_gusts, wave_height, wave_from_deg, wave_period, swell_height, swell_from_deg, swell_period, current_u, current_v`. Properties: `current_speed`, `current_to_deg`, `has_marine_data` (False if a marine value is NaN, which happens on land).

Directions follow [conventions › Directions](../reference/conventions.md#directions): wind, waves and swell say where they come **from**; the current is given as east/north components of the water motion.

The made-up maps (`synthetic_map`, `synthetic_season`) live in [mapgen.synthetic](../mapgen/mapgen.synthetic.md).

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
