"""Simulator engine: environment sampling, vessels, and the time-stepping loop."""

from .environment import EnvSample, Environment, synthetic_map, synthetic_season
from .saildrone import Saildrone, SaildroneHull, SaildroneRudder
from .simulation import Simulation, Status, TrackPoint
from .vessel import (ControlButton, ControlSpec, HeadingControl, RudderControl, Vessel,
                     VesselOutput)

#: vessels selectable by name (``sailor-sim --vessel``)
VESSELS: dict[str, type[Vessel]] = {
    "saildrone": Saildrone,
    "saildrone-rudder": SaildroneRudder,
}

#: the damage-model parameters a scenario may override (hazard rate, proposal eq. (1)):
#: lambda0, gust and wave thresholds and coefficients, and the beam-sea factor
DAMAGE_PARAMS: tuple[str, ...] = (
    "damage_base_per_h", "damage_gust_limit_mps", "damage_gust_coeff",
    "damage_wave_limit_m", "damage_wave_coeff", "damage_beam_coeff",
)

_VARIANTS: dict[tuple, type[Vessel]] = {}


def vessel_class(name: str, damage: dict | None = None) -> type[Vessel]:
    """The vessel class ``VESSELS[name]``, or a subclass of it with the damage
    parameters in ``damage`` (names from ``DAMAGE_PARAMS``) replaced. The same
    overrides give the same class. The subclass is made at run time, so it cannot
    be pickled: build it in the process that uses it."""
    base = VESSELS[name]
    if not damage:
        return base
    unknown = set(damage) - set(DAMAGE_PARAMS)
    if unknown:
        raise ValueError(f"unknown damage parameters {sorted(unknown)}; allowed: {list(DAMAGE_PARAMS)}")
    vals = {k: float(v) for k, v in damage.items()}
    bad = [k for k, v in vals.items() if not (0.0 <= v < float("inf"))]
    if bad:
        raise ValueError(f"damage parameters must be finite and >= 0: {bad}")
    key = (name, tuple(sorted(vals.items())))
    if key not in _VARIANTS:
        tag = ", ".join(f"{k.removeprefix('damage_')}={v:g}" for k, v in sorted(vals.items()))
        _VARIANTS[key] = type(base.__name__, (base,), {**vals, "name": f"{base.name} [{tag}]"})
    return _VARIANTS[key]


__all__ = [
    "ControlButton", "ControlSpec", "DAMAGE_PARAMS", "EnvSample", "Environment", "HeadingControl",
    "RudderControl", "Saildrone", "SaildroneHull", "SaildroneRudder", "Simulation", "Status",
    "TrackPoint", "VESSELS", "Vessel", "VesselOutput", "synthetic_map", "synthetic_season",
    "vessel_class",
]
