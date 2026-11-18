"""The whole proposal in one call: data -> MDP -> synthesis -> evaluation -> report.

``run_pipeline`` writes into ``out_dir``:

| file | content |
|---|---|
| model.npz / model_as.npz | estimated P_W and P_CD (main model; lambda_0 = 0 model with supports) |
| plan.npz | V_ret*, pi_ret, R_p, almost-sure region, the mission policy per departure level |
| summary.json | every number in the report |
| missions.csv | one row per simulated mission and controller |
| *.png | figures |
| report.md | the results in prose and tables |
"""

from __future__ import annotations

import csv
import json
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import xarray as xr

from simulator.engine import VESSELS
from simulator.engine.environment import Environment
from . import figures
from .estimate import TransitionModel, estimate
from .evaluate import EvalSetup, evaluate_b, evaluate_c, summarise, test_starts
from .execute import PolicyController, ThresholdController, WaypointController, run_mission
from .scenario import Scenario
from .solve import (Mission, almost_sure_region, forward_eval, goal_cost, simulate_mdp,
                    solve_return, synthesize_all, tradeoff)
from .weather import LEVELS, WeatherSpace, fit_chain, weather_states
from simulator.utils.timeutil import period_mask

P_GRID = (0.8, 0.85, 0.9, 0.93, 0.95, 0.97, 0.99)


def _no_background_damage(cls):
    return type(cls.__name__ + "NoBackground", (cls,), {"damage_base_per_h": 0.0})


