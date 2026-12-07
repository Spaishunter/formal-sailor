---
tags: [codedoc, utils]
source: src/simulator/utils/maps.py
---

# utils.maps

Part of [utils](utils.md).

## Purpose

Reading map files for the planners and the viewer's policy mode, joining maps along time, and the axes every made-up map is built on.

## Public API

| Function | Does |
|---|---|
| `load_map(path)` | load a map fully into memory, `land_mask` as bool |
| `concat_maps(maps)` | join maps with identical grids and land masks along time; overlapping hours once, gaps are an error (`sailor-plan concat`) |
| `centred_axis(size, cell_km)` | cell centres (km) of a `size`-cell axis centred on 0: a map's `x` and `y` ([mapbuilder.grid](../mapbuilder/mapbuilder.grid.md) `GridSpec.x_km`, [mapgen.synthetic](../mapgen/mapgen.synthetic.md), the test maps, the rhplan benchmarks) |
| `hourly_times(start, hours)` | `datetime64[ns]` times at whole hours from `start`: `hours` steps, or the given hour offsets when `hours` is an array |
| `map_extent(half_extent_km, half_extent_y_km=None)` | `[-h, h, -hy, hy]` for `imshow(extent=...)` in the result figures; `hy` defaults to `h` (square) |
| `sha256_file(path)` | streamed sha256 of a file: how the evaluation configs pin a map ([evaluation.config](../evaluation/evaluation.config.md), [mapgen.testmaps](../mapgen/mapgen.testmaps.md)) |

## How it works

`load_map` was `planner.cli._load`. It reads with xarray's default engine and casts `land_mask` to bool, because NetCDF stores it as an integer. It is the only map loader: [mapbuilder.build](../mapbuilder/mapbuilder.build.md) had a second one (h5netcdf, no cast), which is gone; the map builder and the viewer's manual mode use this one. `concat_maps` keeps the static variables (land mask, fractions) from the first map.

## Tests

`tests/test_planner.py` (`concat_maps`); every planner and viewer-policy test loads maps through it indirectly.

## Related

[dataset-format](../reference/dataset-format.md), [planner.cli](../planner/planner.cli.md), [viewer.cli](../viewer/viewer.cli.md).
