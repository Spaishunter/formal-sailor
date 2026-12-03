"""``sailor-rhplan``: the receding-horizon planner of the updated proposal.

    sailor-rhplan plan data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --issue 2025-10-03
    sailor-rhplan run  data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --out data/results/rh_synthetic --workers 6
"""

from __future__ import annotations

import argparse
import sys
import time

import numpy as np

DEVICE_HELP = ("rollouts for the window MDPs: numpy (CPU), or a PyTorch device: auto, cuda, xpu, mps, "
               "cpu (default: auto if PyTorch and a GPU are present, else numpy)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sailor-rhplan", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="build and solve one window; print the numbers")
    p.add_argument("map")
    p.add_argument("--scenario", required=True)
    p.add_argument("--issue", required=True, help="issue time, ISO (a time step of the map)")
    p.add_argument("--delta", type=float, default=None)
    p.add_argument("--lp", action="store_true", help="also solve the exact LP")
    p.add_argument("--device", default=None, help=DEVICE_HELP)
    p.add_argument("--coarsen", action="store_true",
                   help="coarse states after the executed part (scenario key coarsen)")

    r = sub.add_parser("run", help="missions at levels a, b, c; metrics, figures, report")
    r.add_argument("map")
    r.add_argument("--scenario", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--workers", type=int, default=1)
    r.add_argument("--levels", default="abc", help="subset of 'abc'")
    r.add_argument("--controllers", default="rh-policy,waypoint,threshold,naive,isochrone,line-following",
                   help="comma-separated, from: rh-policy, waypoint, threshold, naive, isochrone, "
                        "line-following, gweatherrouting (GWeatherRouting's router; needs "
                        "pip install -e \".[routing]\"), opencpn (OpenCPN's Weather Routing plugin; "
                        "needs OPENCPN_HOME and OPENCPN_PROFILE). Default: all but the two third-party "
                        "routers; asking for one that is not set up stops before any work")
    r.add_argument("--deltas", default="", help="comma-separated delta values for the trade-off")
    r.add_argument("--mdp-runs", type=int, default=20, help="level a runs per start time")
    r.add_argument("--max-missions", type=int, default=None, help="evenly thin the start times")
    r.add_argument("--device", default=None, help=DEVICE_HELP)
    r.add_argument("--coarsen", action="store_true",
                   help="coarse states after the executed part (scenario key coarsen)")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        from .pipeline import check_controllers
        controllers = tuple(c.strip() for c in a.controllers.split(",") if c.strip())
        try:
            check_controllers(controllers)
        except (ValueError, ImportError, RuntimeError) as e:
            ap.error(str(e))
    from simulator.utils.device import default_device
    device = a.device or default_device()
    print(f"window MDP rollouts on: {device}")

    from simulator.utils.maps import load_map
    from .config import RHScenario
    ds = load_map(a.map)
    sc = RHScenario.load(a.scenario)
    if a.coarsen:
        sc = sc.replace(coarsen=True)

    if a.cmd == "plan":
        from simulator.engine.environment import Environment
        from .forecast import make_forecaster
        from .runner import ModelStore, RHPlanner
        from .synth import almost_sure_safe, forward_eval, solve_lp
        env = Environment(ds)
        rs = sc.resolve(env)
        for n in rs.notes:
            print(f"note: {n}")
        store = ModelStore(make_forecaster(ds, sc.forecast), rs, sc, with_zero=True, device=device)
        pl = RHPlanner(store, rs, sc, env.cell_km)
        when = np.datetime64(a.issue, "ns")
        t = time.time()
        model = store.get(when, rs.base)
        mt = model.meta
        print(f"window MDP: {model.horizon} steps, {rs.n_cells} cells, {mt['rollouts']:,} rollouts "
              f"({mt['rollouts'] / mt['rollouts_full']:.0%} of the full model), "
              f"built in {time.time() - t:.1f} s")
        if mt.get("coarse_after_steps") is not None:
            print(f"coarse from step {mt['coarse_after_steps']}: states per step {mt['groups']}")
        delta = a.delta or sc.plan_delta
        s0 = (pl.prog.start_k, 0, rs.base)
        t = time.time()
        plan = pl.plan(when, s0, delta)
        print(f"synthesis ({time.time() - t:.2f} s): V_safe(s0) = {plan.V_safe[0, 0, rs.base]:.4f}, "
              + (f"ABORT ({plan.reason})" if plan.aborted else
                 f"mu = {plan.mu:.4g}, Pr(mission in window) = {plan.pr_mis:.4f}, "
                 f"Pr(lost in window) = {plan.pr_lost:.5f} (delta {delta}), J = {plan.value:.4f}, "
                 f"Pr(lost) first {sc.replan_hours} h = {plan.pr_lost_exec:.5f}"))
        fe = forward_eval(model, pl.prog, plan)
        print(f"forward check: Pr(mission) = {fe['mission']:.4f}, Pr(lost) = {fe['lost']:.5f}")
        AS = almost_sure_safe(model)
        R = plan.V_safe[0] >= 1 - delta
        print("R_delta share per damage level:", np.round(R.mean(axis=1), 3).tolist(),
              "almost-sure (lambda0=0):", np.round(AS[0].mean(axis=1), 3).tolist())
        if a.lp:
            t = time.time()
            lp = solve_lp(model, pl.prog, s0, delta, sc.time_discount, shield=True)
            print(f"LP ({time.time() - t:.1f} s, {lp.info.get('lp_vars', 0):,} variables): "
                  f"J = {lp.value:.4f} (Lagrangian {plan.value:.4f}), Pr(mission) = {lp.pr_mis:.4f}, "
                  f"Pr(lost) = {lp.pr_lost:.5f}")
        return 0

    from .pipeline import run_rh_pipeline
    deltas = tuple(float(x) for x in a.deltas.split(",") if x.strip())
    run_rh_pipeline(ds, sc, a.out, workers=a.workers, levels=a.levels,
                    controllers=controllers,
                    deltas=deltas, mdp_runs=a.mdp_runs, max_missions=a.max_missions,
                    device=device)
    return 0


if __name__ == "__main__":
    sys.exit(main())
