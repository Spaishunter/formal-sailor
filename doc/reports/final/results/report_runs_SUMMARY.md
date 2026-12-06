# Report runs, Dec 5 2026 (run_all.sh; code: branch weather-subgoal)

## 1. Loss bound δ, level c (wind_channel, maze, storm_window, turn_back × 5 seeds) — delta_level_c/
- Success 0.95, loss 0.05 at every δ from 0.01 to 0.2. The one loss is maze seed 2, a forecast-error grounding that happens in every setting.
- **storm_window** is the one map where δ matters. Mean mission time, with no losses at any δ:
  - δ 0.01: 30.3 h
  - δ 0.02: 32.3 h
  - δ 0.05: 28.0 h
  - δ 0.1: 25.7 h
  - δ 0.2: 20.5 h

  A looser bound lets the drone leave before the storm has fully cleared; at δ ≥ 0.05 some seeds cross in 9.9 h.
- **wind_channel**: 22.4–22.9 h at every δ. The planner never takes the riskier fast routes (eval-maps gives 19.9 h at δ 0.05 and 17.2 h for the straight line).

## 4. δ trade-off at level a (wind_channel, maze; 30 runs per δ) — delta_level_a_*/
- Flat: success 1.0, predicted loss 0, the same median time at every δ (wind_channel 20 h, maze 37 h).
- On these maps the safe route is also the planner's best route: even at δ = 0.2, maze's squall shaft (about 1 in 6 lost) is not worth taking.

## 2. Single-goal benchmarks (Krishiv's) — bench/
| Benchmark | Planner (V_safe 1.000, Pr(mis) 1.000) | Waypoint |
|---|---|---|
| channel | success, 8.7 h | success, 33.7 h |
| storm_barrier | success, 14.7 h | lost |
| moving_front | success, 23.7 h | lost |
| upwind | success, 24.2 h | success, 12.8 h (faster) |

Pareto plots are in each benchmark's folder.

## 3. Safety margin and carried budget, 8 maps × 5 seeds — margin_carry/
| Agent | Success | Loss | Mean time |
|---|---|---|---|
| policy (δ 0.05, synthesised at 0.03, per window) | 0.95 | 0.025 | 32.9 h |
| nomargin (synthesised at 0.05) | 0.975 | 0.025 | 33.5 h |
| carry (budget carried across windows) | 0.95 | 0.025 | 32.9 h |

Practically identical. The margin and the carried budget don't change the outcomes on these maps.

## 5. All departures, test maps (10 runs per map over its 3 departures) — departures_full/
| Agent | Success | Loss |
|---|---|---|
| **planner** | **0.95** | **0.012** |
| isochrone | 0.725 | 0.275 |
| line-following | 0.662 | 0.188 |
| naive | 0.538 | 0.312 |
| waypoint | 0.45 | 0.55 |
| threshold | 0.40 | 0.438 |

The planner's 4 failures in 80 runs:
- reef_current, departure Jun 3: one timeout and one grounding.
- turn_back, departure Jun 6 15:00: two timeouts.

It is the only agent at 1.0 on wind_channel (the others score 0.1–0.3) and on storm_maze.

## 6. Hurricane Erin, GFS forecasts, levels b and c — erin_gfs/ (only 2 departures)
- Planner, naive, isochrone and line-following: 2 of 2 successes at level c.
- Waypoint and threshold: 0 of 2, every drone lost.
- n = 2, so this is anecdotal.
