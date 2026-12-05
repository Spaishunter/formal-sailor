"""Stage 3: metrics from the saved episodes, then means, intervals and paired
tests. Reads only what ``rollouts`` wrote."""

from __future__ import annotations

import json

import numpy as np
import polars as pl
from scipy.stats import binomtest, wilcoxon

from ..utils.stats import wilson
from .agents import POLICY
from .config import EvalConfig
from .folder import EvalFolder
from .metrics import REGISTRY, Episode, evaluate

KEYS = ["map", "start", "seed"]          # what pairs episodes across agents
N_BOOT = 2000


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


class Statistics:
    """The metrics and statistics of the evaluation in ``folder``."""

    def __init__(self, cfg: EvalConfig, folder: EvalFolder):
        self.cfg, self.folder = cfg, folder

    def episode_metrics(self) -> pl.DataFrame:
        """One row per successful rollout (``status == "ok"``): agent, map, start, seed,
        outcome and one column per config metric, and the metric the report ranks by.
        Written to ``metrics/episode_metrics.parquet``."""
        names = list(dict.fromkeys(self.cfg.metrics + [self.cfg.report.worst_by]))
        rows = []
        for m in self.folder.episodes(self.cfg):
            if m["status"] != "ok":
                continue
            ep = Episode(m, self.folder.trajectory(m["traj"]))
            rows.append(dict(agent=m["agent"], map=m["map"], start=m["start"], seed=m["seed"],
                             outcome=m["outcome"], **evaluate(names, ep)))
        if not rows:
            raise RuntimeError("no episode finished without an error: nothing to measure")
        df = pl.DataFrame(rows, schema_overrides={n: pl.Float64 for n in names}).sort(["agent", *KEYS])
        self.folder.save_table("episode_metrics", df)
        return df

    def summarise(self) -> dict[str, pl.DataFrame]:
        """Means, 95 % intervals and paired tests (each baseline against the policy on
        the same (map, start, seed)), overall and per map, from the episode metrics.
        Writes ``metrics/summary``, ``per_map`` and ``episodes`` (every rollout,
        including the errors)."""
        df = self.folder.table("episode_metrics")
        res = {"summary": self._summary(df, by_map=False), "per_map": self._summary(df, by_map=True)}
        res["episodes"] = pl.DataFrame(
            [{k: (json.dumps(v) if isinstance(v, (list, dict)) or v is None else v) for k, v in m.items()}
             for m in self.folder.episodes(self.cfg)],
            schema_overrides={"hours": pl.Float64, "wall_s": pl.Float64})
        for k, v in res.items():
            self.folder.save_table(k, v)
        return res

    def _summary(self, df: pl.DataFrame, by_map: bool) -> pl.DataFrame:
        rows = []
        for mp in sorted(df["map"].unique().to_list()) if by_map else [None]:
            d = df if mp is None else df.filter(pl.col("map") == mp)
            for name in self.cfg.metrics:
                m = REGISTRY[name]
                pol = d.filter(pl.col("agent") == POLICY).select([*KEYS, name])
                block = []
                for a in [a.name for a in self.folder.agents()]:
                    da = d.filter(pl.col("agent") == a)
                    n, mean, lo, hi = mean_ci(da[name].to_numpy().astype(float), m.binary)
                    pairs, p = 0, float("nan")
                    if a != POLICY:
                        j = pol.join(da.select([*KEYS, name]), on=KEYS, suffix="_b")
                        pairs, p = paired_test(j[name].to_numpy().astype(float),
                                               j[f"{name}_b"].to_numpy().astype(float), m.binary)
                    mark = "**" if p < 0.01 else "*" if p < 0.05 else ""        # NaN: no mark
                    block.append(dict(map=mp or "all", metric=name, agent=a, n=n, mean=mean,
                                      ci_low=lo, ci_high=hi, pairs=pairs, p_value=p, marker=mark))
                finite = [r["mean"] for r in block if np.isfinite(r["mean"])]
                best = (None if m.higher_is_better is None or not finite
                        else max(finite) if m.higher_is_better else min(finite))
                for r in block:
                    r["best"] = best is not None and np.isfinite(r["mean"]) and bool(np.isclose(r["mean"], best))
                rows += block
        return pl.DataFrame(rows, schema_overrides={"map": pl.Utf8, "mean": pl.Float64, "ci_low": pl.Float64,
                                                    "ci_high": pl.Float64, "p_value": pl.Float64})
