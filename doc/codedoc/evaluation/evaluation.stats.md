---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/stats.py
---

# evaluation.stats

Part of [evaluation](evaluation.md).

## Purpose

Stage 3: compute the metrics from the saved rollouts, then means, 95 % intervals and paired tests of each baseline against the policy.

## Public API

| Name | Meaning |
|---|---|
| `Statistics(cfg, folder)` | the stage on an [EvalFolder](evaluation.folder.md) |
| `Statistics.episode_metrics() -> pl.DataFrame` | one row per finished episode (`agent, map, start, seed, outcome`, one column per metric) → `metrics/episode_metrics.parquet`; `RuntimeError` if no episode finished |
| `Statistics.summarise() -> {summary, per_map, episodes}` | aggregate tables → `metrics/*.parquet` |
| `mean_ci(values, binary, seed=0) -> (n, mean, low, high)` | Wilson ([utils.stats](../utils/utils.stats.md)) for 0/1 values, else a percentile bootstrap of the mean (2000 resamples, seeded) |
| `paired_test(x, y, binary) -> (pairs, p)` | exact McNemar (binomial test on the discordant pairs) or Wilcoxon signed-rank; NaN pairs dropped; identical samples give p = 1 |

`summary` / `per_map` columns: `map` (`all` in summary), `metric, agent, n, mean, ci_low, ci_high, pairs, p_value, marker, best`; `marker` is `*` below p = 0.05 and `**` below 0.01.

## How it works

Pairs are joined on (map, start, seed). Crashed episodes are not in `episode_metrics`, so a pair with a crash on either side drops out of the test; `episodes.parquet` keeps them for the report.

## Gotchas

- The bootstrap treats episodes as independent. Episodes from the same start sail the same weather; with many seeds per start the interval is optimistic. Prefer more starts over more seeds.
- No correction for multiple tests: one test per metric and baseline.

## Tests

`test_intervals_and_paired_tests_are_deterministic`; `test_pipeline_end_to_end` checks that `--skip-run` and a rerun give the same `summary.parquet`.

## Related

[evaluation.metrics](evaluation.metrics.md) · [evaluation.reportlib](evaluation.reportlib.md)
