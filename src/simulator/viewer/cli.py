"""``sailor-sim``: run the simulator on a map, interactively or headless."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..engine import VESSELS, Environment, Simulation
from ..mapgen.synthetic import synthetic_map
from .policies import RunOptions, find_source, sources


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("map", nargs="?", help="map dataset (.nc) built with sailor-map")
    p.add_argument("--synthetic", action="store_true",
                   help="use a small made-up map instead (no file needed)")
    p.add_argument("--vessel", choices=sorted(VESSELS), default="saildrone")
    p.add_argument("--x", type=float, default=0.0, help="start x, km east of the centre")
    p.add_argument("--y", type=float, default=0.0, help="start y, km north of the centre")
    p.add_argument("--heading", type=float, default=0.0, help="initial heading (deg)")
    p.add_argument("--start", help="start time (ISO, UTC); default: first time step")
    p.add_argument("--dt", type=float, default=60.0, help="time step (s), default 60")
    p.add_argument("--seed", type=int, default=None, help="random seed for damage")


def _make_sim(args) -> Simulation:
    if args.synthetic:
        ds = synthetic_map()
    elif args.map:
        from ..utils.maps import load_map
        ds = load_map(args.map)
    else:
        raise SystemExit("give a map file or --synthetic")
    vessel = VESSELS[args.vessel](heading_deg=args.heading)
    return Simulation(Environment(ds), vessel, start_xy=(args.x, args.y),
                      start_time=args.start, dt_s=args.dt, seed=args.seed)


def _load_policy_env(args) -> Environment:
    from ..utils.maps import load_map
    if not args.map:
        raise ValueError("--policy needs the map the policy was synthesised on")
    return Environment(load_map(args.map))


def _options(args) -> RunOptions:
    return RunOptions(scenario=args.scenario, start=args.start, seed=args.seed or 0)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sailor-sim", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("view", help="interactive viewer with manual control")
    _add_common(v)
    v.add_argument("--field", choices=("wind", "waves", "current", "risk", "none"), default="wind")
    v.add_argument("--show", action="append", default=[], metavar="OVERLAY",
                   help="switch an overlay on at start (repeatable), e.g. 'damage risk'")
    v.add_argument("--hide", action="append", default=[], metavar="OVERLAY",
                   help="switch an overlay off at start (repeatable), e.g. track")
    v.add_argument("--snapshot", type=Path,
                   help="save one PNG after --steps steps instead of opening a window")
    v.add_argument("--steps", type=int, default=0, help="steps to run before --snapshot")
    v.add_argument("--policy", type=Path, action="append",
                   help="a planner's output folder (e.g. sailor-plan run, sailor-rhplan run): the "
                        "policy sails the drone; repeat it to sail several policies side by side")
    v.add_argument("--baselines", action="store_true",
                   help="also sail the comparison policies the planner of the first --policy "
                        "folder offers (sailor-rhplan: waypoint, threshold, naive, isochrone "
                        "routing, Jaulin-Le Bars line following) on the same mission, side by side")
    v.add_argument("--scenario", type=Path,
                   help="with --policy: scenario JSON (default: the one stored with the policy)")
    v.add_argument("--eval", type=Path, metavar="OUT",
                   help="an eval-policy output folder: re-sail one of its runs, every agent side by "
                        "side with its scenario, start and seeds (no map argument needed; see "
                        "OUT/watch.sh)")
    v.add_argument("--eval-map", metavar="ID", help="with --eval: the map id (default: the first)")
    v.add_argument("--eval-run", type=int, default=0, metavar="N",
                   help="with --eval: the run on that map, 0 = the one --preset dev sails")

    r = sub.add_parser("run", help="headless run holding the initial heading")
    _add_common(r)
    r.add_argument("--hours", type=float, default=24.0)

    args = ap.parse_args(argv)
    runner = names = None
    policies = getattr(args, "policy", None) or []
    baselines = getattr(args, "baselines", False)
    watched = getattr(args, "eval", None)
    try:
        if watched is not None:
            if policies or baselines or args.map or args.synthetic:
                raise ValueError("--eval takes the map and the agents from the evaluation; "
                                 "leave out the map, --synthetic, --policy and --baselines")
            from ..evaluation.folder import EvalFolder
            from ..evaluation.watch import Watch
            title, multi = Watch(EvalFolder(watched)).runners(args.eval_map, args.eval_run, sources())
            print(f"{watched}: {title}; agents {', '.join(n for n, _ in multi)}")
        registered = sources() if policies else []
        found = [(p, find_source(p, registered)) for p in policies]
        with_comparisons = [(p, s) for p, s in found if s.comparisons]
        if baselines and not with_comparisons:
            print("error: --baselines needs a --policy folder of a planner with comparison "
                  "policies (sailor-rhplan run)", file=sys.stderr)
            return 2
        if watched is not None:
            pass
        elif len(policies) > 1 or baselines:
            env = _load_policy_env(args)
            multi = [(p.name, s.runner_factory(p, env, _options(args))) for p, s in found]
            if baselines:
                p, s = with_comparisons[0]
                multi += [(c, s.runner_factory(p, env, _options(args), c))
                          for c in s.comparisons]
        elif policies:
            p, s = found[0]
            new_runner = s.runner_factory(p, _load_policy_env(args), _options(args))
            runner = new_runner()
            sim = runner.sim
        else:
            sim = _make_sim(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.cmd == "run":
        sim.run(int(args.hours * 3600 / sim.dt_s))
        for t, msg in sim.events:
            print(f"t+{t / 3600:6.2f} h  {msg}")
        print(f"status {sim.status.value}; position x {sim.x_km:.1f} km, y {sim.y_km:.1f} km; "
              f"damage {sim.vessel.damage:.2f}; "
              f"{(sim.t_s - sim.track[0].t_s) / 3600:.2f} h simulated")
        return 0

    if args.snapshot:
        import matplotlib
        matplotlib.use("Agg")
    from .app import OVERLAYS, Viewer

    overlays = {**{n: True for n in args.show}, **{n: False for n in args.hide}}
    unknown = set(overlays) - set(OVERLAYS)
    if unknown:
        print(f"error: unknown overlay(s) {sorted(unknown)}; known: {list(OVERLAYS)}",
              file=sys.stderr)
        return 2
    if watched is not None or len(policies) > 1 or baselines:
        from .multi import MultiViewer
        viewer = MultiViewer(multi, field=args.field)
        for _ in range(args.steps):
            if not any([r.step() for r in viewer.runners]):
                break
        viewer.update(None, advance=False)
    elif runner is not None:
        for _ in range(args.steps):
            if not runner.step():
                break
        viewer = Viewer(sim, field=args.field, speed_index=4, runner=runner,
                        restart=new_runner, label=f"policy {policies[0].name}", overlays=overlays)
    else:
        sim.run(args.steps)
        viewer = Viewer(sim, field=args.field, restart=lambda: _make_sim(args), overlays=overlays)
    if args.snapshot:
        args.snapshot.parent.mkdir(parents=True, exist_ok=True)
        viewer.fig.savefig(args.snapshot, dpi=110)
        print(f"wrote {args.snapshot}")
        return 0
    viewer.show()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
