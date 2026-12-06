"""The window MDPs and their solution.

- ``ModelStore``: the window MDP per (issue time, drone cell), built from the
  forecaster over the states reachable from that cell, cached in memory and
  (optionally) on disk. Missions that replan at the same time in the same cell
  share it.
- ``RHPlanner``: one window's synthesis (``synth.synthesize``, or the exact LP
  ``extensions.lp.solve_lp`` with ``method: "lp"``).
"""

from __future__ import annotations

import os
from collections import OrderedDict
from pathlib import Path

import numpy as np

from simulator.utils.jsonio import stable_hash
from ...utils.forecast import SYNTHETIC_DRAWS, Forecaster
from ...planner.scenario import ResolvedScenario
from ...utils.geometry import water_distances
from .abstraction import WindowModel, build_window
from .config import SUBGOAL_MPS, RHScenario
from .synth import Progress, WindowPlan, pr_progress, solve_safety, synthesize


def time_key(when) -> str:
    """An issue time as a file-name key, e.g. ``20251003T00``."""
    return str(np.datetime64(when, "h")).replace(":", "").replace("-", "")


class ModelStore:
    """Window MDPs by (issue time, origin cell) (memory LRU + optional ``cache_dir``)."""

    def __init__(self, forecaster: Forecaster, rs: ResolvedScenario, sc: RHScenario,
                 cache_dir: str | Path | None = None, with_zero: bool = False,
                 keep: int = 4, log=None, device: str = "numpy"):
        self.fc, self.rs, self.sc, self.with_zero, self.log = forecaster, rs, sc, with_zero, log
        self.device = device                # "numpy" or a PyTorch device ("auto", "mps", ...)
        self._pid = os.getpid()
        self.keep = keep
        self.mem: OrderedDict[str, WindowModel] = OrderedDict()
        self.dir = None
        if cache_dir is not None:
            tag = stable_hash(self.settings(), 10, "sha1", default=str)
            self.dir = Path(cache_dir) / f"{forecaster.kind}_{tag}"
            self.dir.mkdir(parents=True, exist_ok=True)

    def __getstate__(self) -> dict:
        # pickled for spawned workers: they reload models from the disk cache, so
        # the memory LRU (hundreds of MB) is not sent along
        state = self.__dict__.copy()
        state["mem"] = OrderedDict()
        return state

    def settings(self) -> dict:
        sc = self.sc
        t = self.fc.truth
        return dict(forecast=sc.forecast.__dict__ if sc.forecast.kind != "perfect" else "perfect",
                    kind=self.fc.kind, step=sc.step_hours, window=sc.window_steps,
                    headings=sc.n_headings, samples=sc.samples_side, est_dt=sc.est_dt_s, margin=sc.edge_margin_km,
                    land_margin=sc.land_margin_km,
                    vessel=sc.vessel, repair=sc.base_repair, base=self.rs.base,
                    cps=[np.flatnonzero(m).tolist() for m in self.rs.checkpoint_cells],
                    grid=[t.sizes["y"], t.sizes["x"], float(t["x"].values[1] - t["x"].values[0])],
                    t0=str(t["time"].values[0]), zero=self.with_zero,
                    title=t.attrs.get("title", ""),
                    # models over the reachable states (the key of the former reachable_only
                    # setting, so its caches stay valid)
                    reachable=True,
                    **(dict(coarse=[sc.coarse_after_steps, sc.coarse_growth, sc.coarse_keep_km])
                       if sc.coarsen else {}),
                    **(dict(late=[list(sc.late_step_hours), sc.late_est_dt_s])
                       if sc.late_step_hours else {}),
                    # damage overrides change the model (true_damage does not: simulator only)
                    **({"damage": dict(sorted(sc.damage.items()))} if sc.damage else {}),
                    **({"nav": sc.navigation().settings()} if sc.naive_navigation else {}),
                    # synthetic draws (also the archive's waves and currents): models
                    # built from older draws are not reused
                    **({"draws": SYNTHETIC_DRAWS} if self.fc.kind in ("synthetic", "archive") else {}))

    def forecast(self, when):
        return self.fc.issue(when, self.sc.window_hours + self.sc.step_hours)

    def get(self, when, origin: int) -> WindowModel:
        """The window MDP for the forecast issued at ``when`` over the states
        reachable from cell ``origin`` (``build_window``), coarse after the
        executed part with ``coarsen``."""
        key = f"{time_key(when)}_c{int(origin)}"
        if key in self.mem:
            self.mem.move_to_end(key)
            return self.mem[key]
        path = self.dir / f"{key}.npz" if self.dir is not None else None
        if path is not None and path.exists():
            m = WindowModel.load(path)
        else:
            # a worker process cannot use the parent's GPU context (Metal, CUDA, XPU): numpy there
            dev = self.device if os.getpid() == self._pid else "numpy"
            m = build_window(self.forecast(when), self.rs, self.sc, with_zero=self.with_zero,
                             log=self.log, device=dev, origin=origin)
            if path is not None:
                # one temporary file per process: workers that build the same model at
                # once (missions in parallel, eval-policy) each rename a complete file
                tmp = path.with_name(f"{key}.{os.getpid()}.tmp.npz")
                m.save(tmp)
                try:
                    tmp.replace(path)
                except PermissionError:
                    # Windows: another process saved the same model and has it open
                    # (os.replace cannot overwrite an open file); keep ours in memory
                    tmp.unlink(missing_ok=True)
                    if not path.exists():
                        raise
        self.mem[key] = m
        while len(self.mem) > self.keep:
            self.mem.popitem(last=False)
        return m


