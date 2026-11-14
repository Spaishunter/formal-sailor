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
| calm, wind from N | 1.0000 | 1.0000 | 0 | 89.2% | 96.9% | 89.2% | departs |
| calm, wind from E | 1.0000 | 1.0000 | 0 | 89.1% | 96.9% | 89.1% | departs |
| calm, wind from S | 1.0000 | 1.0000 | 0 | 89.5% | 96.8% | 89.5% | departs |
| calm, wind from W | 1.0000 | 1.0000 | 0 | 89.2% | 96.9% | 89.2% | departs |
| building, wind from N | 1.0000 | 1.0000 | 0 | 88.5% | 96.6% | 88.5% | departs |
| building, wind from E | 1.0000 | 1.0000 | 0 | 89.0% | 96.8% | 89.0% | departs |
| building, wind from S | 1.0000 | 1.0000 | 0 | 89.3% | 96.7% | 89.3% | departs |
| building, wind from W | 1.0000 | 1.0000 | 0 | 89.3% | 97.0% | 89.3% | departs |
| storm, wind from N | 1.0000 | 1.0000 | 0 | 87.5% | 96.4% | 87.5% | departs |
| storm, wind from E | 1.0000 | 1.0000 | 0 | 88.2% | 96.5% | 88.2% | departs |
| storm, wind from S | 1.0000 | 1.0000 | 0 | 89.5% | 96.8% | 89.5% | departs |
| storm, wind from W | 1.0000 | 1.0000 | 0 | 87.5% | 96.3% | 87.5% | departs |

V_ret(s0) is 1 whenever the drone may dock at departure, so the proposal's feasibility test only bites through the mission: the planner refuses to start when no mission can succeed under the return constraint.

![value maps](value_maps.png)

## Trade-off

![trade-off](tradeoff.png)

| p | calm | building | storm |
|---|---|---|---|
| 0.8 | 89.4% | 89.2% | 88.4% |
| 0.85 | 89.4% | 89.1% | 88.3% |
| 0.9 | 89.3% | 89.1% | 88.3% |
| 0.93 | 89.2% | 89.0% | 88.2% |
| 0.95 | 89.2% | 88.9% | 88.1% |
| 0.97 | 88.8% | 88.6% | 87.7% |
| 0.99 | 86.8% | 85.8% | 83.2% |

## Recoverable region vs almost-sure region

R_p covers 80.4% of the (weather, damage, cell) states at t = 0 (84.3% with lambda_0 = 0). The almost-sure return region of the lambda_0 = 0 model covers 0.8%; it is contained in that model's R_p: True.

![regions](regions.png)

## Policy

![policy](policy.png)

## Evaluation

(a) Inside the MDP (5000 runs): the simulated rates must match the computed probabilities.

| departure | predicted mission | simulated | predicted return | simulated |
|---|---|---|---|---|
| calm, wind from N | 89.2% | 89.7% | 96.9% | 97.1% |
| calm, wind from E | 89.1% | 89.4% | 96.9% | 97.2% |
| calm, wind from S | 89.5% | 88.5% | 96.8% | 96.6% |
| calm, wind from W | 89.2% | 88.7% | 96.9% | 96.9% |
| building, wind from N | 88.5% | 88.4% | 96.6% | 96.6% |
| building, wind from E | 89.0% | 89.2% | 96.8% | 96.6% |
| building, wind from S | 89.3% | 88.9% | 96.7% | 96.6% |
| building, wind from W | 89.3% | 89.0% | 97.0% | 96.7% |
| storm, wind from N | 87.5% | 87.5% | 96.4% | 96.2% |
| storm, wind from E | 88.2% | 87.6% | 96.5% | 96.2% |
| storm, wind from S | 89.5% | 90.1% | 96.8% | 96.8% |
| storm, wind from W | 87.5% | 87.7% | 96.3% | 96.6% |

(b) continuous simulator, weather from the fitted chain; (c) continuous simulator, held-out real weather (95% intervals: Wilson for b, whole-week bootstrap for c).

| level | controller | n | mission | 95% CI | returned | 95% CI | lost | timeout | refused | MDP predicted mission / return |
|---|---|---|---|---|---|---|---|---|---|---|
| b | mdp-policy | 100 | 92.0% | 85.0%–95.9% | 97.0% | 91.5%–99.0% | 3.0% | 0.0% | 0.0% | 89.1% / 96.9% |
| b | waypoint | 100 | 69.0% | 59.4%–77.2% | 87.0% | 79.0%–92.2% | 13.0% | 0.0% | 0.0% |  |
| b | threshold | 100 | 63.0% | 53.2%–71.8% | 84.0% | 75.6%–89.9% | 16.0% | 0.0% | 0.0% |  |
| c | mdp-policy | 47 | 38.3% | 20.0%–54.3% | 83.0% | 78.0%–86.4% | 17.0% | 0.0% | 0.0% | 89.1% / 96.9% |
| c | waypoint | 47 | 25.5% | 6.2%–46.4% | 40.4% | 15.6%–66.0% | 59.6% | 0.0% | 0.0% |  |
| c | threshold | 47 | 27.7% | 7.9%–48.8% | 38.3% | 16.0%–62.0% | 61.7% | 0.0% | 0.0% |  |

![tracks](tracks.png)

Monitor log of the MDP policy in the example mission:

```
    0.0 h  departure level 0: predicted Pr(mis)=0.892, Pr(ret)=0.969
```

## Timings

estimate: 762.8 s, synthesis: 31.0 s, tradeoff: 51.0 s, almost_sure: 393.1 s, eval_b: 39.0 s, eval_c: 15.0 s, total: 1526.1 s
