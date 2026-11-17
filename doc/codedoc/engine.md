---
tags: [codedoc, engine, component]
source: src/simulator/engine/
---

# Simulator engine and viewer

Back to [[index]] · see also [[architecture]].

## Purpose

Moves one vessel through a map dataset ([[dataset-format]]) in fixed time steps. The vessel decides how it reacts to wind, waves and damage, and the engine adds the current and checks for land, map edges and the end of the data. The viewer (`simulator.viewer`) shows the simulation live and lets you steer the vessel with the keyboard.

Entry points:
- Python: `Environment`, `Simulation`, `VESSELS` in `simulator.engine` ([[engine.environment]], [[engine.simulation]], [[engine.vessel]])
- CLI: `sailor-sim view | run` ([[viewer.cli]])

```python
from simulator.engine import Environment, Saildrone, Simulation
from simulator.mapbuilder.build import load_map

env = Environment(load_map("data/maps/<map>.nc"))
sim = Simulation(env, Saildrone(heading_deg=90), start_xy=(0, 0), dt_s=60, seed=1)
sim.vessel.set_control("heading", 120)
sim.run(600)                       # 10 h
sim.status, sim.x_km, sim.y_km, sim.track[-1]
```

## One step

```mermaid
flowchart LR
    S[Environment.sample at t, x, y] --> V[Vessel.step]
    V -->|VesselOutput: heading, speed through water| M[+ current → velocity over ground]
    S --> D[Vessel.damage_probability → rng roll]
    M --> C{land? off map? lost? end of data?}
    C --> R[TrackPoint]
```

The vessel's **only output** is `VesselOutput(heading_deg, speed_mps)`: where it points and its speed through the water. The surface current is added by the engine, because it moves every vessel the same way. See [[engine.simulation#How it works]].

## Vessel = control scheme + hull

| Layer | Where | Decides |
|---|---|---|
| `Vessel` base | [[engine.vessel#Vessel]] | speed polar and no-go cone (pointing angle), wave and swell losses, speed inertia, damage probability and its effect; all set by class attributes |
| control mixin | [[engine.vessel#Control schemes]] | what the user or a policy sets (`ControlSpec`) and how the heading changes: `HeadingControl` (autopilot) or `RudderControl` (rudder angle) |
| concrete vessel | [[engine.saildrone]] | the numbers: `Saildrone = HeadingControl + SaildroneHull`, `SaildroneRudder = RudderControl + SaildroneHull`; extra buttons for the viewer's control area (`tack`, compass presets, hard over) |

A new vessel is a subclass that picks a control mixin and overrides class attributes (or `polar_speed`, `wave_factor`, `damage_probability`). Register it in `VESSELS` (`engine/__init__.py`) to make it selectable with `sailor-sim --vessel`. The viewer needs no change: it builds its manual control area (buttons, key bindings, sliders) from the vessel's `buttons` and `controls` ([[engine.vessel#ControlButton]], [[viewer.app#Layout]]).

## Module dependency graph

```mermaid
flowchart LR
    viewer.cli --> viewer.app
    viewer.cli --> engine
    viewer.app --> engine.simulation
    viewer.app -.lat/lon.-> mapbuilder.grid
    engine.simulation --> engine.vessel
    engine.simulation --> engine.environment
    engine.saildrone --> engine.vessel
    engine.vessel --> engine.environment
```

The engine reads only the dataset; it never imports the fetch code or touches the network.

## Modules

- [[engine.environment]]: `Environment`, `EnvSample`, `synthetic_map`
- [[engine.vessel]]: `Vessel`, `VesselOutput`, `ControlSpec`, `ControlButton`, `HeadingControl`, `RudderControl`
- [[engine.saildrone]]: the Saildrone demo vessels
- [[engine.simulation]]: `Simulation`, `Status`, `TrackPoint`, the base cell
- [[viewer.app]]: the interactive matplotlib viewer, with overlay switches, the vessel's control area, and a policy mode
- [[viewer.multi]]: several policies in one window
- [[viewer.cli]]: the `sailor-sim` command

## Not modelled yet

Leeway and windage (a vessel in irons only drifts with the current), apparent wind, repair time (repair is instant in the base cell), storm cells ([[roadmap#Storm cells]]), forecasts ([[roadmap#Forecast layer]]). Checkpoints and missions live in the [[planner]].
