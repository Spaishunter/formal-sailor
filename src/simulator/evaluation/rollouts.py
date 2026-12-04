"""Stage 2: sail the policy and the baselines on every (map, start, seed).

Each episode writes its raw trajectory to
``rollouts/<agent>/<map>/<episode>.parquet``; each (agent, map) folder also gets
``episodes.jsonl`` (one meta row per episode, sorted) and ``key.json``, the
fingerprint of everything the rollouts depend on. Baselines are sailed once and
shared by all evaluations through an episode cache (``EpisodeCache``, by default
``data/results/eval/_baselines``). An episode that raises is recorded with ``status:
"error"`` and its traceback; it never stops the run.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import numpy as np
import polars as pl

from ..engine.environment import Environment
from ..utils import parallel
from ..utils.maps import load_map
from ..viewer.policies import PolicySource, RunOptions, find_source
from .config import POLICY, EvalConfig, MapSpec

# part of every cache key; raise it when this module saves something else for the same episode
ROLLOUT_VERSION = 3
ENGINE_DIR = Path(__file__).resolve().parents[1] / "engine"
TRAJ_COLUMNS = ("t_s", "hours", "x_km", "y_km", "heading_deg", "speed_mps", "sog_mps",
                "cog_deg", "damage", "k", "action")


@dataclass(frozen=True)
class Agent:
    """One thing that sails: the evaluated policy or a baseline."""
    name: str
    folder: Path                     # the policy folder its planner's source loads
    controller: str | None = None    # a comparison controller of that source
    cached_results: Path | None = None
    settings: dict | None = field(default=None, hash=False)   # laid over the scenario

    @property
    def is_policy(self) -> bool:
        return self.name == POLICY


def agents(cfg: EvalConfig, policy: Path) -> list[Agent]:
    out = [Agent(POLICY, policy.resolve())]
    for b in cfg.baselines:
        out.append(Agent(b.name, (b.policy or policy).resolve(), b.controller,
                         b.cached_results.resolve() if b.cached_results else None, b.settings))
    return out


def episode_id(start: str | None, seed: int) -> str:
    s = "default" if start is None else start.replace(":", "").replace("-", "")
    return f"{s}_s{seed}"


def package_version() -> str:
    try:
        return version("formal-sailor")
    except PackageNotFoundError:
        return "unknown"


def code_hash(dirs: list[Path]) -> str:
    """sha256 over the Python files of ``dirs`` (engine + the planner package)."""
    h = hashlib.sha256()
    for d in sorted(set(dirs)):
        for p in sorted(d.rglob("*.py")):
            h.update(str(p.relative_to(d)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def _file_hash(p: Path | None) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p and p.is_file() else None


def scenario_file(agent: Agent, spec: MapSpec, out: Path) -> Path | None:
    """The scenario JSON the agent sails on this map: the map's ``scenario``,
    with the agent's ``settings`` laid over it and the config's checkpoints if
    it overrides them (written to ``out/scenarios``). None = the policy
    folder's own scenario."""
    if spec.checkpoints is None and not agent.settings:
        return spec.scenario.resolve() if spec.scenario else None
    if spec.scenario:
        sc = json.loads(spec.scenario.read_text(encoding="utf-8"))
    else:
        summary = agent.folder / "summary.json"
        if not summary.exists():
            raise ValueError(f"map {spec.id}: checkpoints or settings override needs a 'scenario' "
                             f"file, {agent.folder} has no summary.json to take it from")
        sc = json.loads(summary.read_text(encoding="utf-8"))["scenario"]
    sc.update(agent.settings or {})
    if spec.checkpoints is not None:
        old = sc.get("checkpoints", [])
        sc["checkpoints"] = [dict((old[i] if i < len(old) and isinstance(old[i], dict) else {}),
                                  x_km=c.x_km, y_km=c.y_km) for i, c in enumerate(spec.checkpoints)]
    f = out / "scenarios" / f"{agent.name}__{spec.id}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(sc, indent=2), encoding="utf-8")
    return f.resolve()


def rollout_key(agent: Agent, spec: MapSpec, scenario: Path | None, code: str,
                forecast_per_seed: bool = False) -> dict:
    """Everything the rollouts of ``agent`` on ``spec`` depend on."""
    return dict(forecast_per_seed=forecast_per_seed, agent=agent.name, folder=str(agent.folder), controller=agent.controller,
                policy_summary=_file_hash(agent.folder / "summary.json"),
                map_sha256=spec.sha256, seeds=spec.seeds, starts=spec.starts,
                time_limit_h=spec.time_limit_h, scenario=_file_hash(scenario),
                version=package_version(), code=code, rollouts=ROLLOUT_VERSION)


