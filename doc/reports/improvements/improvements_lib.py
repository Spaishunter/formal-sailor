"""Helpers for ``improvements.qmd``: read ``sailor-rhplan run`` output folders,
count the states of their window MDPs and build the tables and figures that
compare each planner improvement with the baseline.

A result folder is what ``run_rh_pipeline`` writes: ``summary.json``,
``missions.csv``, ``windows.csv`` and the cached window MDPs under
``models/<kind>_<hash>/*.npz``. Nothing here re-runs the planner; the cached
models are only opened for their ``meta`` and their sparsity (``indptr``).
"""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from IPython.display import Markdown, display

from planners.rhplan.config import RHScenario

ROOT = Path(__file__).resolve().parents[3]       # doc/reports/improvements -> repo


# --------------------------------------------------------------------------- loading

@dataclass
class Run:
    """One result folder."""

    key: str
    label: str
    path: Path
    summary: dict
    sc: RHScenario
    missions: pd.DataFrame
    windows: pd.DataFrame
    models: pd.DataFrame          # one row per cached window MDP
    n_damage: int
    n_cells: int

    @property
    def rep_model(self) -> pd.Series:
        """The window MDP the state counts are taken from: the first issue time,
        built for the base cell when models are per cell."""
        m = self.models.sort_values("issue")
        if "origin" in m and m["origin"].notna().any():
            base = m[m["origin"] == m["base"]]
            if len(base):
                m = base
        return m.iloc[0]


def _model_row(f: Path) -> dict:
    z = np.load(f, allow_pickle=False)
    meta = ast.literal_eval(str(z["meta"]))
    H = int(z["horizon"])
    nnz = np.array([int(z[f"T{t}_indptr"][-1]) for t in range(H)])
    rows = np.array([int(z[f"T{t}_shape"][0]) for t in range(H)])
    return dict(file=f.name, issue=str(z["issue"]), base=int(z["base"]), n_cells=int(z["n_cells"]),
                n_damage=int(z["n_damage"]), H=H, origin=meta.get("origin"),
                rollouts=int(meta.get("rollouts", 0)), rollouts_full=int(meta.get("rollouts_full", 0)),
                seconds=float(meta.get("seconds", np.nan)), device=meta.get("device", "?"),
                groups=list(meta.get("groups", [int(z["n_cells"])] * H)),
                step_hours=list(meta.get("step_hours_list", [int(z["step_hours"])] * H)),
                est_dt_s=float(meta.get("est_dt_s", np.nan)),
                late_est_dt_s=meta.get("late_est_dt_s"),
                nnz=nnz, matrix_mb=float((nnz * 12 + (rows + 1) * 4).sum() / 1e6))


def load_run(path: str | Path, key: str | None = None, label: str | None = None) -> Run:
    path = Path(path)
    if not path.is_absolute():
        path = ROOT / path
    summary = json.loads((path / "summary.json").read_text(encoding="utf-8"))
    sc = RHScenario.from_dict(summary["scenario"])
    files = sorted((path / "models").glob("*/*.npz"))
    if not files:
        raise FileNotFoundError(f"no cached window MDPs under {path / 'models'}")
    models = pd.DataFrame([_model_row(f) for f in files])
    return Run(key=key or path.name, label=label or path.name, path=path, summary=summary, sc=sc,
               missions=pd.read_csv(path / "missions.csv"),
               windows=pd.read_csv(path / "windows.csv"),
               models=models, n_damage=int(models["n_damage"].iloc[0]),
               n_cells=int(models["n_cells"].iloc[0]))


# --------------------------------------------------------------------------- formatting

def md_table(df: pd.DataFrame, index: bool = False) -> str:
    """A pandas frame as a pipe table (no tabulate needed)."""
    if index:
        df = df.reset_index()
    cols = [str(c) for c in df.columns]
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for _, r in df.iterrows():
        out.append("| " + " | ".join("" if pd.isna(v) else str(v) for v in r.values) + " |")
    return "\n".join(out)


