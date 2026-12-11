"""One map and one scenario of the receding-horizon planner, with everything that
planning on them needs (``RHSession``).

A session owns the weather environment, the resolved scenario, the window MDP store
(``planner.ModelStore``) and the checkpoint-progress automaton (``synth.Progress``),
and keeps them consistent with its scenario by construction. It plans a window
(``plan``, ``safe_plan``), analyses the first window of a mission (``first_window``),
sails missions in the simulator (``runner.RHMissionRunner``, ``run_mission``) or in
the window MDPs (``run_mission_mdp``), and makes variants with other settings
(``with_settings``) that share the model store when only settings outside the model
(``RHScenario.NOT_MODEL``) change.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path

import numpy as np

from simulator.engine.environment import Environment
from ...baselines.base import Policy, State
from ...utils.forecast import make_forecaster
from ...utils.geometry import water_distances
from .abstraction import WindowModel, build_window
from .config import SUBGOAL_MPS, RHScenario
from .planner import ModelStore, time_key
from .policy import RHPolicy, close_window
from .runner import MissionResult, RHContext, RHMissionRunner
from .synth import (Progress, WindowPlan, almost_sure_safe, forward_eval, plan_cost, pr_progress,
                    sample_step, solve_safety, synthesize)


@dataclass
class FirstWindow:
    """The plan of a mission's first window from the start state, with its checks."""
    issue: object
    model: WindowModel              # with the lambda_0 = 0 part (``almost_sure``)
    prog: Progress
    s0: tuple[int, int, int]
    delta: float
    plan: WindowPlan

    @cached_property
    def forward(self) -> dict:
        """``synth.forward_eval`` of the plan: ``mission``, ``lost``, ``expected_steps``."""
        return forward_eval(self.model, self.prog, self.plan)

    @cached_property
    def almost_sure(self) -> np.ndarray:
        """bool [H + 1, D, C]: the almost-sure safe region (``synth.almost_sure_safe``)."""
        return almost_sure_safe(self.model)

    @property
    def region(self) -> np.ndarray:
        """bool [H + 1, D, C]: R_delta, where V_safe >= 1 - delta."""
        return self.plan.V_safe >= 1 - self.delta


