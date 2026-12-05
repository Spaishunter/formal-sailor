---
tags: [codedoc, baselines]
source: src/planners/baselines/opencpn.py
---

# baselines.opencpn

Part of [baselines](baselines.md).

## Purpose

The Weather Routing plugin of [OpenCPN](https://opencpn.org) (xWeatherRouting, GPL-3) as the comparison policy `opencpn`: the router that many cruising sailors run on board. The plugin's JSON headless runner routes one leg without the GUI. This module writes its inputs (forecast wind as GRIB1, the vessel's polar and boat file, the scenario JSON), starts OpenCPN once per route, reads the result and sails the route like `gweatherrouting` ([baselines.external](baselines.external.md)).

> **Untested against OpenCPN.** OpenCPN was not installed when this was written. The scenario keys, the result keys, the environment variables and the command line follow the plugin's documentation (`docs/headless_scenarios.md` and `src/headless/RoutingScenarioJson.cpp` in github.com/pob220/xweather_routing_pi, and `tools/headless-testing/run_headless.py` in github.com/rgleason/weather_routing_pi). The tests check everything up to the OpenCPN process with a stand-in for it. The first real run should be watched (see [Setup](#setup)).

OpenCPN is never required: without it, `opencpn` is not offered by the viewer, and `--controllers opencpn` stops with the setup hint before any work.

## Setup

1. Install **OpenCPN** (5.8 or later) and the **Weather Routing** plugin in a version with the JSON headless runner (xWeatherRouting 1.30 or later; the plugin catalogue's build, or one built from github.com/rgleason/weather_routing_pi). The GRIB plugin comes with OpenCPN.
2. Set `OPENCPN_HOME` to the folder with `opencpn.exe` (Windows) or `opencpn` (also `<folder>/bin/`), or to the program itself.
3. Make a **separate profile** for the headless runs, so they cannot change your normal one: start `opencpn --configdir=<profile folder>` once, enable the GRIB and Weather Routing plugins in *Options › Plugins*, and close it. Set `OPENCPN_PROFILE` to that folder (default `<OpenCPN folder>/sailor-profile`). The profile must have `opencpn.ini`.
4. If the plugin is not in OpenCPN's default plugin folders, set `OPENCPN_PLUGIN_DIRS` (passed on to OpenCPN).
5. Close every other OpenCPN: a second instance hands over to the running one and exits.
6. Check with one mission: `sailor-rhplan run MAP --scenario S.json --out DIR --levels c --max-missions 1 --controllers opencpn`. The plugin's log is `opencpn.log` in the profile.

The GSHHG shoreline the plugin uses for land must be installed (OpenCPN asks for it on the first start). Synthetic maps sit at 0° N 0° E (open sea in GSHHG), so on them the plugin sees no land at all, only our route follower does.

## Public API

| Name | What it does |
|---|---|
| `SETUP_HINT` | the message when OpenCPN or its profile is missing |
| `find_opencpn(home=None)` | the executable from `home` or `OPENCPN_HOME`, else None |
| `find_profile(exe, profile=None)` | `profile`, else `OPENCPN_PROFILE`, else `<exe folder>/sailor-profile` |
| `available(home=None, profile=None)` | OpenCPN found and its profile has `opencpn.ini` |
| `write_grib1(path, fc_env, geo, d_deg=None, every_h=1)` | forecast wind as GRIB1; returns the lat/lon grid |
| `grib1_message(values, param, issue, lead_h, lat_n, lon_w, d_deg, decimals=2)` | one GRIB1 message |
| `read_grib1(path)` | decodes what `write_grib1` writes (for the tests) |
| `write_boat(vessel_cls, folder)` | `vessel.pol` ([baselines.external › Units](baselines.external.md#units)) and the plugin's boat file `vessel.xml` pointing to it |
| `leg_scenario(start_ll, end_ll, start_time, boat, land_margin_nm, time_step_s=3600)` | the headless scenario of one leg (dict) |
| `headless_command(exe, profile, scenario, output, grib, timeout_s)` | command line and environment of one run |
| `OpenCPN(exe, profile=None, timeout_s=300)` | `route(scenario, grib, workdir)` → the plugin's result JSON |
| `parse_route(res, geo, start_time, target_xy)` | `(xy km, times)` of the first complete candidate, or None |
| `opencpn_route(ocpn, grib, boat, workdir, geo, start_xy, start_time, target_xy, land_margin_nm=0.5)` | like `gweather_route`: `(xy, times, reached)`, the straight line if the plugin finds no route |
| `OpenCPNPolicy(lookahead=2, off_route_cells=3, home=None, profile=None, land_margin_nm=0.5, timeout_s=300)` | `opencpn`, an `ExternalRoutePolicy`; `require()` finds OpenCPN and its profile or raises `RuntimeError(SETUP_HINT)`, `available()` the same without raising |

## How it works

### Inputs

- **GRIB1** (`write_grib1`): u and v at 10 m (NCEP table 2, parameters 33 and 34, level type 105, m/s, the direction the air moves **to**: u = −`wind_from_e`), one pair of messages per forecast hour, the forecast's first step as reference time, lead time in hours (at most 255 h). The grid is regular in lat/lon, about one cell apart (`cell_km / 111` degrees), north to south and west to east (scanning mode 0), and covers the map's bounding box; each grid point takes the value of the map cell it falls in. Simple packing with 16 bits and two decimals (0.01 m/s). It is written in pure Python, so no eccodes is needed; the GRIB plugin reads GRIB1 and GRIB2.
- **Boat**: the `.pol` file of [baselines.external](baselines.external.md) and a boat XML with one `Polar` entry.
- **Scenario** (`leg_scenario`, schema 1): start and end in lat/lon, `startTime` in UTC with `Z`, no departure optimisation; `environment`: GRIB on, currents off, climatology fallback off (beyond the forecast the plugin fails rather than route on climatology); `route`: the boat file, `timeStepSeconds` 3600, no motor, wave limit 0 (off; the GRIB has no waves), wind limits 100 kn, tacking optimised; `safety`: GSHHG land, enforced, `landMarginNm` (default 0.5 nm), no depth limit.

### Running OpenCPN

As in the plugin's own `run_headless.py`: `opencpn --configdir=<profile> --no_opengl`, with `WR_HEADLESS_ROUTE_TEST=single`, `WR_HEADLESS_SCENARIO`, `WR_HEADLESS_OUTPUT`, `WR_HEADLESS_GRIB_FILE`, `WR_HEADLESS_TIMEOUT_MS`, `WR_HEADLESS_NO_EXIT=0` and `TZ=UTC`; inherited `WR_HEADLESS_*` variables are dropped. OpenCPN writes the result and exits; after `timeout_s` + 60 s it is given up. A file lock in the profile lets only one OpenCPN run at a time per profile, so `--workers N` waits in turn.

### Result

`status` `complete`; the first candidate with `state` `complete` and at least two `route` points (`latitudeDegrees`, `longitudeDegrees`, `timeUtc`). Points without `timeUtc` get times by distance, at the speed implied by the candidate's `eta`. The last point is moved onto the checkpoint. Anything else (failed, no result file, timeout) gives the straight line to the checkpoint and `reached` False, after one more try with no land margin (the drone may start inside it). The route is sailed with `ExternalRoutePolicy` ([baselines.external › Sailing the route](baselines.external.md#sailing-the-route)).

## Gotchas

- **Untested against a real OpenCPN** (see above). Likely points of failure on the first run: the profile does not have both plugins enabled, the plugin version has no headless runner (no result file), the boat XML is not accepted by that plugin version, or the GSHHG data are missing.
- **Wind only**, as `gweatherrouting`: no waves, currents or damage risk.
- **Different coastline.** The plugin avoids land with its GSHHG shoreline, not with our map's land mask, so its routes can cut corners that are land cells on our map (or keep off coasts that are water cells). The route follower then steers around our land as `isochrone` does. On synthetic maps it sees no land at all.
- **Cost.** One OpenCPN start per route (tens of seconds), and one at a time per profile.
- GRIB1 lead times are one byte: forecasts longer than 255 h are cut there.

## Tests

`test_grib1_round_trip_is_the_forecast_wind` (u/v values, row order, lead times, reference time), `test_opencpn_is_optional_and_refused_with_the_setup_hint` (no `OPENCPN_HOME`, program without a profile, `sailor-rhplan run --controllers opencpn` exits with code 2 before reading the map, the default controllers need nothing), `test_opencpn_headless_scenario_and_command`, `test_opencpn_route_reads_the_plugin_result` (with and without `timeUtc`, failed result), `test_opencpn_policy_sails_the_plugin_route` (a stand-in for `OpenCPN` that returns the plugin's result format). None needs OpenCPN. See [testing](../reference/testing.md).

## Related

- [baselines.external](baselines.external.md): `ExternalRoutePolicy`, `MapGeo`, the polar file, `gweatherrouting`
- [baselines.routing](baselines.routing.md): our isochrone routing
- [conventions](../reference/conventions.md): direction conventions (GRIB u/v are where the air moves to)
