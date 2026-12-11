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
import warnings
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import ClassVar

import numpy as np

from simulator.engine.environment import Environment
from simulator.utils.jsonio import read_json
from ...utils.forecast import ForecastSpec
from ...planner.scenario import Checkpoint, ResolvedScenario, Scenario

#: progress over water assumed per hour for the automatic sub-goal distance (``subgoal_km = 0``):
#: 1 m/s, about half of the Saildrone's speed on a reach, to leave room for tacking and detours
SUBGOAL_MPS = 1.0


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
    step_hours: int = 1                 # Delta: a heading is held this long; at ~2 m/s 3 h
                                        # (~20 km) overran 15-20 km passages and grounded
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
    #: coarse states after the executed part: from ``coarse_after_hours`` on,
    #: open-water cells are grouped in log-polar groups around the drone's cell
    #: (size about ``coarse_growth`` x distance) that share one transition row
    #: (``rhplan.extensions.coarse``)
    coarsen: bool = False
    coarse_after_hours: int | None = None   # None = replan_hours
    coarse_growth: float = 0.5
    #: cells this close to land, a non-MDP cell or the map edge stay fine (and the
    #: base, checkpoints and the drone's cell); None = 1.5 cells
    coarse_keep_km: float | None = None
    #: longer window steps after the executed part: one length (hours, a multiple
    #: of step_hours that divides 24) per following day, the last one repeats;
    #: e.g. (6, 12) = day 2 in 6 h steps, day 3 on in 12 h steps; () = off
    late_step_hours: tuple[int, ...] = ()
    #: rollout engine step on those late steps; None = est_dt_s. The rollouts of a
    #: window cost the same in total unless this grows with the step length
    late_est_dt_s: float | None = None
    est_dt_s: float = 300.0             # simulator step of the rollouts
    #: naive navigation (``navigation.py``): the heading actions become pointers
    #: that this controller sails (class or short name: TackingController /
    #: tacking, DirectController / direct, VMGController / vmg, LineController
    #: / line), in the rollouts and in the executed missions alike; "" =
    #: headings held
    naive_navigation: str = ""
    base_repair: bool = True            # the base cell is a harbour that repairs
    # --- objective and risk -------------------------------------------------------
    delta: float = 0.05                 # loss bound per window (or per mission, "carry")
    synth_delta: float | None = None    # synthesise with this (a safety margin); None = delta
    budget: str = "per_window"          # "per_window" or "carry"
    #: True: the first aborted window ends the mission's planning (every later window sails
    #: pi_safe). False: an abort lasts for its window; the next replan tries the mission again
    abort_final: bool = False
    #: what an aborted window sails (V_safe(s0) < 1 - delta): "safe" = pi_safe (ignores the
    #: mission); "lexicographic" = the best mission policy among those whose loss is at most
    #: the lowest achievable loss + abort_slack; "harbour" = the same bound, but the objective
    #: is reaching the base cell (harbour) instead of the mission
    abort_fallback: str = "safe"
    abort_slack: float = 0.01           # loss allowed above the lowest achievable one (fallbacks)
    time_discount: float = 0.995        # per step_hours: prefer reaching checkpoints sooner
    terminal_weight: float = 0.5        # weight of the end-of-window progress value
    time_weight: float = 0.0            # step-time penalty weight w_t in J - w_t*E[T]/H - mu*Pr(lost)
    progress_mode: str = "clip"         # "clip", "potential", "milestones", "subgoal", or "none"
    #: progress state of a window: the water cells at least this much closer (over water) to
    #: the next checkpoint than the window's start cell; 0 = auto (SUBGOAL_MPS for replan_hours).
    #: "subgoal" maximises Pr(reaching it by the window's end); every mode reports that Pr
    subgoal_km: float = 0.0
    #: weather-aware progress state: > 0 measures the distance to the checkpoint with every km
    #: through a cell costing 1 + subgoal_risk_km x (expected damage events per km there, from
    #: the window's forecast), so storms count as this many km of detour per expected event;
    #: 0 = water distance only
    subgoal_risk_km: float = 0.0
    method: str = "lagrange"            # "lagrange" (bisection on mu) or "lp" (exact)
    # --- weather and evaluation ---------------------------------------------------
    forecast: ForecastSpec = field(default_factory=ForecastSpec)
    test: tuple[str, str] = ("", "")    # mission start dates, ISO, inclusive
    start_every_h: int = 24             # spacing of mission starts in the test period
    vessel: str = "saildrone"
    dt_s: float = 60.0                  # simulator step of the evaluation
    #: damage-model overrides (``simulator.engine.DAMAGE_PARAMS``) for the planner's
    #: window MDPs and the simulator alike: the model is right, only different
    damage: dict = field(default_factory=dict)
    #: further overrides for the simulator only, on top of ``damage``: the planner
    #: plans with a wrong damage model (sensitivity of the loss bound to it)
    true_damage: dict = field(default_factory=dict)

    #: the fields that do not change the window MDP: the objective and the risk bound (the
    #: synthesis), the mission starts and time limit, and what only the simulator uses. Every
    #: other field is a model field, part of the model cache key (``model_key``): a field
    #: missing here costs a rebuild of the cached models, never a stale one
    #: (``test_only_model_fields_reach_the_window_mdp`` checks that none of these is read)
    NOT_MODEL: ClassVar[frozenset[str]] = frozenset({
        "name", "delta", "synth_delta", "budget", "abort_final", "abort_fallback", "abort_slack",
        "time_discount", "terminal_weight", "time_weight",
        "progress_mode", "method", "test", "start_every_h", "max_days", "dt_s", "true_damage"})

    # --- derived ------------------------------------------------------------------
    def model_key(self) -> dict:
        """The model fields (every field but ``NOT_MODEL``) as JSON values: what the window
        MDPs depend on in the scenario (``ModelStore.settings`` adds the map, the forecaster
        and the resolved cells)."""
        return {k: v for k, v in self.to_dict().items() if k not in self.NOT_MODEL}

    def describe_schedule(self) -> str:
        """The window's steps, e.g. '8 x 3 h, 4 x 6 h, 2 x 12 h'."""
        out, sched = [], list(self.step_schedule)
        while sched:
            n = next((i for i, h in enumerate(sched) if h != sched[0]), len(sched))
            out.append(f"{n} x {sched[0]} h")
            sched = sched[n:]
        return ", ".join(out)

    def model_vessel(self):
        """The vessel class the planner's window MDPs are built with (``damage``)."""
        from simulator.engine import vessel_class
        return vessel_class(self.vessel, self.damage)

    def true_vessel(self):
        """The vessel class the simulator sails (``damage``, then ``true_damage``)."""
        from simulator.engine import vessel_class
        return vessel_class(self.vessel, {**self.damage, **self.true_damage})

    @property
    def subgoal_leg_km(self) -> float:
        """Distance to the progress state of a window: ``subgoal_km``, or (0) SUBGOAL_MPS
        for ``replan_hours``, the progress the next window starts from."""
        return self.subgoal_km if self.subgoal_km > 0 else SUBGOAL_MPS * 3.6 * self.replan_hours

    @property
    def window_hours(self) -> int:
        return int(round(self.window_days * 24))

    @property
    def step_schedule(self) -> tuple[int, ...]:
        """Length in hours of every window step: ``step_hours`` over the executed
        part (``replan_hours``), then ``late_step_hours`` per following day."""
        rest = self.window_hours - self.replan_hours
        if not self.late_step_hours:
            return (self.step_hours,) * int(round(self.window_hours / self.step_hours))
        sched = [self.step_hours] * self.replan_steps
        day = 0
        while rest > 0:
            dur = self.late_step_hours[min(day, len(self.late_step_hours) - 1)]
            block = min(24, rest)
            sched += [dur] * (block // dur)
            rest -= block
            day += 1
        return tuple(sched)

    @property
    def step_starts_hours(self) -> np.ndarray:
        """Hour of the start of every window step, and the window end (length H + 1)."""
        return np.concatenate([[0], np.cumsum(self.step_schedule)]).astype(int)

    @property
    def window_steps(self) -> int:
        return len(self.step_schedule)

    @property
    def replan_steps(self) -> int:
        return int(round(self.replan_hours / self.step_hours))

    @property
    def coarse_after_steps(self) -> int:
        """Index of the first coarse window step: the first that starts at or after
        ``coarse_after_hours`` (default ``replan_hours``)."""
        h = self.replan_hours if self.coarse_after_hours is None else self.coarse_after_hours
        return int(np.searchsorted(self.step_starts_hours[:-1], h - 1e-9))

    @property
    def max_steps(self) -> int:
        return int(round(self.max_days * 24 / self.step_hours))

    @property
    def headings_deg(self) -> np.ndarray:
        return np.arange(self.n_headings) * 360.0 / self.n_headings

    def navigation(self):
        """The naive navigation controller (``navigation.Controllers``), or None."""
        from ..extensions.navigation import make_navigation
        return make_navigation(self.naive_navigation)

    @property
    def plan_delta(self) -> float:
        return self.delta if self.synth_delta is None else self.synth_delta

    def check(self) -> None:
        for dur in self.late_step_hours:
            if dur <= 0 or dur % self.step_hours or 24 % dur:
                raise ValueError("late_step_hours must be multiples of step_hours that divide 24")
        if self.replan_hours % self.step_hours:
            raise ValueError("replan_hours must be a multiple of step_hours")
        if self.replan_steps > self.window_steps:
            raise ValueError("the window must cover at least one replanning period")
        if self.budget not in ("per_window", "carry"):
            raise ValueError("budget is 'per_window' or 'carry'")
        if self.method not in ("lagrange", "lp"):
            raise ValueError("method is 'lagrange' or 'lp'")
        if self.abort_fallback not in ("safe", "lexicographic", "harbour"):
            raise ValueError("abort_fallback must be 'safe', 'lexicographic' or 'harbour'")
        if self.abort_fallback != "safe" and self.method != "lagrange":
            raise ValueError("abort_fallback other than 'safe' needs method 'lagrange'")
        if not 0 <= self.abort_slack < 1:
            raise ValueError("abort_slack must be in [0, 1)")
        if self.time_weight < 0:
            raise ValueError("time_weight must be >= 0")
        if self.progress_mode not in ("clip", "potential", "milestones", "subgoal", "none"):
            raise ValueError("progress_mode must be 'clip', 'potential', 'milestones', 'subgoal', or 'none'")
        if not 0 <= self.subgoal_km < float("inf"):
            raise ValueError("subgoal_km must be >= 0 (0 = auto)")
        if not 0 <= self.subgoal_risk_km < float("inf"):
            raise ValueError("subgoal_risk_km must be >= 0 (0 = water distance only)")
        if not 0 < self.delta < 1:
            raise ValueError("delta must be in (0, 1)")
        if self.coarse_after_hours is not None and (self.coarse_after_hours < 0
                                                    or self.coarse_after_hours % self.step_hours):
            raise ValueError("coarse_after_hours must be a non-negative multiple of step_hours")
        if self.coarse_growth <= 0:
            raise ValueError("coarse_growth must be positive")
        self.model_vessel()                 # unknown or negative damage parameters raise
        self.true_vessel()
        if self.late_step_hours and sum(self.step_schedule) != self.window_hours:
            raise ValueError("the window after the executed part must split into whole late steps")
        if len(self.checkpoints) > 10:
            raise ValueError("at most 10 checkpoints (visits are stored as a bit mask)")
        if self.naive_navigation:
            from ..extensions.navigation import make_navigation
            make_navigation(self.naive_navigation)          # raises for an unknown name

    # --- I/O -----------------------------------------------------------------------
    @classmethod
    def from_dict(cls, d: dict) -> RHScenario:
        d = dict(d)
        d.pop("comment", None)
        if "reachable_only" in d:
            # window MDPs are always built over the states reachable from the drone's cell
            d.pop("reachable_only")
            warnings.warn("scenario key 'reachable_only' is obsolete and ignored: window MDPs "
                          "always cover the states reachable from the drone's cell", stacklevel=2)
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
        if "late_step_hours" in d:
            d["late_step_hours"] = tuple(int(h) for h in d["late_step_hours"])
        for k in ("damage", "true_damage"):
            if k in d:
                d[k] = {str(n): float(v) for n, v in dict(d[k]).items()}
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"unknown scenario keys: {sorted(unknown)}")
        sc = cls(**d)
        sc.check()
        return sc

    @classmethod
    def load(cls, path: str | Path) -> RHScenario:
        return cls.from_dict(read_json(path))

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


