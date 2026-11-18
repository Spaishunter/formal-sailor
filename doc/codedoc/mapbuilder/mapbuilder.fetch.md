---
tags: [codedoc, mapbuilder]
source: src/simulator/mapbuilder/fetch.py
---

# mapbuilder.fetch

Part of [mapbuilder](mapbuilder.md).

## Purpose

Turns a [mapbuilder.sources › Source](mapbuilder.sources.md#source) and a [mapbuilder.grid › GridSpec](mapbuilder.grid.md#gridspec) into batched Open-Meteo requests, sends them through a permanent cache with retries and rate pacing, and returns the raw hourly data at the native nodes the API returned. Limits and quirks are described in [open-meteo](../reference/open-meteo.md).

## Public API

### Constants and errors

| Name | Value / meaning |
|---|---|
| `DEFAULT_BATCH_SIZE` | `100` locations per HTTP request |
| `USER_AGENT` | generic client name (no personal data) |
| `DEFAULT_BUDGET` | `{"minute": 300, "hour": 2500, "day": 5000}` weighted calls, half the free limits |
| `OpenMeteoError` | non-200 response (message includes the API's `reason`), wrong location count, inconsistent time axes, empty response |
| `BudgetExceeded` | a single request, or a whole build, doesn't fit the budget |

### Weights

`request_weight(n_locations, n_days, n_variables)` returns `n_locations × max(1, n_days/14) × max(1, n_variables/10)`. This is Open-Meteo's formula, with the factors floored at 1 because every location counts as at least one call.

### Session

`make_session(cache_path)` returns a `requests_cache.CachedSession` that:
- stores responses in a SQLite file and never expires them (historical data doesn't change), caching only HTTP 200 GET responses;
- has an `HTTPAdapter` with urllib3 `Retry(total=6, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504), respect_retry_after_header=True)`;
- sends the `USER_AGENT` header.

The default cache file is `data/cache/open_meteo.sqlite` (chosen in [mapbuilder.build › build_map](mapbuilder.build.md#build_map)).

### RateLimiter

`RateLimiter(budget=None, clock=time.monotonic, sleep=time.sleep)` keeps a sliding window over the past minute, hour and day. `acquire(weight)` sleeps until the request fits every window. It raises `BudgetExceeded` if a single request weighs more than a whole window. `clock` and `sleep` can be injected for tests.

### Planning

- `Batch(params, n_locations, weight, cached=False)`: one HTTP request.
- `SourcePlan(source, lat, lon, start, end, batches)` with the properties `n_requests`, `n_cached`, `weight` and `uncached_weight`.
- `plan_source(source, grid, start, end, batch_size=100)`: builds the lattice with `source.lattice(*grid.bbox)`, wraps the longitudes, and splits the nodes into batches. Each batch's query has comma-joined `latitude`/`longitude` (5 decimals), `start_date`, `end_date`, `hourly`, `models`, `timezone=GMT` and `source.extra_params`. URLs are deterministic, so cache keys are stable.
- `mark_cached(plan, session)`: sets `Batch.cached` by asking the cache whether the prepared request is already stored. This lets the build plan count only the requests still to be sent.

### Fetching

- `RawField(source, times, lat, lon, values, fetched_at)`: hourly data at the unique native nodes. `values[name]` has shape [T, P], with NaN for API nulls. `fetched_at` holds the ISO timestamps of the raw responses (the original download time for cached ones).
- `fetch_source(plan, session, limiter, log=print)`: sends every batch, calling `limiter.acquire` only for uncached ones. It checks the location count and that every location has the same time axis, removes nodes that two requests snapped onto (coordinates rounded to 5 decimals), and converts `None` to NaN.

### Small helpers

`summarize_stamps(stamps)` gives the earliest..latest timestamp. `eta_minutes(weight, budget)` is a rough lower bound on the pacing time shown in the build plan. `dumps(obj)` serialises to sorted JSON.

## Gotchas

- The cache key is the full URL. Changing the dates, the map extent, the batch size or the variables means new requests. To refetch, delete `data/cache/open_meteo.sqlite`.
- When planning a map, the cost depends on the map extent (km²) and the number of days, not on the cell size. A 600 km map is about 16× the calls of a 150 km one.

## Tests

`tests/test_fetch.py`: request weights, limiter pacing with a fake clock, lattice margins and batch sizes, O1280 spacing. Cache behaviour is tested end to end in `tests/test_build.py::test_second_build_makes_zero_network_calls`. See [testing](../reference/testing.md).

## Related

[mapbuilder.sources](mapbuilder.sources.md) · [mapbuilder.build](mapbuilder.build.md) · [open-meteo](../reference/open-meteo.md)
