"""Run a mission in the continuous simulator with a policy.

``run_mission`` starts the drone moored in the base cell and steps the
``engine.Simulation``. Every MDP step (Delta hours) it updates the mission
automaton from the drone's cell, exactly as the MDP does, so checkpoint
visits count only at step boundaries for every policy. Policies are asked for
a decision at every boundary and every ``decision_s`` in between.

Policies (children of ``planners.baselines.Policy``):
- ``PlannerPolicy``: the synthesised MDP policy with the runtime monitor;
- ``ReturnWaypointPolicy`` (``waypoint``): the shared ``WaypointPolicy`` with
  this planner's mission: straight to each checkpoint in turn, then home;
- ``ReturnThresholdPolicy`` (``threshold``): the shared ``ThresholdPolicy``
  (it avoids cells with gusts or waves above fixed limits and returns to base
  for repair whenever it is damaged), with the return home, staying in port
  while every heading out is over the limits.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from simulator.engine.environment import Environment
from simulator.engine.simulation import LOST_STATUSES, Simulation, Status
from simulator.utils.jsonio import read_json
from simulator.utils.navigation import best_vmg_heading
from simulator.utils.timeutil import minute_str
from ..baselines.base import Context, Policy, State
from ..baselines.waypoint import ThresholdPolicy, WaypointPolicy
from ..utils.mission import MissionRunnerBase
from .estimate import DAMAGE_STEP, N_DAMAGE
from .scenario import ResolvedScenario, Scenario
from .solve import Mission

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


@dataclass(kw_only=True)
class PlannerContext(Context):
    """The first planner's mission as a policy sees it (no forecasts: the
    threshold rule looks at the simulated weather)."""
    env: Environment
    mission: Mission
    levels: np.ndarray            # regional level per map hour
    _t0: float = 0.0

    def say(self, sim: Simulation, msg: str) -> None:
        self.log.append(((sim.t_s - self._t0) / 3600.0, msg))


# --- policies ---------------------------------------------------------------------
class PlannerPolicy(Policy):
    """The synthesised policy. ``plans[w0]`` is the Synthesis for the departure
    level; ``ret`` holds V_ret* used by the monitor."""

    name = "mdp-policy"

    def __init__(self, plans: dict, V_ret: np.ndarray, headings_deg: np.ndarray, p: float):
        self.plans, self.V_ret, self.headings, self.p = plans, V_ret, headings_deg, p
        self.action, self.v_ret, self.below = "", float("nan"), False

    def start(self, ctx, sim, s) -> bool:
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

    def act(self, ctx, sim, s) -> None:
        if not s.boundary:
            if self.mode == "wait":
                self.hold(sim)
            return
        if s.c < 0:
            ctx.say(sim, "outside the MDP cells; waiting")
            self.mode = "wait"
            self.hold(sim, "wait (outside the MDP cells)")
            return
        v = float(self.V_ret[s.step, s.w, s.d, s.c])
        self.v_ret = v
        if v < self.p and not self.below:
            ctx.say(sim, f"monitor: best return probability {v:.3f} < p={self.p}; "
                         "following the return policy" + (" (no return possible)" if v <= 0 else ""))
        elif v >= self.p and self.below:
            ctx.say(sim, f"monitor: return probability back to {v:.3f} >= p")
        self.below = v < self.p
        a = int(self.policy[s.step, s.k, s.w, s.d, s.c])
        K = len(self.headings)
        if a == K + 1:
            self.action = "dock"
            sim.dock()
        elif a == K:
            self.mode = "wait"
            self.hold(sim, "wait")
        else:
            self.mode = "heading"
            self.steer(sim, self.headings[a], f"heading {self.headings[a]:.0f} deg")


class ReturnWaypointPolicy(WaypointPolicy):
    """``WaypointPolicy`` for a mission that ends at home: after the last
    checkpoint it sails to the base and docks there. Checkpoints count only at
    MDP step boundaries here, so it holds in a checkpoint cell until it counts."""

    def target(self, ctx, sim, s):
        if s.k < ctx.mission.n_cp:
            return super().target(ctx, sim, s)
        return ctx.base_xy(sim.env)

    def act(self, ctx, sim, s) -> None:
        m = ctx.mission
        home = s.k >= m.n_cp
        if home and sim.in_base:
            sim.dock()
            return
        if not home and s.c >= 0 and m.checkpoints[s.k][s.c]:
            self.hold(sim, "in the checkpoint")      # hold until it counts
            return
        super().act(ctx, sim, s)


class ReturnThresholdPolicy(ReturnWaypointPolicy, ThresholdPolicy):
    """``ThresholdPolicy`` with the return home of ``ReturnWaypointPolicy``.
    Damaged, it always makes for the base (on any heading if no allowed one is
    left); undamaged in port it stays while every heading out is over the
    limits, and at sea it heaves to rather than sail into them."""

    def __init__(self, gust_mps: float = 18.0, wave_m: float = 4.0, lookahead_km: float | None = None):
        super().__init__(gust_mps, wave_m, lookahead_km)

    def act(self, ctx, sim, s) -> None:
        if sim.vessel.damage > 0:
            if sim.in_base:
                self.hold(sim, "repair")             # being repaired
                return
            tgt = self.target(ctx, sim, s)
            h = best_vmg_heading(sim, tgt, self.allowed(ctx, sim, s))
            if h is None:
                h = best_vmg_heading(sim, tgt)
            self.steer(sim, h if h is not None else 0.0, "to the base for repair")
            return
        if sim.in_base and s.k < ctx.mission.n_cp:
            ok = self.allowed(ctx, sim, s)
            if not any(ok(h) for h in np.arange(0, 360, 30.0)):
                self.hold(sim, "stay in port")       # everything around is over the limits
                return
        super().act(ctx, sim, s)
        if sim.running and not sim.moored and sim.vessel.commanded_heading_deg is not None:
            if not self.allowed(ctx, sim, s)(sim.vessel.commanded_heading_deg):
                self.hold(sim, "heave to")           # nowhere safe to go


# --- runner -----------------------------------------------------------------------
class MissionRunner(MissionRunnerBase):
    """One mission, advanced one engine step at a time (``step``), so a viewer
    can draw it live. ``run_mission`` runs it to the end."""

    def __init__(self, env: Environment, rs: ResolvedScenario, mission: Mission,
                 controller: Policy, levels: np.ndarray, start_time, seed: int = 0,
                 decision_s: float = 600.0, keep_track: bool = False,
                 state_names: list[str] | None = None):
        sc = rs.scenario
        self.env, self.rs, self.mission, self.controller, self.levels = env, rs, mission, controller, levels
        self.state_names = state_names          # weather state names, for the viewer
        sim = self._start(env, rs, sc, start_time, seed, decision_s, keep_track,
                          base_cell=rs.base_cell, moored=True)
        self.ctx = PlannerContext(rs=rs, env=env, mission=mission, levels=levels, _t0=sim.t_s)
        self._set_k(mission.next_k(0, rs.n_cells)[0, rs.base])
        s0 = self.state(True)
        controller.reset()
        self.started = controller.start(self.ctx, sim, s0)
        self.result = MissionResult(controller.name, minute_str(sim.time), s0.w, "refused", False,
                                    self.k, log=self.ctx.log)
        if isinstance(controller, PlannerPolicy) and controller.plan.solution is not None:
            self.result.predicted = (controller.plan.pr_mis, controller.plan.pr_ret)
        self.done = not self.started

    def state(self, boundary: bool) -> State:
        sim = self.sim
        cy, cx = sim.cell
        c = int(self.rs.index[cy, cx])
        d = int(np.clip(round(sim.vessel.damage / DAMAGE_STEP), 0, N_DAMAGE - 1))
        w = int(self.levels[self.env.time_index(sim.t_s)])
        return State(step=self.i // self.per, boundary=boundary, k=self.k, d=d, c=c, w=w)

    # --- for the viewer (simulator.viewer.policies) ------------------------------------
    def _weather(self, w: int) -> str:
        names = self.state_names
        return names[w] if names and w < len(names) else str(w)

    def risk_map(self) -> np.ndarray | None:
        """1 - V_ret*(t, w, d, c) on the grid for the drone's current step, weather
        state and damage: the probability of not getting home from each cell. NaN
        outside the MDP cells; None for a controller without V_ret."""
        V = getattr(self.controller, "V_ret", None)
        if V is None:
            return None
        st = self.state(False)
        return self.cell_map(1.0 - V[min(st.step, V.shape[0] - 1), st.w, st.d])

    def risk_key(self):
        st = self.state(False)
        return (st.step, st.w, st.d)

    def risk_legend(self) -> tuple[float, str]:
        thr = 1.0 - getattr(self.controller, "p", 0.95)
        return thr, f"return risk 1 - V_ret (monitor threshold {thr:.2g} mid-scale)"

    def info_lines(self) -> list[str]:
        m, sc, st = self.mission, self.rs.scenario, self.state(False)
        if self.k < m.n_cp:
            cp = sc.checkpoints[self.k]
            goal = f"checkpoint {self.k + 1}/{m.n_cp} in {cp.open_h:g}-{cp.close_h:g} h"
        elif self.k == m.n_cp:
            goal = "all visited: return to base"
        else:
            goal = "window missed: return to base"
        lines = [f"{'mission time':<15}{self.hours:7.1f} h   MDP step {st.step}",
                 f"{'goal':<15}{goal}",
                 f"{'weather state':<15}{self._weather(st.w)}"]
        ctl = self.controller
        if isinstance(ctl, PlannerPolicy):
            mon = "return policy" if ctl.below else "mission policy"
            lines += [f"{'policy action':<15}{ctl.action or '-'}",
                      f"{'V_ret monitor':<15}{ctl.v_ret:7.3f}  (p = {ctl.p:g}) -> {mon}"]
            if self.result.predicted is not None:
                pm, pr = self.result.predicted
                lines.append(f"{'predicted':<15}Pr(mis) {pm:.3f}  Pr(ret) {pr:.3f}")
        return lines + self.log_lines()

    def brief_lines(self) -> list[str]:
        ctl = self.controller
        act = f"action {getattr(ctl, 'action', '') or '-':<18}"
        if isinstance(ctl, PlannerPolicy):
            act += f" V_ret {ctl.v_ret:5.3f}" + ("  RETURN" if ctl.below else "")
        return [act, f"weather {self._weather(self.state(False).w)}"]

    def step(self) -> bool:
        """Advance one engine step; False once the mission is over."""
        if self.done:
            return False
        i, per, sim = self.i, self.per, self.sim
        boundary = i % per == 0
        if i == self.mission.horizon * per:
            return self._finish()
        if boundary or i % self.every == 0:
            self.controller.act(self.ctx, sim, self.state(boundary))
        if not sim.running:
            return self._finish()
        self._advance()
        if not sim.running:
            return self._finish()
        if self.i % per == 0:
            # the automaton moves at MDP step boundaries, counted at the track point
            # that the boundary's engine step recorded
            c = self.state(True).c
            if c >= 0:
                self._set_k(self.mission.next_k(self.i // per, self.rs.n_cells)[self.k, c])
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
        return self._close()


def run_mission(env: Environment, rs: ResolvedScenario, mission: Mission, controller: Policy,
                levels: np.ndarray, start_time, seed: int = 0, decision_s: float = 600.0,
                keep_track: bool = False) -> MissionResult:
    return MissionRunner(env, rs, mission, controller, levels, start_time, seed, decision_s,
                         keep_track).run()


# --- loading a synthesised policy --------------------------------------------------
@dataclass
class _StoredSolution:
    policy: np.ndarray


@dataclass
class StoredPlan:
    """The parts of a ``Synthesis`` that ``PlannerPolicy`` needs, read back from disk."""

    start: bool
    reason: str
    pr_mis: float | None
    pr_ret: float | None
    solution: _StoredSolution | None


@dataclass
class LoadedPolicy:
    controller: PlannerPolicy
    levels: np.ndarray          # weather state per map hour
    state_names: list[str]
    scenario: Scenario


def load_policy(out_dir, scenario: Scenario | None = None) -> LoadedPolicy:
    """The synthesised policy of a ``sailor-plan run`` output folder
    (``plan.npz`` and ``summary.json``), ready for ``MissionRunner``. The
    scenario defaults to the one stored in ``summary.json``."""
    out = Path(out_dir)
    z = np.load(out / "plan.npz")
    summary = read_json(out / "summary.json")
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
    ctl = PlannerPolicy(plans, z["V_ret"], sc.headings_deg, float(sc.p))
    return LoadedPolicy(ctl, z["levels"], names, sc)
