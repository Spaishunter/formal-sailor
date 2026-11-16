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
| calm, wind from N | 1.0000 | 1.0000 | 0 | 96.9% | 99.1% | 96.9% | departs |
| calm, wind from NE | 1.0000 | 1.0000 | 0 | 96.8% | 99.1% | 96.8% | departs |
| calm, wind from E | 1.0000 | 1.0000 | 0 | 96.7% | 99.1% | 96.7% | departs |
| calm, wind from SE | 1.0000 | 1.0000 | 0 | 96.7% | 99.1% | 96.7% | departs |
| calm, wind from S | 1.0000 | 1.0000 | 0 | 96.6% | 99.1% | 96.6% | departs |
| calm, wind from SW | 1.0000 | 1.0000 | 0 | 96.7% | 99.1% | 96.7% | departs |
| calm, wind from W | 1.0000 | 1.0000 | 0 | 96.7% | 99.1% | 96.7% | departs |
| calm, wind from NW | 1.0000 | 1.0000 | 0 | 97.0% | 99.1% | 97.0% | departs |
| building, wind from N | 1.0000 | 1.0000 | 0 | 96.8% | 99.1% | 96.8% | departs |
| building, wind from NE | 1.0000 | 1.0000 | 0 | 96.6% | 99.0% | 96.6% | departs |
| building, wind from E | 1.0000 | 1.0000 | 0 | 96.6% | 99.0% | 96.6% | departs |
| building, wind from SE | 1.0000 | 1.0000 | 0 | 96.7% | 99.0% | 96.7% | departs |
| building, wind from S | 1.0000 | 1.0000 | 0 | 96.6% | 99.1% | 96.6% | departs |
| building, wind from SW | 1.0000 | 1.0000 | 0 | 96.4% | 98.9% | 96.4% | departs |
| building, wind from W | 1.0000 | 1.0000 | 0 | 96.6% | 99.1% | 96.6% | departs |
| building, wind from NW | 1.0000 | 1.0000 | 0 | 96.6% | 99.0% | 96.6% | departs |
| storm, wind from N | 1.0000 | 1.0000 | 0 | 96.3% | 98.9% | 96.3% | departs |
| storm, wind from NE | 1.0000 | 1.0000 | 0 | 96.3% | 99.0% | 96.3% | departs |
| storm, wind from E | 1.0000 | 1.0000 | 0 | 96.3% | 98.9% | 96.3% | departs |
| storm, wind from SE | 1.0000 | 1.0000 | 0 | 96.5% | 98.9% | 96.5% | departs |
| storm, wind from S | 1.0000 | 1.0000 | 0 | 96.6% | 99.1% | 96.6% | departs |
| storm, wind from SW | 1.0000 | 1.0000 | 0 | 96.4% | 98.9% | 96.4% | departs |
| storm, wind from W | 1.0000 | 1.0000 | 0 | 96.3% | 98.9% | 96.3% | departs |
| storm, wind from NW | 1.0000 | 1.0000 | 0 | 96.7% | 99.1% | 96.7% | departs |

V_ret(s0) is 1 whenever the drone may dock at departure, so the proposal's feasibility test only bites through the mission: the planner refuses to start when no mission can succeed under the return constraint.

![value maps](value_maps.png)

## Trade-off

![trade-off](tradeoff.png)

| p | calm | building | storm |
|---|---|---|---|
| 0.8 | 97.5% | 97.4% | 97.1% |
| 0.85 | 97.5% | 97.4% | 97.1% |
| 0.9 | 97.5% | 97.4% | 97.1% |
| 0.93 | 97.5% | 97.4% | 97.1% |
| 0.95 | 97.4% | 97.3% | 97.1% |
| 0.97 | 97.4% | 97.3% | 97.0% |
| 0.99 | 97.3% | 97.2% | 96.9% |

## Recoverable region vs almost-sure region

R_p covers 85.2% of the (weather, damage, cell) states at t = 0 (88.0% with lambda_0 = 0). The almost-sure return region of the lambda_0 = 0 model covers 0.9%; it is contained in that model's R_p: True.

![regions](regions.png)

