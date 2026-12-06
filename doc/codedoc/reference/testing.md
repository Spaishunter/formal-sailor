---
tags: [codedoc, testing]
---

# Testing

Back to [index](../README.md).

## Running

```bash
.venv/bin/pytest                                   # the fast tests (the default skips the slow ones)
.venv/bin/pytest -m slow                           # only the slow ones (~6 min)
.venv/bin/pytest -m ""                             # everything
.venv/bin/pytest tests/test_interp.py              # one file
.venv/bin/pytest tests/test_build.py::test_second_build_makes_zero_network_calls   # one test
.venv/bin/pytest -k wrap                           # by name
```

pytest is configured in `pyproject.toml` (`testpaths = ["tests"]`). `addopts` skips the tests marked `@pytest.mark.slow` (the expected-best-path searches of `test_testmaps.py`, the Quarto render in `test_evaluation.py`, the benchmark runs in `test_rhplan_feedback.py`; together about 6 of the 8.5 minutes of the whole suite): `-m slow` runs only them, `-m ""` everything. Mark a new test `slow` when it takes more than about 10 s, and run `-m slow` before a merge.

## Rule: no real network

The tests never call Open-Meteo. `responses` intercepts every HTTP request, and an unregistered URL fails the test. To check behaviour against the real API, run a manual build, for example with `sailor-map build … --dry-run`, or a small real map.

## Fixtures (`tests/conftest.py`)

