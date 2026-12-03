"""The updated proposal end to end: forecasts -> daily window MDPs -> synthesis
-> missions at evaluation levels a, b, c -> metrics, figures and a report.

``run_rh_pipeline`` writes into ``out_dir``:

| file | content |
|---|---|
| models/<forecast>_<hash>/<issue>.npz | the window MDP per issue time (reused) |
| missions.csv | one row per mission, level and controller |
| windows.csv | one row per planning window of the policy |
| summary.json | every number of the report |
| report.md | the results |
| value_maps.png, regions.png, policy.png, tracks.png, tradeoff.png | figures |
"""

from __future__ import annotations

import csv
import json
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import xarray as xr

from simulator.engine.environment import Environment
from simulator.utils.jsonio import to_json
from simulator.utils.parallel import pmap, shared
from simulator.utils.stats import by_level_and_controller, lost_reasons, start_weeks, week_bootstrap, wilson
from simulator.utils.timeutil import period_mask
from . import figures
from .abstraction import build_window
from .config import RHScenario
from .forecast import forecast_truth, make_forecaster
from .runner import (ModelStore, NaiveController, RHPlanner, RHPolicyController,
                     ThresholdController, WaypointController, run_mission, run_mission_mdp)
from .external import GWeatherRoutingController
from .opencpn import OpenCPNController
from .routing import IsochroneController, LineFollowingController
from .brue import BRUEController
from .synth import almost_sure_safe, forward_eval

CONTROLLERS = {"rh-policy": RHPolicyController, "waypoint": WaypointController,
               "threshold": ThresholdController, "naive": NaiveController,
               "isochrone": IsochroneController, "line-following": LineFollowingController,
               "gweatherrouting": GWeatherRoutingController, "opencpn": OpenCPNController,
               "brue": BRUEController}
#: the controllers ``run_rh_pipeline`` and ``sailor-rhplan run`` use by default. The
#: third-party routers are opt-in: ``gweatherrouting`` needs an optional package and is
#: ~30x slower per route than ``isochrone``; ``opencpn`` needs an OpenCPN install
#: and launches it once per route. ``brue`` (online MCTS on the window MDP) is opt-in too
DEFAULT_CONTROLLERS = ("rh-policy", "waypoint", "threshold", "naive", "isochrone", "line-following")


def check_controllers(controllers) -> None:
    """Fail before any work on an unknown controller name, or on a third-party
    router whose package or program is missing (with the setup hint)."""
    unknown = [c for c in controllers if c not in CONTROLLERS]
    if unknown:
        raise ValueError(f"unknown controller(s) {unknown}; known: {', '.join(CONTROLLERS)}")
    if "gweatherrouting" in controllers:
        from .external import _require
        _require()
    if "opencpn" in controllers:
        from .opencpn import SETUP_HINT, OpenCPN, find_opencpn
        exe = find_opencpn()
        if exe is None:
            raise RuntimeError(SETUP_HINT)
        OpenCPN(exe)                          # raises if the profile is not set up


def store_damage_levels(sc: RHScenario) -> int:
    from simulator.engine import VESSELS
    from .abstraction import n_damage_levels
    return n_damage_levels(VESSELS[sc.vessel])


def mission_starts(env: Environment, sc: RHScenario, max_missions: int | None = None) -> list[int]:
    """Start hours in the test period with the mission and its last forecast
    window inside the map."""
    test = period_mask(env.times, sc.test)
    idx = np.flatnonzero(test)
    if idx.size == 0:
        return []
    need = int(sc.max_days * 24 + sc.window_days * 24 + sc.step_hours)
    last = env.times.size - 1
    starts = [h for h in range(int(idx[0]), int(idx[-1]) + 1, sc.start_every_h) if h + need <= last]
    if max_missions and len(starts) > max_missions:
        pick = np.unique(np.linspace(0, len(starts) - 1, max_missions).round().astype(int))
        starts = [starts[i] for i in pick]
    return starts


def issue_times(env: Environment, sc: RHScenario, starts: list[int]) -> list:
    hours = sorted({h + j * sc.replan_hours for h in starts
                    for j in range(int(np.ceil(sc.max_days * 24 / sc.replan_hours)))})
    return [env.times[h] for h in hours]


