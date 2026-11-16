# Planner results

Map: 20 x 20 cells of 5 km, 360 water cells; 241,920 product states per time slice, H = 112 steps of 3 h. Data: synthetic data (no Open-Meteo).

## Weather chain

| from \ to | calm | building | storm | share of hours |
|---|---|---|---|---|
| calm | 0.625 | 0.321 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.009 | 0.018 | 0.018 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.009 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 3.8% |
| building | 0.055 | 0.672 | 0.232 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.008 | 0.016 | 0.016 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.002 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 21.8% |
| storm | 0.000 | 0.140 | 0.696 | 0.124 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.002 | 0.027 | 0.007 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.001 | 0.001 | 0.002 | 0.000 | 0.000 | 0.000 | 0.000 | 37.6% |

Lag 3 h, fitted on the training period ('2025-06-01', '2025-09-30').

## Feasibility and synthesis

Constraint Pr(return) >= 0.95 (target p = 0.95).

| departure | V_ret(s0) | best V_ret on departure | mu | Pr(mission) | Pr(return) | Pr(mission) without constraint | planner |
|---|---|---|---|---|---|---|---|
| calm, wind from N | 1.0000 | 1.0000 | 0 | 96.1% | 98.7% | 96.1% | departs |
| calm, wind from NE | 1.0000 | 1.0000 | 0 | 95.9% | 98.7% | 95.9% | departs |
| calm, wind from E | 1.0000 | 1.0000 | 0 | 95.9% | 98.7% | 95.9% | departs |
| calm, wind from SE | 1.0000 | 1.0000 | 0 | 95.9% | 98.7% | 95.9% | departs |
| calm, wind from S | 1.0000 | 1.0000 | 0 | 95.7% | 98.6% | 95.7% | departs |
| calm, wind from SW | 1.0000 | 1.0000 | 0 | 95.9% | 98.7% | 95.9% | departs |
| calm, wind from W | 1.0000 | 1.0000 | 0 | 95.9% | 98.7% | 95.9% | departs |
| calm, wind from NW | 1.0000 | 1.0000 | 0 | 96.2% | 98.8% | 96.2% | departs |
| building, wind from N | 1.0000 | 1.0000 | 0 | 96.0% | 98.7% | 96.0% | departs |
| building, wind from NE | 1.0000 | 1.0000 | 0 | 95.8% | 98.7% | 95.8% | departs |
| building, wind from E | 1.0000 | 1.0000 | 0 | 95.7% | 98.6% | 95.7% | departs |
| building, wind from SE | 1.0000 | 1.0000 | 0 | 95.9% | 98.7% | 95.9% | departs |
| building, wind from S | 1.0000 | 1.0000 | 0 | 95.8% | 98.7% | 95.8% | departs |
| building, wind from SW | 1.0000 | 1.0000 | 0 | 95.4% | 98.5% | 95.4% | departs |
| building, wind from W | 1.0000 | 1.0000 | 0 | 95.8% | 98.7% | 95.8% | departs |
| building, wind from NW | 1.0000 | 1.0000 | 0 | 95.8% | 98.6% | 95.8% | departs |
| storm, wind from N | 1.0000 | 1.0000 | 0 | 95.4% | 98.5% | 95.4% | departs |
| storm, wind from NE | 1.0000 | 1.0000 | 0 | 95.4% | 98.5% | 95.4% | departs |
| storm, wind from E | 1.0000 | 1.0000 | 0 | 95.4% | 98.5% | 95.4% | departs |
| storm, wind from SE | 1.0000 | 1.0000 | 0 | 95.6% | 98.5% | 95.6% | departs |
| storm, wind from S | 1.0000 | 1.0000 | 0 | 95.8% | 98.7% | 95.8% | departs |
| storm, wind from SW | 1.0000 | 1.0000 | 0 | 95.5% | 98.5% | 95.5% | departs |
| storm, wind from W | 1.0000 | 1.0000 | 0 | 95.2% | 98.4% | 95.2% | departs |
| storm, wind from NW | 1.0000 | 1.0000 | 0 | 95.8% | 98.7% | 95.8% | departs |

V_ret(s0) is 1 whenever the drone may dock at departure, so the proposal's feasibility test only bites through the mission: the planner refuses to start when no mission can succeed under the return constraint.

![value maps](value_maps.png)

## Trade-off

![trade-off](tradeoff.png)

| p | calm | building | storm |
|---|---|---|---|
| 0.8 | 96.0% | 95.9% | 95.6% |
| 0.85 | 96.0% | 95.9% | 95.6% |
| 0.9 | 96.0% | 95.9% | 95.5% |
| 0.93 | 95.9% | 95.8% | 95.5% |
| 0.95 | 95.9% | 95.8% | 95.5% |
| 0.97 | 95.8% | 95.7% | 95.4% |
| 0.99 | 95.5% | 95.4% | 94.9% |

