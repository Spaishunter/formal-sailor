"""Stage 3: metrics from the saved episodes, then means, intervals and paired
tests. Reads only what ``rollouts`` wrote."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import polars as pl
from scipy.stats import binomtest, wilcoxon

from ..utils.stats import wilson
from .config import POLICY, EvalConfig
from .metrics import REGISTRY, Episode, evaluate
from .rollouts import load_episodes

KEYS = ["map", "start", "seed"]          # what pairs episodes across agents
N_BOOT = 2000


def compute_metrics(out: Path, cfg: EvalConfig) -> pl.DataFrame:
    """One row per successful rollout (``status == "ok"``): agent, map, start,
    seed, outcome and one column per config metric. Also every metric the
    report ranks by. Written to ``metrics/episode_metrics.parquet``."""
    names = list(dict.fromkeys(cfg.metrics + [cfg.report.worst_by]))
    rows = []
    for m in load_episodes(out, cfg):
        if m["status"] != "ok":
            continue
        ep = Episode(m, pl.read_parquet(out / "rollouts" / m["traj"]))
        rows.append(dict(agent=m["agent"], map=m["map"], start=m["start"], seed=m["seed"],
                         outcome=m["outcome"], **evaluate(names, ep)))
    if not rows:
        raise RuntimeError("no episode finished without an error: nothing to measure")
    df = pl.DataFrame(rows, schema_overrides={n: pl.Float64 for n in names})
    df = df.sort(["agent", *KEYS])
    (out / "metrics").mkdir(parents=True, exist_ok=True)
    df.write_parquet(out / "metrics" / "episode_metrics.parquet")
    return df


def mean_ci(values: np.ndarray, binary: bool, seed: int = 0) -> tuple[int, float, float, float]:
    """(n, mean, low, high) of the finite values; 95 % Wilson interval for 0/1
    values, else a percentile bootstrap of the mean (seeded)."""
    v = values[np.isfinite(values)]
    n = int(v.size)
    if n == 0:
        return 0, float("nan"), float("nan"), float("nan")
    if binary:
        lo, hi = wilson(int(round(v.sum())), n)
        return n, float(v.mean()), lo, hi
    if n == 1:
        return 1, float(v[0]), float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    means = v[rng.integers(0, n, (N_BOOT, n))].mean(axis=1)
    return n, float(v.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def paired_test(x: np.ndarray, y: np.ndarray, binary: bool) -> tuple[int, float]:
    """(pairs, p-value) of policy ``x`` against baseline ``y`` on the same
    episodes. 0/1 values: exact McNemar (binomial test on the discordant pairs);
    else the Wilcoxon signed-rank test. Pairs with a NaN are left out."""
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    n = int(x.size)
    if n == 0:
        return 0, float("nan")
    if binary:
        b, c = int(((x == 1) & (y == 0)).sum()), int(((x == 0) & (y == 1)).sum())
        return n, 1.0 if b + c == 0 else float(binomtest(b, b + c, 0.5).pvalue)
    if np.allclose(x, y):
        return n, 1.0
    return n, float(wilcoxon(x, y, zero_method="wilcox").pvalue)


def marker(p: float) -> str:
    return "" if not np.isfinite(p) else "**" if p < 0.01 else "*" if p < 0.05 else ""


def _summary(df: pl.DataFrame, metrics: list[str], agents: list[str], by_map: bool) -> pl.DataFrame:
    rows = []
    groups = sorted(df["map"].unique().to_list()) if by_map else [None]
    for mp in groups:
        d = df if mp is None else df.filter(pl.col("map") == mp)
        for name in metrics:
            m = REGISTRY[name]
            pol = d.filter(pl.col("agent") == POLICY).select([*KEYS, name])
            block = []
            for a in agents:
                da = d.filter(pl.col("agent") == a)
                n, mean, lo, hi = mean_ci(da[name].to_numpy().astype(float), m.binary)
                pairs, p = 0, float("nan")
                if a != POLICY:
                    j = pol.join(da.select([*KEYS, name]), on=KEYS, suffix="_b")
                    pairs, p = paired_test(j[name].to_numpy().astype(float),
                                           j[f"{name}_b"].to_numpy().astype(float), m.binary)
                block.append(dict(map=mp or "all", metric=name, agent=a, n=n, mean=mean,
                                  ci_low=lo, ci_high=hi, pairs=pairs, p_value=p, marker=marker(p)))
            finite = [r["mean"] for r in block if np.isfinite(r["mean"])]
            best = (None if m.higher_is_better is None or not finite
                    else max(finite) if m.higher_is_better else min(finite))
            for r in block:
                r["best"] = best is not None and np.isfinite(r["mean"]) and bool(np.isclose(r["mean"], best))
            rows += block
    return pl.DataFrame(rows, schema_overrides={"map": pl.Utf8, "mean": pl.Float64, "ci_low": pl.Float64,
                                                "ci_high": pl.Float64, "p_value": pl.Float64})


def compute_stats(out: Path, cfg: EvalConfig) -> dict[str, pl.DataFrame]:
    """Means, 95 % intervals and paired tests (each baseline against the
    policy on the same (map, start, seed)), overall and per map. Writes
    ``metrics/summary.parquet``, ``metrics/per_map.parquet`` and
    ``metrics/episodes.parquet`` (every rollout, including the errors)."""
    df = pl.read_parquet(out / "metrics" / "episode_metrics.parquet")
    agents = [POLICY] + [b.name for b in cfg.baselines]
    res = {"summary": _summary(df, cfg.metrics, agents, by_map=False),
           "per_map": _summary(df, cfg.metrics, agents, by_map=True)}
    eps = load_episodes(out, cfg)
    res["episodes"] = pl.DataFrame(
        [{k: (json.dumps(v) if isinstance(v, (list, dict)) or v is None else v)
          for k, v in m.items()} for m in eps],
        schema_overrides={"hours": pl.Float64, "wall_s": pl.Float64})
    for k, v in res.items():
        v.write_parquet(out / "metrics" / f"{k}.parquet")
    return res
