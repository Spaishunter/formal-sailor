"""Time-stepping simulation of one vessel on a map.

Each step:
1. sample the environment at the vessel's position and time;
2. ask the vessel for its output (heading, speed through the water);
3. roll for damage with the vessel's own damage probability;
4. move: velocity over ground = speed along the heading + surface current;
5. stop on land, outside the map, at the end of the data, or when the vessel
   is lost.

An optional base cell is a safe harbour: no damage there, a vessel inside it is
repaired (damage back to 0), ``moored = True`` keeps it in place, and ``dock()``
ends the run with status HOME. With ``harbour = True`` (the default) a vessel
that sails into the base cell moors there by itself; a controller departs by
setting ``moored = False``.

Positions are km on the map grid. The grid's x/y axes are treated as east/north
(exact at the centre, within about 1 degree elsewhere; see mapbuilder.grid).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np

from ..utils.angles import bearing_deg
from .environment import EnvSample, Environment
from .vessel import Vessel, VesselOutput


class Status(str, Enum):
    RUNNING = "running"
    GROUNDED = "grounded"
    OUT_OF_BOUNDS = "out of bounds"
    LOST = "lost (damage)"
    END_OF_DATA = "end of data"
    NO_DATA = "no marine data"
    HOME = "home (docked)"


#: the statuses that end a mission with the drone lost (a mission runner's "lost" outcome)
LOST_STATUSES = frozenset({Status.LOST, Status.OUT_OF_BOUNDS, Status.GROUNDED, Status.NO_DATA})


@dataclass(frozen=True)
class TrackPoint:
    t_s: float
    x_km: float
    y_km: float
    heading_deg: float
    speed_mps: float      # through the water
    sog_mps: float        # over ground
    cog_deg: float        # course over ground
    damage: float
    #: true wind angle sailed in the step that ended here (deg, + starboard, - port);
    #: NaN at the start and while held in the base
    twa_deg: float = float("nan")


class Simulation:
    def __init__(self, env: Environment, vessel: Vessel, start_xy: tuple[float, float] = (0.0, 0.0),
                 start_time=None, dt_s: float = 60.0, seed: int | None = None,
                 base_cell: tuple[int, int] | None = None):
        if dt_s <= 0:
            raise ValueError("dt_s must be positive")
        self.env = env
        self.vessel = vessel
        self.dt_s = float(dt_s)
        self.rng = np.random.default_rng(seed)
        self.t_s = 0.0 if start_time is None else env.seconds_since_start(start_time)
        if not 0.0 <= self.t_s <= env.duration_s:
            raise ValueError("start time is outside the map's time range")
        self.x_km, self.y_km = float(start_xy[0]), float(start_xy[1])
        iy, ix, inside = env.cell_of(self.x_km, self.y_km)
        if not inside:
            raise ValueError(f"start position {start_xy} km is outside the map")
        if env.land[iy, ix]:
            raise ValueError(f"start position {start_xy} km is on land")
        if base_cell is not None:
            by, bx = int(base_cell[0]), int(base_cell[1])
            if not (0 <= by < env.land.shape[0] and 0 <= bx < env.land.shape[1]):
                raise ValueError(f"base cell {base_cell} is outside the map")
            if env.land[by, bx]:
                raise ValueError(f"base cell {base_cell} is on land")
            base_cell = (by, bx)
        self.base_cell = base_cell
        #: hold position while in the base cell (a moored vessel does not drift)
        self.moored = False
        #: moor automatically when sailing into the base cell
        self.harbour = True
        self.status = Status.RUNNING
        self.events: list[tuple[float, str]] = []
        self.last_output: VesselOutput | None = None
        self.sog_mps = 0.0
        self.cog_deg = vessel.heading_deg
        self.track: list[TrackPoint] = []
        self._record()

    # --- state ------------------------------------------------------------
    @property
    def time(self) -> np.datetime64:
        return self.env.time_at(self.t_s)

    @property
    def running(self) -> bool:
        return self.status is Status.RUNNING

    @property
    def cell(self) -> tuple[int, int]:
        iy, ix, _ = self.env.cell_of(self.x_km, self.y_km)
        return iy, ix

    @property
    def in_base(self) -> bool:
        return self.base_cell is not None and self.cell == self.base_cell

    def dock(self) -> None:
        """End the run at the base (status HOME). Only allowed inside the base cell."""
        if not self.running:
            raise RuntimeError("the simulation has already stopped")
        if not self.in_base:
            raise ValueError("can only dock inside the base cell")
        self._stop(Status.HOME, "docked at base")

    def sample(self) -> EnvSample:
        return self.env.sample(self.t_s, self.x_km, self.y_km)

    def _record(self, twa_deg: float = float("nan")) -> None:
        v = self.vessel
        self.track.append(TrackPoint(self.t_s, self.x_km, self.y_km, v.heading_deg,
                                     v.speed_mps, self.sog_mps, self.cog_deg, v.damage, twa_deg))

    def _stop(self, status: Status, message: str) -> None:
        self.status = status
        self.events.append((self.t_s, message))

    # --- stepping -----------------------------------------------------------
    def step(self) -> VesselOutput | None:
        if not self.running:
            return None
        s = self.sample()
        if not s.has_marine_data:
            self._stop(Status.NO_DATA, "no wave/current data at this cell")
            return None

        in_base = self.in_base
        held = in_base and self.moored
        out = self.vessel.step(s, self.dt_s)
        if held:
            self.vessel.speed_mps = 0.0
            out = VesselOutput(out.heading_deg, 0.0)
        self.last_output = out

        if in_base:
            if self.vessel.damage > 0:
                self.vessel.damage = 0.0
                self.events.append((self.t_s, "repaired at base"))
        elif self.rng.random() < self.vessel.damage_probability(s, self.dt_s):
            self.vessel.apply_damage()
            self.events.append((self.t_s, f"damage event, damage now {self.vessel.damage:.2f} "
                                          f"(gusts {s.wind_gusts:.1f} m/s, waves {s.wave_height:.1f} m)"))

        h = np.radians(out.heading_deg)
        if held:
            vx = vy = 0.0
        else:
            vx = out.speed_mps * np.sin(h) + s.current_u
            vy = out.speed_mps * np.cos(h) + s.current_v
        self.sog_mps = float(np.hypot(vx, vy))
        if self.sog_mps > 1e-9:
            self.cog_deg = float(bearing_deg(vx, vy))
        self.x_km += float(vx) * self.dt_s / 1000.0
        self.y_km += float(vy) * self.dt_s / 1000.0
        self.t_s += self.dt_s
        if self.harbour and not in_base and self.in_base:
            self.moored = True
            self.vessel.speed_mps = 0.0
            self.events.append((self.t_s, "entered the base and moored"))
        self._record(float("nan") if held else float(self.vessel.true_wind_angle(s, out.heading_deg)))

        iy, ix, inside = self.env.cell_of(self.x_km, self.y_km)
        if self.vessel.disabled:
            self._stop(Status.LOST, "vessel lost: damage reached 1.0")
        elif not inside:
            self._stop(Status.OUT_OF_BOUNDS, "left the map")
        elif self.env.land[iy, ix]:
            self._stop(Status.GROUNDED, f"ran aground in cell (y={iy}, x={ix})")
        elif self.t_s >= self.env.duration_s:
            self._stop(Status.END_OF_DATA, "reached the end of the map's time range")
        return out

    def run(self, n_steps: int) -> int:
        """Run up to ``n_steps`` steps; returns how many were taken."""
        taken = 0
        for _ in range(n_steps):
            if self.step() is None:
                break
            taken += 1
        return taken
