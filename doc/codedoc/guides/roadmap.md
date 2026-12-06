---
tags: [codedoc, roadmap]
---

# Roadmap

Back to [index](../README.md).

## Project goal

A sail drone patrols a bounded sea area, visits checkpoints inside time windows, must never be lost, and returns to base for repair when a storm damages it. A simplified MDP is built on top of the simulator, and a provably safe policy is tested against it.

The course proposal (`doc/reports/proposal.tex`) fixes the details: the area off Florida's Atlantic coast near 29° N (Gulf Stream about 100 km offshore in the east, base on the western coast; extent and cell size not fixed yet, chosen by what the MDP can afford), five checkpoints in order with time windows, and a mission policy that maximises mission success subject to returning home with probability ≥ 0.95.

## Done

- **Map builder:** [mapbuilder](../mapbuilder/mapbuilder.md). It produces the [dataset-format](../reference/dataset-format.md) for any centre, cell size, map size and date range (2025 onward).
- **Simulator engine and viewer (first version):** [engine](../engine/engine.md). Vessel base class with swappable control schemes, a Saildrone demo vessel, wave losses, a damage model with the beam-sea factor, a base cell with repair, harbour mooring and docking, grounding and map-edge checks, and an interactive viewer with keyboard control (`sailor-sim`).
- **Receding-horizon planner (first version):** [rhplan](../rhplan/rhplan.md). The updated proposal (`doc/reports/proposal2.tex`): daily forecast-driven window MDPs, max Pr(mission) s.t. Pr(lost) ≤ δ with V_safe, the R_δ shield, abort, Lagrangian bisection and the exact LP, the almost-sure comparison, per-window or carried budget, two baselines, levels a/b/c, trade-off over δ (`sailor-rhplan`). Forecasts are synthetic (recorded weather + errors) or, for wind, archived GFS runs ([roadmap › Forecast layer](roadmap.md#forecast-layer)). Scenarios for the three areas are in `data/scenarios/rh_*.json`; their 2025 maps still have to be built.
- **Planner (first version):** [planner](../planner/planner.md). Everything in the proposal's approach: weather chain, Monte Carlo MDP, mission automaton, return values and R_p, shielded Lagrangian synthesis with the runtime monitor, almost-sure comparison, two baselines, evaluation at three levels, figures and a report (`sailor-plan`). Demonstrated on a synthetic season (`data/results/`).

## Planned

The forecast layer and storm cells are not used by the proposal and are optional.

### Data for the proposal area

- Build 2025 for the proposal's area with `scripts/build_florida_2025.sh` (29.0° N, 80.25° W, 30 × 30 cells of 5 km; about 2800 weighted calls per month, so one month per day of quota; resumable), then `sailor-plan run data/maps/florida_2025.nc --scenario data/scenarios/florida.json --out data/results/florida`. About 850 water cells: estimation scales linearly from the demo's 360 cells.
- If the grid stays open in the proposal, choose extent and cell size from the MDP's cost: about `C · 4 · n_w · (n_cp + 2)` product states per time slice (120 N² for an N × N grid with three weather levels and five checkpoints) and `n_w · (K + 1) · 4 · C · samples` simulation runs.
- Decide between Open-Meteo and the Copernicus provider (branch `feature/copernicus-provider`); the proposal's data paragraph and attribution must name the one used.

### Open modelling questions

- **Weather state:** three levels lose the wind direction and the persistence of real weather; `wind_sectors = 4` is implemented as an option. A richer spatial weather model or an adversarial weather player (stochastic game) are the extensions the proposal asks the instructor about.
- **Repair time:** repair is instant in the base cell.

### Forecast layer

Archived forecasts for the same grid and dates at several lead times, so the drone can act on a real forecast that is then scored against what actually happened.

- **Wind: done (first version).** `sailor-map forecasts MAP` ([mapbuilder.forecasts](../mapbuilder/mapbuilder.forecasts.md)) fetches GFS wind speed, direction and gusts from the Open-Meteo Previous Runs API into `<map>_forecasts.nc` with a `lead_day` dimension; [planners.utils.forecast](../planners-utils/planners.utils.forecast.md) `ArchivedForecast` reads it (`"kind": "archive"`). First use: Hurricane Erin, `data/scenarios/rh_virgin_islands_erin_gfs.json`.
- **Waves and currents: not available.** The marine API has no archived runs (nulls for `_previous_dayN`, [open-meteo › Forecast APIs](../reference/open-meteo.md#forecast-apis)); they stay recorded weather + synthetic errors, as the updated proposal says.
- Still to do: fit the error sizes of `ForecastSpec` (waves, currents) from the wind archive; ECMWF wind forecasts if Open-Meteo archives gusts for `ecmwf_ifs025` later (GFS differs from the ECMWF recorded weather, [mapbuilder.forecasts › Gotchas](../mapbuilder/mapbuilder.forecasts.md#gotchas)).

### Storm cells

Cells flagged as dangerous using thresholds on `wind_speed`, `wind_gusts` or `wave_height`. All inputs are already in the dataset; the thresholds are still to be chosen.

## Related

[architecture](architecture.md) · [refactor plan](refactor-plan.md) · [conventions](../reference/conventions.md)
