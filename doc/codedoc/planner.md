---
tags: [codedoc, planner, component]
source: src/simulator/planner/
---

# Planner: MDP abstraction, synthesis, evaluation

Back to [[index]] · see also [[architecture]], [[roadmap]].

## Purpose

Implements the course proposal (`doc/reports/proposal.tex`): abstract the simulator into a finite-horizon MDP, compute the best return probability V_ret and the recoverable region R_p, synthesise a mission policy that maximises Pr(mission) subject to Pr(return) ≥ p, monitor V_ret at run time, compare with the almost-sure region and two baselines, and evaluate at three levels (inside the MDP, simulator with chain weather, simulator with held-out real weather).

Entry points:
- CLI: `sailor-plan synth-season | concat | run` ([[planner.cli]])
- Python: `run_pipeline(ds, scenario, out_dir)` ([[planner.pipeline]])

```bash
sailor-plan synth-season data/maps/synthetic_season.nc            # no network
sailor-plan run data/maps/synthetic_season.nc --scenario scenarios/synthetic.json --out results/synthetic --workers 6
scripts/build_florida_2025.sh                                     # real map, one month per day of API quota
sailor-plan run data/maps/florida_2025.nc --scenario scenarios/florida.json --out results/florida --workers 6
```

## Pipeline

```mermaid
flowchart LR
    MAP[(map dataset)] --> W[weather: levels, sectors, chain P_W]
    SC[scenario JSON] --> R[ResolvedScenario: cells, base, checkpoints]
    MAP --> E[estimate: Monte Carlo P_CD with BatchSim]
    W --> E
    R --> E
    E --> S[solve: return values, shield, Lagrangian synthesis, almost-sure region]
    S --> X[execute: policy + monitor, baselines in Simulation]
    X --> V[evaluate: levels a b c, intervals]
    V --> REP[report.md, figures, summary.json]
```

## The MDP

| Part | Definition | Where |
|---|---|---|
| state | (t, k, w, d, c): step, automaton state, weather state, damage level 0/0.25/0.5/0.75, water cell; plus *lost* and *home* | [[planner.solve]] |
| weather | level calm/building/storm from map-wide max gusts and wave height; optional wind sector | [[planner.weather]] |
| actions | K compass headings, wait (point into the wind; moored in port), dock (base only) | [[planner.solve]] |
| P_W | transition counts at lag Δ on the training hours | [[planner.weather]] |
| P_CD | Monte Carlo: random start in the cell, random training hour of that weather state, one Δ of replayed real conditions | [[planner.estimate]] |
| automaton | k checkpoints visited in order inside their windows; *failed* when a window closes | [[planner.solve#Mission]] |

## Decisions that go beyond the proposal

| Decision | Why |
|---|---|
| Runtime monitor built into the policy as a **shield**: where V_ret*(s) < p the policy is π_ret | the controller that runs is exactly the one whose probabilities are computed; the switch is per state (Markov), not latched |
| **Harbour**: a drone that sails into the base cell moors there | otherwise a 3 h step overshoots a 5 km base cell and "reach base" is never certain; same rule in [[engine.simulation]] and [[planner.batch]] |
| Planner **refuses to start** when the constrained Pr(mission) ≤ `min_mission` | V_ret(s0) = 1 whenever docking at departure is allowed, so the proposal's feasibility test can never fail by itself; the best return probability over the actions that leave is reported as well |
| Optional **wind sectors** in the weather state (`wind_sectors`) | with three levels only, the policy cannot see the wind direction and the chain loses its persistence; see the results in `results/` |
| Synthetic season map ([[engine.environment#synthetic_season]]) | develop and test without spending API quota; real maps plug in unchanged |

## Modules

- [[planner.scenario]]: `Scenario`, `Checkpoint`, `ResolvedScenario`
- [[planner.weather]]: weather states, `WeatherChain`, `chain_weather`
- [[planner.batch]]: `BatchSim`, the vectorised engine physics
- [[planner.estimate]]: `estimate`, `TransitionModel`
- [[planner.solve]]: `Mission`, `solve`, `solve_return`, `synthesize_all`, `tradeoff`, `almost_sure_region`, `forward_eval`, `simulate_mdp`
- [[planner.execute]]: controllers and `run_mission`
- [[planner.evaluate]]: levels b and c, metrics and intervals
- [[planner.pipeline]]: `run_pipeline` and the report; [[planner.figures]]
- [[planner.cli]]: `sailor-plan`

## Tests

`tests/test_planner.py`, see [[testing]].

## Related

[[engine]] · [[roadmap]] · [[conventions]]
