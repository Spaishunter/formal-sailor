# Receding-horizon planner: Virgin Islands loop, Hurricane Erin, real GFS forecasts (5 km)

Map: formal-sailor map; 40 × 40 cells of 5 km, 1570 water cells. 4 checkpoints, δ = 0.05 (synthesis δ = 0.03, budget per_window), forecast archive, window 2 days of 3 h steps, replanning every 24 h, at most 7 days, 8 headings + wait, lagrange.

## First window

Issue 2025-08-13T00:00: V_safe(s0) = 1.0000, μ = 0, Pr(mission in window) = 0.000, Pr(lost in window) = 0.0000 (forward check 0.000 / 0.0000). Without the bound (μ = 0): Pr(mission) = 0.000, Pr(lost) = 0.0000.

| damage level | R_δ share | almost-sure share (λ0 = 0) | R_δ \ AS |
|---|---|---|---|
| 0 | 90.1 % | 90.1 % | 0.0 % |
| 1 | 90.1 % | 90.1 % | 0.0 % |
| 2 | 89.9 % | 89.9 % | 0.0 % |
| 3 | 90.0 % | 90.0 % | 0.0 % |

![V_safe](value_maps.png)

![regions](regions.png)

![policy](policy.png)

## Missions

Level a: inside the window MDPs; b: simulator with the forecast as the true weather (abstraction error); c: simulator with the recorded weather (adds the forecast error). Predicted loss: the sum over executed days of the planned loss probability of that day.

| level | controller | n | success | 95 % CI | lost | 95 % CI | predicted lost | aborted | timeout | median hours | monitor steps |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a | rh-policy | 40 | 100.0 % | 91–100 % | 0.0 % | 0–9 % | 0.3 % | 0.0 % | 0.0 % | 87 | 0.0 |
| b | rh-policy | 2 | 100.0 % | 100–100 % | 0.0 % | 0–0 % | 0.5 % | 0.0 % | 0.0 % | 83 | 0.0 |
| b | threshold | 2 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |
| b | waypoint | 2 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |
| c | rh-policy | 2 | 50.0 % | 0–100 % | 50.0 % | 0–100 % | 0.0 % | 0.0 % | 0.0 % | 86 | 0.0 |
| c | threshold | 2 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |
| c | waypoint | 2 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |

Loss reasons: b/threshold: {'grounded': 2}; b/waypoint: {'grounded': 2}; c/rh-policy: {'grounded': 1}; c/threshold: {'grounded': 2}; c/waypoint: {'grounded': 2}

![tracks](tracks.png)

## Cost

Window MDP build: 9.6 s on average (8 forecasts). Timings (s): models 76.7, first_window 9.6, missions 13.4, tradeoff 0.0, total 100.2

Weather: Open-Meteo (CC BY 4.0) where the map was built from it; Weather and marine data by Open-Meteo.com (https://open-meteo.com/), licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).
