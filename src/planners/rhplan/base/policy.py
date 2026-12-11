"""The receding-horizon planner's policies: children of ``baselines.Policy``
that sail by a plan on the window MDP.

- ``MDPPolicy``: the parent. At every replan it makes a ``WindowPlan``
  (``window_plan``), logs it in ``ctx.windows`` and remembers an abort; at
  every MDP step it picks an action index (``choose``; the runtime monitor
  counts the steps outside R_delta) and sails it: one of the K headings, or
  wait (heave to). Outside the MDP cells it waits. With the scenario's
  ``naive_navigation`` a heading action is a pointer instead, which the
  controller of ``extensions.navigation`` turns into a heading every engine
  step from the wind at the drone, as in the window MDP's rollouts.
- ``RHPolicy`` (``rh-policy``): the planner of the proposal with the risk
  budget (``per_window`` or ``carry``), the shield inside the plan, and the
  abort to the safest policy when the bound cannot be met.

The online planner ``extensions.brue.BRUEPolicy`` is a child of ``MDPPolicy`` too.
"""

from __future__ import annotations

import numpy as np

from simulator.engine.simulation import Simulation
from simulator.utils.timeutil import minute_str
from simulator.viewer.planrecords import WindowRecord
from ...baselines.base import Policy, State, register
from .config import RHScenario
from .synth import WindowPlan


def close_window(ctx, plan: WindowPlan | None, k: int, c: int, alive: bool, step: int | None = None) -> None:
    """Fill in ``progressed`` of the last window in ``ctx.windows``, made with ``plan``:
    whether the drone, at the next replan or at the end of the mission (MDP ``step``),
    is alive and past the window's checkpoint or in its progress state (``plan.goal``,
    else ``RHSession.goal``). The observed side of ``pr_progress_exec``, so it stays None
    where that prediction does not apply: a window planned with the drone outside the
    MDP cells (``c`` = -1), and a leg cut short (a timeout before ``replan_steps``) that
    neither passed the checkpoint nor lost the drone."""
    session = getattr(ctx, "session", None)
    if not ctx.windows or ctx.windows[-1].progressed is not None or session is None:
        return
    w = ctx.windows[-1]
    if w.c < 0:
        return
    if alive and k == w.k and step is not None and step - w.step < ctx.sc.replan_steps:
        return
    goal = plan.goal if plan is not None and plan.goal is not None else session.goal((w.k, w.d, w.c))
    w.progressed = bool(alive and (k > w.k or (c >= 0 and goal[c])))