## Policy

![policy](policy.png)

## Evaluation

(a) Inside the MDP (5000 runs): the simulated rates must match the computed probabilities.

| departure | predicted mission | simulated | predicted return | simulated |
|---|---|---|---|---|
| calm, wind from N | 96.9% | 97.0% | 99.1% | 99.0% |
| calm, wind from NE | 96.8% | 96.9% | 99.1% | 99.1% |
| calm, wind from E | 96.7% | 97.1% | 99.1% | 99.1% |
| calm, wind from SE | 96.7% | 96.7% | 99.1% | 98.9% |
| calm, wind from S | 96.6% | 96.7% | 99.1% | 99.1% |
| calm, wind from SW | 96.7% | 96.7% | 99.1% | 99.0% |
| calm, wind from W | 96.7% | 96.8% | 99.1% | 99.0% |
| calm, wind from NW | 97.0% | 96.9% | 99.1% | 99.2% |
| building, wind from N | 96.8% | 96.5% | 99.1% | 99.2% |
| building, wind from NE | 96.6% | 96.4% | 99.0% | 99.0% |
| building, wind from E | 96.6% | 96.7% | 99.0% | 99.1% |
| building, wind from SE | 96.7% | 96.4% | 99.0% | 99.0% |
| building, wind from S | 96.6% | 96.4% | 99.1% | 99.1% |
| building, wind from SW | 96.4% | 96.4% | 98.9% | 98.7% |
| building, wind from W | 96.6% | 96.8% | 99.1% | 99.2% |
| building, wind from NW | 96.6% | 96.1% | 99.0% | 98.9% |
| storm, wind from N | 96.3% | 96.3% | 98.9% | 98.9% |
| storm, wind from NE | 96.3% | 96.4% | 99.0% | 99.1% |
| storm, wind from E | 96.3% | 95.9% | 98.9% | 98.8% |
| storm, wind from SE | 96.5% | 96.3% | 98.9% | 98.7% |
| storm, wind from S | 96.6% | 96.8% | 99.1% | 99.2% |
| storm, wind from SW | 96.4% | 95.9% | 98.9% | 98.7% |
| storm, wind from W | 96.3% | 96.7% | 98.9% | 99.0% |
| storm, wind from NW | 96.7% | 96.6% | 99.1% | 99.0% |

(b) continuous simulator, weather from the fitted chain; (c) continuous simulator, held-out real weather (95% intervals: Wilson for b, whole-week bootstrap for c).

| level | controller | n | mission | 95% CI | returned | 95% CI | lost | timeout | refused | MDP predicted mission / return |
|---|---|---|---|---|---|---|---|---|---|---|
| b | mdp-policy | 100 | 95.0% | 88.8%–97.8% | 99.0% | 94.6%–99.8% | 1.0% | 0.0% | 0.0% | 96.7% / 99.1% |
| b | waypoint | 100 | 66.0% | 56.3%–74.5% | 87.0% | 79.0%–92.2% | 13.0% | 0.0% | 0.0% |  |
| b | threshold | 100 | 66.0% | 56.3%–74.5% | 86.0% | 77.9%–91.5% | 14.0% | 0.0% | 0.0% |  |
| c | mdp-policy | 47 | 61.7% | 38.0%–84.0% | 85.1% | 68.3%–96.4% | 14.9% | 0.0% | 0.0% | 96.7% / 99.1% |
| c | waypoint | 47 | 25.5% | 6.2%–46.4% | 40.4% | 15.6%–66.0% | 59.6% | 0.0% | 0.0% |  |
| c | threshold | 47 | 27.7% | 7.9%–48.8% | 38.3% | 16.0%–62.0% | 61.7% | 0.0% | 0.0% |  |

![tracks](tracks.png)

Monitor log of the MDP policy in the example mission:

```
    0.0 h  departure level 1: predicted Pr(mis)=0.968, Pr(ret)=0.991
```

## Timings

estimate: 0.1 s, synthesis: 322.3 s, tradeoff: 57.8 s, almost_sure: 3.7 s, eval_b: 32.4 s, eval_c: 12.2 s, total: 925.9 s