# --- the settings in words ------------------------------------------------------------
#: what the scenario settings of ``eval-policy --settings`` do (``RHScenario`` above), for
#: the configuration table of its report
SETTING_NOTES = {
    "window_days": "length of each window MDP, in days of forecast",
    "n_headings": "number of heading actions K (plus waiting)",
    "coarsen": "after the executed part, open-water cells far from the drone are grouped into coarse states",
    "coarse_growth": "size of a coarse group, about this times its distance from the drone",
    "late_step_hours": "longer MDP steps after the first day, in hours per following day ([] = off)",
    "late_est_dt_s": "engine step of the rollouts on those longer steps, in s (null = the normal 300 s)",
    "naive_navigation": "heading actions become pointers that this controller sails (direct, tacking, vmg, line)",
    "reachable_only": "obsolete and ignored (window MDPs always hold only the reachable states now)",
    "time_discount": "discount of the mission value per step: below 1 prefers reaching checkpoints sooner",
    "time_weight": "penalty on the expected time in the plan objective",
    "delta": "bound on the loss probability per window",
    "abort_final": "true: the first aborted window ends the mission's planning; false: an abort lasts one window",
    "abort_fallback": "what an aborted window sails: safe (safest policy), lexicographic (best mission policy "
                      "within abort_slack of the lowest loss) or harbour (head for the base within that loss)",
    "abort_slack": "loss allowed above the lowest achievable one in an aborted window (lexicographic, harbour)",
}


