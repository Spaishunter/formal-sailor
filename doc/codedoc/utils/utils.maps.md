---
tags: [codedoc, utils]
source: src/simulator/utils/maps.py
---

# utils.maps

Part of [utils](utils.md).

## Purpose

Reading map files for the planners and the viewer's policy mode, and joining maps along time.

## Public API

| Function | Does |
|---|---|
| `load_map(path)` | load a map fully into memory, `land_mask` as bool |
| `concat_maps(maps)` | join maps with identical grids and land masks along time; overlapping hours once, gaps are an error (`sailor-plan concat`) |
| `map_extent(half_extent_km)` | `[-h, h, -h, h]` for `imshow(extent=...)` in the result figures |

## How it works

`load_map` was `planner.cli._load`. It reads with xarray's default engine and casts `land_mask` to bool, because NetCDF stores it as an integer. [mapbuilder.build](../mapbuilder/mapbuilder.build.md) has its own `load_map` (h5netcdf, no cast) that the map builder and the viewer's manual mode keep using. `concat_maps` keeps the static variables (land mask, fractions) from the first map.

## Tests

`tests/test_planner.py` (`concat_maps`); every planner and viewer-policy test loads maps through it indirectly.

## Related

[dataset-format](../reference/dataset-format.md), [planner.cli](../planner/planner.cli.md), [viewer.cli](../viewer/viewer.cli.md).
