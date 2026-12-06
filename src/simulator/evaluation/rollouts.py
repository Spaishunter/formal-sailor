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

from ..engine.environment import Environment
from ..utils import parallel
from ..utils.jsonio import read_json, stable_hash, write_json
from ..viewer.policies import PolicySource
from .agents import Agent
from .config import EvalConfig, MapSpec
from .episodes import EpisodeStore, new_meta, record_episode
from .folder import EvalFolder

ENGINE_DIR = Path(__file__).resolve().parents[1] / "engine"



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
    ``key.json`` and, per (start, seed), the episode (an ``EpisodeStore`` at ``root``:
    trajectory and side files) and its meta row ``<start>_s<seed>.json``.

    The key has what one episode depends on, without seeds, starts, runs and the
    agent's name, so another config, name or set of departures reuses what was
    sailed. A comparison controller of a source with ``comparisons_scenario_only``
    is keyed by its scenario instead of the evaluated policy's folder (its source's
    ``fingerprint``), so every policy shares it. Crashed episodes are never cached."""

    def __init__(self, root: Path):
        self.root = root
        self.store = EpisodeStore(root)

    @staticmethod
    def key(agent: Agent, spec: MapSpec, scenario: Path | None, code: str, src: PolicySource,
            forecast_per_seed: bool = False) -> dict:
        k = agent.key(spec, scenario, code, src, forecast_per_seed)
        for name in ("agent", "seeds", "starts", "runs"):
            del k[name]
        # without 'starts' the departure comes from the policy folder, so the folder matters
        if agent.controller and src.comparisons_scenario_only and spec.starts:
            sc = read_json(scenario) if scenario else src.scenario(agent.folder)
            if sc is not None:
                k.update(folder="", policy_summary="", scenario=sc)
        return k

    def _dir(self, key: dict) -> Path:
        return self.root / stable_hash(key, 20)

    def load(self, key: dict, agent: str, map_id: str, start: str | None, seed: int,
             folder: EvalFolder) -> dict | None:
        """The episode's meta row, with its trajectory copied into ``folder``; None if not cached."""
        eid, src = EvalFolder.episode_id(start, seed), self._dir(key)
        rel = folder.trajectory_rel(agent, map_id, start, seed)
        if not (src / f"{eid}.json").exists() or not self.store.copy(f"{src.name}/{eid}.parquet", folder.store, rel):
            return None
        return dict(read_json(src / f"{eid}.json"), agent=agent, map=map_id, traj=rel)

    def save(self, key: dict, meta: dict, start: str | None, folder: EvalFolder) -> None:
        if meta["status"] != "ok":
            return
        dst, eid = self._dir(key), EvalFolder.episode_id(start, meta["seed"])
        dst.mkdir(parents=True, exist_ok=True)
        write_json(dst / "key.json", key, sort_keys=True)
        folder.store.copy(meta["traj"], self.store, f"{dst.name}/{eid}.parquet")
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
    device: str | None = None                       # RunOptions.device: "numpy" in a pool of workers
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
        meta = new_meta(agent_name, map_id, start, seed, rel)
        t_wall = time.perf_counter()
        try:
            meta.update(self._run(self.agents[agent_name], map_id, start, seed, rel))
        except Exception:                                   # a crash is a result, not a stop
            meta.update(status="error", outcome="error", traj="",
                        error="".join(traceback.format_exception(*sys.exc_info(), limit=-8)))
        meta["wall_s"] = round(time.perf_counter() - t_wall, 2)
        return meta

    def _run(self, agent: Agent, map_id: str, start: str | None, seed: int, rel: str) -> dict:
        runner = agent.runner_factory(self.env(map_id), self.scenarios[(agent.name, map_id)], start, seed,
                                      forecast_per_seed=self.forecast_per_seed, registered=self.sources,
                                      record_plans=agent.is_own, device=self.device)()
        rec = record_episode(runner, self.limits[map_id])
        records = runner.plan_records() if hasattr(runner, "plan_records") else None   # PlanRecords
        self.folder.store.write(rel, rec.trajectory, records, rec.hours)
        plan = records.summary() if records is not None else None
        return {**rec.meta, **({"plan": plan} if plan else {})}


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
        srcs = {a.name: a.source(self.registered) for a in self.agents}
        code = code_hash(srcs[self.agents[0].name])
        scenarios, keys, cache_keys = {}, {}, {}
        tasks, metas = [], []
        for a in self.agents:
            src = srcs[a.name]
            for spec in cfg.maps:
                scen = scenarios[(a.name, spec.id)] = a.scenario(spec, folder, src)
                keys[(a.name, spec.id)] = a.key(spec, scen, code, src, cfg.forecast_per_seed)
                group = folder.group(a.name, spec.id)
                shutil.rmtree(group, ignore_errors=True)
                group.mkdir(parents=True)
                todo = [(a.name, spec.id, st, seed) for st, seed in spec.episodes()]
                if not a.is_policy:
                    ck = cache_keys[(a.name, spec.id)] = EpisodeCache.key(a, spec, scen, code, src,
                                                                          cfg.forecast_per_seed)
                    hits = {t: self.store.load(ck, *t, folder) for t in todo}
                    metas += [m for m in hits.values() if m]
                    todo = [t for t in todo if hits[t] is None]
                tasks += todo
        pooled = workers > 1 and len(tasks) > 1
        parallel.shared["eval"] = Sailor(
            agents={a.name: a for a in self.agents}, maps=folder.maps(), scenarios=scenarios,
            limits={s.id: s.time_limit_h for s in cfg.maps}, folder=EvalFolder(folder.root.resolve()),
            forecast_per_seed=cfg.forecast_per_seed, sources=self.registered,
            device="numpy" if pooled else None)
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

        if pooled:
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
