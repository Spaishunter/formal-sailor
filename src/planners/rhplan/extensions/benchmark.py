"""Known-optimal single-goal synthetic maps and validation benchmarks.

The maps are the benchmark test maps of ``simulator.mapgen.testmaps`` (``bench_*``),
so ``eval-policy`` sails the same maps from ``data/maps/eval``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import xarray as xr

from simulator.engine.environment import Environment
from simulator.mapgen.testmaps import bench_channel, bench_moving_front, bench_storm_barrier, bench_upwind
from simulator.utils.jsonio import to_json, write_json
from simulator.utils.timeutil import minute_str
from ...utils.forecast import make_forecaster
from ...baselines.waypoint import WaypointPolicy
from .. import figures
from ..base.config import RHScenario
from ..base.planner import ModelStore, RHPlanner
from ..base.policy import RHPolicy
from ..base.runner import run_mission
from ..base.synth import forward_eval
from .pareto import pareto_sweep


def _benchmark(module, **kw) -> tuple[xr.Dataset, RHScenario]:
    """The map and scenario of a benchmark test map (``simulator.mapgen.testmaps.bench``):
    the same map ``eval-maps`` writes to ``data/maps/eval/<name>.nc``."""
    tm = module.behaviour_map(**kw)
    return tm.dataset(), RHScenario.from_dict(tm.scenario())


def make_channel_benchmark() -> tuple[xr.Dataset, RHScenario]:
    """Opposing current on the direct path (|y| <= 7.5 km) vs fast eastward channel (10 <= y <= 20 km)."""
    return _benchmark(bench_channel)


def make_storm_barrier_benchmark(delta: float = 0.05) -> tuple[xr.Dataset, RHScenario]:
    """Stationary circular storm at (0, 0), radius 12.5 km; policy detours around it."""
    return _benchmark(bench_storm_barrier, delta=delta)


def make_moving_front_benchmark() -> tuple[xr.Dataset, RHScenario]:
    """North-south storm wall for hours 0..17 that clears at hour 18; policy waits in harbour."""
    return _benchmark(bench_moving_front)


def make_upwind_benchmark() -> tuple[xr.Dataset, RHScenario]:
    """Steady wind dead from the goal (90 deg East); policy must tack outside the 45 deg no-go cone."""
    return _benchmark(bench_upwind)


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
