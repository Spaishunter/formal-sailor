"""Run a mission in the continuous simulator with a controller.

``run_mission`` starts the drone moored in the base cell and steps the
``engine.Simulation``. Every MDP step (Delta hours) it updates the mission
automaton from the drone's cell, exactly as the MDP does, so checkpoint
visits count only at step boundaries for every controller. Controllers are
asked for a decision at every boundary and every ``decision_s`` in between.

Controllers:
- ``PolicyController``: the synthesised MDP policy with the runtime monitor;
- ``WaypointController``: straight to each checkpoint in turn, then home;
- ``ThresholdController``: the same, but it avoids cells with gusts or waves
  above fixed limits and returns to base for repair whenever it is damaged.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..engine import VESSELS
from ..engine.environment import Environment
from ..engine.simulation import Simulation, Status
from .estimate import DAMAGE_STEP, N_DAMAGE
from .scenario import ResolvedScenario, Scenario
from .solve import Mission

LOST_STATUSES = {Status.LOST, Status.OUT_OF_BOUNDS, Status.GROUNDED, Status.NO_DATA}


@dataclass
class State:
    """What a controller sees."""

    t_step: int          # MDP step (time since departure // Delta)
    boundary: bool       # at an MDP step boundary
    k: int               # automaton state
    w: int               # current regional weather level
    d: int               # damage level index 0..3
    c: int               # MDP cell index (-1 outside the MDP cells)


@dataclass
class MissionResult:
    controller: str
    start: str
    w0: int
    outcome: str                      # home, lost, timeout, refused
    mission: bool
    k_final: int
    lost_reason: str = ""
    hours: float = 0.0
    predicted: tuple[float, float] | None = None   # (Pr mis, Pr ret) at s0, MDP policy only
    log: list[tuple[float, str]] = field(default_factory=list)
    track: np.ndarray | None = None   # [n, 3] hours, x, y (optional)

    def as_row(self) -> dict:
        return dict(controller=self.controller, start=self.start, w0=self.w0, outcome=self.outcome,
                    mission=self.mission, k_final=self.k_final, lost_reason=self.lost_reason,
                    hours=round(self.hours, 2),
                    pred_mis=None if self.predicted is None else self.predicted[0],
                    pred_ret=None if self.predicted is None else self.predicted[1])


class Controller:
    name = "controller"

    def start(self, sim: Simulation, s: State, ctx: Context) -> bool:
        """Called once before departure; return False to refuse the mission."""
        return True

    def act(self, sim: Simulation, s: State, ctx: Context) -> None:
        raise NotImplementedError


@dataclass
class Context:
    env: Environment
    rs: ResolvedScenario
    mission: Mission
    levels: np.ndarray            # regional level per map hour
    log: list[tuple[float, str]]

    def say(self, sim: Simulation, msg: str) -> None:
        self.log.append(((sim.t_s - self._t0) / 3600.0, msg))

    _t0: float = 0.0


# --- helpers -------------------------------------------------------------------
def _point_into_wind(sim: Simulation) -> None:
    sim.vessel.set_control("heading", sim.sample().wind_from_deg)
    sim.moored = sim.in_base


def _wait(sim: Simulation) -> None:
    _point_into_wind(sim)


def _best_vmg_heading(sim: Simulation, target_xy: tuple[float, float],
                      allowed=None, n: int = 36) -> float | None:
    """Heading with the best speed made good towards the target (tacks upwind)."""
    s = sim.sample()
    dx, dy = target_xy[0] - sim.x_km, target_xy[1] - sim.y_km
    dist = float(np.hypot(dx, dy))
    if dist < 1e-6:
        return None
    ux, uy = dx / dist, dy / dist
    best, best_v = None, -np.inf
    for h in np.arange(n) * 360.0 / n:
        if allowed is not None and not allowed(h):
            continue
        sp = sim.vessel.target_speed(s, h)
        r = np.radians(h)
        v = (sp * np.sin(r) + s.current_u) * ux + (sp * np.cos(r) + s.current_v) * uy
        if v > best_v:
            best, best_v = float(h), v
    return best


# --- controllers ------------------------------------------------------------------
class PolicyController(Controller):
    """The synthesised policy. ``plans[w0]`` is the Synthesis for the departure
    level; ``ret`` holds V_ret* used by the monitor."""

    name = "mdp-policy"

    def __init__(self, plans: dict, V_ret: np.ndarray, headings_deg: np.ndarray, p: float):
        self.plans, self.V_ret, self.headings, self.p = plans, V_ret, headings_deg, p
        self.action, self.v_ret, self.below = "", float("nan"), False

    def start(self, sim, s, ctx) -> bool:
        plan = self.plans[s.w]
        self.plan = plan
        self.below = False
        self.action, self.v_ret = "", float("nan")
        self.mode = "wait"
        if not plan.start:
            ctx.say(sim, f"refused: {plan.reason}")
            return False
        self.policy = plan.solution.policy
        ctx.say(sim, f"departure level {s.w}: predicted Pr(mis)={plan.pr_mis:.3f}, "
                     f"Pr(ret)={plan.pr_ret:.3f}")
        return True

    def act(self, sim, s, ctx) -> None:
        if not s.boundary:
            if self.mode == "wait":
                _wait(sim)
            return
        if s.c < 0:
            self.action = "wait (outside the MDP cells)"
            ctx.say(sim, "outside the MDP cells; waiting")
            self.mode = "wait"
            _wait(sim)
            return
        v = float(self.V_ret[s.t_step, s.w, s.d, s.c])
        self.v_ret = v
        if v < self.p and not self.below:
            ctx.say(sim, f"monitor: best return probability {v:.3f} < p={self.p}; "
                         "following the return policy" + (" (no return possible)" if v <= 0 else ""))
        elif v >= self.p and self.below:
            ctx.say(sim, f"monitor: return probability back to {v:.3f} >= p")
        self.below = v < self.p
        a = int(self.policy[s.t_step, s.k, s.w, s.d, s.c])
        K = len(self.headings)
        if a == K + 1:
            self.action = "dock"
            sim.dock()
        elif a == K:
            self.action = "wait"
            self.mode = "wait"
            _wait(sim)
        else:
            self.action = f"heading {self.headings[a]:.0f} deg"
            self.mode = "heading"
            sim.moored = False
            sim.vessel.set_control("heading", float(self.headings[a]))


class WaypointController(Controller):
    name = "waypoint"

    def target(self, sim, s, ctx) -> tuple[tuple[float, float], bool]:
        """(target xy, heading home)."""
        m, rs = ctx.mission, ctx.rs
        if s.k < m.n_cp:
            cp = rs.scenario.checkpoints[s.k]
            return (cp.x_km, cp.y_km), False
        iy, ix = rs.base_cell
        return (float(ctx.env.x_km[ix]), float(ctx.env.y_km[iy])), True

    def allowed(self, sim, s, ctx):
        return None

    def act(self, sim, s, ctx) -> None:
        (tx, ty), home = self.target(sim, s, ctx)
        if home and sim.in_base:
            sim.dock()
            return
        m = ctx.mission
        if not home and s.k < m.n_cp and s.c >= 0 and m.checkpoints[s.k][s.c]:
            _wait(sim)                       # in the checkpoint: hold until it counts
            return
        h = _best_vmg_heading(sim, (tx, ty), self.allowed(sim, s, ctx))
        if h is None:
            _wait(sim)
            return
        sim.moored = False
        sim.vessel.set_control("heading", h)


class ThresholdController(WaypointController):
    name = "threshold"

    def __init__(self, gust_mps: float = 18.0, wave_m: float = 4.0, lookahead_km: float | None = None):
        self.gust, self.wave, self.look = gust_mps, wave_m, lookahead_km

    def _bad(self, ctx, sim, x, y) -> bool:
        smp = ctx.env.sample(sim.t_s, x, y)
        return bool(smp.wind_gusts > self.gust or (np.isfinite(smp.wave_height)
                                                    and smp.wave_height > self.wave))

    def target(self, sim, s, ctx):
        if sim.vessel.damage > 0:
            iy, ix = ctx.rs.base_cell
            return (float(ctx.env.x_km[ix]), float(ctx.env.y_km[iy])), False
        return super().target(sim, s, ctx)

    def allowed(self, sim, s, ctx):
        look = self.look or ctx.env.cell_km

        def ok(h: float) -> bool:
            r = np.radians(h)
            return not self._bad(ctx, sim, sim.x_km + look * np.sin(r), sim.y_km + look * np.cos(r))
        return ok

    def act(self, sim, s, ctx) -> None:
        if sim.vessel.damage > 0 and sim.in_base:
            _wait(sim)                       # being repaired
            return
        if sim.in_base and sim.vessel.damage == 0:
            (tx, ty), home = self.target(sim, s, ctx)
            if not home:
                ok = self.allowed(sim, s, ctx)
                if not any(ok(h) for h in np.arange(0, 360, 30.0)):
                    _wait(sim)               # stay in port while everything around is bad
                    return
        (tx, ty), home = self.target(sim, s, ctx)
        if sim.vessel.damage > 0:
            h = _best_vmg_heading(sim, (tx, ty), self.allowed(sim, s, ctx))
            if h is None:
                h = _best_vmg_heading(sim, (tx, ty))
            sim.moored = False
            sim.vessel.set_control("heading", h if h is not None else 0.0)
            return
        super().act(sim, s, ctx)
        if sim.running and not sim.moored and sim.vessel.commanded_heading_deg is not None:
            ok = self.allowed(sim, s, ctx)
            if not ok(sim.vessel.commanded_heading_deg):
                _wait(sim)                   # nowhere safe to go: heave to


# --- runner -----------------------------------------------------------------------
class MissionRunner:
    """One mission, advanced one engine step at a time (``step``), so a viewer
    can draw it live. ``run_mission`` runs it to the end."""

    def __init__(self, env: Environment, rs: ResolvedScenario, mission: Mission,
                 controller: Controller, levels: np.ndarray, start_time, seed: int = 0,
                 decision_s: float = 600.0, keep_track: bool = False):
        sc = rs.scenario
        self.env, self.rs, self.mission, self.controller, self.levels = env, rs, mission, controller, levels
        vessel = VESSELS[sc.vessel](heading_deg=0.0)
        iy, ix = rs.base_cell
        start_xy = (float(env.x_km[ix]), float(env.y_km[iy]))
        self.sim = sim = Simulation(env, vessel, start_xy=start_xy, start_time=start_time,
                                    dt_s=sc.dt_s, seed=seed, base_cell=rs.base_cell)
        sim.moored = True
        self.ctx = Context(env, rs, mission, levels, [])
        self.ctx._t0 = sim.t_s
        self.per = int(round(sc.step_hours * 3600 / sc.dt_s))      # engine steps per MDP step
        self.every = max(1, int(round(decision_s / sc.dt_s)))
        self.i = 0
        self.k = int(mission.next_k(0, rs.n_cells)[0, rs.base])
        self.track = [] if keep_track else None
        s0 = self.state(True)
        self.started = controller.start(sim, s0, self.ctx)
        self.result = MissionResult(controller.name, str(sim.time)[:16], s0.w, "refused", False,
                                    self.k, log=self.ctx.log)
        if isinstance(controller, PolicyController) and controller.plan.solution is not None:
            self.result.predicted = (controller.plan.pr_mis, controller.plan.pr_ret)
        self.done = not self.started

    def state(self, boundary: bool) -> State:
        sim = self.sim
        cy, cx = sim.cell
        c = int(self.rs.index[cy, cx])
        d = int(np.clip(round(sim.vessel.damage / DAMAGE_STEP), 0, N_DAMAGE - 1))
        w = int(self.levels[self.env.time_index(sim.t_s)])
        return State(self.i // self.per, boundary, self.k, w, d, c)

    @property
    def hours(self) -> float:
        return (self.sim.t_s - self.ctx._t0) / 3600.0

    def step(self) -> bool:
        """Advance one engine step; False once the mission is over."""
        if self.done:
            return False
        i, per, sim = self.i, self.per, self.sim
        boundary = i % per == 0
        if boundary and i > 0:
            c = self.state(True).c
            if c >= 0:
                self.k = int(self.mission.next_k(i // per, self.rs.n_cells)[self.k, c])
        if i == self.mission.horizon * per:
            return self._finish()
        if boundary or i % self.every == 0:
            self.controller.act(sim, self.state(boundary), self.ctx)
        if not sim.running:
            return self._finish()
        sim.step()
        if self.track is not None and i % self.every == 0:
            self.track.append((self.hours, sim.x_km, sim.y_km))
        self.i += 1
        if not sim.running:
            return self._finish()
        return True

    def _finish(self) -> bool:
        sim, r = self.sim, self.result
        r.outcome = "timeout"
        if sim.status is Status.HOME:
            r.outcome = "home"
        elif sim.status in LOST_STATUSES:
            r.outcome = "lost"
            r.lost_reason = sim.status.value
        r.k_final = self.k
        r.mission = r.outcome == "home" and self.k == self.mission.n_cp
        r.hours = self.hours
        if self.track is not None:
            r.track = np.array(self.track)
        self.done = True
        return False


def run_mission(env: Environment, rs: ResolvedScenario, mission: Mission, controller: Controller,
                levels: np.ndarray, start_time, seed: int = 0, decision_s: float = 600.0,
                keep_track: bool = False) -> MissionResult:
    runner = MissionRunner(env, rs, mission, controller, levels, start_time, seed, decision_s,
                           keep_track)
    while runner.step():
        pass
    return runner.result


# --- loading a synthesised policy --------------------------------------------------
@dataclass
class _StoredSolution:
    policy: np.ndarray


@dataclass
class StoredPlan:
    """The parts of a ``Synthesis`` that ``PolicyController`` needs, read back from disk."""

    start: bool
    reason: str
    pr_mis: float | None
    pr_ret: float | None
    solution: _StoredSolution | None


@dataclass
class LoadedPolicy:
    controller: PolicyController
    levels: np.ndarray          # weather state per map hour
    state_names: list[str]
    scenario: Scenario


def load_policy(out_dir, scenario: Scenario | None = None) -> LoadedPolicy:
    """The synthesised policy of a ``sailor-plan run`` output folder
    (``plan.npz`` and ``summary.json``), ready for ``MissionRunner``. The
    scenario defaults to the one stored in ``summary.json``."""
    import json
    from pathlib import Path
    out = Path(out_dir)
    z = np.load(out / "plan.npz")
    summary = json.loads((out / "summary.json").read_text())
    sc = scenario or Scenario.from_dict(summary["scenario"])
    names = list(summary["chain"]["states"])
    plans = {}
    for w, name in enumerate(names):
        info = summary["synthesis"].get(name, {})
        key = f"policy_w{w}"
        sol = _StoredSolution(z[key]) if key in z.files else None
        reason = info.get("reason", "") or ("no policy stored" if sol is None else "")
        plans[w] = StoredPlan(bool(info.get("start", False)) and sol is not None, reason,
                              info.get("pr_mis"), info.get("pr_ret"), sol)
    ctl = PolicyController(plans, z["V_ret"], sc.headings_deg, float(sc.p))
    return LoadedPolicy(ctl, z["levels"], names, sc)
