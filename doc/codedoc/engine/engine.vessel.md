---
tags: [codedoc, engine]
source: src/simulator/engine/vessel.py
---

# engine.vessel

Part of [engine](engine.md).

## Purpose

The vessel base class, its single output type, and the interchangeable control schemes. Vessels differ in four ways, each a hook on the base class:

| Difference | Hook | Default driven by |
|---|---|---|
| pointing angle (closest to the wind) | `polar_speed` | `pointing_angle_deg` |
| speed by angle to wind, waves and current | `polar_speed`, `wave_factor`, `target_speed` | `polar_twa_deg`, `polar_ratio`, `max_speed_mps`, `wave_drag_per_m`, `swell_drag_per_m`, `min_wave_factor` |
| damage probability | `hazard_grid`, `hazard_rate`, `damage_probability`, `apply_damage`, `damage_factor` | `damage_*` attributes |
| controls: rudder or pointing direction | `controls`, `get_control`, `_set_control_raw`, `turn` | the control mixin |
| manual control area in the viewer | `buttons` | the control specs, plus extras in the concrete vessel |

The current acts on every vessel the same way and is added by [engine.simulation](engine.simulation.md), not here.

## Public API

### VesselOutput

Frozen dataclass `VesselOutput(heading_deg, speed_mps)`: compass heading (where the bow points) and the speed **through the water** along it. It is the only thing a vessel hands to the engine.

### ControlSpec

Frozen dataclass describing one control: `name, label, units, minimum, maximum, step, decrease_key, increase_key, wrap=False, reset_key=None, reset_value=0.0`. `wrap=True` makes the value wrap around (compass headings); otherwise it is clipped. [viewer.app](../viewer/viewer.app.md) turns the keys into bindings.

### ControlButton

Frozen dataclass `ControlButton(label, action, key=None)`: one button of the viewer's manual control area. `action(vessel, sample)` changes the controls; it receives the `EnvSample` at the vessel, so a button can depend on the wind (e.g. tack). `key` is an optional keyboard shortcut. The viewer lays the buttons out in order ([viewer.app › Layout](../viewer/viewer.app.md#layout)).

### Vessel

Abstract base. `Vessel(heading_deg=0.0)` starts at speed 0 and damage 0.

| Member | Meaning |
|---|---|
| `step(sample, dt_s) -> VesselOutput` | turn (unless disabled), then relax the speed towards `target_speed` with time constant `speed_time_constant_s` |
| `polar_speed(twa_deg, tws_mps)` | flat-water speed: 0 inside the no-go cone (`|TWA| < pointing_angle_deg`), else `interp(polar_ratio) × TWS`, capped at `max_speed_mps`. Symmetric port/starboard |
| `wave_factor(sample, heading_deg)` | speed multiplier `1 − Σ drag·H·(0.5 + 0.5·head)`, where `head` is 1 in head seas and 0 in following seas, floored at `min_wave_factor`. NaN heights count as calm |
| `target_speed(sample, heading_deg)` | `polar_speed × wave_factor × damage_factor`, or 0 when disabled |
| `true_wind_angle(sample, heading=None)` | signed TWA: + wind on starboard, − on port |
| `hazard_rate(sample, heading_deg=None)` | damage events per hour `λ = damage_base_per_h + damage_gust_coeff·(gusts − damage_gust_limit_mps)₊² + damage_wave_coeff·(1 + damage_beam_coeff·sin²ψ)·(Hs − damage_wave_limit_m)₊²`, ψ = angle between the heading (default: the current one) and the direction the waves come from. `damage_beam_coeff` (β) defaults to 0 |
| `Vessel.hazard_grid(gusts, waves=0, beam=0, base=True)` | classmethod: the same λ on arrays of any shape, with `beam` = sin²ψ (1 = beam seas, the worst heading); NaN gusts or waves count as calm, `base=False` drops the base rate. The one place the damage formula is written: `hazard_rate` calls it, and so do the viewer's damage risk ([viewer.app](../viewer/viewer.app.md)), the report's hazard maps ([evaluation.reportlib](../evaluation/evaluation.reportlib.md)) and the best-path search's keep-away grid ([mapgen.paths.search](../mapgen/mapgen.paths.search.md)) |
| `damage_probability(sample, dt_s, heading_deg=None)` | `1 − exp(−λ·dt/3600)` |
| `apply_damage()` | adds `damage_per_event`, capped at 1 |
| `damage_factor()` | `1 − damage_speed_loss·damage` |
| `disabled` | `damage >= 1`: the vessel is lost |
| `controls`, `control_spec(name)`, `get_control`, `set_control`, `nudge_control(name, steps)` | control access; `set_control` wraps or clips per the spec; unknown names raise `KeyError` |
| `commanded_heading_deg` | the heading the controls steer to, or None (rudder) |
| `buttons` | tuple of `ControlButton`. Default: `"<name> -<step>"` and `"<name> +<step>"` per control (bound to the spec's decrease/increase keys), plus `"<name> <reset_value>"` when the spec has a reset key. Override with `super().buttons + (...)` to add vessel-specific buttons |
| `press(label, sample)` | run the button with that label; unknown labels raise `KeyError` |

### Control schemes

| Mixin | Control | Turning |
|---|---|---|
| `HeadingControl` | `heading` (0–360°, wraps, ±5° per key, left/right) | turns the shortest way to the target at up to `max_turn_rate_dps` |
| `RudderControl` | `rudder` (±`max_rudder_deg`, ±5° per key, `down` centres) | turn rate `max_turn_rate_dps · rudder/max_rudder · steerage`, with steerage = `speed/steerage_speed_mps`, between `min_steerage` and 1 |

`wrap180(deg)` normalises an angle difference to [−180, 180). It is [utils.angles](../utils/utils.angles.md)' `wrap180`, re-exported here.

## Gotchas

- A vessel inside the no-go cone has a target speed of 0 and only drifts with the current. Leeway and windage are not modelled.
- With `RudderControl` any non-zero rudder means circles: there is no autopilot to hold a course.
- Class attributes are `ClassVar`s. Override them in subclasses, not per instance.
- A new damage model goes into `hazard_grid` (every grid user follows) and into the batch copies ([engine.batch](engine.batch.md), [engine.batch_torch](engine.batch_torch.md)), which keep their own on purpose. `hazard_grid` uses `np.fmax` rather than `nan_to_num`, which made the per-step `hazard_rate` six times slower.

## Tests

`tests/test_engine.py`: no-go zero, symmetry and cap of the polar; head seas slower than following seas; damage probability grows with gusts; heading control turn rate and shortest way across north; wrap/clip/reset of controls; default buttons follow the control specs and `press` runs them; rudder turns; the base class can't be instantiated; a custom vessel with a different pointing angle swaps in. `tests/test_rhplan.py::test_vessel_class_overrides_only_damage_parameters` covers `vessel_class`. See [testing](../reference/testing.md).

## Related

[engine.saildrone](engine.saildrone.md) · [engine.simulation](engine.simulation.md) · [viewer.app](../viewer/viewer.app.md) · [conventions › Directions](../reference/conventions.md#directions)
