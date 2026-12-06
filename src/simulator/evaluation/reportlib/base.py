"""The data side of the report: the output folder read once, the agents and their groups,
episodes, tracks, plan records, means per agent (and map), and the orderings every table and
figure shares."""

from __future__ import annotations

import math
from functools import cached_property
from pathlib import Path

import matplotlib
import numpy as np
import polars as pl

from ...engine.environment import Environment
from ...utils.jsonio import read_json
from ...viewer.planrecords import read_side
from ...viewer.policies import PolicySource, find_source, sources
from ..agents import POLICY
from ..episodes import decode
from ..folder import EvalFolder
from ..metrics import REGISTRY
from .latex import tex

PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]


#: the top-5 paths, best darkest (one blue, light to dark)
RANKS = ["#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7"]


#: a JSON column of an episode row (checkpoints, base, events, plan), parsed
loads = decode


def result_key(r: dict) -> tuple:
    """How agents are ordered by their means: the highest success rate first, then the shortest
    mean time to the goal (NaN last)."""
    return (-np.nan_to_num(r.get("success_rate", np.nan), nan=-1.0),
            np.nan_to_num(r.get("time_to_goal", np.nan), nan=np.inf))


def episode_key(e: dict) -> tuple:
    """How episodes are ordered: successes first, then the most checkpoints, then the shortest time."""
    return (e["outcome"] != "success", -(e["k_final"] or 0), e["hours"])


