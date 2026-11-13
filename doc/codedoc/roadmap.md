---
tags: [codedoc, roadmap]
---

# Roadmap

Back to [[index]].

## Project goal

A sail drone patrols a bounded sea area, visits checkpoints inside time windows, must never be lost, and returns to base for repair when a storm damages it. A simplified MDP is built on top of the simulator, and a provably safe policy is tested against it.

The course proposal (`doc/reports/proposal.tex`) fixes the details: the area off Florida's Atlantic coast near 29° N (Gulf Stream about 100 km offshore in the east, base on the western coast; extent and cell size not fixed yet, chosen by what the MDP can afford), five checkpoints in order with time windows, and a mission policy that maximises mission success subject to returning home with probability ≥ 0.95.

## Done

- **Map builder:** [[mapbuilder]]. It produces the [[dataset-format]] for any centre, cell size, map size and date range (2025 onward).
- **Simulator engine and viewer (first version):** [[engine]]. Vessel base class with swappable control schemes, a Saildrone demo vessel, wave losses, a damage model, grounding and map-edge checks, and an interactive viewer with keyboard control (`sailor-sim`).

## Planned

The MDP track below is what the proposal commits to. Forecast layer and storm cells are not used by the proposal and are optional.

### Data for the proposal area

- Choose the extent and cell size from the MDP's cost (about 120 N² states per time slice for an N × N grid, plus the simulation runs needed to estimate it), then build the map near 29° N for most of 2025, including the storm season (June to November), so there are training and held-out months. For scale, a 30 × 30 hourly map is about 1 MB per day (roughly 370 MB per year) and uses a large share of the daily Open-Meteo quota, so build it month by month with `--dry-run` first.
- Decide between Open-Meteo and the Copernicus provider (branch `feature/copernicus-provider`); the proposal's data paragraph and attribution must name the one used.

### Engine extensions

- **Beam-sea damage term:** multiply the wave term of the hazard by `1 + β sin²ψ`, with ψ the angle between heading and wave direction ([[engine.vessel#Vessel]]).
- **Base and checkpoints:** a base cell with zero hazard that repairs the drone (`damage ← 0`), a dock action that ends the run as *home*, and checkpoint cells with time windows.
- **Wait action:** no loiter mode exists. Pointing into the wind gives speed 0 and pure current drift, which may serve as "wait".
- **Grounding:** decide whether `GROUNDED` counts as lost in the evaluation; leaving the map (`OUT_OF_BOUNDS`) does.
- **Runs under sampled conditions:** estimating the MDP needs simulator runs with conditions drawn per weather level rather than replayed from a map, e.g. via datasets built like [[engine.environment#synthetic_map]].

### MDP abstraction and synthesis

- **Weather chain:** label each hour calm / building / storm from region-wide maximum gusts and wave height; count transitions at the MDP step Δ (3–6 h).
- **Motion and damage:** for each water cell, damage level, action (K headings + wait + dock) and weather level, run the simulator from random start points for Δ and record the landing cell and number of damage events together. At about 33 µs per simulator step, 100 runs per configuration cost roughly 5–27 CPU-hours, so parallelise or vectorise.
- **Synthesis:** product with the mission DFA (progress counter 0–5, *done*, *failed*), backward induction for the return values and the recoverable region `R_p`, Lagrangian bisection for the constrained mission policy, and a runtime monitor. A policy drives a vessel through `Vessel.set_control` and `Simulation.step` ([[engine.simulation]]); `Environment.cell_of` maps positions to cells ([[engine.environment]]).
- **Evaluation:** the policy run inside the MDP, in the simulator with sampled weather, and in the simulator on held-out real weather; baselines are a straight-line waypoint follower and a threshold rule.

### Forecast layer

Archived forecasts for the same grid and dates at several lead times, so the drone can act on a real forecast that is then scored against what actually happened.

- Source: Open-Meteo Previous Runs API (`*_previous_day1..7`), from January 2024 for most models; see [[open-meteo#Forecast APIs]].
- Only weather variables are confirmed. Wave and current forecasts at several lead times still need to be checked.
- Implementation hook: a new `Source` in [[mapbuilder.sources]] (or a sibling registry), and a `lead_time` dimension in the dataset ([[dataset-format#Room for later components]]).

### Storm cells

Cells flagged as dangerous using thresholds on `wind_speed`, `wind_gusts` or `wave_height`. All inputs are already in the dataset; the thresholds are still to be chosen.

## Related

[[architecture]] · [[conventions]]
