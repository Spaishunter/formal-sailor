---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/cli.py
---

# evaluation.cli

Part of [evaluation](evaluation.md).

## Purpose

The `eval-policy` command: runs the stages in order and records the run.

## Public API

```
eval-policy --policy <folder> --config <eval.yaml> [--compare NAME=FOLDER ...] [--settings NAME=MAPPING ...]
            [--baselines c1,c2|all] [--preset dev|full|all] [--out <dir>] [--pdf-dir <dir>] [--skip-run] [--maps m1,m2] [--workers N] [--no-report]
            [--no-history] [--history-root <dir>] [--no-best-paths]
```

The config file says **what** the agents are evaluated on (maps, seeds, starts, metrics, report). The flags say **who** sails. A repeatable evaluation with many agents goes in a shell script.

| Option | Meaning |
|---|---|
| `--policy` | the evaluated policy (agent `policy`): a `sailor-plan run` or `sailor-rhplan run` output folder (any folder a registered policy source recognises) |
| `--config` | the evaluation config ([evaluation.config](evaluation.config.md)): maps, metrics, report, no agents |
| `--compare NAME=FOLDER` | another policy, or another configuration of a policy, sailed beside it (an "own" agent in the report); repeatable ([evaluation.agents](evaluation.agents.md)) |
| `--settings NAME=MAPPING` | planner settings laid over each map's scenario for the agent `NAME` (`policy` or a `--compare` name), a YAML mapping: `"rh-w5={window_days: 5, late_step_hours: [6, 12]}"`; repeatable, later keys win. On a map without `scenario` they go over the folder's own scenario ([evaluation.agents](evaluation.agents.md)) |
| `--baselines` | comparison controllers of the policy's planner, comma-separated, or `all` (the source's `comparisons`; for `sailor-rhplan`: waypoint, threshold, naive, isochrone, line-following, and gweatherrouting and opencpn where installed); default none |
| `--preset` | how many runs per agent and map (`EvalConfig.with_preset`, [evaluation.config](evaluation.config.md)): `dev` (default) one, the config's first start with its first seed, for a quick look in the viewer; `full` 10, the starts in turn with a new seed each (the map needs 10 seeds); `all` every start with every seed. With `--skip-run` and no `--preset`, the preset of the earlier run (`run.json`) |
| `--out` | output folder, default `data/results/eval/<config file name>-<policy folder name>`; give one per set of agents, or two runs with the same config and policy share a folder |
| `--pdf-dir` | folder of the PDF, default `doc/reports/policyreport`; the file is `<output folder name>.pdf` and is overwritten by the next run |
| `--skip-run` | reuse the saved rollouts; recompute metrics, statistics and the report (with your edited `report/notes/*.qmd`); `run.json` keeps the commit and date of the rollouts and adds `report_date_utc`. Without agent flags it takes the agents from the output folder's `agents.json` (`sailed_agents`) |
| `--maps` | only these map ids of the config |
| `--workers` | worker processes for the rollouts; with more than one the policy sources build on numpy (`RunOptions.device`, [viewer.policies](../viewer/viewer.policies.md)): the workers would all allocate on the one GPU |
| `--no-report` | stop after the statistics |
| `--no-history` | leave out the earlier policies: by default every own policy of the other evaluations beside `--out` is absorbed ([evaluation.history](evaluation.history.md)) |
| `--history-root` | where to look for earlier evaluations (default: the folder holding `--out`, `data/results/eval`) |
| `--no-best-paths` | skip the expected best paths of the test maps ([evaluation.bestpaths](evaluation.bestpaths.md)) |

A review needs only `--policy` (with `--settings policy=...` for the configuration under review) and `--baselines`: the configurations tested before come from the history. `scripts/eval_policies.sh review [dev|full]` does that with `POLICY`, `SETTINGS` and `NAME` from the environment (output `data/results/eval/review-<NAME>-<preset>`).

`Evaluation(args, registered=None).run() -> int` is the testable entry (`main` builds it from the command line); `registered` replaces the installed policy sources. `setup()` loads the config with its preset, builds the agents (`Agent.from_flags`, [evaluation.agents](evaluation.agents.md)) and picks the output folder ([evaluation.folder](evaluation.folder.md)); `run()` saves `config.resolved.yaml` and `agents.json`, then each stage runs timed (`stage_s`), with `run.json` saved after it. The maps stage checks every map against its sha256 (`EvalConfig.map_files`, [evaluation.config](evaluation.config.md)). A bad flag (a `--settings` name without an agent, a value that is not a mapping, an unknown controller) is a `ConfigError` (exit 1).

After the rollouts the CLI writes `out/watch.sh` ([evaluation.watch](evaluation.watch.md)): one `sailor-sim view --eval out --eval-map ID --eval-run N` line per run, so `bash out/watch.sh two_gaps 0` re-sails that run in the viewer with every agent side by side.

