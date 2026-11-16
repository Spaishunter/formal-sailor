# Planner results

Map: 40 x 40 cells of 5 km, 1570 water cells; 113,040 product states per time slice, H = 64 steps of 3 h. Data: Weather and marine data by Open-Meteo.com (https://open-meteo.com/), licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)..

Notes:

- train and test periods overlap
- test period shorter than one mission: level (c) skipped

## Weather chain

| from \ to | calm | building | storm | share of hours |
|---|---|---|---|---|
| calm | 0.979 | 0.021 | 0.000 | 83.9% |
| building | 0.182 | 0.727 | 0.091 | 9.8% |
| storm | 0.000 | 0.143 | 0.857 | 6.2% |

Lag 3 h, fitted on the training period ('2025-08-10', '2025-08-23').

## Feasibility and synthesis

Constraint Pr(return) >= 0.95 (target p = 0.95).

| departure | V_ret(s0) | best V_ret on departure | mu | Pr(mission) | Pr(return) | Pr(mission) without constraint | planner |
|---|---|---|---|---|---|---|---|
| calm | 1.0000 | 1.0000 | 0.275 | 23.5% | 95.7% | 24.4% | departs |
| building | 1.0000 | 1.0000 | 0.157 | 34.9% | 95.0% | 35.1% | departs |
| storm | 1.0000 | 1.0000 | 0.0773 | 39.4% | 95.0% | 39.4% | departs |

V_ret(s0) is 1 whenever the drone may dock at departure, so the proposal's feasibility test only bites through the mission: the planner refuses to start when no mission can succeed under the return constraint.

![value maps](value_maps.png)

## Trade-off

![trade-off](tradeoff.png)

| p | calm | building | storm |
|---|---|---|---|
| 0.8 | 27.8% | 38.7% | 42.8% |
| 0.85 | 27.3% | 38.2% | 42.3% |
| 0.9 | 26.5% | 37.4% | 41.7% |
| 0.93 | 24.5% | 36.3% | 40.6% |
| 0.95 | 23.4% | 34.7% | 39.3% |
| 0.97 | 21.4% | 31.8% | 37.0% |
| 0.99 | 15.2% | 24.6% | 30.3% |

## Recoverable region vs almost-sure region

R_p covers 94.5% of the (weather, damage, cell) states at t = 0 (95.0% with lambda_0 = 0). The almost-sure return region of the lambda_0 = 0 model covers 0.1%; it is contained in that model's R_p: True.

![regions](regions.png)

## Policy

![policy](policy.png)

## Evaluation

(a) Inside the MDP (5000 runs): the simulated rates must match the computed probabilities.

| departure | predicted mission | simulated | predicted return | simulated |
|---|---|---|---|---|
| calm | 23.5% | 23.3% | 95.7% | 95.6% |
| building | 34.9% | 35.0% | 95.0% | 95.1% |
| storm | 39.4% | 39.0% | 95.0% | 94.8% |

(b) continuous simulator, weather from the fitted chain; (c) continuous simulator, held-out real weather (95% intervals: Wilson for b, whole-week bootstrap for c).

| level | controller | n | mission | 95% CI | returned | 95% CI | lost | timeout | refused | MDP predicted mission / return |
|---|---|---|---|---|---|---|---|---|---|---|
| b | mdp-policy | 60 | 26.7% | 17.1%–39.0% | 100.0% | 94.0%–100.0% | 0.0% | 0.0% | 0.0% | 24.4% / 95.7% |
| b | waypoint | 60 | 6.7% | 2.6%–15.9% | 6.7% | 2.6%–15.9% | 93.3% | 0.0% | 0.0% |  |
| b | threshold | 60 | 6.7% | 2.6%–15.9% | 6.7% | 2.6%–15.9% | 93.3% | 0.0% | 0.0% |  |

![tracks](tracks.png)

Monitor log of the MDP policy in the example mission:

```
    0.0 h  departure level 0: predicted Pr(mis)=0.235, Pr(ret)=0.957
```

## Timings

estimate: 871.3 s, synthesis: 51.6 s, tradeoff: 50.2 s, almost_sure: 430.0 s, eval_b: 9.4 s, eval_c: 0.0 s, total: 1460.1 s