class EpisodeCache:
    """Baseline episodes shared by all evaluations: ``root/<key hash>/`` holds
    ``key.json`` and, per (start, seed), the trajectory and its meta row.

    The key has what one episode depends on, without seeds, starts and the
    agent's name, so another config, name or set of departures reuses what was
    sailed. A comparison controller of a source with ``comparisons_scenario_only``
    is keyed by its scenario instead of the evaluated policy's folder, so every
    policy shares it. Crashed episodes are never cached."""

    def __init__(self, root: Path):
        self.root = root

    @staticmethod
    def key(agent: Agent, spec: MapSpec, scenario: Path | None, code: str, scenario_only: bool,
            forecast_per_seed: bool = False) -> dict:
        k = rollout_key(agent, spec, scenario, code, forecast_per_seed)
        for name in ("agent", "seeds", "starts"):
            del k[name]
        summary = agent.folder / "summary.json"
        # without 'starts' the departure comes from the policy folder, so the folder matters
        if agent.controller and scenario_only and spec.starts and (scenario or summary.exists()):
            sc = json.loads((scenario or summary).read_text(encoding="utf-8"))
            sc = sc if scenario else sc.get("scenario")
            k.update(folder="", policy_summary="", scenario=sc)
        return k

    def folder(self, key: dict) -> Path:
        tag = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:20]
        return self.root / tag

    def load(self, key: dict, agent: str, map_id: str, start: str | None, seed: int, rollouts: Path) -> dict | None:
        """The episode's meta row, with its trajectory copied to ``rollouts``; None if not cached."""
        eid = episode_id(start, seed)
        src = self.folder(key)
        if not ((src / f"{eid}.json").exists() and (src / f"{eid}.parquet").exists()):
            return None
        rel = f"{agent}/{map_id}/{eid}.parquet"
        (rollouts / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / f"{eid}.parquet", rollouts / rel)
        return dict(json.loads((src / f"{eid}.json").read_text(encoding="utf-8")), agent=agent, map=map_id, traj=rel)

    def save(self, key: dict, meta: dict, start: str | None, rollouts: Path) -> None:
        if meta["status"] != "ok":
            return
        dst, eid = self.folder(key), episode_id(start, meta["seed"])
        dst.mkdir(parents=True, exist_ok=True)
        (dst / "key.json").write_text(json.dumps(key, indent=2, sort_keys=True), encoding="utf-8")
        shutil.copyfile(rollouts / meta["traj"], dst / f"{eid}.parquet")
        (dst / f"{eid}.json").write_text(json.dumps(meta, sort_keys=True), encoding="utf-8")   # last: marks it complete


# --- one episode (runs in a worker) ------------------------------------------------
_ENVS: dict[str, Environment] = {}


def _env(path: str) -> Environment:
    if path not in _ENVS:
        _ENVS.clear()                       # one map at a time per worker
        _ENVS[path] = Environment(load_map(path))
    return _ENVS[path]


def _action(runner) -> str | None:
    a = getattr(runner.controller, "action", None)
    return None if a is None or a == "" else str(a)


def _scenario_points(runner) -> tuple[list[list[float]], list[float] | None]:
    """(checkpoints [[x, y] km], base [x, y] km) of the runner's scenario."""
    sc = getattr(getattr(runner, "rs", None), "scenario", None)
    if sc is None:
        return [], None
    cps = [[float(c.x_km), float(c.y_km)] if hasattr(c, "x_km") else [float(c[0]), float(c[1])]
           for c in sc.checkpoints]
    base = getattr(sc, "base_xy_km", None)
    return cps, (None if base is None else [float(base[0]), float(base[1])])


