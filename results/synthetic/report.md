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
| calm | 1.0000 | 1.0000 | 0.0348 | 82.6% | 95.0% | 82.6% | departs |
| building | 1.0000 | 1.0000 | 0.0624 | 82.4% | 95.0% | 82.4% | departs |
| storm | 1.0000 | 1.0000 | 0.164 | 81.1% | 95.0% | 81.1% | departs |

V_ret(s0) is 1 whenever the drone may dock at departure, so the proposal's feasibility test only bites through the mission: the planner refuses to start when no mission can succeed under the return constraint.

![value maps](value_maps.png)

## Trade-off

![trade-off](tradeoff.png)

| p | calm | building | storm |
|---|---|---|---|
| 0.8 | 82.9% | 82.8% | 81.5% |
| 0.85 | 82.9% | 82.7% | 81.5% |
| 0.9 | 82.8% | 82.7% | 81.4% |
| 0.93 | 82.7% | 82.5% | 81.3% |
| 0.95 | 82.5% | 82.4% | 80.9% |
| 0.97 | 81.3% | 81.1% | 79.7% |
| 0.99 | 74.8% | 74.4% | 72.0% |

## Recoverable region vs almost-sure region

R_p covers 79.9% of the (weather, damage, cell) states at t = 0 (84.3% with lambda_0 = 0). The almost-sure return region of the lambda_0 = 0 model covers 0.6%; it is contained in that model's R_p: True.

![regions](regions.png)

## Policy

![policy](policy.png)

## Evaluation

(a) Inside the MDP (5000 runs): the simulated rates must match the computed probabilities.

| departure | predicted mission | simulated | predicted return | simulated |
|---|---|---|---|---|
| calm | 82.6% | 81.4% | 95.0% | 94.5% |
| building | 82.4% | 81.8% | 95.0% | 94.8% |
| storm | 81.1% | 81.2% | 95.0% | 95.3% |

(b) continuous simulator, weather from the fitted chain; (c) continuous simulator, held-out real weather (95% intervals: Wilson for b, whole-week bootstrap for c).

| level | controller | n | mission | 95% CI | returned | 95% CI | lost | timeout | refused | MDP predicted mission / return |
|---|---|---|---|---|---|---|---|---|---|---|
| b | mdp-policy | 100 | 89.0% | 81.4%–93.7% | 97.0% | 91.5%–99.0% | 3.0% | 0.0% | 0.0% | 82.5% / 95.0% |
| b | waypoint | 100 | 71.0% | 61.5%–79.0% | 95.0% | 88.8%–97.8% | 5.0% | 0.0% | 0.0% |  |
| b | threshold | 100 | 69.0% | 59.4%–77.2% | 91.0% | 83.8%–95.2% | 9.0% | 0.0% | 0.0% |  |
| c | mdp-policy | 47 | 27.7% | 12.0%–42.9% | 87.2% | 71.9%–96.9% | 12.8% | 0.0% | 0.0% | 82.5% / 95.0% |
| c | waypoint | 47 | 25.5% | 6.2%–46.4% | 40.4% | 15.6%–66.0% | 59.6% | 0.0% | 0.0% |  |
| c | threshold | 47 | 27.7% | 7.9%–48.8% | 38.3% | 16.0%–62.0% | 61.7% | 0.0% | 0.0% |  |

![tracks](tracks.png)

Monitor log of the MDP policy in the example mission:

```
    0.0 h  departure level 0: predicted Pr(mis)=0.826, Pr(ret)=0.950
```

## Timings

estimate: 212.5 s, synthesis: 28.8 s, tradeoff: 19.5 s, almost_sure: 111.4 s, eval_b: 40.2 s, eval_c: 14.8 s, total: 479.8 s
