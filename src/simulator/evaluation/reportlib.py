"""Tables and figures of the evaluation report, for the cells of
``report/report.qmd``. Reads only the output folder (``run.json``,
``metrics/*.parquet``, ``rollouts/``, ``maps/resolved.json``)."""

from __future__ import annotations

import json
import math
from functools import cached_property
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import polars as pl
import yaml

from ..engine.environment import Environment
from ..utils.maps import load_map
from ..utils.plotting import credit, draw_land
from .config import POLICY
from .metrics import REGISTRY

# Okabe-Ito: distinguishable with colour-vision deficiencies; the policy is first
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]


def md_escape(s: object) -> str:
    return str(s).replace("|", "\\|").replace("*", "\\*").replace("_", "\\_")


def md_table(df: pl.DataFrame, align: str | None = None) -> str:
    """A polars frame as a Markdown pipe table (cells are used as they are)."""
    cols = df.columns
    al = align or "l" + "r" * (len(cols) - 1)
    sep = ["---:" if a == "r" else ":---" for a in al]
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join(sep) + "|"]
    for row in df.iter_rows():
        out.append("| " + " | ".join("" if v is None else str(v) for v in row) + " |")
    return "\n".join(out)


def fmt(x: float, unit: str = "", binary: bool = False) -> str:
    if x is None or not math.isfinite(x):
        return "–"
    if binary:
        return f"{100 * x:.1f} %"
    a = abs(x)
    return f"{x:.0f}" if a >= 100 else f"{x:.1f}" if a >= 10 else f"{x:.2f}"


