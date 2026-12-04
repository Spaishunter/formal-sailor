"""Tables and figures of the evaluation report, for the cells of
``report/report.qmd``. Reads only the output folder (``run.json``,
``metrics/*.parquet``, ``rollouts/``, ``maps/resolved.json``)."""

from __future__ import annotations

import json
import math
import textwrap
from functools import cached_property
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import polars as pl
import yaml

from ..engine.environment import Environment
from ..engine.saildrone import SaildroneHull
from ..utils.maps import load_map
from ..utils.plotting import draw_land
from .config import POLICY
from .metrics import REGISTRY

# Okabe-Ito: distinguishable with colour-vision deficiencies; the policy is first
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]
#: the top-5 paths, best darkest (one blue, light to dark)
RANKS = ["#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7"]


# short column heads of the built-in metrics; others use their name
HEADS = {"success_rate": "Success", "loss_rate": "Loss", "time_to_goal": "Time", "path_length": "Path",
         "checkpoint_hits": "Checkpoints", "final_damage": "Damage", "mean_sog": "Speed"}
_TEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
        "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def tex(s: object) -> str:
    """Plain text, escaped for LaTeX."""
    return "".join(_TEX.get(c, c) for c in str(s))


def raw_latex(body: str) -> str:
    """A raw LaTeX block for an ``output: asis`` cell."""
    return "\n```{=latex}\n" + body + "\n```\n"


def tabular(head: list[str], rows: list[list[str]], align: str | None = None,
            rules: tuple[int, ...] = ()) -> str:
    """A booktabs table of ready LaTeX cells, one line per row, shrunk to the
    text width if it is wider (``\\fittable``, defined in the report's header).
    ``rules``: row indices with a thin rule above them."""
    lines = [" & ".join(head) + r" \\"]
    lines.append(r"\midrule")
    for i, r in enumerate(rows):
        if i in rules:
            lines.append(r"\midrule")
        lines.append(" & ".join(r) + r" \\")
    al = align or "l" + "r" * (len(head) - 1)
    return raw_latex("\\begin{center}\\small\\fittable{\\begin{tabular}{@{}" + al + "@{}}\n\\toprule\n"
                     + "\n".join(lines) + "\n\\bottomrule\n\\end{tabular}}\\end{center}")


