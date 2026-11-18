---
tags: [codedoc, mapbuilder]
source: src/simulator/mapbuilder/interp.py
---

# mapbuilder.interp

Part of [mapbuilder](mapbuilder.md).

## Purpose

Moves data from the scattered native nodes of a [mapbuilder.fetch › Fetching](mapbuilder.fetch.md#fetching) result onto the cell centres of the grid, and fills the gaps that remain in water cells. Gaps are never filled silently.

## Public API

### Interpolator

`Interpolator(src_xy, dst_xy)` takes the source nodes [P, 2] and targets [M, 2], both in projected km ([mapbuilder.grid › GridSpec](mapbuilder.grid.md#gridspec) `.project`).

It builds a Delaunay triangulation of the source nodes once, and stores each target's barycentric weights as a sparse matrix `W` [M, P]. Attributes:

| Attribute | Meaning |
|---|---|
| `outside` | bool [M]: the target lies outside the convex hull of the nodes; it always gets NaN |
| `W`, `used` | sparse weights, and the indicator of which nodes contribute to each target |
| `nearest` | index of the nearest source node for each target |

| Method | In, out | Meaning |
|---|---|---|
| `scalar(values)` | [T, P] → [T, M] | piecewise-linear interpolation. If **any** contributing node is NaN, the result is NaN (never an average of fewer nodes) |
| `categorical(values)` | [T, P] → [T, M] | value of the nearest node (used for `weather_code`) |
| `direction(deg, magnitude=None)` | [T, P] → [T, M] | interpolates `m·sin θ` and `m·cos θ` separately, then takes `atan2`. **Never interpolates raw angles**, so 350° and 10° give 0°, not 180° |

### Functions

- `components_to_direction(east, north)` returns the compass direction in degrees, [0, 360), clockwise from north. NaN goes in, NaN comes out. It is `bearing_deg` from [utils.angles](../utils/utils.angles.md).
- `direction_to_uv(speed, deg, convention)` returns the east (u) and north (v) components of the **motion**. With `convention="from"` the sign is flipped. See [conventions › Vectors](../reference/conventions.md#vectors). Re-exported from [utils.angles](../utils/utils.angles.md), where new code should import it.

### fill_nearest

`fill_nearest(field, allowed, xy)` takes `field` [T, N, N], `allowed` [N, N] bool, and `xy` [N*N, 2]. It returns `(filled, filled_mask [N, N], FillReport)`.

At each time step, every NaN in an `allowed` cell is replaced by the value of the nearest **valid allowed** cell at the same time step. Cells outside `allowed` (land, for marine data) are never touched. If no valid cell exists at a time step, nothing is invented: those values stay NaN and are counted as unfillable.

`FillReport(cells, cell_steps, unfillable_cell_steps)` counts the cells filled at least once, the (cell, time) values filled, and the values left NaN. `.as_dict()` returns the counts as a dict.

## How it works

- Triangulating in projected km (rather than lat/lon) makes the weights geometrically meaningful and handles both the regular 1/12° marine grid and the reduced Gaussian IFS grid ([mapbuilder.sources › Lattice helpers](mapbuilder.sources.md#lattice-helpers)).
- Direction vectors are weighted by the variable named in `Variable.magnitude` (wind speed, wave height, swell height, current speed). A strong node therefore dominates the direction, and calm nodes contribute almost nothing.
- Speeds and heights are interpolated as scalars, separately from the direction. Interpolating the vectors and taking their length would shrink the speed where directions disagree.
- `fill_nearest` caches one KD-tree per distinct valid-cell pattern, because the NaN pattern is usually the same at every time step.

## Gotchas

- In [mapbuilder.build](mapbuilder.build.md), targets outside the hull are an error for weather (it is defined everywhere) but just gaps for marine sources (coastal nodes come back as null).
- The u/v components in the dataset are derived **after** interpolation, from the interpolated speed and direction ([mapbuilder.build › Assembly](mapbuilder.build.md#assembly)).

## Tests

`tests/test_interp.py`: linear exactness; the wrap cases 350/10, 10/350, 359/1, 300/60 and 170/190; magnitude weighting; NaN propagation and points outside the hull; nearest for categoricals; u/v sign conventions; fill reporting, land cells left untouched, and nothing invented when no valid data exists. End-to-end wrap test: `tests/test_build.py::test_direction_interpolation_across_wrap_end_to_end`.

## Related

[mapbuilder.build](mapbuilder.build.md) · [conventions](../reference/conventions.md) · [dataset-format › Waves, swell, currents](../reference/dataset-format.md#waves-swell-currents)
