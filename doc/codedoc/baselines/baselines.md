---
tags: [codedoc, baselines, component]
source: src/planners/baselines/
---

# Baseline policies

Back to [index](../README.md) · see also [planners.utils](../planners-utils/planners.utils.md), [rhplan](../rhplan/rhplan.md), [planner](../planner/planner.md), [architecture](../guides/architecture.md).

## Purpose

The policies both planners share: the parent class of every policy and the baseline policies the planners are compared with. The forecasts and the geometry they read are in [planners.utils](../planners-utils/planners.utils.md). Before this package the baselines lived inside `rhplan` (`runner.py`, `routing.py`, `external.py`, `opencpn.py`) and the first planner had its own copies of the waypoint and threshold rules; now there is one copy of each.

## The policies

Every policy is a child of `Policy` ([baselines.base](baselines.base.md)). A mission runner calls `reset()`, `start(ctx, sim, s)`, `replan(ctx, s)` on each new forecast and `act(ctx, sim, s)` at every decision.

```mermaid
classDiagram
    Policy <|-- WaypointPolicy
    WaypointPolicy <|-- ThresholdPolicy
    Policy <|-- CoursePolicy
    CoursePolicy <|-- NaivePolicy
    CoursePolicy <|-- LineFollowingPolicy
    CoursePolicy <|-- RouteFollowingPolicy
    RouteFollowingPolicy <|-- IsochronePolicy
    RouteFollowingPolicy <|-- ExternalRoutePolicy
    ExternalRoutePolicy <|-- GWeatherRoutingPolicy
    ExternalRoutePolicy <|-- OpenCPNPolicy
    Policy <|-- MDPPolicy
    MDPPolicy <|-- RHPolicy
    MDPPolicy <|-- BRUEPolicy
    WaypointPolicy <|-- ReturnWaypointPolicy
    ReturnWaypointPolicy <|-- ReturnThresholdPolicy
    ThresholdPolicy <|-- ReturnThresholdPolicy
    Policy <|-- PlannerPolicy
```

| Name (`--controllers`, `--baselines`) | Class | Note |
|---|---|---|
| `waypoint` | `WaypointPolicy` | [baselines.waypoint](baselines.waypoint.md) |
| `threshold` | `ThresholdPolicy` | [baselines.waypoint](baselines.waypoint.md) |
| `naive` | `NaivePolicy` (a `CoursePolicy`) | [baselines.course](baselines.course.md) |
| `isochrone` | `IsochronePolicy` (a `RouteFollowingPolicy`) | [baselines.routing](baselines.routing.md) |
| `line-following` | `LineFollowingPolicy` (a `CoursePolicy`) | [baselines.routing](baselines.routing.md) |
| `gweatherrouting` (optional extra `[routing]`) | `GWeatherRoutingPolicy` (an `ExternalRoutePolicy`) | [baselines.external](baselines.external.md) |
| `opencpn` (needs OpenCPN) | `OpenCPNPolicy` (an `ExternalRoutePolicy`) | [baselines.opencpn](baselines.opencpn.md) |
| `rh-policy` | `RHPolicy` (an `MDPPolicy`) | [rhplan.base.policy](../rhplan/rhplan.base.policy.md) |
| `brue` | `BRUEPolicy` (an `MDPPolicy`) | [rhplan.extensions.brue](../rhplan/rhplan.extensions.brue.md) |

The first planner's own policies are children too: `PlannerPolicy`, and `ReturnWaypointPolicy` / `ReturnThresholdPolicy`, the waypoint and threshold rules with its return home ([planner.execute](../planner/planner.execute.md)). They are not registered: `sailor-plan` has no `--controllers` flag.

`POLICIES` (name → class) and `BASELINES` (the baseline names, in order) are filled by `import planners.baselines` and by importing `rhplan.base.policy` and `rhplan.extensions.brue`. `rhplan.pipeline.CONTROLLERS` is `POLICIES`; the viewer's `--baselines` offers the `BASELINES` whose `available()` is true ([rhplan.view](../rhplan/rhplan.view.md)).

## Modules

- [baselines.base](baselines.base.md): `Policy`, `State`, `Context`, `POLICIES`, `register`, `make_policy`
- [baselines.waypoint](baselines.waypoint.md): `WaypointPolicy`, `ThresholdPolicy`
- [baselines.course](baselines.course.md): `CoursePolicy`, `NaivePolicy`
- [baselines.routing](baselines.routing.md): `RouteFollowingPolicy`, `IsochronePolicy`, `LineFollowingPolicy`
- [baselines.external](baselines.external.md): `ExternalRoutePolicy`, `GWeatherRoutingPolicy`
- [baselines.opencpn](baselines.opencpn.md): `OpenCPNPolicy`

They use [planners.utils.forecast](../planners-utils/planners.utils.forecast.md) and [planners.utils.geometry](../planners-utils/planners.utils.geometry.md).

## Gotchas

- `baselines` is in `planners`, not in `simulator`: `simulator` never imports `planners` ([architecture](../guides/architecture.md)). The viewer reaches the policies only through a planner's `view.py`.
- A policy name is registered once; a second class with the same `name` raises. The first planner's return-home variants reuse the names `waypoint` and `threshold` without registering.

## Tests

`tests/test_rhplan.py` (the baselines in missions), `tests/test_planner.py` (the return-home variants), `tests/test_forecasts.py`. See [testing](../reference/testing.md).

## Related

[rhplan](../rhplan/rhplan.md) · [planner](../planner/planner.md) · [utils.navigation](../utils/utils.navigation.md)