class RHSession:
    """The receding-horizon planner on the weather ``env`` for the scenario ``sc`` (see the
    module). ``cache_dir``, ``device``, ``with_zero``, ``keep`` and ``log`` go to the
    ``ModelStore``."""

    def __init__(self, env: Environment, sc: RHScenario, *, cache_dir: str | Path | None = None,
                 device: str = "numpy", with_zero: bool = False, keep: int = 4, log=None,
                 _store: ModelStore | None = None):
        self.env, self.sc = env, sc
        self.rs = sc.resolve(env)
        self._store_kw = dict(cache_dir=cache_dir, device=device, with_zero=with_zero, keep=keep, log=log)
        self.store = _store or ModelStore(make_forecaster(env.ds, sc.forecast), self.rs, sc, **self._store_kw)
        self.prog = Progress.build(self.rs, sc, env.cell_km)
        self._dist: OrderedDict[str, np.ndarray] = OrderedDict()

    def with_settings(self, **changes) -> RHSession:
        """This session with the scenario fields ``changes`` replaced. It shares the model
        store (memory and cache folder) when every changed field is outside the model
        (``RHScenario.NOT_MODEL``, e.g. ``delta``, ``true_damage``); otherwise it gets its own."""
        sc = self.sc.replace(**changes)
        shared = self.store if set(changes) <= RHScenario.NOT_MODEL else None
        return RHSession(self.env, sc, **self._store_kw, _store=shared)

    @property
    def s0(self) -> tuple[int, int, int]:
        """The start state (k, d, c): no checkpoint yet (unless the base is one), no damage,
        in the base cell."""
        return (self.prog.start_k, 0, self.rs.base)

    # --- progress states ------------------------------------------------------------------
    def window_dist(self, when) -> np.ndarray:
        """float [m, C]: the distances the progress states are measured in. Over water
        (``prog.dist``), or with ``subgoal_risk_km`` > 0 weighted by the weather the
        forecast issued at ``when`` expects: a km through cell c costs
        1 + subgoal_risk_km x lambda(c) / v, with lambda(c) the damage events per hour of the
        planner's damage model (``model_vessel().hazard_grid``) averaged over the window and
        v = SUBGOAL_MPS. So a storm counts as subgoal_risk_km km of detour per expected damage
        event, and the progress state lies along the safe route, not the short one."""
        if self.sc.subgoal_risk_km <= 0 or when is None:
            return self.prog.dist
        key = time_key(when)
        if key not in self._dist:
            fc = self.store.forecast(when)
            iy, ix = self.rs.cells.T
            gusts = np.asarray(fc["wind_gusts"].values)[:, iy, ix]
            waves = np.asarray(fc["wave_height"].values)[:, iy, ix] if "wave_height" in fc else 0.0
            lam = self.sc.model_vessel().hazard_grid(gusts, waves, 0.5).mean(axis=0)       # [C]
            cost = 1.0 + self.sc.subgoal_risk_km * lam / (SUBGOAL_MPS * 3.6)
            self._dist[key] = water_distances(self.rs, self.env.cell_km, cost)
            while len(self._dist) > 8:
                self._dist.popitem(last=False)
        return self._dist[key]

    def progress(self, s0: tuple[int, int, int], when=None) -> Progress:
        """The progress (mission automaton and end-of-window value) of a window from s0
        issued at ``when``: with ``progress_mode = "subgoal"`` the window's progress state
        is the goal."""
        if self.sc.progress_mode == "subgoal":
            return self.prog.for_window(s0[0], s0[2], self.sc.subgoal_leg_km, self.window_dist(when))
        return self.prog

    @cached_property
    def harbour_dist(self) -> np.ndarray:
        """float [C]: distance over water from every MDP cell to the base cell (harbour)."""
        base = np.zeros(self.rs.n_cells, dtype=bool)
        base[self.rs.base] = True
        return water_distances(replace(self.rs, checkpoint_cells=[base]), self.env.cell_km)[0]

    def harbour(self, s0: tuple[int, int, int], when=None) -> Progress:
        """The progress of a window from s0 whose aim is the harbour (``abort_fallback =
        "harbour"``, ``Progress.for_harbour``)."""
        return self.progress(s0, when).for_harbour(self.rs.base, self.harbour_dist, s0[2])

    def goal(self, s0: tuple[int, int, int], when=None) -> np.ndarray:
        """The progress state of a window from s0 = (k, d, c) issued at ``when``: bool [C]."""
        return self.prog.subgoal(s0[0], s0[2], self.sc.subgoal_leg_km, self.window_dist(when))

    def with_progress(self, model: WindowModel, plan: WindowPlan, when=None) -> WindowPlan:
        """``plan`` with ``pr_progress``: Pr(the window's progress state, or the next
        checkpoint, by its end), whatever ``progress_mode`` the plan maximised;
        ``pr_progress_exec``, the same by the next replan (what a mission observes);
        and ``goal``, that progress state."""
        plan.goal = goal = self.goal(plan.s0, when)
        plan.pr_progress = pr_progress(model, self.prog, plan, goal)
        plan.pr_progress_exec = pr_progress(model, self.prog, plan, goal, self.sc.replan_steps)
        return plan

    # --- windows ---------------------------------------------------------------------------
    def model(self, when, origin: int) -> WindowModel:
        """The window MDP of the forecast issued at ``when`` over the states reachable from
        cell ``origin`` (``ModelStore.get``)."""
        return self.store.get(when, origin)

    def plan(self, when, s0: tuple[int, int, int], delta: float, values: bool = False) -> WindowPlan:
        """The plan for the window issued at ``when`` from s0 = (k, d, c), with its ``cost``
        (``synth_s`` times the synthesis alone, the model built or loaded first). ``values``:
        also keep J over the executed steps (``plan.J_steps``; not with the LP)."""
        return self._plan_on(self.model(when, s0[2]), s0, delta, values, when)

    def _plan_on(self, model: WindowModel, s0, delta: float, values: bool = False, when=None) -> WindowPlan:
        sc = self.sc
        prog = self.progress(s0, when)
        t0 = time.perf_counter()
        if sc.method == "lp":
            from ..extensions.lp import solve_lp
            plan = solve_lp(model, prog, s0, delta, sc.time_discount, shield=True,
                            exec_steps=sc.replan_steps, time_weight=sc.time_weight)
        else:
            plan = synthesize(model, prog, s0, delta, sc.time_discount,
                              exec_steps=sc.replan_steps, time_weight=sc.time_weight,
                              keep=sc.replan_steps if values else 0, fallback=sc.abort_fallback,
                              slack=sc.abort_slack,
                              harbour=self.harbour(s0, when) if sc.abort_fallback == "harbour" else None)
        plan.cost = plan_cost(model, t0)
        return self.with_progress(model, plan, when)

    def safe_plan(self, when, s0: tuple[int, int, int], delta: float, reason: str) -> WindowPlan:
        """The safest policy of the window (an abort), with ``pr_lost`` from s0."""
        model = self.model(when, s0[2])
        t0 = time.perf_counter()
        V, pi = solve_safety(model)
        p = WindowPlan(model.issue, delta, s0, V, pi, aborted=True, reason=reason)
        p.pr_lost = float(1 - V[0, s0[1], s0[2]])
        p.cost = plan_cost(model, t0)
        return self.with_progress(model, p, when)

    def expected_cells(self, when, plan: WindowPlan) -> np.ndarray:
        """[C]: the highest probability over the window's steps that ``plan`` (issued at
        ``when``) puts the drone in each MDP cell."""
        model = self.model(when, plan.s0[2])
        return forward_eval(model, self.prog, plan, cells=True)["cells"].max(axis=0)

    def first_window(self, when, delta: float | None = None) -> FirstWindow:
        """The plan for the window issued at ``when`` from the start state, on a model with
        its lambda_0 = 0 part (the store's own with ``with_zero``, else built for this,
        uncached), and its checks. ``delta``: default ``sc.plan_delta``."""
        delta = self.sc.plan_delta if delta is None else delta
        if self.store.with_zero:
            model = self.model(when, self.rs.base)
        else:
            model = build_window(self.store.forecast(when), self.rs, self.sc, with_zero=True,
                                 device=self.store.device, origin=self.rs.base)
        return FirstWindow(when, model, self.prog, self.s0, delta, self._plan_on(model, self.s0, delta, when=when))

    # --- missions --------------------------------------------------------------------------
    def run_mission(self, controller: Policy, start_time, seed: int = 0, *, env: Environment | None = None,
                    decision_s: float = 600.0, keep_track: bool = False) -> MissionResult:
        """One mission in the simulator on the weather ``env`` (default: the session's,
        recorded weather: level c; the stitched forecasts: level b), run to the end."""
        return RHMissionRunner(self, controller, start_time, seed, env=env, decision_s=decision_s,
                               keep_track=keep_track).run()

    def run_mission_mdp(self, start_time, seed: int = 0) -> MissionResult:
        """Evaluation level (a): the receding-horizon loop with ``RHPolicy``, every step
        drawn from the window MDP that the plan was made on."""
        sc, rs, prog = self.sc, self.rs, self.prog
        rng = np.random.default_rng(seed)
        ctl = RHPolicy(seed)
        ctx = RHContext(rs=rs, session=self)
        m = len(rs.checkpoint_cells)
        k, d, c = self.s0
        outcome, reason = "timeout", ""
        step = 0
        t_start = np.datetime64(start_time, "h")
        while step < sc.max_steps and k < m:
            tw = step % sc.replan_steps
            if tw == 0:
                ctx.issue = t_start + np.timedelta64(step * sc.step_hours, "h")
                ctl.replan(ctx, State(step=step, boundary=True, k=k, d=d, c=c))
                model = self.model(ctx.issue, c)
            a = ctl.decide(ctx, State(step=step, boundary=True, k=k, d=d, c=c, t_window=tw))
            out = sample_step(model, tw, a, d, c, rng)
            step += 1
            if out is None:
                outcome, reason = "lost", "mdp"
                break
            mask, d, c = out
            k = int(prog.kp[k, mask])
        close_window(ctx, ctl.plan, k, c, alive=outcome != "lost", step=step)
        if k >= m:
            outcome = "success"
        elif outcome == "timeout" and ctl.aborted:
            outcome = "aborted"
        return MissionResult("rh-policy", str(t_start), outcome, k, step * sc.step_hours, reason,
                             ctx.windows, ctx.log, ctl.monitor_steps)
