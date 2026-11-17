# Receding-horizon planner: Virgin Islands loop (5 km)

Map: formal-sailor map; 60 × 60 cells of 5 km, 3512 water cells. 4 checkpoints, δ = 0.05 (synthesis δ = 0.03, budget per_window), forecast synthetic, window 3 days of 3 h steps, replanning every 24 h, at most 8 days, 8 headings + wait, lagrange.

## First window

Issue 2025-03-01T00:00: V_safe(s0) = 1.0000, μ = 0.644, Pr(mission in window) = 0.195, Pr(lost in window) = 0.0166 (forward check 0.195 / 0.0166). Without the bound (μ = 0): Pr(mission) = 0.329, Pr(lost) = 0.1555.

| damage level | R_δ share | almost-sure share (λ0 = 0) | R_δ \ AS |
|---|---|---|---|
| 0 | 93.5 % | 93.5 % | 0.0 % |
| 1 | 93.5 % | 93.5 % | 0.0 % |
| 2 | 93.4 % | 93.4 % | 0.1 % |
| 3 | 93.4 % | 93.1 % | 0.3 % |

![V_safe](value_maps.png)

![regions](regions.png)

![policy](policy.png)

## Missions

Level a: inside the window MDPs; b: simulator with the forecast as the true weather (abstraction error); c: simulator with the recorded weather (adds the forecast error). Predicted loss: the sum over executed days of the planned loss probability of that day.

| level | controller | n | success | 95 % CI | lost | 95 % CI | predicted lost | aborted | timeout | median hours | monitor steps |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a | rh-policy | 60 | 98.3 % | 91–100 % | 1.7 % | 0–9 % | 0.7 % | 0.0 % | 0.0 % | 102 | 0.0 |
| b | rh-policy | 3 | 66.7 % | 67–67 % | 33.3 % | 33–33 % | 1.0 % | 0.0 % | 0.0 % | 118 | 0.0 |
| b | threshold | 3 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |
| b | waypoint | 3 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |
| c | rh-policy | 3 | 66.7 % | 67–67 % | 33.3 % | 33–33 % | 0.5 % | 0.0 % | 0.0 % | 107 | 0.0 |
| c | threshold | 3 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |
| c | waypoint | 3 | 0.0 % | 0–0 % | 100.0 % | 100–100 % | – | 0.0 % | 0.0 % | – | – |

Loss reasons: a/rh-policy: {'mdp': 1}; b/rh-policy: {'grounded': 1}; b/threshold: {'grounded': 3}; b/waypoint: {'grounded': 3}; c/rh-policy: {'grounded': 1}; c/threshold: {'grounded': 3}; c/waypoint: {'grounded': 3}

![tracks](tracks.png)

## Cost

Window MDP build: 31.7 s on average (10 forecasts). Timings (s): models 316.5, first_window 36.5, missions 729.2, tradeoff 0.0, total 1082.5

Weather: Open-Meteo (CC BY 4.0) where the map was built from it; Generated using Copernicus Climate Change Service information (ERA5 hourly data on single levels, doi:10.24381/cds.adbb2d47) and E.U. Copernicus Marine Service information (global wave and physics analysis and forecast products). Neither the European Commission nor ECMWF/Mercator Ocean is responsible for any use of this information.