class RHPlanner:
    def __init__(self, store: ModelStore, rs: ResolvedScenario, sc: RHScenario, cell_km: float):
        self.store, self.rs, self.sc, self.cell_km = store, rs, sc, cell_km
        self.prog = Progress.build(rs, sc, cell_km)
        self._dist: OrderedDict[str, np.ndarray] = OrderedDict()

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
            self._dist[key] = water_distances(self.rs, self.cell_km, cost)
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

    def with_progress(self, model: WindowModel, plan: WindowPlan, when=None) -> WindowPlan:
        """``plan`` with ``pr_progress``: Pr(the window's progress state, or the next
        checkpoint, by its end), whatever ``progress_mode`` the plan maximised;
        ``pr_progress_exec``, the same by the next replan (what a mission observes);
        and ``goal``, that progress state."""
        plan.goal = goal = self.goal(plan.s0, when)
        plan.pr_progress = pr_progress(model, self.prog, plan, goal)
        plan.pr_progress_exec = pr_progress(model, self.prog, plan, goal, self.sc.replan_steps)
        return plan

    def goal(self, s0: tuple[int, int, int], when=None) -> np.ndarray:
        """The progress state of a window from s0 = (k, d, c) issued at ``when``: bool [C]."""
        return self.prog.subgoal(s0[0], s0[2], self.sc.subgoal_leg_km, self.window_dist(when))

    def plan(self, when, s0: tuple[int, int, int], delta: float) -> WindowPlan:
        model = self.store.get(when, s0[2])
        prog = self.progress(s0, when)
        if self.sc.method == "lp":
            from ..extensions.lp import solve_lp
            plan = solve_lp(model, prog, s0, delta, self.sc.time_discount, shield=True,
                            exec_steps=self.sc.replan_steps, time_weight=self.sc.time_weight)
        else:
            plan = synthesize(model, prog, s0, delta, self.sc.time_discount,
                              exec_steps=self.sc.replan_steps, time_weight=self.sc.time_weight)
        return self.with_progress(model, plan, when)

    def safe_plan(self, when, s0: tuple[int, int, int], delta: float, reason: str) -> WindowPlan:
        model = self.store.get(when, s0[2])
        V, pi = solve_safety(model)
        p = WindowPlan(model.issue, delta, s0, V, pi, aborted=True, reason=reason)
        p.pr_lost = float(1 - V[0, s0[1], s0[2]])
        return self.with_progress(model, p, when)
