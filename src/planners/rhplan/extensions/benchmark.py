"""Known-optimal single-goal synthetic maps and validation benchmarks."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import xarray as xr

from simulator.engine.environment import Environment
from simulator.mapgen.synthetic import weather_dataset
from simulator.utils.angles import direction_to_uv
from simulator.utils.jsonio import to_json, write_json
from simulator.utils.maps import centred_axis, hourly_times
from simulator.utils.timeutil import minute_str
from ...utils.forecast import ForecastSpec, make_forecaster
from ...baselines.waypoint import WaypointPolicy
from .. import figures
from ..base.config import RHScenario
from ..base.planner import ModelStore, RHPlanner
from ..base.policy import RHPolicy
from ..base.runner import run_mission
from ..base.synth import forward_eval
from .pareto import pareto_sweep


def _make_dataset(size: int, cell_km: float, days: int, wind_speed, wind_from_deg, wind_gusts,
                  wave_height, wave_from_deg, current_u, current_v,
                  start: str = "2025-06-01T00:00", title: str = "benchmark map") -> xr.Dataset:
    hours = int(days * 24) + 1
    x = centred_axis(size, cell_km)
    shape = (hours, size, size)
    ws, wd = (np.broadcast_to(np.asarray(v, np.float32), shape) for v in (wind_speed, wind_from_deg))
    wind_u, wind_v = direction_to_uv(ws, wd, "from")
    data = {"wind_speed": ws, "wind_direction": wd, "wind_u": wind_u, "wind_v": wind_v,
            "wind_gusts": wind_gusts, "wave_height": wave_height, "wave_direction": wave_from_deg,
            "wave_period": 5.0, "swell_height": 0.0, "swell_direction": wave_from_deg,
            "swell_period": 8.0, "current_u": current_u, "current_v": current_v}
    return weather_dataset(data, hourly_times(start, hours), x, x.copy(), np.zeros((size, size), bool),
                           title, cell_km, time_step_hours=1)


def _base_scenario(name: str, **overrides) -> RHScenario:
    kw = dict(name=name, base_xy_km=(-20.0, 0.0), checkpoints=((20.0, 0.0),), checkpoint_pass_km=1.0,
              step_hours=3, window_days=2.0, replan_hours=24, max_days=3.0, n_headings=8,
              samples_side=2, delta=0.05, forecast=ForecastSpec(kind="perfect"),
              test=("2025-06-01", "2025-06-01"), start_every_h=24)
    kw.update(overrides)
    sc = RHScenario(**kw)
    sc.check()
    return sc


def make_channel_benchmark() -> tuple[xr.Dataset, RHScenario]:
    """Opposing current on the direct path (|y| <= 7.5 km) vs fast eastward channel (10 <= y <= 20 km)."""
    size, cell_km = 13, 5.0
    x = centred_axis(size, cell_km)
    _, yy = np.meshgrid(x, x)
    cu = np.where((yy >= 10.0) & (yy <= 20.0), 1.5, np.where(np.abs(yy) <= 7.5, -1.0, 0.0))
    ds = _make_dataset(size, cell_km, 6, 6.0, 270.0, 8.0, 0.5, 270.0, cu[None], 0.0,
                       title="benchmark: fast current channel")
    return ds, _base_scenario("benchmark: channel", time_discount=0.95, time_weight=0.2)


def make_storm_barrier_benchmark(delta: float = 0.05) -> tuple[xr.Dataset, RHScenario]:
    """Stationary circular storm at (0, 0), radius 12.5 km; policy detours around it."""
    size, cell_km = 13, 5.0
    x = centred_axis(size, cell_km)
    xx, yy = np.meshgrid(x, x)
    storm = np.hypot(xx, yy) <= 12.5
    ds = _make_dataset(size, cell_km, 6, 6.0, 270.0, np.where(storm, 34.0, 8.0)[None],
                       np.where(storm, 8.0, 0.5)[None], 180.0, 0.0, 0.0,
                       title="benchmark: stationary storm barrier")
    return ds, _base_scenario("benchmark: storm barrier", delta=delta)


def make_moving_front_benchmark() -> tuple[xr.Dataset, RHScenario]:
    """North-south storm wall for hours 0..17 that clears at hour 18; policy waits in harbour."""
    size, cell_km, days = 13, 5.0, 6
    x = centred_axis(size, cell_km)
    xx, _ = np.meshgrid(x, x)
    wall = (np.arange(days * 24 + 1)[:, None, None] < 18) & (np.abs(xx) <= 12.5)[None]
    ds = _make_dataset(size, cell_km, days, 6.0, 180.0, np.where(wall, 34.0, 8.0),
                       np.where(wall, 8.0, 0.5), 180.0, 0.0, 0.0,
                       title="benchmark: moving storm front")
    return ds, _base_scenario("benchmark: moving front", base_repair=True, time_discount=0.98)


def make_upwind_benchmark() -> tuple[xr.Dataset, RHScenario]:
    """Steady wind dead from the goal (90 deg East); policy must tack outside the 45 deg no-go cone."""
    ds = _make_dataset(13, 5.0, 6, 7.0, 90.0, 9.0, 0.5, 90.0, 0.0, 0.0,
                       title="benchmark: upwind tacking")
    return ds, _base_scenario("benchmark: upwind", time_discount=0.98)


BENCHMARKS: dict[str, Callable[[], tuple[xr.Dataset, RHScenario]]] = {
    "channel": make_channel_benchmark,
    "storm_barrier": make_storm_barrier_benchmark,
    "moving_front": make_moving_front_benchmark,
    "upwind": make_upwind_benchmark,
}


def evaluate_benchmark(kind: str, out_dir: str | Path | None = None, with_pareto: bool = False) -> dict:
    """Evaluate a single-goal known-optimal benchmark (synthesis, forward check, level c tracks)."""
    if kind not in BENCHMARKS:
        raise ValueError(f"unknown benchmark {kind!r}; choose from {sorted(BENCHMARKS)}")
    ds, sc = BENCHMARKS[kind]()
    env = Environment(ds)
    rs = sc.resolve(env)
    store = ModelStore(make_forecaster(ds, sc.forecast), rs, sc)
    planner = RHPlanner(store, rs, sc, env.cell_km)
    when = env.times[0]
    model = store.get(when, rs.base)
    s0 = (planner.prog.start_k, 0, rs.base)
    plan = planner.plan(when, s0, sc.plan_delta)
    fe = forward_eval(model, planner.prog, plan)
    first_a = plan.action(0, *s0)

    tracks, level_c = {}, {}
    for name, ctl in (("rh-policy", RHPolicy(seed=0)), ("waypoint", WaypointPolicy())):
        res = run_mission(env, rs, sc, ctl, store, planner, when, seed=0, keep_track=True)
        tracks[name] = res.track
        max_abs_y = float(np.max(np.abs(res.track[:, 2]))) if res.track is not None and len(res.track) else 0.0
        max_y = float(np.max(res.track[:, 2])) if res.track is not None and len(res.track) else 0.0
        level_c[name] = dict(outcome=res.outcome, success=res.success, hours=round(res.hours, 2),
                             lost_reason=res.lost_reason, max_abs_y_km=round(max_abs_y, 2),
                             max_y_km=round(max_y, 2))

    summary = dict(
        kind=kind,
        first_window=dict(
            v_safe_s0=float(plan.V_safe[0, 0, rs.base]), aborted=plan.aborted, mu=plan.mu,
            pr_mis=plan.pr_mis, pr_lost=plan.pr_lost, value=plan.value,
            expected_steps=plan.expected_steps, forward_mis=fe["mission"],
            forward_lost=fe["lost"], forward_expected_steps=fe["expected_steps"],
            first_action_is_wait=bool(first_a == model.wait),
            first_heading_deg=(None if first_a == model.wait else float(sc.headings_deg[first_a])),
        ),
        level_c=level_c,
    )
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        figures.policy(out / "policy.png", env, rs, sc, plan, planner.prog, when)
        figures.tracks(out / "tracks.png", env, rs, sc, tracks, minute_str(when))
        if with_pareto:
            pts = pareto_sweep(model, planner.prog, s0, gamma=sc.time_discount, step_hours=sc.step_hours)
            figures.pareto(out / "pareto.png", pts, delta=sc.plan_delta, title=f"Pareto front ({kind})")
            summary["pareto_frontier_n"] = sum(not p["dominated"] for p in pts)
        write_json(out / "summary.json", summary, indent=1, default=to_json)
    return summary
