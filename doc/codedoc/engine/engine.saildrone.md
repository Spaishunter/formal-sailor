---
tags: [codedoc, engine]
source: src/simulator/engine/saildrone.py
---

# engine.saildrone

Part of [engine](engine.md).

## Purpose

The demo vessels, loosely modelled on a Saildrone Explorer (7 m uncrewed sailboat with a rigid wing sail, average 2–3 kn, top speed about 8 kn, built for heavy weather). The numbers are plausible guesses for the course, not manufacturer data.

## Public API

| Class | Control | `VESSELS` key |
|---|---|---|
| `SaildroneHull` | none (abstract): parameters only | – |
| `Saildrone` | `HeadingControl`: target compass heading | `saildrone` |
| `SaildroneRudder` | `RudderControl`: rudder angle | `saildrone-rudder` |

Both concrete classes share the hull, so they sail identically; only the steering differs. See [engine.vessel › Control schemes](engine.vessel.md#control-schemes).

### Control area buttons

Each class adds buttons to the defaults from its control spec ([engine.vessel › ControlButton](engine.vessel.md#controlbutton)):

| Class | Default buttons | Added |
|---|---|---|
| `Saildrone` | heading −5 [left], heading +5 [right] | `tack` [t]: target = `2·wind_from − heading`, the same angle to the wind on the other side; `N`, `E`, `S`, `W`: compass presets |
| `SaildroneRudder` | rudder −5 [left], rudder +5 [right], rudder 0 [down] | `hard port` (−30°), `hard stbd` (+30°) |

They are the example of a vessel defining its own manual control area.

## Parameters

| Parameter | Value |
|---|---|
| `pointing_angle_deg` | 45° |
| polar TWA (°) | 45, 55, 75, 95, 120, 150, 180 |
| polar ratio (boat speed / TWS) | 0.14, 0.22, 0.30, 0.32, 0.30, 0.25, 0.21 |
| `max_speed_mps` | 4.0 (about 8 kn) |
| `wave_drag_per_m`, `swell_drag_per_m` | 0.07, 0.03 |
| `speed_time_constant_s`, `max_turn_rate_dps` | 90 s, 2°/s |
| damage: base, gust limit, gust coeff | 1e-4 /h, 22 m/s, 0.01 |
| damage: wave limit, wave coeff, beam coeff β | 5 m, 0.04, 1.0 (beam seas double the wave hazard) |
| `damage_per_event`, `damage_speed_loss` | 0.25 (lost after 4 events), 0.5 |

In 7 m/s of wind this gives about 2.2 m/s (4.3 kn) on a beam reach and nothing closer than 45° to the wind.

## Tests

Used throughout `tests/test_engine.py` and `tests/test_viewer.py`; `test_saildrone_buttons_presets_and_tack` checks the presets and the tack geometry. See [testing](../reference/testing.md).

## Related

[engine.vessel](engine.vessel.md) · [engine](engine.md)
