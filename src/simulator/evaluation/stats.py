"""Stage 3: metrics from the saved episodes, then means and paired differences
against the policy. Reads only what ``rollouts`` wrote."""

from __future__ import annotations


import numpy as np
import polars as pl

from .agents import POLICY
from .config import EvalConfig
from .episodes import encode_row
from .folder import EvalFolder
from .metrics import REGISTRY, Episode, evaluate

KEYS = ["map", "start", "seed"]          # what pairs episodes across agents
#: metrics whose paired difference (agent - policy, on the same map, start and seed) the
#: report shows; a pair counts only where both values are defined (time: both succeeded)
PAIRED_METRICS = ["time_to_goal", "path_length", "final_damage", "checkpoint_hits"]


def paired_delta(x: np.ndarray, y: np.ndarray) -> tuple[int, float]:
    """(pairs, mean of y - x) over the pairs where both are finite; NaN without pairs."""
    ok = np.isfinite(x) & np.isfinite(y)
    return int(ok.sum()), float((y[ok] - x[ok]).mean()) if ok.any() else float("nan")


class Statistics:
    """The metrics and statistics of the evaluation in ``folder``."""

    def __init__(self, cfg: EvalConfig, folder: EvalFolder):
        self.cfg, self.folder = cfg, folder

    def episode_metrics(self) -> pl.DataFrame:
        """One row per successful rollout (``status == "ok"``): agent, map, start, seed,
        outcome and one column per registered metric (the review sections of the report read
        more than the config lists). Written to ``metrics/episode_metrics.parquet``."""
        names = list(REGISTRY)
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
        """Means per agent and metric, overall and per map, and the paired differences
        against the policy, from the episode metrics. Writes ``metrics/summary``,
        ``per_map``, ``paired`` and ``episodes`` (every rollout, including the errors)."""
        df = self.folder.table("episode_metrics")
        res = {"summary": self._summary(df, by_map=False), "per_map": self._summary(df, by_map=True),
               "paired": self.paired_deltas(df)}
        res["episodes"] = pl.DataFrame(
            [encode_row(m) for m in self.folder.episodes(self.cfg)],
            schema_overrides={"hours": pl.Float64, "wall_s": pl.Float64}, infer_schema_length=None)
        for k, v in res.items():
            self.folder.save_table(k, v)
        return res

    def paired_deltas(self, df: pl.DataFrame) -> pl.DataFrame:
        """Paired differences against the policy: per map (and ``all``), agent and metric of
        ``PAIRED_METRICS``, the mean of (agent - policy) over the (map, start, seed) where both
        values are defined, and the number of pairs. Written to ``metrics/paired.parquet``."""
        rows = []
        names = [n for n in PAIRED_METRICS if n in df.columns]
        pol = df.filter(pl.col("agent") == POLICY)
        for a in [a.name for a in self.folder.agents() if a.name != POLICY]:
            j = pol.join(df.filter(pl.col("agent") == a), on=KEYS, suffix="_b")
            for mp in ["all", *sorted(df["map"].unique().to_list())]:
                d = j if mp == "all" else j.filter(pl.col("map") == mp)
                for n in names:
                    n_pairs, delta = paired_delta(d[n].to_numpy().astype(float), d[f"{n}_b"].to_numpy().astype(float))
                    rows.append(dict(map=mp, agent=a, metric=n, pairs=n_pairs, delta=delta))
        return pl.DataFrame(rows, schema={"map": pl.Utf8, "agent": pl.Utf8, "metric": pl.Utf8,
                                          "pairs": pl.Int64, "delta": pl.Float64})

    def _summary(self, df: pl.DataFrame, by_map: bool) -> pl.DataFrame:
        rows = []
        for mp in sorted(df["map"].unique().to_list()) if by_map else [None]:
            d = df if mp is None else df.filter(pl.col("map") == mp)
            for name in self.cfg.metrics:
                for a in [a.name for a in self.folder.agents()]:
                    v = d.filter(pl.col("agent") == a)[name].to_numpy().astype(float)
                    v = v[np.isfinite(v)]
                    rows.append(dict(map=mp or "all", metric=name, agent=a, n=int(v.size),
                                     mean=float(v.mean()) if v.size else float("nan")))
        return pl.DataFrame(rows, schema={"map": pl.Utf8, "metric": pl.Utf8, "agent": pl.Utf8,
                                          "n": pl.Int64, "mean": pl.Float64})
