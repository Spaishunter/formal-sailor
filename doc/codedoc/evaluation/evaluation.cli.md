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
eval-policy --policy <folder> --config <eval.yaml> [--out <dir>] [--pdf-dir <dir>] [--skip-run] [--maps m1,m2] [--workers N] [--no-report]
```

| Option | Meaning |
|---|---|
| `--policy` | a `sailor-plan run` or `sailor-rhplan run` output folder (any folder a registered policy source recognises) |
| `--config` | the evaluation config ([evaluation.config](evaluation.config.md)) |
| `--out` | output folder, default `data/results/eval/<config file name>` |
| `--pdf-dir` | folder of the PDF, default `doc/reports/policyreport`; the file is `<output folder name>.pdf` and is overwritten by the next run |
| `--skip-run` | reuse the saved rollouts; recompute metrics, statistics and the report (with your edited `report/notes/*.qmd`); `run.json` keeps the commit and date of the rollouts and adds `report_date_utc` |
| `--maps` | only these map ids of the config |
| `--workers` | worker processes for the rollouts |
| `--no-report` | stop after the statistics |

`run(args, registered=None) -> int` is the testable entry; `registered` replaces the installed policy sources.

## How it works

Stages: `maps` → `rollouts` → `metrics` → `stats` → `report` → `render`, each timed in `run.json` (also written after every stage, with `status`). Exit status:

- **0**: all stages ran. Crashed episodes are logged, counted in `run.json` and listed in the report.
- **1**: a required stage failed: invalid config, unknown `--maps` id, policy folder not recognised, map missing or checksum mismatch, no saved rollouts with `--skip-run`, no episode finished, quarto missing or failing.

Log: one line per stage, per episode (agent | map | start | seed: outcome, hours, wall time), and the result path.

## Tests

`tests/test_evaluation.py`: config validation, metric functions, intervals and tests, map checksums and the mocked download, the pipeline end to end on a tiny synthetic map with a test policy source (1 and 2 workers, an injected crash, `--skip-run` reproducing the same numbers, baseline reuse), non-zero exit on a checksum mismatch and on `--skip-run` without rollouts, and the PDF render when quarto is installed. See [testing](../reference/testing.md).

## Related

[evaluation](evaluation.md) · [viewer.policies](../viewer/viewer.policies.md)