# --- workers -----------------------------------------------------------------------------
def _build(when) -> float:
    st = shared["store"]
    t = time.time()
    st.get(when)
    return time.time() - t


def mission_tasks(levels: str, starts: list[int], controllers, mdp_runs: int) -> list[tuple]:
    """One task per mission: (level, start index, start hour, part), where part is
    the run number at level a and the controller name at levels b and c. Small
    tasks keep every worker busy (one level-a start alone is ``mdp_runs`` missions)."""
    tasks = []
    for lv in levels:
        for i, h in enumerate(starts):
            parts = range(mdp_runs) if lv == "a" else controllers
            tasks.extend((lv, i, h, p) for p in parts)
    return tasks


def _missions(task: tuple[str, int, int, int | str]) -> list[dict]:
    level, i, h, part = task
    g = shared
    sc, rs = g["sc"], g["rs"]
    if level == "a":
        r = int(part)
        res = run_mission_mdp(rs, sc, g["store"], g["planner"], g["env"].times[h],
                              seed=1000 * i + r)
        return [dict(res.as_row(), level="a", run=i, rep=r, _windows=res.windows)]
    env = g["env"] if level == "c" else g["env_b"]
    name = part
    ctl = CONTROLLERS[name]() if name != "rh-policy" else RHPolicyController(seed=i)
    res = run_mission(env, rs, sc, ctl, g["store"], g["planner"], g["env"].times[h], seed=i,
                      keep_track=(i == g["track_run"]))
    row = dict(res.as_row(), level=level, run=i, rep=0, _windows=res.windows)
    if res.track is not None:
        row["_track"] = res.track
    return [row]


# --- metrics -------------------------------------------------------------------------------
def summarise(rows: list[dict]) -> list[dict]:
    """Per level and controller: success, loss and abort rates with 95 %
    intervals (Wilson at level a; resampling whole start weeks at b and c,
    since missions through the same storm are correlated), mission time, and
    the loss probability the planner predicted."""
    out = []
    for level, ctl, rr in by_level_and_controller(rows):
        n = len(rr)
        succ = np.array([r["success"] for r in rr], float)
        lost = np.array([r["outcome"] == "lost" for r in rr], float)
        row = dict(level=level, controller=ctl, n=n, success=succ.mean(), lost=lost.mean(),
                   aborted=np.mean([r["outcome"] == "aborted" for r in rr]),
                   timeout=np.mean([r["outcome"] == "timeout" for r in rr]))
        if level == "a":
            row["success_ci"] = wilson(int(succ.sum()), n)
            row["lost_ci"] = wilson(int(lost.sum()), n)
        else:
            weeks = start_weeks(rr)
            row["success_ci"] = week_bootstrap(succ, weeks)
            row["lost_ci"] = week_bootstrap(lost, weeks)
        hrs = np.array([r["hours"] for r in rr if r["success"]], float)
        row["hours_median"] = float(np.median(hrs)) if hrs.size else None
        row["hours_mean"] = float(hrs.mean()) if hrs.size else None
        pred = [r["pred_lost_exec_sum"] for r in rr if r["pred_lost_exec_sum"] is not None]
        if pred:
            row["pred_lost"] = float(np.mean(pred))
            row["windows_mean"] = float(np.mean([r["windows"] for r in rr]))
            row["monitor_steps_mean"] = float(np.mean([r["monitor_steps"] for r in rr]))
        row["lost_reasons"] = lost_reasons(rr)
        out.append(row)
    return out


