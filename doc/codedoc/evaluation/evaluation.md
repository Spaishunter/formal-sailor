---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/__init__.py
---

# evaluation

Component note for `src/simulator/evaluation/`, the `eval-policy` command.

## Purpose

One staged, reproducible evaluation for any planner policy: a YAML config names what to evaluate on (the maps with sha256, seeds, start times, metrics, report) and the `eval-policy` flags name who sails (the policy, other policy configurations with their settings, the comparison controllers); they all sail the same runs of each map, (start, seed) pairs chosen by `--preset` (`dev`: one, `full`: ten); metrics are computed afterwards from the saved trajectories; a Quarto/LaTeX PDF reports an overview, every map with its routes (each with your notes) and an appendix with the rest. The planners' own evaluations ([planner.evaluate](../planner/planner.evaluate.md), [rhplan.pipeline](../rhplan/rhplan.pipeline.md)) stay as they are; `eval-policy` compares finished policies across maps.

## Public API

```bash
uv pip install --python .venv -e ".[eval]"     # pydantic, pyyaml, polars, jupyter; the PDF also needs quarto
eval-policy --policy data/results/coarse_test/fine --config data/scenarios/eval_maps.yaml --baselines waypoint,isochrone,naive --workers 6
eval-policy --config data/scenarios/eval_maps.yaml --policy data/results/coarse_test/fine \
    --compare rh-w5=data/results/rh_melissa_long --settings "rh-w5={window_days: 5, n_headings: 16}" --baselines all
eval-policy ... --preset full       # 10 runs per agent and map instead of one (dev, the default)
scripts/eval_policies.sh [dev|full] # every receding-horizon configuration as flags, against all baselines
bash data/results/eval/<out>/watch.sh MAP_ID RUN   # re-sail a run in the viewer, every agent side by side
eval-policy ... --skip-run          # reuse the saved rollouts, recompute metrics and report
eval-policy ... --maps id1,id2      # only these maps of the config
eval-maps                           # the behaviour test maps and data/scenarios/eval_testmaps.yaml (mapgen)
```

| Module | Main class | Note |
|---|---|---|
| `config.py` | `EvalConfig` (`load`, `parse`, `with_preset`), `MapSpec.path` | [evaluation.config](evaluation.config.md): the YAML config (maps, metrics, report), validated with pydantic; stage 1, each map checked against its sha256 |
| `agents.py` | `Agent` (`from_flags`) | [evaluation.agents](evaluation.agents.md): who sails, from the flags; `out/agents.json` |
| `folder.py` | `EvalFolder` | [evaluation.folder](evaluation.folder.md): the output folder, every path and file the stages share |
| `rollouts.py` | `Rollouts`, `Sailor`, `EpisodeCache` | [evaluation.rollouts](evaluation.rollouts.md): stage 2, trajectories as parquet, baseline cache |
| `metrics.py` | `Metric`, `Episode` (`@metric`) | [evaluation.metrics](evaluation.metrics.md): the metric registry |
| `stats.py` | `Statistics` | [evaluation.stats](evaluation.stats.md): stage 3, metrics, intervals and paired tests |
| `report.py` | `QuartoReport` | [evaluation.report](evaluation.report.md): stage 4, the generated `.qmd` and `quarto render` |
| `reportlib.py` | `Report` | [evaluation.reportlib](evaluation.reportlib.md): tables and figures of the report |
| `cli.py` | `Evaluation` | [evaluation.cli](evaluation.cli.md): the `eval-policy` command, the stages in order, `run.json`, exit status |
| `watch.py` | `Watch` | [evaluation.watch](evaluation.watch.md): `out/watch.sh` and `sailor-sim view --eval`, the runs re-sailed in the viewer |

## How it works