def run_pipeline(ds: xr.Dataset, sc: Scenario, out_dir: str | Path, samples: int = 100,
                 as_samples: int | None = None, seed: int = 0, missions_b: int = 60,
                 every_h: int = 24, workers: int = 1, reuse: bool = True,
                 skip_eval: bool = False, log: Callable[[str], None] = print) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    t_all = time.time()
    timings: dict[str, float] = {}
    summary: dict = {"scenario": sc.to_dict(), "notes": []}

    # --- data, cells, weather chain ------------------------------------------------
    env = Environment(ds)
    rs = sc.resolve(env)
    summary["notes"] += rs.notes
    for n in rs.notes:
        log(f"note: {n}")
    mission = Mission.from_scenario(rs)
    space = WeatherSpace(sc.wind_sectors)
    levels = weather_states(env, rs.water, sc.weather, space)      # weather state per hour
    train = period_mask(env.times, sc.train)
    test = period_mask(env.times, sc.test)
    if sc.train == sc.test or (train & test).any():
        summary["notes"].append("train and test periods overlap")
    chain = fit_chain(levels, train, sc.step_hours, space)
    nw = space.n
    occ = chain.occupancy
    names = [space.name(w) for w in range(nw)]

    def per_level(arr: np.ndarray) -> np.ndarray:
        """Occupancy-weighted mean over the wind sectors of each level (axis 0 = w)."""
        out_ = []
        for lv in range(3):
            ws = [w for w in range(nw) if space.level(w) == lv]
            wt = occ[ws] if occ[ws].sum() > 0 else np.ones(len(ws))
            out_.append(np.tensordot(wt / wt.sum(), arr[ws], axes=1))
        return np.array(out_)

    rep = [max((w for w in range(nw) if space.level(w) == lv), key=lambda w: occ[w])
           for lv in range(3)]                                     # most frequent state per level
    log(f"grid {rs.water.shape[1]} x {rs.water.shape[0]} cells of {env.cell_km:g} km, "
        f"{rs.n_cells} water cells; {int(train.sum())} training hours, {int(test.sum())} test hours")
    log(f"weather chain P_W over {nw} states (lag {sc.step_hours} h):\n"
        + np.array2string(chain.P, precision=3, max_line_width=160))
    summary["grid"] = dict(nx=int(rs.water.shape[1]), ny=int(rs.water.shape[0]),
                           cell_km=env.cell_km, water_cells=rs.n_cells,
                           states_per_slice=int(rs.n_cells * 4 * nw * mission.n_k),
                           horizon_steps=mission.horizon)
    summary["chain"] = dict(states=names, P=chain.P.round(4).tolist(),
                            counts=chain.counts.astype(int).tolist(),
                            occupancy=chain.occupancy.round(4).tolist(), lag_h=chain.lag_h,
                            sectors=space.sectors)

    # --- MDP estimation --------------------------------------------------------------
    vessel = VESSELS[sc.vessel]

    def model_for(path: Path, cls, n: int, support: bool) -> TransitionModel:
        if reuse and path.exists():
            m = TransitionModel.load(path)
            if (m.meta.get("n_samples") == n and m.meta.get("seed") == seed
                    and m.n_cells == rs.n_cells and m.meta.get("lambda0") == cls.damage_base_per_h
                    and m.n_w == nw and m.step_hours == sc.step_hours
                    and np.array_equal(m.headings_deg, sc.headings_deg)):
                log(f"reusing {path.name}")
                return m
        log(f"estimating {path.name}: {n} runs per (level, action, damage, cell)")
        m = estimate(env, rs, levels, train, chain, n, seed, cls, collect_support=support, log=log)
        m.save(path)
        return m

    t0 = time.time()
    model = model_for(out / "model.npz", vessel, samples, False)
    timings["estimate"] = time.time() - t0
    summary["estimate"] = model.meta

    # --- synthesis -------------------------------------------------------------------
    t0 = time.time()
    ret, _ = solve_return(model, mission.horizon)
    k0 = int(mission.next_k(0, rs.n_cells)[0, rs.base])
    p_s = sc.synth_p or sc.p
    tie = dict(tie_eps=sc.tie_eps, goal=goal_cost(rs, mission)) if sc.tie_eps > 0 else None
    plans = synthesize_all(model, mission, p_s, k0, ret, min_mission=sc.min_mission, tie=tie)
    for w0, s_ in plans.items():
        log(f"departure {names[w0]}: mu={s_.mu}, Pr(mis)={s_.pr_mis}, Pr(ret)={s_.pr_ret}, "
            f"start={s_.start} {s_.reason}")
    timings["synthesis"] = time.time() - t0
    summary["synthesis"] = {names[w]: dict(
        feasible=s.feasible, start=s.start, reason=s.reason, v_ret_s0=s.v_ret_max,
        v_ret_depart=s.v_ret_depart, mu=None if s.mu is None else (str(s.mu) if np.isinf(s.mu) else s.mu),
        pr_mis=s.pr_mis, pr_ret=s.pr_ret, pr_mis_unconstrained=s.mis_max, share=float(occ[w]))
        for w, s in plans.items()}
    summary["synth_p"] = p_s

    t0 = time.time()
    tr = tradeoff(model, mission, P_GRID, k0, ret)                 # [p, w0]
    tr_lv = per_level(tr.T).T                                      # [p, level]
    curve = [(p, lv, float(tr_lv[i, lv])) for i, p in enumerate(P_GRID) for lv in range(3)]
    timings["tradeoff"] = time.time() - t0
    summary["tradeoff"] = [dict(p=p, w0=LEVELS[lv], pr_mis=round(v, 4)) for p, lv, v in curve]

    Rp = ret.V_ret[0] >= sc.p
    as_cls = _no_background_damage(vessel)
    t0 = time.time()
    model_as = model_for(out / "model_as.npz", as_cls, as_samples or max(10, samples // 2), True)
    AS = almost_sure_region(model_as, mission.horizon)
    ret_as, _ = solve_return(model_as, mission.horizon)
    Rp_as = ret_as.V_ret[0] >= sc.p
    timings["almost_sure"] = time.time() - t0
    summary["regions"] = dict(
        Rp_share=float(Rp.mean()), Rp_share_lambda0_zero=float(Rp_as.mean()),
        AS_share=float(AS.mean()), AS_subset_of_Rp_lambda0_zero=bool((~AS | Rp_as).all()),
        per_level={LEVELS[lv]: dict(Rp_d0=float(per_level(Rp[:, 0].astype(float))[lv].mean()),
                                    AS_d0=float(per_level(AS[:, 0].astype(float))[lv].mean()))
                   for lv in range(3)})
    log(f"R_p covers {Rp.mean():.1%} of (w, d, c) at t = 0; almost-sure region (lambda_0 = 0) "
        f"{AS.mean():.1%}")

    save = dict(V_ret=ret.V_ret.astype(np.float32), pi_ret=ret.pi_ret, Rp=Rp, AS=AS,
                levels=levels, cells=rs.cells, base=rs.base)
    for w0, s in plans.items():
        if s.solution is not None:
            save[f"policy_w{w0}"] = s.solution.policy
    np.savez_compressed(out / "plan.npz", **save)

    # --- evaluation (a): inside the MDP --------------------------------------------------
    rng = np.random.default_rng(seed + 1)
    summary["mdp_check"] = {}
    for w0, s in plans.items():
        if s.solution is not None:
            sim = simulate_mdp(model, s.solution, w0, k0, 5000, rng)
            summary["mdp_check"][names[w0]] = dict(predicted_mis=s.pr_mis, predicted_ret=s.pr_ret,
                                                    simulated=sim, n=5000,
                                                    exact=forward_eval(model, s.solution, w0, k0))
            log(f"(a) in the MDP, departure {names[w0]}: predicted mis {s.pr_mis:.3f} ret "
                f"{s.pr_ret:.3f}; simulated mis {sim['mission']:.3f} ret {sim['home']:.3f}")

    # --- figures that do not need the simulator ---------------------------------------------
    figures.value_maps(env, rs, per_level(ret.V_ret[0]), sc.p, out / "value_maps.png")
    figures.region_compare(env, rs, Rp_as[rep], AS[rep], sc.p, out / "regions.png")
    figures.tradeoff(curve, out / "tradeoff.png")
    if plans[rep[0]].solution is not None:
        t_show = max(0, mission.windows[0][0]) if mission.windows else 0
        figures.policy_map(env, rs, plans[rep[0]].solution.policy[:, :, rep], model.headings_deg,
                           t_show, 0, out / "policy.png",
                           f"Mission policy (departure {names[rep[0]]}) at step {t_show} "
                           f"({t_show * sc.step_hours} h), before checkpoint 1"
                           + ("; rows: most frequent wind sector per level" if nw > 3 else ""))

    # --- evaluation (b), (c) ------------------------------------------------------------
    rows: list[dict] = []
    if not skip_eval:
        controllers = [PolicyController(plans, ret.V_ret, model.headings_deg, sc.p),
                       WaypointController(), ThresholdController()]
        setup = EvalSetup(ds, env, rs, mission, levels, train, chain, controllers)
        t0 = time.time()
        log(f"(b) {missions_b} missions with weather from the fitted chain")
        rows += evaluate_b(setup, missions_b, workers, log)
        timings["eval_b"] = time.time() - t0
        t0 = time.time()
        starts = test_starts(env, test, mission.horizon * sc.step_hours, every_h)
        log(f"(c) {len(starts)} missions on held-out weather (one start every {every_h} h)")
        if not starts:
            summary["notes"].append("test period shorter than one mission: level (c) skipped")
        rows += evaluate_c(setup, test, every_h, workers, log)
        timings["eval_c"] = time.time() - t0
        summary["evaluation"] = summarise(rows)
        with open(out / "missions.csv", "w", newline="") as f:
            if rows:
                wr = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                wr.writeheader()
                wr.writerows(rows)
        # example tracks
        h0 = starts[0] if starts else 0
        ex = [run_mission(env, rs, mission, c, levels, env.times[h0], seed=1, keep_track=True)
              for c in controllers]
        figures.tracks(env, rs, ex, out / "tracks.png", f"Example mission from {str(env.times[h0])[:16]}")
        summary["example_log"] = [(round(t, 1), m) for t, m in ex[0].log]

    timings["total"] = time.time() - t_all
    summary["timings_s"] = {k: round(v, 1) for k, v in timings.items()}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=_json))
    (out / "report.md").write_text(report(summary, env))
    log(f"done in {timings['total']:.0f} s; results in {out}")
    return summary


