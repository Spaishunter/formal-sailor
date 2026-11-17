"""``sailor-sim``: run the simulator on a map, interactively or headless."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..engine import VESSELS, Environment, Simulation, synthetic_map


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
        from ..mapbuilder.build import load_map
        ds = load_map(args.map)
    else:
        raise SystemExit("give a map file or --synthetic")
    vessel = VESSELS[args.vessel](heading_deg=args.heading)
    return Simulation(Environment(ds), vessel, start_xy=(args.x, args.y),
                      start_time=args.start, dt_s=args.dt, seed=args.seed)


def _load_policy_env(args) -> Environment:
    from ..planner.cli import _load
    if not args.map:
        raise ValueError("--policy needs the map the policy was synthesised on")
    return Environment(_load(args.map))


def _is_rh_folder(policy: Path) -> bool:
    import json
    f = policy / "summary.json"
    return f.exists() and "window_days" in json.loads(f.read_text()).get("scenario", {})


#: comparison policies sailed beside the planner by ``--baselines``
BASELINES = ("waypoint", "threshold", "naive", "isochrone", "line-following")


def _make_rh_runner(args, policy: Path, env: Environment, controller: str = "rh-policy"):
    """(factory of fresh RHMissionRunners, None) for a ``sailor-rhplan run``
    folder: the receding-horizon planner replans live every day, reusing the
    window MDPs cached in ``policy/models`` (or building missing ones).
    ``controller`` = one of ``BASELINES`` sails that comparison policy on the
    same mission instead."""
    import json
    import numpy as np
    from ..rhplan.config import RHScenario
    from ..rhplan.forecast import make_forecaster
    from ..rhplan.runner import (ModelStore, RHMissionRunner, RHPlanner, RHPolicyController,
                                 NaiveController, ThresholdController, WaypointController)
    from ..rhplan.routing import IsochroneController, LineFollowingController

    summary = json.loads((policy / "summary.json").read_text())
    sc = (RHScenario.load(args.scenario) if args.scenario
          else RHScenario.from_dict(summary["scenario"]))
    rs = sc.resolve(env)
    from ..planner.batch_torch import default_device
    store = ModelStore(make_forecaster(env.ds, sc.forecast), rs, sc, cache_dir=policy / "models",
                       log=lambda m: print(m, flush=True), device=default_device())
    planner = RHPlanner(store, rs, sc, env.cell_km)
    start = np.datetime64(args.start or summary.get("starts", [sc.test[0]])[0], "h")

    make = {"rh-policy": lambda: RHPolicyController(seed=args.seed or 0),
            "waypoint": WaypointController, "threshold": ThresholdController,
            "naive": NaiveController, "isochrone": IsochroneController,
            "line-following": LineFollowingController}[controller]

    def new_runner() -> RHMissionRunner:
        return RHMissionRunner(env, rs, sc, make(), store, planner, start, seed=args.seed or 0)
    return new_runner, None


def _make_runner(args, policy: Path, env: Environment):
    """(factory of fresh MissionRunners, weather state names) for one policy folder."""
    import numpy as np
    if _is_rh_folder(policy):
        return _make_rh_runner(args, policy, env)
    from ..planner.execute import MissionRunner, load_policy
    from ..planner.scenario import Scenario
    from ..planner.solve import Mission

    pol = load_policy(policy, Scenario.load(args.scenario) if args.scenario else None)
    if pol.levels.size != env.times.size:
        raise ValueError(f"the policy's weather labels cover {pol.levels.size} hours, the map "
                         f"{env.times.size}: use the map the policy was synthesised on")
    sc = pol.scenario
    rs = sc.resolve(env)
    start = np.datetime64(args.start or sc.test[0], "h")
    mission = Mission.from_scenario(rs)

    def new_runner() -> MissionRunner:
        return MissionRunner(env, rs, mission, pol.controller, pol.levels, start,
                             seed=args.seed or 0)
    return new_runner, pol.state_names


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
                   help="sailor-plan run or sailor-rhplan run output folder: the policy sails the drone; "
                        "repeat it to sail several policies side by side in one window")
    v.add_argument("--baselines", action="store_true",
                   help="with a sailor-rhplan run folder: also sail the comparison policies "
                        "(waypoint, threshold, naive, isochrone routing, Jaulin-Le Bars line "
                        "following) on the same mission, side by side")
    v.add_argument("--scenario", type=Path,
                   help="with --policy: scenario JSON (default: the one stored with the policy)")

    r = sub.add_parser("run", help="headless run holding the initial heading")
    _add_common(r)
    r.add_argument("--hours", type=float, default=24.0)

    args = ap.parse_args(argv)
    runner = names = None
    policies = getattr(args, "policy", None) or []
    rh = [p for p in policies if _is_rh_folder(p)]
    baselines = getattr(args, "baselines", False)
    if baselines and not rh:
        print("error: --baselines needs a sailor-rhplan run folder in --policy", file=sys.stderr)
        return 2
    try:
        if len(policies) > 1 or baselines:
            env = _load_policy_env(args)
            multi = [(p.name, *_make_runner(args, p, env)) for p in policies]
            if baselines:
                multi += [(c, *_make_rh_runner(args, rh[0], env, c)) for c in BASELINES]
        elif policies:
            new_runner, names = _make_runner(args, policies[0], _load_policy_env(args))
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
    if len(policies) > 1 or baselines:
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
        viewer = Viewer(sim, field=args.field, speed_index=4, runner=runner, state_names=names,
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
