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
| calm, wind from N | 1.0000 | 1.0000 | 0 | 97.6% | 99.3% | 97.6% | departs |
| calm, wind from NE | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| calm, wind from E | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| calm, wind from SE | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| calm, wind from S | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| calm, wind from SW | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| calm, wind from W | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| calm, wind from NW | 1.0000 | 1.0000 | 0 | 97.7% | 99.3% | 97.7% | departs |
| building, wind from N | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| building, wind from NE | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| building, wind from E | 1.0000 | 1.0000 | 0 | 97.3% | 99.2% | 97.3% | departs |
| building, wind from SE | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| building, wind from S | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| building, wind from SW | 1.0000 | 1.0000 | 0 | 97.1% | 99.1% | 97.1% | departs |
| building, wind from W | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| building, wind from NW | 1.0000 | 1.0000 | 0 | 97.3% | 99.2% | 97.3% | departs |
| storm, wind from N | 1.0000 | 1.0000 | 0 | 97.0% | 99.1% | 97.0% | departs |
| storm, wind from NE | 1.0000 | 1.0000 | 0 | 97.0% | 99.1% | 97.0% | departs |
| storm, wind from E | 1.0000 | 1.0000 | 0 | 97.0% | 99.1% | 97.0% | departs |
| storm, wind from SE | 1.0000 | 1.0000 | 0 | 97.2% | 99.1% | 97.2% | departs |
| storm, wind from S | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |
| storm, wind from SW | 1.0000 | 1.0000 | 0 | 97.1% | 99.0% | 97.1% | departs |
| storm, wind from W | 1.0000 | 1.0000 | 0 | 96.9% | 99.0% | 96.9% | departs |
| storm, wind from NW | 1.0000 | 1.0000 | 0 | 97.4% | 99.2% | 97.4% | departs |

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
| calm, wind from N | 97.6% | 97.5% | 99.3% | 99.2% |
| calm, wind from NE | 97.4% | 97.4% | 99.2% | 99.3% |
| calm, wind from E | 97.4% | 97.1% | 99.2% | 99.1% |
| calm, wind from SE | 97.4% | 97.4% | 99.2% | 99.1% |
| calm, wind from S | 97.4% | 97.1% | 99.2% | 99.1% |
| calm, wind from SW | 97.4% | 97.9% | 99.2% | 99.4% |
| calm, wind from W | 97.4% | 97.3% | 99.2% | 99.1% |
| calm, wind from NW | 97.7% | 97.3% | 99.3% | 99.2% |
| building, wind from N | 97.4% | 97.6% | 99.2% | 99.1% |
| building, wind from NE | 97.4% | 97.1% | 99.2% | 99.3% |
| building, wind from E | 97.3% | 97.4% | 99.2% | 99.2% |
| building, wind from SE | 97.4% | 97.0% | 99.2% | 98.9% |
| building, wind from S | 97.4% | 97.5% | 99.2% | 99.3% |
| building, wind from SW | 97.1% | 97.1% | 99.1% | 99.2% |
| building, wind from W | 97.4% | 97.7% | 99.2% | 99.5% |
| building, wind from NW | 97.3% | 97.6% | 99.2% | 99.3% |
| storm, wind from N | 97.0% | 96.9% | 99.1% | 99.4% |
| storm, wind from NE | 97.0% | 96.7% | 99.1% | 98.9% |
| storm, wind from E | 97.0% | 96.7% | 99.1% | 99.0% |
| storm, wind from SE | 97.2% | 96.7% | 99.1% | 98.6% |
| storm, wind from S | 97.4% | 97.0% | 99.2% | 99.1% |
| storm, wind from SW | 97.1% | 97.4% | 99.0% | 98.9% |
| storm, wind from W | 96.9% | 97.3% | 99.0% | 99.1% |
| storm, wind from NW | 97.4% | 97.6% | 99.2% | 99.5% |

(b) continuous simulator, weather from the fitted chain; (c) continuous simulator, held-out real weather (95% intervals: Wilson for b, whole-week bootstrap for c).

| level | controller | n | mission | 95% CI | returned | 95% CI | lost | timeout | refused | MDP predicted mission / return |
|---|---|---|---|---|---|---|---|---|---|---|
| b | mdp-policy | 100 | 93.0% | 86.3%–96.6% | 97.0% | 91.5%–99.0% | 3.0% | 0.0% | 0.0% | 97.4% / 99.2% |
| b | waypoint | 100 | 66.0% | 56.3%–74.5% | 87.0% | 79.0%–92.2% | 13.0% | 0.0% | 0.0% |  |
| b | threshold | 100 | 66.0% | 56.3%–74.5% | 86.0% | 77.9%–91.5% | 14.0% | 0.0% | 0.0% |  |
| c | mdp-policy | 47 | 61.7% | 41.5%–78.6% | 83.0% | 71.9%–92.5% | 17.0% | 0.0% | 0.0% | 97.4% / 99.2% |
| c | waypoint | 47 | 25.5% | 6.2%–46.4% | 40.4% | 15.6%–66.0% | 59.6% | 0.0% | 0.0% |  |
| c | threshold | 47 | 27.7% | 7.9%–48.8% | 38.3% | 16.0%–62.0% | 61.7% | 0.0% | 0.0% |  |

![tracks](tracks.png)

Monitor log of the MDP policy in the example mission:

```
    0.0 h  departure level 1: predicted Pr(mis)=0.974, Pr(ret)=0.992
```

## Timings

estimate: 53247.7 s, synthesis: 3191.2 s, tradeoff: 1886.2 s, almost_sure: 6728.4 s, eval_b: 39.3 s, eval_c: 15.2 s, total: 65816.4 s
