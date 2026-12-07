---
tags: [codedoc, mapbuilder]
source: src/simulator/mapbuilder/cli.py
---

# mapbuilder.cli

Part of [mapbuilder](mapbuilder.md).

## Purpose

The `sailor-map` console command, declared in `pyproject.toml` as `simulator.mapbuilder.cli:main`. It is a thin wrapper around [mapbuilder.build › build_map](mapbuilder.build.md#build_map) and [mapbuilder.preview](mapbuilder.preview.md).

## Public API

`main(argv=None) -> int` returns exit code `0`. It prints `error: …` to stderr and returns `2` on `CoverageError`, `BudgetExceeded`, `OpenMeteoError`, `CopernicusError`, `ValueError` or `IndexError`.

### sailor-map build

| Option | Default | Meaning |
|---|---|---|
| `--start`, `--end` | required | dates `YYYY-MM-DD`, UTC, inclusive |
| `--lat`, `--lon` | required | map centre |
| `--cell-km` | required | cell size in km |
| `--size` | required | N (an N × N map), the columns of a rectangular one |
| `--size-y` | none | rows: an N wide × SIZE_Y high map (`build_map(..., size_y=)`); the default file name gets `N150x50` |
| `--step-hours` | 1 | time step |
| `--out` | `data/maps/<auto>.nc` | output path |
| `--data-dir` | `data` | root for maps and cache |
| `--cache` | `<data-dir>/cache/open_meteo.sqlite` or `<data-dir>/cache/copernicus` | HTTP cache file (open-meteo) or download folder (copernicus) |
| `--provider` | `open-meteo` | `open-meteo` (point API, call budget) or `copernicus` (bulk ERA5 + Copernicus Marine; setup in [mapbuilder.copernicus › Setup (once per machine)](mapbuilder.copernicus.md#setup-once-per-machine)) |
| `--land-threshold` | 0.5 | mixed-cell rule ([mapbuilder.landmask](mapbuilder.landmask.md)) |
| `--batch-size` | 100 | locations per request |
| `--dry-run` | off | print the plan only |

### sailor-map forecasts MAP

Fetches the archived wind forecasts for an existing map into `<map>_forecasts.nc` ([mapbuilder.forecasts](mapbuilder.forecasts.md)). `--max-lead-day N` (default 3: lead days 0..3, API `_previous_day1..4`), `--out`, `--cache` (default: the map builder's cache next to the map's folder), `--dry-run`.

`--provider ecmwf` downloads the ECMWF IFS wind, gust and wave forecasts from ECMWF Open Data into `<map>_forecasts_ecmwf.nc` instead ([mapbuilder.ecmwf_forecasts](mapbuilder.ecmwf_forecasts.md)): no quota, `--max-lead-day` default 7, `--with-currents` adds the IFS surface currents, `--cache` is the download folder (default `<map dir>/../cache/ecmwf_open_data`). Needs `.[ecmwf]`.

### sailor-map preview MAP

`--time ISO` or `--index i` (mutually exclusive). `--out` defaults to `<map>_preview.png` next to the map.

### sailor-map animate MAP

`--out` (default `<map>.gif`; use `.mp4` if ffmpeg is installed), `--every k`, `--fps` (default 8).

## Examples

```bash
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 26.5 --lon -91.0 --cell-km 5 --size 30 --dry-run
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 18.40 --lon -64.57 --cell-km 20 --size 100 --provider copernicus
sailor-map preview data/maps/<map>.nc --time 2025-03-04T12:00
sailor-map animate data/maps/<map>.nc --every 3
```

```bash
sailor-map forecasts data/maps/map_+18.40_-64.57_5km_N40_20250810-20250823_1h.nc --dry-run
```

## Tests

`tests/test_preview_cli.py::test_cli_dry_run_and_errors`: a dry run prints the plan; out-of-range dates exit with code 2 and the coverage message, with no network calls.

## Related

[mapbuilder.build](mapbuilder.build.md) · [mapbuilder.preview](mapbuilder.preview.md)
