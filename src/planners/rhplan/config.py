"""The mission and the planner settings of the receding-horizon planner.

A ``RHScenario`` is a small JSON file (see ``data/scenarios/rh_*.json``). Positions
are km from the map centre, so a scenario works on any grid resolution. It is
resolved to MDP cells with the same rules as the first planner
(``planner.scenario.ResolvedScenario``): land or cells without complete marine
data are not part of the MDP, and a base or checkpoint on such a cell is moved
to the nearest water cell (with a note).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import numpy as np

from simulator.engine.environment import Environment
from ..planner.scenario import Checkpoint, ResolvedScenario, Scenario


@dataclass(frozen=True)
class ForecastSpec:
    """Where the planner's forecast comes from (``forecast.make_forecaster``).

    ``kind``: ``perfect`` (the recorded weather), ``synthetic`` (the recorded
    weather plus errors that grow with lead time), or ``archive`` (archived
    forecasts in a dataset with a ``lead_day`` dimension, ``archive`` = path;
    variables it lacks fall back to ``synthetic``).

    Error sizes are pairs ``(at lead 0, growth per lead day)`` of one standard
    deviation. Speed and height errors are log-factors (0.1 ~ 10 %)."""

    kind: str = "synthetic"
    seed: int = 0
    wind_speed_sd: tuple[float, float] = (0.05, 0.05)
    wind_dir_sd_deg: tuple[float, float] = (5.0, 5.0)
    wave_sd: tuple[float, float] = (0.05, 0.05)
    current_sd_mps: tuple[float, float] = (0.03, 0.03)
    #: storm timing error: forecast valid at lead L shows the truth at
    #: L + eps * L / 24 h, eps ~ N(0, timing_sd_h_per_day)
    timing_sd_h_per_day: float = 2.0
    #: correlation time of the errors along lead time (AR(1)), hours
    corr_h: float = 12.0
    #: weight of a linear spatial gradient in the error field (0 = uniform)
    spatial: float = 0.5
    archive: str = ""


@dataclass(frozen=True)
class RHScenario:
    base_xy_km: tuple[float, float]
    checkpoints: tuple[tuple[float, float], ...]
    name: str = ""
    #: a cell counts as the checkpoint if any part of it lies within this
    #: distance of the coordinate (see planner.scenario); 0 = the cell itself
    checkpoint_pass_km: float = 1.0
    checkpoint_radius_km: float = 0.0
    # --- abstraction -----------------------------------------------------------
    step_hours: int = 3                 # Delta
    window_days: float = 3.0            # forecast window x
    replan_hours: int = 24              # execute this long, then replan
    max_days: float = 14.0              # mission time limit
    n_headings: int = 8                 # K
    samples_side: int = 3               # rollouts per cell: side x side start points
    #: a rollout that comes this close to the map edge counts as lost (a
    #: geofence that covers where in its cell the drone really is); None = half a cell
    edge_margin_km: float | None = None
    #: a rollout that comes this close to land counts as grounded, except in the
    #: base and checkpoint cells (the coastline blind spot: the MDP does not know
    #: where in its cell the drone is); None = the gap around each rollout start
    #: point, cell / (2 * samples_side); 0 = off
    land_margin_km: float | None = None
    #: build each window MDP only over the states reachable from the drone's
    #: cell (speed bound from the forecast); same solution, fewer rollouts; the
    #: model is then per (issue time, cell) instead of shared by all missions
    reachable_only: bool = False
    est_dt_s: float = 300.0             # simulator step of the rollouts
    base_repair: bool = True            # the base cell is a harbour that repairs
    # --- objective and risk -------------------------------------------------------
    delta: float = 0.05                 # loss bound per window (or per mission, "carry")
    synth_delta: float | None = None    # synthesise with this (a safety margin); None = delta
    budget: str = "per_window"          # "per_window" or "carry"
    time_discount: float = 0.995        # per step: prefer reaching checkpoints sooner
    terminal_weight: float = 0.5        # weight of the end-of-window progress value
    time_weight: float = 0.0            # step-time penalty weight w_t in J - w_t*E[T]/H - mu*Pr(lost)
    progress_mode: str = "clip"         # "clip", "potential", "milestones", or "none"
    method: str = "lagrange"            # "lagrange" (bisection on mu) or "lp" (exact)
    # --- weather and evaluation ---------------------------------------------------
    forecast: ForecastSpec = field(default_factory=ForecastSpec)
    test: tuple[str, str] = ("", "")    # mission start dates, ISO, inclusive
    start_every_h: int = 24             # spacing of mission starts in the test period
    vessel: str = "saildrone"
    dt_s: float = 60.0                  # simulator step of the evaluation

    # --- derived ------------------------------------------------------------------
    @property
    def window_steps(self) -> int:
        return int(round(self.window_days * 24 / self.step_hours))

    @property
    def replan_steps(self) -> int:
        return int(round(self.replan_hours / self.step_hours))

    @property
    def max_steps(self) -> int:
        return int(round(self.max_days * 24 / self.step_hours))

    @property
    def headings_deg(self) -> np.ndarray:
        return np.arange(self.n_headings) * 360.0 / self.n_headings

    @property
    def plan_delta(self) -> float:
        return self.delta if self.synth_delta is None else self.synth_delta

    def check(self) -> None:
        if self.replan_hours % self.step_hours:
            raise ValueError("replan_hours must be a multiple of step_hours")
        if self.replan_steps > self.window_steps:
            raise ValueError("the window must cover at least one replanning period")
        if self.budget not in ("per_window", "carry"):
            raise ValueError("budget is 'per_window' or 'carry'")
        if self.method not in ("lagrange", "lp"):
            raise ValueError("method is 'lagrange' or 'lp'")
        if self.time_weight < 0:
            raise ValueError("time_weight must be >= 0")
        if self.progress_mode not in ("clip", "potential", "milestones", "none"):
            raise ValueError("progress_mode must be 'clip', 'potential', 'milestones', or 'none'")
        if not 0 < self.delta < 1:
            raise ValueError("delta must be in (0, 1)")
        if len(self.checkpoints) > 10:
            raise ValueError("at most 10 checkpoints (visits are stored as a bit mask)")

    # --- I/O -----------------------------------------------------------------------
    @classmethod
    def from_dict(cls, d: dict) -> RHScenario:
        d = dict(d)
        d.pop("comment", None)
        d["base_xy_km"] = tuple(d["base_xy_km"])
        d["checkpoints"] = tuple((float(c["x_km"]), float(c["y_km"])) if isinstance(c, dict)
                                 else (float(c[0]), float(c[1])) for c in d["checkpoints"])
        if "forecast" in d:
            f = dict(d["forecast"])
            f.pop("comment", None)
            for k in ("wind_speed_sd", "wind_dir_sd_deg", "wave_sd", "current_sd_mps"):
                if k in f:
                    f[k] = tuple(f[k])
            d["forecast"] = ForecastSpec(**f)
        if "test" in d:
            d["test"] = tuple(d["test"])
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"unknown scenario keys: {sorted(unknown)}")
        sc = cls(**d)
        sc.check()
        return sc

    @classmethod
    def load(cls, path: str | Path) -> RHScenario:
        return cls.from_dict(json.loads(Path(path).read_text()))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["checkpoints"] = [dict(x_km=x, y_km=y) for x, y in self.checkpoints]
        return d

    def replace(self, **kw) -> RHScenario:
        d = {f.name: getattr(self, f.name) for f in fields(self)}
        d.update(kw)
        return RHScenario(**d)

    def legacy(self) -> Scenario:
        """The first planner's scenario with the same cells (no time windows)."""
        return Scenario(base_xy_km=tuple(self.base_xy_km),
                        checkpoints=tuple(Checkpoint(x, y, 0.0, 1e9) for x, y in self.checkpoints),
                        checkpoint_radius_km=self.checkpoint_radius_km,
                        checkpoint_pass_km=self.checkpoint_pass_km,
                        step_hours=self.step_hours, n_headings=self.n_headings,
                        vessel=self.vessel, dt_s=self.dt_s)

    def resolve(self, env: Environment) -> ResolvedScenario:
        return self.legacy().resolve(env)