class MDPPolicy(Policy):
    """Parent of the policies that act on a window MDP (see the module). A child
    implements ``window_plan`` and ``choose``."""

    def __init__(self, seed: int = 0):
        self.rng = np.random.default_rng(seed)
        self.reset()

    def reset(self) -> None:
        self.plan: WindowPlan | None = None
        self._aborted = False
        self.monitor_steps = 0
        self.action = ""
        self.mode = "wait"
        self.pointer = None              # naive navigation: the action's direction
        self.nav_state: dict = {}
        self._nav_key, self._nav = None, None

    @property
    def aborted(self) -> bool:
        return self._aborted

    # --- for a child ----------------------------------------------------------------------------
    def window_plan(self, ctx, s: State, s0: tuple[int, int, int]) -> WindowPlan:
        """The plan for the window issued at ``ctx.issue`` from s0 = (k, d, c)."""
        raise NotImplementedError

    def choose(self, ctx, s: State) -> int:
        """Action index at MDP step ``s``: a heading index, or K = wait."""
        raise NotImplementedError

    # --- the loop -----------------------------------------------------------------------------------
    def replan(self, ctx, s: State) -> None:
        s0 = (s.k, s.d, max(s.c, 0))
        close_window(ctx, self.plan, s.k, s.c, alive=True, step=s.step)
        was_aborted = self._aborted
        self.plan = plan = self.window_plan(ctx, s, s0)
        if plan.aborted and not was_aborted:
            ctx.log.append((s.step * ctx.sc.step_hours, f"abort: {plan.reason}"))
        elif was_aborted and not plan.aborted:
            ctx.log.append((s.step * ctx.sc.step_hours, "resume: the window meets the bound again"))
        # final aborts (abort_final) stay; otherwise an abort lasts for its window
        self._aborted = plan.aborted or (was_aborted and ctx.sc.abort_final)
        # c: the drone's cell, -1 outside the MDP cells (the plan is then made from cell 0)
        ctx.windows.append(WindowRecord(issue=minute_str(ctx.issue), step=s.step, k=s.k, d=s.d, c=s.c,
                                        delta=plan.delta, mu=plan.mu, pr_mis=plan.pr_mis, pr_lost=plan.pr_lost,
                                        pr_lost_exec=plan.pr_lost_exec, pr_progress=plan.pr_progress,
                                        pr_progress_exec=plan.pr_progress_exec, lowest_loss=plan.lowest_loss,
                                        aborted=plan.aborted, value=plan.value, **plan.cost))

    def decide(self, ctx, s: State) -> int:
        """The action at MDP step ``s``; counts the steps the monitor intervenes
        (outside R_delta)."""
        if not self.plan.in_region(s.t_window, s.d, s.c):
            self.monitor_steps += 1
        return self.choose(ctx, s)

    def navigation(self, sc: RHScenario):
        """The scenario's naive navigation controller (cached), or None."""
        if self._nav_key != sc.naive_navigation:
            self._nav_key, self._nav = sc.naive_navigation, sc.navigation()
        return self._nav

    def _steer_pointer(self, nav, sim: Simulation) -> None:
        """Turn the pointer into the heading from the wind at the drone, as the
        rollouts of the window MDP do every engine step."""
        one = lambda v: np.array([float(v)])  # noqa: E731
        h, self.nav_state = nav.steer(one(self.pointer), one(sim.sample().wind_from_deg),
                                      one(sim.t_s), one(sim.x_km), one(sim.y_km),
                                      self.nav_state, type(sim.vessel))
        h = float(h[0])
        self.steer(sim, h, f"pointer {self.pointer:.0f} deg -> heading {h:.0f} deg ({nav.name})")

    def act(self, ctx, sim: Simulation, s: State) -> None:
        if not s.boundary:
            if self.mode == "wait":
                self.hold(sim)
            elif self.mode == "pointer":
                self._steer_pointer(self.navigation(ctx.sc), sim)
            return
        if s.c < 0:
            self.mode = "wait"
            self.hold(sim, "wait (outside the MDP cells)")
            return
        a = self.decide(ctx, s)
        if a == ctx.sc.n_headings:
            self.mode = "wait"
            self.hold(sim, "wait")
        else:
            h = float(ctx.sc.headings_deg[a])
            nav = self.navigation(ctx.sc)
            if nav is None:
                self.mode = "heading"
                self.steer(sim, h, f"heading {h:.0f} deg")
            else:
                # a fresh controller state at every step boundary, as in each rollout
                self.mode, self.pointer = "pointer", h
                self.nav_state = nav.start(np.array([float(sim.t_s)]), np.array([float(sim.x_km)]),
                                           np.array([float(sim.y_km)]))
                self._steer_pointer(nav, sim)


@register(baseline=False)
class RHPolicy(MDPPolicy):
    """The receding-horizon planner's policy (see the module)."""

    name = "rh-policy"

    def __init__(self, seed: int = 0, record_plans: bool = False):
        self.record_plans = record_plans
        super().__init__(seed)

    def reset(self) -> None:
        super().reset()
        #: with ``record_plans``: (MDP step of the replan, [C] peak probability that the
        #: window plan puts the drone in each cell at some step of the window)
        self.planned: list[tuple[int, np.ndarray]] = []
        #: with ``record_plans``: (MDP step, [C] J of the plan in force at that step for the
        #: drone's progress and damage), one per step of the executed parts
        self.values: list[tuple[int, np.ndarray]] = []
        self.spent = 0.0

    def window_delta(self, sc: RHScenario) -> float:
        if sc.budget == "carry":
            return max(sc.plan_delta - self.spent, 1e-9)
        return sc.plan_delta

    def window_plan(self, ctx, s, s0):
        delta = self.window_delta(ctx.sc)
        if self._aborted and ctx.sc.abort_final:
            return ctx.session.safe_plan(ctx.issue, s0, delta, "aborted earlier")
        return ctx.session.plan(ctx.issue, s0, delta, values=self.record_plans)

    def replan(self, ctx, s) -> None:
        super().replan(ctx, s)
        plan = self.plan
        if self.record_plans:
            self.planned.append((s.step, ctx.session.expected_cells(ctx.issue, plan)))
        self.spent += plan.pr_lost_exec

    def choose(self, ctx, s) -> int:
        J = self.plan.J_steps                   # kept with record_plans; called once per MDP step
        if J is not None and s.t_window < J.shape[0]:
            self.values.append((s.step, J[s.t_window, s.k, s.d]))
        return self.plan.action(s.t_window, s.k, s.d, s.c, self.rng)