## Recoverable region vs almost-sure region

R_p covers 85.2% of the (weather, damage, cell) states at t = 0 (88.0% with lambda_0 = 0). The almost-sure return region of the lambda_0 = 0 model covers 0.9%; it is contained in that model's R_p: True.

![regions](regions.png)

## Policy

![policy](policy.png)

## Evaluation

(a) Inside the MDP (5000 runs): the simulated rates must match the computed probabilities.

| departure | predicted mission | simulated | predicted return | simulated |
|---|---|---|---|---|
| calm, wind from N | 96.1% | 96.3% | 98.7% | 98.5% |
| calm, wind from NE | 95.9% | 95.8% | 98.7% | 98.5% |
| calm, wind from E | 95.9% | 95.8% | 98.7% | 98.5% |
| calm, wind from SE | 95.9% | 95.6% | 98.7% | 98.7% |
| calm, wind from S | 95.7% | 95.5% | 98.6% | 98.3% |
| calm, wind from SW | 95.9% | 96.2% | 98.7% | 98.8% |
| calm, wind from W | 95.9% | 95.7% | 98.7% | 98.6% |
| calm, wind from NW | 96.2% | 95.9% | 98.8% | 98.4% |
| building, wind from N | 96.0% | 95.7% | 98.7% | 98.7% |
| building, wind from NE | 95.8% | 95.7% | 98.7% | 98.3% |
| building, wind from E | 95.7% | 96.0% | 98.6% | 98.5% |
| building, wind from SE | 95.9% | 95.7% | 98.7% | 98.3% |
| building, wind from S | 95.8% | 95.9% | 98.7% | 98.7% |
| building, wind from SW | 95.4% | 95.5% | 98.5% | 98.4% |
| building, wind from W | 95.8% | 96.0% | 98.7% | 98.8% |
| building, wind from NW | 95.8% | 95.7% | 98.6% | 98.8% |
| storm, wind from N | 95.4% | 95.7% | 98.5% | 98.6% |
| storm, wind from NE | 95.4% | 95.6% | 98.5% | 98.7% |
| storm, wind from E | 95.4% | 95.4% | 98.5% | 98.5% |
| storm, wind from SE | 95.6% | 95.1% | 98.5% | 98.4% |
| storm, wind from S | 95.8% | 96.0% | 98.7% | 98.7% |
| storm, wind from SW | 95.5% | 95.2% | 98.5% | 98.4% |
| storm, wind from W | 95.2% | 95.4% | 98.4% | 98.2% |
| storm, wind from NW | 95.8% | 95.5% | 98.7% | 98.8% |

(b) continuous simulator, weather from the fitted chain; (c) continuous simulator, held-out real weather (95% intervals: Wilson for b, whole-week bootstrap for c).

| level | controller | n | mission | 95% CI | returned | 95% CI | lost | timeout | refused | MDP predicted mission / return |
|---|---|---|---|---|---|---|---|---|---|---|
| b | mdp-policy | 100 | 93.0% | 86.3%–96.6% | 95.0% | 88.8%–97.8% | 5.0% | 0.0% | 0.0% | 95.9% / 98.7% |
| b | waypoint | 100 | 64.0% | 54.2%–72.7% | 88.0% | 80.2%–93.0% | 12.0% | 0.0% | 0.0% |  |
| b | threshold | 100 | 65.0% | 55.3%–73.6% | 86.0% | 77.9%–91.5% | 14.0% | 0.0% | 0.0% |  |
| c | mdp-policy | 47 | 66.0% | 40.9%–86.0% | 78.7% | 60.5%–93.2% | 21.3% | 0.0% | 0.0% | 95.9% / 98.7% |
| c | waypoint | 47 | 25.5% | 6.2%–46.4% | 40.4% | 15.6%–66.0% | 59.6% | 0.0% | 0.0% |  |
| c | threshold | 47 | 27.7% | 7.9%–48.8% | 38.3% | 16.0%–62.0% | 61.7% | 0.0% | 0.0% |  |

![tracks](tracks.png)

Monitor log of the MDP policy in the example mission:

```
    0.0 h  departure level 1: predicted Pr(mis)=0.959, Pr(ret)=0.987
```

## Timings

estimate: 0.1 s, synthesis: 209.7 s, tradeoff: 115.5 s, almost_sure: 3.6 s, eval_b: 39.7 s, eval_c: 14.7 s, total: 1094.7 s