def _json(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, tuple):
        return list(o)
    return str(o)


def _pct(x) -> str:
    return "–" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{100 * x:.1f}%"


def report(s: dict, env: Environment) -> str:
    sc = s["scenario"]
    g = s["grid"]
    L = [f"# Planner results", "",
         f"Map: {g['nx']} x {g['ny']} cells of {g['cell_km']:g} km, {g['water_cells']} water cells; "
         f"{g['states_per_slice']:,} product states per time slice, H = {g['horizon_steps']} steps "
         f"of {sc['step_hours']} h. Data: {env.attribution}.", ""]
    if s["notes"]:
        L += ["Notes:", ""] + [f"- {n}" for n in s["notes"]] + [""]
    c = s["chain"]
    L += ["## Weather chain", "", "| from \\ to | " + " | ".join(LEVELS) + " | share of hours |",
          "|---|---|---|---|---|"]
    for w in range(3):
        L.append(f"| {LEVELS[w]} | " + " | ".join(f"{v:.3f}" for v in c["P"][w])
                 + f" | {_pct(c['occupancy'][w])} |")
    L += ["", f"Lag {c['lag_h']} h, fitted on the training period {sc['train']}.", ""]
    L += ["## Feasibility and synthesis", "",
          f"Constraint Pr(return) >= {s['synth_p']} (target p = {sc['p']}).", "",
          "| departure | V_ret(s0) | best V_ret on departure | mu | Pr(mission) | Pr(return) | "
          "Pr(mission) without constraint | planner |", "|---|---|---|---|---|---|---|---|"]
    for w, r in s["synthesis"].items():
        mu = r["mu"] if r["mu"] is not None else "–"
        mu = f"{mu:.3g}" if isinstance(mu, float) else mu
        L.append(f"| {w} | {r['v_ret_s0']:.4f} | {r['v_ret_depart']:.4f} | {mu} | {_pct(r['pr_mis'])} "
                 f"| {_pct(r['pr_ret'])} | {_pct(r['pr_mis_unconstrained'])} | "
                 f"{'departs' if r['start'] else 'refuses: ' + r['reason']} |")
    L += ["", "V_ret(s0) is 1 whenever the drone may dock at departure, so the proposal's feasibility "
          "test only bites through the mission: the planner refuses to start when no mission can "
          "succeed under the return constraint.", "",
          "![value maps](value_maps.png)", "", "## Trade-off", "", "![trade-off](tradeoff.png)", "",
          "| p | " + " | ".join(LEVELS) + " |", "|---|---|---|---|"]
    for p in sorted({r["p"] for r in s["tradeoff"]}):
        vals = {r["w0"]: r["pr_mis"] for r in s["tradeoff"] if r["p"] == p}
        L.append(f"| {p} | " + " | ".join(_pct(vals.get(w)) for w in LEVELS) + " |")
    rg = s["regions"]
    L += ["", "## Recoverable region vs almost-sure region", "",
          f"R_p covers {_pct(rg['Rp_share'])} of the (weather, damage, cell) states at t = 0 "
          f"({_pct(rg['Rp_share_lambda0_zero'])} with lambda_0 = 0). The almost-sure return region "
          f"of the lambda_0 = 0 model covers {_pct(rg['AS_share'])}; it is contained in that model's "
          f"R_p: {rg['AS_subset_of_Rp_lambda0_zero']}.", "", "![regions](regions.png)", ""]
    if "policy" in s.get("figures", ["policy"]):
        L += ["## Policy", "", "![policy](policy.png)", ""]
    L += ["## Evaluation", "", "(a) Inside the MDP (5000 runs): the simulated rates must match the "
          "computed probabilities.", "", "| departure | predicted mission | simulated | predicted return | simulated |",
          "|---|---|---|---|---|"]
    for w, r in s.get("mdp_check", {}).items():
        L.append(f"| {w} | {_pct(r['predicted_mis'])} | {_pct(r['simulated']['mission'])} | "
                 f"{_pct(r['predicted_ret'])} | {_pct(r['simulated']['home'])} |")
    if "evaluation" in s:
        L += ["", "(b) continuous simulator, weather from the fitted chain; (c) continuous simulator, "
              "held-out real weather (95% intervals: Wilson for b, whole-week bootstrap for c).", "",
              "| level | controller | n | mission | 95% CI | returned | 95% CI | lost | timeout | refused | MDP predicted mission / return |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in s["evaluation"]:
            ci = lambda t: f"{_pct(t[0])}–{_pct(t[1])}"  # noqa: E731
            pred = (f"{_pct(r['pred_mission'])} / {_pct(r['pred_returned'])}"
                    if "pred_mission" in r else "")
            L.append(f"| {r['level']} | {r['controller']} | {r['n']} | {_pct(r['mission'])} | "
                     f"{ci(r['mission_ci'])} | {_pct(r['returned'])} | {ci(r['returned_ci'])} | "
                     f"{_pct(r['lost'])} | {_pct(r['timeout'])} | {_pct(r['refused'])} | {pred} |")
        L += ["", "![tracks](tracks.png)", ""]
        if s.get("example_log"):
            L += ["Monitor log of the MDP policy in the example mission:", "", "```"]
            L += [f"{t:7.1f} h  {m}" for t, m in s["example_log"][:30]] + ["```", ""]
    L += ["## Timings", "", ", ".join(f"{k}: {v} s" for k, v in s["timings_s"].items()), ""]
    return "\n".join(L)