class ReportBase:
    """The evaluation in ``out``, read once (the parent of ``Report``)."""

    def __init__(self, out: str | Path):
        self.folder = EvalFolder(Path(out))
        self.run = self.folder.run_info()
        self.cfg = self.folder.config()
        self.summary = self.folder.table("summary")
        self.per_map = self.folder.table("per_map")
        self.episodes = self.folder.table("episodes")
        self.ep_metrics = self.folder.table("episode_metrics")
        self.metrics = self.cfg.metrics
        # the policies sailed now (the evaluated one first), the earlier policies absorbed
        # from other evaluations, then the baseline controllers
        self.by_name = {a.name: a for a in self.folder.agents()}
        self.current = [n for n, a in self.by_name.items() if a.group == "policy"]
        self.earlier = [n for n, a in self.by_name.items() if a.group == "earlier"]
        self.own = self.current + self.earlier
        self.baselines = [n for n, a in self.by_name.items() if a.group == "baseline"]
        self.agents = self.own + self.baselines
        self.paired = (self.folder.table("paired") if self.folder.table_path("paired").exists()
                       else pl.DataFrame(schema={"map": pl.Utf8, "agent": pl.Utf8, "metric": pl.Utf8,
                                                 "pairs": pl.Int64, "delta": pl.Float64}))
        self.history = read_json(self.folder.history_file) if self.folder.history_file.exists() else {}
        self.bestpaths = (read_json(self.folder.bestpaths_file) if self.folder.bestpaths_file.exists() else {})
        self.colors = {a: PALETTE[i % len(PALETTE)] for i, a in enumerate(self.agents)}
        self.styles = {a: ("-", "--", ":")[i // len(PALETTE) % 3] for i, a in enumerate(self.agents)}
        self.maps = self.folder.maps()
        self._sources = sources()

    def label(self, agent: str) -> str:
        return self.by_name[agent].label

    def tlabel(self, agent: str) -> str:
        """The LaTeX name of an agent for a table: the evaluated policy in bold."""
        t = tex(self.label(agent))
        return "\\textbf{" + t + "}" if agent == POLICY else t

    def _bold(self, fig):
        """The evaluated policy's name in bold wherever a figure writes it (tick labels,
        legends, annotations): the text is its label, or starts with it and a space or colon."""
        if POLICY not in self.by_name:
            return fig
        name = self.label(POLICY)
        for t in fig.findobj(matplotlib.text.Text):
            s = t.get_text()
            if s == name or s.startswith((name + " ", name + ":")):
                t.set_fontweight("bold")
        return fig

    @cached_property
    def _envs(self) -> dict[str, Environment]:
        return {}

    def env(self, map_id: str) -> Environment:
        if map_id not in self._envs:
            self._envs[map_id] = Environment.from_file(self.maps[map_id])
        return self._envs[map_id]

    def _traj(self, rel: str, columns=("x_km", "y_km")) -> pl.DataFrame:
        return self.folder.trajectory(rel, list(columns))

    def _eps(self, map_id: str, agent: str | None = None) -> list[dict]:
        df = self.episodes.filter((pl.col("map") == map_id) & (pl.col("status") == "ok"))
        return (df if agent is None else df.filter(pl.col("agent") == agent)).to_dicts()

    def episode(self, agent: str, map_id: str, start: str | None, seed: int) -> dict | None:
        """The meta row of one episode (``start`` None or ``"default"`` = the policy's own start)."""
        start = start or "default"
        d = self.episodes.filter((pl.col("agent") == agent) & (pl.col("map") == map_id)
                                 & (pl.col("start") == start) & (pl.col("seed") == seed))
        return None if d.is_empty() else d.to_dicts()[0]

    def trajectory(self, agent: str, map_id: str, start: str | None, seed: int) -> pl.DataFrame | None:
        """The track of one episode, one row per engine step (``episodes.TRAJ_COLUMNS``)."""
        e = self.episode(agent, map_id, start, seed)
        return None if e is None or not e.get("traj") else self.folder.trajectory(e["traj"])

    def windows(self, agent: str, map_id: str, start: str | None, seed: int) -> pl.DataFrame | None:
        """The plan records of one episode, one row per replan (the fields of
        ``viewer.planrecords.WindowRecord``); None for an agent without plans or an episode
        sailed before they were recorded."""
        e = self.episode(agent, map_id, start, seed)
        if e is None or not e.get("traj"):
            return None
        return read_side(self.folder.side_file(e["traj"], "windows"), "windows")

    def value_maps(self, agent: str, map_id: str, start: str | None, seed: int) -> pl.DataFrame | None:
        """The plans' value maps of one episode at the weather series' moments: ``moment`` (its
        index in the series), ``hours`` (of the step), ``iy``, ``ix``, ``value`` (J of the plan
        in force, ``viewer.planrecords.ValueMaps.series``), or None (also for rollouts from
        before ``moment``)."""
        e = self.episode(agent, map_id, start, seed)
        if e is None or not e.get("traj"):
            return None
        return read_side(self.folder.side_file(e["traj"], "values"), "values")

    def reference_mission(self, map_id: str) -> tuple[str | None, int] | None:
        """(start, seed) of the mission view (a) shows: the map's first run (the config's
        first departure and seed), so every agent sails the same weather and damage draws."""
        start, seed = self.cfg.map(map_id).episodes()[0]
        start = start or "default"
        keys = {(e["start"], e["seed"]) for e in self._eps(map_id)}
        return (start, seed) if (start, seed) in keys else (min(keys, key=str) if keys else None)

    def top_episodes(self, map_id: str, k: int = 5) -> list[dict]:
        """The ``k`` best episodes of the evaluated policy: successes first, then the
        most checkpoints, then the shortest time."""
        return sorted(self._eps(map_id, POLICY), key=lambda e: (*episode_key(e), str(e["start"]), e["seed"]))[:k]

    def mission_top(self, map_id: str, k: int = 5) -> list[dict]:
        """The episodes of view (a): the evaluated policy on the reference mission, then the
        ``k`` best other agents on it (success first, then more checkpoints, then less time)."""
        ref = self.reference_mission(map_id)
        eps = [e for e in self._eps(map_id) if ref and (e["start"], e["seed"]) == ref]
        mine = [e for e in eps if e["agent"] == POLICY]
        others = sorted((e for e in eps if e["agent"] != POLICY), key=lambda e: (*episode_key(e), e["agent"]))
        return mine + others[:k]

    def best_others(self, k: int = 5) -> list[str]:
        """The ``k`` best agents other than the evaluated policy over all maps: highest
        success rate, then lowest mean time to the goal."""
        m = self.means(["success_rate", "time_to_goal"])
        return sorted((a for a in self.agents if a != POLICY), key=lambda a: (*result_key(m.get(a, {})), a))[:k]

    def _col(self, df: pl.DataFrame, name: str) -> pl.Expr:
        """The mean of a metric column, NaN (undefined) left out; NaN if the column is missing."""
        return (pl.col(name).fill_nan(None).mean() if name in df.columns
                else pl.lit(None, dtype=pl.Float64)).alias(name)

    def means(self, names: list[str], by_map: bool = False) -> dict:
        """{agent: {metric: mean}} (``by_map``: {(agent, map): ...}) over the episodes that
        finished; ``n`` is the number of episodes."""
        keys = ["agent", "map"] if by_map else ["agent"]
        df = self.ep_metrics
        g = df.group_by(keys).agg([pl.len().alias("n"), *[self._col(df, n) for n in names]])
        out = {}
        for r in g.iter_rows(named=True):
            k = (r["agent"], r["map"]) if by_map else r["agent"]
            out[k] = {n: (np.nan if r[n] is None else float(r[n])) for n in ["n", *names]}
        return out

    def commit(self, agent: str) -> str:
        """Short commit of the code an agent sailed with (``+``: uncommitted changes)."""
        a = self.by_name[agent]
        if a.is_earlier:
            return a.origin.short_commit
        git = self.run.get("git", {})
        return str(git.get("commit") or "unknown")[:7] + ("+" if git.get("dirty") else "")

    def source(self, agent: str) -> PolicySource | None:
        """The planner that loads an agent's policy folder (``viewer.policies``), None if no
        installed one does (a folder deleted since, a source not installed)."""
        try:
            return find_source(self.by_name[agent].folder, self._sources)
        except ValueError:
            return None

    def _delta_of(self, agent: str) -> list[float]:
        """The loss bounds δ an agent sailed with on the maps (``Agent.sailed_scenario``)."""
        a, src = self.by_name[agent], self.source(agent)
        return sorted({float(sc["delta"]) for spec in self.cfg.maps
                       if "delta" in (sc := a.sailed_scenario(spec, src))})

    def plan_shape(self, agent: str, map_id: str) -> dict:
        """The window MDP an agent's plans recorded on a map (the episode meta ``plan``,
        ``viewer.planrecords.PlanRecords.summary``): ``step_hours``, ``window_h``, ``window_steps``, ``n_headings``,
        ``samples_side``, ``est_dt_s``, ``cells``, ``device``; {} without plan records."""
        for e in self._eps(map_id, agent):
            p = loads(e.get("plan")) or {}
            if p.get("window_steps") is not None:
                return p
        return {}

    def devices(self, agent: str) -> str:
        """Where an agent's window MDPs were built (``plan`` ``device``), over all its episodes."""
        if "plan" not in self.episodes.columns:
            return ""
        plans = [loads(v) or {} for v in self.episodes.filter(pl.col("agent") == agent)["plan"].to_list() if v]
        return ", ".join(sorted({str(p["device"]) for p in plans if p.get("device")}))

    def _dp(self, agent: str, metric: str, map_id: str = "all") -> tuple[float, int]:
        d = self.paired.filter((pl.col("agent") == agent) & (pl.col("metric") == metric) & (pl.col("map") == map_id))
        return (float("nan"), 0) if d.is_empty() else (float(d["delta"][0]), int(d["pairs"][0]))

    def _best(self, agents: list[str], m: dict) -> str | None:
        """The agent with the highest success rate, then the shortest mean time."""
        have = [a for a in agents if a in m]
        if not have:
            return None
        return min(have, key=lambda a: result_key(m[a]))

    def _rules(self) -> tuple[int, ...]:
        """Rows with a rule above them: between the groups (now, earlier, baselines)."""
        return tuple(sorted({i for i in (len(self.current), len(self.own)) if 0 < i < len(self.agents)}))

    @cached_property
    def decimals(self) -> dict[str, int]:
        """Decimals per metric, the same in every table: 2 for rates and values up to 1, else 1."""
        out = {}
        for name in self.metrics:
            v = self.per_map.filter(pl.col("metric") == name)["mean"].to_numpy()
            v = np.abs(v[np.isfinite(v)])
            out[name] = 2 if REGISTRY[name].binary or (v.size and v.max() <= 1) else 1
        return out

    def _num(self, name: str, x: float | None) -> str:
        return "–" if x is None or not math.isfinite(x) else f"{x:.{self.decimals[name]}f}"

    def crashes(self) -> list[dict]:
        return self.episodes.filter(pl.col("status") == "error").to_dicts()

    def worst(self, k: int, by: str) -> list[dict]:
        """The ``k`` worst policy episodes by metric ``by`` (failures first)."""
        m = REGISTRY[by]
        df = self.ep_metrics.filter(pl.col("agent") == POLICY).with_columns(
            (pl.col("outcome") == "success").alias("_ok"))
        desc = m.higher_is_better is False
        df = df.sort(["_ok", by, "map", "start", "seed"], descending=[False, desc, False, False, False],
                     nulls_last=True)
        keys = df.head(k).select(["map", "start", "seed", by]).to_dicts()
        eps = {(e["map"], e["start"], e["seed"]): e
               for e in self.episodes.filter(pl.col("agent") == POLICY).to_dicts()}
        return [dict(eps[(r["map"], r["start"], r["seed"])], rank_value=r[by]) for r in keys]

    def agent_table(self) -> pl.DataFrame:
        """name, label, group (policy / earlier / baseline), commit and colour of every agent."""
        return pl.DataFrame([dict(name=a, label=self.label(a), group=self.by_name[a].group,
                                  commit=self.commit(a), color=self.colors[a]) for a in self.agents])
