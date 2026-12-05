---
tags: [codedoc, mapbuilder]
source: src/simulator/mapbuilder/preview.py
---

# mapbuilder.preview

Part of [mapbuilder](mapbuilder.md).

## Purpose

Quick visual check of a map dataset ([dataset-format](../reference/dataset-format.md)) with matplotlib: one PNG for a time step, or an animation over the whole date range.

## Public API

| Function | Meaning |
|---|---|
| `plot_step(ds, out, time=None, index=None) -> Path` | renders one time step. `time` is an ISO string and selects the **nearest** step; otherwise `index` is used (default 0; negative values count from the end). Raises `IndexError` if the index is out of range |
| `animate(ds, out, every=1, fps=8) -> Path` | renders every `every`-th step. `.mp4` uses `FFMpegWriter` (needs ffmpeg installed); any other suffix writes a GIF with Pillow |

Both create the parent directories of `out`.

## How it works

The figure has 2 × 2 panels, in projected km with equal aspect:

1. `land_fraction` in grey, with the `land_mask` boundary as a red contour.
2. `wind_speed`, with arrows from `wind_u`/`wind_v` (pointing downwind).
3. `wave_height`, with arrows pointing in the **propagation** direction (`wave_direction + 180°`), length proportional to the height.
4. `current_speed`, with arrows from `current_u`/`current_v`.

- Land cells are drawn on top in brown.
- The colour scale is fixed from 0 to the 99.5th percentile over all time steps, so animation frames are comparable.
- About 15 arrows are drawn per side.
- The title shows the time (UTC), the centre, the grid size, and the map's own `attribution` (Open-Meteo, or C3S ERA5 and Copernicus Marine), wrapped at 110 characters (`utils.plotting.attribution`, [utils.plotting](../utils/utils.plotting.md)).

The module forces the `Agg` backend, so it works without a display.

## Tests

`tests/test_preview_cli.py::test_preview_and_animation_render`: a PNG and a GIF are produced from a mocked build.

## Related

[mapbuilder.cli](mapbuilder.cli.md) · [dataset-format](../reference/dataset-format.md) · [conventions › Directions](../reference/conventions.md#directions)
