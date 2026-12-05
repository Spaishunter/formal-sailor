"""The receding-horizon loop: plan on the day's forecast, execute one day, replan.

- ``RHContext``: what a policy sees of the mission (``baselines.base.Context``
  plus the scenario, the planner, the model store and the window log); the
  policies themselves are in ``base.policy`` (``RHPolicy``),
  ``extensions.brue`` and ``baselines`` (the comparisons).
- ``RHMissionRunner`` / ``run_mission``: one mission in the continuous
  simulator (evaluation levels b and c, depending on the weather map it is
  given); ``run_mission_mdp``: the same loop inside the window MDPs (level a).

Checkpoints count as soon as the drone is in one of their cells (checked every
engine step), the next one only after the previous one. The mission succeeds
when all are visited; it fails when the drone is lost or time runs out.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from simulator.engine.environment import Environment
from simulator.engine.simulation import LOST_STATUSES
from simulator.utils.timeutil import minute_str
from ...baselines.base import Context, Policy, State
from ...planner.scenario import ResolvedScenario
from ...utils.mission import MissionRunnerBase
from .abstraction import n_damage_levels
from .config import RHScenario
from .planner import ModelStore, RHPlanner, time_key
from .policy import RHPolicy
from .synth import sample_step

@dataclass(kw_only=True)
class RHContext(Context):
    """The mission of the receding-horizon planner as a policy sees it."""
    sc: RHScenario
    planner: RHPlanner | None
    store: ModelStore
    windows: list = field(default_factory=list)

    def __post_init__(self):
        self.base_repair = self.sc.base_repair
        self.time_limit_h = 24.0 * self.sc.max_days

    def forecast_env(self) -> Environment | None:
        if self.issue is None:
            return None
        if getattr(self, "_fc_key", None) != time_key(self.issue):
            self._fc_env = Environment(self.store.forecast(self.issue))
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
                    pred_lost_exec_sum=round(sum(x["pr_lost_exec"] for x in w), 6) if w else None,
                    pred_lost_first=round(w[0]["pr_lost"], 6) if w else None,
                    pred_mis_first=round(w[0]["pr_mis"], 6) if w else None)


def _advance_k(rs: ResolvedScenario, k: int, c: int) -> int:
    m = len(rs.checkpoint_cells)
    while c >= 0 and k < m and rs.checkpoint_cells[k][c]:
        k += 1
    return k


class _MissionInfo:
    """What the viewer reads as ``runner.mission``."""

    def __init__(self, n_cp: int):
        self.n_cp = n_cp
        self.failed = -1                 # no time windows: the automaton cannot fail


class RHMissionRunner(MissionRunnerBase):
    """One mission in the simulator, advanced one engine step at a time
    (``step``), so a viewer can draw it live; ``run_mission`` runs it to the
    end. The weather ``env`` is the recorded one (level c) or the stitched
    forecasts (level b). Departs moored in the base cell (with a harbour)."""

    def __init__(self, env: Environment, rs: ResolvedScenario, sc: RHScenario,
                 controller: Policy, store: ModelStore, planner: RHPlanner | None,
                 start_time, seed: int = 0, decision_s: float = 600.0, keep_track: bool = False):
        self.env, self.rs, self.sc, self.controller = env, rs, sc, controller
        # the drone sails the true damage model (sc.true_damage); the planner's is sc.damage
        sim = self._start(env, rs, sc, start_time, seed, decision_s, keep_track,
                          base_cell=rs.base_cell if sc.base_repair else None, moored=sc.base_repair,
                          vessel_cls=sc.true_vessel())
        controller.reset()
        self.ctx = RHContext(rs=rs, sc=sc, planner=planner, store=store)
        self.mission = _MissionInfo(len(rs.checkpoint_cells))
        self.replan_every = sc.replan_steps * self.per
        self.D = n_damage_levels(type(sim.vessel))
        self.k = _advance_k(rs, 0, rs.base)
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
        self.k = _advance_k(self.rs, self.k, s.c)
        s.k = self.k
        if self.k >= self.mission.n_cp:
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
        return True

    def _finish(self, outcome: str, reason: str = "") -> bool:
        if outcome == "timeout" and self.controller.aborted:
            outcome = "aborted"
        r = self.result
        r.outcome, r.lost_reason, r.k_final = outcome, reason, self.k
        r.monitor_steps = getattr(self.controller, "monitor_steps", 0)
        return self._close()

    def episode_stats(self) -> dict | None:
        """What the planner did on this mission, for ``eval-policy``: ``windows``, one record
        per replan (the plan's predictions ``pr_mis``, ``pr_lost``, ``pr_lost_exec``, ``value``,
        ``aborted``, and its cost: ``states``, ``edges``, ``rollouts``, ``matrix_mb``,
        ``build_s``, ``device`` of the window MDP, ``synth_s`` to solve it), plus
        ``monitor_steps``. None for a controller that does not plan."""
        w = self.ctx.windows
        if not w:
            return None
        return dict(windows=[dict(r) for r in w],
                    monitor_steps=int(getattr(self.controller, "monitor_steps", 0)))

    def value_maps(self) -> dict | None:
        """The value maps of the plans in force (``RHPolicy(record_plans=True)``), one per
        MDP step of the mission: ``hours`` [S] (after departure), ``cells`` [C, 2] (iy, ix)
        and ``values`` float32 [S, C], J of the plan at that step for the drone's checkpoint
        progress and damage level (0 where the window MDP cannot reach). None without them."""
        rec = getattr(self.controller, "values", None)
        if not getattr(self.controller, "record_plans", False) or not rec:
            return None
        return dict(hours=np.array([step * self.sc.step_hours for step, _ in rec], float),
                    cells=np.asarray(self.rs.cells, dtype=np.int32),
                    values=np.stack([v for _, v in rec]).astype(np.float32))

    def planned_states(self) -> list[dict] | None:
        """Where the plans expected the drone (``RHPolicy(record_plans=True)``):
        one row per replan and MDP cell with ``hours`` (of the replan, after departure),
        ``iy``, ``ix`` and ``p``, the highest probability over the window's steps that the
        plan puts the drone in that cell (rows with p >= 0.001). None for a controller
        that does not plan."""
        rec = getattr(self.controller, "planned", None)
        if not getattr(self.controller, "record_plans", False) or rec is None:
            return None
        rows = []
        for step, peak in rec:
            for c in np.flatnonzero(peak >= 1e-3):
                iy, ix = self.rs.cells[c]
                rows.append(dict(hours=step * self.sc.step_hours, iy=int(iy), ix=int(ix), p=float(peak[c])))
        return rows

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
        m = self.mission.n_cp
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


def run_mission(env: Environment, rs: ResolvedScenario, sc: RHScenario, controller: Policy,
                store: ModelStore, planner: RHPlanner | None, start_time, seed: int = 0,
                decision_s: float = 600.0, keep_track: bool = False) -> MissionResult:
    """One mission in the simulator on the weather ``env`` (recorded weather:
    level c; stitched forecasts: level b), run to the end."""
    return RHMissionRunner(env, rs, sc, controller, store, planner, start_time, seed,
                           decision_s, keep_track).run()


def run_mission_mdp(rs: ResolvedScenario, sc: RHScenario, store: ModelStore, planner: RHPlanner,
                    start_time, seed: int = 0) -> MissionResult:
    """Evaluation level (a): the same receding-horizon loop, with every step
    drawn from the window MDP that the plan was made on."""
    rng = np.random.default_rng(seed)
    ctl = RHPolicy(seed)
    ctx = RHContext(rs=rs, sc=sc, planner=planner, store=store)
    m = len(rs.checkpoint_cells)
    k, d, c = planner.prog.start_k, 0, rs.base
    outcome, reason = "timeout", ""
    step = 0
    t_start = np.datetime64(start_time, "h")
    while step < sc.max_steps and k < m:
        tw = step % sc.replan_steps
        if tw == 0:
            ctx.issue = t_start + np.timedelta64(step * sc.step_hours, "h")
            ctl.replan(ctx, State(step=step, boundary=True, k=k, d=d, c=c))
            model = store.get(ctx.issue, c)
        a = ctl.decide(ctx, State(step=step, boundary=True, k=k, d=d, c=c, t_window=tw))
        out = sample_step(model, tw, a, d, c, rng)
        step += 1
        if out is None:
            outcome, reason = "lost", "mdp"
            break
        mask, d, c = out
        k = int(planner.prog.kp[k, mask])
    if k >= m:
        outcome = "success"
    elif outcome == "timeout" and ctl.aborted:
        outcome = "aborted"
    return MissionResult("rh-policy", str(t_start), outcome, k, step * sc.step_hours, reason,
                         ctx.windows, ctx.log, ctl.monitor_steps)
