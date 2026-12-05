"""Stage 2: sail the policy and the baselines on every run of each map.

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
import shutil
import sys
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import polars as pl

from ..engine.environment import Environment
from ..utils import parallel
from ..utils.jsonio import read_json, stable_hash, write_json
from ..viewer.policies import PolicySource, RunOptions, find_source
from .agents import Agent
from .config import EvalConfig, MapSpec
from .folder import EvalFolder

ENGINE_DIR = Path(__file__).resolve().parents[1] / "engine"
SERIES_N = 8      # the moments of a mission the report's weather series shows


def series_hours(hours: float, n: int = SERIES_N) -> np.ndarray:
    """The ``n`` moments of the weather series: evenly from departure to the end."""
    return np.linspace(0.0, max(float(hours), 0.0), n)


def series_values(vm: dict, hours: float) -> pl.DataFrame | None:
    """Of a runner's ``value_maps()``, the maps the weather series shows: for each of its
    moments the last recorded step at or before it, as rows ``hours, iy, ix, value`` (cells
    with a value only)."""
    h, vals, cells = np.asarray(vm["hours"], float), np.asarray(vm["values"]), np.asarray(vm["cells"])
    picks = sorted({int(np.flatnonzero(h <= t + 1e-6)[-1]) for t in series_hours(hours) if (h <= t + 1e-6).any()})
    rows = []
    for i in picks:
        ok = np.flatnonzero(np.isfinite(vals[i]) & (vals[i] > 0))
        rows.append(pl.DataFrame({"hours": np.full(ok.size, h[i]), "iy": cells[ok, 0].astype(np.int32),
                                  "ix": cells[ok, 1].astype(np.int32), "value": vals[i, ok].astype(np.float32)}))
    return pl.concat(rows) if rows else None


TRAJ_COLUMNS = ("t_s", "hours", "x_km", "y_km", "heading_deg", "speed_mps", "sog_mps",
                "cog_deg", "damage", "twa_deg", "k", "action")


def code_hash(src: PolicySource) -> str:
    """sha256 over the Python files of the engine and of the policy source's package."""
    h = hashlib.sha256()
    for d in sorted({ENGINE_DIR, Path(sys.modules[type(src).__module__].__file__).parent}):
        for p in sorted(d.rglob("*.py")):
            h.update(str(p.relative_to(d)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


class EpisodeCache:
    """Baseline episodes shared by all evaluations: ``root/<key hash>/`` holds
    ``key.json`` and, per (start, seed), the trajectory and its meta row.

    The key has what one episode depends on, without seeds, starts, runs and the
    agent's name, so another config, name or set of departures reuses what was
    sailed. A comparison controller of a source with ``comparisons_scenario_only``
    is keyed by its scenario instead of the evaluated policy's folder, so every
    policy shares it. Crashed episodes are never cached."""

    def __init__(self, root: Path):
        self.root = root

    @staticmethod
    def key(agent: Agent, spec: MapSpec, scenario: Path | None, code: str, scenario_only: bool,
            forecast_per_seed: bool = False) -> dict:
        k = agent.key(spec, scenario, code, forecast_per_seed)
        for name in ("agent", "seeds", "starts", "runs"):
            del k[name]
        summary = agent.folder / "summary.json"
        # without 'starts' the departure comes from the policy folder, so the folder matters
        if agent.controller and scenario_only and spec.starts and (scenario or summary.exists()):
            sc = read_json(scenario or summary)
            sc = sc if scenario else sc.get("scenario")
            k.update(folder="", policy_summary="", scenario=sc)
        return k

    def _dir(self, key: dict) -> Path:
        return self.root / stable_hash(key, 20)

    def load(self, key: dict, agent: str, map_id: str, start: str | None, seed: int,
             folder: EvalFolder) -> dict | None:
        """The episode's meta row, with its trajectory copied into ``folder``; None if not cached."""
        eid, src = EvalFolder.episode_id(start, seed), self._dir(key)
        if not ((src / f"{eid}.json").exists() and (src / f"{eid}.parquet").exists()):
            return None
        rel = folder.trajectory_rel(agent, map_id, start, seed)
        (folder.rollouts / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / f"{eid}.parquet", folder.rollouts / rel)
        return dict(read_json(src / f"{eid}.json"), agent=agent, map=map_id, traj=rel)

    def save(self, key: dict, meta: dict, start: str | None, folder: EvalFolder) -> None:
        if meta["status"] != "ok":
            return
        dst, eid = self._dir(key), EvalFolder.episode_id(start, meta["seed"])
        dst.mkdir(parents=True, exist_ok=True)
        write_json(dst / "key.json", key, sort_keys=True)
        shutil.copyfile(folder.rollouts / meta["traj"], dst / f"{eid}.parquet")
        write_json(dst / f"{eid}.json", meta, indent=None, sort_keys=True)   # last: marks it complete


# --- one episode (runs in a worker) ------------------------------------------------
@dataclass
class Sailor:
    """What a worker needs to sail any episode of the evaluation. It is pickled once
    per worker (``parallel.shared``); the tasks are (agent, map, start, seed)."""
    agents: dict[str, Agent]
    maps: dict[str, Path]
    scenarios: dict[tuple[str, str], Path | None]
    limits: dict[str, float | None]
    folder: EvalFolder
    forecast_per_seed: bool
    sources: list[PolicySource] | None = None
    _env: tuple[Path, Environment] | None = field(default=None, repr=False)

    def __getstate__(self) -> dict:
        return {**self.__dict__, "_env": None}            # the map is loaded in the worker

    def env(self, map_id: str) -> Environment:
        """The map's environment, one map at a time per worker."""
        path = self.maps[map_id]
        if self._env is None or self._env[0] != path:
            self._env = (path, Environment.from_file(path))
        return self._env[1]

    def sail(self, task: tuple[str, str, str | None, int]) -> dict:
        """Sail one episode; returns its meta row (``status: "error"`` if it raised)."""
        agent_name, map_id, start, seed = task
        rel = self.folder.trajectory_rel(agent_name, map_id, start, seed)
        meta = dict(agent=agent_name, map=map_id, start=start or "default", seed=seed, status="ok",
                    outcome="error", raw_outcome="", lost_reason="", k_final=0, n_checkpoints=0,
                    hours=float("nan"), steps=0, departure="", checkpoints=[], base=None, events=[],
                    error="", traj=rel, wall_s=0.0)
        t_wall = time.perf_counter()
        try:
            meta.update(self._run(self.agents[agent_name], map_id, start, seed, rel))
        except Exception:                                   # a crash is a result, not a stop
            meta.update(status="error", outcome="error", traj="",
                        error="".join(traceback.format_exception(*sys.exc_info(), limit=-8)))
        meta["wall_s"] = round(time.perf_counter() - t_wall, 2)
        return meta

    def _run(self, agent: Agent, map_id: str, start: str | None, seed: int, rel: str) -> dict:
        env = self.env(map_id)
        opts = RunOptions(self.scenarios[(agent.name, map_id)], start, seed,
                          seed if self.forecast_per_seed else None, record_plans=agent.controller is None)
        runner = find_source(agent.folder, self.sources).runner_factory(agent.folder, env, opts,
                                                                        agent.controller)()
        sim = runner.sim
        t0, limit_h = sim.t_s, self.limits[map_id]
        ks, acts, hit_limit = [], [], False

        def catch_up() -> None:                             # one k and action per track point
            while len(ks) < len(sim.track):
                ks.append(int(runner.k))
                a = getattr(runner.controller, "action", None)
                acts.append(None if a is None or a == "" else str(a))

        catch_up()
        while runner.step():
            catch_up()
            if limit_h is not None and sim.t_s - t0 >= limit_h * 3600.0:
                hit_limit = True
                break
        catch_up()
        # the runner counts the last checkpoint when it finishes, after the last track point
        n_cp = int(runner.mission.n_cp)
        k_seen = max([k for k in [*ks, int(runner.k)] if k <= n_cp], default=0)
        ks[-1] = int(runner.k)
        res = runner.result
        raw = str(res.outcome)
        outcome = "timeout" if hit_limit else "success" if res.mission else raw or "timeout"
        pts = np.array([(p.t_s, p.x_km, p.y_km, p.heading_deg, p.speed_mps, p.sog_mps,
                         p.cog_deg, p.damage, p.twa_deg) for p in sim.track], dtype=float).reshape(-1, 9)
        traj = pl.DataFrame({
            "t_s": pts[:, 0], "hours": (pts[:, 0] - t0) / 3600.0, "x_km": pts[:, 1],
            "y_km": pts[:, 2], "heading_deg": pts[:, 3], "speed_mps": pts[:, 4],
            "sog_mps": pts[:, 5], "cog_deg": pts[:, 6], "damage": pts[:, 7], "twa_deg": pts[:, 8],
            "k": pl.Series(ks[:len(pts)], dtype=pl.Int32),
            "action": pl.Series(acts[:len(pts)], dtype=pl.Utf8)})
        f = self.folder.rollouts / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        traj.write_parquet(f)
        planned = getattr(runner, "planned_states", None)
        rows = planned() if callable(planned) else None
        if rows:                                        # where the plans expected the drone
            pl.DataFrame(rows, schema={"hours": pl.Float64, "iy": pl.Int32, "ix": pl.Int32, "p": pl.Float64}
                         ).write_parquet(self.folder.side_file(rel, "states"))
        values = getattr(runner, "value_maps", None)
        vm = values() if callable(values) else None
        if vm is not None:                              # the plans' value maps at the series' moments
            hours_sailed = float(res.hours) if outcome == "success" else (sim.t_s - t0) / 3600.0
            df = series_values(vm, hours_sailed)
            if df is not None:
                df.write_parquet(self.folder.side_file(rel, "values"))
        stats_fn = getattr(runner, "episode_stats", None)
        stats = stats_fn() if callable(stats_fn) else None
        plan = plan_summary(stats)
        if stats and stats.get("windows"):              # what each replan predicted and cost
            pl.DataFrame(stats["windows"], infer_schema_length=None).write_parquet(
                self.folder.side_file(rel, "windows"))
        hours = float(res.hours) if outcome == "success" else (sim.t_s - t0) / 3600.0
        sc = runner.rs.scenario
        cps = [[float(c.x_km), float(c.y_km)] for c in sc.checkpoints]
        base = [float(v) for v in sc.base_xy_km]
        return dict(outcome=outcome, raw_outcome=raw, lost_reason=str(res.lost_reason),
                    k_final=k_seen, n_checkpoints=n_cp, hours=round(hours, 4), steps=len(pts) - 1,
                    pointing_deg=float(sim.vessel.pointing_angle_deg),
                    departure=str(np.datetime64(env.time_at(t0), "m")), checkpoints=cps, base=base,
                    events=[f"t+{(t - t0) / 3600:.1f} h {m}" for t, m in sim.events][-5:],
                    **({"plan": plan} if plan else {}))


def plan_summary(stats: dict | None) -> dict | None:
    """The scalars of a runner's ``episode_stats()`` for the episode meta (``plan``): replans,
    shield steps, aborted windows, the predicted loss over the executed parts
    (1 - prod(1 - pr_lost_exec)), and the cost per window
    (means of states, edges, rollouts, matrix MB, build and synthesis seconds); None
    without plan records."""
    w = (stats or {}).get("windows") or []
    if not w:
        return None

    def col(k):
        v = np.array([np.nan if r.get(k) is None else float(r[k]) for r in w], dtype=float)
        return v

    def mean(k):
        v = col(k)
        return None if np.isnan(v).all() else round(float(np.nanmean(v)), 6)

    exec_lost = np.nan_to_num(col("pr_lost_exec"), nan=0.0)
    out = dict(replans=len(w), monitor_steps=int(stats.get("monitor_steps", 0)),
               aborted_windows=int(sum(bool(r.get("aborted")) for r in w)),
               pred_loss=round(float(1.0 - np.prod(1.0 - np.clip(exec_lost, 0.0, 1.0))), 8),
               device=next((str(r["device"]) for r in w if r.get("device")), ""))
    for k in ("states", "edges", "rollouts", "matrix_mb", "build_s", "synth_s"):
        out[k] = mean(k)
    return out


def _sail(task: tuple[str, str, str | None, int]) -> dict:
    """Pool entry point: sail ``task`` with the worker's ``Sailor``."""
    return parallel.shared["eval"].sail(task)


# --- the stage ---------------------------------------------------------------------
class Rollouts:
    """Sail ``agents`` (``Agent.from_flags``) on every run of each map of ``cfg`` into
    ``folder`` (whose maps are resolved). The policy always sails; a baseline's
    episodes come from the cache (default ``_baselines`` beside ``folder``) when it
    has them."""

    def __init__(self, cfg: EvalConfig, agents: list[Agent], folder: EvalFolder,
                 registered: list[PolicySource] | None = None, cache: Path | None = None,
                 log: Callable[[str], None] = print):
        self.cfg, self.folder, self.registered, self.log = cfg, folder, registered, log
        self.agents = agents
        self.store = EpisodeCache(cache or folder.root.resolve().parent / "_baselines")

    def run(self, workers: int = 1) -> dict:
        """Sail what is missing; returns the counts ``{ran, cached, errors}``."""
        cfg, folder = self.cfg, self.folder
        code = code_hash(find_source(self.agents[0].folder, self.registered))
        scenarios, keys, cache_keys = {}, {}, {}
        tasks, metas = [], []
        for a in self.agents:
            for spec in cfg.maps:
                scen = scenarios[(a.name, spec.id)] = a.scenario(spec, folder)
                keys[(a.name, spec.id)] = a.key(spec, scen, code, cfg.forecast_per_seed)
                group = folder.group(a.name, spec.id)
                shutil.rmtree(group, ignore_errors=True)
                group.mkdir(parents=True)
                todo = [(a.name, spec.id, st, seed) for st, seed in spec.episodes()]
                if not a.is_policy:
                    only = getattr(find_source(a.folder, self.registered), "comparisons_scenario_only", False)
                    ck = cache_keys[(a.name, spec.id)] = EpisodeCache.key(a, spec, scen, code, only,
                                                                          cfg.forecast_per_seed)
                    hits = {t: self.store.load(ck, *t, folder) for t in todo}
                    metas += [m for m in hits.values() if m]
                    todo = [t for t in todo if hits[t] is None]
                tasks += todo
        parallel.shared["eval"] = Sailor(
            agents={a.name: a for a in self.agents}, maps=folder.maps(), scenarios=scenarios,
            limits={s.id: s.time_limit_h for s in cfg.maps}, folder=EvalFolder(folder.root.resolve()),
            forecast_per_seed=cfg.forecast_per_seed, sources=self.registered)
        tasks.sort(key=lambda t: (t[1], t[0], t[2] or "", t[3]))    # map-major: one map per worker
        cached = len(metas)
        self.log(f"  {len(tasks)} episodes to sail, {cached} from the baseline cache, "
                 f"{workers} worker(s)")

        def done(m: dict) -> None:
            metas.append(m)
            if (m["agent"], m["map"]) in cache_keys:
                self.store.save(cache_keys[(m["agent"], m["map"])], m,
                                None if m["start"] == "default" else m["start"], folder)
            what = (f"{m['outcome']} ({m['hours']:.1f} h)" if m["status"] == "ok"
                    else f"ERROR {m['error'].strip().splitlines()[-1] if m['error'] else ''}")
            self.log(f"  [{len(metas) - cached}/{len(tasks)}] {m['agent']} | {m['map']} | start {m['start']} "
                     f"| seed {m['seed']}: {what} [{m['wall_s']:.1f} s]")

        if workers > 1 and len(tasks) > 1:
            # spawn: polars' thread pool in this process does not survive fork
            with parallel.pool(workers, method="spawn") as p:
                for m in p.imap_unordered(_sail, tasks):
                    done(m)
        else:
            for t in tasks:
                done(_sail(t))
        groups: dict[tuple[str, str], list[dict]] = {}
        for m in metas:
            groups.setdefault((m["agent"], m["map"]), []).append(m)
        for (a, mp), ms in groups.items():
            folder.write_group(a, mp, ms)
            write_json(folder.group(a, mp) / "key.json", keys[(a, mp)], sort_keys=True)
        errors = sum(m["status"] == "error" for m in metas)
        return dict(ran=len(metas) - cached, cached=cached, errors=errors)
