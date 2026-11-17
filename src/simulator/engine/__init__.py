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

__all__ = [
    "ControlButton", "ControlSpec", "EnvSample", "Environment", "HeadingControl", "RudderControl",
    "Saildrone", "SaildroneHull", "SaildroneRudder", "Simulation", "Status",
    "TrackPoint", "VESSELS", "Vessel", "VesselOutput", "synthetic_map", "synthetic_season",
]
