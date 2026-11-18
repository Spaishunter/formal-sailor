---
tags: [codedoc, utils]
source: src/simulator/utils/angles.py
---

# utils.angles

Part of [utils](utils.md).

## Purpose

Compass-angle arithmetic in the repository's convention: degrees clockwise from north ([conventions › Directions](../reference/conventions.md#directions)).

## Public API

| Function | Returns |
|---|---|
| `bearing_deg(east, north)` | compass bearing in [0, 360) of a vector given as east/north components; scalars or arrays |
| `angle_diff(a, b)` | smallest difference between two compass angles, in [0, 180] |

## How it works

`bearing_deg` is `degrees(arctan2(east, north)) % 360`. It replaces `_from_deg` in [engine.environment](../engine/engine.environment.md) and [rhplan.forecast](../rhplan/rhplan.forecast.md), which turn averaged direction components back into a "from" direction. `angle_diff` was `rhplan.runner._angle` (used by the naive sailor and the line-following controller).

## Tests

`tests/test_layout.py::test_angles`.

## Related

[conventions](../reference/conventions.md), [utils.navigation](utils.navigation.md).
