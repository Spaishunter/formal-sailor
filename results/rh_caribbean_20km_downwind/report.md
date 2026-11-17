# Receding-horizon planner: eastern Caribbean downwind passage (20 km)

Map: formal-sailor map; 100 × 100 cells of 20 km, 9197 water cells. 3 checkpoints, δ = 0.05 (synthesis δ = 0.03, budget per_window), forecast synthetic, window 2 days of 3 h steps, replanning every 24 h, at most 8 days, 8 headings + wait, lagrange.

## First window

Issue 2025-03-01T00:00: V_safe(s0) = 1.0000, μ = 0, Pr(mission in window) = 0.000, Pr(lost in window) = 0.0000 (forward check 0.000 / 0.0000). Without the bound (μ = 0): Pr(mission) = 0.000, Pr(lost) = 0.0000.

| damage level | R_δ share | almost-sure share (λ0 = 0) | R_δ \ AS |
|---|---|---|---|
| 0 | 96.6 % | 96.6 % | 0.0 % |
| 1 | 96.6 % | 96.6 % | 0.0 % |
| 2 | 96.6 % | 96.6 % | 0.0 % |
| 3 | 96.6 % | 96.5 % | 0.0 % |

![V_safe](value_maps.png)

![regions](regions.png)

![policy](policy.png)

## Missions

Level a: inside the window MDPs; b: simulator with the forecast as the true weather (abstraction error); c: simulator with the recorded weather (adds the forecast error). Predicted loss: the sum over executed days of the planned loss probability of that day.

| level | controller | n | success | 95 % CI | lost | 95 % CI | predicted lost | aborted | timeout | median hours | monitor steps |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a | rh-policy | 80 | 100.0 % | 95–100 % | 0.0 % | 0–5 % | 0.0 % | 0.0 % | 0.0 % | 114 | 0.0 |
| b | rh-policy | 4 | 100.0 % | 100–100 % | 0.0 % | 0–0 % | 0.0 % | 0.0 % | 0.0 % | 105 | 0.0 |
| b | threshold | 4 | 100.0 % | 100–100 % | 0.0 % | 0–0 % | – | 0.0 % | 0.0 % | 104 | – |
| b | waypoint | 4 | 100.0 % | 100–100 % | 0.0 % | 0–0 % | – | 0.0 % | 0.0 % | 104 | – |
| c | rh-policy | 4 | 100.0 % | 100–100 % | 0.0 % | 0–0 % | 0.0 % | 0.0 % | 0.0 % | 108 | 0.0 |
| c | threshold | 4 | 100.0 % | 100–100 % | 0.0 % | 0–0 % | – | 0.0 % | 0.0 % | 106 | – |
| c | waypoint | 4 | 100.0 % | 100–100 % | 0.0 % | 0–0 % | – | 0.0 % | 0.0 % | 106 | – |

![tracks](tracks.png)

## Cost

Window MDP build: 29.7 s on average (11 forecasts). Timings (s): models 327.0, first_window 22.7, missions 139.4, tradeoff 0.0, total 489.5

Weather: Open-Meteo (CC BY 4.0) where the map was built from it; Generated using Copernicus Climate Change Service information (ERA5 hourly data on single levels, doi:10.24381/cds.adbb2d47) and E.U. Copernicus Marine Service information (global wave and physics analysis and forecast products). Neither the European Commission nor ECMWF/Mercator Ocean is responsible for any use of this information.
