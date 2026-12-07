---
tags: [codedoc, mapbuilder]
source: src/simulator/mapbuilder/grid.py
---

# mapbuilder.grid

Part of [mapbuilder](mapbuilder.md).

## Purpose

Defines the map grid: N × N cells, or N wide × `size_y` high (a rectangular map). Cells are laid out in kilometres on a local **azimuthal equidistant (AEQD)** projection centred on the map centre (WGS84), so every cell is exactly `cell_km` × `cell_km`. The lat/lon of the cell centres come from the inverse projection. One cell is the area of one future MDP state.

## Public API

### GridSpec

`GridSpec(lat0, lon0, cell_km, size, size_y=None)` is a frozen dataclass. `size` is the number of columns (x, west to east); `size_y` the number of rows (y, south to north) of a rectangular map, None for a square one. The constructor raises `ValueError` if `lat0` isn't in (-90, 90), `lon0` isn't in [-180, 180], `cell_km` isn't greater than 0, or `size` or `size_y` is less than 1.

| Member | Returns | Meaning |
|---|---|---|
| `proj4` | str | `+proj=aeqd +lat_0=… +lon_0=… +datum=WGS84 +units=m +no_defs` |
| `crs` | `pyproj.CRS` | the projection |
| `project(lat, lon)` | `(x_km, y_km)` | degrees to projected km, from the map centre |
| `unproject(x_km, y_km)` | `(lat, lon)` | inverse of `project` |
| `nx`, `ny` | int | columns and rows: `size`, and `size_y` (or `size` on a square map) |
| `extent_km`, `extent_y_km` | float | west-east extent `size * cell_km`, north-south extent `ny * cell_km` |
| `x_km`, `y_km` | array [nx], [ny] | cell-centre coordinates, symmetric around 0: `(i - (n-1)/2) * cell_km` (`centred_axis` of [utils.maps](../utils/utils.maps.md)) |
| `centres_latlon` | `(lat, lon)`, each [ny, nx] | cell centres, indexed `[y, x]` |
| `subcell_latlon(k)` | `(lat, lon)`, each [ny, nx, k*k] | k × k evenly spaced sample points inside every cell, used by [mapbuilder.landmask](mapbuilder.landmask.md) |
| `bbox` | `(lat_min, lat_max, lon_min, lon_max)` | bounding box of the map's outer edge; longitudes are unwrapped around `lon0` and can go beyond ±180 near the antimeridian |
| `as_attrs()` | dict | `grid_*` attributes written to the dataset; a rectangular grid adds `grid_size_y` and `grid_extent_y_km` ([dataset-format › Global attributes](../reference/dataset-format.md#global-attributes)) |
| `GridSpec.from_attrs(attrs, *, cell_km=None, size=None, centre=None, size_y=None)` | `GridSpec` | the inverse of `as_attrs`: the grid of a map from its attributes (square unless they hold `grid_size_y`). `cell_km`/`size`/`size_y` replace the attributes' values, `centre` (lat, lon) stands in when the map has none; `KeyError` when a value is missing. Used by [mapbuilder.forecasts](mapbuilder.forecasts.md), the viewer's lat/lon readout and the routers' `MapGeo` ([baselines.external](../baselines/baselines.external.md)) |

### Helpers

- `wrap_lon(lon)` normalises longitudes to [-180, 180).
- `_unwrap_lon(lon, ref)` (private) shifts longitudes into (ref - 180, ref + 180] so a bbox works across the antimeridian.

## How it works

- With an odd N, the centre cell sits exactly on `(lat0, lon0)`. With an even N, the centre point falls on the corner shared by the four middle cells.
- `bbox` samples 4N + 1 points along each outer edge and takes the extremes, because projected straight edges are slightly curved in lat/lon.
- The index convention follows [conventions › Array layout](../reference/conventions.md#array-layout): row 0 is the southernmost row and column 0 the westernmost.

## Gotchas

- `x`/`y` axes are aligned with east/north only at the centre. Away from the centre, meridians converge slightly (under 1° of rotation for 300 km at 18° N). The dataset's u/v components are geographic east/north, not grid-axis components; see [conventions › Vectors](../reference/conventions.md#vectors).

## Tests

`tests/test_grid.py`: the centre cell equals the requested coordinate; even-N symmetry; rows go north and columns go east; neighbouring centres are `cell_km` apart on the ellipsoid within 0.5%, up to a 600 km extent; the bbox contains all cells; sub-cell samples stay inside their cell; invalid parameters raise. See [testing](../reference/testing.md).

## Related

[mapbuilder.landmask](mapbuilder.landmask.md) · [mapbuilder.fetch › Planning](mapbuilder.fetch.md#planning) (uses `bbox`) · [mapbuilder.build](mapbuilder.build.md) · [conventions](../reference/conventions.md)
