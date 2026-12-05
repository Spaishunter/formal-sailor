"""The receding-horizon loop: plan on the day's forecast, execute one day, replan.

- ``ModelStore``: the window MDP per issue time, built from the forecaster and
  cached in memory and (optionally) on disk. The model depends only on the
  forecast, so every mission that replans at the same time shares it.
- ``RHPlanner``: one window's synthesis (``synth.synthesize`` or ``solve_lp``).
- Controllers: ``RHPolicyController`` (the planner with the risk budget, the
  runtime monitor and the abort), ``WaypointController`` (straight to each
  checkpoint, tacking by best velocity made good) and ``ThresholdController``
  (the same, avoiding headings into cells whose forecast gusts or waves exceed
  a limit, and returning to base for repair when damaged).
- ``run_mission``: one mission in the continuous simulator (evaluation levels b
  and c, depending on the weather map it is given); ``run_mission_mdp``: the
  same loop inside the window MDPs (level a).

Checkpoints count as soon as the drone is in one of their cells (checked every
engine step), the next one only after the previous one. The mission succeeds
when all are visited; it fails when the drone is lost or time runs out.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from simulator.engine.environment import Environment
from simulator.engine.simulation import Simulation, Status
from simulator.utils.angles import angle_diff, bearing_deg, to_components
from simulator.utils.navigation import best_vmg_heading, hold_into_wind
from ..planner.scenario import ResolvedScenario
from .abstraction import WindowModel, build_window, n_damage_levels
from .config import RHScenario
from .forecast import SYNTHETIC_DRAWS, Forecaster
from .synth import Progress, WindowPlan, sample_step, solve_lp, solve_safety, synthesize

LOST_STATUSES = {Status.LOST, Status.OUT_OF_BOUNDS, Status.GROUNDED, Status.NO_DATA}


def _key(when) -> str:
    return str(np.datetime64(when, "h")).replace(":", "").replace("-", "")


class ModelStore:
    """Window MDPs by issue time (memory LRU + optional ``cache_dir``)."""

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
            tag = hashlib.sha1(json.dumps(self.settings(), sort_keys=True, default=str)
                               .encode()).hexdigest()[:10]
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
                    # only when on, so caches of full models keep their hash
                    **({"reachable": True} if sc.reachable_only else {}),
                    **(dict(coarse=[sc.coarse_after_steps, sc.coarse_growth, sc.coarse_keep_km])
                       if sc.coarsen else {}),
                    **(dict(late=[list(sc.late_step_hours), sc.late_est_dt_s])
                       if sc.late_step_hours else {}),
                    # damage overrides change the model (true_damage does not: simulator only)
                    **({"damage": dict(sorted(sc.damage.items()))} if sc.damage else {}),
                    # synthetic draws (also the archive's waves and currents): models
                    # built from older draws are not reused
                    **({"draws": SYNTHETIC_DRAWS} if self.fc.kind in ("synthetic", "archive") else {}))

    def forecast(self, when):
        return self.fc.issue(when, self.sc.window_hours + self.sc.step_hours)

    def get(self, when, origin: int | None = None) -> WindowModel:
        """The window MDP for the forecast issued at ``when``. With
        ``reachable_only`` or ``coarsen`` and an ``origin`` cell, only the states
        reachable from that cell are built (``build_window(origin=...)``),
        coarse after the executed part with ``coarsen``, and the model is cached
        per (issue time, cell)."""
        if not self.sc.per_cell_models:
            origin = None
        key = _key(when) + ("" if origin is None else f"_c{int(origin)}")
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
        self.store, self.rs, self.sc = store, rs, sc
        self.prog = Progress.build(rs, sc, cell_km)

    def plan(self, when, s0: tuple[int, int, int], delta: float) -> WindowPlan:
        model = self.store.get(when, s0[2])
        if self.sc.method == "lp":
            return solve_lp(model, self.prog, s0, delta, self.sc.time_discount, shield=True,
                            exec_steps=self.sc.replan_steps, time_weight=self.sc.time_weight)
        return synthesize(model, self.prog, s0, delta, self.sc.time_discount,
                          exec_steps=self.sc.replan_steps, time_weight=self.sc.time_weight)

    def safe_plan(self, when, s0: tuple[int, int, int], delta: float, reason: str) -> WindowPlan:
        model = self.store.get(when, s0[2])
        V, pi = solve_safety(model)
        p = WindowPlan(model.issue, delta, s0, V, pi, aborted=True, reason=reason)
        p.pr_lost = float(1 - V[0, s0[1], s0[2]])
        return p


# --- what a controller sees -----------------------------------------------------------
@dataclass
class State:
    step: int            # MDP steps since departure
    t_window: int        # MDP steps since the last replan
    boundary: bool
    k: int
    d: int
    c: int               # MDP cell, -1 outside


@dataclass
class Context:
    rs: ResolvedScenario
    sc: RHScenario
    planner: RHPlanner | None
    store: ModelStore
    issue: object = None
    log: list = field(default_factory=list)
    windows: list = field(default_factory=list)

    def forecast_env(self) -> Environment:
        if getattr(self, "_fc_key", None) != _key(self.issue):
            self._fc_env = Environment(self.store.forecast(self.issue))
            self._fc_key = _key(self.issue)
        return self._fc_env


class Controller:
    name = "controller"

    def reset(self) -> None:
        pass

    def replan(self, ctx: Context, s: State) -> None:
        pass

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        raise NotImplementedError

    @property
    def aborted(self) -> bool:
        return False



class RHPolicyController(Controller):
    name = "rh-policy"

    def __init__(self, seed: int = 0):
        self.rng = np.random.default_rng(seed)
        self.reset()

    def reset(self) -> None:
        self.plan: WindowPlan | None = None
        self.spent = 0.0
        self._aborted = False
        self.monitor_steps = 0
        self.action = ""
        self.mode = "wait"

    @property
    def aborted(self) -> bool:
        return self._aborted

    def window_delta(self, sc: RHScenario) -> float:
        if sc.budget == "carry":
            return max(sc.plan_delta - self.spent, 1e-9)
        return sc.plan_delta

    def replan(self, ctx: Context, s: State) -> None:
        sc = ctx.sc
        delta = self.window_delta(sc)
        s0 = (s.k, s.d, max(s.c, 0))
        if self._aborted:
            plan = ctx.planner.safe_plan(ctx.issue, s0, delta, "aborted earlier")
        else:
            plan = ctx.planner.plan(ctx.issue, s0, delta)
            if plan.aborted:
                self._aborted = True
                ctx.log.append((s.step * sc.step_hours, f"abort: {plan.reason}"))
        self.plan = plan
        self.spent += plan.pr_lost_exec
        ctx.windows.append(dict(issue=str(ctx.issue)[:16], step=s.step, k=s.k, d=s.d, delta=delta,
                                mu=plan.mu, pr_mis=plan.pr_mis, pr_lost=plan.pr_lost,
                                pr_lost_exec=plan.pr_lost_exec, lowest_loss=plan.lowest_loss,
                                aborted=plan.aborted, value=plan.value))

    def decide(self, s: State) -> int:
        p = self.plan
        if not p.in_region(s.t_window, s.d, s.c):
            self.monitor_steps += 1
        return p.action(s.t_window, s.k, s.d, s.c, self.rng)

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        if not s.boundary:
            if self.mode == "wait":
                hold_into_wind(sim)
            return
        if s.c < 0:
            self.mode, self.action = "wait", "wait (outside the MDP cells)"
            hold_into_wind(sim)
            return
        a = self.decide(s)
        K = ctx.sc.n_headings
        if a == K:
            self.mode, self.action = "wait", "wait"
            hold_into_wind(sim)
        else:
            h = float(ctx.sc.headings_deg[a])
            self.mode, self.action = "heading", f"heading {h:.0f} deg"
            sim.moored = False
            sim.vessel.set_control("heading", h)


class WaypointController(Controller):
    name = "waypoint"

    def target(self, ctx: Context, sim: Simulation, s: State) -> tuple[float, float] | None:
        if s.k >= len(ctx.sc.checkpoints):
            return None
        return ctx.sc.checkpoints[s.k]

    def allowed(self, ctx: Context, sim: Simulation):
        return None

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        tgt = self.target(ctx, sim, s)
        h = None if tgt is None else best_vmg_heading(sim, tgt, self.allowed(ctx, sim))
        if h is None:
            hold_into_wind(sim)
            return
        sim.moored = False
        sim.vessel.set_control("heading", h)


class ThresholdController(WaypointController):
    """Avoid headings whose cell one step ahead has forecast gusts above
    ``gust_mps`` or waves above ``wave_m``; wait if none is left. With a
    repairing base, sail there when damaged and stay until repaired."""

    name = "threshold"

    def __init__(self, gust_mps: float = 18.0, wave_m: float = 4.0, look_km: float | None = None):
        self.gust, self.wave, self.look = gust_mps, wave_m, look_km

    def target(self, ctx, sim, s):
        if ctx.sc.base_repair and sim.vessel.damage > 0:
            iy, ix = ctx.rs.base_cell
            env = sim.env
            return float(env.x_km[ix]), float(env.y_km[iy])
        return super().target(ctx, sim, s)

    def allowed(self, ctx, sim):
        fc = ctx.forecast_env()
        t = (np.datetime64(sim.time, "ns") - fc.times[0]) / np.timedelta64(1, "s")
        look = self.look or sim.env.cell_km

        def ok(h: float) -> bool:
            dx, dy = to_components(h, look)
            smp = fc.sample(float(t), sim.x_km + dx, sim.y_km + dy)
            wave = smp.wave_height if np.isfinite(smp.wave_height) else 0.0
            return bool(smp.wind_gusts <= self.gust and wave <= self.wave)
        return ok

    def act(self, ctx, sim, s) -> None:
        if sim.in_base and sim.vessel.damage > 0:
            hold_into_wind(sim)                       # being repaired
            return
        super().act(ctx, sim, s)


class NaiveController(Controller):
    """The naive sailor: steer straight at the next checkpoint. If it lies in the
    no-go cone, sail close-hauled (``pointing_angle_deg + tack_margin_deg`` off
    the wind) on one tack and tack every ``tack_hours``. Look ``look_km`` ahead
    (default two cells): if land or the map edge is that close, tack early when
    beating, otherwise turn to the nearest clear heading that can be sailed. It
    ignores the weather risk; no forecast, no damage handling."""

    name = "naive"

    def __init__(self, tack_hours: float = 2.0, look_km: float | None = None,
                 tack_margin_deg: float = 5.0):
        self.tack_hours, self.look, self.margin = tack_hours, look_km, tack_margin_deg
        self.reset()

    def reset(self) -> None:
        self.side = 0              # +1: wind on port (heading = wind + angle), -1: starboard
        self.last_tack_s = None
        self.action = ""

    def _clear(self, ctx: Context, sim: Simulation, h: float, look: float) -> bool:
        """No land or map edge in a corridor ``look`` long and half a cell wide on
        each side of heading ``h`` (a single line would let it graze a coast)."""
        env = sim.env
        half, c = env.half_extent_km, env.cell_km
        fx, fy = to_components(h)                # forward
        dist = np.arange(c / 4, look + 1e-9, c / 4)
        side = np.array([-c / 2, -c / 4, 0.0, c / 4, c / 2])
        x = sim.x_km + dist[:, None] * fx + side[None, :] * fy
        y = sim.y_km + dist[:, None] * fy - side[None, :] * fx
        if (np.abs(x) > half - c / 2).any() or (np.abs(y) > half - c / 2).any():
            return False
        ix = np.clip(np.floor((x + half) / c).astype(int), 0, env.x_km.size - 1)
        iy = np.clip(np.floor((y + half) / c).astype(int), 0, env.y_km.size - 1)
        return bool(ctx.rs.water[iy, ix].all())

    def act(self, ctx: Context, sim: Simulation, s: State) -> None:
        if s.k >= len(ctx.sc.checkpoints):
            hold_into_wind(sim)
            self.action = "done"
            return
        tx, ty = ctx.sc.checkpoints[s.k]
        bearing = float(bearing_deg(tx - sim.x_km, ty - sim.y_km))
        wind = sim.sample().wind_from_deg
        close = sim.vessel.pointing_angle_deg + self.margin
        look = self.look or 2 * sim.env.cell_km
        upwind = angle_diff(bearing, wind) < close
        if upwind:
            if self.side == 0:   # start on the tack that points closer to the checkpoint
                self.side = 1 if angle_diff((wind + close) % 360, bearing) <= angle_diff((wind - close) % 360, bearing) else -1
                self.last_tack_s = sim.t_s
            due = sim.t_s - self.last_tack_s >= self.tack_hours * 3600.0
            h = (wind + self.side * close) % 360.0
            blocked = not self._clear(ctx, sim, h, look)
            if due or blocked:
                other = (wind - self.side * close) % 360.0
                if due or self._clear(ctx, sim, other, look):
                    self.side, h, self.last_tack_s = -self.side, other, sim.t_s
            self.action = f"tack {'port' if self.side > 0 else 'stbd'} {h:.0f} deg"
        else:
            self.side, h = 0, bearing
            self.action = f"direct {h:.0f} deg"
        if not self._clear(ctx, sim, h, look):     # land or the edge ahead: nearest clear heading
            for dev in range(10, 190, 10):
                cands = [(h + sgn * dev) % 360.0 for sgn in (1, -1)]
                cands = [c for c in cands if angle_diff(c, wind) >= close and self._clear(ctx, sim, c, look)]
                if cands:
                    h = min(cands, key=lambda c: angle_diff(c, bearing))
                    self.action = f"avoid land {h:.0f} deg"
                    break
        sim.moored = False
        sim.vessel.set_control("heading", float(h))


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

    predicted = None                    # (the first planner's viewer field)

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


class RHMissionRunner:
    """One mission in the simulator, advanced one engine step at a time
    (``step``), so a viewer can draw it live; ``run_mission`` runs it to the
    end. The weather ``env`` is the recorded one (level c) or the stitched
    forecasts (level b). Departs moored in the base cell (with a harbour)."""

    def __init__(self, env: Environment, rs: ResolvedScenario, sc: RHScenario,
                 controller: Controller, store: ModelStore, planner: RHPlanner | None,
                 start_time, seed: int = 0, decision_s: float = 600.0, keep_track: bool = False):
        self.env, self.rs, self.sc, self.controller = env, rs, sc, controller
        vessel = sc.true_vessel()(heading_deg=0.0)
        iy, ix = rs.base_cell
        self.sim = sim = Simulation(env, vessel, start_xy=(float(env.x_km[ix]), float(env.y_km[iy])),
                                    start_time=start_time, dt_s=sc.dt_s, seed=seed,
                                    base_cell=rs.base_cell if sc.base_repair else None)
        sim.moored = sc.base_repair
        controller.reset()
        self.ctx = Context(rs, sc, planner, store)
        self.mission = _MissionInfo(len(rs.checkpoint_cells))
        self.t0 = sim.t_s
        self.per = int(round(sc.step_hours * 3600 / sc.dt_s))
        self.replan_every = sc.replan_steps * self.per
        self.every = max(1, int(round(decision_s / sc.dt_s)))
        self.D = n_damage_levels(type(vessel))
        self.k = _advance_k(rs, 0, rs.base)
        self.track = [] if keep_track else None
        self.end = sc.max_steps * self.per
        self.i = 0
        self.done = False
        self.result = MissionResult(controller.name, str(np.datetime64(env.time_at(self.t0), "m")),
                                    "timeout", self.k, 0.0, windows=self.ctx.windows,
                                    log=self.ctx.log)

    @property
    def hours(self) -> float:
        return (self.sim.t_s - self.t0) / 3600.0

    def state(self, boundary: bool = False) -> State:
        sim, i = self.sim, self.i
        cy, cx = sim.cell
        c = int(self.rs.index[cy, cx])
        d = int(np.clip(round(sim.vessel.damage / sim.vessel.damage_per_event), 0, self.D - 1))
        return State(i // self.per, (i % self.replan_every) // self.per, boundary, self.k, d, c)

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
        sim.step()
        if self.track is not None and i % self.every == 0:
            self.track.append((self.hours, sim.x_km, sim.y_km))
        self.i += 1
        if not sim.running:
            if sim.status in LOST_STATUSES:
                return self._finish("lost", sim.status.value)
            return self._finish("timeout")
        return True

    def _finish(self, outcome: str, reason: str = "") -> bool:
        if outcome == "timeout" and self.controller.aborted:
            outcome = "aborted"
        r = self.result
        r.outcome, r.lost_reason, r.k_final, r.hours = outcome, reason, self.k, self.hours
        r.monitor_steps = getattr(self.controller, "monitor_steps", 0)
        if self.track is not None:
            r.track = np.array(self.track)
        self.done = True
        return False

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
        idx = self.rs.index
        out = np.full(idx.shape, np.nan)
        ok = idx >= 0
        out[ok] = 1.0 - plan.V_safe[t, st.d, idx[ok]]
        return out

    @property
    def risk_threshold(self) -> float:
        plan = getattr(self.controller, "plan", None)
        return plan.delta if plan is not None else self.sc.plan_delta

    def risk_key(self):
        st = self.state()
        plan = getattr(self.controller, "plan", None)
        return (id(plan), st.t_window, st.d)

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
                lines.append(f"{'forecast':<15}issued {str(self.ctx.issue)[:16]}")
            mon = ("ABORTED: safest policy" if plan.aborted else
                   "safest policy (outside R_d)" if not plan.in_region(st.t_window, st.d, max(st.c, 0))
                   else "mission policy")
            lines += [f"{'policy action':<15}{getattr(ctl, 'action', '') or '-'}",
                      f"{'monitor':<15}{mon}",
                      f"{'window plan':<15}Pr(mis) {plan.pr_mis:.3f} Pr(lost) {plan.pr_lost:.4f}"
                      f" <= {plan.delta:g}"]
        lines += [f" t+{t:5.1f} h  {msg[:38]}" for t, msg in self.ctx.log[-3:]]
        return lines


def run_mission(env: Environment, rs: ResolvedScenario, sc: RHScenario, controller: Controller,
                store: ModelStore, planner: RHPlanner | None, start_time, seed: int = 0,
                decision_s: float = 600.0, keep_track: bool = False) -> MissionResult:
    """One mission in the simulator on the weather ``env`` (recorded weather:
    level c; stitched forecasts: level b), run to the end."""
    runner = RHMissionRunner(env, rs, sc, controller, store, planner, start_time, seed,
                             decision_s, keep_track)
    while runner.step():
        pass
    return runner.result


def run_mission_mdp(rs: ResolvedScenario, sc: RHScenario, store: ModelStore, planner: RHPlanner,
                    start_time, seed: int = 0) -> MissionResult:
    """Evaluation level (a): the same receding-horizon loop, with every step
    drawn from the window MDP that the plan was made on."""
    rng = np.random.default_rng(seed)
    ctl = RHPolicyController(seed)
    ctx = Context(rs, sc, planner, store)
    m = len(rs.checkpoint_cells)
    k, d, c = planner.prog.start_k, 0, rs.base
    outcome, reason = "timeout", ""
    step = 0
    t_start = np.datetime64(start_time, "h")
    while step < sc.max_steps and k < m:
        tw = step % sc.replan_steps
        if tw == 0:
            ctx.issue = t_start + np.timedelta64(step * sc.step_hours, "h")
            ctl.replan(ctx, State(step, 0, True, k, d, c))
            model = store.get(ctx.issue, c)
        a = ctl.decide(State(step, tw, True, k, d, c))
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
