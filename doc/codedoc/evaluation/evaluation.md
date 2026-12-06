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
The main config `data/scenarios/eval_maps.yaml` has 15 maps: the eight behaviour test maps, the four known-optimal benchmarks (`bench_*`) and three real storms with archived GFS forecasts: Melissa, and off the proposal's Florida coast the Imelda swell storm (`florida_imelda`) and the January 2025 Gulf Stream gale (`florida_jan_gale`; maps from `scripts/build_florida_storms.sh`, scenarios `rh_florida_*_gfs.json`, 7-day missions). Per policy that is 15 episodes with `--preset dev`, 150 with `full` and 400 with `all` (every departure × seeds 0..9).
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
- Earlier policies are frozen: their episodes are copied, never re-sailed, so they show the result of the code in their label's commit ([evaluation.history](evaluation.history.md)).
- Reproducible: the task order is fixed, the seed is the simulator's damage seed (and the policy controller's), bootstraps are seeded, parquet rows are sorted. A rerun of the same config gives the same `summary.parquet`; `--skip-run` too.
- A `sailor-plan` policy is synthesised for its map and checkpoints: evaluate it on that map. The receding-horizon planner replans, so it sails any map and checkpoints its scenario can be resolved on.

## Tests

`tests/test_evaluation.py`, see [evaluation.cli › Tests](evaluation.cli.md#tests) and [testing](../reference/testing.md).

## Related

[viewer.policies](../viewer/viewer.policies.md) · [utils.stats](../utils/utils.stats.md) · [utils.plotting](../utils/utils.plotting.md) · [rhplan.pipeline](../rhplan/rhplan.pipeline.md)
