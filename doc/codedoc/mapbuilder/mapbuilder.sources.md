---
tags: [codedoc, mapbuilder]
source: src/simulator/mapbuilder/sources.py
---

# mapbuilder.sources

Part of [mapbuilder](mapbuilder.md).

## Purpose

The registry of every data source. A `Source` pins **one model on one endpoint**, so its native grid (and therefore the fetch lattice), units and date coverage are all known. The rest of the pipeline loops over `SOURCES`, so adding a source means adding an entry here. Background on the API is in [open-meteo](../reference/open-meteo.md).

## Public API

### Constants

- `ARCHIVE_URL`: `https://archive-api.open-meteo.com/v1/archive`
- `MARINE_URL`: `https://marine-api.open-meteo.com/v1/marine`
- `ATTRIBUTION`: the CC BY 4.0 text that every dataset carries

### Variable

Frozen dataclass:

| Field | Meaning |
|---|---|
| `api_name` | Open-Meteo hourly variable name, e.g. `wind_speed_10m` |
| `name` | name in the output dataset, e.g. `wind_speed` |
| `units`, `long_name` | written as attributes |
| `kind` | `"scalar"`, `"direction"`, `"categorical"` or `"accumulated"`; selects the interpolation in [mapbuilder.interp](mapbuilder.interp.md) and the time resampling in [mapbuilder.build › Time step](mapbuilder.build.md#time-step) |
| `magnitude` | for directions only: the output variable that weights the direction vector during interpolation |
| `convention` | for directions only: `"from"` (meteorological) or `"to"` (oceanographic); see [conventions › Directions](../reference/conventions.md#directions) |

### Source

Frozen dataclass:

| Field | Meaning |
|---|---|
| `key` | group name: `weather`, `waves` or `currents`; used in `<key>_filled` and the `sources` attribute |
| `endpoint`, `model` | API URL and the pinned model name |
| `description`, `notes` | human-readable text written to metadata |
| `resolution_km` | nominal native spacing, used for the cell/source ratio in the build plan |
| `available_from` | first date with data; checked by [mapbuilder.build › check_dates](mapbuilder.build.md#check_dates) |
| `variables` | tuple of `Variable` |
| `lattice` | `f(lat_min, lat_max, lon_min, lon_max) -> (lat[], lon[])`: the native nodes covering the box plus one node of margin |
| `marine` | True means the data is undefined over land (NaN on land cells) |
| `extra_params` | extra query parameters, e.g. `wind_speed_unit=ms`, `cell_selection=nearest` |
| `lag_days` | archive delay: the newest allowed end date is today minus this (default 1; ERA5 uses 6) |
| `coverage_text()` | `"YYYY-MM-DD to yesterday (UTC)"` (or `"... to N days before today"`), used in error messages |

### Registered sources

| Constant | key | model | native grid | lattice | from |
|---|---|---|---|---|---|
| `WEATHER` | weather | `ecmwf_ifs` | ~9 km O1280 | `o1280_lattice` | 2017-01-01 |
| `WAVES` | waves | `meteofrance_wave` | 1/12° | `regular_lattice(1/12, 1/24)` | 2021-10-01 |
| `CURRENTS` | currents | `meteofrance_currents` | 1/12° | `regular_lattice(1/12, 1/24)` | 2022-01-01 |

`SOURCES = (WEATHER, WAVES, CURRENTS)`. `variable(name, sources=SOURCES)` returns the `(Source, Variable)` pair for an output name and raises `KeyError` if there is none.

These are the Open-Meteo sources. The Copernicus provider has its own registry, `COPERNICUS_SOURCES`, with the same output names ([mapbuilder.copernicus › Sources](mapbuilder.copernicus.md#sources)).

The variables of each source are listed in [dataset-format](../reference/dataset-format.md).

### Lattice helpers

- `regular_lattice(step_deg, offset_deg)` returns the nodes `offset + k*step` in both latitude and longitude.
- `o1280_lattice(...)` approximates the ECMWF O1280 octahedral reduced Gaussian grid. Rows are `90/1280`° apart (`O1280_DLAT`), and ring *i* (counted from the pole) has `4i + 16` points, so the longitude spacing depends on latitude (0.099° at 26.5° N, 0.088° at 18.4° N).
- `_span(lo, hi, step, offset)` (private) returns the nodes covering [lo, hi] plus one node beyond each side, so every cell centre lies inside the triangulation.

## Gotchas

- All three sources use `cell_selection=nearest`; the reason is in [open-meteo › Quirks](../reference/open-meteo.md#quirks). Don't switch back to the defaults.
- `wind_speed_unit=ms` on `CURRENTS` sets the **current** speed unit to m/s.
- The lattices were checked against the live API: every requested point maps to a distinct native node (IFS latitudes differ by at most 0.005° because Gaussian latitudes aren't evenly spaced).

## Tests

`tests/test_fetch.py::test_o1280_ring_spacing` (ring spacing matches the live API) and `test_lattice_covers_the_map_with_margin`.

## Related

[mapbuilder.fetch](mapbuilder.fetch.md) · [open-meteo](../reference/open-meteo.md) · [dataset-format](../reference/dataset-format.md) · [roadmap › Forecast layer](../guides/roadmap.md#forecast-layer)
