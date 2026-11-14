"""Demo vessels modelled loosely on a Saildrone Explorer (7 m, rigid wing sail).

Rough public figures: average 2-3 kn, top speed about 8 kn, built to ride out
severe weather. The numbers below are plausible guesses for the course, not
manufacturer data.
"""

from __future__ import annotations

from typing import ClassVar

from .vessel import HeadingControl, RudderControl, Vessel


class SaildroneHull(Vessel):
    """Hull, wing sail and damage parameters shared by both Saildrone variants."""

    name: ClassVar[str] = "Saildrone"
    pointing_angle_deg: ClassVar[float] = 45.0
    polar_twa_deg: ClassVar[tuple[float, ...]] = (45.0, 55.0, 75.0, 95.0, 120.0, 150.0, 180.0)
    polar_ratio: ClassVar[tuple[float, ...]] = (0.14, 0.22, 0.30, 0.32, 0.30, 0.25, 0.21)
    max_speed_mps: ClassVar[float] = 4.0          # about 8 kn
    wave_drag_per_m: ClassVar[float] = 0.07
    swell_drag_per_m: ClassVar[float] = 0.03
    speed_time_constant_s: ClassVar[float] = 90.0
    max_turn_rate_dps: ClassVar[float] = 2.0

    damage_base_per_h: ClassVar[float] = 1e-4
    damage_gust_limit_mps: ClassVar[float] = 22.0
    damage_gust_coeff: ClassVar[float] = 0.01
    damage_wave_limit_m: ClassVar[float] = 5.0
    damage_wave_coeff: ClassVar[float] = 0.04
    damage_beam_coeff: ClassVar[float] = 1.0      # beam seas double the wave hazard
    damage_per_event: ClassVar[float] = 0.25
    damage_speed_loss: ClassVar[float] = 0.5


class Saildrone(HeadingControl, SaildroneHull):
    """Saildrone commanded by compass heading (autopilot)."""

    name: ClassVar[str] = "Saildrone (heading autopilot)"


class SaildroneRudder(RudderControl, SaildroneHull):
    """Same hull, steered directly with the rudder."""

    name: ClassVar[str] = "Saildrone (manual rudder)"
