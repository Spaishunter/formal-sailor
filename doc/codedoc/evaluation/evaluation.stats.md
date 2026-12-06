---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/stats.py
---

# evaluation.stats

Part of [evaluation](evaluation.md).

## Purpose

Stage 3: compute the metrics from the saved rollouts, then the means per agent and the paired differences against the policy. No confidence intervals and no significance tests: the review reports plain means, differences and counts.

## Public API

| Name | Meaning |
|---|---|
| `Statistics(cfg, folder)` | the stage on an [EvalFolder](evaluation.folder.md) |
| `Statistics.episode_metrics() -> pl.DataFrame` | one row per finished episode (`agent, map, start, seed, outcome`, one column per registered metric, so the review sections of the report have the ones the config does not list) → `metrics/episode_metrics.parquet`; `RuntimeError` if no episode finished |
| `Statistics.summarise() -> {summary, per_map, paired, episodes}` | aggregate tables → `metrics/*.parquet` |
| `Statistics.paired_deltas(df) -> pl.DataFrame` | `map` (and `all`), `agent, metric, pairs, delta`: the mean of (agent − policy) over the (map, start, seed) where both values exist, for `PAIRED_METRICS` (time to goal, path length, final damage, checkpoints) → `metrics/paired.parquet` |
| `paired_delta(x, y) -> (pairs, mean of y − x)` | over the pairs where both are finite; NaN without pairs |
`summary` / `per_map` columns: `map` (`all` in summary), `metric, agent, n, mean` (n = the episodes with a finite value).

## How it works

`episodes.parquet` has one row per meta row, its lists and dicts as JSON text (`episodes.encode_row`, [evaluation.episodes](evaluation.episodes.md)). Pairs are joined on (map, start, seed). Crashed episodes are not in `episode_metrics`, so a pair with a crash on either side drops out of the paired difference; `episodes.parquet` keeps them for the report.

## Gotchas

- Episodes from the same start sail the same weather, so many seeds per start say less than as many starts. Read a difference together with its number of pairs.
- A mean over few episodes (`--preset dev`: one per map) is one run; use `--preset full` before trusting a difference.

## Tests

`test_paired_delta_and_plan_metrics_without_plans`; `test_pipeline_end_to_end` checks that `--skip-run` and a rerun give the same `summary.parquet`.

## Related

[evaluation.metrics](evaluation.metrics.md) · [evaluation.reportlib](evaluation.reportlib.md)
