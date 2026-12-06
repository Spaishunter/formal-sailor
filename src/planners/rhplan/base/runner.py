"""The receding-horizon loop: plan on the day's forecast, execute one day, replan.

- ``RHContext``: what a policy sees of the mission (``baselines.base.Context``
  plus the session, ``base.session.RHSession``, and the window log); the
  policies themselves are in ``base.policy`` (``RHPolicy``),
  ``extensions.brue`` and ``baselines`` (the comparisons).
- ``RHMissionRunner``: one mission of a session in the continuous simulator
  (evaluation levels b and c, depending on the weather it is given).
  ``RHSession.run_mission`` runs one to the end; ``RHSession.run_mission_mdp``
  is the same loop inside the window MDPs (level a).

Checkpoints count as soon as the drone is in one of their cells (checked every
engine step), the next one only after the previous one. The mission succeeds
when all are visited; it fails when the drone is lost or time runs out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from simulator.engine.environment import Environment
from simulator.engine.simulation import LOST_STATUSES
from simulator.utils.timeutil import minute_str
from simulator.viewer.planrecords import ExpectedCells, PlanRecords, ValueMaps, WindowRecord
from ...baselines.base import Context, Policy, State
from ...planner.scenario import ResolvedScenario
from ...utils.mission import MissionRunnerBase
from .abstraction import n_damage_levels
from .config import RHScenario
from .planner import time_key
from .policy import close_window

if TYPE_CHECKING:
    from .session import RHSession

@dataclass(kw_only=True)
class RHContext(Context):
    """The mission of the receding-horizon planner as a policy sees it: the session
    (``plan``, ``safe_plan``, ``model``, ``expected_cells``, ``prog``) and its scenario."""
    session: RHSession
    windows: list[WindowRecord] = field(default_factory=list)

    @property
    def sc(self) -> RHScenario:
        return self.session.sc

    def __post_init__(self):
        self.base_repair = self.sc.base_repair
        self.time_limit_h = 24.0 * self.sc.max_days

    def forecast_env(self) -> Environment | None:
        if self.issue is None:
            return None
        if getattr(self, "_fc_key", None) != time_key(self.issue):
            self._fc_env = Environment(self.session.store.forecast(self.issue))
            self._fc_key = time_key(self.issue)
        return self._fc_env


# --- missions ----------------------------------------------------------------------------
@dataclass
class MissionResult:
    controller: str
    start: str
    outcome: str                # success, lost, aborted, timeout
    k_final: int
    hours: float                # time to success, or until the end
    lost_reason: str = ""
    windows: list = field(default_factory=list)
    log: list = field(default_factory=list)
    monitor_steps: int = 0
    track: np.ndarray | None = None

    @property
    def success(self) -> bool:
        return self.outcome == "success"

    @property
    def mission(self) -> bool:          # the viewer's name for success
        return self.success

    def as_row(self) -> dict:
        w = self.windows
        return dict(controller=self.controller, start=self.start, outcome=self.outcome,
                    success=self.success, lost=self.outcome == "lost", k_final=self.k_final,
                    hours=round(self.hours, 2), lost_reason=self.lost_reason,
                    windows=len(w), monitor_steps=self.monitor_steps,
                    pred_lost_exec_sum=round(sum(x.pr_lost_exec for x in w), 6) if w else None,
                    pred_lost_first=round(w[0].pr_lost, 6) if w else None,
                    pred_mis_first=round(w[0].pr_mis, 6) if w else None)


def _advance_k(rs: ResolvedScenario, k: int, c: int) -> int:
    m = len(rs.checkpoint_cells)
    while c >= 0 and k < m and rs.checkpoint_cells[k][c]:
        k += 1
    return k


class RHMissionRunner(MissionRunnerBase):
    """One mission of ``session`` in the simulator, advanced one engine step at a time
    (``step``), so a viewer can draw it live; ``run()`` runs it to the end. The
    weather ``env`` is the session's (recorded weather: level c) unless given (the
    stitched forecasts: level b). Departs moored in the base cell (with a harbour)."""

    def __init__(self, session: RHSession, controller: Policy, start_time, seed: int = 0, *,
                 env: Environment | None = None, decision_s: float = 600.0, keep_track: bool = False):
        env = session.env if env is None else env
        rs, sc = session.rs, session.sc
        self.session = session
        self.env, self.rs, self.sc, self.controller = env, rs, sc, controller
        # the drone sails the true damage model (sc.true_damage); the planner's is sc.damage
        sim = self._start(env, rs, sc, start_time, seed, decision_s, keep_track,
                          base_cell=rs.base_cell if sc.base_repair else None, moored=sc.base_repair,
                          vessel_cls=sc.true_vessel())
        controller.reset()
        self.ctx = RHContext(rs=rs, session=session)
        self.replan_every = sc.replan_steps * self.per
        self.D = n_damage_levels(type(sim.vessel))
        self._set_k(_advance_k(rs, 0, rs.base))
        self.end = sc.max_steps * self.per
        self.done = False
        self.result = MissionResult(controller.name, minute_str(env.time_at(self.t0)),
                                    "timeout", self.k, 0.0, windows=self.ctx.windows,
                                    log=self.ctx.log)

    def state(self, boundary: bool = False) -> State:
        sim, i = self.sim, self.i
        cy, cx = sim.cell
        c = int(self.rs.index[cy, cx])
        d = int(np.clip(round(sim.vessel.damage / sim.vessel.damage_per_event), 0, self.D - 1))
        return State(step=i // self.per, boundary=boundary, k=self.k, d=d, c=c,
                     t_window=(i % self.replan_every) // self.per)

    def step(self) -> bool:
        """Advance one engine step; False once the mission is over."""
        if self.done:
            return False
        sim, i, ctl = self.sim, self.i, self.controller
        s = self.state(i % self.per == 0)
        if self.k >= self.n_cp:
            return self._finish("success")
        if i >= self.end:
            return self._finish("timeout")
        if i % self.replan_every == 0:
            self.ctx.issue = sim.time
            ctl.replan(self.ctx, s)
        if i % self.per == 0 or i % self.every == 0:
            ctl.act(self.ctx, sim, s)
        self._advance()
        if not sim.running:
            if sim.status in LOST_STATUSES:
                return self._finish("lost", sim.status.value)
            return self._finish("timeout")
        # a checkpoint reached in this engine step counts at the track point it recorded
        cy, cx = sim.cell
        self._set_k(_advance_k(self.rs, self.k, int(self.rs.index[cy, cx])))
        return True

    def _finish(self, outcome: str, reason: str = "") -> bool:
        if outcome == "timeout" and self.controller.aborted:
            outcome = "aborted"
        r = self.result
        r.outcome, r.lost_reason, r.k_final = outcome, reason, self.k
        st = self.state()
        close_window(self.ctx, getattr(self.controller, "plan", None), self.k, st.c,
                     alive=outcome != "lost", step=self.i // self.per)
        r.monitor_steps = getattr(self.controller, "monitor_steps", 0)
        return self._close()

    def plan_records(self) -> PlanRecords | None:
        """What the planner did on this mission, for ``eval-policy`` (``simulator.viewer.
        planrecords``); None for a controller that does not plan. With
        ``RHPolicy(record_plans=True)`` also where the plans expected the drone (``states``)
        and the value maps of the plans in force (``values``)."""
        w = self.ctx.windows
        if not w:
            return None
        ctl = self.controller
        rec = PlanRecords(windows=list(w), monitor_steps=int(getattr(ctl, "monitor_steps", 0)))
        if not getattr(ctl, "record_plans", False):
            return rec
        cells = np.asarray(self.rs.cells, dtype=np.int32)
        h = self.sc.step_hours
        if ctl.planned:
            rec.states = ExpectedCells.from_peaks(cells, [(step * h, peak) for step, peak in ctl.planned])
        if ctl.values:
            rec.values = ValueMaps(hours=np.array([step * h for step, _ in ctl.values], float), cells=cells,
                                   values=np.stack([v for _, v in ctl.values]).astype(np.float32))
        return rec

    # --- for the viewer ---------------------------------------------------------------
    def risk_map(self) -> np.ndarray | None:
        """1 - V_safe(t, d, c) of the current window for the drone's damage
        level, on the grid: the lowest achievable probability of losing the
        drone before the window ends. NaN outside the MDP cells."""
        plan = getattr(self.controller, "plan", None)
        if plan is None:
            return None
        st = self.state()
        t = min(st.t_window, plan.V_safe.shape[0] - 1)
        return self.cell_map(1.0 - plan.V_safe[t, st.d])

    @property
    def risk_threshold(self) -> float:
        plan = getattr(self.controller, "plan", None)
        return plan.delta if plan is not None else self.sc.plan_delta

    def risk_key(self):
        st = self.state()
        plan = getattr(self.controller, "plan", None)
        return (id(plan), st.t_window, st.d)

    def risk_legend(self) -> tuple[float, str]:
        d = self.risk_threshold
        return d, f"loss risk 1 - V_safe (bound δ = {d:.2g} mid-scale: R_δ edge)"

    def brief_lines(self) -> list[str]:
        ctl = self.controller
        plan = getattr(ctl, "plan", None)
        act = f"action {getattr(ctl, 'action', '') or '-':<18}"
        if plan is not None and plan.aborted:
            act += "  ABORTED"
        issue = self.ctx.issue
        fc = ("-" if issue is None
              else np.datetime_as_string(np.datetime64(issue, "h"), unit="h")[5:].replace("T", " "))
        return [act, f"weather forecast {fc}"]

    def info_lines(self) -> list[str]:
        st = self.state()
        m = self.n_cp
        goal = (f"checkpoint {self.k + 1}/{m}" if self.k < m else "all checkpoints visited")
        lines = [f"{'mission time':<15}{self.hours:7.1f} h   step {st.step} (window {st.t_window})",
                 f"{'goal':<15}{goal}"]
        ctl = self.controller
        plan = getattr(ctl, "plan", None)
        if plan is not None:
            if self.ctx.issue is not None:
                lines.append(f"{'forecast':<15}issued {minute_str(self.ctx.issue)}")
            mon = ("ABORTED: safest policy" if plan.aborted else
                   "safest policy (outside R_d)" if not plan.in_region(st.t_window, st.d, max(st.c, 0))
                   else "mission policy")
            lines += [f"{'policy action':<15}{getattr(ctl, 'action', '') or '-'}",
                      f"{'monitor':<15}{mon}",
                      f"{'window plan':<15}Pr(mis) {plan.pr_mis:.3f} Pr(lost) {plan.pr_lost:.4f}"
                      f" <= {plan.delta:g}"]
        return lines + self.log_lines()