```mermaid
flowchart LR
    cfg[EvalConfig: YAML + preset] --> maps[MapSpec.path: sha256]
    flags[Agent.from_flags] --> roll
    maps --> roll[Rollouts: every agent x the runs of each map]
    roll -->|parquet + episodes.jsonl| met[Statistics: metric registry]
    met --> st[Statistics: mean, CI, paired tests]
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
| `rollouts/<agent>/<map>/episodes.jsonl`, `key.json` | rollouts | episode meta rows; fingerprint of the inputs |
| `metrics/episode_metrics.parquet` | stats | one row per finished episode, one column per metric |
| `metrics/summary.parquet`, `per_map.parquet`, `episodes.parquet` | stats | aggregate tables; every episode incl. crashes |
| `report/report.qmd` | report | the source of the report |
| `doc/reports/policyreport/<output folder name>.pdf` (from the repo root; `--pdf-dir`) | report | the PDF report |
| `report/notes/overview.qmd`, `report/notes/map-<map id>.qmd` | you | your notes, included at the end of the overview and of each map's section, never overwritten |

The agents are the policy (named `policy`) and those of the flags `--compare` and `--baselines` ([evaluation.agents](evaluation.agents.md)).
The test maps and their expected best paths live in [mapgen](../mapgen/mapgen.md): they are maps like any other here. Episodes are paired across agents by (map, start, seed): every agent sails the same departures with the same damage seed, so each baseline is tested against the policy on matched episodes.

Policies load through the viewer's policy registry ([viewer.policies](../viewer/viewer.policies.md)): any folder that a registered `PolicySource` recognises works, and a baseline is either another folder or one of the source's `comparisons` (for `sailor-rhplan` folders: `waypoint`, `threshold`, `naive`, `isochrone`, `line-following`). So this package never imports `planners` ([architecture › Two packages](../guides/architecture.md#two-packages)).

### Damage sensitivity sweep

`scripts/damage_sweep.py` runs `eval-policy` once per damage setting on the storm test maps (default `maze`, `storm_window`, `wind_channel`, `storm_maze`, `turn_back`, maps and seeds from `data/scenarios/eval_step_hours.yaml`, `--preset all`). Each setting writes its own config and map scenarios with `damage` set ([rhplan.base.config](../rhplan/rhplan.base.config.md)), so every agent sails against that "true" damage model: `policy` (the planner with the true model), `rh-nominal` (`--compare` with `--settings` `damage: {}` and `true_damage` = the setting: the planner with the nominal model, the misspecified case; left out at the nominal setting, where it is `policy`) and the comparison controllers. `--factors` multiplies the three damage rates (`damage_base_per_h`, `damage_gust_coeff`, `damage_wave_coeff`); `--param NAME --values ...` sets one parameter (e.g. `damage_gust_limit_mps`) instead. Output: `<out>/runs/<setting>/` (an ordinary `eval-policy` folder each), `<out>/summary.csv` and `<out>/per_map.csv` (success, loss and final damage per agent and setting); `--summarize-only` rebuilds them.

```bash
python scripts/damage_sweep.py --policy data/results/diag/maze --out data/results/eval/damage_sweep --workers 5
python scripts/damage_sweep.py --policy data/results/diag/maze --param damage_gust_limit_mps \
    --values 16,19,22,26,30,34 --out data/results/eval/damage_sweep_gust_limit --workers 5
```

The test-map storms gust 32-36 m/s, far beyond the nominal 22 m/s limit, and their waves stay below 2 m, so the sweep tests storm avoidance, not borderline weather, and not the wave terms.

### Per-leg progress calibration

A long mission is a chain of legs, one per replan, and each window predicts its leg: `pr_progress_exec`, the probability that by the next replan the drone is alive and past the window's checkpoint or in its progress state. The missions record whether it happened (`progressed` in `windows.csv`, [rhplan.base.synth › Progress states](../rhplan/rhplan.base.synth.md#progress-states)). `scripts/progress_calibration.py` runs `sailor-rhplan run` (`rh-policy`, levels a and c) on the test maps with short legs (`--replan-hours`, default 6 h; `--mode`, default `subgoal`) and compares the two. Output: `<out>/<map>/` (one run per map), `<out>/calibration.csv` (per level and probability bin: legs, mean predicted, observed fraction), `<out>/legs.csv` (per level: legs, predicted and observed totals, Brier score, and z = (observed − predicted) / √Σ p(1 − p)) and `<out>/calibration.png`; `--analyze-only` rebuilds them.

```bash
python scripts/progress_calibration.py --maps maze,reef_current,storm_window,turn_back \
    --replan-hours 6 --mode subgoal --out data/results/eval/legs --workers 5
```

With these settings (5 level-a runs per start, 3 starts per map): level a, 375 legs, 191.2 predicted against 185 observed (z = −1.5); level c, 83 legs, 39.3 against 36 (z = −1.7). Both are within noise. Level a samples the window MDP the plan was made on, so it checks the computation; level c adds forecast error and leans slightly optimistic, as expected, but 83 legs cannot tell more.

## Gotchas

- DataFrames are polars throughout (no pandas). Rollout workers are **spawned**, not forked: polars' thread pool in the parent does not survive fork, and a forked pool deadlocks ([utils.parallel](../utils/utils.parallel.md)).
- Reproducible: the task order is fixed, the seed is the simulator's damage seed (and the policy controller's), bootstraps are seeded, parquet rows are sorted. A rerun of the same config gives the same `summary.parquet`; `--skip-run` too.
- A `sailor-plan` policy is synthesised for its map and checkpoints: evaluate it on that map. The receding-horizon planner replans, so it sails any map and checkpoints its scenario can be resolved on.

## Tests

`tests/test_evaluation.py`, see [evaluation.cli › Tests](evaluation.cli.md#tests) and [testing](../reference/testing.md).

## Related

[viewer.policies](../viewer/viewer.policies.md) · [utils.stats](../utils/utils.stats.md) · [utils.plotting](../utils/utils.plotting.md) · [rhplan.pipeline](../rhplan/rhplan.pipeline.md)
