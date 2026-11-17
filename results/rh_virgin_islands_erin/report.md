# Receding-horizon planner: Virgin Islands loop, Hurricane Erin (5 km)

Map: formal-sailor map; 40 × 40 cells of 5 km, 1570 water cells. 4 checkpoints, δ = 0.05 (synthesis δ = 0.03, budget per_window), forecast synthetic, window 3 days of 3 h steps, replanning every 24 h, at most 8 days, 8 headings + wait, lagrange.

## First window

Issue 2025-08-10T00:00: V_safe(s0) = 1.0000, μ = 0, Pr(mission in window) = 0.001, Pr(lost in window) = 0.0039 (forward check 0.001 / 0.0039). Without the bound (μ = 0): Pr(mission) = 0.001, Pr(lost) = 0.0039.

| damage level | R_δ share | almost-sure share (λ0 = 0) | R_δ \ AS |
|---|---|---|---|
| 0 | 89.9 % | 89.9 % | 0.0 % |
| 1 | 90.0 % | 89.7 % | 0.3 % |
| 2 | 89.9 % | 89.6 % | 0.4 % |
| 3 | 89.6 % | 87.2 % | 2.4 % |

![V_safe](value_maps.png)

![regions](regions.png)

![policy](policy.png)

## Missions

Level a: inside the window MDPs; b: simulator with the forecast as the true weather (abstraction error); c: simulator with the recorded weather (adds the forecast error). Predicted loss: the sum over executed days of the planned loss probability of that day.

| level | controller | n | success | 95 % CI | lost | 95 % CI | predicted lost | aborted | timeout | median hours | monitor steps |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a | rh-policy | 60 | 100.0 % | 94–100 % | 0.0 % | 0–6 % | 0.9 % | 0.0 % | 0.0 % | 90 | 0.0 |
| b | rh-policy | 3 | 100.0 % | 100–100 % | 0.0 % | 0–0 % | 1.1 % | 0.0 % | 0.0 % | 96 | 0.0 |
| b | threshold | 3 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |
| b | waypoint | 3 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |
| c | rh-policy | 3 | 100.0 % | 100–100 % | 0.0 % | 0–0 % | 0.8 % | 0.0 % | 0.0 % | 100 | 0.0 |
| c | threshold | 3 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |
| c | waypoint | 3 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |

Loss reasons: b/threshold: {'grounded': 3}; b/waypoint: {'grounded': 3}; c/threshold: {'grounded': 3}; c/waypoint: {'grounded': 3}

![tracks](tracks.png)

## Cost

Window MDP build: 14.7 s on average (10 forecasts). Timings (s): models 147.1, first_window 12.9, missions 86.4, tradeoff 0.0, total 246.6

Weather: Open-Meteo (CC BY 4.0) where the map was built from it; Weather and marine data by Open-Meteo.com (https://open-meteo.com/), licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).
