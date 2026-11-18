---
tags: [codedoc, mapbuilder]
source: src/simulator/mapbuilder/landmask.py
---

# mapbuilder.landmask

Part of [mapbuilder](mapbuilder.md).

## Purpose

Computes, for every cell of a [mapbuilder.grid › GridSpec](mapbuilder.grid.md#gridspec), the fraction covered by land, and from it the **impassable-land mask**. Data: the GLOBE 1 km global land mask, through the `global-land-mask` package (pinned to 1.0.0; the data is static).

## Public API

| Name | Signature / value | Meaning |
|---|---|---|
| `DEFAULT_LAND_THRESHOLD` | `0.5` | default mixed-cell rule: majority land |
| `MAX_SAMPLE_SPACING_KM` | `0.5` | half the GLOBE resolution |
| `MIN_SAMPLES_PER_SIDE`, `MAX_SAMPLES_PER_SIDE` | `5`, `40` | limits on k |
| `MASK_SOURCE` | str | provenance text written to the dataset |
| `samples_per_side(cell_km)` | int | `clamp(ceil(cell_km / 0.5), 5, 40)` |
| `land_fraction(grid)` | float array [N, N] in [0, 1] | share of the k × k sub-samples that are land |
| `land_mask(fraction, threshold=0.5)` | bool array [N, N] | `fraction > threshold`; raises `ValueError` unless 0 ≤ threshold < 1 |
| `point_is_land(lat, lon)` | bool array | GLOBE lookup at arbitrary points; longitudes are wrapped. Also used by the fake API in [testing](../reference/testing.md) |

## How it works

**Mixed-cell rule:** each cell is sampled on a k × k sub-grid (`GridSpec.subcell_latlon(k)`), and the land fraction is the share of samples on land. A cell is **land (impassable)** if `land_fraction > land_threshold`. The threshold can be changed with `--land-threshold` ([mapbuilder.cli](mapbuilder.cli.md)) or `land_threshold=` ([mapbuilder.build › build_map](mapbuilder.build.md#build_map)).

Examples of k: 1 km cells use 5 × 5 samples, 5 km cells 10 × 10, and cells of 20 km or more 40 × 40.

## Gotchas

- A lower threshold is more conservative ("never get lost"), but it can close narrow channels, for example between the Virgin Islands.
- The wave and current models have their own, coarser land masks. Near coasts, many cells that are water in our mask have no marine data, and the fill in [mapbuilder.interp › fill_nearest](mapbuilder.interp.md#fill_nearest) covers them.

## Tests

`tests/test_landmask.py`: the Florida coastline at Stuart / St. Lucie Inlet (mainland in the west, Atlantic in the east, mixed cells decided by the 0.5 rule); the open Gulf is all water and inland Florida all land; the Virgin Islands have small islands and mixed cells; the threshold rule; sampling density.

## Related

[mapbuilder.grid](mapbuilder.grid.md) · [mapbuilder.build](mapbuilder.build.md) · [dataset-format › Land](../reference/dataset-format.md#land)