def describe_settings(st: dict) -> str:
    """Scenario settings in a few words, e.g. "5-day window, 16 headings, coarse states
    (growth 0.5), direct navigation"; the settings it does not know as ``key = value``."""
    parts = []
    if "window_days" in st:
        parts.append(f"{st['window_days']:g}-day window")
    if "n_headings" in st:
        parts.append(f"{st['n_headings']} headings")
    if st.get("coarsen"):
        parts.append("coarse states" + (f" (growth {st['coarse_growth']:g})" if "coarse_growth" in st else ""))
    elif "coarsen" in st:
        parts.append("fine states")
    late = st.get("late_step_hours") or []
    if late:
        parts.append(("later days in " if len(late) == 1 else "day 2 in ")
                     + " h, then ".join(str(h) for h in late) + " h steps")
        if st.get("late_est_dt_s") is not None:
            parts[-1] += f" (rollouts at {st['late_est_dt_s']:g} s)"
    if st.get("naive_navigation"):
        parts.append(f"{st['naive_navigation']} navigation")
    if st.get("reachable_only"):
        parts.append("reachable states only (obsolete setting, now always so)")
    done = {"window_days", "n_headings", "coarsen", "coarse_growth", "late_step_hours", "late_est_dt_s",
            "naive_navigation", "reachable_only"}
    parts += [f"{k} = {json.dumps(v)}" for k, v in st.items() if k not in done]
    return ", ".join(parts)
