---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/watch.py
---

# evaluation.watch

Part of [evaluation](evaluation.md).

## Purpose

Watch the runs of an evaluation in the viewer. `eval-policy` writes `out/watch.sh` after the rollouts. `sailor-sim view --eval out` re-sails one run with every agent of the evaluation side by side: the policy, the `--compare` configurations and the baselines ([viewer.multi](../viewer/viewer.multi.md)). With `--preset dev` there is one run per map, so a quick evaluation followed by `watch.sh` shows what each policy did.

## Public API

| Function | Meaning |
|---|---|
| `Watch(folder, cfg=None)` | the runs of the evaluation in an [EvalFolder](evaluation.folder.md); `cfg` defaults to its resolved config (`ValueError` if the folder is no `eval-policy` output) |
| `Watch.runners(map_id=None, run=0, registered=None) -> (title, [(name, make_runner)])` | every agent of run `run` (an index into `MapSpec.episodes()`, [evaluation.config](evaluation.config.md)) on map `map_id` (default the first), in the `MultiViewer` format; `ValueError` for an unknown map or run |
| `Watch.write_script() -> Path` | `out/watch.sh`: one commented `sailor-sim view --eval out --eval-map ID --eval-run N` line per (map, run), with its start and seed. The last line opens the first run. `bash watch.sh MAP_ID [RUN]` opens that run |

```bash
bash data/results/eval/eval_maps-dev/watch.sh two_gaps      # run 0 on two_gaps
sailor-sim view --eval data/results/eval/eval_maps-full --eval-map melissa --eval-run 3
```

## How it works

Earlier policies ([evaluation.history](evaluation.history.md)) are left out: they sailed with older code (`EvalFolder.sailed_agents`). Each agent of `agents.json` gets what it had in the rollouts ([evaluation.rollouts](evaluation.rollouts.md)): the scenario from `Agent.scenario` ([evaluation.agents](evaluation.agents.md)) (the map's scenario with the agent's `--settings`, rewritten to `out/scenarios/`), the run's start and seed, and the forecast seed (= seed when `forecast_per_seed`). The map is the resolved file in `out/maps/resolved.json`. The runners come from `Agent.runner_factory`, the same helper the rollouts use (it builds the `RunOptions` and asks the folder's policy source, [viewer.policies](../viewer/viewer.policies.md)), so the boats sail the tracks of the saved trajectories. Only the plans are not recorded.

## Gotchas

- The runs are re-sailed, not replayed from the parquet files. A receding-horizon policy builds its window models again, from the policy folder's `models/` cache when they are there. Code changed since the evaluation can change the track.
- The evaluation's `time_limit_h` is not applied: the viewer sails on until the mission ends.
- `watch.sh` holds the output folder's path as given to `eval-policy` (relative paths need the repo root as working directory).
- The planned-states recording of the report ([evaluation.reportlib](evaluation.reportlib.md)) is off in the viewer (`record_plans` False).

## Tests

`tests/test_evaluation.py::test_dev_preset_sails_one_run_the_viewer_can_watch`: a dev evaluation writes `watch.sh`, `Watch.runners` gives every agent, the re-sailed policy track equals the saved one, unknown maps and runs are errors, and `sailor-sim view --eval` with a map argument returns 2.

## Related

[evaluation.cli](evaluation.cli.md) · [viewer.cli](../viewer/viewer.cli.md) · [viewer.multi](../viewer/viewer.multi.md)
