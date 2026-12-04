---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/__init__.py
---

# evaluation

Component note for `src/simulator/evaluation/`, the `eval-policy` command.

## Purpose

One staged, reproducible evaluation for any planner policy: a YAML config names the maps (with sha256), seeds, start times and baselines; the policy and the baselines sail every (map, start, seed); metrics are computed afterwards from the saved trajectories; a Quarto/LaTeX PDF reports an overview, every map with its routes (each with your notes) and an appendix with the rest. The planners' own evaluations ([planner.evaluate](../planner/planner.evaluate.md), [rhplan.pipeline](../rhplan/rhplan.pipeline.md)) stay as they are; `eval-policy` compares finished policies across maps.

## Public API

```bash
uv pip install --python .venv -e ".[eval]"     # pydantic, pyyaml, polars, jupyter; the PDF also needs quarto
eval-policy --policy data/results/rh_synthetic --config data/scenarios/eval_synthetic.yaml --workers 6
eval-policy ... --skip-run          # reuse the saved rollouts, recompute metrics and report
eval-policy ... --maps id1,id2      # only these maps of the config
eval-maps                           # the behaviour test maps and data/scenarios/eval_testmaps.yaml
```

| Module | Note |
|---|---|
| `config.py` | [evaluation.config](evaluation.config.md): the YAML config, validated with pydantic |
| `maps.py` | [evaluation.maps](evaluation.maps.md): stage 1, maps to verified local files |
| `rollouts.py` | [evaluation.rollouts](evaluation.rollouts.md): stage 2, trajectories as parquet, baseline cache |
| `metrics.py` | [evaluation.metrics](evaluation.metrics.md): the metric registry (`@metric`) |
| `stats.py` | [evaluation.stats](evaluation.stats.md): stage 3, metrics, intervals and paired tests |
| `report.py` | [evaluation.report](evaluation.report.md): stage 4, the generated `.qmd` and `quarto render` |
| `reportlib.py` | [evaluation.reportlib](evaluation.reportlib.md): tables and figures of the report |
| `cli.py` | [evaluation.cli](evaluation.cli.md): the `eval-policy` command, `run.json`, exit status |
| `playback.py` | [evaluation.playback](evaluation.playback.md): the expected best path on a test map, and its animation |
| `testmaps.py` | [evaluation.testmaps](evaluation.testmaps.md): eight synthetic maps that test sailing behaviours, `eval-maps` |

## How it works

```mermaid
flowchart LR
    cfg[config YAML] --> maps[maps: resolve + sha256]
    maps --> roll[rollouts: policy + baselines x map x start x seed]
    roll -->|parquet + episodes.jsonl| met[metrics: registry]
    met --> st[stats: mean, CI, paired tests]
    st --> rep[report: qmd -> LaTeX PDF]
```

Output folder (`--out`, default `data/results/eval/<config name>`):

| Path | Written by | Content |
|---|---|---|
| `config.resolved.yaml` | cli | the validated config (also in the report appendix) |
| `../_baselines/` | rollouts | the baseline episodes shared by all evaluations ([evaluation.rollouts](evaluation.rollouts.md)) |
| `run.json` | cli | git commit and dirty flag, config hash, package version, code hash, platform, date, stage times, episode counts, status |
| `maps/resolved.json` | maps | id → local path, sha256, source |
| `scenarios/<agent>__<map>.json` | rollouts | scenario with the config's checkpoints, when it overrides them |
| `rollouts/<agent>/<map>/<start>_s<seed>.parquet` | rollouts | the trajectory of one episode |
| `rollouts/<agent>/<map>/episodes.jsonl`, `key.json` | rollouts | episode meta rows; fingerprint of the inputs |
| `metrics/episode_metrics.parquet` | stats | one row per finished episode, one column per metric |
| `metrics/summary.parquet`, `per_map.parquet`, `episodes.parquet` | stats | aggregate tables; every episode incl. crashes |
| `report/report.qmd` | report | the source of the report |
| `doc/reports/policyreport/<output folder name>.pdf` (from the repo root; `--pdf-dir`) | report | the PDF report |
| `report/notes/overview.qmd`, `report/notes/map-<map id>.qmd` | you | your notes, included at the end of the overview and of each map's section, never overwritten |

The agents are the policy (named `policy`) and the config's baselines. Episodes are paired across agents by (map, start, seed): every agent sails the same departures with the same damage seed, so each baseline is tested against the policy on matched episodes.

Policies load through the viewer's policy registry ([viewer.policies](../viewer/viewer.policies.md)): any folder that a registered `PolicySource` recognises works, and a baseline is either another folder or one of the source's `comparisons` (for `sailor-rhplan` folders: `waypoint`, `threshold`, `naive`, `isochrone`, `line-following`). So this package never imports `planners` ([architecture › Two packages](../guides/architecture.md#two-packages)).

## Gotchas

- DataFrames are polars throughout (no pandas). Rollout workers are **spawned**, not forked: polars' thread pool in the parent does not survive fork, and a forked pool deadlocks ([utils.parallel](../utils/utils.parallel.md)).
- Reproducible: the task order is fixed, the seed is the simulator's damage seed (and the policy controller's), bootstraps are seeded, parquet rows are sorted. A rerun of the same config gives the same `summary.parquet`; `--skip-run` too.
- A `sailor-plan` policy is synthesised for its map and checkpoints: evaluate it on that map, and do not override its checkpoints. The receding-horizon planner replans, so it sails any map and checkpoints its scenario can be resolved on.

## Tests

`tests/test_evaluation.py`, see [evaluation.cli › Tests](evaluation.cli.md#tests) and [testing](../reference/testing.md).

## Related

[viewer.policies](../viewer/viewer.policies.md) · [utils.stats](../utils/utils.stats.md) · [utils.plotting](../utils/utils.plotting.md) · [rhplan.pipeline](../rhplan/rhplan.pipeline.md)
