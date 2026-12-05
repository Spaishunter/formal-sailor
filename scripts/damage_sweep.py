r"""Damage-model sensitivity sweep on the behaviour test maps (eval-policy, level c).

The Saildrone's damage hazard (proposal eq. (1), ``Vessel.hazard_rate``) has
guessed parameters. For each factor f the three rates (``damage_base_per_h``,
``damage_gust_coeff``, ``damage_wave_coeff``) are multiplied by f, the
thresholds kept, and every agent sails against that "true" damage model:

- ``policy``      the planner with the true model (version A: it knows the damage)
- ``rh-nominal``  the planner with the nominal model, the drone with the true one
                  (version B, misspecification; the same as ``policy`` at f = 1)
- the comparison controllers (waypoint, threshold, naive, isochrone, line-following)

With ``--param NAME`` (one of ``DAMAGE_PARAMS``, e.g. ``damage_gust_limit_mps``)
the sweep instead sets that parameter to each of ``--values`` and keeps the
others nominal.

Each factor is one eval-policy run in ``<out>/runs/f<f>``, with its config in
``<out>/configs`` and the map scenarios (``damage`` set) in ``<out>/scenarios``;
``<out>/summary.csv`` and ``<out>/per_map.csv`` collect the success and loss
rates of all runs. Run from the repository root:

    python scripts/damage_sweep.py --policy data/results/diag/maze \
        --base-config data/scenarios/eval_step_hours.yaml \
        --maps maze,storm_window,wind_channel,storm_maze,turn_back \
        --factors 0.25,0.5,1,2,4 --out data/results/eval/damage_sweep --workers 5

    python scripts/damage_sweep.py --policy data/results/diag/maze \
        --param damage_gust_limit_mps --values 16,19,22,26,30,34 \
        --out data/results/eval/damage_sweep_gust_limit --workers 5

``--summarize-only`` rebuilds the CSV files from the finished runs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import polars as pl
import yaml

from simulator.engine import DAMAGE_PARAMS, VESSELS

COLUMN = "factor"            # the summary column of the swept setting
SCALED = ("damage_base_per_h", "damage_gust_coeff", "damage_wave_coeff")
CONTROLLERS = ("waypoint", "threshold", "naive", "isochrone", "line-following")


PARAM: str | None = None      # --param: sweep this parameter's value instead of scaling the rates


def tag(f: float) -> str:
    return f"{'v' if PARAM else 'f'}{f:g}"


def label(f: float) -> str:
    return f"{PARAM.removeprefix('damage_')}={f:g}" if PARAM else f"damage rates x{f:g}"


def is_nominal(f: float, vessel: str = "saildrone") -> bool:
    return f == (float(getattr(VESSELS[vessel], PARAM)) if PARAM else 1.0)


def scaled(vessel: str, f: float) -> dict[str, float]:
    """The damage overrides for setting ``f`` ({} for the nominal model)."""
    base = VESSELS[vessel]
    if is_nominal(f, vessel):
        return {}
    return {PARAM: f} if PARAM else {k: float(getattr(base, k)) * f for k in SCALED}


def write_config(base_cfg: dict, maps: list[str], f: float, out: Path) -> Path:
    """The eval config of setting ``f`` and its map scenarios; returns the config path.
    The agents are not in the config: ``agent_flags`` gives them to eval-policy."""
    chosen = [m for m in base_cfg["maps"] if m["id"] in maps]
    missing = set(maps) - {m["id"] for m in chosen}
    if missing:
        raise SystemExit(f"maps not in the base config: {sorted(missing)}")
    cfg_maps = []
    for m in chosen:
        sc = json.loads(Path(m["scenario"]).read_text(encoding="utf-8"))
        dmg = scaled(sc.get("vessel", "saildrone"), f)
        sc["damage"], sc["true_damage"] = dmg, {}
        sc["name"] = f"{sc.get('name', m['id'])} ({label(f)})"
        p = out / "scenarios" / tag(f) / f"{m['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(sc, indent=2), encoding="utf-8")
        cfg_maps.append({**m, "source": str(Path(m["source"]).resolve()), "scenario": str(p.resolve())})
    cfg = {"maps": cfg_maps, "forecast_per_seed": bool(base_cfg.get("forecast_per_seed", False)),
           "metrics": base_cfg.get("metrics"),
           "report": {**(base_cfg.get("report") or {}),
                      "title": f"{label(f).capitalize()} (planner with the true and the nominal damage model)"}}
    p = out / "configs" / f"{tag(f)}.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# written by scripts/damage_sweep.py\n" + yaml.safe_dump(cfg, sort_keys=False),
                 encoding="utf-8")
    return p


def agent_flags(f: float, policy: Path) -> list[str]:
    """eval-policy flags of the agents: the planner with the nominal model as
    ``rh-nominal`` (unless ``f`` is the nominal setting) and the controllers."""
    flags = []
    if not is_nominal(f):
        settings = {"damage": {}, "true_damage": scaled("saildrone", f)}
        flags += ["--compare", f"rh-nominal={policy}", "--settings", f"rh-nominal={json.dumps(settings)}"]
    return flags + ["--baselines", ",".join(CONTROLLERS)]


def summarize(out: Path, factors: list[float]) -> pl.DataFrame:
    frames = []
    for f in factors:
        m = out / "runs" / tag(f) / "metrics" / "episode_metrics.parquet"
        if not m.exists():
            print(f"  no results for {label(f)} ({m})")
            continue
        d = pl.read_parquet(m).with_columns(pl.lit(f).alias(COLUMN))
        if is_nominal(f):      # B is A at the nominal factor
            d = pl.concat([d, d.filter(pl.col("agent") == "policy").with_columns(agent=pl.lit("rh-nominal"))])
        frames.append(d)
    if not frames:
        return pl.DataFrame()
    eps = pl.concat(frames, how="diagonal_relaxed")
    rates = [pl.len().alias("n"), pl.col("success_rate").mean().round(3).alias("success"),
             pl.col("loss_rate").mean().round(3).alias("loss"),
             pl.col("final_damage").mean().round(3).alias("final_damage")]
    summary = eps.group_by(COLUMN, "agent").agg(rates).sort("agent", COLUMN)
    per_map = eps.group_by(COLUMN, "map", "agent").agg(rates).sort("map", "agent", COLUMN)
    summary.write_csv(out / "summary.csv")
    per_map.write_csv(out / "per_map.csv")
    eps.write_parquet(out / "episodes.parquet")
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--policy", type=Path, required=True, help="any sailor-rhplan run folder")
    p.add_argument("--base-config", type=Path, default=Path("data/scenarios/eval_step_hours.yaml"))
    p.add_argument("--maps", default="maze,storm_window,wind_channel,storm_maze,turn_back")
    p.add_argument("--factors", default="0.25,0.5,1,2,4", help="rate factors (without --param)")
    p.add_argument("--param", choices=DAMAGE_PARAMS, help="sweep this parameter's value instead")
    p.add_argument("--values", help="values of --param")
    p.add_argument("--out", type=Path, default=Path("data/results/eval/damage_sweep"))
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--summarize-only", action="store_true")
    a = p.parse_args(argv)
    global PARAM, COLUMN
    if bool(a.param) != bool(a.values):
        p.error("--param and --values go together")
    PARAM, COLUMN = a.param, (a.param.removeprefix("damage_") if a.param else "factor")
    factors = [float(x) for x in (a.values or a.factors).split(",")]
    maps = [m.strip() for m in a.maps.split(",") if m.strip()]
    a.out.mkdir(parents=True, exist_ok=True)
    if not a.summarize_only:
        from simulator.evaluation.cli import main as eval_policy
        base_cfg = yaml.safe_load(a.base_config.read_text(encoding="utf-8"))
        for f in factors:
            cfg = write_config(base_cfg, maps, f, a.out)
            print(f"== {label(f)}: {cfg}", flush=True)
            rc = eval_policy(["--policy", str(a.policy), "--config", str(cfg), "--out",
                              str(a.out / "runs" / tag(f)), "--preset", "all", "--workers",
                              str(a.workers), "--no-report", *agent_flags(f, a.policy)])
            if rc:
                print(f"eval-policy failed for {label(f)} (exit {rc})", file=sys.stderr)
                return rc
    s = summarize(a.out, factors)
    with pl.Config(tbl_rows=100, tbl_cols=10):
        print(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
