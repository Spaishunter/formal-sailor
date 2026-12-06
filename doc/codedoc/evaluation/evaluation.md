---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/__init__.py
---

# evaluation

Component note for `src/simulator/evaluation/`, the `eval-policy` command.

## Purpose

One staged, reproducible **review of one policy** (usually one change to the receding-horizon planner): a YAML config names what to evaluate on (the maps with sha256, seeds, start times, metrics, report) and the `eval-policy` flags name who sails (the policy with its settings, optionally other configurations, the comparison controllers); they all sail the same runs of each map, (start, seed) pairs chosen by `--preset` (`dev`: one, `full`: ten). Every policy an earlier evaluation sailed is absorbed as a frozen *earlier policy* with its commit ([evaluation.history](evaluation.history.md)), the expected best paths of the test maps are found ([evaluation.bestpaths](evaluation.bestpaths.md)), metrics are computed afterwards from the saved trajectories and plan records, and a Quarto/LaTeX PDF answers four questions: how does the policy behave, how much compute does it need, how does it compare with the policies tested before, and how does it work inside (with your own figures). Plain means, differences and counts: no confidence intervals or p-values in the report. The planners' own evaluations ([planner.evaluate](../planner/planner.evaluate.md), [rhplan.pipeline](../rhplan/rhplan.pipeline.md)) stay as they are; `eval-policy` compares finished policies across maps.

## Public API

```bash
uv pip install --python .venv -e ".[eval]"     # pydantic, pyyaml, polars, jupyter; the PDF also needs quarto
eval-policy --policy data/results/coarse_test/fine --config data/scenarios/eval_maps.yaml --baselines waypoint,isochrone,naive --workers 6
eval-policy --config data/scenarios/eval_maps.yaml --policy data/results/coarse_test/fine \
    --compare rh-w5=data/results/rh_melissa_long --settings "rh-w5={window_days: 5, n_headings: 16}" --baselines all
eval-policy ... --preset full       # 10 runs per agent and map instead of one (dev, the default)
POLICY=data/results/coarse_test/coarse050 scripts/eval_policies.sh review [dev|full]   # review one policy
scripts/eval_policies.sh [dev|full] # every receding-horizon configuration as flags, against all baselines
bash data/results/eval/<out>/watch.sh MAP_ID RUN   # re-sail a run in the viewer, every agent side by side
eval-policy ... --skip-run          # reuse the saved rollouts, recompute metrics and report
eval-policy ... --maps id1,id2      # only these maps of the config
eval-policy ... --no-history        # leave out the earlier policies; --no-best-paths: skip the best paths
eval-maps                           # the behaviour test maps and data/scenarios/eval_testmaps.yaml (mapgen)
```

| Module | Main class | Note |
|---|---|---|
| `config.py` | `EvalConfig` (`load`, `parse`, `with_preset`), `MapSpec.path` | [evaluation.config](evaluation.config.md): the YAML config (maps, metrics, report), validated with pydantic; stage 1, each map checked against its sha256 |
| `agents.py` | `Agent` (`from_flags`) | [evaluation.agents](evaluation.agents.md): who sails, from the flags; `out/agents.json` |
| `folder.py` | `EvalFolder` | [evaluation.folder](evaluation.folder.md): the output folder, every path and file the stages share |
| `episodes.py` | `EpisodeStore`, `new_meta`, `encode_row`, `decode` | [evaluation.episodes](evaluation.episodes.md): an episode's meta schema, JSON columns and files, written, read and copied |
| `rollouts.py` | `Rollouts`, `Sailor`, `EpisodeCache` | [evaluation.rollouts](evaluation.rollouts.md): stage 2, trajectories and plan records as parquet, baseline cache |
| `history.py` | `History` | [evaluation.history](evaluation.history.md): the earlier policies of other evaluations, absorbed without sailing |
| `bestpaths.py` | `BestPaths` | [evaluation.bestpaths](evaluation.bestpaths.md): the expected best paths of the test maps, cached |
| `metrics.py` | `Metric`, `Episode` (`@metric`) | [evaluation.metrics](evaluation.metrics.md): the metric registry |
| `stats.py` | `Statistics` | [evaluation.stats](evaluation.stats.md): stage 3, metrics, means, paired differences |
| `report.py` | `QuartoReport` | [evaluation.report](evaluation.report.md): stage 4, the generated `.qmd` and `quarto render` |
| `reportlib/` | `Report` | [evaluation.reportlib](evaluation.reportlib.md): tables and figures of the report, one module per part: [base](evaluation.reportlib.base.md), [tables](evaluation.reportlib.tables.md), [compute](evaluation.reportlib.compute.md), [mapviews](evaluation.reportlib.mapviews.md), [charts](evaluation.reportlib.charts.md), [latex](evaluation.reportlib.latex.md), [settings](evaluation.reportlib.settings.md) |
| `cli.py` | `Evaluation` | [evaluation.cli](evaluation.cli.md): the `eval-policy` command, the stages in order, `run.json`, exit status |
| `watch.py` | `Watch` | [evaluation.watch](evaluation.watch.md): `out/watch.sh` and `sailor-sim view --eval`, the runs re-sailed in the viewer |

## How it works

