---
tags: [codedoc, roadmap]
---

# Roadmap

Back to [[index]].

## Project goal

A sail drone patrols a bounded sea area, visits checkpoints inside time windows, must never be lost, and returns to base for repair when a storm damages it. A simplified MDP is built on top of the simulator, and a provably safe policy is tested against it.

## Done

- **Map builder:** [[mapbuilder]]. It produces the [[dataset-format]] for any centre, cell size, map size and date range (2025 onward).
- **Simulator engine and viewer (first version):** [[engine]]. Vessel base class with swappable control schemes, a Saildrone demo vessel, wave losses, a damage model, grounding and map-edge checks, and an interactive viewer with keyboard control (`sailor-sim`).

## Planned

### Forecast layer

Archived forecasts for the same grid and dates at several lead times, so the drone can act on a real forecast that is then scored against what actually happened.

- Source: Open-Meteo Previous Runs API (`*_previous_day1..7`), from January 2024 for most models; see [[open-meteo#Forecast APIs]].
- Only weather variables are confirmed. Wave and current forecasts at several lead times still need to be checked.
- Implementation hook: a new `Source` in [[mapbuilder.sources]] (or a sibling registry), and a `lead_time` dimension in the dataset ([[dataset-format#Room for later components]]).

### Storm cells

Cells flagged as dangerous using thresholds on `wind_speed`, `wind_gusts` or `wave_height`. All inputs are already in the dataset; the thresholds are still to be chosen.

### Simulator and MDP

The boat and damage model exist ([[engine]]). Still to do: checkpoints and base (with repair), and the MDP abstraction (one grid cell is one state). A policy can drive a vessel through `Vessel.set_control` and `Simulation.step` ([[engine.simulation]]); `Environment.cell_of` maps positions to cells ([[engine.environment]]).

## Related

[[architecture]] · [[conventions]]
