# Planner results

Map: 20 x 20 cells of 5 km, 360 water cells; 30,240 product states per time slice, H = 112 steps of 3 h. Data: synthetic data (no Open-Meteo).

## Weather chain

| from \ to | calm | building | storm | share of hours |
|---|---|---|---|---|
| calm | 0.967 | 0.029 | 0.004 | 89.9% |
| building | 0.361 | 0.510 | 0.129 | 6.9% |
| storm | 0.137 | 0.242 | 0.621 | 3.2% |

Lag 3 h, fitted on the training period ('2025-06-01', '2025-09-30').

## Feasibility and synthesis

Constraint Pr(return) >= 0.95 (target p = 0.95).

| departure | V_ret(s0) | best V_ret on departure | mu | Pr(mission) | Pr(return) | Pr(mission) without constraint | planner |
|---|---|---|---|---|---|---|---|
| calm | 1.0000 | 1.0000 | 0 | 96.1% | 98.6% | 96.1% | departs |
| building | 1.0000 | 1.0000 | 0 | 95.9% | 98.5% | 95.9% | departs |
| storm | 1.0000 | 1.0000 | 0 | 95.6% | 98.3% | 95.6% | departs |

V_ret(s0) is 1 whenever the drone may dock at departure, so the proposal's feasibility test only bites through the mission: the planner refuses to start when no mission can succeed under the return constraint.

![value maps](value_maps.png)

## Trade-off

![trade-off](tradeoff.png)

| p | calm | building | storm |
|---|---|---|---|
| 0.8 | 96.4% | 96.2% | 95.8% |
| 0.85 | 96.3% | 96.2% | 95.8% |
| 0.9 | 96.3% | 96.1% | 95.7% |
| 0.93 | 96.2% | 96.0% | 95.7% |
| 0.95 | 96.1% | 95.9% | 95.5% |
| 0.97 | 96.1% | 95.9% | 95.5% |
| 0.99 | 95.5% | 95.2% | 94.8% |

## Recoverable region vs almost-sure region

R_p covers 85.0% of the (weather, damage, cell) states at t = 0 (87.8% with lambda_0 = 0). The almost-sure return region of the lambda_0 = 0 model covers 0.5%; it is contained in that model's R_p: True.

![regions](regions.png)

## Policy

![policy](policy.png)

## Evaluation

(a) Inside the MDP (5000 runs): the simulated rates must match the computed probabilities.

| departure | predicted mission | simulated | predicted return | simulated |
|---|---|---|---|---|
| calm | 96.1% | 96.3% | 98.6% | 98.7% |
| building | 95.9% | 95.9% | 98.5% | 98.6% |
| storm | 95.6% | 95.4% | 98.3% | 98.1% |

(b) continuous simulator, weather from the fitted chain; (c) continuous simulator, held-out real weather (95% intervals: Wilson for b, whole-week bootstrap for c).

| level | controller | n | mission | 95% CI | returned | 95% CI | lost | timeout | refused | MDP predicted mission / return |
|---|---|---|---|---|---|---|---|---|---|---|
| b | mdp-policy | 100 | 99.0% | 94.6%–99.8% | 99.0% | 94.6%–99.8% | 1.0% | 0.0% | 0.0% | 96.1% / 98.6% |
| b | waypoint | 100 | 71.0% | 61.5%–79.0% | 95.0% | 88.8%–97.8% | 5.0% | 0.0% | 0.0% |  |
| b | threshold | 100 | 69.0% | 59.4%–77.2% | 91.0% | 83.8%–95.2% | 9.0% | 0.0% | 0.0% |  |
| c | mdp-policy | 47 | 36.2% | 15.6%–56.6% | 72.3% | 53.6%–86.4% | 27.7% | 0.0% | 0.0% | 96.1% / 98.6% |
| c | waypoint | 47 | 25.5% | 6.2%–46.4% | 40.4% | 15.6%–66.0% | 59.6% | 0.0% | 0.0% |  |
| c | threshold | 47 | 27.7% | 7.9%–48.8% | 38.3% | 16.0%–62.0% | 61.7% | 0.0% | 0.0% |  |

![tracks](tracks.png)

Monitor log of the MDP policy in the example mission:

```
    0.0 h  departure level 0: predicted Pr(mis)=0.961, Pr(ret)=0.986
```

## Timings

estimate: 396.9 s, synthesis: 4.8 s, tradeoff: 15.3 s, almost_sure: 199.6 s, eval_b: 40.0 s, eval_c: 14.0 s, total: 723.9 s