# --- the pipeline ------------------------------------------------------------------------------
def run_rh_pipeline(ds: xr.Dataset, sc: RHScenario, out_dir: str | Path, workers: int = 1,
                    levels: str = "abc", controllers=DEFAULT_CONTROLLERS,
                    deltas: tuple[float, ...] = (), mdp_runs: int = 20,
                    max_missions: int | None = None, device: str = "numpy",
                    log: Callable[[str], None] = print) -> dict:
    sc.check()
    check_controllers(controllers)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    t_all = time.time()
    timings: dict[str, float] = {}
    env = Environment(ds)
    rs = sc.resolve(env)
    for n in rs.notes:
        log(f"note: {n}")
    if sc.start_every_h % sc.replan_hours:
        raise ValueError("start_every_h must be a multiple of replan_hours (shared forecasts)")
    fc = make_forecaster(ds, sc.forecast)
    store = ModelStore(fc, rs, sc, cache_dir=out / "models", log=None, device=device)
    planner = RHPlanner(store, rs, sc, env.cell_km)
    starts = mission_starts(env, sc, max_missions)
    if not starts:
        raise ValueError("no mission fits into the test period and the map (check test, "
                         "max_days and window_days)")
    issues = issue_times(env, sc, starts)
    m = len(rs.checkpoint_cells)
    log(f"{rs.water.shape[1]} x {rs.water.shape[0]} cells of {env.cell_km:g} km, {rs.n_cells} "
        f"water cells, {m} checkpoints; {len(starts)} missions, {len(issues)} forecasts "
        f"({fc.kind}); window {sc.window_steps} steps ({_schedule(sc)}), "
        f"replan every {sc.replan_hours} h")
    summary: dict = dict(scenario=sc.to_dict(), notes=list(rs.notes),
                         grid=dict(nx=int(rs.water.shape[1]), ny=int(rs.water.shape[0]),
                                   cell_km=env.cell_km, water_cells=rs.n_cells),
                         product_states_per_step=int(rs.n_cells * planner.prog.n_k
                                                     * store_damage_levels(sc)),
                         starts=[str(env.times[h])[:16] for h in starts])

    # --- window MDPs, one per forecast ----------------------------------------------------
    t0 = time.time()
    shared.update(store=store)
    # on a GPU the models are built in this process (one device context, no fork)
    # with reachable_only or coarsen the models depend on the drone's cell: built during the missions
    secs = [0.0] if sc.per_cell_models else pmap(
        _build, issues, 1 if device != "numpy" else workers, log, f"window MDPs ({device})")
    timings["models"] = time.time() - t0
    summary["model_build_s"] = dict(mean=float(np.mean(secs)), max=float(np.max(secs)),
                                    n=len(secs), device=device)
    log(f"window MDPs: {len(issues)} in {timings['models']:.0f} s "
        f"(≈{np.mean(secs):.1f} s each when built)")

    # --- one window in detail (figures, checks) -----------------------------------------------
    t0 = time.time()
    first = env.times[starts[0]]
    fc_first = store.forecast(first)
    model0 = build_window(fc_first, rs, sc, with_zero=True, device=device)
    s0 = (planner.prog.start_k, 0, rs.base)
    from .synth import synthesize
    plan0 = synthesize(model0, planner.prog, s0, sc.plan_delta, sc.time_discount,
                       exec_steps=sc.replan_steps)
    fe = forward_eval(model0, planner.prog, plan0)
    AS = almost_sure_safe(model0)
    R = plan0.V_safe >= 1 - sc.plan_delta
    summary["first_window"] = dict(
        issue=str(first)[:16], mu=plan0.mu, aborted=plan0.aborted, pr_mis=plan0.pr_mis,
        pr_lost=plan0.pr_lost, value=plan0.value, forward_mis=fe["mission"],
        forward_lost=fe["lost"], v_safe_s0=float(plan0.V_safe[0, 0, rs.base]),
        R_delta_share=[float(R[0, d].mean()) for d in range(R.shape[1])],
        almost_sure_share=[float(AS[0, d].mean()) for d in range(AS.shape[1])],
        R_delta_minus_AS=[float((R[0, d] & ~AS[0, d]).mean()) for d in range(R.shape[1])],
        unconstrained=plan0.info)
    figures.value_maps(out / "value_maps.png", env, rs, plan0.V_safe[0], sc.plan_delta, first)
    figures.regions(out / "regions.png", env, rs, R[0], AS[0], first)
    figures.policy(out / "policy.png", env, rs, sc, plan0, planner.prog, first)
    timings["first_window"] = time.time() - t0

    # --- missions -----------------------------------------------------------------------------
    t0 = time.time()
    env_b = None
    if "b" in levels:
        lattice = [env.times[0] + np.timedelta64(int(h), "h") for h in
                   range(starts[0], starts[-1] + int(sc.max_days * 24) + sc.replan_hours,
                         sc.replan_hours)]
        env_b_ds = forecast_truth(fc, lattice, sc.replan_hours)
        env_b = Environment(env_b_ds)
    shared.update(sc=sc, rs=rs, env=env, env_b=env_b, planner=planner, store=store,
              controllers=list(controllers), mdp_runs=mdp_runs, track_run=0)
    tasks = mission_tasks(levels, starts, list(controllers), mdp_runs)
    rows = [r for rs_ in pmap(_missions, tasks, workers, log, "missions") for r in rs_]
    timings["missions"] = time.time() - t0
    tracks = {}
    for r in rows:
        tr = r.pop("_track", None)
        if tr is not None and r["level"] == "c":
            tracks[r["controller"]] = tr
    windows = []
    for r in rows:
        for w in r.pop("_windows"):
            windows.append(dict(w, level=r["level"], run=r["run"], rep=r["rep"]))
    rows.sort(key=lambda r: (r["level"], r["run"], r["rep"], r["controller"]))
    summary["metrics"] = summarise(rows)

    # --- trade-off over delta -------------------------------------------------------------------
    t0 = time.time()
    trade = []
    for dl in deltas:
        sc_d = sc.replace(delta=float(dl), synth_delta=None)
        planner_d = RHPlanner(store, rs, sc_d, env.cell_km)
        shared.update(sc=sc_d, planner=planner_d, controllers=["rh-policy"], track_run=-1)
        lv = "c" if "c" in levels else "a"
        rr = [r for x in pmap(_missions, mission_tasks(lv, starts, ["rh-policy"], mdp_runs),
                              workers, log, f"delta {dl}") for r in x]
        for r in rr:
            r.pop("_windows", None)
        s = summarise(rr)[0]
        trade.append(dict(delta=float(dl), level=lv, **{k: s[k] for k in
                                                         ("n", "success", "lost", "aborted",
                                                          "hours_median", "success_ci",
                                                          "lost_ci", "pred_lost")
                                                         if k in s}))
    shared.update(sc=sc, planner=planner)
    summary["tradeoff"] = trade
    timings["tradeoff"] = time.time() - t0

    # --- outputs ---------------------------------------------------------------------------------
    figures.tracks(out / "tracks.png", env, rs, sc, tracks, str(env.times[starts[0]])[:16])
    if trade:
        figures.tradeoff(out / "tradeoff.png", trade)
    cols = list(rows[0].keys())
    with open(out / "missions.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    if windows:
        with open(out / "windows.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(windows[0].keys()))
            w.writeheader()
            w.writerows(windows)
    timings["total"] = time.time() - t_all
    summary["timings_s"] = {k: round(v, 1) for k, v in timings.items()}
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=to_json), encoding="utf-8")
    (out / "report.md").write_text(_report(summary, sc, ds), encoding="utf-8")
    log(f"done in {timings['total']:.0f} s -> {out}")
    for s in summary["metrics"]:
        log(f"  level {s['level']} {s['controller']:>10}: success {s['success']:.2f}, "
            f"lost {s['lost']:.2f}, aborted {s['aborted']:.2f} (n={s['n']})")
    return summary


