"""The parent of every policy, what a policy sees, and the registry of names.

A policy sails one mission. The mission runner of a planner (``rhplan.base.runner``,
``planner.execute``) calls, in this order:

- ``reset()`` once before the mission;
- ``start(ctx, sim, s)`` at departure (False refuses the mission);
- ``replan(ctx, s)`` whenever a new forecast is issued (receding horizon);
- ``act(ctx, sim, s)`` at every MDP step boundary and every decision interval.

``act`` steers the drone with ``steer`` (a compass heading) or ``hold``
(heave to into the wind). ``action`` is a short text the viewer shows.

The class tree (``doc/codedoc/baselines/baselines.md``)::

    Policy
    ├── WaypointPolicy ── ThresholdPolicy           (baselines.waypoint)
    ├── CoursePolicy                                (baselines.course)
    │   ├── NaivePolicy
    │   ├── LineFollowingPolicy                     (baselines.routing)
    │   └── RouteFollowingPolicy
    │       ├── IsochronePolicy
    │       └── ExternalRoutePolicy ── GWeatherRoutingPolicy (baselines.external),
    │                                  OpenCPNPolicy (baselines.opencpn)
    └── MDPPolicy ── RHPolicy, BRUEPolicy           (rhplan)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from simulator.utils.navigation import hold_into_wind

if TYPE_CHECKING:
    from simulator.engine.environment import Environment, EnvSample
    from simulator.engine.simulation import Simulation
    from ..planner.scenario import ResolvedScenario


# --- what a policy sees --------------------------------------------------------------------
@dataclass
class State:
    """The drone's abstract state at a decision."""
    step: int            # MDP steps since departure
    boundary: bool       # at an MDP step boundary
    k: int               # checkpoints visited (state of the mission automaton)
    d: int               # damage level
    c: int               # MDP cell, -1 outside the MDP cells
    t_window: int = 0    # MDP steps since the last replan (receding-horizon planner)
    w: int | None = None # regional weather level (first planner; None for the receding-horizon planner)


@dataclass(kw_only=True)
class Context:
    """The mission around the drone: the resolved scenario, the forecast in force
    and the mission log. Planners extend it (``rhplan.base.runner.RHContext``,
    ``planner.execute.PlannerContext``)."""
    rs: ResolvedScenario
    log: list = field(default_factory=list)
    issue: object = None             # issue time of the forecast in force (None: no forecast)
    base_repair: bool = True         # the base cell is a harbour that repairs damage
    time_limit_h: float = 240.0      # mission time limit (routers stop searching there)

    @property
    def n_cp(self) -> int:
        return len(self.rs.checkpoint_cells)

    @property
    def checkpoints_xy(self) -> list[tuple[float, float]]:
        """Checkpoint positions (km from the map centre), in mission order."""
        return [(float(c.x_km), float(c.y_km)) for c in self.rs.scenario.checkpoints]

    def base_xy(self, env: Environment) -> tuple[float, float]:
        """Centre of the base cell (km)."""
        iy, ix = self.rs.base_cell
        return float(env.x_km[ix]), float(env.y_km[iy])

    def forecast_env(self) -> Environment | None:
        """The forecast issued at ``issue`` as an environment; None without forecasts."""
        return None

    def weather_at(self, sim: Simulation, x_km: float, y_km: float) -> EnvSample:
        """The weather a policy expects at (x, y) now: the forecast in force, or
        the simulated weather where there is none."""
        fc = self.forecast_env()
        if fc is None:
            return sim.env.sample(sim.t_s, x_km, y_km)
        t = (np.datetime64(sim.time, "ns") - fc.times[0]) / np.timedelta64(1, "s")
        return fc.sample(float(t), x_km, y_km)


# --- the parent ------------------------------------------------------------------------------
class Policy:
    """The parent of every policy. Children override ``act`` and, if they need
    them, ``reset``, ``start`` and ``replan``."""

    name = "policy"
    action = ""                      # what it does now, for the viewer

    def reset(self) -> None:
        """Forget the last mission."""

    def start(self, ctx: Context, sim: Simulation, s: State) -> bool:
        """Called once at departure; False refuses the mission."""
        return True

    def replan(self, ctx: Context, s: State) -> None:
        """A new forecast is in force (``ctx.issue``)."""

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        raise NotImplementedError

    @property
    def aborted(self) -> bool:
        """The policy gave up the mission (it then only keeps the drone safe)."""
        return False

    # --- optional third-party parts -----------------------------------------------------------
    @classmethod
    def require(cls) -> None:
        """Raise (ImportError, RuntimeError) with a setup hint if a package or
        program this policy needs is missing."""

    @classmethod
    def available(cls) -> bool:
        try:
            cls.require()
        except (ImportError, RuntimeError):
            return False
        return True

    # --- steering ---------------------------------------------------------------------------------
    def steer(self, sim: Simulation, heading_deg: float, action: str | None = None) -> None:
        """Sail on ``heading_deg`` (casts off if moored)."""
        sim.moored = False
        sim.vessel.set_control("heading", float(heading_deg))
        if action is not None:
            self.action = action

    def hold(self, sim: Simulation, action: str | None = None) -> None:
        """Heave to into the wind (stays moored in the harbour)."""
        hold_into_wind(sim)
        if action is not None:
            self.action = action

    def finished(self, ctx: Context, sim: Simulation, s: State) -> bool:
        """All checkpoints visited: hold and return True."""
        if s.k >= ctx.n_cp:
            self.hold(sim, "done")
            return True
        return False


# --- the registry ------------------------------------------------------------------------------
#: policy name (as the command lines spell it) -> class, in registration order
POLICIES: dict[str, type[Policy]] = {}
#: the names of the baseline policies (comparisons for a planner), in registration order
BASELINES: list[str] = []


def register(cls: type[Policy] | None = None, *, baseline: bool = True):
    """Class decorator: make ``cls`` known under ``cls.name``. ``baseline=False``
    for a planner's own policy."""
    def add(c: type[Policy]) -> type[Policy]:
        if c.name in POLICIES and POLICIES[c.name] is not c:
            raise ValueError(f"policy name {c.name!r} is taken by {POLICIES[c.name].__name__}")
        POLICIES[c.name] = c
        if baseline and c.name not in BASELINES:
            BASELINES.append(c.name)
        return c
    return add if cls is None else add(cls)


def make_policy(name: str, **kw) -> Policy:
    """A new policy of the registered ``name``."""
    if name not in POLICIES:
        raise ValueError(f"unknown policy {name!r}; known: {', '.join(POLICIES)}")
    return POLICIES[name](**kw)
