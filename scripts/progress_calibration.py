r"""Are the planner's per-leg progress probabilities right? (progress states, task 3)

Every planning window records ``pr_progress_exec``, the planner's probability that
by the next replan the drone is alive and past the window's checkpoint or in its
progress state, and ``progressed``, whether that happened (``windows.csv`` of
``sailor-rhplan run``). A long mission is a chain of such legs, so the chain is
only as good as these probabilities. This script runs the planner on the
behaviour test maps with short legs (``--replan-hours``, so a mission has several
legs) and compares predicted with observed:

- level a draws every step from the window MDP the plan was made on: the
  probabilities are exact there, so this checks the code;
- level c sails the recorded weather with the forecasts: the gap shows what
  forecast error does to the legs.

Writes ``<out>/<map>/`` (one ``sailor-rhplan run`` per map, scenario
``<out>/<map>.json``), ``<out>/calibration.csv`` (per level and probability bin:
legs, mean predicted, observed), ``<out>/legs.csv`` (per level: legs, predicted
and observed totals, Brier score) and ``<out>/calibration.png``. Run from the
repository root:

    python scripts/progress_calibration.py --maps maze,reef_current,storm_window,turn_back \
        --replan-hours 6 --mode subgoal --out data/results/eval/legs --workers 5

``--analyze-only`` skips the runs and reads the existing ``windows.csv`` files.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import polars as pl

ROOT = Path(__file__).resolve().parents[1]
BINS = (0.0, 0.25, 0.75, 0.95, 0.99, 1.0 + 1e-9)


def run_map(name: str, args) -> None:
    sc = json.loads((ROOT / "data/scenarios/eval" / f"{name}.json").read_text(encoding="utf-8"))
    sc.update(replan_hours=args.replan_hours, progress_mode=args.mode)
    sc["name"] = f"{sc.get('name', name)} ({args.replan_hours} h legs, {args.mode})"
    scen = args.out / f"{name}.json"
    scen.write_text(json.dumps(sc, indent=1), encoding="utf-8")
    cmd = [sys.executable, "-m", "planners.rhplan.cli", "run", str(ROOT / "data/maps/eval" / f"{name}.nc"),
           "--scenario", str(scen), "--out", str(args.out / name), "--levels", args.levels,
           "--controllers", "rh-policy", "--workers", str(args.workers),
           "--mdp-runs", str(args.mdp_runs), "--device", "numpy"]
    print(f"== {name}: {' '.join(cmd[1:])}", flush=True)
    subprocess.run(cmd, check=True)


def load(out: Path, maps: list[str]) -> pl.DataFrame:
    frames = []
    for name in maps:
        f = out / name / "windows.csv"
        if not f.exists():
            print(f"  {name}: no windows.csv, skipped")
            continue
        frames.append(pl.read_csv(f).with_columns(pl.lit(name).alias("map")))
    if not frames:
        raise SystemExit(f"no windows.csv under {out}")
    w = pl.concat(frames, how="diagonal_relaxed")
    # legs without a prediction (e.g. brue's plans) or without an outcome (cut short) do not count
    w = w.filter(pl.col("progressed").is_not_null() & pl.col("pr_progress_exec").is_not_null())
    if "controller" in w.columns:
        w = w.filter(pl.col("controller") == "rh-policy")
    return w.with_columns(pl.col("progressed").cast(pl.Utf8).str.to_lowercase().eq("true").cast(pl.Float64))


def summarize(w: pl.DataFrame, out: Path) -> tuple[pl.DataFrame, pl.DataFrame]:
    labels = [f"{lo:g}-{min(hi, 1.0):g}" for lo, hi in zip(BINS[:-1], BINS[1:])]
    idx = np.digitize(w["pr_progress_exec"].to_numpy(), BINS[1:-1])
    w = w.with_columns(pl.Series("bin", [labels[i] for i in idx]))
    cal = (w.group_by("level", "bin").agg(pl.len().alias("legs"),
                                          pl.col("pr_progress_exec").mean().alias("predicted"),
                                          pl.col("progressed").mean().alias("observed"))
           .sort("level", "bin"))
    legs = (w.group_by("level").agg(pl.len().alias("legs"),
                                    pl.col("pr_progress_exec").sum().alias("predicted_total"),
                                    pl.col("progressed").sum().alias("observed_total"),
                                    ((pl.col("pr_progress_exec") - pl.col("progressed")) ** 2).mean()
                                    .alias("brier"),
                                    # observed - predicted in standard deviations: a leg's outcome given
                                    # its probability is a Bernoulli draw, so |z| < 2 is within noise
                                    ((pl.col("progressed") - pl.col("pr_progress_exec")).sum()
                                     / (pl.col("pr_progress_exec") * (1 - pl.col("pr_progress_exec"))).sum()
                                     .sqrt().clip(lower_bound=1e-9))
                                    .alias("z"))
            .sort("level"))
    cal.write_csv(out / "calibration.csv")
    legs.write_csv(out / "legs.csv")
    return cal, legs


def figure(cal: pl.DataFrame, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    colors = {"a": "#257de0", "c": "#f47230", "b": "#00b894"}
    names = {"a": "level a (the window MDP)", "b": "level b (forecast as truth)",
             "c": "level c (recorded weather)"}
    fig, ax = plt.subplots(figsize=(5, 5))
    ax.plot([0, 1], [0, 1], color="#9c9c9c", lw=1, ls="--", label="perfect")
    for lv in sorted(cal["level"].unique()):
        d = cal.filter(pl.col("level") == lv).sort("predicted")
        col = colors.get(lv, "#333333")
        ax.plot(d["predicted"], d["observed"], color=col, lw=2, label=names.get(lv, lv))
        # marker area grows with the number of legs in the bin
        ax.scatter(d["predicted"], d["observed"], color=col, edgecolor="white", linewidth=1.5, zorder=3,
                   s=20 + 180 * d["legs"].to_numpy() / cal["legs"].max())
        for x, y, n in zip(d["predicted"], d["observed"], d["legs"]):
            # level a's counts up-left of the point, the others down-right, so they do not collide
            ax.annotate(f"{n}", (x, y), textcoords="offset points", xytext=(-8, 6) if lv == "a" else (8, -12),
                        ha="right" if lv == "a" else "left", fontsize=8, color="#555555")
    ax.set(xlim=(0, 1.02), ylim=(0, 1.02), xlabel="predicted Pr(leg makes progress)",
           ylabel="observed fraction of legs", title="Per-leg progress: predicted vs observed\n(numbers: legs in the bin)")
    ax.grid(color="#e5e5e5", lw=0.5)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(frameon=False, loc="upper left")
    fig.tight_layout()
    fig.savefig(path, dpi=150)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--maps", default="maze,reef_current,storm_window,turn_back")
    ap.add_argument("--replan-hours", type=int, default=6)
    ap.add_argument("--mode", default="subgoal", help="progress_mode of the planner")
    ap.add_argument("--levels", default="ac")
    ap.add_argument("--mdp-runs", type=int, default=5)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--out", type=Path, default=Path("data/results/eval/legs"))
    ap.add_argument("--analyze-only", action="store_true")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    maps = [m for m in args.maps.split(",") if m]
    if not args.analyze_only:
        for name in maps:
            run_map(name, args)
    cal, legs = summarize(load(args.out, maps), args.out)
    figure(cal, args.out / "calibration.png")
    with pl.Config(tbl_rows=50, tbl_cols=10):
        print(cal)
        print(legs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