def _num(x, fmt: str) -> str:
    return "–" if x is None else format(x, fmt)


def _schedule(sc: RHScenario) -> str:
    """The window's steps, e.g. '8 x 3 h, 4 x 6 h, 2 x 12 h'."""
    out, sched = [], list(sc.step_schedule)
    while sched:
        n = next((i for i, h in enumerate(sched) if h != sched[0]), len(sched))
        out.append(f"{n} x {sched[0]} h")
        sched = sched[n:]
    return ", ".join(out)


def _pct(x) -> str:
    return "–" if x is None else f"{100 * x:.1f} %"


def _ci(ci) -> str:
    return "–" if ci is None or not np.all(np.isfinite(ci)) else f"{100 * ci[0]:.0f}–{100 * ci[1]:.0f} %"


def _report(s: dict, sc: RHScenario, ds: xr.Dataset) -> str:
    fw = s["first_window"]
    L = [f"# Receding-horizon planner: {sc.name or 'scenario'}", "",
         f"Map: {ds.attrs.get('title', '')}; {s['grid']['nx']} × {s['grid']['ny']} cells of "
         f"{s['grid']['cell_km']:g} km, {s['grid']['water_cells']} water cells. "
         f"{len(sc.checkpoints)} checkpoints, δ = {sc.delta} "
         f"(synthesis δ = {sc.plan_delta}, budget {sc.budget}), forecast {sc.forecast.kind}, "
         f"window {sc.window_days:g} days ({_schedule(sc)}), replanning every "
         f"{sc.replan_hours} h, at most {sc.max_days:g} days, {sc.n_headings} headings + wait, "
         f"{sc.method}.", ""]
    if s["notes"]:
        L += ["Notes: " + "; ".join(s["notes"]), ""]
    L += ["## First window", "",
          f"Issue {fw['issue']}: V_safe(s0) = {fw['v_safe_s0']:.4f}, "
          f"{'aborted' if fw['aborted'] else 'μ = ' + _num(fw['mu'], '.3g')}, "
          f"Pr(mission in window) = {fw['pr_mis']:.3f}, Pr(lost in window) = {fw['pr_lost']:.4f} "
          f"(forward check {fw['forward_mis']:.3f} / {fw['forward_lost']:.4f}). Without the bound "
          f"(μ = 0): Pr(mission) = {fw['unconstrained'].get('mis_unconstrained', float('nan')):.3f}, "
          f"Pr(lost) = {fw['unconstrained'].get('lost_unconstrained', float('nan')):.4f}.", "",
          "| damage level | R_δ share | almost-sure share (λ0 = 0) | R_δ \\ AS |", "|---|---|---|---|"]
    for d, (r, a, x) in enumerate(zip(fw["R_delta_share"], fw["almost_sure_share"],
                                      fw["R_delta_minus_AS"])):
        L.append(f"| {d} | {_pct(r)} | {_pct(a)} | {_pct(x)} |")
    L += ["", "![V_safe](value_maps.png)", "", "![regions](regions.png)", "",
          "![policy](policy.png)", "", "## Missions", "",
          "Level a: inside the window MDPs; b: simulator with the forecast as the true weather "
          "(abstraction error); c: simulator with the recorded weather (adds the forecast error). "
          "Predicted loss: the sum over executed days of the planned loss probability of that day.",
          "", "| level | controller | n | success | 95 % CI | lost | 95 % CI | predicted lost | "
          "aborted | timeout | median hours | monitor steps |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for m in s["metrics"]:
        L.append(f"| {m['level']} | {m['controller']} | {m['n']} | {_pct(m['success'])} | "
                 f"{_ci(m['success_ci'])} | {_pct(m['lost'])} | {_ci(m['lost_ci'])} | "
                 f"{_pct(m.get('pred_lost'))} | {_pct(m['aborted'])} | {_pct(m['timeout'])} | "
                 f"{_num(m['hours_median'], '.0f')} | "
                 f"{_num(m.get('monitor_steps_mean'), '.1f')} |")
    lost_r = {f"{m['level']}/{m['controller']}": m["lost_reasons"] for m in s["metrics"]
              if m["lost_reasons"]}
    if lost_r:
        L += ["", "Loss reasons: " + "; ".join(f"{k}: {v}" for k, v in lost_r.items())]
    L += ["", "![tracks](tracks.png)", ""]
    if s["tradeoff"]:
        L += ["## Trade-off over δ", "", "| δ | level | success | lost | 95 % CI | predicted lost "
              "| aborted | median hours |", "|---|---|---|---|---|---|---|---|"]
        for t in s["tradeoff"]:
            L.append(f"| {t['delta']} | {t['level']} | {_pct(t['success'])} | {_pct(t['lost'])} | "
                     f"{_ci(t['lost_ci'])} | {_pct(t.get('pred_lost'))} | {_pct(t['aborted'])} | "
                     f"{_num(t['hours_median'], '.0f')} |")
        L += ["", "![trade-off](tradeoff.png)", ""]
    L += ["## Cost", "", f"Window MDP build: {s['model_build_s']['mean']:.1f} s on average "
          f"({s['model_build_s']['n']} forecasts). Timings (s): "
          + ", ".join(f"{k} {v}" for k, v in s["timings_s"].items()), "",
          "Weather: Open-Meteo (CC BY 4.0) where the map was built from it; "
          f"{ds.attrs.get('attribution', '')}"]
    return "\n".join(L) + "\n"
