# Results for the final report

What the results show:

1. **Loss-bound fix:** the planner's losses were far above δ because the 3 h step was too coarse for the maps. With 1 h steps, success goes from 0.575 to 0.95 and loss stays under δ.
2. **Damage-model sensitivity:** if the real drone is weaker than the planner's damage model assumes, losses go above δ. If it is tougher, the drone just takes longer.
3. **Progress states (sub-goals):** each window can aim for a reachable intermediate goal, and the planner's per-leg probabilities of making progress match what actually happens. The sub-goal mode itself doesn't beat the default on these short test missions.
4. **Planner vs baselines:** over all departures, the planner reaches 0.95 success with 0.012 loss; the best baseline reaches 0.725.
5. **Loss bound δ from 0.01 to 0.2:** success doesn't change; a looser δ only shortens the storm_window crossing.
6. **Single-goal benchmarks:** the planner succeeds on all 4.
7. **Safety margin and carried budget:** no effect.
8. **Real hurricane (Erin):** the planner succeeds 2 of 2, but that is too few runs to claim much.

The sections below give each result's tables and figures in that order. The raw run folders, including the cached models, are about 2 GB and were not committed. This folder holds the summary tables (CSV), the key figures and the script that ran the δ, benchmark, margin/carry, departure and Erin runs (`run_all.sh`).

Conventions for every table:
- 8 test maps unless stated, level c: the drone sails the recorded weather while the planner plans from the forecasts.
- `success` and `loss` are fractions of missions. `mean_hours` averages over successful missions only, so it is NaN when an agent never succeeded.
- The planner's mean time looks longer than the baselines' because it also finishes the hard maps (maze, wind_channel) that most baselines fail.
- All planner runs use the current defaults: 1 h steps, δ = 0.05, synthesis at 0.03, `clip` progress mode, unless the agent name says otherwise.

Code status:

| Change | PR | Status |
|---|---|---|
| Loss-bound fix (1 h steps) | #8 | merged |
| Damage-model overrides and sweep | #9 | merged |
| Progress states (sub-goals) | #10 | merged |
| Weather-aware sub-goal | #11 | merged |

Each PR description explains the change, and the code docs (`doc/codedoc/`) are up to date. The runs in `run_all.sh` used the code of #11.

---

## 1. Loss-bound fix: why closed-loop loss was far above δ (PR #8)

Starting point: `doc/reports/policyreport/eval_all_configs.pdf` showed a planner loss of about 0.4 against δ = 0.05.

