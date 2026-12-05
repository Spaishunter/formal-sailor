---
tags: [codedoc, baselines]
source: src/planners/baselines/course.py
---

# baselines.course

Part of [baselines](baselines.md).

## Purpose

`CoursePolicy`, the parent of the policies that steer a course of their own (the naive sailor, the line follower, the route followers), and the naive sailor itself.

## Public API

### CoursePolicy

`CoursePolicy(tack_margin_deg=5)`:

| Member | Meaning |
|---|---|
| `close_hauled_deg(sim)` | `pointing_angle_deg + tack_margin_deg`: the angle off the wind when beating |
| `tacks(sim, wind_from_deg)` | the two close-hauled headings, `{+1: wind on port, -1: starboard}` |
| `heading_clear(ctx, sim, h, look_km, half_w, skip_km=0)` | no land or map edge in a corridor of half-width `half_w` along heading h, from `skip_km` to `look_km` ahead ([planners.utils.geometry](../planners-utils/planners.utils.geometry.md)) |
| `bearing_to(sim, xy)` | compass bearing from the drone |
| `grid(ctx, sim)` | the routing grid of the scenario, built once |

### NaivePolicy

`NaivePolicy(tack_hours=2, look_km=None, tack_margin_deg=5)` (`naive`): the naive sailor. Straight at the next checkpoint; if it lies in the no-go cone, close-hauled on one tack, tacking every `tack_hours` (starting on the tack closer to the checkpoint). It looks `look_km` ahead (default two cells) in a corridor half a cell wide on each side: land or the map edge there makes it tack early when beating, otherwise turn to the nearest clear sailable heading. No forecast, no damage handling. `action` shows `direct`, `tack port/stbd` or `avoid land`.

## Tests

`test_naive_tacks_upwind_on_a_timer`, `test_naive_sails_around_an_island`. See [testing](../reference/testing.md).

## Related

[baselines.routing](baselines.routing.md) · [baselines.waypoint](baselines.waypoint.md)