def run_episode(task: tuple[str, str, str | None, int]) -> dict:
    agent_name, map_id, start, seed = task
    ctx = parallel.shared["eval"]
    agent: Agent = ctx["agents"][agent_name]
    rel = f"{agent_name}/{map_id}/{episode_id(start, seed)}.parquet"
    meta = dict(agent=agent_name, map=map_id, start=start or "default", seed=seed, status="ok",
                outcome="error", raw_outcome="", lost_reason="", k_final=0, n_checkpoints=0,
                hours=float("nan"), steps=0, departure="", checkpoints=[], base=None, events=[],
                error="", traj=rel, wall_s=0.0)
    t_wall = time.perf_counter()
    try:
        env = _env(ctx["maps"][map_id])
        src = find_source(agent.folder, ctx["sources"])
        scen = ctx["scenarios"][(agent_name, map_id)]
        factory, _ = src.runner_factory(agent.folder, env, RunOptions(scen, start, seed, seed if ctx["per_seed"] else None),
                                        agent.controller)
        runner = factory()
        sim = runner.sim
        t0 = sim.t_s
        limit_h = ctx["limits"][map_id]
        ks, acts = [int(runner.k)], [_action(runner)]
        hit_limit = False

        def catch_up() -> None:
            while len(ks) < len(sim.track):
                ks.append(int(runner.k))
                acts.append(_action(runner))

        catch_up()
        while runner.step():
            catch_up()
            if limit_h is not None and sim.t_s - t0 >= limit_h * 3600.0:
                hit_limit = True
                break
        catch_up()
        # the runner counts the last checkpoint when it finishes, after the last track point
        k_seen = max([k for k in [*ks, int(runner.k)] if k <= int(runner.mission.n_cp)], default=0)
        ks[-1] = int(runner.k)
        res = runner.result
        n_cp = int(runner.mission.n_cp)
        raw = str(getattr(res, "outcome", ""))
        if hit_limit:
            outcome = "timeout"
        elif bool(getattr(res, "mission", False)):
            outcome = "success"
        else:
            outcome = raw or "timeout"
        cps, base = _scenario_points(runner)
        pts = np.array([(p.t_s, p.x_km, p.y_km, p.heading_deg, p.speed_mps, p.sog_mps,
                         p.cog_deg, p.damage) for p in sim.track], dtype=float).reshape(-1, 8)
        traj = pl.DataFrame({
            "t_s": pts[:, 0], "hours": (pts[:, 0] - t0) / 3600.0, "x_km": pts[:, 1],
            "y_km": pts[:, 2], "heading_deg": pts[:, 3], "speed_mps": pts[:, 4],
            "sog_mps": pts[:, 5], "cog_deg": pts[:, 6], "damage": pts[:, 7],
            "k": pl.Series(ks[:len(pts)], dtype=pl.Int32),
            "action": pl.Series(acts[:len(pts)], dtype=pl.Utf8)})
        f = ctx["out"] / "rollouts" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        traj.write_parquet(f)
        hours = float(getattr(res, "hours", 0.0)) if outcome == "success" else (sim.t_s - t0) / 3600.0
        meta.update(outcome=outcome, raw_outcome=raw, lost_reason=str(getattr(res, "lost_reason", "")),
                    k_final=k_seen, n_checkpoints=n_cp,
                    hours=round(hours, 4), steps=len(pts) - 1,
                    departure=str(np.datetime64(env.time_at(t0), "m")), checkpoints=cps, base=base,
                    events=[f"t+{(t - t0) / 3600:.1f} h {m}" for t, m in sim.events][-5:])
    except Exception:                                   # a crash is a result, not a stop
        meta.update(status="error", outcome="error", traj="",
                    error="".join(traceback.format_exception(*sys.exc_info(), limit=-8)))
    meta["wall_s"] = round(time.perf_counter() - t_wall, 2)
    return meta


# --- the stage ---------------------------------------------------------------------
def _complete(folder: Path, key: dict) -> bool:
    k = folder / "key.json"
    if not (k.exists() and json.loads(k.read_text(encoding="utf-8")) == key):
        return False
    eps = folder / "episodes.jsonl"
    return eps.exists() and all((folder.parents[1] / json.loads(line)["traj"]).exists()
                                for line in eps.read_text(encoding="utf-8").splitlines()
                                if json.loads(line)["status"] == "ok")


def _write_group(folder: Path, metas: list[dict], key: dict) -> None:
    metas = sorted(metas, key=lambda m: (m["start"], m["seed"]))
    (folder / "episodes.jsonl").write_text(
        "".join(json.dumps(m, sort_keys=True) + "\n" for m in metas), encoding="utf-8")
    (folder / "key.json").write_text(json.dumps(key, indent=2, sort_keys=True), encoding="utf-8")