def show(df_or_text) -> None:
    display(Markdown(md_table(df_or_text) if isinstance(df_or_text, pd.DataFrame) else df_or_text))


def _pct(x, digits=1) -> str:
    return "" if x is None or pd.isna(x) else f"{100 * x:.{digits}f} %"


def _ci(ci) -> str:
    return "" if not ci else f"{100 * ci[0]:.0f}–{100 * ci[1]:.0f} %"


def _rel(x, ref) -> str:
    if ref in (0, None) or pd.isna(ref) or pd.isna(x):
        return ""
    return f"{x / ref - 1:+.0%}"


def _num(x, digits=0) -> str:
    return "" if x is None or pd.isna(x) else f"{x:,.{digits}f}"


# --------------------------------------------------------------------------- the report

class Report:
    """All runs of one comparison. ``variants`` maps a key to the result folder
    (relative to ``results``) and a label; ``baseline`` is one of the keys."""

    def __init__(self, results: str, baseline: str, variants: dict[str, dict], level: str = "c",
                 controller: str = "rh-policy", map_path: str | None = None):
        self.results = Path(results)
        self.baseline = baseline
        self.level, self.controller = level, controller
        self.map_path = None if map_path is None else ROOT / map_path
        self.runs: dict[str, Run] = {}
        self.missing: dict[str, str] = {}
        for key, v in variants.items():
            try:
                self.runs[key] = load_run(self.results / v["dir"], key, v.get("label", key))
            except (FileNotFoundError, OSError) as e:
                self.missing[key] = str(e)
        if baseline not in self.runs:
            raise FileNotFoundError(f"baseline {baseline!r} has no results: {self.missing.get(baseline)}")

    @property
    def base(self) -> Run:
        return self.runs[self.baseline]

    def _keys(self, keys) -> list[str]:
        keys = list(self.runs) if keys is None else list(keys)
        return [k for k in keys if k in self.runs]

    def check(self, key: str) -> bool:
        """False (and a warning in the report) when the variant has no results."""
        if key in self.runs:
            return True
        show(f"::: {{.callout-warning}}\nNo results for `{key}` yet: {self.missing.get(key, 'not registered')}\n:::")
        return False

    # ---------------------------------------------------------------- the change

    def config_diff(self, key: str) -> None:
        """The scenario settings in which a variant differs from the baseline."""
        if not self.check(key):
            return
        a, b = self.base.summary["scenario"], self.runs[key].summary["scenario"]
        rows = [dict(setting=f"`{k}`", baseline=json.dumps(a.get(k)), variant=json.dumps(b.get(k)))
                for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k) and k != "name"]
        show(pd.DataFrame(rows) if rows else "The scenario is the baseline's.")

    # ---------------------------------------------------------------- state counts

    def counts(self, key: str) -> SimpleNamespace:
        """State and cost counts of the variant's representative window MDP
        (first issue, base cell), raw numbers and formatted strings (``f_*``)."""
        r = self.runs[key]
        m, sc = r.rep_model, r.sc
        C, D, N = r.n_cells, r.n_damage, len(sc.checkpoints)
        A, S = sc.n_headings + 1, sc.samples_side ** 2
        lengths = np.array(m["step_hours"])
        H = len(lengths)
        dt = np.array([m["late_est_dt_s"] if (m["late_est_dt_s"] and t >= sc.replan_steps)
                       else m["est_dt_s"] for t in range(H)], dtype=float)
        G = np.array(m["groups"])
        per_step_states = (N + 1) * D * G                 # distinct (k, d, group) per step
        rollouts = A * D * G * S
        engine = rollouts * lengths * 3600 / dt
        ns = SimpleNamespace(
            C=C, D=D, N=N, A=A, S=S, s=sc.samples_side, K=sc.n_headings, H=H,
            delta_h=sc.step_hours, replan_steps=sc.replan_steps, window_h=int(lengths.sum()),
            lengths=lengths, dt=dt, G=G,
            states_step_full=(N + 1) * D * C,
            states_window_full=H * (N + 1) * D * C + 2,
            states_window=int(per_step_states.sum()) + 2,
            rows_step_full=A * D * C, cols=(1 << N) * D * C + 1,
            rollouts_step=rollouts, rollouts=int(rollouts.sum()),
            rollouts_meta=int(m["rollouts"]), rollouts_full=int(m["rollouts_full"]),
            engine_steps=float(engine.sum()), engine_per_rollout=lengths * 3600 / dt,
            matrix_mb=float(m["matrix_mb"]), seconds=float(m["seconds"]), device=m["device"])
        for k, v in list(vars(ns).items()):
            if isinstance(v, (int, np.integer)):
                setattr(ns, f"f_{k}", f"{v:,}")
            elif isinstance(v, float):
                setattr(ns, f"f_{k}", f"{v:,.1f}")
        ns.f_engine_steps = f"{ns.engine_steps:,.0f}"       # integer: safe inside $$ math
        ns.f_engine_M = f"{ns.engine_steps / 1e6:,.1f} M"
        ns.f_schedule = " + ".join(f"{n} × {h} h" for h, n in _runs(lengths))
        ns.f_groups = " + ".join(f"{n} × {g}" for g, n in _runs(G))
        return ns

    def state_table(self, key: str) -> None:
        """Counts of the variant next to the baseline, with the change."""
        if not self.check(key):
            return
        b, v = self.counts(self.baseline), self.counts(key)
        rows = [
            ("window steps H", b.H, v.H),
            ("step schedule", b.f_schedule, v.f_schedule),
            ("product states per window (nominal)", b.states_window_full, v.states_window_full),
            ("distinct states per window (rows that differ)", b.states_window, v.states_window),
            ("rollouts per window", b.rollouts, v.rollouts),
            ("engine steps per window", b.engine_steps, v.engine_steps),
            ("transition matrices (MB)", round(b.matrix_mb, 1), round(v.matrix_mb, 1)),
            ("build time of this model (s)", f"{b.seconds:.1f} ({b.device})", f"{v.seconds:.1f} ({v.device})"),
        ]
        out = []
        for name, x, y in rows:
            num = isinstance(x, (int, float, np.integer, np.floating)) and not isinstance(x, bool)
            out.append(dict(quantity=name, baseline=_num(x) if num else x, variant=_num(y) if num else y,
                            change=_rel(y, x) if num else ""))
        show(pd.DataFrame(out))
        if v.rollouts != v.rollouts_meta:
            show(f"*Note: the formula gives {v.rollouts:,} rollouts, the model's meta records "
                 f"{v.rollouts_meta:,}.*")

    def step_table(self, key: str) -> None:
        """Per window step: start, length, engine step, groups, rollouts."""
        if not self.check(key):
            return
        c = self.counts(key)
        starts = np.concatenate([[0], np.cumsum(c.lengths)[:-1]])
        df = pd.DataFrame(dict(t=np.arange(c.H), start_h=starts, length_h=c.lengths,
                               est_dt_s=c.dt.astype(int), cells_or_groups=c.G,
                               rollouts=[f"{x:,}" for x in c.rollouts_step],
                               engine_steps_per_rollout=c.engine_per_rollout.astype(int)))
        show(df)

    # ---------------------------------------------------------------- evaluation

    def _metric(self, r: Run) -> dict:
        for m in r.summary.get("metrics", []):
            if m["level"] == self.level and m["controller"] == self.controller:
                return m
        return {}

    def cost_table(self, keys=None) -> None:
        """Model cost over all cached window MDPs of each run (means)."""
        b = self.base.models
        rows = []
        for k in self._keys(keys):
            r, c = self.runs[k], self.counts(k)
            m = r.models
            rows.append({
                "variant": r.label, "models": len(m), "H": c.H,
                "distinct states / window": _num(c.states_window),
                "rollouts / window": _num(m["rollouts"].mean()),
                "Δ rollouts": "" if k == self.baseline else _rel(m["rollouts"].mean(), b["rollouts"].mean()),
                "engine steps / window": c.f_engine_M,
                # cached models keep the device they were built on; only compare like with like
                "build s (mean per device)": " · ".join(
                    f"{dev} {g['seconds'].mean():.1f} (n = {len(g)})" for dev, g in m.groupby("device")),
                "matrices MB": f"{m['matrix_mb'].mean():.1f}",
                "Δ MB": "" if k == self.baseline else _rel(m["matrix_mb"].mean(), b["matrix_mb"].mean()),
            })
        show(pd.DataFrame(rows))

    def plan_table(self, keys=None) -> None:
        """First window: what the model predicts for the drone at the base."""
        rows = []
        for k in self._keys(keys):
            r = self.runs[k]
            fw = r.summary.get("first_window", {})
            w = r.windows[(r.windows["level"] == self.level)] if "level" in r.windows else r.windows
            rows.append({
                "variant": r.label, "V_safe(s0)": f"{fw.get('v_safe_s0', np.nan):.4f}",
                "μ": f"{fw.get('mu', np.nan):g}",
                "Pr(mission in window)": f"{fw.get('pr_mis', np.nan):.3f}",
                "Pr(lost in window)": f"{fw.get('pr_lost', np.nan):.5f}",
                "R_δ share (d = 0)": _pct((fw.get("R_delta_share") or [np.nan])[0]),
                "windows replanned": len(w),
                "aborted windows": int(w["aborted"].sum()) if "aborted" in w else "",
                "mean planned Pr(lost) / day": f"{w['pr_lost_exec'].mean():.2e}" if len(w) else "",
            })
        show(pd.DataFrame(rows))

    def perf_table(self, keys=None) -> None:
        """Closed loop: the missions at ``level`` with ``controller``."""
        bm = self._metric(self.base)
        rows = []
        for k in self._keys(keys):
            r = self.runs[k]
            m = self._metric(r)
            if not m:
                rows.append({"variant": r.label, "n": 0})
                continue
            paired = self.paired(k)
            rows.append({
                "variant": r.label, "n": m["n"],
                "success": _pct(m["success"], 0), "95 % CI": _ci(m.get("success_ci")),
                "lost": _pct(m["lost"], 0), "95 % CI ": _ci(m.get("lost_ci")),
                "predicted lost": _pct(m.get("pred_lost"), 2),
                "aborted": _pct(m.get("aborted"), 0), "timeout": _pct(m.get("timeout"), 0),
                "median h": _num(m.get("hours_median")), "mean h": _num(m.get("hours_mean")),
                "Δ mean h": "" if k == self.baseline else _rel(m.get("hours_mean"), bm.get("hours_mean")),
                "paired Δ h (both succeeded)": "" if k == self.baseline or paired.empty
                else f"{paired['diff'].mean():+.1f} (n = {len(paired)})",
                "monitor steps": _num(m.get("monitor_steps_mean"), 1),
            })
        show(pd.DataFrame(rows))

    def paired(self, key: str) -> pd.DataFrame:
        """Missions with the same start in the baseline and the variant."""
        def sel(r):
            m = r.missions
            m = m[(m["level"] == self.level) & (m["controller"] == self.controller)]
            return m.set_index(["start", "run", "rep"])[["outcome", "success", "hours", "lost_reason"]]
        j = sel(self.base).join(sel(self.runs[key]), lsuffix="_base", rsuffix="_var", how="inner")
        both = j[j["success_base"].astype(bool) & j["success_var"].astype(bool)].copy()
        both["diff"] = both["hours_var"] - both["hours_base"]
        return both

    def mission_table(self, key: str) -> None:
        """Every mission of the variant next to the baseline's with the same start."""
        if not self.check(key):
            return
        def sel(r):
            m = r.missions
            m = m[(m["level"] == self.level) & (m["controller"] == self.controller)]
            return m.set_index("start")[["outcome", "hours", "k_final", "lost_reason"]]
        j = sel(self.base).join(sel(self.runs[key]), lsuffix=" (baseline)", rsuffix=" (variant)", how="outer")
        show(j.reset_index().fillna(""))

    # ---------------------------------------------------------------- figures

    def fig_steps(self, keys=None, title: str | None = None) -> None:
        """Distinct states and engine steps per hour of the window (area = the
        window total), so steps of different lengths compare."""
        keys = self._keys(keys)
        fig, axes = plt.subplots(1, 2, figsize=(10, 3.4), sharex=True)
        for k in keys:
            c = self.counts(k)
            edges = np.concatenate([[0], np.cumsum(c.lengths)])
            # per hour of the window, so the area under a curve is the window total
            st = (c.N + 1) * c.D * c.G / c.lengths
            eng = c.rollouts_step * c.engine_per_rollout / 1e6 / c.lengths
            for ax, y in zip(axes, (st, eng)):
                ax.stairs(y, edges, label=self.runs[k].label, linewidth=1.8,
                          linestyle="-" if k != self.baseline else "--")
        r0 = self.base.sc.replan_hours
        for ax, yl in zip(axes, ("distinct states per window hour", "engine steps per window hour (M)")):
            ax.axvspan(0, r0, color="0.92", zorder=0)
            ax.set_xlabel("hour of the window")
            ax.set_ylabel(yl)
            ax.set_ylim(bottom=0)
            ax.grid(alpha=0.3)
        axes[0].text(r0 / 2, axes[0].get_ylim()[1] * 0.04, "executed", ha="center", fontsize=8, color="0.4")
        axes[1].legend(fontsize=8, loc="best")
        if title:
            fig.suptitle(title)
        fig.tight_layout()
        plt.show()

    def fig_tradeoff(self, keys=None) -> None:
        """Cost against closed-loop result: engine steps per window (share of the
        baseline) vs success rate (with CI) and mean mission time."""
        keys = self._keys(keys)
        b = self.counts(self.baseline).engine_steps
        fig, axes = plt.subplots(1, 2, figsize=(10, 3.6))
        for k in keys:
            m = self._metric(self.runs[k])
            if not m:
                continue
            x = self.counts(k).engine_steps / b
            lo, hi = m.get("success_ci") or (m["success"], m["success"])
            axes[0].errorbar(x, m["success"], yerr=[[m["success"] - lo], [hi - m["success"]]],
                             fmt="o", capsize=3)
            axes[1].plot(x, m["hours_mean"], "o")
            for ax, y in zip(axes, (m["success"], m["hours_mean"])):
                ax.annotate(self.runs[k].label, (x, y), textcoords="offset points", xytext=(5, 4), fontsize=8)
        axes[0].set_ylabel(f"success (level {self.level})")
        axes[1].set_ylabel("mean mission time (h)")
        for ax in axes:
            ax.set_xlabel("engine steps per window (share of baseline)")
            ax.grid(alpha=0.3)
        fig.tight_layout()
        plt.show()

    def fig_missions(self, key: str) -> None:
        """Mission time per start, baseline against the variant; × = not a success."""
        if not self.check(key):
            return
        fig, ax = plt.subplots(figsize=(10, 3.2))
        for i, (k, off) in enumerate(((self.baseline, -0.2), (key, 0.2))):
            m = self.runs[k].missions
            m = m[(m["level"] == self.level) & (m["controller"] == self.controller)].reset_index(drop=True)
            x = np.arange(len(m)) + off
            ok = m["success"].astype(bool).values
            bars = ax.bar(x, m["hours"], width=0.4, label=self.runs[k].label, color=f"C{i}")
            for bar, good in zip(bars, ok):
                if not good:
                    bar.set_hatch("//")
                    bar.set_alpha(0.5)
                    ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height(), "×", ha="center", va="bottom")
            ax.set_xticks(np.arange(len(m)), [s[5:10] for s in m["start"]], fontsize=8)
        ax.set_xlabel("mission start")
        ax.set_ylabel("hours")
        ax.legend(fontsize=8)
        ax.grid(alpha=0.3, axis="y")
        fig.tight_layout()
        plt.show()

    def fig_groups(self, key: str) -> None:
        """The coarse groups of the variant around the base cell (needs the map)."""
        if not self.check(key):
            return
        r = self.runs[key]
        if not r.sc.coarsen:
            show("*The variant does not coarsen.*")
            return
        if self.map_path is None or not self.map_path.exists():
            show(f"*Map `{self.map_path}` not found; no group figure.*")
            return
        import xarray as xr
        from planners.rhplan.abstraction import coarse_groups
        from simulator.engine.environment import Environment
        with xr.open_dataset(self.map_path) as ds:
            env = Environment(ds.load())
        rs = r.sc.resolve(env)
        cx, cy = env.x_km[rs.cells[:, 1]], env.y_km[rs.cells[:, 0]]
        lab = coarse_groups(rs, r.sc, rs.base, cx, cy, env.cell_km)
        C = rs.n_cells
        img = np.full(rs.water.shape, np.nan)
        rng = np.random.default_rng(1)
        perm = rng.permutation(max(1, lab.max() - C + 1))
        val = np.where(lab >= C, perm[np.maximum(lab - C, 0)] % 20, -1).astype(float)
        img[rs.cells[:, 0], rs.cells[:, 1]] = val
        h = env.cell_km / 2
        ext = (env.x_km[0] - h, env.x_km[-1] + h, env.y_km[0] - h, env.y_km[-1] + h)
        fig, ax = plt.subplots(figsize=(5.2, 5))
        cmap = plt.get_cmap("tab20").copy()
        cmap.set_under("white")
        cmap.set_bad("#c8b99a")
        ax.imshow(np.ma.masked_invalid(img), origin="lower", extent=ext, cmap=cmap, vmin=0, vmax=19,
                  interpolation="nearest")
        g = r.sc.coarse_growth
        r_s = 1.5 * env.cell_km / g
        x0, y0 = cx[rs.base], cy[rs.base]
        rad = r_s
        while rad < np.hypot(ext[1] - ext[0], ext[3] - ext[2]):
            ax.add_patch(plt.Circle((x0, y0), rad, fill=False, lw=0.6, color="0.3"))
            rad *= 1 + g
        ax.plot(x0, y0, "k*", ms=10, label="base")
        for i, cp in enumerate(r.sc.checkpoints):
            ax.plot(cp[0], cp[1], "ko", mfc="none")
            ax.annotate(str(i + 1), (cp[0], cp[1]), xytext=(4, 4), textcoords="offset points")
        n_coarse = len(np.unique(lab[lab >= C]))
        ax.set_title(f"g = {g}: {n_coarse} coarse groups, {(lab < C).sum()} fine cells (white)", fontsize=9)
        ax.set_xlim(ext[:2]); ax.set_ylim(ext[2:])
        ax.set_xlabel("x (km)"); ax.set_ylabel("y (km)")
        fig.tight_layout()
        plt.show()

    def images(self, keys, name: str = "tracks.png", width: float = 5.0) -> None:
        """A figure the pipeline wrote (``tracks.png``, ``value_maps.png``,
        ``policy.png``, ``regions.png``) for several runs side by side."""
        keys = self._keys(keys)
        paths = [(k, self.runs[k].path / name) for k in keys if (self.runs[k].path / name).exists()]
        if not paths:
            show(f"*No `{name}` in these runs.*")
            return
        fig, axes = plt.subplots(1, len(paths), figsize=(width * len(paths), width))
        for ax, (k, p) in zip(np.atleast_1d(axes), paths):
            ax.imshow(plt.imread(p))
            ax.set_title(self.runs[k].label, fontsize=9)
            ax.axis("off")
        fig.tight_layout()
        plt.show()


def _runs(a) -> list[tuple]:
    """Run-length encoding: [(value, count), ...]."""
    out: list[list] = []
    for x in np.asarray(a).tolist():
        if out and out[-1][0] == x:
            out[-1][1] += 1
        else:
            out.append([x, 1])
    return [tuple(o) for o in out]