**Finding: the solver is right; the 3 h step was too coarse for the maps.**
- At level a, where the drone samples the planner's own model, observed loss matched the predicted loss: maze 0.23 vs 0.21 predicted, n = 60.
- In 3 h a held heading covers about 20 km, more than the 15–20 km corridors, so almost every heading grounds. Small forecast current errors then drift drones into the land margin.
- 1 h steps fix this. 1 h is now the default (committed in #8). It is affordable on Melissa: building the models takes 98 s instead of 63 s per window.

`tables/step_length.csv`, 8 maps × 5 seeds:

| Agent | Success | Loss |
|---|---|---|
| planner, 3 h steps (old default) | 0.575 | 0.15 |
| **planner, 1 h steps** | **0.95** | **0.025** |
| planner, 1 h, discount rescaled per hour | 0.95 | 0.05 |
| isochrone | 0.725 | 0.25 |
| line-following | 0.725 | 0.025 |
| naive | 0.60 | 0.15 |
| waypoint | 0.475 | 0.40 |
| threshold | 0.375 | 0.50 |

- The rescaled-discount row shows the gain comes from the step length, not from the time discount's per-step meaning.
- Per map, 1 h steps take maze from 0 to 0.8, upwind_channel from 0 to 1.0, reef_current from 0 to 0.8 and turn_back from 0.6 to 1.0.
- Figures: `maze_tracks_3h_steps.png` vs `maze_tracks_1h_steps.png`.

**Melissa** (1 h steps, 16 headings, 2-day windows; figure `melissa_tracks_1h_16headings.png`):
- Level a, n = 80: success 0.29, lost 0.12, aborted 0.59. Predicted loss 0.156 vs observed 0.125, so the solver is consistent.
- Level c, n = 4: 1 success, 3 lost to damage.
- The remaining losses come from the hurricane itself, where no safe policy exists, and from forecast error. The step length doesn't explain them. n is too small to compare with the 3 h result.

**Still open:**
- δ is per window, so a long mission can exceed δ in total. The carried budget, below, doesn't change outcomes.
- One maze seed grounds in every setting, from forecast error near walls.

## 2. Damage-model sensitivity (PR #9)

The sweep multiplies the damage rates (λ0 and the gust and wave coefficients) by 0.25–4, or moves the gust damage limit from 16 to 34 m/s. 5 storm maps × 5 seeds, per-seed forecasts.

There are two planner versions:
- `planner_knows_true_damage` (A): the planner's damage model matches the drone's.
- `planner_assumes_nominal_damage` (B): the planner keeps the nominal model while the real drone is weaker or tougher. This is model misspecification.

Tables: `tables/damage_rates_*.csv` and `tables/gust_limit_*.csv`.

| Setting | A success (loss) | B success (loss) |
|---|---|---|
| Rates ×0.25 | 0.96 (0.04) | 0.96 (0.04) |
| Rates ×1 (nominal) | 0.96 (0.04) | 0.96 (0.04) |
| Rates ×4 | 0.92 (0.08) | 0.84 (0.16) |
| Gust limit 16 m/s | 0.96 (0.04) | 0.84 (0.16) |
| Gust limit 34 m/s | 0.96 (0.04) | 0.96 (0.04) |

- **If the drone is weaker than the model assumes, B's loss exceeds δ** (0.16 vs 0.04–0.08 for A). An underestimated damage model is unsafe.
- **If the drone is tougher than assumed, B only loses time.** storm_window takes 30 h instead of 7–11 h, and turn_back 57 h instead of 18 h at limit 34.
- Baselines degrade as damage rises. Isochrone goes from 0.92 to 0.24 success over rates ×0.25 to ×4. Threshold is flat because it follows a fixed rule.
- Sanity check against reality: a Saildrone survived Hurricane Sam (Cat 4, about 15 m waves and over 50 m/s gusts). The nominal model predicts loss within about 15 minutes there, so it is far too pessimistic in extremes.

## 3. Progress states: sub-goals for each window (PRs #10 and #11)

This answers the professor's suggestion of intermediate goals for long missions.

- **New mode `progress_mode: subgoal`, opt-in.** Each window gets a reachable goal: the water cells about 1 m/s × the window length closer to the next checkpoint. The window maximizes Pr(reaching it) within δ.
- **New in every mode:** each window logs `pr_progress`, the probability that the leg makes progress. A long mission can then be read as a chain of legs, each with its own probability, which is the professor's point.

**Are the per-leg probabilities right?** 4 maps, replanning every 6 h; figure `leg_calibration.png`; tables `leg_calibration_*.csv`.

| Level | Legs | Predicted to progress | Actually did | z |
|---|---|---|---|---|
| a (planner's own model) | 375 | 191.2 | 185 | −1.5 |
| c (recorded weather) | 83 | 39.3 | 36 | −1.7 |

Both are within noise (|z| < 2). Level c is slightly optimistic, as forecast error would predict.

**Does subgoal mode help?** `tables/progress_states.csv` and `tables/weather_aware_subgoal.csv`:

| Agent | Success | Loss |
|---|---|---|
| 1-day windows, clip (default mode) | 0.90 | 0.075 |
| 1-day windows, subgoal (water distance) | 0.875 | 0.125 |
| 1-day windows, subgoal (weather-aware) | 0.925 | 0.075 |
| 2-day windows, any mode | 0.95 | 0.025 |

- The water-distance sub-goal ignores weather. On maze it pulls the drone onto the short route past the squall: 0.4, vs 1.0 for clip.
- The weather-aware version (`subgoal_risk_km`) charges storms as detours, which fixes maze (1.0).
- Overall the gain is 1 mission in 40, which is within noise. These test missions are short, so a 2-day window already sees the checkpoint. Subgoal stays opt-in. The honest conclusion is that it should matter on long missions, which we couldn't test at scale.

---

Sections 4–8 come from the runs in `run_all.sh` (Dec 5). `report_runs_SUMMARY.md` has the full notes.

## 4. Planner vs baselines, all 3 departure times per map

`tables/all_departures_vs_baselines.csv`, 80 missions per agent. This is the main comparison table:

| Agent | Success | Loss |
|---|---|---|
| **planner** | **0.95** | **0.012** |
| isochrone | 0.725 | 0.275 |
| line-following | 0.662 | 0.188 |
| naive | 0.538 | 0.312 |
| waypoint | 0.45 | 0.55 |
| threshold | 0.40 | 0.438 |

- The planner is the only agent at 1.0 on wind_channel and storm_maze.
- Its 4 failures: on reef_current, one timeout and one grounding; on turn_back, two timeouts.

## 5. Loss bound δ from 0.01 to 0.2

This is the trade-off curve promised in the proposal.

- Level c (`tables/delta_level_c.csv`): success stays at 0.95 for every δ. The only effect is on storm_window, where a looser δ lets the drone leave before the storm fully clears, with no losses:

  | δ | 0.01 | 0.02 | 0.05 | 0.1 | 0.2 |
  |---|---|---|---|---|---|
  | storm_window mean time | 30.3 h | 32.3 h | 28.0 h | 25.7 h | 20.5 h |

- Level a (`delta_tradeoff_level_a_*.png`): flat on wind_channel and maze. There the safe route is also the best route, so extra risk buys nothing.

## 6. Single-goal benchmarks

This answers the professor's first point. The figures are `bench_*_pareto.png` and `bench_*_tracks.png`.

| Benchmark | Planner | Waypoint |
|---|---|---|
| channel | success, 8.7 h | success, 33.7 h |
| storm_barrier | success, 14.7 h | lost |
| moving_front | success, 23.7 h | lost |
| upwind | success, 24.2 h | success, 12.8 h (faster) |

## 7. Safety margin and carried budget

`tables/margin_and_carry.csv`: synthesizing at 0.03 vs 0.05, and a per-window budget vs one carried across windows, give practically identical results (0.95–0.975 success, 0.025 loss).

## 8. Hurricane Erin with real GFS forecasts

`erin_gfs_tracks.png`, n = 2 departures: the planner, naive, isochrone and line-following succeed 2 of 2. Waypoint and threshold lose every drone. This is anecdotal.

## Limitations to state in the report

- Of the proposal's three study areas, only the Caribbean (Melissa, Erin) has maps. The coastal and offshore areas were never built.
- The test-map storms are "walls": gusts of 32–36 m/s against a 22 m/s limit. Borderline weather is barely tested, and the wave-damage terms are untested because test-map waves stay at or below 2 m.
- Few seeds: 5 per map, 10 for all departures, and n = 2–4 on the real hurricanes. There are no confidence intervals over resampled weeks.
- δ is a per-window bound, not a whole-mission guarantee.
- The damage model is too pessimistic in extreme weather (the Hurricane Sam check).
- Subgoal mode is untested on long multi-checkpoint missions, where it should matter most.

## How to reproduce

- **δ, benchmarks, margin/carry, departures, Erin:** `run_all.sh` in this folder. Run it from the repository root with bash; it writes to `data/results/report_runs/`.
  - Its `--policy` folder, `data/results/diag/maze`, is a local planner run. Make it first with `sailor-rhplan run data/maps/eval/maze.nc --scenario data/scenarios/eval/maze.json --out data/results/diag/maze`. It only identifies the planner: each agent sails each map's scenario from the config, with its `--settings` laid over it.
- **Damage sweep and progress states:** the PR descriptions (#9, #10, #11) give the commands.
- **Step length:** `eval-policy` with `data/scenarios/eval_step_hours.yaml`.