def run_rollouts(cfg: EvalConfig, policy: Path, maps: dict[str, Path], out: Path,
                 workers: int = 1, log: Callable[[str], None] = print,
                 registered: list[PolicySource] | None = None, cache: Path | None = None) -> dict:
    """Sail every agent on every (map, start, seed); returns counts
    ``{ran, reused, cached, errors}``. The policy always sails; a baseline is
    reused from ``out`` or its ``cached_results`` when its key matches, and
    episode by episode from ``cache`` (default ``_baselines`` beside ``out``)."""
    ags = agents(cfg, policy)
    src = find_source(ags[0].folder, registered)
    code = code_hash([ENGINE_DIR, Path(sys.modules[type(src).__module__].__file__).parent])
    root = out / "rollouts"
    store = EpisodeCache(cache or out.resolve().parent / "_baselines")
    scenarios, tasks, keys, cache_keys = {}, [], {}, {}
    metas: list[dict] = []
    reused = 0
    for a in ags:
        for spec in cfg.maps:
            scen = scenario_file(a, spec, out)
            scenarios[(a.name, spec.id)] = scen
            key = keys[(a.name, spec.id)] = rollout_key(a, spec, scen, code, cfg.forecast_per_seed)
            folder = root / a.name / spec.id
            if not a.is_policy:
                if _complete(folder, key):
                    log(f"  {a.name} on {spec.id}: reusing {folder}")
                    reused += 1
                    continue
                if a.cached_results and _complete(a.cached_results / spec.id, key):
                    log(f"  {a.name} on {spec.id}: reusing cached results {a.cached_results}")
                    shutil.rmtree(folder, ignore_errors=True)
                    shutil.copytree(a.cached_results / spec.id, folder)
                    reused += 1
                    continue
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            todo = [(a.name, spec.id, st, seed) for st in spec.start_labels() for seed in spec.seeds]
            if not a.is_policy:
                only = getattr(find_source(a.folder, registered), "comparisons_scenario_only", False)
                ck = cache_keys[(a.name, spec.id)] = EpisodeCache.key(a, spec, scen, code, only, cfg.forecast_per_seed)
                hits = {t: store.load(ck, *t, root) for t in todo}
                metas += [m for m in hits.values() if m]
                todo = [t for t in todo if hits[t] is None]
            tasks += todo
    parallel.shared["eval"] = dict(
        agents={a.name: a for a in ags}, maps={k: str(v) for k, v in maps.items()},
        sources=registered, scenarios=scenarios, out=out.resolve(),
        limits={s.id: s.time_limit_h for s in cfg.maps}, per_seed=cfg.forecast_per_seed)
    tasks.sort(key=lambda t: (t[1], t[0], t[2] or "", t[3]))    # map-major: one map per worker
    cached = len(metas)
    log(f"  {len(tasks)} episodes to sail, {cached} from the baseline cache, "
        f"{reused} (agent, map) groups reused, {workers} worker(s)")

    def done(m: dict) -> None:
        metas.append(m)
        if (m["agent"], m["map"]) in cache_keys:
            store.save(cache_keys[(m["agent"], m["map"])], m,
                       None if m["start"] == "default" else m["start"], root)
        what = (f"{m['outcome']} ({m['hours']:.1f} h)" if m["status"] == "ok"
                else f"ERROR {m['error'].strip().splitlines()[-1] if m['error'] else ''}")
        log(f"  [{len(metas) - cached}/{len(tasks)}] {m['agent']} | {m['map']} | start {m['start']} "
            f"| seed {m['seed']}: {what} [{m['wall_s']:.1f} s]")

    if workers > 1 and len(tasks) > 1:
        # spawn: polars' thread pool in this process does not survive fork
        with parallel.pool(workers, method="spawn") as p:
            for m in p.imap_unordered(run_episode, tasks):
                done(m)
    else:
        for t in tasks:
            done(run_episode(t))
    groups: dict[tuple[str, str], list[dict]] = {}
    for m in metas:
        groups.setdefault((m["agent"], m["map"]), []).append(m)
    for (a, mp), ms in groups.items():
        _write_group(root / a / mp, ms, keys[(a, mp)])
    errors = sum(m["status"] == "error" for m in metas)
    return dict(ran=len(metas) - cached, reused=reused, cached=cached, errors=errors)


def load_episodes(out: Path, cfg: EvalConfig) -> list[dict]:
    """Every episode meta row of the config's agents and maps, in a fixed order;
    ``FileNotFoundError`` if a group was never sailed."""
    rows = []
    for a in [POLICY] + [b.name for b in cfg.baselines]:
        for spec in cfg.maps:
            f = out / "rollouts" / a / spec.id / "episodes.jsonl"
            if not f.exists():
                raise FileNotFoundError(f"no rollouts for {a} on {spec.id} ({f})")
            rows += [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines()]
    return rows