```mermaid
flowchart LR
    cfg[EvalConfig: YAML + preset] --> maps[MapSpec.path: sha256]
    flags[Agent.from_flags] --> roll
    maps --> roll[Rollouts: every agent x the runs of each map]
    roll --> hist[History: earlier policies of other evaluations]
    hist --> best[BestPaths: expected best paths, cached]
    best -->|parquet + episodes.jsonl| met[Statistics: metric registry]
    met --> st[Statistics: means, paired differences]
    st --> rep[QuartoReport: qmd -> LaTeX PDF]
    roll --> watch[Watch: watch.sh, runs in the viewer]
```

`cli.Evaluation` runs the stages in order. Each stage is a class that reads and writes the output folder only through `EvalFolder` ([evaluation.folder](evaluation.folder.md)), so each can be rerun on its own (`--skip-run` starts at the metrics).

Output folder (`--out`, default `data/results/eval/<config name>-<policy folder name>`):

| Path | Written by | Content |
|---|---|---|
| `config.resolved.yaml` | cli | the validated config with the preset's `runs`, file paths absolute (also in the report appendix) |
| `agents.json` | cli | who sails: name, policy folder, controller, settings ([evaluation.agents](evaluation.agents.md)) |
| `watch.sh` | cli | one `sailor-sim view --eval` line per run ([evaluation.watch](evaluation.watch.md)) |
| `../_baselines/` | rollouts | the baseline episodes shared by all evaluations ([evaluation.rollouts](evaluation.rollouts.md)) |
| `run.json` | cli | git commit and dirty flag, preset, config hash, package version, code hash, platform, date, stage times, episode counts, status |
| `maps/resolved.json` | maps | id → local path, sha256, source |
| `scenarios/<agent>__<map>.json` | rollouts | the map's scenario with an agent's `--settings` laid over it |
| `rollouts/<agent>/<map>/<start>_s<seed>.parquet` | rollouts | the trajectory of one episode |
| `rollouts/<agent>/<map>/<start>_s<seed>_windows.parquet` | rollouts | the plan records of a planning policy: one row per replan, what it predicted and what it cost |
| `rollouts/<agent>/<map>/<start>_s<seed>_values.parquet` | rollouts | the plans' value maps: J per cell at each replan (the weather series of the report) |
| `rollouts/<agent>/<map>/episodes.jsonl`, `key.json` | rollouts | episode meta rows (with `plan`, the plan scalars); fingerprint of the inputs |
| `history.json`, `rollouts/<name>@<commit>/` | history | the earlier evaluations absorbed and left out; the copied episodes of each earlier policy |
| `bestpaths.json`, `../_bestpaths/` | best paths | the expected best path per test map and departure; the cache shared by all evaluations |
| `metrics/episode_metrics.parquet` | stats | one row per finished episode, one column per metric |
| `metrics/summary.parquet`, `per_map.parquet`, `episodes.parquet` | stats | aggregate tables; every episode incl. crashes |
| `metrics/paired.parquet` | stats | paired differences of every agent against the policy, per map and over all |
| `report/report.qmd` | report | the source of the report |
| `doc/reports/policyreport/<output folder name>.pdf` (from the repo root; `--pdf-dir`) | report | the PDF report |
| `report/notes/*.qmd` | you | your notes and figures (`change`, `verdict`, `overview`, `compute`, `inside`, `map-<map id>`), included in their sections, never overwritten ([evaluation.report](evaluation.report.md)) |

The agents are the policy (named `policy`) and those of the flags `--compare` and `--baselines` ([evaluation.agents](evaluation.agents.md)), plus the earlier policies of other evaluations ([evaluation.history](evaluation.history.md)).
The main config `data/scenarios/eval_maps.yaml` has 13 maps: the eight behaviour test maps, the four known-optimal benchmarks (`bench_*`) and Melissa. Per policy that is 13 episodes with `--preset dev`, 130 with `full` and 320 with `all` (every departure × seeds 0..9).
The test maps and their expected best paths live in [mapgen](../mapgen/mapgen.md): they are maps like any other here. Episodes are paired across agents by (map, start, seed): every agent sails the same departures with the same damage seed, so each baseline is tested against the policy on matched episodes.

Policies load through the viewer's policy registry ([viewer.policies](../viewer/viewer.policies.md)): any folder that a registered `PolicySource` recognises works, and a baseline is either another folder or one of the source's `comparisons` (for `sailor-rhplan` folders: `waypoint`, `threshold`, `naive`, `isochrone`, `line-following`). So this package never imports `planners` ([architecture › Two packages](../guides/architecture.md#two-packages)).

## Gotchas

- DataFrames are polars throughout (no pandas). Rollout workers are **spawned**, not forked: polars' thread pool in the parent does not survive fork, and a forked pool deadlocks ([utils.parallel](../utils/utils.parallel.md)).
- Earlier policies are frozen: their episodes are copied, never re-sailed, so they show the result of the code in their label's commit ([evaluation.history](evaluation.history.md)).
- Reproducible: the task order is fixed, the seed is the simulator's damage seed (and the policy controller's), bootstraps are seeded, parquet rows are sorted. A rerun of the same config gives the same `summary.parquet`; `--skip-run` too.
- A `sailor-plan` policy is synthesised for its map and checkpoints: evaluate it on that map. The receding-horizon planner replans, so it sails any map and checkpoints its scenario can be resolved on.

## Tests

`tests/test_evaluation.py`, see [evaluation.cli › Tests](evaluation.cli.md#tests) and [testing](../reference/testing.md).

## Related

[viewer.policies](../viewer/viewer.policies.md) · [utils.stats](../utils/utils.stats.md) · [utils.plotting](../utils/utils.plotting.md) · [rhplan.pipeline](../rhplan/rhplan.pipeline.md)
