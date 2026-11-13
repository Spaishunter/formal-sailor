---
tags: [codedoc, mapbuilder]
source: src/simulator/mapbuilder/build.py
---

# mapbuilder.build

Part of [[mapbuilder]].

## Purpose

The orchestrator. `build_map` validates the inputs, prints the fetch plan, fetches, interpolates, fills and writes **one NetCDF file per map**. `load_map` reads it back. The file layout is described in [[dataset-format]].

## Public API

### build_map

```python
build_map(start, end, lat, lon, cell_km, size, step_hours=1, *,
          out=None, data_dir="data", cache_path=None, land_threshold=0.5,
          batch_size=100, budget=None, session=None, dry_run=False,
          log=print, today=None) -> xr.Dataset | None
```

The positional parameters are the same as the CLI options of `sailor-map build` ([[mapbuilder.cli]]).

| Parameter | Meaning |
|---|---|
| `start`, `end` | `date`, `datetime` or `"YYYY-MM-DD"`; inclusive; UTC |
| `lat`, `lon` | map centre |
| `cell_km`, `size` | cell size and N |
| `step_hours` | time step, at least 1 (see [[#Time step]]) |
| `out` | output path; default `data_dir/maps/<BuildParams.default_filename()>` |
| `data_dir` | root for `maps/` and `cache/` |
| `cache_path` | HTTP cache file; default `data_dir/cache/open_meteo.sqlite` |
| `land_threshold` | mixed-cell rule ([[mapbuilder.landmask]]) |
| `batch_size`, `budget` | passed to [[mapbuilder.fetch]] |
| `session` | inject a `requests.Session`; default `make_session(cache_path)` |
| `dry_run` | print the plan and return `None` without fetching |
| `log` | callable for progress lines (the tests capture them) |
| `today` | override "today" for date checks (deterministic tests) |

**Raises:**
- `ValueError` if `step_hours < 1`;
- `CoverageError` (a subclass of `ValueError`) for bad dates, or if a variable came back entirely empty;
- `BudgetExceeded` if the uncached weight is above `budget["day"]`;
- `OpenMeteoError` for API problems.

Validation errors are raised **before any network call**.

### check_dates

`check_dates(start, end, today=None)` raises `CoverageError` if `end < start`, if `end >= today` (only complete past days are allowed; the message names the last allowed date), or if `start` is before a source's `available_from`. The message lists **every** affected source with its variables, model and available range. This check exists because the marine API doesn't report errors for such dates; see [[open-meteo#Quirks]].

### load_map

`load_map(path)` loads the dataset fully into memory (`xr.load_dataset`, engine `h5netcdf`). Every later component reads maps through it.

### save_map

`save_map(ds, path)` creates the parent directories and writes NetCDF4 with zlib level 4 compression for float variables.

### BuildParams

Frozen dataclass of the inputs. `as_dict()` gives the content of the `build_params` attribute, and `default_filename()` gives `map_{lat:+.2f}_{lon:+.2f}_{cell_km}km_N{size}_{YYYYMMDD}-{YYYYMMDD}_{step}h.nc`.

### Other names

`DEFAULT_DATA_DIR = Path("data")` and `FORMAT_VERSION = "1"`.

## How it works

1. Parse the parameters, check `step_hours`, then `check_dates`.
2. Create the `GridSpec` and the session; `plan_source` for each source; `mark_cached`.
3. Print the plan (`_summary`): grid size and extent, then per source the model, native resolution, cell/source ratio, lattice nodes, requests (cached) and weighted calls. Also prints the totals and the estimated pacing time. A **warning** is printed if the cells are finer than the source data.
4. Check the daily budget; stop here if `dry_run`.
5. `land_fraction` and `land_mask`.
6. For each source: `fetch_source` → `_check_not_empty` → `_resample_time` → `_interpolate` → set marine values to NaN on land cells → `fill_nearest` on each variable (allowed cells: water for marine sources, every cell for weather) → log the fill counts.
7. `_assemble` → `save_map` → return the dataset.

### Time step

`_resample_time(raw, step)`:
- Instantaneous variables are **sampled** at hours 0, step, 2·step, …
- `kind="accumulated"` (precipitation) is **summed** over the hourly values in (t − step h, t]. The first step only has the hour ending at 00:00. If any hour in the window is NaN, the sum is NaN.

### Assembly

`_assemble` builds the `xr.Dataset`:
- Each variable gets `units`, `long_name`, `source_model`, `api_variable`, `interpolation`, `filled_cells` and `filled_cell_steps` attributes. Directions also get `direction_convention`, and marine variables `over_land = "NaN (undefined)"`.
- `wind_u/v` and `current_u/v` are derived from speed and direction with `direction_to_uv` ([[mapbuilder.interp#Functions]]).
- It adds the `<key>_filled` masks, the coordinates, and the global attributes.

The complete list is in [[dataset-format]].

## Gotchas

- The time axes of all sources must be identical, or an `OpenMeteoError` is raised.
- `_interpolate` raises if any **weather** cell is outside the hull of the fetched nodes. That would mean a lattice bug, because the margin should prevent it.

## Tests

`tests/test_build.py`:
- end-to-end dataset content, and the round trip through `load_map`;
- a second build makes zero HTTP calls;
- coverage errors list every source, with no network calls;
- future and reversed dates;
- all-null marine data raises;
- the direction wrap end to end;
- coastal fill is reported and land cells are never filled;
- `step_hours=3` resampling;
- plan summary and daily budget.

See [[testing]].

## Related

[[mapbuilder]] · [[mapbuilder.fetch]] · [[mapbuilder.interp]] · [[mapbuilder.landmask]] · [[dataset-format]] · [[mapbuilder.cli]]
