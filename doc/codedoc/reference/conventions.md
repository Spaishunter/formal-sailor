---
tags: [codedoc, reference, conventions]
---

# Conventions

Back to [index](../README.md). These conventions hold across the whole code base. Every new component must follow them, or document clearly where it deviates.

## Array layout

- Map arrays are indexed **`[time, y, x]`** (or `[y, x]` for static fields).
- `y` increases **northward**: row 0 is the southernmost row.
- `x` increases **eastward**: column 0 is the westernmost column.
- `x`/`y` coordinates are km from the map centre on the AEQD projection ([mapbuilder.grid](../mapbuilder/mapbuilder.grid.md)).
- Plotting needs `origin="lower"` with `imshow`, or `pcolormesh(x, y, a)` as in [mapbuilder.preview](../mapbuilder/mapbuilder.preview.md).

## Directions

All angles are degrees **clockwise from north**, in [0, 360).

| Quantity | Convention | 90° means |
|---|---|---|
| wind (`wind_direction`) | where it comes **from** (meteorological) | wind from the east, blowing west |
| waves, swell (`wave_direction`, `swell_direction`) | where they come **from** | waves arriving from the east, travelling west |
| currents (`current_direction`) | where it flows **to** (oceanographic) | water moving east |

Each variable states its convention in its `direction_convention` attribute ([dataset-format › Per-variable attributes](dataset-format.md#per-variable-attributes)).

Never average or interpolate raw angles. Use vector components ([mapbuilder.interp › Interpolator](../mapbuilder/mapbuilder.interp.md#interpolator)). The conversions live in [utils.angles](../utils/utils.angles.md): `bearing_deg`, `to_components`, `direction_to_uv`, `uv_to_speed_dir`, `wrap180`, `angle_diff`.

## Vectors

- `*_u` is the **eastward** and `*_v` the **northward** component of the **motion** (where the air or water goes), whichever direction convention the angle uses. Wind from the north (0°) has `v < 0`.
- They are geographic east/north components, not components along the grid axes. Away from the map centre, the grid's `x` axis is rotated slightly from east ([mapbuilder.grid › Gotchas](../mapbuilder/mapbuilder.grid.md#gotchas)).

## Units

SI wherever the source allows: speeds in m s-1 (wind, gusts, currents), heights in m, periods in s, pressure in hPa, precipitation in mm. Every variable has a `units` attribute.

## Time

All times are **UTC**. A date range `[start, end]` is inclusive: hours from `start` 00:00 to `end` 23:00. Precipitation at time t is the total over the preceding step ([mapbuilder.build › Time step](../mapbuilder/mapbuilder.build.md#time-step)).

## Missing data

- `NaN` means undefined or missing; it is never 0.
- Marine variables are NaN on land cells.
- Any value filled in is recorded in the `*_filled` masks and the `fill_report` attribute. Code must never fill data silently.