class Report:
    def __init__(self, out: str | Path):
        self.out = Path(out)
        self.run = json.loads((self.out / "run.json").read_text(encoding="utf-8"))
        self.cfg = yaml.safe_load((self.out / "config.resolved.yaml").read_text(encoding="utf-8"))
        m = self.out / "metrics"
        self.summary = pl.read_parquet(m / "summary.parquet")
        self.per_map = pl.read_parquet(m / "per_map.parquet")
        self.episodes = pl.read_parquet(m / "episodes.parquet")
        self.ep_metrics = pl.read_parquet(m / "episode_metrics.parquet")
        self.metrics = self.cfg["metrics"]
        self.agents = [POLICY] + [b["name"] for b in self.cfg["baselines"]]
        self.colors = {a: PALETTE[i % len(PALETTE)] for i, a in enumerate(self.agents)}
        self.maps = json.loads((self.out / "maps" / "resolved.json").read_text(encoding="utf-8"))

    def label(self, agent: str) -> str:
        if agent == POLICY:
            return f"policy ({Path(self.run['policy']).name})"
        b = next(b for b in self.cfg["baselines"] if b["name"] == agent)
        return agent if b.get("controller") in (None, agent) else f"{agent} ({b['controller']})"

    # --- tables ----------------------------------------------------------------------
    def metadata(self) -> str:
        r = self.run
        rows = [("policy", r["policy"]),
                ("git commit", f"{r['git']['commit']}{' (uncommitted changes)' if r['git']['dirty'] else ''}"),
                ("config", f"{r['config_path']}, sha256 {r['config_hash'][:16]}…"),
                ("formal-sailor", f"{r['version']}, engine + planner code sha256 {r['code_hash'][:16]}…"),
                ("python / platform", f"{r['python']} / {r['platform']}"),
                ("date (UTC)", r["date_utc"]),
                ("runtime", ", ".join(f"{k} {v:.1f} s" for k, v in r["stage_s"].items())),
                ("workers", str(r["workers"])),
                ("episodes", f"{r['counts'].get('ran', 0)} sailed, {r['counts'].get('reused', 0)} "
                             f"(agent, map) groups reused, {r['counts'].get('errors', 0)} crashed")]
        for mp in self.cfg["maps"]:
            seeds = mp["seeds"]
            rows.append((f"map {mp['id']}",
                         f"sha256 {mp['sha256'][:16]}…, seeds {seeds[0]}..{seeds[-1]} ({len(seeds)}), "
                         f"starts {', '.join(mp['starts']) if mp['starts'] else 'policy default'}, "
                         f"time limit {mp['time_limit_h'] or 'scenario'} h"))
        df = pl.DataFrame({"": [md_escape(a) for a, _ in rows], "value": [md_escape(b) for _, b in rows]})
        return md_table(df, "ll")

    def _cell(self, r: dict) -> str:
        m = REGISTRY[r["metric"]]
        s = fmt(r["mean"], m.unit, m.binary)
        if math.isfinite(r["ci_low"]):
            s += f" ({fmt(r['ci_low'], m.unit, m.binary)}–{fmt(r['ci_high'], m.unit, m.binary)})"
        if r["best"]:
            s = f"**{s}**"
        if r["marker"]:
            s += "\\" + "\\".join(r["marker"])
        return s

    def metric_table(self, df: pl.DataFrame) -> str:
        rows = []
        for name in self.metrics:
            m = REGISTRY[name]
            d = {r["agent"]: r for r in df.filter(pl.col("metric") == name).iter_rows(named=True)}
            unit = " [%]" if m.binary else f" [{m.unit}]" if m.unit else ""
            rows.append({"metric": md_escape(name) + unit,
                         **{md_escape(self.label(a)): self._cell(d[a]) for a in self.agents if a in d}})
        return md_table(pl.DataFrame(rows))

    def summary_table(self) -> str:
        return self.metric_table(self.summary)

    def per_map_tables(self) -> list[tuple[str, str]]:
        return [(mp, self.metric_table(self.per_map.filter(pl.col("map") == mp)))
                for mp in sorted(self.per_map["map"].unique().to_list())]

    def tests_table(self) -> str:
        rows = []
        for r in self.summary.filter(pl.col("agent") != POLICY).iter_rows(named=True):
            m = REGISTRY[r["metric"]]
            rows.append({"metric": md_escape(r["metric"]), "baseline": md_escape(self.label(r["agent"])),
                         "pairs": str(r["pairs"]),
                         "test": "McNemar (exact)" if m.binary else "Wilcoxon signed-rank",
                         "p": "–" if not math.isfinite(r["p_value"]) else f"{r['p_value']:.3g}",
                         "": "\\" + "\\".join(r["marker"]) if r["marker"] else ""})
        return md_table(pl.DataFrame(rows), "llrlrl") if rows else "_No baselines._"

    def outcomes_table(self) -> str:
        df = (self.episodes.group_by(["agent", "outcome"]).len()
              .pivot(on="outcome", index="agent", values="len").fill_null(0))
        order = {a: i for i, a in enumerate(self.agents)}
        df = df.with_columns(pl.col("agent").replace_strict(order, return_dtype=pl.Int32).alias("_o")) \
               .sort("_o").drop("_o")
        df = df.with_columns(pl.col("agent").map_elements(lambda a: md_escape(self.label(a)),
                                                          return_dtype=pl.Utf8))
        return md_table(df.select([pl.col(c).cast(pl.Utf8) for c in df.columns]))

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

    # --- figures ---------------------------------------------------------------------
    @cached_property
    def _envs(self) -> dict[str, Environment]:
        return {}

    def env(self, map_id: str) -> Environment:
        if map_id not in self._envs:
            self._envs[map_id] = Environment(load_map(self.maps[map_id]["path"]))
        return self._envs[map_id]

    def _traj(self, rel: str) -> pl.DataFrame:
        return pl.read_parquet(self.out / "rollouts" / rel, columns=["x_km", "y_km"])

    def _marks(self, ax, ep: dict) -> None:
        cps = json.loads(ep["checkpoints"]) if isinstance(ep["checkpoints"], str) else ep["checkpoints"]
        base = json.loads(ep["base"]) if isinstance(ep["base"], str) else ep["base"]
        for i, (x, y) in enumerate(cps or [], 1):
            ax.plot(x, y, "o", ms=11, mfc="white", mec="black", mew=1.2, zorder=5)
            ax.text(x, y, str(i), ha="center", va="center", fontsize=7, zorder=6)
        if base:
            ax.plot(*base, "s", ms=8, color="black", zorder=5, label="base")

    def route_plot(self, map_id: str, episodes: list[dict] | None = None, size=(6.2, 5.6)):
        """Every episode of every agent on the map (policy drawn last, on top),
        checkpoints numbered in order, the base as a black square."""
        env = self.env(map_id)
        fig, ax = plt.subplots(figsize=size)
        draw_land(ax, env)
        eps = episodes if episodes is not None else self.episodes.filter(
            (pl.col("map") == map_id) & (pl.col("status") == "ok")).to_dicts()
        for a in reversed(self.agents):
            mine = [e for e in eps if e["agent"] == a]
            for j, e in enumerate(mine):
                t = self._traj(e["traj"])
                ax.plot(t["x_km"].to_numpy(), t["y_km"].to_numpy(), color=self.colors[a],
                        lw=1.8 if a == POLICY else 1.0, alpha=0.9 if len(mine) == 1 else 0.5,
                        label=self.label(a) if j == 0 else None, zorder=4 if a == POLICY else 3)
                ax.plot(t["x_km"][-1], t["y_km"][-1], "x" if e["outcome"] == "lost" else ".",
                        color=self.colors[a], ms=7, zorder=4)
        if eps:
            self._marks(ax, eps[0])
        h = env.half_extent_km
        ax.set(xlim=(-h, h), ylim=(-h, h), xlabel="x [km]", ylabel="y [km]", aspect="equal")
        ax.legend(fontsize=7, loc="upper left", framealpha=0.85)
        credit(fig, env)
        fig.tight_layout()
        return fig

    def distribution_plots(self):
        """One panel per metric: box plot with the episodes as points for
        continuous metrics, rate with its 95 % interval for 0/1 metrics."""
        n = len(self.metrics)
        cols = 2 if n > 1 else 1
        rows = math.ceil(n / cols)
        fig, axes = plt.subplots(rows, cols, figsize=(6.4, 2.3 * rows), squeeze=False)
        rng = np.random.default_rng(0)
        x = np.arange(len(self.agents))
        for ax, name in zip(axes.flat, self.metrics):
            m = REGISTRY[name]
            if m.binary:
                s = {r["agent"]: r for r in self.summary.filter(pl.col("metric") == name).iter_rows(named=True)}
                mean = np.array([100 * s[a]["mean"] for a in self.agents])
                lo = np.array([100 * s[a]["ci_low"] for a in self.agents])
                hi = np.array([100 * s[a]["ci_high"] for a in self.agents])
                ax.bar(x, mean, color=[self.colors[a] for a in self.agents], width=0.6)
                ax.errorbar(x, mean, yerr=[mean - lo, hi - mean], fmt="none", ecolor="black", capsize=3, lw=1)
                ax.set_ylim(0, 105)
                ax.set_ylabel("%")
            else:
                data = [self.ep_metrics.filter(pl.col("agent") == a)[name].drop_nans().drop_nulls().to_numpy()
                        for a in self.agents]
                keep = [i for i, d in enumerate(data) if d.size]
                if keep:
                    bp = ax.boxplot([data[i] for i in keep], positions=x[keep], widths=0.55,
                                    patch_artist=True, showfliers=False)
                    for i, patch in zip(keep, bp["boxes"]):
                        patch.set(facecolor=self.colors[self.agents[i]], alpha=0.35)
                    for i in keep:
                        ax.plot(x[i] + rng.uniform(-0.15, 0.15, data[i].size), data[i], ".",
                                color=self.colors[self.agents[i]], ms=3)
                ax.set_ylabel(m.unit)
            ax.set_title(name, fontsize=9)
            ax.set_xticks(x, self.agents, rotation=30, ha="right", fontsize=7)
            ax.tick_params(axis="y", labelsize=7)
            ax.grid(axis="y", lw=0.4, alpha=0.5)
        for ax in list(axes.flat)[n:]:
            ax.axis("off")
        fig.tight_layout()
        return fig
