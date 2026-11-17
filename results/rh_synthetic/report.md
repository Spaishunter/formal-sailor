# Receding-horizon planner: synthetic season

Map: formal-sailor synthetic season; 20 × 20 cells of 5 km, 360 water cells. 5 checkpoints, δ = 0.05 (synthesis δ = 0.03, budget per_window), forecast synthetic, window 3 days of 3 h steps, replanning every 24 h, at most 10 days, 8 headings + wait, lagrange.

## First window

Issue 2025-10-01T00:00: V_safe(s0) = 1.0000, μ = 0, Pr(mission in window) = 1.000, Pr(lost in window) = 0.0000 (forward check 1.000 / 0.0000). Without the bound (μ = 0): Pr(mission) = 1.000, Pr(lost) = 0.0000.

| damage level | R_δ share | almost-sure share (λ0 = 0) | R_δ \ AS |
|---|---|---|---|
| 0 | 85.0 % | 85.0 % | 0.0 % |
| 1 | 85.0 % | 85.0 % | 0.0 % |
| 2 | 84.4 % | 84.4 % | 0.0 % |
| 3 | 83.9 % | 83.9 % | 0.0 % |

![V_safe](value_maps.png)

![regions](regions.png)

![policy](policy.png)

## Missions

Level a: inside the window MDPs; b: simulator with the forecast as the true weather (abstraction error); c: simulator with the recorded weather (adds the forecast error). Predicted loss: the sum over executed days of the planned loss probability of that day.

| level | controller | n | success | 95 % CI | lost | 95 % CI | predicted lost | aborted | timeout | median hours | monitor steps |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a | rh-policy | 480 | 100.0 % | 99–100 % | 0.0 % | 0–1 % | 0.1 % | 0.0 % | 0.0 % | 66 | 0.0 |
| b | rh-policy | 24 | 95.8 % | 88–100 % | 4.2 % | 0–12 % | 0.1 % | 0.0 % | 0.0 % | 86 | 0.1 |
| b | threshold | 24 | 58.3 % | 25–90 % | 41.7 % | 10–75 % | – | 0.0 % | 0.0 % | 52 | – |
| b | waypoint | 24 | 58.3 % | 25–90 % | 41.7 % | 10–75 % | – | 0.0 % | 0.0 % | 52 | – |
| c | rh-policy | 24 | 100.0 % | 100–100 % | 0.0 % | 0–0 % | 0.2 % | 0.0 % | 0.0 % | 81 | 0.2 |
| c | threshold | 24 | 66.7 % | 38–91 % | 33.3 % | 9–62 % | – | 0.0 % | 0.0 % | 50 | – |
| c | waypoint | 24 | 66.7 % | 38–91 % | 33.3 % | 9–62 % | – | 0.0 % | 0.0 % | 50 | – |

Loss reasons: b/rh-policy: {'out of bounds': 1}; b/threshold: {'out of bounds': 10}; b/waypoint: {'out of bounds': 9, 'lost (damage)': 1}; c/threshold: {'out of bounds': 8}; c/waypoint: {'out of bounds': 7, 'lost (damage)': 1}

![tracks](tracks.png)

## Trade-off over δ

| δ | level | success | lost | 95 % CI | predicted lost | aborted | median hours |
|---|---|---|---|---|---|---|---|
| 0.005 | c | 95.8 % | 0.0 % | 0–0 % | 1.4 % | 4.2 % | 78 |
| 0.02 | c | 100.0 % | 0.0 % | 0–0 % | 0.1 % | 0.0 % | 81 |
| 0.05 | c | 100.0 % | 0.0 % | 0–0 % | 0.2 % | 0.0 % | 81 |
| 0.2 | c | 100.0 % | 0.0 % | 0–0 % | 0.2 % | 0.0 % | 81 |

![trade-off](tradeoff.png)

## Cost

Window MDP build: 3.1 s on average (56 forecasts). Timings (s): models 171.8, first_window 3.6, missions 60.9, tradeoff 19.0, total 255.8

Weather: Open-Meteo (CC BY 4.0) where the map was built from it; synthetic data (no Open-Meteo)