def rank_marks(values: list[str], higher_is_better: bool | None) -> list[str]:
    """``"best"``, ``"second"`` or ``""`` per shown value. Equal shown values
    share their mark. Nothing is marked without a direction or if all are equal, and
    with only two different values the worse one is not called second best."""
    nums = [None if v == "–" else float(v) for v in values]
    order = sorted({n for n in nums if n is not None}, reverse=bool(higher_is_better))
    if higher_is_better is None or len(order) < 2:
        return [""] * len(values)
    return ["best" if n == order[0] else "second" if len(order) > 2 and n == order[1] else "" for n in nums]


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
        # our own policies (policy folders) first, then the baseline controllers
        self.own = [POLICY] + [b["name"] for b in self.cfg["baselines"] if b.get("policy")]
        self.baselines = [b["name"] for b in self.cfg["baselines"] if not b.get("policy")]
        self.agents = self.own + self.baselines
        self.colors = {a: PALETTE[i % len(PALETTE)] for i, a in enumerate(self.agents)}
        self.styles = {a: ("-", "--", ":")[i // len(PALETTE) % 3] for i, a in enumerate(self.agents)}
        self.maps = json.loads((self.out / "maps" / "resolved.json").read_text(encoding="utf-8"))

    def label(self, agent: str) -> str:
        if agent == POLICY:
            return f"policy ({Path(self.run['policy']).name})"
        b = next(b for b in self.cfg["baselines"] if b["name"] == agent)
        return agent if b.get("controller") in (None, agent) else f"{agent} ({b['controller']})"

    # --- run information -------------------------------------------------------------
    def run_table(self) -> str:
        """The few facts at the start: git commit, version, planner, date, configuration."""
        r = self.run
        per = sum(len(m["seeds"]) * len(m["starts"] or [None]) for m in self.cfg["maps"])
        dirty = " (uncommitted changes)" if r["git"]["dirty"] else ""
        rows = [("Git commit", r["git"]["commit"][:10] + dirty), ("Version", r["version"]),
                ("Planner", f"{r['source']}, {'/'.join(Path(r['policy']).parts[-2:])}"),
                ("Date", r["date_utc"]),
                ("Configuration", f"{Path(r['config_path']).name}: {len(self.cfg['maps'])} maps, "
                                  f"{len(self.agents)} policies, {per} episodes each")]
        return tabular(["Run", ""], [[tex(a), tex(b)] for a, b in rows], "ll")

    def details_table(self) -> str:
        r = self.run
        c = r["counts"]
        rows = [("Commit", r["git"]["commit"]), ("Config sha256", r["config_hash"]),
                ("Engine + planner code sha256", r["code_hash"]),
                ("Python / platform", f"{r['python']} / {r['platform']}"), ("Workers", r["workers"]),
                ("Report made", r.get("report_date_utc", r["date_utc"])),
                ("Stage times", ", ".join(f"{k} {v:.0f} s" for k, v in r["stage_s"].items())),
                ("Episodes", f"{c.get('ran', 0)} sailed, {c.get('cached', 0)} from the baseline cache, "
                             f"{c.get('reused', 0)} (agent, map) groups reused, "
                             f"{c.get('errors', 0)} crashed")]
        return tabular(["Item", "Value"], [[tex(a), tex(b)] for a, b in rows], "ll")

    def maps_table(self) -> str:
        rows = []
        for m in self.cfg["maps"]:
            st = m["starts"]
            rows.append([tex(m["id"]), tex(m["sha256"][:16]), str(len(m["seeds"])), str(len(st) if st else 1),
                         tex(f"{st[0][:10]} to {st[-1][:10]}" if st else "policy default"),
                         tex("scenario" if m["time_limit_h"] is None else f"{m['time_limit_h']:.0f}")])
        return tabular(["Map", "sha256", "Seeds", "Starts", "First and last start", "Limit [h]"], rows, "llrrlr")

    # --- metric tables: policies in rows, metrics in columns ---------------------------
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

    def _heads(self) -> list[str]:
        arrow = {True: r" $\uparrow$", False: r" $\downarrow$", None: ""}
        return [tex(HEADS.get(n, n.replace("_", " "))) + (f" [{tex(REGISTRY[n].unit)}]" if REGISTRY[n].unit else "")
                + arrow[REGISTRY[n].higher_is_better] for n in self.metrics]

    def _rows_of(self, map_id: str | None) -> pl.DataFrame:
        return self.summary if map_id is None else self.per_map.filter(pl.col("map") == map_id)

    def metric_table(self, map_id: str | None = None) -> str:
        """Means over the episodes (``map_id`` None = all maps): best value per
        column bold, second best underlined, by the values as shown."""
        df = self._rows_of(map_id)
        cols = []
        for name in self.metrics:
            d = {r["agent"]: r["mean"] for r in df.filter(pl.col("metric") == name).iter_rows(named=True)}
            vals = [self._num(name, d.get(a)) for a in self.agents]
            wrap = {"best": r"\textbf{%s}", "second": r"\underline{%s}", "": "%s"}
            cols.append([wrap[m] % v for v, m in zip(vals, rank_marks(vals, REGISTRY[name].higher_is_better))])
        rows = [[tex(self.label(a))] + [c[i] for c in cols] for i, a in enumerate(self.agents)]
        return tabular(["Policy"] + self._heads(), rows,
                       rules=(len(self.own),) if self.baselines else ())

    def interval_table(self, map_id: str | None = None) -> str:
        """The 95 % intervals behind ``metric_table`` (Wilson for rates, bootstrap otherwise)."""
        df = self._rows_of(map_id)
        rows = []
        for a in self.agents:
            d = {r["metric"]: r for r in df.filter(pl.col("agent") == a).iter_rows(named=True)}
            rows.append([tex(self.label(a))] + [
                "–" if n not in d or not math.isfinite(d[n]["ci_low"])
                else f"{self._num(n, d[n]['ci_low'])} to {self._num(n, d[n]['ci_high'])}" for n in self.metrics])
        return tabular(["Policy"] + self._heads(), rows)

    def outcomes_table(self) -> str:
        n = {(r["agent"], r["outcome"]): r["len"]
             for r in self.episodes.group_by(["agent", "outcome"]).len().iter_rows(named=True)}
        kinds = sorted({o for _, o in n})
        return tabular(["Policy"] + [tex(k) for k in kinds],
                       [[tex(self.label(a))] + [str(n.get((a, k), 0)) for k in kinds] for a in self.agents])

    def episodes_table(self, per_table: int = 7) -> str:
        """Every episode, one row per (map, start, seed): outcome letter and hours."""
        eps = {(e["map"], e["start"], e["seed"], e["agent"]): e for e in self.episodes.to_dicts()}
        keys = sorted({k[:3] for k in eps})
        out = []
        for i in range(0, len(self.agents), per_table):
            ags = self.agents[i:i + per_table]
            head = " & ".join(["Map", "Start", "Seed"] + [tex(a) for a in ags]) + r" \\"
            body = []
            for mp, st, seed in keys:
                cells = []
                for a in ags:
                    e = eps.get((mp, st, seed, a))
                    cells.append("" if e is None else "error" if e["status"] == "error"
                                 else f"{tex(e['outcome'][:1].upper())} {e['hours']:.1f}")
                body.append(" & ".join([tex(mp), tex(st[:10]), str(seed)] + cells) + r" \\")
            out.append(raw_latex("{\\scriptsize\\setlength{\\tabcolsep}{4pt}\\begin{longtable}{@{}llr" + "r" * len(ags)
                                 + "@{}}\n\\toprule\n" + head + "\n\\midrule\\endhead\n\\bottomrule\\endfoot\n"
                                 + "\n".join(body) + "\n\\end{longtable}}"))
        return "\n".join(out)

    def worst_table(self, k: int, by: str) -> str:
        rows = []
        for e in self.worst(k, by):
            ev = json.loads(e["events"]) if isinstance(e["events"], str) else e["events"]
            rows.append([tex(e["map"]), tex(e["start"][:10]), str(e["seed"]),
                         tex(e["outcome"] + (f" ({e['lost_reason']})" if e["lost_reason"] else "")),
                         f"{e['k_final']}/{e['n_checkpoints']}", f"{e['hours']:.1f}", tex(ev[-1] if ev else "–")])
        return tabular(["Map", "Start", "Seed", "Outcome", "Checkpoints", "Hours", "Last event"], rows,
                       "llrlrrl") if rows else "No policy episodes to rank."

    # --- which policy is best ----------------------------------------------------------
    def best(self, map_id: str, agents: list[str]) -> str | None:
        """The best of ``agents`` on a map: most successes, then fewest losses,
        then the shortest mean time of the successes."""
        def score(a: str):
            e = self.episodes.filter((pl.col("map") == map_id) & (pl.col("agent") == a) & (pl.col("status") == "ok"))
            ok = e.filter(pl.col("outcome") == "success")
            n = max(e.height, 1)
            return (-ok.height / n, e.filter(pl.col("outcome") == "lost").height / n,
                    ok["hours"].mean() if ok.height else math.inf)
        return min(agents, key=score) if agents else None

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

    def _traj(self, rel: str, columns=("x_km", "y_km")) -> pl.DataFrame:
        return pl.read_parquet(self.out / "rollouts" / rel, columns=list(columns))

    def _marks(self, ax, ep: dict) -> None:
        cps = json.loads(ep["checkpoints"]) if isinstance(ep["checkpoints"], str) else ep["checkpoints"]
        base = json.loads(ep["base"]) if isinstance(ep["base"], str) else ep["base"]
        for i, (x, y) in enumerate(cps or [], 1):
            ax.plot(x, y, "o", ms=11, mfc="white", mec="black", mew=1.2, zorder=5)
            ax.text(x, y, str(i), ha="center", va="center", fontsize=7, zorder=6)
        if base:
            ax.plot(*base, "s", ms=8, color="black", zorder=5, label="base")

    def route_agents(self, map_id: str) -> list[str]:
        """The best own policy and the best baseline on the map."""
        return [a for a in (self.best(map_id, self.own), self.best(map_id, self.baselines)) if a]

    def _eps(self, map_id: str, agent: str | None = None) -> list[dict]:
        df = self.episodes.filter((pl.col("map") == map_id) & (pl.col("status") == "ok"))
        return (df if agent is None else df.filter(pl.col("agent") == agent)).to_dicts()

    def reference_mission(self, map_id: str) -> tuple[str | None, int] | None:
        """(start, seed) of the mission view 1 shows: the config's first departure
        and first seed, so every agent sails the same weather and damage draws."""
        spec = next(m for m in self.cfg["maps"] if m["id"] == map_id)
        start = (spec.get("starts") or [None])[0]
        seeds = spec["seeds"]
        seed = int(str(seeds).split("..")[0]) if isinstance(seeds, str) else int(seeds[0])
        keys = {(e["start"], e["seed"]) for e in self._eps(map_id)}
        return (start, seed) if (start, seed) in keys else (min(keys, key=str) if keys else None)

    def top_episodes(self, map_id: str, k: int = 5) -> list[dict]:
        """The ``k`` best episodes of the evaluated policy: successes first, then the
        most checkpoints, then the shortest time."""
        return sorted(self._eps(map_id, POLICY), key=lambda e: (
            e["outcome"] != "success", -(e["k_final"] or 0), e["hours"], str(e["start"]), e["seed"]))[:k]

    def hazard(self, map_id: str) -> np.ndarray:
        """Damage events per hour [t, y, x] for the Saildrone, from gusts and waves
        (the beam-sea term, which depends on the heading, left out)."""
        env, v = self.env(map_id), SaildroneHull
        wave = np.nan_to_num(env.wave_height)
        return (v.damage_base_per_h + v.damage_gust_coeff * np.maximum(env.wind_gusts - v.damage_gust_limit_mps, 0) ** 2
                + v.damage_wave_coeff * np.maximum(wave - v.damage_wave_limit_m, 0) ** 2)

    def worst_hour(self, map_id: str) -> int:
        """Time index at which the sea of the map is most hazardous, within the hours
        the episodes were at sea."""
        env, eps = self.env(map_id), self._eps(map_id)
        dep = [env.seconds_since_start(np.datetime64(e["departure"])) for e in eps]
        lo = env.time_index(min(dep)) if dep else 0
        hi = env.time_index(max(d + e["hours"] * 3600.0 for d, e in zip(dep, eps))) if dep else env.t_s.size - 1
        total = np.where(env.land, 0.0, self.hazard(map_id)[lo:hi + 1]).sum(axis=(1, 2))
        return lo + int(np.argmax(total))

    def exposure(self, map_id: str, k: int = 10) -> list[dict]:
        """The ``k`` points of the evaluated policy's tracks with the highest hazard,
        at most one per episode and cell."""
        env, haz, pts = self.env(map_id), self.hazard(map_id), []
        for e in self._eps(map_id, POLICY):
            t = self._traj(e["traj"], ("t_s", "x_km", "y_km"))[::5]
            x, y, ts = t["x_km"].to_numpy(), t["y_km"].to_numpy(), t["t_s"].to_numpy()
            h = env.half_extent_km
            ix = np.clip(((x + h) // env.cell_km).astype(int), 0, env.x_km.size - 1)
            iy = np.clip(((y + h) // env.cell_km).astype(int), 0, env.y_km.size - 1)
            ti = np.clip(np.searchsorted(env.t_s, ts, side="right") - 1, 0, env.t_s.size - 1)
            rate = haz[ti, iy, ix]
            seen = set()
            for j in np.argsort(-rate):
                if (iy[j], ix[j]) in seen:
                    continue
                seen.add((iy[j], ix[j]))
                pts.append(dict(x=x[j], y=y[j], rate=float(rate[j]), hour=float((ts[j] - ts[0]) / 3600.0),
                                start=e["start"], seed=e["seed"]))
                if len(seen) >= k:
                    break
        return sorted(pts, key=lambda p: -p["rate"])[:k]

    def _frame(self, ax, map_id: str, title: str) -> None:
        env = self.env(map_id)
        draw_land(ax, env)
        h = env.half_extent_km
        ax.set(xlim=(-h, h), ylim=(-h, h), aspect="equal")
        ax.set_title(title, fontsize=8, loc="left")
        ax.tick_params(labelsize=6)
        eps = self._eps(map_id)
        if eps:
            self._marks(ax, eps[0])

    def _path(self, ax, e: dict, color: str, lw: float, ls: str = "-", alpha: float = 0.9, z: float = 3) -> None:
        t = self._traj(e["traj"])
        ax.plot(t["x_km"].to_numpy(), t["y_km"].to_numpy(), color=color, ls=ls, lw=lw, alpha=alpha, zorder=z)
        ax.plot(t["x_km"][-1], t["y_km"][-1], "x" if e["outcome"] == "lost" else ".", color=color, ms=6, zorder=z + 1)

    def route_plot(self, map_id: str):
        """Four views of the paths on a map: (a) every agent once, on one mission; (b) the
        top 5 episodes of the evaluated policy; (c) all its episodes; (d) the hazard at
        the most hazardous hour with its 10 most exposed track points."""
        fig, axes = plt.subplots(2, 2, figsize=(7.2, 8.0))
        (a, b), (c, d) = axes
        ref = self.reference_mission(map_id)
        when = "" if ref is None else f"{ref[0] or 'default start'}, seed {ref[1]}"
        self._frame(a, map_id, f"(a) Every policy, one mission ({when})")
        for ag in reversed(self.agents):
            for e in self._eps(map_id, ag):
                if ref and (e["start"], e["seed"]) == ref:
                    own = ag in self.own
                    self._path(a, e, self.colors[ag], 1.8 if own else 1.1, self.styles[ag], z=4 if own else 3)
        self._frame(b, map_id, "(b) Top 5 episodes of the policy")
        top = self.top_episodes(map_id)
        for i, e in reversed(list(enumerate(top))):
            self._path(b, e, RANKS[i], 1.6, z=4 + (5 - i) / 10)
        b.legend(handles=[plt.Line2D([], [], color=RANKS[i], lw=2, label=f"{i + 1}. {e['outcome']}, {e['hours']:.0f} h"
                                     + f" ({(e['start'] or '')[:10]} s{e['seed']})") for i, e in enumerate(top)],
                 fontsize=5.5, loc="lower left", frameon=True, framealpha=0.85)
        self._frame(c, map_id, "(c) All episodes of the policy")
        for e in self._eps(map_id, POLICY):
            self._path(c, e, self.colors[POLICY], 0.9, alpha=0.45)
        env, ti = self.env(map_id), self.worst_hour(map_id)
        haz = np.where(env.land, np.nan, self.hazard(map_id)[ti])
        base = SaildroneHull.damage_base_per_h
        d.imshow(haz, origin="lower", extent=(-env.half_extent_km, env.half_extent_km) * 2, cmap="Oranges",
                 vmin=0, vmax=max(float(np.nanmax(haz)), 0.5), zorder=1)
        self._frame(d, map_id, f"(d) Hazard at its worst, {str(env.times[ti])[:16]}")
        if np.nanmax(haz) <= 10 * base:
            d.text(0.5, 0.5, "no damaging weather on this map", transform=d.transAxes, ha="center", fontsize=7, color="0.3")
        pts = [p for p in self.exposure(map_id) if p["rate"] > 10 * base]
        for i, p in enumerate(pts, 1):
            d.plot(p["x"], p["y"], "o", ms=9, mfc="black", mec="white", zorder=6)
            d.text(p["x"], p["y"], str(i), color="white", fontsize=5.5, ha="center", va="center", zorder=7)
        if not pts:
            d.text(0.5, 0.94, "the policy never met damaging weather", transform=d.transAxes, ha="center",
                   fontsize=7, color="0.3")
        sm = plt.cm.ScalarMappable(cmap="Oranges", norm=plt.Normalize(0, max(float(np.nanmax(haz)), 0.5)))
        cb = fig.colorbar(sm, ax=d, fraction=0.04, pad=0.02)
        cb.set_label("damage events per hour", fontsize=6)
        cb.ax.tick_params(labelsize=6)
        hs = [plt.Line2D([], [], color=self.colors[ag], ls=self.styles[ag], lw=2, label=self.label(ag))
              for ag in self.agents]
        hs += [plt.Line2D([], [], color="black", marker="s", ls="", ms=6, label="base"),
               plt.Line2D([], [], color="black", marker="x", ls="", ms=6, label="lost"),
               plt.Line2D([], [], color="black", marker="o", ls="", ms=6, label="most exposed points (d)")]
        # the attribution is required; wrapped, because a long one would widen the figure
        lines = textwrap.wrap(env.attribution, 170)
        fig.text(0.99, 0.0, "\n".join(lines), ha="right", va="bottom", fontsize=5, color="0.4")
        y = 0.01 + 0.012 * len(lines)                        # the legend sits above it
        fig.legend(handles=hs, loc="lower center", ncol=4, fontsize=6.5, frameon=False, bbox_to_anchor=(0.5, y))
        fig.tight_layout(rect=(0, y + 0.01 + 0.022 * math.ceil(len(hs) / 4), 1, 1))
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
                mean = np.array([s[a]["mean"] for a in self.agents])
                lo = np.array([s[a]["ci_low"] for a in self.agents])
                hi = np.array([s[a]["ci_high"] for a in self.agents])
                ax.bar(x, mean, color=[self.colors[a] for a in self.agents], width=0.6)
                ax.errorbar(x, mean, yerr=[mean - lo, hi - mean], fmt="none", ecolor="black", capsize=3, lw=1)
                ax.set_ylim(0, 1.05)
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
