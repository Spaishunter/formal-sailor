---
tags: [codedoc, engine, component]
source: src/simulator/engine/
---

# Simulator engine and viewer

Back to [index](../README.md) · see also [architecture](../guides/architecture.md).

## Purpose

Moves one vessel through a map dataset ([dataset-format](../reference/dataset-format.md)) in fixed time steps. The vessel decides how it reacts to wind, waves and damage, and the engine adds the current and checks for land, map edges and the end of the data. The viewer (`simulator.viewer`) shows the simulation live and lets you steer the vessel with the keyboard.

Entry points:
- Python: `Environment`, `Simulation`, `VESSELS`, `vessel_class`, `DAMAGE_PARAMS` in `simulator.engine` ([engine.environment](engine.environment.md), [engine.simulation](engine.simulation.md), [engine.vessel](engine.vessel.md))
- CLI: `sailor-sim view | run` ([viewer.cli](../viewer/viewer.cli.md))

```python
from simulator.engine import Environment, Saildrone, Simulation
from simulator.utils.maps import load_map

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

The vessel's **only output** is `VesselOutput(heading_deg, speed_mps)`: where it points and its speed through the water. The surface current is added by the engine, because it moves every vessel the same way. See [engine.simulation › How it works](engine.simulation.md#how-it-works).

## Vessel = control scheme + hull

| Layer | Where | Decides |
|---|---|---|
| `Vessel` base | [engine.vessel › Vessel](engine.vessel.md#vessel) | speed polar and no-go cone (pointing angle), wave and swell losses, speed inertia, damage probability and its effect; all set by class attributes |
| control mixin | [engine.vessel › Control schemes](engine.vessel.md#control-schemes) | what the user or a policy sets (`ControlSpec`) and how the heading changes: `HeadingControl` (autopilot) or `RudderControl` (rudder angle) |
| concrete vessel | [engine.saildrone](engine.saildrone.md) | the numbers: `Saildrone = HeadingControl + SaildroneHull`, `SaildroneRudder = RudderControl + SaildroneHull`; extra buttons for the viewer's control area (`tack`, compass presets, hard over) |

A new vessel is a subclass that picks a control mixin and overrides class attributes (or `polar_speed`, `wave_factor`, `damage_probability`). Register it in `VESSELS` (`engine/__init__.py`) to make it selectable with `sailor-sim --vessel`. `vessel_class(name, damage)` returns `VESSELS[name]`, or with `damage` (a dict of names from `DAMAGE_PARAMS`: `damage_base_per_h`, `damage_gust_limit_mps`, `damage_gust_coeff`, `damage_wave_limit_m`, `damage_wave_coeff`, `damage_beam_coeff`) a subclass with those hazard-rate attributes replaced ([engine.vessel › Vessel](engine.vessel.md#vessel), `hazard_rate`); unknown names and negative or infinite values raise `ValueError`. The same overrides give the same class (cached), and its `name` lists them. The subclass is made at run time and cannot be pickled: build it in the process that uses it. The damage sensitivity study and the misspecified-damage runs use it through [rhplan.base.config](../rhplan/rhplan.base.config.md) (`damage`, `true_damage`). The viewer needs no change: it builds its manual control area (buttons, key bindings, sliders) from the vessel's `buttons` and `controls` ([engine.vessel › ControlButton](engine.vessel.md#controlbutton), [viewer.app › Layout](../viewer/viewer.app.md#layout)).

## Module dependency graph

```mermaid
flowchart LR
    viewer.cli --> viewer.app
    viewer.cli --> engine
    viewer.cli --> viewer.policies
    viewer.policies -. entry points .-> planners
    engine.batch --> engine.environment
    engine.batch_torch --> engine.batch
    viewer.app --> engine.simulation
    viewer.app -.lat/lon.-> mapbuilder.grid
    engine.simulation --> engine.vessel
    engine.simulation --> engine.environment
    engine.saildrone --> engine.vessel
    engine.vessel --> engine.environment
```

The engine reads only the dataset; it never imports the fetch code or touches the network.

## Modules

- [engine.environment](engine.environment.md): `Environment`, `EnvSample` (made-up maps: [mapgen.synthetic](../mapgen/mapgen.synthetic.md))
- [engine.vessel](engine.vessel.md): `Vessel`, `VesselOutput`, `ControlSpec`, `ControlButton`, `HeadingControl`, `RudderControl`
- [engine.saildrone](engine.saildrone.md): the Saildrone demo vessels
- [engine.simulation](engine.simulation.md): `Simulation`, `Status`, `TrackPoint`, the base cell
- [engine.batch](engine.batch.md): `BatchSim`, the vectorised copy of the physics (Monte Carlo rollouts for both planners)
- [engine.batch_torch](engine.batch_torch.md): `TorchBatchSim`, the GPU copy
- [viewer.app](../viewer/viewer.app.md): the interactive matplotlib viewer, with overlay switches, the vessel's control area, and a policy mode
- [viewer.multi](../viewer/viewer.multi.md): several policies in one window
- [viewer.policies](../viewer/viewer.policies.md): how planners plug their policies into the viewer
- [viewer.runner](../viewer/viewer.runner.md): the mission runner interface the viewer and `eval-policy` step
- [viewer.planrecords](../viewer/viewer.planrecords.md): the typed plan records planning runners report to `eval-policy`
- [viewer.cli](../viewer/viewer.cli.md): the `sailor-sim` command

## Not modelled yet

Leeway and windage (a vessel in irons only drifts with the current), apparent wind, repair time (repair is instant in the base cell), storm cells ([roadmap › Storm cells](../guides/roadmap.md#storm-cells)), forecasts ([roadmap › Forecast layer](../guides/roadmap.md#forecast-layer)). Checkpoints and missions live in the [planner](../planner/planner.md).
