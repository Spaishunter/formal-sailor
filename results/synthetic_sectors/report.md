# Planner results

Map: 20 x 20 cells of 5 km, 360 water cells; 120,960 product states per time slice, H = 112 steps of 3 h. Data: synthetic data (no Open-Meteo).

## Weather chain

| from \ to | calm | building | storm | share of hours |
|---|---|---|---|---|
| calm | 0.689 | 0.259 | 0.000 | 0.000 | 0.026 | 0.023 | 0.000 | 0.000 | 0.003 | 0.000 | 0.000 | 0.000 | 10.6% |
| building | 0.042 | 0.881 | 0.043 | 0.000 | 0.002 | 0.027 | 0.001 | 0.000 | 0.000 | 0.003 | 0.001 | 0.000 | 66.8% |
| storm | 0.000 | 0.240 | 0.747 | 0.000 | 0.000 | 0.000 | 0.008 | 0.000 | 0.000 | 0.000 | 0.000 | 0.005 | 12.4% |

Lag 3 h, fitted on the training period ('2025-06-01', '2025-09-30').

## Feasibility and synthesis

Constraint Pr(return) >= 0.95 (target p = 0.95).

| departure | V_ret(s0) | best V_ret on departure | mu | Pr(mission) | Pr(return) | Pr(mission) without constraint | planner |
|---|---|---|---|---|---|---|---|
| calm, wind from N | 1.0000 | 1.0000 | 0 | 95.9% | 98.7% | 95.9% | departs |
| calm, wind from E | 1.0000 | 1.0000 | 0 | 95.8% | 98.7% | 95.8% | departs |
| calm, wind from S | 1.0000 | 1.0000 | 0 | 96.0% | 98.7% | 96.0% | departs |
| calm, wind from W | 1.0000 | 1.0000 | 0 | 95.8% | 98.7% | 95.8% | departs |
| building, wind from N | 1.0000 | 1.0000 | 0 | 95.7% | 98.6% | 95.7% | departs |
| building, wind from E | 1.0000 | 1.0000 | 0 | 95.7% | 98.6% | 95.7% | departs |
| building, wind from S | 1.0000 | 1.0000 | 0 | 95.8% | 98.6% | 95.8% | departs |
| building, wind from W | 1.0000 | 1.0000 | 0 | 95.8% | 98.7% | 95.8% | departs |
| storm, wind from N | 1.0000 | 1.0000 | 0 | 95.2% | 98.5% | 95.2% | departs |
| storm, wind from E | 1.0000 | 1.0000 | 0 | 95.3% | 98.5% | 95.3% | departs |
| storm, wind from S | 1.0000 | 1.0000 | 0 | 95.9% | 98.7% | 95.9% | departs |
| storm, wind from W | 1.0000 | 1.0000 | 0 | 95.1% | 98.4% | 95.1% | departs |

V_ret(s0) is 1 whenever the drone may dock at departure, so the proposal's feasibility test only bites through the mission: the planner refuses to start when no mission can succeed under the return constraint.

![value maps](value_maps.png)

## Trade-off

![trade-off](tradeoff.png)

| p | calm | building | storm |
|---|---|---|---|
| 0.8 | 95.9% | 95.9% | 95.5% |
| 0.85 | 95.9% | 95.9% | 95.5% |
| 0.9 | 95.9% | 95.8% | 95.4% |
| 0.93 | 95.9% | 95.8% | 95.4% |
| 0.95 | 95.8% | 95.7% | 95.3% |
| 0.97 | 95.7% | 95.6% | 95.2% |
| 0.99 | 95.4% | 95.3% | 94.7% |

## Recoverable region vs almost-sure region

R_p covers 85.2% of the (weather, damage, cell) states at t = 0 (87.9% with lambda_0 = 0). The almost-sure return region of the lambda_0 = 0 model covers 0.9%; it is contained in that model's R_p: True.

![regions](regions.png)

## Policy

![policy](policy.png)

## Evaluation

(a) Inside the MDP (5000 runs): the simulated rates must match the computed probabilities.

| departure | predicted mission | simulated | predicted return | simulated |
|---|---|---|---|---|
| calm, wind from N | 95.9% | 96.3% | 98.7% | 98.9% |
| calm, wind from E | 95.8% | 96.3% | 98.7% | 98.9% |
| calm, wind from S | 96.0% | 96.0% | 98.7% | 98.5% |
| calm, wind from W | 95.8% | 95.9% | 98.7% | 98.9% |
| building, wind from N | 95.7% | 95.9% | 98.6% | 98.8% |
| building, wind from E | 95.7% | 95.7% | 98.6% | 98.5% |
| building, wind from S | 95.8% | 95.8% | 98.6% | 98.6% |
| building, wind from W | 95.8% | 95.9% | 98.7% | 98.8% |
| storm, wind from N | 95.2% | 95.4% | 98.5% | 98.7% |
| storm, wind from E | 95.3% | 95.4% | 98.5% | 98.2% |
| storm, wind from S | 95.9% | 95.9% | 98.7% | 98.7% |
| storm, wind from W | 95.1% | 95.1% | 98.4% | 98.6% |

(b) continuous simulator, weather from the fitted chain; (c) continuous simulator, held-out real weather (95% intervals: Wilson for b, whole-week bootstrap for c).

| level | controller | n | mission | 95% CI | returned | 95% CI | lost | timeout | refused | MDP predicted mission / return |
|---|---|---|---|---|---|---|---|---|---|---|
| b | mdp-policy | 100 | 94.0% | 87.5%–97.2% | 95.0% | 88.8%–97.8% | 5.0% | 0.0% | 0.0% | 95.8% / 98.7% |
| b | waypoint | 100 | 68.0% | 58.3%–76.3% | 87.0% | 79.0%–92.2% | 13.0% | 0.0% | 0.0% |  |
| b | threshold | 100 | 66.0% | 56.3%–74.5% | 84.0% | 75.6%–89.9% | 16.0% | 0.0% | 0.0% |  |
| c | mdp-policy | 47 | 61.7% | 36.4%–85.7% | 74.5% | 58.0%–89.4% | 25.5% | 0.0% | 0.0% | 95.8% / 98.7% |
| c | waypoint | 47 | 25.5% | 6.2%–46.4% | 40.4% | 15.6%–66.0% | 59.6% | 0.0% | 0.0% |  |
| c | threshold | 47 | 27.7% | 7.9%–48.8% | 38.3% | 16.0%–62.0% | 61.7% | 0.0% | 0.0% |  |

![tracks](tracks.png)

Monitor log of the MDP policy in the example mission:

```
    0.0 h  departure level 0: predicted Pr(mis)=0.959, Pr(ret)=0.987
```

## Timings

estimate: 0.0 s, synthesis: 54.3 s, tradeoff: 56.3 s, almost_sure: 1.8 s, eval_b: 39.0 s, eval_c: 14.2 s, total: 407.8 s
