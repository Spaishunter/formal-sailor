"""Vessel base class and swappable control schemes.

A concrete vessel = one control mixin (how it is steered) + class attributes
that describe the hull and rig (how it reacts to wind, waves and damage):

    class Saildrone(HeadingControl):
        name = "Saildrone"
        pointing_angle_deg = 45.0
        ...

The vessel's only output per step is a :class:`VesselOutput`: the direction it
points and the speed it makes through the water. The engine adds the current
and integrates the position (``simulation.py``).
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar

import numpy as np

from ..utils.angles import wrap180  # noqa: F401  (re-exported: engine.vessel.wrap180)
from .environment import EnvSample


@dataclass(frozen=True)
class VesselOutput:
    heading_deg: float   # where the bow points, clockwise from north
    speed_mps: float     # speed through the water along the heading


@dataclass(frozen=True)
class ControlSpec:
    """One user-adjustable control. The viewer builds its key bindings from these."""

    name: str
    label: str
    units: str
    minimum: float
    maximum: float
    step: float
    decrease_key: str
    increase_key: str
    wrap: bool = False                 # e.g. a compass heading
    reset_key: str | None = None
    reset_value: float = 0.0


@dataclass(frozen=True)
class ControlButton:
    """One button in the viewer's manual control area, defined by the vessel.

    ``action(vessel, sample)`` changes the vessel's controls; ``sample`` is the
    environment at the vessel, so buttons can depend on the wind (e.g. tack).
    ``key`` is an optional keyboard shortcut for the same action.
    """

    label: str
    action: Callable[["Vessel", EnvSample], None]
    key: str | None = None


def _nudge(name: str, steps: float) -> Callable[["Vessel", EnvSample], None]:
    return lambda v, s: v.nudge_control(name, steps)


def _set(name: str, value: float) -> Callable[["Vessel", EnvSample], None]:
    return lambda v, s: v.set_control(name, value)


class Vessel(ABC):
    """Base class. Subclasses pick a control mixin and set the class attributes."""

    name: ClassVar[str] = "vessel"

    # --- sailing performance ------------------------------------------------
    #: closest angle to the true wind the vessel can sail (deg). Inside this
    #: "no-go" cone it makes no headway.
    pointing_angle_deg: ClassVar[float] = 45.0
    #: speed polar as boat speed / true wind speed against true wind angle
    #: (deg off the bow, 0..180). Linear in between; 0 inside the no-go cone.
    polar_twa_deg: ClassVar[tuple[float, ...]] = (45.0, 60.0, 90.0, 120.0, 150.0, 180.0)
    polar_ratio: ClassVar[tuple[float, ...]] = (0.25, 0.32, 0.38, 0.36, 0.30, 0.26)
    max_speed_mps: ClassVar[float] = 4.0
    #: speed lost per metre of wave height (head seas, halved in following seas)
    wave_drag_per_m: ClassVar[float] = 0.08
    swell_drag_per_m: ClassVar[float] = 0.04
    min_wave_factor: ClassVar[float] = 0.2
    #: time constant of speed changes (s)
    speed_time_constant_s: ClassVar[float] = 120.0
    max_turn_rate_dps: ClassVar[float] = 3.0

    # --- damage ---------------------------------------------------------------
    #: hazard per hour: base + gust_coeff*(gust excess)^2
    #:                  + wave_coeff*(1 + beam_coeff*sin^2 psi)*(wave excess)^2,
    #: psi = angle between the heading and the direction the waves come from
    damage_base_per_h: ClassVar[float] = 1e-4
    damage_gust_limit_mps: ClassVar[float] = 20.0
    damage_gust_coeff: ClassVar[float] = 0.01
    damage_wave_limit_m: ClassVar[float] = 4.0
    damage_wave_coeff: ClassVar[float] = 0.05
    #: beta: extra wave hazard in beam seas (0 = heading has no effect)
    damage_beam_coeff: ClassVar[float] = 0.0
    #: damage added per damage event; the vessel is lost at 1.0
    damage_per_event: ClassVar[float] = 0.25
    #: share of the speed lost at damage 1.0 (linear in between)
    damage_speed_loss: ClassVar[float] = 0.5

    def __init__(self, heading_deg: float = 0.0):
        self.heading_deg = float(heading_deg) % 360.0
        self.speed_mps = 0.0
        self.damage = 0.0

    # --- controls (provided by a control mixin) --------------------------------
    @property
    @abstractmethod
    def controls(self) -> tuple[ControlSpec, ...]:
        """The controls the user (or a policy) can set."""

    @abstractmethod
    def get_control(self, name: str) -> float: ...

    @abstractmethod
    def _set_control_raw(self, name: str, value: float) -> None: ...

    @abstractmethod
    def turn(self, sample: EnvSample, dt_s: float) -> float:
        """New heading after ``dt_s`` seconds under the current controls."""

    @property
    def commanded_heading_deg(self) -> float | None:
        """Heading the controls are steering to, if the scheme has one."""
        return None

    @property
    def buttons(self) -> tuple[ControlButton, ...]:
        """Manual control area shown by the viewer.

        Default: a -/+ button per control (bound to the spec's keys) and a
        reset button where the spec has a reset key. Subclasses extend it with
        ``super().buttons + (ControlButton(...), ...)``.
        """
        out: list[ControlButton] = []
        for c in self.controls:
            out.append(ControlButton(f"{c.name} -{c.step:g}", _nudge(c.name, -1), c.decrease_key))
            out.append(ControlButton(f"{c.name} +{c.step:g}", _nudge(c.name, +1), c.increase_key))
            if c.reset_key:
                out.append(ControlButton(f"{c.name} {c.reset_value:g}",
                                         _set(c.name, c.reset_value), c.reset_key))
        return tuple(out)

    def press(self, label: str, sample: EnvSample) -> None:
        """Run the button with this label (as the viewer does on a click)."""
        for b in self.buttons:
            if b.label == label:
                b.action(self, sample)
                return
        raise KeyError(f"{self.name} has no button {label!r}")

    def control_spec(self, name: str) -> ControlSpec:
        for c in self.controls:
            if c.name == name:
                return c
        raise KeyError(f"{self.name} has no control {name!r}")

    def set_control(self, name: str, value: float) -> None:
        c = self.control_spec(name)
        if c.wrap:
            span = c.maximum - c.minimum
            value = (value - c.minimum) % span + c.minimum
        else:
            value = float(np.clip(value, c.minimum, c.maximum))
        self._set_control_raw(name, float(value))

    def nudge_control(self, name: str, steps: float) -> None:
        c = self.control_spec(name)
        self.set_control(name, self.get_control(name) + steps * c.step)

    # --- physics ----------------------------------------------------------------
    @property
    def disabled(self) -> bool:
        return self.damage >= 1.0

    def true_wind_angle(self, sample: EnvSample, heading_deg: float | None = None) -> float:
        """Signed angle of the wind off the bow (deg): + starboard, - port."""
        h = self.heading_deg if heading_deg is None else heading_deg
        return wrap180(sample.wind_from_deg - h)

    def polar_speed(self, twa_deg: float, tws_mps: float) -> float:
        """Flat-water speed (m/s) at a true wind angle (deg, either side) and speed."""
        twa = abs(wrap180(twa_deg))
        if twa < self.pointing_angle_deg or tws_mps <= 0:
            return 0.0
        ratio = float(np.interp(twa, self.polar_twa_deg, self.polar_ratio))
        return min(self.max_speed_mps, ratio * tws_mps)

    def wave_factor(self, sample: EnvSample, heading_deg: float) -> float:
        """Speed multiplier from waves and swell, worst in head seas."""

        def drag(height: float, from_deg: float, per_m: float) -> float:
            if not np.isfinite(height):
                return 0.0
            head = 0.5 + 0.5 * np.cos(np.radians(from_deg - heading_deg))  # 1 = head seas
            return per_m * height * (0.5 + 0.5 * head)

        loss = (drag(sample.wave_height, sample.wave_from_deg, self.wave_drag_per_m)
                + drag(sample.swell_height, sample.swell_from_deg, self.swell_drag_per_m))
        return max(self.min_wave_factor, 1.0 - loss)

    def damage_factor(self) -> float:
        return max(0.0, 1.0 - self.damage_speed_loss * min(self.damage, 1.0))

    def target_speed(self, sample: EnvSample, heading_deg: float) -> float:
        if self.disabled:
            return 0.0
        twa = self.true_wind_angle(sample, heading_deg)
        return (self.polar_speed(twa, sample.wind_speed)
                * self.wave_factor(sample, heading_deg) * self.damage_factor())

    @classmethod
    def hazard_grid(cls, gusts, waves=0.0, beam=0.0, base: bool = True):
        """Damage events per hour on arrays of any shape: the one damage model, also
        behind ``hazard_rate`` (the batch copies in ``engine.batch`` mirror it). ``beam``
        is sin² of the angle between the waves and the heading (1 = beam seas, the worst
        heading); NaN gusts or waves count as calm; ``base=False`` leaves out the base rate."""
        gust_excess = np.fmax(np.subtract(gusts, cls.damage_gust_limit_mps), 0.0)   # fmax: NaN -> 0
        wave_excess = np.fmax(np.subtract(waves, cls.damage_wave_limit_m), 0.0)
        return ((cls.damage_base_per_h if base else 0.0) + cls.damage_gust_coeff * gust_excess ** 2
                + cls.damage_wave_coeff * (1.0 + cls.damage_beam_coeff * beam) * wave_excess ** 2)

    def hazard_rate(self, sample: EnvSample, heading_deg: float | None = None) -> float:
        """Damage events per hour at these conditions and this heading."""
        h = self.heading_deg if heading_deg is None else heading_deg
        beam = (math.sin(math.radians(sample.wave_from_deg - h)) ** 2
                if self.damage_beam_coeff and math.isfinite(sample.wave_from_deg) else 0.0)
        return float(self.hazard_grid(sample.wind_gusts, sample.wave_height, beam))

    def damage_probability(self, sample: EnvSample, dt_s: float,
                           heading_deg: float | None = None) -> float:
        """Probability of one damage event during the next ``dt_s`` seconds."""
        return float(1.0 - np.exp(-self.hazard_rate(sample, heading_deg) * dt_s / 3600.0))

    def apply_damage(self) -> None:
        self.damage = min(1.0, self.damage + self.damage_per_event)

    def step(self, sample: EnvSample, dt_s: float) -> VesselOutput:
        """Advance heading and speed by ``dt_s`` and return them."""
        if not self.disabled:
            self.heading_deg = self.turn(sample, dt_s) % 360.0
        target = self.target_speed(sample, self.heading_deg)
        alpha = 1.0 - np.exp(-dt_s / self.speed_time_constant_s)
        self.speed_mps += (target - self.speed_mps) * alpha
        return VesselOutput(self.heading_deg, self.speed_mps)


class HeadingControl(Vessel):
    """Autopilot: the user sets a compass heading, the vessel turns towards it
    at ``max_turn_rate_dps`` (the way a Saildrone is commanded)."""

    def __init__(self, heading_deg: float = 0.0):
        super().__init__(heading_deg)
        self.target_heading_deg = self.heading_deg

    @property
    def controls(self) -> tuple[ControlSpec, ...]:
        return (ControlSpec("heading", "target heading", "deg", 0.0, 360.0, 5.0,
                            decrease_key="left", increase_key="right", wrap=True),)

    def get_control(self, name: str) -> float:
        self.control_spec(name)
        return self.target_heading_deg

    def _set_control_raw(self, name: str, value: float) -> None:
        self.target_heading_deg = value % 360.0

    @property
    def commanded_heading_deg(self) -> float | None:
        return self.target_heading_deg

    def turn(self, sample: EnvSample, dt_s: float) -> float:
        err = wrap180(self.target_heading_deg - self.heading_deg)
        max_turn = self.max_turn_rate_dps * dt_s
        return self.heading_deg + float(np.clip(err, -max_turn, max_turn))


class RudderControl(Vessel):
    """Manual helm: the user sets a rudder angle; the turn rate scales with it
    and with the water flow over the rudder (some steerage remains at rest)."""

    max_rudder_deg: ClassVar[float] = 30.0
    #: speed at which the full turn rate is reached
    steerage_speed_mps: ClassVar[float] = 1.0
    min_steerage: ClassVar[float] = 0.2

    def __init__(self, heading_deg: float = 0.0):
        super().__init__(heading_deg)
        self.rudder_deg = 0.0

    @property
    def controls(self) -> tuple[ControlSpec, ...]:
        r = self.max_rudder_deg
        return (ControlSpec("rudder", "rudder", "deg", -r, r, 5.0,
                            decrease_key="left", increase_key="right",
                            reset_key="down", reset_value=0.0),)

    def get_control(self, name: str) -> float:
        self.control_spec(name)
        return self.rudder_deg

    def _set_control_raw(self, name: str, value: float) -> None:
        self.rudder_deg = value

    def turn(self, sample: EnvSample, dt_s: float) -> float:
        steer = max(self.min_steerage, min(1.0, self.speed_mps / self.steerage_speed_mps))
        rate = self.max_turn_rate_dps * (self.rudder_deg / self.max_rudder_deg) * steer
        return self.heading_deg + rate * dt_s
