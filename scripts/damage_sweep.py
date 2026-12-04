"""Damage-model sensitivity sweep on the behaviour test maps (eval-policy, level c).

The Saildrone's damage hazard (proposal eq. (1), ``Vessel.hazard_rate``) has
guessed parameters. For each factor f the three rates (``damage_base_per_h``,
``damage_gust_coeff``, ``damage_wave_coeff``) are multiplied by f, the
thresholds kept, and every agent sails against that "true" damage model:

- ``policy``      the planner with the true model (version A: it knows the damage)
- ``rh-nominal``  the planner with the nominal model, the drone with the true one
                  (version B, misspecification; the same as ``policy`` at f = 1)
- the comparison controllers (waypoint, threshold, naive, isochrone, line-following)

Each factor is one eval-policy run in ``<out>/runs/f<f>``, with its config in
``<out>/configs`` and the map scenarios (``damage`` set) in ``<out>/scenarios``;
``<out>/summary.csv`` and ``<out>/per_map.csv`` collect the success and loss
rates of all runs. Run from the repository root:

    python scripts/damage_sweep.py --policy data/results/diag/maze \
        --base-config data/scenarios/eval_step_hours.yaml \
        --maps maze,storm_window,wind_channel,storm_maze,turn_back \
        --factors 0.25,0.5,1,2,4 --out data/results/eval/damage_sweep --workers 5

``--summarize-only`` rebuilds the CSV files from the finished runs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import polars as pl
import yaml

from simulator.engine import VESSELS

SCALED = ("damage_base_per_h", "damage_gust_coeff", "damage_wave_coeff")
CONTROLLERS = ("waypoint", "threshold", "naive", "isochrone", "line-following")


def tag(f: float) -> str:
    return f"f{f:g}"


def scaled(vessel: str, f: float) -> dict[str, float]:
    """The damage overrides for factor ``f`` ({} at f = 1)."""
    base = VESSELS[vessel]
    return {} if f == 1 else {k: float(getattr(base, k)) * f for k in SCALED}


def write_config(base_cfg: dict, maps: list[str], f: float, policy: Path, out: Path) -> Path:
    """The eval config of factor ``f`` and its map scenarios; returns the config path."""
    chosen = [m for m in base_cfg["maps"] if m["id"] in maps]
    missing = set(maps) - {m["id"] for m in chosen}
    if missing:
        raise SystemExit(f"maps not in the base config: {sorted(missing)}")
    cfg_maps = []
    for m in chosen:
        sc = json.loads(Path(m["scenario"]).read_text(encoding="utf-8"))
        dmg = scaled(sc.get("vessel", "saildrone"), f)
        sc["damage"], sc["true_damage"] = dmg, {}
        sc["name"] = f"{sc.get('name', m['id'])} (damage rates x{f:g})"
        p = out / "scenarios" / tag(f) / f"{m['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(sc, indent=2), encoding="utf-8")
        cfg_maps.append({**m, "source": str(Path(m["source"]).resolve()), "scenario": str(p.resolve())})
    baselines = []
    if f != 1:
        true = scaled("saildrone", f)
        baselines.append({"name": "rh-nominal", "policy": str(policy.resolve()),
                          "settings": {"damage": {}, "true_damage": true}})
    baselines += [{"name": c, "controller": c} for c in CONTROLLERS]
    cfg = {"maps": cfg_maps, "baselines": baselines, "metrics": base_cfg.get("metrics"),
           "report": {**(base_cfg.get("report") or {}),
                      "title": f"Damage rates x{f:g} (planner with the true and the nominal damage model)"}}
    p = out / "configs" / f"{tag(f)}.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# written by scripts/damage_sweep.py\n" + yaml.safe_dump(cfg, sort_keys=False),
                 encoding="utf-8")
    return p


def summarize(out: Path, factors: list[float]) -> pl.DataFrame:
    frames = []
    for f in factors:
        m = out / "runs" / tag(f) / "metrics" / "episode_metrics.parquet"
        if not m.exists():
            print(f"  no results for x{f:g} ({m})")
            continue
        d = pl.read_parquet(m).with_columns(factor=pl.lit(f))
        if f == 1:      # B is A at the nominal factor
            d = pl.concat([d, d.filter(pl.col("agent") == "policy").with_columns(agent=pl.lit("rh-nominal"))])
        frames.append(d)
    if not frames:
        return pl.DataFrame()
    eps = pl.concat(frames, how="diagonal_relaxed")
    rates = [pl.len().alias("n"), pl.col("success_rate").mean().round(3).alias("success"),
             pl.col("loss_rate").mean().round(3).alias("loss"),
             pl.col("final_damage").mean().round(3).alias("final_damage")]
    summary = eps.group_by("factor", "agent").agg(rates).sort("agent", "factor")
    per_map = eps.group_by("factor", "map", "agent").agg(rates).sort("map", "agent", "factor")
    summary.write_csv(out / "summary.csv")
    per_map.write_csv(out / "per_map.csv")
    eps.write_parquet(out / "episodes.parquet")
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--policy", type=Path, required=True, help="any sailor-rhplan run folder")
    p.add_argument("--base-config", type=Path, default=Path("data/scenarios/eval_step_hours.yaml"))
    p.add_argument("--maps", default="maze,storm_window,wind_channel,storm_maze,turn_back")
    p.add_argument("--factors", default="0.25,0.5,1,2,4")
    p.add_argument("--out", type=Path, default=Path("data/results/eval/damage_sweep"))
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--summarize-only", action="store_true")
    a = p.parse_args(argv)
    factors = [float(x) for x in a.factors.split(",")]
    maps = [m.strip() for m in a.maps.split(",") if m.strip()]
    a.out.mkdir(parents=True, exist_ok=True)
    if not a.summarize_only:
        from simulator.evaluation.cli import main as eval_policy
        base_cfg = yaml.safe_load(a.base_config.read_text(encoding="utf-8"))
        for f in factors:
            cfg = write_config(base_cfg, maps, f, a.policy, a.out)
            print(f"== damage rates x{f:g}: {cfg}", flush=True)
            rc = eval_policy(["--policy", str(a.policy), "--config", str(cfg), "--out",
                              str(a.out / "runs" / tag(f)), "--workers", str(a.workers), "--no-report"])
            if rc:
                print(f"eval-policy failed for x{f:g} (exit {rc})", file=sys.stderr)
                return rc
    s = summarize(a.out, factors)
    with pl.Config(tbl_rows=100, tbl_cols=10):
        print(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