| Name | What |
|---|---|
| `fake_api` | a `FakeOpenMeteo` that answers the archive, marine and Previous Runs endpoints (`<var>_previous_dayN` = the base value + N, directions unchanged, so lead days can be told apart). It parses the multi-location query and returns one JSON element per location, with hourly times for the requested dates |
| `FakeOpenMeteo.value` | `f(var, lat, lon, hour)`, replaceable per test; the defaults are listed in `_default_value` (e.g. westerly wind, 1 m waves, 0.3 m/s current towards 45°) |
| `FakeOpenMeteo.marine_land_is_null` | marine variables are `null` at GLOBE land points (default True), which simulates coastal gaps |
| `FakeOpenMeteo.marine_all_null` | every marine value is `null`, which simulates out-of-coverage dates |
| `FakeOpenMeteo.calls` | number of HTTP requests that reached the fake (cached ones don't) |
| `build_kwargs` | isolated `data_dir` in `tmp_path`, a `log` that collects lines into `build_kwargs["_lines"]`, and `today=TODAY` (2026-11-13) |
| `kw(build_kwargs)` | strips the private `_lines` key before passing the rest to `build_map` |

## What is covered

| File | Covers |
|---|---|
| `test_grid.py` | [mapbuilder.grid](../mapbuilder/mapbuilder.grid.md) geometry |
| `test_landmask.py` | [mapbuilder.landmask](../mapbuilder/mapbuilder.landmask.md) on real coastlines |
| `test_fetch.py` | [mapbuilder.fetch](../mapbuilder/mapbuilder.fetch.md) weights, limiter, lattices |
| `test_interp.py` | [mapbuilder.interp](../mapbuilder/mapbuilder.interp.md) including the 0/360 wrap and fill reporting |
| `test_build.py` | [mapbuilder.build](../mapbuilder/mapbuilder.build.md) end to end: dataset content, cache hit on rebuild, coverage errors, empty marine data, time step, budget |
| `test_forecasts.py` | [mapbuilder.forecasts](../mapbuilder/mapbuilder.forecasts.md): lead day L = `_previous_day(L+1)`, u/v, cache, dry run, model check, and `ArchivedForecast` reading the archive |
| `test_preview_cli.py` | [mapbuilder.preview](../mapbuilder/mapbuilder.preview.md) and [mapbuilder.cli](../mapbuilder/mapbuilder.cli.md) |
| `test_copernicus.py` | [mapbuilder.copernicus](../mapbuilder/mapbuilder.copernicus.md) with fake CDS and Copernicus Marine clients (no network): values, units, caching, zip merge, month split, coverage errors |
| `test_engine.py` | [engine.environment](../engine/engine.environment.md), [engine.vessel](../engine/engine.vessel.md), [engine.simulation](../engine/engine.simulation.md) on `synthetic_map` data (no build, no network) |
| `test_viewer.py` | [viewer.app](../viewer/viewer.app.md) key handling and [viewer.cli](../viewer/viewer.cli.md), headless under Agg |
| `test_navigation.py` | [rhplan.extensions.navigation](../rhplan/rhplan.extensions.navigation.md): the pointer controllers (never into the no-go cone, close-hauled, tacking timer, VMG table, the line controller against the Jaulin & Le Bars law and its corridor tacks, names), `steer` in [engine.batch](../engine/engine.batch.md) (keeps sailing when the wind turns into the pointer; `None` is the held heading) and in [engine.batch_torch](../engine/engine.batch_torch.md) against numpy, the scenario key and cache key, a policy mission on pointers, the `--naive_navigation` flag |
| `test_rhplan.py` | [rhplan](../rhplan/rhplan.md): hazard integration and visited cells in [engine.batch](../engine/engine.batch.md), the edge geofence, the land margin (numpy, torch, and the window model), [engine.batch_torch](../engine/engine.batch_torch.md) against numpy (CPU exact, CUDA / Intel XPU / Apple MPS if present), device selection and precision, forecasters (a shorter forecast is the first part of a longer one, so level b replays the planner's forecast), window-model invariants, the reachable-only model against the full one, longer late steps (schedule and checks, the executed part unchanged, the discount per step length), coarse states (connected log-polar groups, shared rows after the switch, the fine model before it, settings and store keys), the naive sailor (timed tacks, around an island), the Jaulin & Le Bars law against the paper, isochrone routes and both published controllers around an island upwind, the third-party routers ([baselines.external](../baselines/baselines.external.md): the `.pol` file read by `weatherrouting`, wind units, GWeatherRouting around the island and its re-routing, skipped without the package; [baselines.opencpn](../baselines/baselines.opencpn.md): GRIB1 round trip, headless scenario and command, result parsing and a mission with a stand-in for OpenCPN, refusal without it), the solver against an independent dense reference on a hand-built line, LP vs Lagrangian, abort, shield, almost-sure region, controllers and level a, mission tasks and spawned workers against the serial missions (the Windows path), damage-model overrides (`vessel_class`, the planner's model against the drone's true one, the model cache key), the model store when another worker saved the same model first (Windows), eval workers building on numpy, progress states (the level set, the value ranking, Pr(progress) exact on the line, the subgoal planner, each leg's observed progress against its probability at level a, weighted water distances and weather-aware progress states), the viewer on a receding-horizon mission, `sailor-rhplan plan` |
| `test_layout.py` | the package split: `simulator` never imports `planners`, both planners registered as [viewer.policies](../viewer/viewer.policies.md) sources and recognising their folders, and [utils](../utils/utils.md) angles, `wilson`, `period_mask` |
| `test_evaluation.py` | [evaluation](../evaluation/evaluation.md): config validation with field paths, built-in and decorator-registered metrics, intervals and paired tests, map checksums, the agent flags, the whole `eval-policy` pipeline on a tiny synthetic map with a test policy source (1 and 2 workers, injected crash, `--skip-run` reproducibility, baseline reuse, exit status), the baseline cache shared between evaluations and policies, the last checkpoint counted, best and second-best marks, the PDF render with notes kept (skipped without quarto) |
| `test_testmaps.py` | [mapgen.testmaps](../mapgen/mapgen.testmaps.md): every behaviour test map is well formed and sets up what it claims (calm direct line, risky short maze route, storm timing, upwind checkpoint, reef drift); the expected best paths ([mapgen.paths.search](../mapgen/mapgen.paths.search.md)) |
| `test_utils.py` | [utils](../utils/utils.md): bearings and wrapping, speed/direction round trips, intervals and row grouping, `to_json`, `pmap` sharing state with fork and spawn workers |
| `test_planner.py` | engine extensions (beam seas, base, harbour), [engine.batch](../engine/engine.batch.md) against `Simulation`, [planner.weather](../planner/planner.weather.md), [planner.scenario](../planner/planner.scenario.md), the automaton and [planner.solve](../planner/planner.solve.md) on hand-built models (incl. an independent dense reference and, if installed, pymdptoolbox), end to end on a small `synthetic_season`, the controllers, `sailor-plan` |

## Writing new tests

- Use `fake_api` and `build_kwargs` for anything that calls `build_map`. Keep grids small (about 10–12 cells, 1–2 days) so the suite stays fast.
- Assert `fake_api.calls == 0` when testing errors that must happen before fetching.
- Pick test sites whose geography is known to be stable in GLOBE (see `test_landmask.py`).
- Planner tests use `synthetic_season` ([mapgen.synthetic › synthetic_season](../mapgen/mapgen.synthetic.md#synthetic_season)) or hand-built `TransitionModel`s (`line_model` in `test_planner.py`); keep maps at about 8 cells and a few samples.
- Engine tests don't need `build_map`: use `synthetic_map` ([mapgen.synthetic › synthetic_map](../mapgen/mapgen.synthetic.md#synthetic_map)) and overwrite fields for uniform conditions (the `calm` helper in `test_engine.py`).