Every receding-horizon configuration on the eval maps is `scripts/eval_policies.sh [dev|full] [more flags]` (output `data/results/eval/eval_maps-<preset>`): run once, it fills the history that later reviews absorb. It holds the same flags as the command below; the settings are complete on purpose, because the test-map scenarios set `coarsen: true` and must be overridden:

```bash
eval-policy --config data/scenarios/eval_maps.yaml --policy data/results/coarse_test/fine --baselines all --workers 1 \
  --compare rh-w3h8=data/results/coarse_test/fine \
  --settings "rh-w3h8={coarsen: false, coarse_growth: 0.5, late_step_hours: [], late_est_dt_s: null, window_days: 3, n_headings: 8}" \
  --compare rh-w3h8-c025=data/results/coarse_test/coarse025 \
  --settings "rh-w3h8-c025={coarsen: true, coarse_growth: 0.25, late_step_hours: [], late_est_dt_s: null, window_days: 3, n_headings: 8}" \
  --compare rh-w3h8-c050=data/results/coarse_test/coarse050 \
  --settings "rh-w3h8-c050={coarsen: true, coarse_growth: 0.5, late_step_hours: [], late_est_dt_s: null, window_days: 3, n_headings: 8}" \
  --compare rh-w3h8-late6=data/results/coarse_test/late6 \
  --settings "rh-w3h8-late6={coarsen: false, coarse_growth: 0.5, late_step_hours: [6], late_est_dt_s: 600.0, window_days: 3, n_headings: 8}" \
  --compare rh-w3h8-late6-12=data/results/coarse_test/late6_12 \
  --settings "rh-w3h8-late6-12={coarsen: false, coarse_growth: 0.5, late_step_hours: [6, 12], late_est_dt_s: 600.0, window_days: 3, n_headings: 8}" \
  --compare rh-w2h8=data/results/rh_jamaica_melissa_gfs \
  --settings "rh-w2h8={coarsen: false, coarse_growth: 0.5, late_step_hours: [], late_est_dt_s: null, window_days: 2, n_headings: 8}" \
  --compare rh-w2h8-c050=data/results/rh_jamaica_melissa_gfs \
  --settings "rh-w2h8-c050={coarsen: true, coarse_growth: 0.5, late_step_hours: [], late_est_dt_s: null, window_days: 2, n_headings: 8}" \
  --compare rh-w2h16=data/results/rh_melissa_h16 \
  --settings "rh-w2h16={coarsen: false, coarse_growth: 0.5, late_step_hours: [], late_est_dt_s: null, window_days: 2, n_headings: 16}" \
  --compare rh-w5h16-c050=data/results/rh_melissa_long \
  --settings "rh-w5h16-c050={coarsen: true, coarse_growth: 0.5, late_step_hours: [], late_est_dt_s: null, window_days: 5, n_headings: 16}"
```

## How it works

Stages: `maps` → `rollouts` → `history` → `best paths` → `metrics` → `stats` → `report` → `render`, each timed in `run.json` (`counts.earlier_policies`: the policies absorbed). Before `history`, `History.forget` removes what an earlier run of the evaluation absorbed (also with `--no-history`); `agents.json` lists only the agents sailed here, the earlier ones are in `history.json`, and `EvalFolder.agents` puts them together in the report's order. On `--skip-run` the history is absorbed again (newer evaluations join) and the best paths come from their cache (also written after every stage, with `status`). Exit status:

- **0**: all stages ran. Crashed episodes are logged, counted in `run.json` and listed in the report.
- **1**: a required stage failed: invalid config, unknown `--maps` id, policy folder not recognised, map missing or checksum mismatch, no saved rollouts with `--skip-run`, no episode finished, quarto missing or failing.

Log: one line per stage, per episode (agent | map | start | seed: outcome, hours, wall time), and the result path.

## Tests

`tests/test_evaluation.py`: config validation (`test_config_errors_name_the_field`), the presets (`test_presets_choose_the_runs`, `test_dev_preset_sails_one_run_the_viewer_can_watch`), the agent flags (`test_agent_flags_choose_policies_settings_and_baselines`), metric functions, paired differences, map checksums, the pipeline end to end on a tiny synthetic map with a test policy source (1 and 2 workers, an injected crash, `--skip-run` reproducing the same numbers, baseline reuse), non-zero exit on a checksum mismatch and on `--skip-run` without rollouts, the earlier policies (`test_history_absorbs_earlier_policies`), the plan records (`test_plan_records_are_saved_and_measured`), the review tables and figures (`test_review_tables_and_figures`), and the PDF render when quarto is installed. See [testing](../reference/testing.md).

## Related

[evaluation](evaluation.md) · [viewer.policies](../viewer/viewer.policies.md)
