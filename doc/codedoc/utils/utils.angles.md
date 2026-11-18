---
tags: [codedoc, utils]
source: src/simulator/utils/angles.py
---

# utils.angles

Part of [utils](utils.md).

## Purpose

Every conversion between compass angles and vector components, in the repository's convention ([conventions › Directions](../reference/conventions.md#directions), [conventions › Vectors](../reference/conventions.md#vectors)): degrees clockwise from north; wind, waves and swell say where they come **from**, currents where they flow **to**.

## Public API

| Function | Returns |
|---|---|
| `bearing_deg(east, north)` | compass bearing in [0, 360) of a vector given as east/north components; NaN components give NaN |
| `wrap180(deg)` | the angle (difference) in [−180, 180) |
| `angle_diff(a, b)` | smallest difference between two compass angles, in [0, 180] |
| `to_components(deg, magnitude=1.0)` | `(east, north)` of `magnitude` along bearing `deg` |
| `direction_to_uv(speed, deg, convention)` | east (u) and north (v) components of the **motion**; `convention="from"` flips the sign |
| `uv_to_speed_dir(u, v, convention)` | speed and direction of motion components, the inverse of `direction_to_uv` |

All take scalars or numpy arrays.

## How it works

Plain numpy: `degrees(arctan2(east, north)) % 360` and `(deg + 180) % 360 − 180`. To average or interpolate directions, convert with `to_components`, average the components (weighted by the magnitude, e.g. wave height), and convert back with `bearing_deg`: never average raw angles.

`bearing_deg` replaces `_from_deg` in [engine.environment](../engine/engine.environment.md) and [rhplan.forecast](../rhplan/rhplan.forecast.md), which turn averaged direction components back into a "from" direction. `angle_diff` was `rhplan.runner._angle` (used by the naive sailor and the line-following controller).

## Gotchas

- [engine.batch](../engine/engine.batch.md) keeps its own `atan2` without `% 360` in the drag and beam terms, so the vectorised physics stays bit-identical to [engine.batch_torch](../engine/engine.batch_torch.md) ([utils › What stays duplicated on purpose](utils.md#what-stays-duplicated-on-purpose)).
- The old names `engine.vessel.wrap180` and `mapbuilder.interp.direction_to_uv` are re-exports of these functions.

## Tests

`tests/test_layout.py::test_angles`; `tests/test_utils.py`: `test_bearings_and_wrapping`, `test_speed_direction_round_trip`. Indirectly every engine and map builder test. See [testing](../reference/testing.md).

## Related

[conventions](../reference/conventions.md), [utils.navigation](utils.navigation.md), [mapbuilder.interp](../mapbuilder/mapbuilder.interp.md), [engine.environment](../engine/engine.environment.md).
