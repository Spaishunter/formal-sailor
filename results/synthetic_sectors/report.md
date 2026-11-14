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
| calm, wind from N | 1.0000 | 1.0000 | 0 | 97.6% | 99.3% | 97.6% | departs |
| calm, wind from E | 1.0000 | 1.0000 | 0 | 97.5% | 99.3% | 97.5% | departs |
| calm, wind from S | 1.0000 | 1.0000 | 0 | 97.8% | 99.3% | 97.8% | departs |
| calm, wind from W | 1.0000 | 1.0000 | 0 | 97.6% | 99.3% | 97.6% | departs |
| building, wind from N | 1.0000 | 1.0000 | 0 | 97.5% | 99.2% | 97.5% | departs |
| building, wind from E | 1.0000 | 1.0000 | 0 | 97.5% | 99.2% | 97.5% | departs |
| building, wind from S | 1.0000 | 1.0000 | 0 | 97.6% | 99.2% | 97.6% | departs |
| building, wind from W | 1.0000 | 1.0000 | 0 | 97.6% | 99.3% | 97.6% | departs |
| storm, wind from N | 1.0000 | 1.0000 | 0 | 97.0% | 99.1% | 97.0% | departs |
| storm, wind from E | 1.0000 | 1.0000 | 0 | 97.2% | 99.1% | 97.2% | departs |
| storm, wind from S | 1.0000 | 1.0000 | 0 | 97.7% | 99.3% | 97.7% | departs |
| storm, wind from W | 1.0000 | 1.0000 | 0 | 97.0% | 99.0% | 97.0% | departs |

V_ret(s0) is 1 whenever the drone may dock at departure, so the proposal's feasibility test only bites through the mission: the planner refuses to start when no mission can succeed under the return constraint.

![value maps](value_maps.png)

## Trade-off

![trade-off](tradeoff.png)

| p | calm | building | storm |
|---|---|---|---|
| 0.8 | 97.6% | 97.5% | 97.2% |
| 0.85 | 97.6% | 97.5% | 97.2% |
| 0.9 | 97.6% | 97.5% | 97.2% |
| 0.93 | 97.6% | 97.5% | 97.2% |
| 0.95 | 97.6% | 97.5% | 97.2% |
| 0.97 | 97.5% | 97.4% | 97.1% |
| 0.99 | 97.4% | 97.3% | 97.0% |

## Recoverable region vs almost-sure region

R_p covers 85.2% of the (weather, damage, cell) states at t = 0 (87.9% with lambda_0 = 0). The almost-sure return region of the lambda_0 = 0 model covers 0.9%; it is contained in that model's R_p: True.

![regions](regions.png)

## Policy

![policy](policy.png)

## Evaluation

(a) Inside the MDP (5000 runs): the simulated rates must match the computed probabilities.

| departure | predicted mission | simulated | predicted return | simulated |
|---|---|---|---|---|
| calm, wind from N | 97.6% | 97.5% | 99.3% | 99.5% |
| calm, wind from E | 97.5% | 98.1% | 99.3% | 99.2% |
| calm, wind from S | 97.8% | 97.8% | 99.3% | 99.2% |
| calm, wind from W | 97.6% | 97.6% | 99.3% | 99.3% |
| building, wind from N | 97.5% | 97.6% | 99.2% | 99.2% |
| building, wind from E | 97.5% | 97.8% | 99.2% | 99.1% |
| building, wind from S | 97.6% | 97.5% | 99.2% | 99.1% |
| building, wind from W | 97.6% | 97.5% | 99.3% | 99.2% |
| storm, wind from N | 97.0% | 97.3% | 99.1% | 99.2% |
| storm, wind from E | 97.2% | 97.1% | 99.1% | 99.3% |
| storm, wind from S | 97.7% | 98.2% | 99.3% | 99.4% |
| storm, wind from W | 97.0% | 97.0% | 99.0% | 99.2% |

(b) continuous simulator, weather from the fitted chain; (c) continuous simulator, held-out real weather (95% intervals: Wilson for b, whole-week bootstrap for c).

| level | controller | n | mission | 95% CI | returned | 95% CI | lost | timeout | refused | MDP predicted mission / return |
|---|---|---|---|---|---|---|---|---|---|---|
| b | mdp-policy | 100 | 93.0% | 86.3%–96.6% | 95.0% | 88.8%–97.8% | 5.0% | 0.0% | 0.0% | 97.5% / 99.3% |
| b | waypoint | 100 | 69.0% | 59.4%–77.2% | 87.0% | 79.0%–92.2% | 13.0% | 0.0% | 0.0% |  |
| b | threshold | 100 | 63.0% | 53.2%–71.8% | 84.0% | 75.6%–89.9% | 16.0% | 0.0% | 0.0% |  |
| c | mdp-policy | 47 | 59.6% | 31.9%–84.0% | 83.0% | 68.2%–93.8% | 17.0% | 0.0% | 0.0% | 97.5% / 99.3% |
| c | waypoint | 47 | 25.5% | 6.2%–46.4% | 40.4% | 15.6%–66.0% | 59.6% | 0.0% | 0.0% |  |
| c | threshold | 47 | 27.7% | 7.9%–48.8% | 38.3% | 16.0%–62.0% | 61.7% | 0.0% | 0.0% |  |

![tracks](tracks.png)

Monitor log of the MDP policy in the example mission:

```
    0.0 h  departure level 0: predicted Pr(mis)=0.976, Pr(ret)=0.993
```

## Timings

estimate: 1448.5 s, synthesis: 53.9 s, tradeoff: 28.3 s, almost_sure: 727.8 s, eval_b: 978.8 s, eval_c: 15.1 s, total: 8931.7 s
