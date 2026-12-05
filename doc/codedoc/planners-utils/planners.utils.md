---
tags: [codedoc, planners-utils, component]
source: src/planners/utils/
---

# Planner utilities

Back to [index](../README.md) · see also [baselines](../baselines/baselines.md), [rhplan](../rhplan/rhplan.md), [planner](../planner/planner.md), [architecture](../guides/architecture.md).

## Purpose

The reusable parts of the planners: code that the receding-horizon planner, the first planner and the baseline policies all build on, and that is neither a policy nor a planner. Helpers that do not need a planner's scenario (angles, process pools, statistics, ...) stay in the simulator's [utils](../utils/utils.md).

## Modules

- [planners.utils.forecast](planners.utils.forecast.md): `Forecaster`, `PerfectForecast`, `SyntheticForecast`, `ArchivedForecast`, `make_forecaster`, `forecast_truth` (level b weather), `ForecastSpec`
- [planners.utils.geometry](planners.utils.geometry.md): `corridor_clear`, `Grid`, `clearance_km`, `water_distances`, `MOVES`
- [planners.utils.mission](planners.utils.mission.md): `MissionRunnerBase`
- [planners.utils.sparse](planners.utils.sparse.md): `csr_arrays`, `csr_from`

## Who uses what

| Module | Used by |
|---|---|
| `forecast` | `rhplan` (scenario, model store, pipeline, CLI, viewer, benchmarks); the threshold rule and the routers read the forecast it makes through `ctx.forecast_env()` |
| `geometry` | the baseline policies (corridor checks, routing grid), `rhplan.base.synth` (distances over water for the terminal value), `rhplan.extensions.coarse` (clearance) |
| `mission` | `planner.execute.MissionRunner`, `rhplan.base.runner.RHMissionRunner` |
| `sparse` | `planner.estimate.TransitionModel`, `rhplan.base.abstraction.WindowModel` (save and load) |

## Gotchas

- The doc notes are named `planners.utils.*`, not `utils.*`, so they do not collide with the simulator's [utils](../utils/utils.md) notes.
- `simulator` never imports `planners`, so nothing in the simulator may use these modules; `mapbuilder.forecasts` only writes the archive that `ArchivedForecast` reads.

## Tests

`tests/test_forecasts.py`, `tests/test_rhplan.py`. See [testing](../reference/testing.md).

## Related

[baselines](../baselines/baselines.md) · [rhplan](../rhplan/rhplan.md) · [utils](../utils/utils.md)
